"""The map's shared metadata-only ImageService carries the image's whole pose.

GPSMapView keeps one deferred ImageService per current image for the bearing
lookup and the FOV box. A Wingtra geotag supplies pitch and roll as well as a
heading; the box must be drawn with them, and a service built before the
geotags were loaded (or after they were removed) must not keep serving the
geometry it derived from the old pose.
"""

import pytest
from PySide6.QtWidgets import QApplication, QWidget

import core.views.images.viewer.widgets.GPSMapView as gmv
from core.services.image.FrameGeometry import GEOTAG_PITCH_KEY, GEOTAG_ROLL_KEY
from core.services.image.ImageService import ImageService
from core.views.images.viewer.widgets.GPSMapView import GPSMapView


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


class _PoseRecorder:
    """ImageService stand-in recording each construction and its pose."""

    built = []
    pose_kwargs = staticmethod(ImageService.pose_kwargs)

    def __init__(self, path, mask_path=None, calculated_bearing=None,
                 calculated_pitch=None, calculated_roll=None, **_kwargs):
        self.calculated_bearing = calculated_bearing
        self.calculated_pitch = calculated_pitch
        self.calculated_roll = calculated_roll
        type(self).built.append(self)

    def get_average_gsd(self, custom_altitude_ft=None, **_kwargs):
        return 2.0

    def get_image_size(self):
        return 4000, 3000

    def get_camera_intrinsics(self):
        return None

    def get_camera_pitch(self):
        return self.calculated_pitch if self.calculated_pitch is not None else -90

    def get_camera_yaw(self):
        return self.calculated_bearing or 0.0

    def get_gimbal_roll(self):
        return self.calculated_roll or 0.0

    def get_roll_axis_azimuth(self):
        return None

    def get_relative_altitude(self, unit='m'):
        return 100.0

    def get_asl_altitude(self, unit='m'):
        return None

    def get_gps_altitude(self, unit='m'):
        return None


@pytest.fixture
def view(app, qtbot, monkeypatch):
    _PoseRecorder.built = []
    monkeypatch.setattr(gmv, 'ImageService', _PoseRecorder)
    monkeypatch.setattr(gmv, '_get_terrain_service', lambda: None)
    parent = QWidget()
    qtbot.addWidget(parent)
    return GPSMapView(parent, offline_only=True)


def test_the_same_pose_reuses_the_service(view):
    first = view._metadata_service('/x/A.JPG', 10.0, -80.0, 2.0)
    again = view._metadata_service('/x/A.JPG', 10.0, -80.0, 2.0)

    assert again is first
    assert len(_PoseRecorder.built) == 1


def test_a_new_bearing_alone_updates_the_service_in_place(view):
    """The bearing lookup asks without a bearing; that must not rebuild."""
    first = view._metadata_service('/x/A.JPG', 10.0)
    again = view._metadata_service('/x/A.JPG', None)

    assert again is first
    assert again.calculated_bearing is None


def test_a_geotag_tilt_replaces_the_service(view):
    """Geotags loaded since: the old service derived its geometry from no tilt."""
    before = view._metadata_service('/x/A.JPG', 10.0)
    after = view._metadata_service('/x/A.JPG', 10.0, -75.0, 3.0)

    assert after is not before
    assert (after.calculated_pitch, after.calculated_roll) == (-75.0, 3.0)


def test_removing_the_geotags_replaces_the_service(view):
    before = view._metadata_service('/x/A.JPG', 10.0, -75.0, 3.0)
    after = view._metadata_service('/x/A.JPG', None)

    assert after is not before
    assert (after.calculated_pitch, after.calculated_roll) == (None, None)


def test_the_fov_box_is_drawn_with_the_geotag_pose(view):
    view.gps_data = [{'index': 0, 'latitude': 39.5, 'longitude': -120.2, 'bearing': 45.0,
                      'image_path': '/x/A.JPG', GEOTAG_PITCH_KEY: -80.0, GEOTAG_ROLL_KEY: 2.5}]

    view.update_fov_box(0)

    assert view.fov_box is not None
    service = _PoseRecorder.built[-1]
    assert (service.calculated_bearing, service.calculated_pitch, service.calculated_roll) == (45.0, -80.0, 2.5)
