"""The GPS map's footprint subtracts the geoid once for WALDO imagery.

Regression (#3): AOI geolocation, the projection context and coverage were
moved to the raw EXIF GPS altitude, but the map's FOV box still started from
get_asl_altitude, which a WALDO stamp makes orthometric. Subtracting the
geoid again put the camera |N| too high, and every per-corner terrain
refinement projected with that much extra height above the ground.
"""

import pytest
from PySide6.QtWidgets import QWidget

import core.views.images.viewer.widgets.GPSMapView as gmv
from core.services.image import AOIService as aoi_mod
from core.services.image.ImageService import ImageService
from tests.core.services.image.test_waldo_altitude_geometry import INTRINSICS, LAT, LON, _stamped_waldo


def test_waldo_fov_box_projects_from_the_true_height_above_terrain(qtbot, tmp_path, monkeypatch):
    path, _h, terrain = _stamped_waldo(tmp_path, true_agl=1500.0)
    svc = ImageService(path, defer_load=True)
    svc.get_camera_intrinsics = lambda: dict(INTRINSICS)
    monkeypatch.setattr(gmv, '_get_terrain_service', lambda: terrain)

    agls = []
    real = aoi_mod.AOIService._calculate_ground_position

    def recording(*args, **kwargs):
        agls.append(args[11])                    # the height above ground it projects with
        return real(*args, **kwargs)
    monkeypatch.setattr(aoi_mod.AOIService, '_calculate_ground_position', staticmethod(recording))

    parent = QWidget()
    qtbot.addWidget(parent)
    view = gmv.GPSMapView(parent, offline_only=True)
    monkeypatch.setattr(view, '_metadata_service', lambda *_a, **_k: svc)
    view.gps_data = [{'index': 0, 'latitude': LAT, 'longitude': LON, 'bearing': 0.0, 'image_path': path}]

    view.update_fov_box(0)

    assert view.fov_box is not None
    edge_points = len(agls) // 2
    assert edge_points > 0 and len(agls) > edge_points   # first pass, then terrain refinement
    # Flat ground at DEM: every ray is 1500 m above it. Two geoid
    # subtractions (N = -30 m) gave 1530 m in the refinement.
    assert all(agl == pytest.approx(1500.0, abs=0.5) for agl in agls)
