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
# Tilted frames: point-to-point ground length
#
# Orientation and per-pixel GSD are covered against the geolocation
# ray-cast in the next section; these cover projecting two points and
# measuring between them, which the measure tool does.
# ---------------------------------------------------------------------------

# A 20 MP 4/3" camera at 60 m; the numbers only need to be realistic.
_SIZE = (5280, 3956)
_FOCAL_MM = 12.29
_SENSOR = (17.3, 13.0)
_ALTITUDE_M = 60.0


def _tilted_service(tilt_deg):
    return GSDService(_FOCAL_MM, _SIZE, _ALTITUDE_M, tilt_deg, _SENSOR)


def _camera_model_ground(pitch_deg, col, row):
    """The same pixel projected by the AOI geolocation camera model."""
    from helpers.PhotogrammetryHelper import build_camera_to_ned

    width, height = _SIZE
    focal_px = _FOCAL_MM * width / _SENSOR[0]
    ray = build_camera_to_ned(pitch_deg, 0.0) @ np.array(
        [(col - width / 2) / focal_px, (row - height / 2) / focal_px, 1.0])
    return ray[:2] * (_ALTITUDE_M / ray[2])  # (north, east) metres


def test_pixel_to_ground_puts_the_optical_axis_ahead_of_the_aircraft():
    service = _tilted_service(35.0)

    right, forward = service.pixel_to_ground(_SIZE[1] / 2, _SIZE[0] / 2)

    assert right == pytest.approx(0.0, abs=1e-9)
    assert forward == pytest.approx(_ALTITUDE_M * np.tan(np.radians(35.0)))


def test_ground_length_at_nadir_is_pixels_times_gsd(gsd_service):
    gsd_cm = gsd_service.compute_gsd(1500, 2000)

    length_m = gsd_service.compute_ground_length(1500, 1000, 1500, 3000)

    assert length_m == pytest.approx(2000 * gsd_cm / 100.0)


@pytest.mark.parametrize('pitch_deg', [-70.0, -55.0, -40.0])
def test_ground_length_on_a_tilted_frame_agrees_with_the_camera_model(pitch_deg):
    service = _tilted_service(90.0 + pitch_deg)
    first, second = (700.5, 400.25), (4300.0, 3500.75)  # (col, row)

    expected_m = np.linalg.norm(
        _camera_model_ground(pitch_deg, *second) - _camera_model_ground(pitch_deg, *first))

    assert service.compute_ground_length(
        first[1], first[0], second[1], second[0]) == pytest.approx(expected_m, rel=1e-9)


def test_one_average_gsd_cannot_measure_a_tilted_frame():
    """Why the measure tool projects its points instead of scaling pixels."""
    service = _tilted_service(35.0)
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


def _ray_cast_equal_area_cm(col, row, tilt, width=WIDTH, height=HEIGHT):
    """Side, cm, of the square with the ground area of pixel (col, row)."""
    origin = _ground_point(col, row, tilt, width, height)
    across = _ground_point(col + 1, row, tilt, width, height) - origin
    along = _ground_point(col, row + 1, tilt, width, height) - origin
    return 100.0 * float(np.sqrt(abs(across[0] * along[1] - across[1] * along[0])))


PIXELS = [(WIDTH // 2, 0), (WIDTH // 2, HEIGHT // 2), (WIDTH // 2, HEIGHT - 1), (100, 200), (WIDTH - 100, HEIGHT - 200)]


@pytest.mark.parametrize('tilt', [15.0, 30.0, 45.0])
@pytest.mark.parametrize('col, row', PIXELS)
def test_gsd_components_match_the_geolocation_ray_cast(tilt, col, row):
    """Regression: the frame was mirrored top to bottom, so each edge got the other's GSD."""
    across, along = _tilted(tilt).compute_gsd_components(row, col)
    assert across == pytest.approx(_ray_cast_cm(col, row, 1, 0, tilt), rel=1e-6)
    assert along == pytest.approx(_ray_cast_cm(col, row, 0, 1, tilt), rel=1e-6)


@pytest.mark.parametrize('tilt', [15.0, 30.0, 45.0])
@pytest.mark.parametrize('col, row', PIXELS)
def test_compute_gsd_is_the_equal_area_side_of_the_ray_cast_pixel(tilt, col, row):
    """Regression: compute_gsd measured only the step across the view, understating
    a tilted pixel's ground by about 1 / sqrt(cos(tilt)) - 7% at 30 degrees."""
    assert _tilted(tilt).compute_gsd(row, col) == pytest.approx(_ray_cast_equal_area_cm(col, row, tilt), rel=1e-6)


@pytest.mark.parametrize('tilt', [15.0, 30.0, 45.0])
def test_compute_gsd_is_constant_along_a_row(tilt):
    """Flat ground: a pixel's ground area depends only on its row, so the GSD does too."""
    service = _tilted(tilt)
    for row in (0, HEIGHT // 2, HEIGHT - 1):
        centre = service.compute_gsd(row, WIDTH // 2)
        for col in (0, WIDTH // 4, WIDTH - 1):
            assert service.compute_gsd(row, col) == pytest.approx(centre, rel=1e-3)


def test_compute_gsd_at_the_centre_of_a_tilted_frame():
    """Across the view a pixel covers pel H / (f cos t); along it, 1 / cos t more.

    The one-pixel step differs from the derivative by about 1.5e-4 here.
    """
    tilt = 30.0
    across = 100.0 * (SENSOR_MM[0] / WIDTH) * ALTITUDE_M / (FOCAL_MM * np.cos(np.radians(tilt)))
    service = _tilted(tilt)
    assert service.compute_gsd_components(HEIGHT // 2, WIDTH // 2) == pytest.approx(
        (across, across / np.cos(np.radians(tilt))), rel=1e-3)
    assert service.compute_gsd(HEIGHT // 2, WIDTH // 2) == pytest.approx(
        across / np.sqrt(np.cos(np.radians(tilt))), rel=1e-3)


def test_the_top_of_a_tilted_frame_is_the_far_coarse_edge():
    service = _tilted(30.0)
    top, centre, bottom = (service.compute_gsd(row, WIDTH // 2) for row in (0, HEIGHT // 2, HEIGHT - 1))
    assert top > centre > bottom


def test_rows_beyond_the_horizon_have_no_gsd():
    """At 80 degrees from nadir the top of the frame is sky; the bottom still sees ground."""
    service = _tilted(80.0)
    assert service.compute_gsd(0, WIDTH // 2) is None
    assert service.compute_gsd_components(0, WIDTH // 2) is None
    assert service.compute_gsd(HEIGHT - 1, WIDTH // 2) == pytest.approx(
        _ray_cast_equal_area_cm(WIDTH // 2, HEIGHT - 1, 80.0), rel=1e-6)


def test_a_nadir_frame_is_unchanged_top_to_bottom():
    service = _tilted(0.0)
    expected = 100.0 * (SENSOR_MM[0] / WIDTH) * ALTITUDE_M / FOCAL_MM
    for row in (0, HEIGHT // 2, HEIGHT - 1):
        assert service.compute_gsd(row, WIDTH // 2) == pytest.approx(expected, rel=1e-9)
        assert service.compute_gsd_components(row, WIDTH // 2) == pytest.approx((expected, expected), rel=1e-9)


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


@pytest.mark.parametrize('tilt', [15.0, 30.0, 45.0])
def test_compute_gsd_agrees_with_the_per_row_grid(tilt):
    """One definition of GSD across the service: the per-pixel value is the grid's."""
    service = _tilted(tilt, SMALL_WIDTH, SMALL_HEIGHT)
    grid = service.compute_gsd_for_all_pixels()
    for row in (0, SMALL_HEIGHT // 2, SMALL_HEIGHT - 2):
        for col in (0, SMALL_WIDTH // 2, SMALL_WIDTH - 1):
            assert service.compute_gsd(row, col) == pytest.approx(grid[row, col], rel=1e-3)


@pytest.mark.parametrize('tilt', [0.0, 30.0, 45.0])
def test_the_average_gsd_is_the_mean_of_the_ray_cast_rows(tilt):
    average = _tilted(tilt, SMALL_WIDTH, SMALL_HEIGHT).compute_average_gsd()
    rows = [_ray_cast_row_gsd_cm(row, tilt) for row in range(SMALL_HEIGHT - 1)]
    rows.append(rows[-1])  # the last row has no row below it and repeats the one above
    assert average == pytest.approx(float(np.mean(rows)), rel=1e-6)


@pytest.mark.parametrize('tilt', [0.0, 30.0, 45.0])
def test_ground_distance_is_the_projected_offset(tilt):
    """Regression: both axes were scaled by the across-view GSD, so a separation
    down the image of a tilted frame came out short by about 1 / cos(tilt)."""
    service = _tilted(tilt)
    centre_row, centre_col = HEIGHT // 2, WIDTH // 2
    for d_col, d_row in ((150, 0), (0, 150), (-150, 0), (0, -150), (900, 1200)):
        row, col = centre_row + d_row, centre_col + d_col
        dist_x, dist_y = service.compute_ground_distance(centre_row, centre_col, row, col)
        start = _ground_point(centre_col, centre_row, tilt, WIDTH, HEIGHT)
        end = _ground_point(col, row, tilt, WIDTH, HEIGHT)
        assert np.hypot(dist_x, dist_y) == pytest.approx(float(np.linalg.norm(end - start)), rel=1e-9)
        assert np.hypot(dist_x, dist_y) == pytest.approx(
            service.compute_ground_length(centre_row, centre_col, row, col), rel=1e-12)
        assert np.sign(dist_x) == np.sign(d_col) and np.sign(dist_y) == np.sign(d_row)


def test_ground_distance_at_nadir_is_pixels_times_gsd():
    service = _tilted(0.0)
    gsd_m = service.compute_gsd(HEIGHT // 2, WIDTH // 2) / 100.0
    dist_x, dist_y = service.compute_ground_distance(HEIGHT // 2, WIDTH // 2, HEIGHT // 2 + 300, WIDTH // 2 - 200)
    assert (dist_x, dist_y) == pytest.approx((-200 * gsd_m, 300 * gsd_m), rel=1e-9)


def test_ground_distance_beyond_the_horizon_is_none():
    service = _tilted(80.0)
    assert service.compute_ground_distance(HEIGHT - 1, WIDTH // 2, 0, WIDTH // 2) is None
