"""Unit tests for GPSMapController — terrain-preference threading.

The selected-AOI map marker must use the same UseTerrainElevation
preference as the viewer's AOI label and the exports, so the pin and the
label can never disagree.
"""

import pytest
from unittest.mock import patch, MagicMock


class _Parent:
    """Minimal plain-object viewer stub (avoids MagicMock's truthy getattr)."""

    def __init__(self, use_terrain=None):
        class _AOIController:
            selected_aoi_index = 0

        self.aoi_controller = _AOIController()
        self.images = [{'name': 'img1.jpg', 'areas_of_interest': [{'center': (10, 20)}]}]
        self.current_image = 0
        if use_terrain is not None:
            self.use_terrain_elevation = use_terrain


class _RecordingAOIService:
    """Records the use_terrain argument passed to the metadata helper."""

    calls = []

    def __init__(self, *_args, **_kwargs):
        pass

    def get_aoi_gps_with_metadata(self, image, aoi, aoi_index, custom_alt_ft, use_terrain=True):
        type(self).calls.append(use_terrain)
        return {'latitude': 38.0, 'longitude': -121.0}


@pytest.fixture
def make_controller():
    def _make(parent):
        with patch('core.controllers.images.viewer.GPSMapController.AOIService',
                   _RecordingAOIService):
            from core.controllers.images.viewer.GPSMapController import GPSMapController
            controller = GPSMapController(parent)
            _RecordingAOIService.calls = []
            result = controller.get_current_aoi_gps()
            return result, _RecordingAOIService.calls
    return _make


# ---------------------------------------------------------------------------
# Map click-through: centring the image must not throw the zoom away
# ---------------------------------------------------------------------------

@pytest.fixture
def centering_rig(qtbot):
    """A GPSMapController whose parent holds a real, shown image viewer."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap
    from core.controllers.images.viewer.GPSMapController import GPSMapController
    from core.views.images.viewer.widgets.QtImageViewer import QtImageViewer

    class _Host:
        aoi_creation_mode = False

    image_viewer = QtImageViewer(_Host())
    qtbot.addWidget(image_viewer)
    pixmap = QPixmap(4000, 3000)
    pixmap.fill(Qt.darkGray)
    image_viewer.setImage(pixmap)
    image_viewer.resize(800, 600)
    image_viewer.show()
    qtbot.waitExposed(image_viewer)

    parent = _Parent()
    parent.main_image = image_viewer
    return GPSMapController(parent), image_viewer


def test_map_click_keeps_a_deeper_zoom(centering_rig):
    """getZoom() is screen px per image px (0.2 for a fitted 4000px image),
    so comparing it with the 2x floor always chose 2x: a 6x view dropped to
    2x on every map click."""
    controller, image_viewer = centering_rig
    image_viewer.zoomToArea((1000, 1000), 6)
    scale_before = image_viewer.transform().m11()

    controller._center_viewer_on_pixel((3000, 2000))

    assert image_viewer.getZoomRelativeToImage() == pytest.approx(6)
    assert image_viewer.transform().m11() == pytest.approx(scale_before)
    assert image_viewer.zoomStack[-1].center().x() == pytest.approx(3000)
    assert image_viewer.zoomStack[-1].center().y() == pytest.approx(2000)


def test_map_click_zooms_an_unzoomed_view_to_the_floor(centering_rig):
    controller, image_viewer = centering_rig
    assert image_viewer.zoomStack == []

    controller._center_viewer_on_pixel((3000, 2000))

    assert image_viewer.getZoomRelativeToImage() == pytest.approx(2)


def test_map_click_raises_a_shallow_zoom_to_the_floor(centering_rig):
    controller, image_viewer = centering_rig
    image_viewer.zoomToArea((1000, 1000), 1.5)

    controller._center_viewer_on_pixel((3000, 2000))

    assert image_viewer.getZoomRelativeToImage() == pytest.approx(2)


def test_marker_honors_terrain_pref_off(make_controller):
    result, calls = make_controller(_Parent(use_terrain=False))
    assert calls == [False]
    assert result['latitude'] == 38.0
    assert result['image_name'] == 'img1.jpg'


def test_marker_honors_terrain_pref_on(make_controller):
    _result, calls = make_controller(_Parent(use_terrain=True))
    assert calls == [True]


def test_marker_defaults_to_terrain_when_pref_absent(make_controller):
    _result, calls = make_controller(_Parent(use_terrain=None))
    assert calls == [True]


# ---------------------------------------------------------------------------
# Zoom-FOV throttle (freeze regression): a single wheel notch emits viewChanged
# up to twice, and each forward reruns the map's terrain-projected FOV redraw
# synchronously. update_zoom_fov must coalesce a burst into ~one redraw per
# window so it cannot saturate the GUI thread.
# ---------------------------------------------------------------------------

def _controller_with_open_dialog():
    from core.controllers.images.viewer.GPSMapController import GPSMapController
    controller = GPSMapController(_Parent())
    dialog = MagicMock()
    dialog.isVisible.return_value = True
    controller.map_dialog = dialog
    return controller, dialog


# ---------------------------------------------------------------------------
# A terrain setting changed under the open map (pushed by the viewer)
# ---------------------------------------------------------------------------

def test_terrain_refresh_redraws_footprints_and_marker():
    controller, dialog = _controller_with_open_dialog()
    controller.update_aoi_on_map = MagicMock()
    controller._refresh_overlay_availability = MagicMock()

    controller.refresh_terrain_projection()

    dialog.refresh_terrain_projection.assert_called_once_with()
    controller.update_aoi_on_map.assert_called_once_with()
    # The preference alone does not change what a POD result was computed from.
    controller._refresh_overlay_availability.assert_not_called()


def test_a_new_elevation_source_also_checks_the_pod_overlay():
    """A cached POD result from the old DEM is dropped by the staleness
    check, which used to run only when the map was reopened."""
    controller, dialog = _controller_with_open_dialog()
    controller.update_aoi_on_map = MagicMock()
    controller._refresh_overlay_availability = MagicMock()

    controller.refresh_terrain_projection(source_changed=True)

    dialog.refresh_terrain_projection.assert_called_once_with()
    controller._refresh_overlay_availability.assert_called_once_with()


@pytest.mark.parametrize('dialog_state', ['closed', 'hidden'])
def test_terrain_refresh_is_a_no_op_without_an_open_map(dialog_state):
    controller, dialog = _controller_with_open_dialog()
    if dialog_state == 'closed':
        controller.map_dialog = None
    else:
        dialog.isVisible.return_value = False
    controller.update_aoi_on_map = MagicMock()

    controller.refresh_terrain_projection(source_changed=True)

    dialog.refresh_terrain_projection.assert_not_called()
    controller.update_aoi_on_map.assert_not_called()


def test_update_zoom_fov_leading_edge_draws_immediately():
    controller, dialog = _controller_with_open_dialog()

    controller.update_zoom_fov('rectA')

    dialog.update_zoom_fov.assert_called_once_with('rectA')
    assert controller._fov_throttle.isActive()


def test_update_zoom_fov_coalesces_burst_to_latest():
    controller, dialog = _controller_with_open_dialog()

    controller.update_zoom_fov('r1')   # leading edge -> drawn immediately
    controller.update_zoom_fov('r2')   # coalesced
    controller.update_zoom_fov('r3')   # coalesced (latest wins)

    # Only the leading update has drawn while the throttle window is open.
    assert dialog.update_zoom_fov.call_count == 1

    # Simulate the throttle timer firing (trailing edge).
    controller._flush_zoom_fov()
    assert dialog.update_zoom_fov.call_count == 2
    assert dialog.update_zoom_fov.call_args_list[-1].args == ('r3',)

    # Nothing left pending -> a second fire is a no-op.
    controller._flush_zoom_fov()
    assert dialog.update_zoom_fov.call_count == 2


def test_update_zoom_fov_noop_when_dialog_hidden():
    controller, dialog = _controller_with_open_dialog()
    dialog.isVisible.return_value = False

    controller.update_zoom_fov('rectA')

    dialog.update_zoom_fov.assert_not_called()
    assert not controller._fov_throttle.isActive()


def test_closing_dialog_cancels_pending_fov_redraw():
    controller, dialog = _controller_with_open_dialog()

    controller.update_zoom_fov('r1')   # leading draw + starts throttle
    controller.update_zoom_fov('r2')   # pending trailing draw

    controller.on_map_dialog_closed()

    assert not controller._fov_throttle.isActive()
    assert controller._has_pending_fov is False

    # A stray timer fire after close must not touch the (closed) dialog.
    dialog.update_zoom_fov.reset_mock()
    controller._flush_zoom_fov()
    dialog.update_zoom_fov.assert_not_called()


# ---------------------------------------------------------------------------
# Draggable AOI marker: confirm + persist a user-corrected AOI position
# ---------------------------------------------------------------------------

import xml.etree.ElementTree as ET  # noqa: E402


def _controller_with_marker():
    """Controller wired to a stub dialog showing a marker for image 0, AOI 0."""
    from core.controllers.images.viewer.GPSMapController import GPSMapController
    parent = _Parent()
    xml_element = ET.Element('areas_of_interest')
    aoi = {'center': (10, 20), 'xml': xml_element}
    parent.images = [{'name': 'img1.jpg', 'areas_of_interest': [aoi]}]
    parent.xml_service = MagicMock()
    parent.xml_path = 'results/ADIAT_Data.xml'
    # The viewer's shared save path (Viewer.save_results): True = written.
    parent.save_results = MagicMock(return_value=True)
    parent.status_controller = MagicMock()
    controller = GPSMapController(parent)
    dialog = MagicMock()
    dialog.isVisible.return_value = True
    view = MagicMock()
    view.aoi_data = {'latitude': 37.0, 'longitude': -117.0,
                     'aoi_index': 0, 'image_index': 0}
    dialog.map_view = view
    controller.map_dialog = dialog
    controller.update_aoi_on_map = MagicMock()  # marker redraw not under test
    return controller, parent, aoi, xml_element, view


def test_marker_drag_accept_persists_user_position():
    controller, parent, aoi, xml_element, view = _controller_with_marker()
    with patch('core.controllers.images.viewer.GPSMapController.QMessageBox') as box:
        box.question.return_value = box.StandardButton.Yes
        controller.on_aoi_marker_moved(37.001, -117.002)
    assert aoi['user_latitude'] == pytest.approx(37.001)
    assert aoi['user_longitude'] == pytest.approx(-117.002)
    assert float(xml_element.get('user_latitude')) == pytest.approx(37.001)
    assert float(xml_element.get('user_longitude')) == pytest.approx(-117.002)
    parent.save_results.assert_called_once()
    parent.xml_service.save_xml_file.assert_not_called()     # never around the shared path
    controller.update_aoi_on_map.assert_called_once()
    parent.status_controller.show_toast.assert_called_once()


def test_marker_drag_decline_restores_marker():
    controller, parent, aoi, xml_element, view = _controller_with_marker()
    with patch('core.controllers.images.viewer.GPSMapController.QMessageBox') as box:
        box.question.return_value = box.StandardButton.No
        controller.on_aoi_marker_moved(37.001, -117.002)
    view.reset_aoi_marker_position.assert_called_once()
    assert 'user_latitude' not in aoi
    assert xml_element.get('user_latitude') is None
    parent.save_results.assert_not_called()


def test_marker_reset_clears_user_position():
    controller, parent, aoi, xml_element, view = _controller_with_marker()
    aoi['user_latitude'] = 37.001
    aoi['user_longitude'] = -117.002
    xml_element.set('user_latitude', '37.001')
    xml_element.set('user_longitude', '-117.002')
    controller.on_aoi_reset_requested()
    assert 'user_latitude' not in aoi
    assert 'user_longitude' not in aoi
    assert xml_element.get('user_latitude') is None
    assert xml_element.get('user_longitude') is None
    parent.save_results.assert_called_once()


def test_marker_drag_with_stale_marker_metadata_is_safe():
    """A marker whose indices no longer resolve must not corrupt anything."""
    controller, parent, aoi, xml_element, view = _controller_with_marker()
    view.aoi_data = {'latitude': 37.0, 'longitude': -117.0,
                     'aoi_index': 5, 'image_index': 0}  # out of range
    controller.on_aoi_marker_moved(37.001, -117.002)
    view.reset_aoi_marker_position.assert_called_once()
    assert 'user_latitude' not in aoi
    parent.save_results.assert_not_called()


def test_marker_drag_that_cannot_be_saved_is_not_announced_as_saved():
    """The save path reports the failure; a success toast must not follow it."""
    controller, parent, aoi, xml_element, view = _controller_with_marker()
    parent.save_results.return_value = False
    with patch('core.controllers.images.viewer.GPSMapController.QMessageBox') as box:
        box.question.return_value = box.StandardButton.Yes
        controller.on_aoi_marker_moved(37.001, -117.002)
    # The correction still applies for this session and is redrawn...
    assert aoi['user_latitude'] == pytest.approx(37.001)
    controller.update_aoi_on_map.assert_called_once()
    # ...but nothing claims it was saved
    parent.status_controller.show_toast.assert_not_called()


# ---------------------------------------------------------------------------
# EXIF capture time
#
# The DateTime fallback read piexif.ExifIFD.DateTime, which does not exist, so
# opening the GPS Map View on images without DateTimeOriginal logged an
# AttributeError traceback per image and returned no timestamp at all.
# ---------------------------------------------------------------------------

import piexif
from datetime import datetime

from core.services.LoggerService import LoggerService  # noqa: F401  (import parity)


class _TimestampHost:
    """Bare stand-in: get_image_timestamp_from_exif only needs a logger."""

    def __init__(self):
        self.logger = MagicMock()


def _read_timestamp(exif):
    from core.controllers.images.viewer.GPSMapController import GPSMapController
    host = _TimestampHost()
    return GPSMapController.get_image_timestamp_from_exif(host, exif), host.logger


def test_timestamp_read_from_date_time_original():
    stamp, logger = _read_timestamp(
        {'Exif': {piexif.ExifIFD.DateTimeOriginal: b'2026:08:15 12:09:26'}})

    assert stamp == datetime(2026, 8, 15, 12, 9, 26)
    logger.error.assert_not_called()


def test_timestamp_falls_back_to_zeroth_ifd_date_time():
    """The fallback the AttributeError used to swallow."""
    stamp, logger = _read_timestamp(
        {'0th': {piexif.ImageIFD.DateTime: b'2026:08:15 12:09:26'}, 'Exif': {}})

    assert stamp == datetime(2026, 8, 15, 12, 9, 26)
    logger.error.assert_not_called()


def test_timestamp_absent_is_quiet():
    """Video frames carry GPS and no capture time; that is not an error."""
    stamp, logger = _read_timestamp({'0th': {}, 'Exif': {}, 'GPS': {1: b'N'}})

    assert stamp is None
    logger.error.assert_not_called()


# ---------------------------------------------------------------------------
# Wingtra geotags reach every map entry
# ---------------------------------------------------------------------------

def test_gps_entries_carry_the_geotag_pose_and_agl():
    """Frames without an AOI are drawn from source_images; their geotag
    heading, AGL and tilt used to be dropped, so their footprints were
    drawn north-up at the wrong scale."""
    from core.controllers.images.viewer.GPSMapController import GPSMapController

    parent = _Parent()
    result = {'path': '/f/A.JPG', 'name': 'A.JPG', 'bearing': 10.0, 'wingtra_agl_ft': 300.0,
              'geotag_pitch': -85.0, 'geotag_roll': 2.0, '_wingtra_saved': {}}
    quiet = {'path': '/f/Q.JPG', 'name': 'Q.JPG', 'bearing': 20.0, 'wingtra_agl_ft': 310.0,
             'geotag_pitch': -88.0, 'geotag_roll': -1.0, '_wingtra_saved': {}}
    plain = {'path': '/f/P.JPG', 'name': 'P.JPG', 'bearing': 99.0}
    parent.images = [result]
    parent.source_images = [result, quiet, plain]

    with patch('core.controllers.images.viewer.GPSMapController.AOIService'), \
            patch('core.controllers.images.viewer.GPSMapController.MetaDataHelper.get_exif_data_piexif',
                  return_value={}), \
            patch('core.controllers.images.viewer.GPSMapController.LocationInfo.get_gps',
                  return_value={'latitude': 30.0, 'longitude': -97.0}), \
            patch('core.controllers.images.viewer.GPSMapController.WaldoMetadataService.is_waldo_image',
                  return_value=None):
        controller = GPSMapController(parent)
        controller.extract_gps_data()

    by_path = {entry['image_path']: entry for entry in controller.gps_data}
    assert by_path['/f/A.JPG']['geotag_pitch'] == -85.0
    assert by_path['/f/A.JPG']['geotag_roll'] == 2.0
    assert by_path['/f/Q.JPG']['bearing'] == 20.0
    assert by_path['/f/Q.JPG']['wingtra_agl_ft'] == 310.0
    assert by_path['/f/Q.JPG']['geotag_pitch'] == -88.0
    # A source-only bearing that is not a geotag is not trusted here.
    assert by_path['/f/P.JPG']['bearing'] is None


def test_the_marker_leaves_the_geotag_agl_to_aoi_service(make_controller):
    """Passing the geotag AGL as a custom altitude made AOIService apply the
    takeoff anchor to a terrain-referenced value."""
    parent = _Parent(use_terrain=True)
    parent.images[0]['wingtra_agl_ft'] = 300.0
    recorded = []

    class _Recording(_RecordingAOIService):
        def get_aoi_gps_with_metadata(self, image, aoi, aoi_index, custom_alt_ft, use_terrain=True):
            recorded.append(custom_alt_ft)
            return {'latitude': 38.0, 'longitude': -121.0}

    with patch('core.controllers.images.viewer.GPSMapController.AOIService', _Recording):
        from core.controllers.images.viewer.GPSMapController import GPSMapController
        GPSMapController(parent).get_current_aoi_gps()

    assert recorded == [None]


# ---------------------------------------------------------------------------
# The footprint's DEM data: the map asks, the viewer's prefetch downloads
# ---------------------------------------------------------------------------

def _footprint_controller(offline_only=False, prefetch=True):
    from core.controllers.images.viewer.GPSMapController import GPSMapController
    parent = _Parent()
    parent.settings_service = MagicMock()
    parent.settings_service.get_bool_setting.side_effect = (
        lambda name, default=False: offline_only if name == 'OfflineOnly' else default)
    if prefetch:
        parent.terrain_prefetch = MagicMock()
    return GPSMapController(parent), parent


def test_the_maps_missing_footprint_terrain_goes_to_the_viewers_prefetch():
    controller, parent = _footprint_controller()
    plan = object()

    controller.on_footprint_terrain_wanted(plan)

    parent.terrain_prefetch.request_footprint.assert_called_once_with(plan)


def test_offline_only_downloads_nothing_for_the_footprint():
    controller, parent = _footprint_controller(offline_only=True)

    controller.on_footprint_terrain_wanted(object())

    parent.terrain_prefetch.request_footprint.assert_not_called()


def test_a_viewer_without_a_prefetch_ignores_the_request():
    controller, _parent = _footprint_controller(prefetch=False)

    controller.on_footprint_terrain_wanted(object())   # no error


def test_a_new_map_repeats_the_request_made_while_it_was_built(monkeypatch):
    """The dialog draws its first footprint in its constructor, before the
    controller has connected to it; once connected the controller asks again."""
    import core.controllers.images.viewer.GPSMapController as gmc

    controller, _parent = _footprint_controller()
    controller.parent.status_controller = MagicMock()
    controller.extract_gps_data = lambda: None
    controller.gps_data = [{'index': 0, 'latitude': 38.0, 'longitude': -121.0}]
    controller._refresh_overlay_availability = MagicMock()
    controller.update_aoi_on_map = MagicMock()
    controller._maybe_prompt_canopy_download = MagicMock()
    order = []

    dialog = MagicMock()
    dialog.footprint_terrain_wanted.connect.side_effect = lambda slot: order.append(('connect', slot))
    dialog.request_missing_terrain.side_effect = lambda: order.append(('request',))
    monkeypatch.setattr(gmc, 'GPSMapDialog', lambda *a, **k: dialog)

    controller.show_map()

    assert order == [('connect', controller.on_footprint_terrain_wanted), ('request',)]
