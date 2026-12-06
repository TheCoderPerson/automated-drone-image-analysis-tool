"""Which pod each WALDO camera sits in, pinned from label to ground.

The module docstring once said ``0_*`` was the LEFT camera while the
mounting constants, the roll sign and the operator-facing label all treat
it as the RIGHT pod. The roll sign is what reaches the ground: a swap
mirrors every footprint and AOI position across the flight track (about
0.41 x AGL - ~600 m at 1500 m). This test ties the label, the stamped roll
and the consumer's ray-cast together so they cannot drift apart again.
"""

import math

import pytest

from core.services.image.AOIService import AOIService
from core.services.waldo.WaldoMetadataService import OUTWARD_ROLL_DEG, WaldoMetadataService


def _cross_track_m(heading_deg, north_m, east_m):
    """Signed distance right of the track (positive = plane right)."""
    h = math.radians(heading_deg)
    return east_m * math.cos(h) - north_m * math.sin(h)


@pytest.mark.parametrize("cam_idx, side, word", [(0, +1, "right"), (1, -1, "left")])
@pytest.mark.parametrize("heading", [0.0, 90.0, 217.0, 333.0])
def test_each_camera_images_the_ground_on_its_pods_side(cam_idx, side, word, heading):
    assert word in WaldoMetadataService.camera_label(cam_idx)

    angles = WaldoMetadataService.compute_optical_axis_angles(heading, cam_idx)
    alt, lat, lon = 1500.0, 37.0, -118.0
    cx, cy = 2000.0, 1500.0
    ground = AOIService._calculate_ground_position(
        lat, lon, cx, cy, cx, cy, 4000, 3000, 50.0, 36.0, 24.0, alt,
        angles['pitch'], angles['yaw'], angles['roll'], roll_axis_azimuth_deg=heading)
    assert ground is not None
    north = (ground[0] - lat) * 111_320.0
    east = (ground[1] - lon) * 111_320.0 * math.cos(math.radians(lat))

    expected = alt * math.tan(math.radians(OUTWARD_ROLL_DEG))
    assert side * _cross_track_m(heading, north, east) == pytest.approx(expected, rel=0.02)
    # Straight out of the side, not fore or aft.
    h = math.radians(heading)
    assert abs(north * math.cos(h) + east * math.sin(h)) < 0.02 * expected
