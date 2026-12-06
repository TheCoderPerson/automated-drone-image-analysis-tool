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
# Threshold semantics: a percentile over the AOIs, not over grid cells
# ---------------------------------------------------------------------------

def _clustered_and_scattered():
    """One image with a tight cluster of 30 AOIs and 30 well-separated ones."""
    cluster = [(500 + (i % 6) * 4, 400 + (i // 6) * 4) for i in range(30)]
    scattered = [(60 + (i % 6) * 170, 60 + (i // 6) * 150) for i in range(30)]
    # Keep the scattered points clear of the cluster.
    scattered = [c for c in scattered if abs(c[0] - 510) > 80 or abs(c[1] - 408) > 80]
    return _image(centers=cluster + scattered), cluster, scattered


def test_default_threshold_no_longer_marks_every_aoi_hot(service):
    """Regression: with a percentile over grid cells every AOI was "hot".

    Almost all cells are empty and each AOI sits on a density peak, so the
    75th percentile of the cells was ~0 and Filter Hot Zones hid everything.
    """
    image, cluster, scattered = _clustered_and_scattered()
    service.compute_heatmap([image])

    hot = [c for c in cluster + scattered if service.is_in_hot_zone(c, 1000, 800, 75)]
    assert 0 < len(hot) < len(cluster) + len(scattered)
    assert all(c in cluster for c in hot)


def test_threshold_ranks_aois(service):
    """Raising the percentile can only shrink the set of hot AOIs."""
    image, cluster, scattered = _clustered_and_scattered()
    service.compute_heatmap([image])
    everything = cluster + scattered

    counts = [
        sum(service.is_in_hot_zone(c, 1000, 800, pct) for c in everything)
        for pct in (0, 25, 50, 75, 100)
    ]
    assert counts == sorted(counts, reverse=True)
    assert counts[-1] >= 1  # the densest AOI is hot even at 100


@pytest.mark.parametrize("center", [(500, 400), (0, 0), (999, 799), (0, 400), (500, 0)])
def test_lone_aoi_is_never_hot(service, center):
    """One detection has no neighbours, wherever it is and whatever the threshold."""
    service.compute_heatmap([_image(centers=[center])])
    assert service.has_data() is True
    for pct in (0, 50, 75, 100):
        assert service.is_in_hot_zone(center, 1000, 800, pct) is False


def test_isolated_aois_are_not_hot_at_zero_threshold(service):
    """Several AOIs that are all far apart are still each alone."""
    centers = [(100, 100), (900, 100), (100, 700), (900, 700), (500, 400)]
    service.compute_heatmap([_image(centers=centers)])
    assert not any(service.is_in_hot_zone(c, 1000, 800, 0) for c in centers)


def test_coincident_aois_are_hot(service):
    """Two detections at the same spot are each other's neighbour."""
    service.compute_heatmap([_image(centers=[(500, 400), (500, 400)])])
    assert service.is_in_hot_zone((500, 400), 1000, 800, 50) is True


def test_percentile_threshold_is_cached(service, monkeypatch):
    """The percentile is computed once per value, not once per AOI."""
    image, cluster, scattered = _clustered_and_scattered()
    service.compute_heatmap([image])

    calls = []
    real_percentile = np.percentile

    def counting_percentile(*args, **kwargs):
        calls.append(args[1])
        return real_percentile(*args, **kwargs)

    monkeypatch.setattr(np, "percentile", counting_percentile)

    for center in cluster + scattered:
        service.is_in_hot_zone(center, 1000, 800, 75)
    assert len(calls) == 1

    service.is_in_hot_zone(cluster[0], 1000, 800, 60)
    assert len(calls) == 2

    # A recompute drops the cached values.
    service.compute_heatmap([image])
    service.is_in_hot_zone(cluster[0], 1000, 800, 75)
    assert len(calls) == 3


def test_recompute_keeps_chosen_grid_size(service):
    """Regression: every gallery load put a chosen resolution back to 200."""
    images = [_image(centers=[(100, 100), (104, 100)])]
    service.compute_heatmap(images, gridSize=400)
    service.compute_heatmap(images)
    assert service.get_grid_size() == 400
    assert service._grid.shape == (400, 400)


def test_invalidate_keeps_grid_size_and_clears_thresholds(service):
    images = [_image(centers=[(100, 100), (104, 100)])]
    service.compute_heatmap(images, gridSize=100)
    service.get_percentile_threshold(75)

    service.invalidate()

    assert service.is_valid() is False
    assert service.get_grid_size() == 100
    assert service.get_percentile_threshold(75) == 0.0
    assert service.is_in_hot_zone((100, 100), 1000, 800, 0) is False


def test_set_grid_size_recomputes_current_heatmap(service):
    images = [_image(centers=[(100, 100), (104, 100)])]
    service.compute_heatmap(images, gridSize=200)

    service.set_grid_size(100)

    assert service.get_grid_size() == 100
    assert service._grid.shape == (100, 100)
    assert service.has_data() is True


def test_set_grid_size_before_any_heatmap_is_remembered(service):
    service.set_grid_size(400)
    assert service.is_valid() is False
    service.compute_heatmap([_image(centers=[(100, 100)])])
    assert service._grid.shape == (400, 400)


def test_heatmap_image_mask_matches_hot_zone_rule(service):
    """The picture dims exactly the cells the filter treats as not hot."""
    image, cluster, scattered = _clustered_and_scattered()
    service.compute_heatmap([image], gridSize=100)

    img, stats = service.generate_heatmap_image(thresholdPercentile=75)
    dim = np.array([40, 40, 40], dtype=np.uint8)

    for center in cluster + scattered:
        col = min(int(center[0] / 1000 * 100), 99)
        row = min(int(center[1] / 800 * 100), 99)
        is_dimmed = bool((img[row, col] == dim).all())
        assert is_dimmed != service.is_in_hot_zone(center, 1000, 800, 75)

    assert 0.0 < stats["thresholdFraction"] <= 1.0


def test_heatmap_image_without_threshold_has_no_fraction(service):
    service.compute_heatmap([_image(centers=[(100, 100), (104, 100)])])
    _, stats = service.generate_heatmap_image()
    assert stats["thresholdFraction"] is None


def test_hot_zone_density_never_below_lone_detection(service):
    image, _, _ = _clustered_and_scattered()
    service.compute_heatmap([image])
    assert service.get_hot_zone_density(0) > service._isolatedDensity
    assert service.get_hot_zone_density(100) >= service.get_percentile_threshold(100)
    assert HeatmapService().get_hot_zone_density(75) == 0.0
