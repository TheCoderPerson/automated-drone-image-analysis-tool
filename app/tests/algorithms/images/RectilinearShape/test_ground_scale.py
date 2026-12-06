"""Tests for GroundScale, the per-position pixel-to-ground model of a tilted camera.

The reference is the app's own camera model, PhotogrammetryHelper's
build_camera_to_ned, which AOI geolocation ray-casts with: each pixel's ray
is intersected with flat ground and the ground distance between neighbouring
pixels measured directly.
"""

import math

import numpy as np
import pytest

from algorithms.Shared.services.RectilinearGeometry import RotRect
from algorithms.images.RectilinearShape.services.GroundScale import GroundScale
from helpers.PhotogrammetryHelper import build_camera_to_ned

# Mavic 3 Enterprise wide camera, as in the audit: 5280 x 3956, 12.29 mm, 17.3 mm wide sensor.
WIDTH, HEIGHT = 5280, 3956
FOCAL_M = 12.29e-3
PEL_M = 17.3e-3 / WIDTH
ALTITUDE_M = 60.0


def _ground_point(col, row, tilt_deg):
    """Where pixel (col, row) lands on flat ground ALTITUDE_M below, metres (north, east)."""
    rotation = build_camera_to_ned(-90.0 + tilt_deg, 0.0)
    ray = rotation @ np.array([(col - WIDTH / 2) * PEL_M, (row - HEIGHT / 2) * PEL_M, FOCAL_M])
    scale = ALTITUDE_M / ray[2]
    return np.array([ray[0] * scale, ray[1] * scale])


def _ray_cast_cm(col, row, dx, dy, tilt_deg):
    return 100.0 * float(np.linalg.norm(_ground_point(col + dx, row + dy, tilt_deg) - _ground_point(col, row, tilt_deg)))


def _scale(tilt_deg):
    return GroundScale.from_camera(FOCAL_M, PEL_M, ALTITUDE_M, tilt_deg, (WIDTH / 2, HEIGHT / 2))


@pytest.mark.parametrize('tilt', [15.0, 30.0, 45.0])
@pytest.mark.parametrize('col, row', [(WIDTH / 2, 0), (WIDTH / 2, HEIGHT / 2), (WIDTH / 2, HEIGHT - 1),
                                      (100, 200), (WIDTH - 100, HEIGHT - 200)])
@pytest.mark.parametrize('dx, dy', [(1, 0), (0, 1), (1, 1)])
def test_pixel_lengths_match_the_geolocation_ray_cast(tilt, col, row, dx, dy):
    assert _scale(tilt).vector_cm(col, row, dx, dy) == pytest.approx(_ray_cast_cm(col, row, dx, dy, tilt), rel=2e-3)


def test_the_top_of_a_tilted_frame_is_the_far_coarse_edge():
    """Image-up points away from the aircraft, so the top rows cover the most ground."""
    across, along = _scale(30.0).row_gsd_cm([0, HEIGHT / 2, HEIGHT - 1])
    assert across[0] > across[1] > across[2]
    assert along[0] > along[1] > along[2]
    # At 30 degrees a pixel covers more ground along the view than across it.
    assert along[1] > across[1]


def test_rows_beyond_the_horizon_have_no_scale():
    """A camera pitched 80 degrees sees sky at the top of the frame."""
    scale = _scale(80.0)
    across, _ = scale.row_gsd_cm([0])
    assert math.isinf(across[0])
    assert scale.vector_cm(WIDTH / 2, 0, 1, 0) is None
    assert scale.rect_size_cm(RotRect(WIDTH / 2, 0, 40, 20, 0)) is None


def test_a_nadir_camera_is_uniform():
    scale = _scale(0.3)
    assert scale.is_uniform
    gsd = 100.0 * PEL_M * ALTITUDE_M / FOCAL_M
    assert scale.vector_cm(0, 0, 3, 4) == pytest.approx(5 * gsd, rel=1e-3)


def test_a_uniform_scale_measures_rectangles_directly():
    scale = GroundScale.uniform(2.0)
    assert scale.rect_size_cm(RotRect(10, 10, 40, 25, 33)) == (80.0, 50.0)
    assert scale.tilt_deg == 0.0


def test_a_rectangle_is_sized_by_the_scale_where_it_lies():
    """The same 60 x 40 cm footprint images smaller near the top of a tilted frame, and measures the same."""
    tilt = 30.0
    scale = _scale(tilt)
    for row in (300.0, HEIGHT / 2, HEIGHT - 300.0):
        across, along = scale.row_gsd_cm([row])
        # Long side across the view, short side along it.
        rect = RotRect(WIDTH / 2, row, 60.0 / across[0], 40.0 / along[0], 0.0)
        length, width = scale.rect_size_cm(rect)
        assert length == pytest.approx(60.0, rel=0.01)
        assert width == pytest.approx(40.0, rel=0.01)
