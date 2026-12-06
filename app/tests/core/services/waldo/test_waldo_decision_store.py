"""Remembered WALDO choices: one set, several folders, one clock per camera.

Regressions (#6, #9): the folder-open flow keyed its choice on the first
image's folder while the Person Reference dialog keyed on the current
image's folder, so the two never agreed once a set spanned sortie folders;
and nothing could ever forget a stored choice.
"""

import json

from core.services.waldo import WaldoClockDecisions, WaldoFlightLogDecisions
from core.services.waldo.WaldoDecisionStore import folder_key_for


class _Settings:
    def __init__(self):
        self.values = {}

    def get_setting(self, name, default_value=None):
        return self.values.get(name, default_value)

    def set_setting(self, name, value):
        self.values[name] = value


def _paths(tmp_path):
    return {
        's1_cam0': str(tmp_path / "s1" / "0_000_00_001.jpg"),
        's2_cam0': str(tmp_path / "s2" / "0_000_00_001.jpg"),
        's1_cam1': str(tmp_path / "s1" / "1_000_00_001.jpg"),
    }


ACCEPT = {'decision': 'accepted', 'face_shift_h': -12, 'tz_text': 'UTC-6'}


def test_a_choice_covers_every_folder_of_the_set(tmp_path):
    settings, p = _Settings(), _paths(tmp_path)
    WaldoClockDecisions.store_for([p['s1_cam0'], p['s2_cam0']], ACCEPT, 0, settings)
    # Opened later as one sortie, or from the Person Reference dialog on
    # the other sortie: same answer.
    assert WaldoClockDecisions.lookup([p['s2_cam0']], 0, settings) == ACCEPT
    assert WaldoClockDecisions.lookup([p['s1_cam0']], 0, settings) == ACCEPT


def test_clock_choices_are_per_camera(tmp_path):
    settings, p = _Settings(), _paths(tmp_path)
    WaldoClockDecisions.store_for([p['s1_cam0']], ACCEPT, 0, settings)
    assert WaldoClockDecisions.lookup([p['s1_cam1']], 1, settings) is None


def test_legacy_folder_choice_still_applies_and_migrates(tmp_path):
    settings, p = _Settings(), _paths(tmp_path)
    key = folder_key_for(p['s1_cam0'])
    settings.values[WaldoClockDecisions.CLOCK_DECISIONS_SETTING] = json.dumps({key: ACCEPT})
    # Written before cameras were separated: answers for both.
    assert WaldoClockDecisions.lookup([p['s1_cam0']], 0, settings) == ACCEPT
    assert WaldoClockDecisions.lookup([p['s1_cam1']], 1, settings) == ACCEPT

    # Camera 0 changes its mind; camera 1 keeps the old answer.
    WaldoClockDecisions.store_for([p['s1_cam0']], {'decision': 'declined'}, 0, settings)
    assert WaldoClockDecisions.lookup([p['s1_cam0']], 0, settings) == {'decision': 'declined'}
    assert WaldoClockDecisions.lookup([p['s1_cam1']], 1, settings) == ACCEPT
    assert key not in WaldoClockDecisions.get_decisions(settings)


def test_clear_for_and_clear_all(tmp_path):
    settings, p = _Settings(), _paths(tmp_path)
    WaldoClockDecisions.store_for([p['s1_cam0']], ACCEPT, 0, settings)
    WaldoClockDecisions.store_for([p['s1_cam1']], ACCEPT, 1, settings)
    WaldoClockDecisions.clear_for([p['s1_cam0']], 0, settings)
    assert WaldoClockDecisions.lookup([p['s1_cam0']], 0, settings) is None
    assert WaldoClockDecisions.lookup([p['s1_cam1']], 1, settings) == ACCEPT

    log = {'decision': 'accepted', 'log_path': 'x.csv'}
    WaldoFlightLogDecisions.store_for([p['s1_cam0'], p['s2_cam0']], log, settings)
    assert WaldoFlightLogDecisions.clear_all(settings) == 2
    assert WaldoClockDecisions.clear_all(settings) == 1
    assert WaldoFlightLogDecisions.lookup([p['s1_cam0']], settings) is None
    assert WaldoClockDecisions.get_decisions(settings) == {}


def test_corrupt_setting_reads_as_empty(tmp_path):
    settings = _Settings()
    settings.values[WaldoFlightLogDecisions.FLIGHTLOG_DECISIONS_SETTING] = "{not json"
    assert WaldoFlightLogDecisions.lookup([str(tmp_path / "0_a.jpg")], settings) is None
