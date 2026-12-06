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
        "peakDensity": 0.0,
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


def test_threshold_cutoff_no_grid(service):
    assert service.get_threshold_cutoff(50) is None


def test_threshold_cutoff_is_percent_of_peak(service):
    service.compute_heatmap([_image(centers=[(100, 100)] * 10)], gridSize=50)
    peak = service.get_peak_density()
    assert service.get_threshold_cutoff(100) == pytest.approx(peak)
    assert service.get_threshold_cutoff(50) == pytest.approx(peak / 2)


def test_threshold_cutoff_never_below_two_detections(service):
    service.compute_heatmap([_image(centers=[(100, 100)] * 10)], gridSize=50)
    assert service.get_threshold_cutoff(0) == HeatmapService.MIN_HOT_DENSITY


def test_threshold_cutoff_is_cached_per_threshold(service):
    service.compute_heatmap([_image(centers=[(100, 100)] * 10)], gridSize=50)
    service.get_threshold_cutoff(75)
    service._grid = service._grid * 0      # would change the answer if recomputed
    assert service.get_threshold_cutoff(75) > 0
    # A recompute starts a fresh cache
    service.compute_heatmap([_image(centers=[(100, 100)] * 2)], gridSize=50)
    assert service.get_threshold_cutoff(75) == HeatmapService.MIN_HOT_DENSITY


def test_density_is_measured_in_detections(service):
    """One detection reads 1.0 and n stacked detections read n - wherever they are."""
    service.compute_heatmap([_image(width=1000, height=1000, centers=[(500, 500)])])
    assert service.get_density_at((500, 500), 1000, 1000) == pytest.approx(1.0)

    service.compute_heatmap([_image(width=1000, height=1000, centers=[(500, 500)] * 3)])
    assert service.get_density_at((500, 500), 1000, 1000) == pytest.approx(3.0)

    # A lone detection in a corner is not inflated by edge reflection
    service.compute_heatmap([_image(width=1000, height=1000, centers=[(0, 0)])])
    assert service.get_density_at((0, 0), 1000, 1000) == pytest.approx(1.0)


def test_lone_detections_are_never_hot(service):
    """Regression: a percentile over all (mostly empty) cells was 0, so every
    detection was 'hot' and 'Filter Hot Zones' hid everything."""
    centers = [(100 * i + 50, 80 * i + 40) for i in range(10)]     # scattered, none repeated
    service.compute_heatmap([_image(width=1000, height=800, centers=centers)])

    for threshold in (0, 25, 50, 75, 100):
        assert not any(service.is_in_hot_zone(c, 1000, 800, threshold) for c in centers)
        assert service.has_hot_zones(threshold) is False


def test_repeated_position_is_hot_and_scattered_are_not(service):
    """A position seen in many images is hot; one-off detections elsewhere are not."""
    images = [_image(width=1000, height=1000, centers=[(100, 100), (300 + 60 * i, 700)]) for i in range(10)]
    service.compute_heatmap(images)

    for threshold in (0, 50, 75, 100):
        assert service.is_in_hot_zone((100, 100), 1000, 1000, threshold) is True
        assert service.is_in_hot_zone((300, 700), 1000, 1000, threshold) is False


def test_threshold_separates_strong_and_weak_hot_zones(service):
    """Between 'every repeat' and 'only the peak', the threshold is a real control."""
    strong = [_image(width=1000, height=1000, centers=[(100, 100)]) for _ in range(20)]
    weak = [_image(width=1000, height=1000, centers=[(800, 800)]) for _ in range(4)]
    service.compute_heatmap(strong + weak)

    assert service.is_in_hot_zone((800, 800), 1000, 1000, 10) is True
    assert service.is_in_hot_zone((800, 800), 1000, 1000, 50) is False
    assert service.is_in_hot_zone((100, 100), 1000, 1000, 50) is True


def test_grid_size_survives_a_rebuild_that_does_not_name_one(service):
    """The resolution picked in the heatmap viewer is kept by the gallery's
    next rebuild (which passes no grid size)."""
    service.compute_heatmap([_image(centers=[(10, 10)])], gridSize=HeatmapService.GRID_HIGH)
    service.invalidate()
    service.compute_heatmap([_image(centers=[(10, 10)])])
    assert service._grid.shape == (400, 400)


def test_recompute_uses_last_images_and_dimension_resolver(service):
    images = [{"path": "a.jpg", "areas_of_interest": [{"center": (50, 50)}]}]
    service.compute_heatmap(images, dimensions_of=lambda image: (100, 100))
    service.recompute(HeatmapService.GRID_LOW)
    assert service._grid.shape == (100, 100)
    assert service.has_data() is True


def test_dimension_resolver_supplies_missing_dimensions(service):
    images = [{"path": "a.jpg", "areas_of_interest": [{"center": (50, 50)}]}]
    service.compute_heatmap(images)
    assert service.has_data() is False

    service.compute_heatmap(images, dimensions_of=lambda image: (100, 100))
    assert service.has_data() is True
    assert service.get_stats()["skippedAois"] == 0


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
    assert service.is_in_hot_zone((10, 10), 100, 100, threshold=50) is False


def test_is_in_hot_zone_cluster_vs_cold(service):
    centers = [(100, 100)] * 30
    service.compute_heatmap([_image(width=1000, height=1000, centers=centers)], gridSize=100)

    # Point near cluster should be hot; far corner should not.
    assert service.is_in_hot_zone((100, 100), 1000, 1000, threshold=50) is True
    assert service.is_in_hot_zone((990, 990), 1000, 1000, threshold=99) is False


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
    image_thresh, _ = service.generate_heatmap_image(threshold=90)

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
