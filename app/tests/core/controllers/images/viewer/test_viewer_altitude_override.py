"""The operator's manual AGL override must reach every surface that positions things.

AltitudeController owns the value. AOI geolocation, cursor coordinates, the
GPS map, the CalTopo and PDF exports, similarity and the person-size tool
read it from the viewer as ``custom_agl_altitude_ft`` - an attribute the
Viewer did not have, so all of them silently ignored the override.
"""

from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtWidgets import QApplication, QWidget

import core.views.images.viewer.widgets.GPSMapView as gmv
from core.controllers.images.viewer.AltitudeController import AltitudeController
from core.controllers.images.viewer.GPSMapController import GPSMapController
from core.controllers.images.viewer.Viewer import Viewer
from core.services.image.ImageService import ImageService
from core.services.image.WingtraDataService import resolve_altitude_ft
from core.views.images.viewer.widgets.GPSMapView import GPSMapView


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


class _ViewerLike:
    """A viewer stand-in that carries the Viewer's real override attribute."""

    custom_agl_altitude_ft = Viewer.custom_agl_altitude_ft

    def __init__(self):
        self.altitude_controller = AltitudeController(self)
        self.images = [{'name': 'img1.jpg', 'areas_of_interest': [{'center': (10, 20)}]}]
        self.current_image = 0
        self.aoi_controller = MagicMock(selected_aoi_index=0)
        self.aoi_controller.calculate_aoi_average_info.return_value = ('', None)
        self.is_thermal = False
        self.temperature_unit = 'C'


def test_viewer_exposes_the_override_under_the_name_its_readers_use():
    assert isinstance(Viewer.__dict__.get('custom_agl_altitude_ft'), property)


def test_override_set_on_the_controller_is_what_the_viewer_reports():
    viewer = _ViewerLike()
    assert viewer.custom_agl_altitude_ft is None
    viewer.altitude_controller.set_custom_altitude(200.0)
    assert viewer.custom_agl_altitude_ft == 200.0
    viewer.altitude_controller.clear_custom_altitude()
    assert viewer.custom_agl_altitude_ft is None


def test_a_declined_altitude_prompt_is_not_an_override():
    viewer = _ViewerLike()
    viewer.altitude_controller.custom_agl_altitude_ft = -1      # "don't ask again this session"
    assert viewer.custom_agl_altitude_ft is None


def test_assigning_through_the_viewer_reaches_the_controller():
    viewer = _ViewerLike()
    viewer.custom_agl_altitude_ft = 150.0
    assert viewer.altitude_controller.custom_agl_altitude_ft == 150.0


def test_viewer_without_an_altitude_controller_reports_no_override():
    class _Bare:
        custom_agl_altitude_ft = Viewer.custom_agl_altitude_ft

    assert _Bare().custom_agl_altitude_ft is None


def test_person_size_tool_receives_the_override_in_metres():
    viewer = _ViewerLike()
    assert Viewer._person_reference_agl_override(viewer) is None
    viewer.altitude_controller.set_custom_altitude(200.0)
    assert Viewer._person_reference_agl_override(viewer) == pytest.approx(60.96)


# ---------------------------------------------------------------------------
# GPS map: AOI marker
# ---------------------------------------------------------------------------

class _RecordingAOIService:
    """Records the altitude the marker is positioned with.

    The caller passes only the operator's override; AOIService falls back to
    the image's Wingtra AGL itself, by the same rule as resolve_altitude_ft,
    so a geotag AGL is never mistaken for an override.
    """

    altitudes = []

    def __init__(self, *_args, **_kwargs):
        pass

    def get_aoi_gps_with_metadata(self, image, aoi, aoi_index, custom_alt_ft, use_terrain=True):
        type(self).altitudes.append(resolve_altitude_ft(image, custom_alt_ft))
        return {'latitude': 38.0, 'longitude': -121.0}


def _marker_altitude(viewer):
    _RecordingAOIService.altitudes = []
    with patch('core.controllers.images.viewer.GPSMapController.AOIService', _RecordingAOIService):
        GPSMapController(viewer).get_current_aoi_gps()
    return _RecordingAOIService.altitudes


def test_map_marker_is_positioned_with_the_override(app):
    """After setting 200 ft the marker was still computed with no altitude at all."""
    viewer = _ViewerLike()
    viewer.altitude_controller.set_custom_altitude(200.0)
    assert _marker_altitude(viewer) == [200.0]


def test_map_marker_falls_back_to_the_per_image_agl(app):
    viewer = _ViewerLike()
    viewer.images[0]['wingtra_agl_ft'] = 380.0
    assert _marker_altitude(viewer) == [380.0]


def test_override_outranks_the_per_image_agl_for_the_marker(app):
    viewer = _ViewerLike()
    viewer.images[0]['wingtra_agl_ft'] = 380.0
    viewer.altitude_controller.set_custom_altitude(200.0)
    assert _marker_altitude(viewer) == [200.0]


# ---------------------------------------------------------------------------
# GPS map: FOV box
# ---------------------------------------------------------------------------

class _GsdRecorder:
    """ImageService stand-in that records the altitude the FOV box asks GSD for."""

    altitudes = []
    pose_kwargs = staticmethod(ImageService.pose_kwargs)
    offline_only = []

    def __init__(self, path, mask_path=None, calculated_bearing=None,
                 calculated_pitch=None, calculated_roll=None, **_kwargs):
        self.calculated_bearing = calculated_bearing
        self.calculated_pitch = calculated_pitch
        self.calculated_roll = calculated_roll

    def get_average_gsd(self, custom_altitude_ft=None, use_terrain=True, offline_only=False):
        type(self).altitudes.append(custom_altitude_ft)
        type(self).offline_only.append(offline_only)
        return 2.0

    def get_image_size(self):
        return 4000, 3000

    def get_camera_intrinsics(self):
        return None

    def get_camera_pitch(self):
        return -90

    def get_camera_yaw(self):
        return 0.0

    def get_gimbal_roll(self):
        return 0.0

    def get_roll_axis_azimuth(self):
        return None

    def get_relative_altitude(self, unit='m'):
        return 100.0

    def get_asl_altitude(self, unit='m'):
        return None

    def get_gps_altitude(self, unit='m'):
        return None


class _ViewerWidget(QWidget):
    """A real widget parent, as the viewer is, carrying the real attribute."""

    custom_agl_altitude_ft = Viewer.custom_agl_altitude_ft

    def __init__(self):
        super().__init__()
        self.altitude_controller = AltitudeController(self)


def _fov_altitude(qtbot, monkeypatch, viewer, wingtra_agl_ft=None):
    _GsdRecorder.altitudes = []
    _GsdRecorder.offline_only = []
    monkeypatch.setattr(gmv, 'ImageService', _GsdRecorder)
    monkeypatch.setattr(gmv, '_get_terrain_service', lambda: None)
    dialog = QWidget(viewer)                    # the map view sits in a dialog owned by the viewer
    view = GPSMapView(dialog, offline_only=True)
    view.gps_data = [{'index': 0, 'latitude': 39.5, 'longitude': -120.2, 'bearing': 0.0,
                      'image_path': '/x/A.JPG', 'wingtra_agl_ft': wingtra_agl_ft}]
    view.update_fov_box(0)
    assert view.fov_box is not None
    # It runs on the UI thread at every image change: the DEM is read
    # cache-only, and the viewer redraws the map when the tiles land.
    assert all(_GsdRecorder.offline_only)
    return _GsdRecorder.altitudes


def test_fov_box_is_sized_with_the_override(app, qtbot, monkeypatch):
    viewer = _ViewerWidget()
    qtbot.addWidget(viewer)
    viewer.altitude_controller.set_custom_altitude(200.0)
    assert _fov_altitude(qtbot, monkeypatch, viewer) == [200.0]


def test_fov_box_without_an_override_uses_the_images_own_altitude(app, qtbot, monkeypatch):
    viewer = _ViewerWidget()
    qtbot.addWidget(viewer)
    assert _fov_altitude(qtbot, monkeypatch, viewer) == [None]
    assert _fov_altitude(qtbot, monkeypatch, viewer, wingtra_agl_ft=380.0) == [380.0]


def test_override_outranks_the_per_image_agl_for_the_fov_box(app, qtbot, monkeypatch):
    """The box used to prefer the Wingtra AGL while the AOI marker preferred the
    override, so the two disagreed about the same image."""
    viewer = _ViewerWidget()
    qtbot.addWidget(viewer)
    viewer.altitude_controller.set_custom_altitude(200.0)
    assert _fov_altitude(qtbot, monkeypatch, viewer, wingtra_agl_ft=380.0) == [200.0]
