"""TerrainPrefetchController: the network half of the viewer's readouts.

The altitude and GSD readouts read the DEM cache-only on the UI thread at
every image load. This controller downloads what they missed on a worker
thread and says so. What matters:

* the download happens on the worker, with a terrain service built there
  and without the geoid (PROJ state is thread-affine);
* arrival is announced only when something was downloaded, with the image
  it was for, so the viewer can ignore an image already left behind;
* navigation cannot queue a download per image passed: latest wins;
* a failure is logged, never raised into the viewer;
* closing waits for the running download (Qt aborts the process if a
  running thread is deleted with its parent).
"""

import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.controllers.images.viewer.image.TerrainPrefetchController import (
    TerrainPrefetchController,
)


class _Terrain:
    built = []

    def __init__(self, enable_geoid=True):
        self.enable_geoid = enable_geoid
        self.thread = threading.get_ident()
        self.closed = False
        type(self).built.append(self)

    def close(self):
        self.closed = True


@pytest.fixture
def fetches(monkeypatch):
    """Stub the download: records (path, terrain) and answers per path."""
    _Terrain.built = []
    monkeypatch.setattr('core.services.terrain.TerrainService', _Terrain)
    calls = []
    answers = {}
    gates = {}

    def fetch(service, terrain):
        calls.append((service.path, terrain))
        gate = gates.get(service.path)
        if gate is not None:
            gate.wait(5)
        answer = answers.get(service.path, True)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(
        'core.services.image.ImageService.ImageService.fetch_working_altitude_terrain', fetch)

    anchor_calls = []
    anchor_answers = {}

    def fetch_anchor(path, terrain):
        anchor_calls.append((path, terrain))
        answer = anchor_answers.get(path, False)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(
        'core.services.image.AltitudeAnchorService.fetch_anchor_terrain', fetch_anchor)
    return SimpleNamespace(calls=calls, answers=answers, gates=gates,
                           anchor_calls=anchor_calls, anchor_answers=anchor_answers)


def _image(path):
    # The shape piexif.load returns for an image with no tags of interest:
    # the worker builds a real ImageService from it.
    exif_data = {'0th': {}, 'Exif': {}, 'GPS': {}, 'Interop': {}, '1st': {}, 'thumbnail': None}
    return SimpleNamespace(path=path, exif_data=exif_data, xmp_data={})


@pytest.fixture
def controller(qtbot):
    controller = TerrainPrefetchController(logger=MagicMock())
    yield controller
    controller.stop()


def _arrivals(controller):
    arrived = []
    controller.terrain_fetched.connect(arrived.append)
    return arrived


def _settle(qtbot, controller):
    qtbot.waitUntil(lambda: not controller.is_busy(), timeout=5000)


def test_a_download_is_announced_with_its_image(controller, fetches, qtbot):
    arrived = _arrivals(controller)

    controller.request(_image('a.jpg'))
    _settle(qtbot, controller)

    assert arrived == ['a.jpg']


def test_the_download_projects_with_the_readouts_pose(controller, fetches, qtbot, monkeypatch):
    """A Wingtra frame's heading, pitch and roll come from its geotag, not
    its EXIF: built without them, the worker downloaded the ground beneath
    a different footprint from the one the readouts then read."""
    poses = []

    def fetch(service, terrain):
        poses.append((service.calculated_bearing, service.calculated_pitch, service.calculated_roll))
        return True

    monkeypatch.setattr(
        'core.services.image.ImageService.ImageService.fetch_working_altitude_terrain', fetch)
    image = _image('a.jpg')
    image.calculated_bearing, image.calculated_pitch, image.calculated_roll = 270.0, -80.0, 2.5

    controller.request(image)
    _settle(qtbot, controller)

    assert poses == [(270.0, -80.0, 2.5)]


def test_nothing_downloaded_announces_nothing(controller, fetches, qtbot):
    """Everything was already cached: the readouts are right as they are."""
    fetches.answers['a.jpg'] = False
    arrived = _arrivals(controller)

    controller.request(_image('a.jpg'))
    _settle(qtbot, controller)

    assert arrived == []


def test_the_download_runs_off_the_ui_thread_without_the_geoid(controller, fetches, qtbot):
    controller.request(_image('a.jpg'))
    _settle(qtbot, controller)

    (terrain,) = _Terrain.built
    assert terrain.thread != threading.get_ident()
    assert terrain.enable_geoid is False
    assert terrain.closed
    assert fetches.calls[0][1] is terrain


def test_navigation_queues_only_the_latest_image(controller, fetches, qtbot):
    """Holding the arrow key must not queue a download per image passed."""
    fetches.gates['a.jpg'] = gate = threading.Event()
    arrived = _arrivals(controller)

    controller.request(_image('a.jpg'))        # starts, and blocks
    controller.request(_image('b.jpg'))        # waits...
    controller.request(_image('c.jpg'))        # ...replaced
    gate.set()
    _settle(qtbot, controller)

    assert [path for path, _terrain in fetches.calls] == ['a.jpg', 'c.jpg']
    assert arrived == ['a.jpg', 'c.jpg']


def test_a_failed_download_is_logged_not_raised(controller, fetches, qtbot):
    fetches.answers['a.jpg'] = OSError('connection reset')
    arrived = _arrivals(controller)

    controller.request(_image('a.jpg'))
    _settle(qtbot, controller)

    assert arrived == []
    assert 'connection reset' in controller.logger.warning.call_args.args[0]
    assert _Terrain.built[0].closed


def test_stop_drops_the_waiting_request_and_waits_for_the_running_one(
        controller, fetches, qtbot):
    fetches.gates['a.jpg'] = gate = threading.Event()
    controller.request(_image('a.jpg'))
    controller.request(_image('b.jpg'))
    worker = controller._worker

    threading.Timer(0.2, gate.set).start()
    controller.stop()

    assert not worker.isRunning()
    _settle(qtbot, controller)
    assert [path for path, _terrain in fetches.calls] == ['a.jpg']


def test_stop_with_nothing_running_is_safe(controller):
    controller.stop()
    assert not controller.is_busy()


# --------------------------------------------------------------------------- #
#  The GPS map's footprint                                                     #
# --------------------------------------------------------------------------- #

@pytest.fixture
def footprints(monkeypatch):
    """Stub the footprint download: records (plan, terrain) per call."""
    calls = []
    answers = {}

    def fetch(plan, terrain):
        calls.append((plan, terrain))
        answer = answers.get(plan.image_path, True)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(
        'core.services.image.FootprintService.fetch_footprint_terrain', fetch)
    return SimpleNamespace(calls=calls, answers=answers)


def _plan(path):
    return SimpleNamespace(image_path=path)


def test_a_footprint_is_downloaded_from_the_maps_plan(controller, fetches, footprints, qtbot):
    arrived = _arrivals(controller)
    plan = _plan('a.jpg')

    controller.request_footprint(plan)
    _settle(qtbot, controller)

    (terrain,) = _Terrain.built
    assert footprints.calls == [(plan, terrain)]
    assert terrain.enable_geoid is False and terrain.closed
    assert fetches.calls == []          # the readouts were not asked for
    assert arrived == ['a.jpg']


def test_the_readouts_and_the_map_asking_for_one_image_share_a_download(
        controller, fetches, footprints, qtbot):
    fetches.gates['busy.jpg'] = gate = threading.Event()
    arrived = _arrivals(controller)
    plan = _plan('a.jpg')

    controller.request(_image('busy.jpg'))     # running
    controller.request(_image('a.jpg'))        # waiting...
    controller.request_footprint(plan)         # ...and merged into it
    gate.set()
    _settle(qtbot, controller)

    assert [path for path, _terrain in fetches.calls] == ['busy.jpg', 'a.jpg']
    assert [p for p, _terrain in footprints.calls] == [plan]
    # One terrain service and one announcement for both halves.
    assert footprints.calls[0][1] is fetches.calls[1][1]
    assert arrived == ['busy.jpg', 'a.jpg']


def test_a_footprint_for_another_image_replaces_the_waiting_one(
        controller, fetches, footprints, qtbot):
    fetches.gates['busy.jpg'] = gate = threading.Event()

    controller.request(_image('busy.jpg'))
    controller.request(_image('a.jpg'))
    controller.request_footprint(_plan('b.jpg'))
    gate.set()
    _settle(qtbot, controller)

    assert [path for path, _terrain in fetches.calls] == ['busy.jpg']
    assert [plan.image_path for plan, _terrain in footprints.calls] == ['b.jpg']


def test_only_a_footprint_download_still_announces(controller, fetches, footprints, qtbot):
    """The readouts were cached; the map's edges were not."""
    fetches.gates['busy.jpg'] = gate = threading.Event()
    fetches.answers['busy.jpg'] = False
    fetches.answers['a.jpg'] = False
    arrived = _arrivals(controller)

    controller.request(_image('busy.jpg'))
    controller.request(_image('a.jpg'))
    controller.request_footprint(_plan('a.jpg'))   # one job for a.jpg
    gate.set()
    _settle(qtbot, controller)

    assert arrived == ['a.jpg']


def test_a_failed_footprint_leaves_the_readouts_download(controller, fetches, footprints, qtbot):
    fetches.gates['busy.jpg'] = gate = threading.Event()
    footprints.answers['a.jpg'] = OSError('timed out')
    arrived = _arrivals(controller)

    controller.request(_image('busy.jpg'))
    controller.request(_image('a.jpg'))
    controller.request_footprint(_plan('a.jpg'))
    gate.set()
    _settle(qtbot, controller)

    assert arrived == ['busy.jpg', 'a.jpg']
    assert 'timed out' in controller.logger.warning.call_args.args[0]


# --------------------------------------------------------------------------- #
#  The flight anchor's evidence                                                #
# --------------------------------------------------------------------------- #

def test_the_readouts_download_also_fetches_their_flights_anchor_evidence(
        controller, fetches, qtbot):
    controller.request(_image('a.jpg'))
    _settle(qtbot, controller)

    (terrain,) = _Terrain.built
    assert fetches.anchor_calls == [('a.jpg', terrain)]


def test_anchor_evidence_alone_still_announces(controller, fetches, qtbot):
    """The frame's own points were cached; the launch point was not."""
    fetches.answers['a.jpg'] = False
    fetches.anchor_answers['a.jpg'] = True
    arrived = _arrivals(controller)

    controller.request(_image('a.jpg'))
    _settle(qtbot, controller)

    assert arrived == ['a.jpg']


def test_a_failed_anchor_fetch_leaves_the_readouts_download(controller, fetches, qtbot):
    fetches.anchor_answers['a.jpg'] = OSError('no route to host')
    arrived = _arrivals(controller)

    controller.request(_image('a.jpg'))
    _settle(qtbot, controller)

    assert arrived == ['a.jpg']
    assert 'no route to host' in controller.logger.warning.call_args.args[0]


def test_the_maps_footprint_does_not_fetch_anchor_evidence(
        controller, fetches, footprints, qtbot):
    """The footprint is not anchored; only the readouts' request asks."""
    controller.request_footprint(_plan('a.jpg'))
    _settle(qtbot, controller)

    assert fetches.anchor_calls == []
