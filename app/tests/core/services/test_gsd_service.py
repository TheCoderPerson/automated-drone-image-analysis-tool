"""
Comprehensive tests for GSDService.

Tests Ground Sampling Distance calculations.
"""

import pytest
import numpy as np
from core.services.GSDService import GSDService


@pytest.fixture
def gsd_service():
    """Fixture providing a GSDService instance."""
    return GSDService(
        focal_length=24.0,  # 24mm
        image_size=(4000, 3000),  # 4K image
        altitude=100.0,  # 100 meters
        tilt_angle=0.0,  # Nadir
        sensor=(23.5, 15.6)  # APS-C sensor in mm
    )


def test_gsd_service_initialization(gsd_service):
    """Test GSDService initialization."""
    assert gsd_service.focal_length == 0.024  # Converted to meters
    assert gsd_service.image == (4000, 3000)
    assert gsd_service.altitude == 100.0
    assert gsd_service.title_angle == 0.0
    assert gsd_service.principalPoint == (2000.0, 1500.0)  # Image center


def test_gsd_service_custom_principal_point():
    """Test GSDService with custom principal point."""
    service = GSDService(
        focal_length=24.0,
        image_size=(4000, 3000),
        altitude=100.0,
        tilt_angle=0.0,
        sensor=(23.5, 15.6),
        principalPoint=(2000.0, 1500.0)
    )

    # principalPoint is converted from mm to pixels
    # pel_size is calculated from sensor[0] / image_size[0] (same for both x and y)
    # pel_size = (23.5 / 4000) * 1e-3 = 5.875e-6 m
    # principalPoint[0] = (2000.0 * 1e-3) / 5.875e-6 ≈ 340.43
    # principalPoint[1] = (1500.0 * 1e-3) / 5.875e-6 ≈ 255.32
    pel_size = (23.5 / 4000) * 1e-3
    expected_x = (2000.0 * 1e-3) / pel_size
    expected_y = (1500.0 * 1e-3) / pel_size
    assert abs(service.principalPoint[0] - expected_x) < 0.1
    assert abs(service.principalPoint[1] - expected_y) < 0.1


def test_compute_gsd_center(gsd_service):
    """Test GSD calculation at image center."""
    gsd = gsd_service.compute_gsd(1500, 2000)  # Center pixel

    assert gsd > 0
    assert isinstance(gsd, (int, float, np.floating))


def test_compute_gsd_corner(gsd_service):
    """Test GSD calculation at image corner."""
    gsd = gsd_service.compute_gsd(0, 0)  # Top-left corner

    assert gsd > 0


def test_compute_gsd_with_tilt():
    """Test GSD calculation with camera tilt."""
    service = GSDService(
        focal_length=24.0,
        image_size=(4000, 3000),
        altitude=100.0,
        tilt_angle=30.0,  # 30 degree tilt
        sensor=(23.5, 15.6)
    )

    gsd = service.compute_gsd(1500, 2000)
    assert gsd > 0


def test_compute_gsd_for_all_pixels(gsd_service):
    """Test computing GSD for all pixels."""
    gsd_array = gsd_service.compute_gsd_for_all_pixels()

    assert gsd_array.shape == (3000, 4000)
    assert np.all(gsd_array > 0)


def test_compute_average_gsd(gsd_service):
    """Test computing average GSD."""
    avg_gsd = gsd_service.compute_average_gsd()

    assert avg_gsd > 0
    assert isinstance(avg_gsd, (int, float, np.floating))


def test_compute_average_gsd_between_points(gsd_service):
    """Test computing average GSD between two points."""
    avg_gsd = gsd_service.compute_average_gsd_between_points(
        1500, 2000,  # Point 1 (center)
        1000, 1500   # Point 2
    )

    assert avg_gsd > 0


def test_compute_ground_distance(gsd_service):
    """Test computing ground distance between two points."""
    dist_x, dist_y = gsd_service.compute_ground_distance(
        1500, 2000,  # Point 1 (center)
        1000, 1500   # Point 2
    )

    assert dist_x is not None
    assert dist_y is not None
    assert isinstance(dist_x, (int, float, np.floating))
    assert isinstance(dist_y, (int, float, np.floating))


# ---------------------------------------------------------------------------
# Tilted frames: orientation and point-to-point ground length
# ---------------------------------------------------------------------------

# A 20 MP 4/3" camera at 60 m; the numbers only need to be realistic.
_SIZE = (5280, 3956)
_FOCAL_MM = 12.29
_SENSOR = (17.3, 13.0)
_ALTITUDE_M = 60.0


def _tilted(tilt_deg):
    return GSDService(_FOCAL_MM, _SIZE, _ALTITUDE_M, tilt_deg, _SENSOR)


def _camera_model_ground(pitch_deg, col, row):
    """The same pixel projected by the AOI geolocation camera model."""
    from helpers.PhotogrammetryHelper import build_camera_to_ned

    width, height = _SIZE
    focal_px = _FOCAL_MM * width / _SENSOR[0]
    ray = build_camera_to_ned(pitch_deg, 0.0) @ np.array(
        [(col - width / 2) / focal_px, (row - height / 2) / focal_px, 1.0])
    return ray[:2] * (_ALTITUDE_M / ray[2])  # (north, east) metres


def test_tilted_frame_top_rows_cover_more_ground_than_bottom_rows():
    """A gimbal pitches up toward the top of the frame, so the top is the far edge.

    The model once tilted the other way: the bottom rows came out as the far
    edge, which hands every off-centre caller the wrong end of the frame.
    """
    service = _tilted(35.0)
    centre_col = _SIZE[0] // 2

    top = service.compute_gsd(100, centre_col)
    middle = service.compute_gsd(_SIZE[1] // 2, centre_col)
    bottom = service.compute_gsd(_SIZE[1] - 100, centre_col)

    assert top > middle > bottom


def test_tilted_grid_has_the_same_orientation_as_the_point_query():
    service = _tilted(35.0)
    grid = service.compute_gsd_for_all_pixels()

    assert grid[100, 0] > grid[_SIZE[1] // 2, 0] > grid[_SIZE[1] - 100, 0]


@pytest.mark.parametrize('pitch_deg', [-90.0, -70.0, -55.0, -40.0])
def test_per_pixel_gsd_agrees_with_the_aoi_camera_model(pitch_deg):
    """One camera model: a length measured here must match where AOIs are placed."""
    service = _tilted(90.0 + pitch_deg)
    col = _SIZE[0] // 2

    for row in (100, _SIZE[1] // 2, _SIZE[1] - 100):
        expected_cm = np.linalg.norm(
            _camera_model_ground(pitch_deg, col + 1, row)
            - _camera_model_ground(pitch_deg, col, row)) * 100
        assert service.compute_gsd(row, col) == pytest.approx(expected_cm, rel=1e-9)


def test_pixel_to_ground_puts_the_optical_axis_ahead_of_the_aircraft():
    service = _tilted(35.0)

    right, forward = service.pixel_to_ground(_SIZE[1] / 2, _SIZE[0] / 2)

    assert right == pytest.approx(0.0, abs=1e-9)
    assert forward == pytest.approx(_ALTITUDE_M * np.tan(np.radians(35.0)))


def test_ground_length_at_nadir_is_pixels_times_gsd(gsd_service):
    gsd_cm = gsd_service.compute_gsd(1500, 2000)

    length_m = gsd_service.compute_ground_length(1500, 1000, 1500, 3000)

    assert length_m == pytest.approx(2000 * gsd_cm / 100.0)


@pytest.mark.parametrize('pitch_deg', [-70.0, -55.0, -40.0])
def test_ground_length_on_a_tilted_frame_agrees_with_the_camera_model(pitch_deg):
    service = _tilted(90.0 + pitch_deg)
    first, second = (700.5, 400.25), (4300.0, 3500.75)  # (col, row)

    expected_m = np.linalg.norm(
        _camera_model_ground(pitch_deg, *second) - _camera_model_ground(pitch_deg, *first))

    assert service.compute_ground_length(
        first[1], first[0], second[1], second[0]) == pytest.approx(expected_m, rel=1e-9)


def test_one_average_gsd_cannot_measure_a_tilted_frame():
    """Why the measure tool projects its points instead of scaling pixels."""
    service = _tilted(35.0)
    centre_col = _SIZE[0] // 2
    average_m_per_px = service.compute_average_gsd() / 100.0

    near_top = service.compute_ground_length(200, centre_col - 100, 200, centre_col + 100)
    near_bottom = service.compute_ground_length(
        _SIZE[1] - 200, centre_col - 100, _SIZE[1] - 200, centre_col + 100)

    assert near_top > 200 * average_m_per_px * 1.15
    assert near_bottom < 200 * average_m_per_px * 0.75


def test_ground_length_is_none_when_a_point_is_above_the_horizon():
    # 60 degrees of tilt plus a 62 degree half field of view looks over the horizon.
    service = GSDService(4.0, (4000, 3000), 60.0, 60.0, (20.0, 15.0))

    assert service.pixel_to_ground(0, 2000) is None
    assert service.compute_gsd(0, 2000) is None
    assert service.compute_ground_length(0, 2000, 2900, 2000) is None
    assert service.compute_ground_length(2800, 2000, 2900, 2000) is not None


def test_average_gsd_is_the_mean_of_the_per_pixel_grid():
    service = _tilted(35.0)

    assert service.compute_average_gsd() == pytest.approx(
        float(np.mean(service.compute_gsd_for_all_pixels()[:, 0])))
