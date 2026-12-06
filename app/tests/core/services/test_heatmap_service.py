"""Unit tests for HeatmapService."""

import numpy as np
import pytest

from core.services.HeatmapService import HeatmapService


def _image(width=1000, height=800, centers=()):
    """Build an image dict with AOIs at the given pixel centers."""
    return {
        "width": width,
        "height": height,
        "areas_of_interest": [{"center": c} for c in centers],
    }


@pytest.fixture
def service():
    return HeatmapService()


def test_initial_state(service):
    assert service.is_valid() is False
    assert service.has_data() is False
    stats = service.get_stats()
    assert stats == {
        "totalImages": 0,
        "totalAois": 0,
        "skippedAois": 0,
        "gridSize": 200,
    }


def test_compute_heatmap_with_empty_list(service):
    service.compute_heatmap(images=[])
    assert service.is_valid() is True
    # Empty grid; no data
    assert service.has_data() is False
    assert service._grid.shape == (200, 200)
    assert service._grid.sum() == 0


def test_compute_heatmap_skips_images_without_aois(service):
    images = [
        _image(centers=[]),
        _image(centers=[(100, 100)]),
    ]
    service.compute_heatmap(images, gridSize=100)
    stats = service.get_stats()
    assert stats["totalImages"] == 1
    assert stats["totalAois"] == 1
    assert stats["skippedAois"] == 0
    assert stats["gridSize"] == 100


def test_compute_heatmap_skips_aois_without_dimensions(service):
    images = [
        {"width": None, "height": None, "areas_of_interest": [{"center": (1, 1)}]},
        {"width": 0, "height": 100, "areas_of_interest": [{"center": (1, 1)}]},
    ]
    service.compute_heatmap(images)
    stats = service.get_stats()
    assert stats["totalAois"] == 2
    assert stats["skippedAois"] == 2
    assert service.has_data() is False


def test_compute_heatmap_skips_aois_without_center(service):
    images = [
        {
            "width": 1000,
            "height": 800,
            "areas_of_interest": [{"center": None}, {"center": (100, 100)}],
        }
    ]
    service.compute_heatmap(images, gridSize=100)
    stats = service.get_stats()
    assert stats["totalAois"] == 2
    assert stats["skippedAois"] == 1


def test_compute_heatmap_has_data_when_points_valid(service):
    images = [_image(centers=[(100, 100), (200, 200), (300, 300)])]
    service.compute_heatmap(images, gridSize=100)
    assert service.has_data() is True
    assert service._grid.sum() > 0


def test_compute_heatmap_clamps_out_of_bounds_centers(service):
    # Centers outside image bounds should clamp to [0, 1] without error
    images = [_image(width=100, height=100, centers=[(-50, -50), (200, 200)])]
    service.compute_heatmap(images, gridSize=50)
    # Both points should land in corner bins (top-left and bottom-right)
    assert service._grid[0, 0] > 0 or service._grid[-1, -1] > 0


def test_invalidate_resets_state(service):
    service.compute_heatmap([_image(centers=[(10, 10)])])
    assert service.is_valid() is True

    service.invalidate()
    assert service.is_valid() is False
    assert service.has_data() is False
    assert service.get_stats()["totalAois"] == 0


def test_get_percentile_threshold_no_grid(service):
    assert service.get_percentile_threshold(50) == 0.0


def test_get_percentile_threshold_computed(service):
    service.compute_heatmap([_image(centers=[(100, 100)] * 10)], gridSize=50)
    p100 = service.get_percentile_threshold(100)
    p0 = service.get_percentile_threshold(0)
    assert p100 >= p0
    assert p100 > 0


def test_get_density_at_no_grid(service):
    assert service.get_density_at((50, 50), 100, 100) == 0.0


def test_get_density_at_invalid_dims(service):
    service.compute_heatmap([_image(centers=[(50, 50)])])
    assert service.get_density_at((50, 50), 0, 100) == 0.0
    assert service.get_density_at((50, 50), 100, 0) == 0.0


def test_get_density_at_returns_positive_near_cluster(service):
    # Cluster all AOIs near (100, 100) in a 1000x1000 image
    centers = [(100 + i, 100 + i) for i in range(20)]
    service.compute_heatmap([_image(width=1000, height=1000, centers=centers)], gridSize=100)

    near = service.get_density_at((100, 100), 1000, 1000)
    far = service.get_density_at((900, 900), 1000, 1000)
    assert near > far


def test_is_in_hot_zone_no_grid(service):
    assert service.is_in_hot_zone((10, 10), 100, 100, percentile=50) is False


def test_is_in_hot_zone_cluster_vs_cold(service):
    centers = [(100, 100)] * 30
    service.compute_heatmap([_image(width=1000, height=1000, centers=centers)], gridSize=100)

    # Point near cluster should be hot; far corner should not.
    assert service.is_in_hot_zone((100, 100), 1000, 1000, percentile=50) is True
    assert service.is_in_hot_zone((990, 990), 1000, 1000, percentile=99) is False


def test_generate_heatmap_image_no_grid(service):
    image, stats = service.generate_heatmap_image()
    assert image.shape == (200, 200, 3)
    assert image.dtype == np.uint8
    assert image.sum() == 0
    assert stats["totalAois"] == 0


def test_generate_heatmap_image_returns_bgr(service):
    service.compute_heatmap([_image(centers=[(100, 100)] * 5)], gridSize=50)
    image, stats = service.generate_heatmap_image()
    assert image.shape == (50, 50, 3)
    assert image.dtype == np.uint8
    assert stats["totalAois"] == 5
    assert stats["gridSize"] == 50


def test_generate_heatmap_image_applies_threshold_mask(service):
    centers = [(100, 100)] * 50
    service.compute_heatmap([_image(width=1000, height=1000, centers=centers)], gridSize=50)

    image_full, _ = service.generate_heatmap_image()
    image_thresh, _ = service.generate_heatmap_image(thresholdPercentile=90)

    # Threshold version should have large dim (gray) regions
    dim_mask = np.all(image_thresh == [40, 40, 40], axis=-1)
    assert dim_mask.sum() > 0
    # And it should differ from the unmasked image
    assert not np.array_equal(image_full, image_thresh)


def test_grid_size_presets_exist():
    assert HeatmapService.GRID_LOW == 100
    assert HeatmapService.GRID_MEDIUM == 200
    assert HeatmapService.GRID_HIGH == 400


def test_recompute_changes_grid_size(service):
    service.compute_heatmap([_image(centers=[(10, 10)])], gridSize=100)
    assert service._grid.shape == (100, 100)
    service.compute_heatmap([_image(centers=[(10, 10)])], gridSize=200)
    assert service._grid.shape == (200, 200)


# ---------------------------------------------------------------------------
# Hot zone threshold: a share of the peak density, never below the density of
# a single detection. (It used to be a percentile of all grid cells, which is
# ~0 for any real dataset, so every AOI counted as "hot".)
# ---------------------------------------------------------------------------

def _recurring_cluster_dataset(seed=1):
    """60 frames with a recurring cluster plus two scattered AOIs each."""
    rng = np.random.default_rng(seed)
    width, height = 4000, 3000
    images, cluster, scattered = [], [], []
    for _ in range(60):
        in_cluster = [(int(rng.normal(3600, 40)), int(rng.normal(2700, 40))) for _ in range(10)]
        loose = [(int(rng.uniform(100, 3000)), int(rng.uniform(100, 2200))) for _ in range(2)]
        cluster += in_cluster
        scattered += loose
        images.append(_image(width=width, height=height, centers=in_cluster + loose))
    return images, cluster, scattered, width, height


def test_grid_size_property_tracks_last_compute(service):
    assert service.grid_size == 200
    service.compute_heatmap([_image(centers=[(1, 1)])], gridSize=HeatmapService.GRID_HIGH)
    assert service.grid_size == HeatmapService.GRID_HIGH


def test_scattered_detections_are_not_hot_at_default_threshold(service):
    images, _, scattered, width, height = _recurring_cluster_dataset()
    service.compute_heatmap(images)

    hot = [c for c in scattered if service.is_in_hot_zone(c, width, height, 75)]

    assert hot == []


def test_cluster_core_is_hot_and_threshold_narrows_it(service):
    images, cluster, _, width, height = _recurring_cluster_dataset()
    service.compute_heatmap(images)

    hot_counts = [
        sum(service.is_in_hot_zone(c, width, height, pct) for c in cluster)
        for pct in (10, 50, 90)
    ]

    # Raising the threshold must keep shrinking the hot zone, and the slider
    # must do something across its whole range.
    assert hot_counts[0] > hot_counts[1] > hot_counts[2] > 0
    assert hot_counts[0] > len(cluster) * 0.9


def test_threshold_is_share_of_peak_density(service):
    service.compute_heatmap([_image(width=1000, height=1000, centers=[(500, 500)] * 40)], gridSize=100)
    peak = service.get_density_at((500, 500), 1000, 1000)

    assert service.get_hot_zone_threshold(100) == pytest.approx(peak)
    assert service.get_hot_zone_threshold(50) == pytest.approx(peak * 0.5)
    # Old name still answers, with the same value.
    assert service.get_percentile_threshold(50) == service.get_hot_zone_threshold(50)


def test_lone_detections_are_never_hot(service):
    # Nothing is clustered, so nothing is a "high-density zone", at any setting.
    centers = [(100, 100), (500, 500), (900, 200), (300, 800)]
    service.compute_heatmap([_image(width=1000, height=1000, centers=centers)], gridSize=100)

    for percent in (0, 1, 50, 100):
        assert not any(service.is_in_hot_zone(c, 1000, 1000, percent) for c in centers)


def test_lone_detection_at_image_edge_is_not_denser_than_one_in_the_middle(service):
    # Density is not mirrored back in from outside the frame.
    service.compute_heatmap([_image(width=1000, height=1000, centers=[(0, 0), (500, 500)])], gridSize=100)

    edge = service.get_density_at((0, 0), 1000, 1000)
    middle = service.get_density_at((500, 500), 1000, 1000)

    assert edge == pytest.approx(middle)
    assert not service.is_in_hot_zone((0, 0), 1000, 1000, 0)


def test_threshold_zero_marks_anything_denser_than_one_detection(service):
    centers = [(200, 200), (200, 200), (800, 800)]
    service.compute_heatmap([_image(width=1000, height=1000, centers=centers)], gridSize=100)

    assert service.is_in_hot_zone((200, 200), 1000, 1000, 0) is True
    assert service.is_in_hot_zone((800, 800), 1000, 1000, 0) is False


def test_threshold_fraction_reports_where_the_floor_holds_it(service):
    # 40 stacked detections: one detection is 1/40 of the peak.
    service.compute_heatmap([_image(width=1000, height=1000, centers=[(500, 500)] * 40)], gridSize=100)

    assert service.get_threshold_fraction(75) == pytest.approx(0.75)
    # 1% of the peak is below a single detection, so the floor applies.
    assert service.get_threshold_fraction(1) == pytest.approx(1 / 40, rel=1e-6)


def test_threshold_fraction_without_density(service):
    assert service.get_threshold_fraction(50) == 1.0
    service.compute_heatmap([_image(centers=[])])
    assert service.get_threshold_fraction(50) == 1.0


def test_threshold_is_cached_and_reset_by_recompute(service):
    service.compute_heatmap([_image(width=1000, height=1000, centers=[(500, 500)] * 10)], gridSize=100)
    first = service.get_hot_zone_threshold(60)
    assert service._thresholdCache == {60: first}

    service.compute_heatmap([_image(width=1000, height=1000, centers=[(500, 500)] * 30)], gridSize=100)

    assert service._thresholdCache == {}
    assert service.get_hot_zone_threshold(60) == pytest.approx(first * 3)


def test_invalidate_clears_threshold_state(service):
    service.compute_heatmap([_image(centers=[(100, 100)] * 5)], gridSize=50)
    service.get_hot_zone_threshold(50)

    service.invalidate()

    assert service._thresholdCache == {}
    assert service.get_hot_zone_threshold(50) == 0.0


def test_heatmap_image_dims_exactly_what_the_filter_rejects(service):
    centers = [(200, 200)] * 20 + [(800, 800)]
    service.compute_heatmap([_image(width=1000, height=1000, centers=centers)], gridSize=100)

    image, _ = service.generate_heatmap_image(thresholdPercentile=50)
    dimmed = np.all(image == [40, 40, 40], axis=-1)

    # Grid cell (row, col) of each AOI
    assert not dimmed[20, 20]     # cluster: hot, left coloured
    assert dimmed[80, 80]         # lone detection: not hot, dimmed
    assert service.is_in_hot_zone((200, 200), 1000, 1000, 50) is True
    assert service.is_in_hot_zone((800, 800), 1000, 1000, 50) is False
