"""Tests for WaldoPrePassController clock-correction orchestration."""

import importlib
import json
import os

from core.services.waldo import ClockCorrectionProposal, WaldoMetadataService, WaldoProcessResult
from core.services.waldo import WaldoClockDecisions, WaldoFlightLogDecisions

controller_module = importlib.import_module(
    "core.controllers.images.viewer.WaldoPrePassController")
WaldoPrePassController = controller_module.WaldoPrePassController
CLOCK_DECISIONS_SETTING = controller_module.CLOCK_DECISIONS_SETTING


class _FakeSettings:
    def __init__(self):
        self.values = {}

    def get_setting(self, name, default_value=None):
        return self.values.get(name, default_value)

    def set_setting(self, name, value):
        self.values[name] = value


class _FakeDialog:
    """Stands in for WaldoClockCorrectionDialog; scripted outcome."""

    instances = []

    # Class-level script for the next instance:
    script = {}

    def __init__(self, parent, service, image_paths, proposal, auto_apply=False,
                 camera_label=None):
        self.image_paths = image_paths
        self.proposal = proposal
        self.auto_apply = auto_apply
        self.camera_label = camera_label
        self.applied = self.script.get('applied', False)
        self.declined = self.script.get('declined', False)
        self.never_ask = self.script.get('never_ask', False)
        self.remember_choice = self.script.get('remember', False)
        self.accepted_face_shift_h = self.script.get('face_shift', None)
        self.accepted_tz_text = self.script.get('tz_text', None)
        self.result_data = WaldoProcessResult()
        _FakeDialog.instances.append(self)

    def exec(self):
        return None


class _StubService:
    """Clock-side service surface the controller uses; no stamps anywhere."""

    def __init__(self, unstamped=None):
        self.unstamped = unstamped

    def stamped_correction_suspect(self, paths):
        return None

    def propose_amendment(self, paths):
        return None

    def paths_without_clock_stamp(self, paths):
        return list(paths) if self.unstamped is None else list(self.unstamped)

    def proposal_from_values(self, paths, face_shift_h, tz_text):
        tz_name, fixed = WaldoMetadataService.parse_timezone_text(tz_text)
        if tz_name is None and fixed is None:
            return None
        return ClockCorrectionProposal(
            face_shift_h=int(face_shift_h), tz_name=tz_name, fixed_offset_h=fixed,
            evidence=[], sample_name=os.path.basename(paths[0]),
            sample_face="2026:07:23 18:49:37", sample_corrected_utc="x")


def _cam0_key(tmp_path):
    return os.path.normcase(os.path.abspath(str(tmp_path))) + "|cam0"


def _proposal():
    return ClockCorrectionProposal(
        face_shift_h=-12, tz_name="America/Los_Angeles", fixed_offset_h=-8,
        evidence=["e1"], sample_name="0_a.jpg",
        sample_face="2026:07:23 18:49:37",
        sample_corrected_utc="2026-07-23 13:49:37 UTC")


def _make_controller(monkeypatch):
    monkeypatch.setattr(controller_module, 'WaldoClockCorrectionDialog', _FakeDialog)
    _FakeDialog.instances = []
    _FakeDialog.script = {}
    # "Not Now" lasts for the process; each test is a fresh ADIAT run.
    WaldoClockDecisions.forget_dismissals()
    WaldoFlightLogDecisions.forget_dismissals()
    controller = WaldoPrePassController(parent_viewer=None)
    controller.settings_service = _FakeSettings()
    return controller


def test_no_proposal_means_no_dialog(monkeypatch, tmp_path):
    controller = _make_controller(monkeypatch)
    controller._offer_clock_correction(
        [str(tmp_path / "0_a.jpg")], None, service=_StubService())
    assert _FakeDialog.instances == []


def test_accept_with_remember_persists_decision(monkeypatch, tmp_path):
    controller = _make_controller(monkeypatch)
    _FakeDialog.script = {'applied': True, 'remember': True,
                          'face_shift': -12, 'tz_text': 'America/Los_Angeles'}
    controller._offer_clock_correction(
        [str(tmp_path / "0_a.jpg")], _proposal(), service=_StubService())
    assert len(_FakeDialog.instances) == 1
    assert _FakeDialog.instances[0].auto_apply is False
    stored = json.loads(controller.settings_service.values[CLOCK_DECISIONS_SETTING])
    assert stored == {_cam0_key(tmp_path): {'decision': 'accepted', 'face_shift_h': -12,
                                            'tz_text': 'America/Los_Angeles'}}
    assert _FakeDialog.instances[0].camera_label == WaldoMetadataService.camera_label(0)


def test_not_now_is_never_stored_and_asks_again_next_run(monkeypatch, tmp_path):
    """#6: "Not Now" with the (default-checked) remember box used to store a
    permanent refusal with no way back. #15: it holds for this run of ADIAT
    (the offer at analysis start and the viewer opening after it are one
    sitting), and is never written to settings."""
    controller = _make_controller(monkeypatch)
    _FakeDialog.script = {'declined': True, 'remember': True}
    paths = [str(tmp_path / "0_a.jpg")]
    controller._offer_clock_correction(paths, _proposal(), service=_StubService(), camera=0)
    controller._offer_clock_correction(paths, _proposal(), service=_StubService(), camera=0)
    assert len(_FakeDialog.instances) == 1
    assert CLOCK_DECISIONS_SETTING not in controller.settings_service.values

    # The other camera's clock is its own question.
    controller._offer_clock_correction([str(tmp_path / "1_a.jpg")], _proposal(),
                                       service=_StubService(), camera=1)
    assert len(_FakeDialog.instances) == 2

    WaldoClockDecisions.forget_dismissals()  # ADIAT restarted
    controller._offer_clock_correction(paths, _proposal(), service=_StubService(), camera=0)
    assert len(_FakeDialog.instances) == 3


def test_not_now_does_not_hold_back_a_remembered_auto_apply(monkeypatch, tmp_path):
    controller = _make_controller(monkeypatch)
    paths = [str(tmp_path / "0_a.jpg")]
    WaldoClockDecisions.dismiss_for(paths, 0)
    WaldoClockDecisions.store_for(paths, {'decision': 'accepted', 'face_shift_h': -12,
                                          'tz_text': 'America/Los_Angeles'},
                                  0, controller.settings_service)
    controller._offer_clock_correction(paths, None, service=_StubService(), camera=0)
    assert len(_FakeDialog.instances) == 1
    assert _FakeDialog.instances[0].auto_apply is True


def test_dont_ask_again_suppresses_future_offers(monkeypatch, tmp_path):
    controller = _make_controller(monkeypatch)
    _FakeDialog.script = {'declined': True, 'never_ask': True}
    paths = [str(tmp_path / "0_a.jpg")]
    controller._offer_clock_correction(paths, _proposal(), service=_StubService())
    assert len(_FakeDialog.instances) == 1

    # Second open: decision remembered, dialog never constructed again.
    controller._offer_clock_correction(paths, _proposal(), service=_StubService())
    assert len(_FakeDialog.instances) == 1


def test_stored_acceptance_reapplies_in_auto_mode(monkeypatch, tmp_path):
    controller = _make_controller(monkeypatch)
    paths = [str(tmp_path / "0_a.jpg")]
    import os
    folder_key = os.path.normcase(os.path.abspath(str(tmp_path)))
    controller.settings_service.values[CLOCK_DECISIONS_SETTING] = json.dumps({
        folder_key: {'decision': 'accepted', 'face_shift_h': -12,
                     'tz_text': 'America/Los_Angeles'}})
    _FakeDialog.script = {'applied': True, 'remember': False}
    controller._offer_clock_correction(paths, _proposal(), service=_StubService())
    assert len(_FakeDialog.instances) == 1
    dlg = _FakeDialog.instances[0]
    assert dlg.auto_apply is True
    assert dlg.proposal.face_shift_h == -12
    assert dlg.proposal.tz_name == 'America/Los_Angeles'
    # An auto re-apply never rewrites (or clears) the remembered choice.
    stored = json.loads(controller.settings_service.values[CLOCK_DECISIONS_SETTING])
    assert stored == {folder_key: {'decision': 'accepted', 'face_shift_h': -12,
                                   'tz_text': 'America/Los_Angeles'}}


def test_remembered_correction_reaches_new_images_without_detection(monkeypatch, tmp_path):
    """#7: with every sampled image already corrected, detection finds
    nothing - the remembered correction must still reach images added since,
    and only those."""
    controller = _make_controller(monkeypatch)
    old = [str(tmp_path / f"0_000_00_{i:03d}.jpg") for i in range(4)]
    new = str(tmp_path / "0_000_09_000.jpg")
    controller.settings_service.values[CLOCK_DECISIONS_SETTING] = json.dumps({
        _cam0_key(tmp_path): {'decision': 'accepted', 'face_shift_h': -12, 'tz_text': 'UTC-6'}})
    _FakeDialog.script = {'applied': True}
    controller._offer_clock_correction(old + [new], None, service=_StubService(unstamped=[new]),
                                       camera=0)
    assert len(_FakeDialog.instances) == 1
    dlg = _FakeDialog.instances[0]
    assert dlg.auto_apply is True
    assert dlg.image_paths == [new]
    # #8: the remembered "UTC-6" is a fixed offset, not a dropped zone.
    assert (dlg.proposal.tz_name, dlg.proposal.fixed_offset_h) == (None, -6.0)


def test_remembered_correction_quiet_when_every_image_is_corrected(monkeypatch, tmp_path):
    controller = _make_controller(monkeypatch)
    controller.settings_service.values[CLOCK_DECISIONS_SETTING] = json.dumps({
        _cam0_key(tmp_path): {'decision': 'accepted', 'face_shift_h': -12, 'tz_text': 'UTC-6'}})
    controller._offer_clock_correction([str(tmp_path / "0_a.jpg")], None,
                                       service=_StubService(unstamped=[]), camera=0)
    assert _FakeDialog.instances == []


def test_remembered_utc_offset_text_with_real_service(monkeypatch, tmp_path):
    """#8 end to end: the controller's auto path parses the stored text with
    the same parser the dialog used to accept it."""
    from tests.core.services.waldo.waldo_fixtures import make_jpeg
    controller = _make_controller(monkeypatch)
    path = make_jpeg(tmp_path / "0_000_00_001.jpg", 39.0, -105.0, 2000.0,
                     when="2026:07:23 18:49:37")
    controller.settings_service.values[CLOCK_DECISIONS_SETTING] = json.dumps({
        _cam0_key(tmp_path): {'decision': 'accepted', 'face_shift_h': -12, 'tz_text': 'UTC-6'}})
    _FakeDialog.script = {'applied': True}
    controller._offer_clock_correction([path], None, service=WaldoMetadataService(terrain_service=None),
                                       camera=0)
    assert len(_FakeDialog.instances) == 1
    dlg = _FakeDialog.instances[0]
    assert dlg.auto_apply is True
    assert dlg.proposal.fixed_offset_h == -6.0
    assert dlg.proposal.sample_corrected_utc == "2026-07-23 12:49:37 UTC"


def test_apply_without_remember_forgets_an_older_choice(monkeypatch, tmp_path):
    controller = _make_controller(monkeypatch)
    controller.settings_service.values[CLOCK_DECISIONS_SETTING] = json.dumps({
        _cam0_key(tmp_path): {'decision': 'declined'}})
    service = _StubService()
    service.stamped_correction_suspect = lambda paths: "sun below horizon"
    service.propose_amendment = lambda paths: _proposal()
    _FakeDialog.script = {'applied': True, 'remember': False, 'face_shift': 0, 'tz_text': 'UTC'}
    controller._offer_clock_correction([str(tmp_path / "0_a.jpg")], None, service=service, camera=0)
    assert json.loads(controller.settings_service.values[CLOCK_DECISIONS_SETTING]) == {}


def test_each_camera_gets_its_own_offer(monkeypatch, tmp_path):
    """#14: camera 0's fault must not be "corrected" on camera 1's healthy
    clock - detection, the offer and the memory are per camera."""
    controller = _make_controller(monkeypatch)
    cam0 = [str(tmp_path / "0_000_00_001.jpg"), str(tmp_path / "0_000_00_002.jpg")]
    cam1 = [str(tmp_path / "1_000_00_001.jpg")]

    class _Detect(_StubService):
        def __init__(self):
            super().__init__()
            self.seen = []

        def propose_clock_correction(self, paths):
            self.seen.append(list(paths))
            return _proposal() if paths[0].startswith(str(tmp_path / "0_")) else None

    detect = _Detect()
    proposals = controller._detect_clock_faults(detect, cam1 + cam0)
    assert detect.seen == [cam0, cam1]
    assert proposals[0] is not None and proposals[1] is None

    _FakeDialog.script = {'applied': True, 'remember': True, 'face_shift': -12, 'tz_text': '-6'}
    controller._offer_clock_corrections(cam1 + cam0, proposals, service=detect)
    assert len(_FakeDialog.instances) == 1
    assert _FakeDialog.instances[0].image_paths == cam0
    stored = json.loads(controller.settings_service.values[CLOCK_DECISIONS_SETTING])
    assert list(stored) == [_cam0_key(tmp_path)]


def test_decline_without_remember_is_not_persisted(monkeypatch, tmp_path):
    controller = _make_controller(monkeypatch)
    _FakeDialog.script = {'declined': True, 'remember': False}
    controller._offer_clock_correction(
        [str(tmp_path / "0_a.jpg")], _proposal(), service=_StubService())
    assert CLOCK_DECISIONS_SETTING not in controller.settings_service.values


class _AmendStubService:
    """No live fault, but a stamped correction that fails the sanity check."""

    def __init__(self, suspect_reason, amend_proposal):
        self.suspect_reason = suspect_reason
        self.amend_proposal = amend_proposal

    def stamped_correction_suspect(self, paths):
        return self.suspect_reason

    def propose_amendment(self, paths):
        return self.amend_proposal


def test_suspect_stamp_triggers_amendment_despite_stored_acceptance(monkeypatch, tmp_path):
    """A physically impossible applied correction must re-ask, not silently
    re-apply the remembered (wrong) values."""
    controller = _make_controller(monkeypatch)
    paths = [str(tmp_path / "0_a.jpg")]
    import os
    folder_key = os.path.normcase(os.path.abspath(str(tmp_path)))
    controller.settings_service.values[CLOCK_DECISIONS_SETTING] = json.dumps({
        folder_key: {'decision': 'accepted', 'face_shift_h': -12,
                     'tz_text': 'America/Los_Angeles'}})
    _FakeDialog.script = {'applied': True, 'remember': True,
                          'face_shift': 0, 'tz_text': 'UTC'}
    service = _AmendStubService("0_a.jpg: sun below horizon on daylight image",
                                _proposal())
    controller._offer_clock_correction(paths, None, service=service)

    assert len(_FakeDialog.instances) == 1
    dlg = _FakeDialog.instances[0]
    assert dlg.auto_apply is False  # never silently re-apply suspect values
    assert "sun below horizon" in dlg.proposal.evidence[0]
    # The new choice replaces the stored decision.
    # Camera 0's new choice replaces its answer; the legacy folder-level
    # entry keeps answering for camera 1, whose clock was not re-checked.
    stored = json.loads(controller.settings_service.values[CLOCK_DECISIONS_SETTING])
    assert stored == {
        folder_key + "|cam0": {'decision': 'accepted', 'face_shift_h': 0, 'tz_text': 'UTC'},
        folder_key + "|cam1": {'decision': 'accepted', 'face_shift_h': -12,
                               'tz_text': 'America/Los_Angeles'},
    }


def test_no_proposal_and_healthy_stamp_stays_quiet(monkeypatch, tmp_path):
    controller = _make_controller(monkeypatch)
    service = _AmendStubService(None, None)
    controller._offer_clock_correction(
        [str(tmp_path / "0_a.jpg")], None, service=service)
    assert _FakeDialog.instances == []


# --------------------------------------------------------------------------
# Flight-log offer
# --------------------------------------------------------------------------

from core.services.waldo.WaldoFlightLog import FlightLogFit  # noqa: E402
from core.services.waldo.WaldoFlightLogDecisions import (  # noqa: E402
    FLIGHTLOG_DECISIONS_SETTING,
)


class _FakeFlightDialog:
    """Stands in for WaldoFlightLogDialog; scripted outcome."""

    instances = []
    script = {}

    def __init__(self, parent, service, flight_service, image_paths,
                 candidate_logs, auto_apply=False):
        self.image_paths = image_paths
        self.candidate_logs = candidate_logs
        self.auto_apply = auto_apply
        self.applied = self.script.get('applied', False)
        self.declined = self.script.get('declined', False)
        self.never_ask = self.script.get('never_ask', False)
        self.remember_choice = self.script.get('remember', False)
        self.fit = self.script.get('fit', None)
        self.result_data = WaldoProcessResult()
        _FakeFlightDialog.instances.append(self)

    def exec(self):
        return None


def _accepted_fit(log_path="E:/logs/tracklog.csv"):
    return FlightLogFit(log_path=log_path, log_sha256="ab" * 32, accepted=True,
                        clock_offset_s=-17.0, mean_track_dist_m=15.0,
                        matched_fraction=1.0, attitude_reliable=True,
                        attitude_lag_s=4.0, lag_correlation=0.95)


def _make_flight_controller(monkeypatch, candidates):
    controller = _make_controller(monkeypatch)
    monkeypatch.setattr(controller_module, 'WaldoFlightLogDialog', _FakeFlightDialog)
    monkeypatch.setattr(controller_module.WaldoFlightLogService, 'candidate_files',
                        staticmethod(lambda image_dir: list(candidates)))
    _FakeFlightDialog.instances = []
    _FakeFlightDialog.script = {}
    return controller


def test_flight_log_no_candidates_stays_quiet(monkeypatch, tmp_path):
    controller = _make_flight_controller(monkeypatch, candidates=[])
    controller._offer_flight_log([str(tmp_path / "0_a.jpg")], service=_StubService())
    assert _FakeFlightDialog.instances == []


def test_flight_log_accept_with_remember_persists_log_path(monkeypatch, tmp_path):
    log = tmp_path / "tracklog.csv"
    controller = _make_flight_controller(monkeypatch, candidates=[str(log)])
    _FakeFlightDialog.script = {'applied': True, 'remember': True,
                                'fit': _accepted_fit(str(log))}
    controller._offer_flight_log([str(tmp_path / "0_a.jpg")], service=_StubService())
    assert len(_FakeFlightDialog.instances) == 1
    assert _FakeFlightDialog.instances[0].auto_apply is False
    stored = json.loads(controller.settings_service.values[FLIGHTLOG_DECISIONS_SETTING])
    decision = next(iter(stored.values()))
    assert decision == {'decision': 'accepted', 'log_path': str(log)}


def test_flight_log_not_now_is_not_stored(monkeypatch, tmp_path):
    log = tmp_path / "tracklog.csv"
    controller = _make_flight_controller(monkeypatch, candidates=[str(log)])
    _FakeFlightDialog.script = {'declined': True, 'remember': True}
    paths = [str(tmp_path / "0_a.jpg")]
    controller._offer_flight_log(paths, service=_StubService())
    controller._offer_flight_log(paths, service=_StubService())
    assert len(_FakeFlightDialog.instances) == 1
    assert FLIGHTLOG_DECISIONS_SETTING not in controller.settings_service.values

    WaldoFlightLogDecisions.forget_dismissals()  # ADIAT restarted
    controller._offer_flight_log(paths, service=_StubService())
    assert len(_FakeFlightDialog.instances) == 2


def test_flight_log_offered_per_sortie_folder(monkeypatch, tmp_path):
    controller = _make_flight_controller(monkeypatch, candidates=[str(tmp_path / "t.csv")])
    s1 = [str(tmp_path / "s1" / "0_a.jpg"), str(tmp_path / "s1" / "1_a.jpg")]
    s2 = [str(tmp_path / "s2" / "0_a.jpg")]
    controller._offer_flight_logs(s2 + s1, service=_StubService())
    assert [d.image_paths for d in _FakeFlightDialog.instances] == [s1, s2]


def test_flight_log_dont_ask_again_suppresses_future_offers(monkeypatch, tmp_path):
    log = tmp_path / "tracklog.csv"
    controller = _make_flight_controller(monkeypatch, candidates=[str(log)])
    _FakeFlightDialog.script = {'declined': True, 'never_ask': True}
    paths = [str(tmp_path / "0_a.jpg")]
    controller._offer_flight_log(paths, service=_StubService())
    assert len(_FakeFlightDialog.instances) == 1

    controller._offer_flight_log(paths, service=_StubService())
    assert len(_FakeFlightDialog.instances) == 1


def test_flight_log_remembered_acceptance_runs_auto_with_stored_path(monkeypatch, tmp_path):
    log = tmp_path / "tracklog.csv"
    log.write_text("Pilot,Tail Number\n", encoding="utf-8")
    controller = _make_flight_controller(monkeypatch, candidates=[])
    import os
    folder_key = os.path.normcase(os.path.abspath(str(tmp_path)))
    controller.settings_service.values[FLIGHTLOG_DECISIONS_SETTING] = json.dumps({
        folder_key: {'decision': 'accepted', 'log_path': str(log)}})
    _FakeFlightDialog.script = {'applied': True, 'remember': False,
                                'fit': _accepted_fit(str(log))}
    controller._offer_flight_log([str(tmp_path / "0_a.jpg")], service=_StubService())
    assert len(_FakeFlightDialog.instances) == 1
    dlg = _FakeFlightDialog.instances[0]
    assert dlg.auto_apply is True
    assert dlg.candidate_logs == [str(log)]


def test_flight_log_missing_remembered_file_falls_back_to_discovery(monkeypatch, tmp_path):
    fresh = tmp_path / "tracklog-2.csv"
    controller = _make_flight_controller(monkeypatch, candidates=[str(fresh)])
    import os
    folder_key = os.path.normcase(os.path.abspath(str(tmp_path)))
    controller.settings_service.values[FLIGHTLOG_DECISIONS_SETTING] = json.dumps({
        folder_key: {'decision': 'accepted', 'log_path': str(tmp_path / 'gone.csv')}})
    _FakeFlightDialog.script = {'applied': False}
    controller._offer_flight_log([str(tmp_path / "0_a.jpg")], service=_StubService())
    assert len(_FakeFlightDialog.instances) == 1
    dlg = _FakeFlightDialog.instances[0]
    # The remembered file is gone: not auto mode, discovery candidates offered.
    assert dlg.auto_apply is False
    assert dlg.candidate_logs == [str(fresh)]


# ---------------------------------------------------------------------------
# Session KML candidates for trigger-log discovery
# ---------------------------------------------------------------------------

def test_session_kml_candidates_from_real_session(monkeypatch, tmp_path):
    from core.services.RecoverySessionService import RecoverySession

    controller = _make_controller(monkeypatch)
    deep = tmp_path / "flight"
    deep.mkdir()
    kml = deep / "Mission_Triggers.kml"
    kml.write_text("x")

    class _Parent:
        pass

    controller.parent = _Parent()
    controller.parent.recovery_session = RecoverySession(str(tmp_path))

    assert controller._session_kml_candidates() == [str(kml)]


def test_session_kml_candidates_without_session_is_empty(monkeypatch):
    controller = _make_controller(monkeypatch)  # parent is None
    assert controller._session_kml_candidates() == []


# --------------------------------------------------------------------------
# #15: the pre-pass runs at analysis start, over the analysis input
# --------------------------------------------------------------------------

def test_run_for_input_folder_enumerates_like_the_analysis(monkeypatch, tmp_path):
    (tmp_path / "s1").mkdir()
    (tmp_path / "s1" / "0_a.jpg").write_bytes(b"x")
    (tmp_path / "0_b.jpg").write_bytes(b"x")
    (tmp_path / "ADIAT_Results").mkdir()
    (tmp_path / "ADIAT_Results" / "0_c.jpg").write_bytes(b"x")
    out = tmp_path / "out"
    out.mkdir()
    (out / "0_d.jpg").write_bytes(b"x")

    seen = []
    controller = _make_controller(monkeypatch)
    monkeypatch.setattr(controller, 'run_pre_pass_if_needed',
                        lambda images: seen.extend(i['path'] for i in images) or None)
    controller.run_for_input_folder(str(tmp_path), recursive=True, exclude_roots=(str(out),))
    assert sorted(os.path.relpath(p, tmp_path) for p in seen) == sorted(
        ["0_b.jpg", os.path.join("s1", "0_a.jpg")])


def test_pre_pass_without_waldo_images_returns_none(monkeypatch, tmp_path):
    controller = _make_controller(monkeypatch)
    assert controller.run_pre_pass_if_needed([{'path': str(tmp_path / "DJI_0001.JPG")}]) is None


def test_pre_pass_with_nothing_pending_reports_current(monkeypatch, tmp_path):
    controller = _make_controller(monkeypatch)
    paths = [str(tmp_path / "0_a.jpg"), str(tmp_path / "0_b.jpg")]
    monkeypatch.setattr(WaldoMetadataService, 'waldo_capture_paths', classmethod(lambda cls, p: list(p)))
    monkeypatch.setattr(WaldoMetadataService, 'synthesis_pending', lambda self, p: False)
    monkeypatch.setattr(controller, '_detect_clock_faults', lambda service, p: {})
    monkeypatch.setattr(controller, '_offer_clock_corrections', lambda *a, **k: None)
    monkeypatch.setattr(controller, '_offer_flight_logs', lambda *a, **k: None)
    result = controller.run_pre_pass_if_needed([{'path': p} for p in paths])
    assert (result.processed, result.already_current) == (0, 2)
