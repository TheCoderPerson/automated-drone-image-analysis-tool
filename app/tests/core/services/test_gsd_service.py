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
# A tilted camera, against the geolocation ray-cast
# ---------------------------------------------------------------------------
#
# The reference is PhotogrammetryHelper.build_camera_to_ned, the camera model
# AOI geolocation ray-casts with: each pixel's ray is intersected with flat
# ground and the distance between neighbouring pixels' ground points measured
# directly. Image-up points away from the aircraft, so on a tilted frame the
# top rows are the far edge. Mavic 3 Enterprise wide camera.

WIDTH, HEIGHT = 5280, 3956
FOCAL_MM = 12.29
SENSOR_MM = (17.3, 17.3 * HEIGHT / WIDTH)
ALTITUDE_M = 60.0


def _tilted(tilt, width=WIDTH, height=HEIGHT):
    return GSDService(focal_length=FOCAL_MM, image_size=(width, height), altitude=ALTITUDE_M,
                      tilt_angle=tilt, sensor=SENSOR_MM)


def _ground_point(col, row, tilt, width, height):
    from helpers.PhotogrammetryHelper import build_camera_to_ned
    pel = SENSOR_MM[0] / width * 1e-3
    ray = build_camera_to_ned(-90.0 + tilt, 0.0) @ np.array(
        [(col - width / 2) * pel, (row - height / 2) * pel, FOCAL_MM * 1e-3])
    return ray[:2] * ALTITUDE_M / ray[2]


def _ray_cast_cm(col, row, dx, dy, tilt, width=WIDTH, height=HEIGHT):
    """Ground length, cm, of the step (dx, dy) from pixel (col, row)."""
    start = _ground_point(col, row, tilt, width, height)
    end = _ground_point(col + dx, row + dy, tilt, width, height)
    return 100.0 * float(np.linalg.norm(end - start))


@pytest.mark.parametrize('tilt', [15.0, 30.0, 45.0])
@pytest.mark.parametrize('col, row', [(WIDTH // 2, 0), (WIDTH // 2, HEIGHT // 2), (WIDTH // 2, HEIGHT - 1),
                                      (100, 200), (WIDTH - 100, HEIGHT - 200)])
def test_compute_gsd_matches_the_geolocation_ray_cast(tilt, col, row):
    """Regression: the frame was mirrored top to bottom, so each edge got the other's GSD."""
    assert _tilted(tilt).compute_gsd(row, col) == pytest.approx(_ray_cast_cm(col, row, 1, 0, tilt), rel=1e-6)


def test_the_top_of_a_tilted_frame_is_the_far_coarse_edge():
    service = _tilted(30.0)
    top, centre, bottom = (service.compute_gsd(row, WIDTH // 2) for row in (0, HEIGHT // 2, HEIGHT - 1))
    assert top > centre > bottom


def test_rows_beyond_the_horizon_have_no_gsd():
    """At 80 degrees from nadir the top of the frame is sky; the bottom still sees ground."""
    service = _tilted(80.0)
    assert service.compute_gsd(0, WIDTH // 2) is None
    assert service.compute_gsd(HEIGHT - 1, WIDTH // 2) == pytest.approx(
        _ray_cast_cm(WIDTH // 2, HEIGHT - 1, 1, 0, 80.0), rel=1e-6)


def test_a_nadir_frame_is_unchanged_top_to_bottom():
    service = _tilted(0.0)
    expected = 100.0 * (SENSOR_MM[0] / WIDTH) * ALTITUDE_M / FOCAL_MM
    for row in (0, HEIGHT // 2, HEIGHT - 1):
        assert service.compute_gsd(row, WIDTH // 2) == pytest.approx(expected, rel=1e-9)


# A tenth-size frame, same optics, so the full-frame grid stays small.
SMALL_WIDTH, SMALL_HEIGHT = WIDTH // 10, HEIGHT // 10


def _ray_cast_row_gsd_cm(row, tilt):
    """Side of the square covering one pixel's ground at the centre column of ``row``."""
    col = SMALL_WIDTH / 2
    across = _ray_cast_cm(col, row, 1, 0, tilt, SMALL_WIDTH, SMALL_HEIGHT)
    along = _ray_cast_cm(col, row, 0, 1, tilt, SMALL_WIDTH, SMALL_HEIGHT)
    return np.sqrt(across * along)


@pytest.mark.parametrize('tilt', [15.0, 30.0, 45.0])
def test_the_per_row_grid_matches_the_geolocation_ray_cast(tilt):
    """Regression: compute_gsd_for_all_pixels was mirrored the same way as compute_gsd."""
    grid = _tilted(tilt, SMALL_WIDTH, SMALL_HEIGHT).compute_gsd_for_all_pixels()
    for row in (0, SMALL_HEIGHT // 2, SMALL_HEIGHT - 2):
        assert grid[row, 0] == pytest.approx(_ray_cast_row_gsd_cm(row, tilt), rel=1e-6)
    assert grid[0, 0] > grid[-1, 0]


@pytest.mark.parametrize('tilt', [0.0, 30.0, 45.0])
def test_the_average_gsd_is_the_mean_of_the_ray_cast_rows(tilt):
    average = _tilted(tilt, SMALL_WIDTH, SMALL_HEIGHT).compute_average_gsd()
    rows = [_ray_cast_row_gsd_cm(row, tilt) for row in range(SMALL_HEIGHT - 1)]
    rows.append(rows[-1])  # the last row has no row below it and repeats the one above
    assert average == pytest.approx(float(np.mean(rows)), rel=1e-6)
