import pytest
import numpy as np
import cv2
import tempfile
import os
from algorithms.images.MRMap.services.MRMapService import MRMapService, Histogram, _percent_to_u8
from algorithms import DetectionExpansion
from algorithms.AlgorithmService import AnalysisResult


@pytest.fixture
def mrmap_service():
    """Fixture providing an MRMapService instance."""
    options = {
        'threshold': 95,
        'segments': 2,
        'window': 3,
        'colorspace': 'RGB'
    }
    return MRMapService(
        identifier=(255, 0, 0),
        min_area=10,
        max_area=1000,
        aoi_radius=5,
        combine_aois=True,
        options=options
    )


@pytest.fixture
def test_image():
    """Create a test image."""
    img = np.random.randint(0, 255, (200, 200, 3), dtype=np.uint8)
    return img


def test_mrmap_service_initialization(mrmap_service):
    """Test MRMapService initialization."""
    assert mrmap_service.name == 'MRMap'
    assert mrmap_service.segments == 2
    assert mrmap_service.threshold == 95
    assert mrmap_service.window_size == 3
    assert mrmap_service.colorspace == 'RGB'


def test_mrmap_service_hsv_colorspace():
    """Test MRMapService with HSV colorspace."""
    options = {
        'threshold': 95,
        'segments': 2,
        'window': 3,
        'colorspace': 'HSV'
    }
    service = MRMapService(
        identifier=(255, 0, 0),
        min_area=10,
        max_area=1000,
        aoi_radius=5,
        combine_aois=True,
        options=options
    )
    assert service.colorspace == 'HSV'


def test_mrmap_service_lab_colorspace():
    """Test MRMapService with LAB colorspace."""
    options = {
        'threshold': 95,
        'segments': 2,
        'window': 3,
        'colorspace': 'LAB'
    }
    service = MRMapService(
        identifier=(255, 0, 0),
        min_area=10,
        max_area=1000,
        aoi_radius=5,
        combine_aois=True,
        options=options
    )
    assert service.colorspace == 'LAB'


def test_process_image(mrmap_service, test_image):
    """Test processing an image with MRMap algorithm."""
    with tempfile.TemporaryDirectory() as tmpdir:
        input_dir = tmpdir
        output_dir = os.path.join(tmpdir, "output")
        os.makedirs(output_dir, exist_ok=True)
        full_path = os.path.join(input_dir, "test.jpg")

        result = mrmap_service.process_image(test_image, full_path, input_dir, output_dir)

        assert isinstance(result, AnalysisResult)
        assert result.input_path == full_path
        assert result.error_message is None


def test_mask_contains_only_flagged_pixels():
    """Mask must contain only actually flagged pixels, not filled bounding rectangles."""
    options = {'threshold': 95, 'segments': 1, 'window': 5, 'colorspace': 'RGB'}
    service = MRMapService(
        identifier=(255, 0, 0),
        min_area=3,
        max_area=0,
        aoi_radius=0,
        combine_aois=False,
        options=options,
    )

    pixel_anom = np.zeros((50, 50), dtype=bool)
    sparse_coords = [(10, 10), (12, 10), (14, 12), (10, 14), (14, 14)]
    for x, y in sparse_coords:
        pixel_anom[y, x] = True

    mask, clusters = service._getMRMapsContours(pixel_anom)

    assert len(clusters) == 1
    assert len(clusters[0]['pixels']) == len(sparse_coords)
    assert int(mask.sum() // 255) == len(sparse_coords)
    for x, y in sparse_coords:
        assert mask[y, x] == 255

    bounding_area = (14 - 10 + 1) * (14 - 10 + 1)
    assert int(mask.sum() // 255) < bounding_area


def test_build_aois_from_scattered_cluster():
    """A scattered BFS cluster must produce exactly one AOI with actual pixels."""
    options = {'threshold': 95, 'segments': 1, 'window': 5, 'colorspace': 'RGB'}
    service = MRMapService(
        identifier=(255, 0, 0),
        min_area=3,
        max_area=0,
        aoi_radius=2,
        combine_aois=False,
        options=options,
    )

    sparse_coords = [(10, 10), (12, 10), (14, 12), (10, 14), (14, 14)]
    pixel_anom = np.zeros((50, 50), dtype=bool)
    for x, y in sparse_coords:
        pixel_anom[y, x] = True

    mask, clusters = service._getMRMapsContours(pixel_anom)
    aois, base_count = service._build_aois_from_clusters(clusters, (50, 50, 3))

    assert base_count == 1
    assert len(aois) == 1
    aoi = aois[0]
    assert aoi['area'] == len(sparse_coords)
    assert len(aoi['detected_pixels']) == len(sparse_coords)
    returned = {tuple(p) for p in aoi['detected_pixels']}
    expected = set(sparse_coords)
    assert returned == expected
    assert len(aoi['contour']) == 4  # rectangle corners


def test_add_confidence_scores(mrmap_service):
    """Test adding confidence scores to AOIs."""
    areas_of_interest = [
        {
            'center': (50, 50),
            'radius': 10,
            'detected_pixels': [(45, 45), (46, 46), (47, 47)]
        }
    ]

    bin_counts = np.zeros((100, 100), dtype=np.float32)
    bin_counts[45:48, 45:48] = 5.0  # Low bin count = rare = anomaly

    result = mrmap_service._add_confidence_scores(
        areas_of_interest, bin_counts, threshold=95.0, floor=1.0
    )

    assert len(result) == 1
    assert 'score_type' in result[0]
    assert result[0]['score_type'] == 'rarity'
    assert result[0]['score_method'] == 'mean'
    assert result[0]['raw_score'] == 5.0
    # (95 - 5) / (95 - 1): how far below the threshold, toward the floor
    assert result[0]['confidence'] == pytest.approx(95.7, abs=0.05)


# ---------------------------------------------------------------------------
# _percent_to_u8 helper
# ---------------------------------------------------------------------------

def test_percent_to_u8_clamps_in_range():
    assert _percent_to_u8(0) == 0
    assert _percent_to_u8(50) == 128
    assert _percent_to_u8(100) == 255


def test_percent_to_u8_clamps_out_of_range():
    assert _percent_to_u8(-10) == 0
    assert _percent_to_u8(150) == 255


def test_percent_to_u8_handles_invalid_input():
    assert _percent_to_u8(None) == 0
    assert _percent_to_u8("abc") == 0


# ---------------------------------------------------------------------------
# Cluster merging
# ---------------------------------------------------------------------------

def _cluster(xmin, ymin, xmax, ymax):
    """A cluster made of the two opposite corners of its rectangle."""
    return {
        'rect': [xmin, ymin, xmax, ymax],
        'pixels': np.array([[xmin, ymin], [xmax, ymax]], dtype=np.int32),
    }


def _rects(clusters):
    return sorted(tuple(c['rect']) for c in clusters)


def test_merge_keeps_separated_clusters_apart():
    merged = MRMapService._merge_overlapping_clusters([_cluster(0, 0, 5, 5), _cluster(10, 10, 15, 15)])
    assert _rects(merged) == [(0, 0, 5, 5), (10, 10, 15, 15)]


def test_merge_joins_clusters_sharing_a_corner_pixel():
    # Corner touching still counts as overlap (inclusive bounds)
    merged = MRMapService._merge_overlapping_clusters([_cluster(0, 0, 5, 5), _cluster(5, 5, 10, 10)])
    assert _rects(merged) == [(0, 0, 10, 10)]


def test_merge_leaves_adjacent_clusters_apart():
    # Side by side with no shared pixel is not an overlap
    merged = MRMapService._merge_overlapping_clusters([_cluster(0, 0, 5, 5), _cluster(6, 0, 10, 5)])
    assert len(merged) == 2


def test_merge_joins_contained_cluster_and_keeps_all_pixels():
    merged = MRMapService._merge_overlapping_clusters([_cluster(0, 0, 10, 10), _cluster(2, 2, 4, 4)])
    assert _rects(merged) == [(0, 0, 10, 10)]
    assert sorted(map(tuple, merged[0]['pixels'].tolist())) == [(0, 0), (2, 2), (4, 4), (10, 10)]


def test_merge_follows_rectangle_growth():
    """Merging A and B grows their rectangle over C, which neither touched."""
    a = _cluster(0, 0, 10, 10)
    b = _cluster(8, 8, 30, 12)      # overlaps A only
    c = _cluster(25, 0, 28, 3)      # clear of A and of B, inside the A+B bounding box
    merged = MRMapService._merge_overlapping_clusters([a, c, b])
    assert _rects(merged) == [(0, 0, 30, 12)]
    assert len(merged[0]['pixels']) == 6


def test_merge_leaves_no_overlapping_rectangles_in_any_order():
    import itertools
    clusters = [_cluster(0, 0, 10, 10), _cluster(25, 0, 28, 3), _cluster(8, 8, 30, 12),
                _cluster(50, 50, 60, 60), _cluster(58, 40, 70, 52), _cluster(100, 100, 101, 101)]
    expected = [(0, 0, 30, 12), (50, 40, 70, 60), (100, 100, 101, 101)]
    for order in itertools.permutations(clusters):
        assert _rects(MRMapService._merge_overlapping_clusters(list(order))) == expected


def test_merged_rect_holds_plain_ints():
    merged = MRMapService._merge_overlapping_clusters([_cluster(0, 0, 5, 5), _cluster(3, 3, 9, 9)])
    assert all(type(v) is int for v in merged[0]['rect'])


# ---------------------------------------------------------------------------
# Histogram mappings (colorspace-aware quantization)
# ---------------------------------------------------------------------------

def test_histogram_rgb_mapping_monotonic():
    img = np.zeros((10, 10, 3), dtype=np.uint8)
    hist = Histogram(img, colorspace='RGB')
    # Mapping should be non-decreasing (values in 0..NUMBER_OF_QUANTIZED_HISTOGRAM_BINS-1)
    assert hist.mapping_ch0[0] == 0
    assert hist.mapping_ch0[255] == 25
    # All three channels use same mapping for RGB
    assert np.array_equal(hist.mapping_ch0, hist.mapping_ch1)
    assert np.array_equal(hist.mapping_ch1, hist.mapping_ch2)


def test_histogram_hsv_mapping_h_different_from_sv():
    img = np.zeros((10, 10, 3), dtype=np.uint8)
    hist = Histogram(img, colorspace='HSV')
    # S and V share mapping; H has its own
    assert np.array_equal(hist.mapping_ch1, hist.mapping_ch2)
    assert not np.array_equal(hist.mapping_ch0, hist.mapping_ch1)


def test_histogram_lab_mapping_a_and_b_match():
    img = np.zeros((10, 10, 3), dtype=np.uint8)
    hist = Histogram(img, colorspace='LAB')
    # A and B channels share mapping; L is standard
    assert np.array_equal(hist.mapping_ch1, hist.mapping_ch2)


def test_histogram_bin_count_returns_same_shape_as_input():
    img = np.random.randint(0, 255, (20, 20, 3), dtype=np.uint8)
    hist = Histogram(img, colorspace='RGB')
    counts = hist.bin_count(img[:, :, 0], img[:, :, 1], img[:, :, 2])
    assert counts.shape == (20, 20)


# ---------------------------------------------------------------------------
# Colorspace end-to-end paths through process_image
# ---------------------------------------------------------------------------

def test_process_image_hsv_colorspace(test_image):
    options = {'threshold': 95, 'segments': 2, 'window': 3, 'colorspace': 'HSV'}
    service = MRMapService(
        identifier=(255, 0, 0),
        min_area=10,
        max_area=1000,
        aoi_radius=5,
        combine_aois=False,
        options=options,
    )
    with tempfile.TemporaryDirectory() as tmpdir:
        full_path = os.path.join(tmpdir, "test.jpg")
        result = service.process_image(test_image, full_path, tmpdir, tmpdir)
    assert isinstance(result, AnalysisResult)


def test_process_image_lab_colorspace(test_image):
    options = {'threshold': 95, 'segments': 2, 'window': 3, 'colorspace': 'LAB'}
    service = MRMapService(
        identifier=(255, 0, 0),
        min_area=10,
        max_area=1000,
        aoi_radius=5,
        combine_aois=False,
        options=options,
    )
    with tempfile.TemporaryDirectory() as tmpdir:
        full_path = os.path.join(tmpdir, "test.jpg")
        result = service.process_image(test_image, full_path, tmpdir, tmpdir)
    assert isinstance(result, AnalysisResult)


def test_process_image_returns_error_on_exception(mrmap_service):
    # Passing None as img triggers an exception in shape extraction
    result = mrmap_service.process_image(None, "/fake/path.jpg", "/in", "/out")
    assert isinstance(result, AnalysisResult)
    assert result.error_message is not None


# ---------------------------------------------------------------------------
# _getMRMapsContours edge cases
# ---------------------------------------------------------------------------

def test_get_mrmaps_contours_empty_anomaly_mask():
    options = {'threshold': 95, 'segments': 1, 'window': 3, 'colorspace': 'RGB'}
    service = MRMapService(
        identifier=(255, 0, 0),
        min_area=5,
        max_area=0,
        aoi_radius=0,
        combine_aois=False,
        options=options,
    )
    pixel_anom = np.zeros((30, 30), dtype=bool)
    mask, clusters = service._getMRMapsContours(pixel_anom)
    assert clusters == []
    assert mask.sum() == 0


def test_get_mrmaps_contours_filters_below_min_area():
    options = {'threshold': 95, 'segments': 1, 'window': 1, 'colorspace': 'RGB'}
    service = MRMapService(
        identifier=(255, 0, 0),
        min_area=100,  # very high so nothing passes
        max_area=0,
        aoi_radius=0,
        combine_aois=False,
        options=options,
    )
    pixel_anom = np.zeros((30, 30), dtype=bool)
    pixel_anom[10:15, 10:15] = True  # 25 pixels, below min_area
    mask, clusters = service._getMRMapsContours(pixel_anom)
    assert clusters == []


def test_build_aois_filters_max_area():
    options = {'threshold': 95, 'segments': 1, 'window': 5, 'colorspace': 'RGB'}
    service = MRMapService(
        identifier=(255, 0, 0),
        min_area=1,
        max_area=5,  # very low; 25 pixels should filter out
        aoi_radius=0,
        combine_aois=False,
        options=options,
    )
    pixel_anom = np.zeros((30, 30), dtype=bool)
    pixel_anom[10:15, 10:15] = True
    mask, clusters = service._getMRMapsContours(pixel_anom)
    aois, base_count = service._build_aois_from_clusters(clusters, (30, 30, 3))
    assert aois is None
    assert base_count is None


def test_build_aois_empty_cluster_list():
    options = {'threshold': 95, 'segments': 1, 'window': 3, 'colorspace': 'RGB'}
    service = MRMapService(
        identifier=(255, 0, 0),
        min_area=1,
        max_area=0,
        aoi_radius=0,
        combine_aois=False,
        options=options,
    )
    aois, base_count = service._build_aois_from_clusters([], (30, 30, 3))
    assert aois is None
    assert base_count is None


def test_add_confidence_scores_skips_aoi_without_pixels(mrmap_service):
    areas = [{'center': (10, 10), 'radius': 5, 'detected_pixels': []}]
    bin_counts = np.ones((50, 50), dtype=np.float32)

    result = mrmap_service._add_confidence_scores(areas, bin_counts, 95.0, 1.0)
    assert result[0]['confidence'] == 0.0
    assert result[0]['raw_score'] == 0.0
    assert result[0]['score_type'] == 'rarity'


def test_add_confidence_scores_ignores_pixels_outside_the_image(mrmap_service):
    areas = [{'center': (10, 10), 'radius': 5, 'detected_pixels': [(60, 10), (10, -1)]}]
    bin_counts = np.ones((50, 50), dtype=np.float32)

    result = mrmap_service._add_confidence_scores(areas, bin_counts, 95.0, 1.0)
    assert result[0]['confidence'] == 0.0


# ---------------------------------------------------------------------------
# Expansion options
# ---------------------------------------------------------------------------

def test_mrmap_service_reads_expansion_options():
    options = {
        'threshold': 95,
        'segments': 1,
        'window': 3,
        'colorspace': 'RGB',
        'threshold_expansion': 5,
        'hue_expansion': 15,
        'hue_expansion_sat_floor': 20,
        'hue_expansion_val_floor': 30,
    }
    service = MRMapService(
        identifier=(255, 0, 0),
        min_area=1,
        max_area=0,
        aoi_radius=0,
        combine_aois=False,
        options=options,
    )
    assert service.threshold_expansion == 5
    assert service.hue_expansion == 15
    # Percentages converted to 0-255 scale
    assert service.hue_expansion_sat_floor == _percent_to_u8(20)
    assert service.hue_expansion_val_floor == _percent_to_u8(30)


def test_mrmap_service_defaults_for_missing_expansion_options():
    options = {'threshold': 95, 'segments': 1, 'window': 3, 'colorspace': 'RGB'}
    service = MRMapService(
        identifier=(255, 0, 0),
        min_area=1,
        max_area=0,
        aoi_radius=0,
        combine_aois=False,
        options=options,
    )
    assert service.threshold_expansion == 0
    assert service.hue_expansion == 0
    assert service.hue_expansion_sat_floor == 0
    assert service.hue_expansion_val_floor == 0


# ---------------------------------------------------------------------------
# _apply_expansion
# ---------------------------------------------------------------------------

def _service_with_expansion(**opts):
    options = {
        'threshold': 95, 'segments': 1, 'window': 3, 'colorspace': 'RGB',
        **opts,
    }
    return MRMapService(
        identifier=(255, 0, 0),
        min_area=1,
        max_area=0,
        aoi_radius=0,
        combine_aois=False,
        options=options,
    )


def test_apply_expansion_empty_pixels_skipped():
    service = _service_with_expansion(threshold_expansion=10)
    aois = [{'center': (10, 10), 'detected_pixels': [], 'contour': []}]
    result_aois, mask = service._apply_expansion(aois, (50, 50, 3), None, None)
    assert mask.sum() == 0


def test_apply_expansion_derives_rect_from_contour():
    service = _service_with_expansion(threshold_expansion=10)
    aois = [{
        'center': (15, 15),
        'detected_pixels': [(10, 10), (20, 20)],
        'contour': [[5, 5], [25, 5], [25, 25], [5, 25]],
    }]
    expanded_bin_mask = np.zeros((50, 50), dtype=bool)
    expanded_bin_mask[5:25, 5:25] = True
    result_aois, mask = service._apply_expansion(aois, (50, 50, 3), expanded_bin_mask, None)
    assert mask.sum() > 0


def test_apply_expansion_without_contour_uses_pixel_bounds():
    service = _service_with_expansion(threshold_expansion=10)
    aois = [{
        'center': (10, 10),
        'detected_pixels': [(8, 8), (12, 12)],
        # No contour key
    }]
    expanded_bin_mask = np.ones((50, 50), dtype=bool)
    result_aois, mask = service._apply_expansion(aois, (50, 50, 3), expanded_bin_mask, None)
    assert mask.sum() > 0


def test_apply_expansion_hue_path():
    service = _service_with_expansion(hue_expansion=10)
    aois = [{
        'center': (10, 10),
        'detected_pixels': [(8, 8), (12, 12)],
        'contour': [[5, 5], [15, 5], [15, 15], [5, 15]],
    }]
    hsv_img = np.zeros((50, 50, 3), dtype=np.uint8)
    hsv_img[:, :] = [90, 200, 200]  # uniform saturated
    result_aois, mask = service._apply_expansion(aois, (50, 50, 3), None, hsv_img)
    assert mask.sum() > 0


def test_apply_expansion_preserves_area_and_pixels():
    service = _service_with_expansion(threshold_expansion=10)
    aois = [{
        'center': (10, 10),
        'detected_pixels': [(8, 8), (12, 12)],
        'contour': [[5, 5], [15, 5], [15, 15], [5, 15]],
    }]
    expanded_bin_mask = np.zeros((50, 50), dtype=bool)
    expanded_bin_mask[5:16, 5:16] = True
    result_aois, _ = service._apply_expansion(aois, (50, 50, 3), expanded_bin_mask, None)
    aoi = result_aois[0]
    assert 'detected_pixels' in aoi
    assert 'area' in aoi
    assert aoi['area'] > 0


def test_process_image_with_threshold_expansion_and_hue():
    service = _service_with_expansion(
        threshold_expansion=10, hue_expansion=10,
        hue_expansion_sat_floor=10, hue_expansion_val_floor=10,
    )
    img = np.random.randint(0, 255, (100, 100, 3), dtype=np.uint8)
    with tempfile.TemporaryDirectory() as tmpdir:
        full_path = os.path.join(tmpdir, "test.jpg")
        result = service.process_image(img, full_path, tmpdir, tmpdir)
    assert isinstance(result, AnalysisResult)


# ---------------------------------------------------------------------------
# Histogram equivalence: bincount fast path must reproduce np.histogramdd
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('colorspace', ['RGB', 'HSV', 'LAB'])
def test_histogram_matches_histogramdd(colorspace):
    """The fused-index bincount must equal the histogramdd it replaced."""
    rng = np.random.default_rng(42)
    img = rng.integers(0, 256, (120, 160, 3), dtype=np.uint8)
    if colorspace == 'HSV':
        img[:, :, 0] = rng.integers(0, 180, (120, 160), dtype=np.uint8)

    hist = Histogram(img, colorspace=colorspace)

    ch0_mapped, ch1_mapped, ch2_mapped = hist.quantize(img[:, :, 0], img[:, :, 1], img[:, :, 2])
    from algorithms.images.MRMap.services.MRMapService import NUMBER_OF_QUANTIZED_HISTOGRAM_BINS as B
    reference, _ = np.histogramdd(
        (ch0_mapped.ravel(), ch1_mapped.ravel(), ch2_mapped.ravel()),
        bins=(B,) * 3, range=((0, B),) * 3
    )

    assert hist.q_histogram.dtype == reference.dtype
    assert np.array_equal(hist.q_histogram, reference)


def test_bin_count_matches_direct_indexing():
    """The flat-gather lookup must equal 3D fancy indexing of the histogram."""
    rng = np.random.default_rng(7)
    img = rng.integers(0, 256, (80, 100, 3), dtype=np.uint8)
    hist = Histogram(img, colorspace='LAB')

    ch0, ch1, ch2 = img[:, :, 0], img[:, :, 1], img[:, :, 2]
    counts = hist.bin_count(ch0, ch1, ch2)

    q0 = hist.mapping_ch0[ch0]
    q1 = hist.mapping_ch1[ch1]
    q2 = hist.mapping_ch2[ch2]
    reference = hist.q_histogram[q0, q1, q2]

    assert counts.shape == reference.shape
    assert np.array_equal(counts, reference)
    # Every pixel's own bin contains at least itself
    assert (hist.bin_count(ch0, ch1, ch2) >= 1).all()


def test_bin_count_for_image_matches_bin_count():
    """The cached-index fast path must equal the general lookup."""
    rng = np.random.default_rng(9)
    img = rng.integers(0, 256, (60, 90, 3), dtype=np.uint8)
    hist = Histogram(img, colorspace='LAB')

    fast = hist.bin_count_for_image()
    general = hist.bin_count(img[:, :, 0], img[:, :, 1], img[:, :, 2])

    assert fast.shape == (60, 90)
    assert np.array_equal(fast, general)

# ---------------------------------------------------------------------------
# Windowed expansion equivalence: _apply_expansion must reproduce the old
# full-frame implementation exactly, including window-regrowth and cap cases.
# ---------------------------------------------------------------------------


def _reference_apply_expansion(service, areas_of_interest, img_shape, expanded_bin_mask, hsv_img):
    """The pre-windowing full-frame implementation, kept as the oracle."""
    h, w = int(img_shape[0]), int(img_shape[1])
    combined_mask = np.zeros((h, w), dtype=np.uint8)

    for aoi in areas_of_interest:
        original_pixels = aoi.get('detected_pixels') or []
        if not original_pixels:
            continue
        coords = np.asarray(original_pixels, dtype=np.int32)
        seed_mask = np.zeros((h, w), dtype=bool)
        seed_mask[coords[:, 1], coords[:, 0]] = True

        contour = aoi.get('contour') or []
        if contour:
            xs = [int(p[0]) for p in contour]
            ys = [int(p[1]) for p in contour]
            cluster_rect = [min(xs), min(ys), max(xs), max(ys)]
        else:
            cluster_rect = [int(coords[:, 0].min()), int(coords[:, 1].min()),
                            int(coords[:, 0].max()), int(coords[:, 1].max())]

        safety_cap = DetectionExpansion.compute_safety_cap(cluster_rect)

        selected = seed_mask
        if expanded_bin_mask is not None:
            threshold_selected = DetectionExpansion.expand_threshold_mrmap(
                expanded_bin_mask, cluster_rect, (h, w))
            selected = seed_mask | threshold_selected

        if hsv_img is not None and service.hue_expansion > 0:
            seed_hues = hsv_img[coords[:, 1], coords[:, 0], 0]
            mean_hue = DetectionExpansion.circular_mean_hue(seed_hues)
            if mean_hue is not None:
                hue_ok = DetectionExpansion.hue_distance_mask(
                    hsv_img, mean_hue, service.hue_expansion,
                    sat_floor=service.hue_expansion_sat_floor,
                    val_floor=service.hue_expansion_val_floor)
                flooded, cap_hit = DetectionExpansion.expand_hue_flood(selected, hue_ok, safety_cap)
                if not cap_hit:
                    selected = flooded

        ys2, xs2 = np.where(selected)
        if len(xs2) == 0:
            continue
        aoi['detected_pixels'] = np.stack([xs2, ys2], axis=1).tolist()
        aoi['area'] = int(round(DetectionExpansion.convex_hull_area_from_mask(selected)))
        combined_mask[selected] = 255

    return areas_of_interest, combined_mask


def _expansion_service(**overrides):
    options = {'threshold': 4, 'segments': 1, 'window': 5, 'colorspace': 'HSV',
               'threshold_expansion': 400, 'hue_expansion': 5,
               'hue_expansion_sat_floor': 35, 'hue_expansion_val_floor': 20}
    options.update(overrides)
    return MRMapService((255, 255, 0), 1, 0, 15, True, options)


def _aoi_from_pixels(pixels):
    coords = np.asarray(pixels, dtype=np.int32)
    xmin, ymin = int(coords[:, 0].min()), int(coords[:, 1].min())
    xmax, ymax = int(coords[:, 0].max()), int(coords[:, 1].max())
    return {
        'center': (int(coords[:, 0].mean()), int(coords[:, 1].mean())),
        'radius': 10,
        'area': len(pixels),
        'contour': [[xmin, ymin], [xmax, ymin], [xmax, ymax], [xmin, ymax]],
        'detected_pixels': [list(p) for p in pixels],
    }


def _assert_expansion_equivalent(service, aois, shape, expanded_bin_mask, hsv_img):
    import copy
    actual_aois = copy.deepcopy(aois)
    expected_aois = copy.deepcopy(aois)

    actual, actual_mask = service._apply_expansion(actual_aois, shape, expanded_bin_mask, hsv_img)
    expected, expected_mask = _reference_apply_expansion(
        service, expected_aois, shape, expanded_bin_mask, hsv_img)

    assert np.array_equal(actual_mask, expected_mask)
    for got, want in zip(actual, expected):
        assert sorted(map(tuple, got['detected_pixels'])) == sorted(map(tuple, want['detected_pixels']))
        assert got['area'] == want['area']


def test_windowed_expansion_matches_full_frame_locally():
    """A flood contained near the AOI must match the old full-frame result."""
    rng = np.random.default_rng(21)
    hsv = np.zeros((500, 700, 3), dtype=np.uint8)
    hsv[:, :, 0] = rng.integers(90, 140, (500, 700))  # background hues far from red
    hsv[:, :, 1] = 200
    hsv[:, :, 2] = 200
    # A red-ish patch around the seed for the hue flood to grab
    hsv[240:260, 340:365, 0] = 2
    seeds = [(350, 250), (351, 250), (350, 251)]
    aois = [_aoi_from_pixels(seeds)]

    bin_mask = np.zeros((500, 700), dtype=bool)
    bin_mask[245:255, 345:360] = True  # threshold expansion inside the rect area

    service = _expansion_service()
    _assert_expansion_equivalent(service, aois, hsv.shape, bin_mask, hsv)


def test_windowed_expansion_follows_long_ribbon_across_windows():
    """A hue-matching ribbon far longer than the initial window must be fully
    followed - the window regrows until the flood is contained."""
    hsv = np.zeros((400, 3000, 3), dtype=np.uint8)
    hsv[:, :, 0] = 120
    hsv[:, :, 1] = 200
    hsv[:, :, 2] = 200
    # Ribbon of seed-matching hue from x=100 to x=2900 at y=200
    hsv[199:202, 100:2900, 0] = 3
    seeds = [(150, 200), (151, 200)]
    aois = [_aoi_from_pixels(seeds)]

    service = _expansion_service()
    _assert_expansion_equivalent(service, aois, hsv.shape, None, hsv)

    # And the ribbon really was followed beyond the first window
    xs = [p[0] for p in aois and service._apply_expansion(
        [_aoi_from_pixels(seeds)], hsv.shape, None, hsv)[0][0]['detected_pixels']]
    assert max(xs) >= 2890


def test_windowed_expansion_cap_hit_matches_full_frame():
    """A hue region larger than the safety cap must trigger the cap in both
    implementations and keep the pre-hue selection."""
    hsv = np.zeros((600, 900, 3), dtype=np.uint8)
    hsv[:, :, 0] = 3       # the WHOLE image matches the seed hue
    hsv[:, :, 1] = 200
    hsv[:, :, 2] = 200
    seeds = [(450, 300), (451, 300)]
    aois = [_aoi_from_pixels(seeds)]

    service = _expansion_service()
    _assert_expansion_equivalent(service, aois, hsv.shape, None, hsv)


def test_windowed_expansion_at_image_corner():
    """Seeds at the frame corner: clamped windows must not distort results."""
    hsv = np.zeros((300, 300, 3), dtype=np.uint8)
    hsv[:, :, 0] = 120
    hsv[:, :, 1] = 200
    hsv[:, :, 2] = 200
    hsv[0:8, 0:8, 0] = 3
    seeds = [(1, 1), (2, 1)]
    aois = [_aoi_from_pixels(seeds)]

    service = _expansion_service()
    _assert_expansion_equivalent(service, aois, hsv.shape, None, hsv)


def test_windowed_threshold_expansion_connectivity_across_window_border():
    """Phase-B threshold connectivity that extends past the initial window
    must be followed via window regrowth."""
    shape = (400, 2600)
    bin_mask = np.zeros(shape, dtype=bool)
    # Rect area with expanded-threshold pixels, connected to a long tail
    bin_mask[195:206, 95:110] = True
    bin_mask[199:202, 110:2500] = True
    seeds = [(100, 200), (101, 200)]
    aois = [_aoi_from_pixels(seeds)]

    service = _expansion_service(hue_expansion=0)
    _assert_expansion_equivalent(service, aois, shape, bin_mask, None)


# ---------------------------------------------------------------------------
# Helpers for the behaviour tests below
# ---------------------------------------------------------------------------

def _make_service(threshold=100, segments=1, window=5, colorspace='RGB', min_area=10, max_area=0,
                  aoi_radius=15, combine=True, **extra):
    options = {'threshold': threshold, 'segments': segments, 'window': window, 'colorspace': colorspace}
    options.update(extra)
    return MRMapService((255, 0, 255), min_area, max_area, aoi_radius, combine, options)


def _process(service, img):
    """Run process_image in a temp dir; return (result, stored mask or None)."""
    import tifffile
    with tempfile.TemporaryDirectory() as tmpdir:
        input_dir = os.path.join(tmpdir, 'in')
        output_dir = os.path.join(tmpdir, 'out')
        os.makedirs(input_dir)
        result = service.process_image(img, os.path.join(input_dir, 'img.jpg'), input_dir, output_dir)
        mask = None
        if result.output_path:
            mask = tifffile.imread(os.path.join(output_dir, result.output_path))
            mask = mask[0] if mask.ndim == 3 else mask
    return result, mask


def _background(height, width, color=(50, 120, 70)):
    """A single-color image: one histogram bin, never rare."""
    return np.full((height, width, 3), color, dtype=np.uint8)


def _unique_color_block(img, y, x, rows, cols):
    """Paint a block in which every pixel has a color no other pixel has."""
    k = 0
    for dy in range(rows):
        for dx in range(cols):
            img[y + dy, x + dx] = (250 - 10 * (k % 6), 5 + 10 * (k // 6), 250)
            k += 1


def _reference_window_clusters(pixel_anom, window, min_area):
    """Brute-force oracle: flood through pixels at most `window` apart."""
    flagged = set(map(tuple, np.argwhere(pixel_anom)))
    clusters = []
    while flagged:
        stack = [flagged.pop()]
        members = []
        while stack:
            y, x = stack.pop()
            members.append((x, y))
            for dy in range(-window, window + 1):
                for dx in range(-window, window + 1):
                    neighbour = (y + dy, x + dx)
                    if neighbour in flagged:
                        flagged.remove(neighbour)
                        stack.append(neighbour)
        if len(members) >= min_area:
            clusters.append(frozenset(members))
    return set(clusters)


# ---------------------------------------------------------------------------
# Segments: each segment has its own histogram
# ---------------------------------------------------------------------------

def _two_region_scene():
    """Left half red; right half green with a 12 px red patch.

    Red fills half the frame, so over the whole image it is common. Inside
    the right-hand segment it is 12 pixels.
    """
    img = _background(3000, 4000)        # 12MP: one pixel counts as 4
    img[:, :2000] = (0, 0, 255)
    img[1500:1503, 3000:3004] = (0, 0, 255)
    return img


def test_one_segment_compares_colors_across_the_whole_image():
    result, _ = _process(_make_service(threshold=200, segments=1), _two_region_scene())
    assert result.error_message is None
    assert not result.areas_of_interest


def test_more_segments_find_colors_that_are_only_locally_rare():
    result, _ = _process(_make_service(threshold=200, segments=2), _two_region_scene())
    assert result.error_message is None
    assert len(result.areas_of_interest) == 1
    pixels = result.areas_of_interest[0]['detected_pixels']
    assert len(pixels) == 12
    assert all(3000 <= x <= 3003 and 1500 <= y <= 1502 for x, y in pixels)


@pytest.mark.parametrize('segments', [2, 4, 6, 9, 16, 25, 36])
def test_segmented_bin_counts_match_per_segment_histograms(segments):
    rng = np.random.default_rng(segments)
    img = rng.integers(0, 256, (97, 131, 3), dtype=np.uint8)
    service = _make_service(segments=segments)

    counts = service._normalized_bin_counts(img, scale=2.0)

    assert counts.shape == (97, 131)
    rows, cols = service._get_rows_cols_from_segments(segments)
    row_height, col_width = int(np.ceil(97 / rows)), int(np.ceil(131 / cols))
    for r in range(rows):
        for c in range(cols):
            y0, x0 = r * row_height, c * col_width
            piece = img[y0:y0 + row_height, x0:x0 + col_width]
            expected = Histogram(piece, 'RGB').bin_count_for_image() * 2.0
            assert np.array_equal(counts[y0:y0 + row_height, x0:x0 + col_width], expected)


def test_single_segment_bin_counts_match_whole_image_histogram():
    rng = np.random.default_rng(3)
    img = rng.integers(0, 256, (40, 60, 3), dtype=np.uint8)
    counts = _make_service(segments=1)._normalized_bin_counts(img, scale=3.0)
    assert np.array_equal(counts, Histogram(img, 'RGB').bin_count_for_image() * 3.0)


def test_segment_grid_finer_than_image_falls_back_to_whole_image():
    rng = np.random.default_rng(5)
    img = rng.integers(0, 256, (7, 7, 3), dtype=np.uint8)   # a 6x6 grid leaves empty pieces
    counts = _make_service(segments=36)._normalized_bin_counts(img, scale=1.0)
    assert np.array_equal(counts, Histogram(img, 'RGB').bin_count_for_image())


@pytest.mark.parametrize('value, expected', [(4, 4), ('9', 9), (0, 1), (-3, 1), (None, 1), ('', 1), ('many', 1)])
def test_segments_option_is_normalized(value, expected):
    assert _make_service(segments=value).segments == expected


def test_segments_option_may_be_absent():
    service = MRMapService((255, 0, 255), 10, 0, 15, True, {'threshold': 100, 'window': 5})
    assert service.segments == 1


# ---------------------------------------------------------------------------
# Threshold floor: a threshold no pixel can meet must not silently find nothing
# ---------------------------------------------------------------------------

def test_threshold_below_floor_still_finds_once_only_colors():
    # 400x300: one pixel counts as 400 reference pixels, above the slider's
    # maximum of 200, so no threshold the UI offers could flag anything.
    img = _background(300, 400)
    _unique_color_block(img, 100, 100, 3, 4)
    for threshold in (1, 10, 100, 200):
        result, _ = _process(_make_service(threshold=threshold), img)
        assert result.error_message is None
        assert len(result.areas_of_interest) == 1, f"threshold {threshold}"
        assert len(result.areas_of_interest[0]['detected_pixels']) == 12


def test_threshold_below_floor_flags_only_once_only_colors():
    img = _background(300, 400)
    img[50:53, 50:54] = (0, 0, 255)          # 12 px of ONE color: not once-only
    _unique_color_block(img, 100, 100, 3, 4)
    result, _ = _process(_make_service(threshold=10), img)
    assert len(result.areas_of_interest) == 1
    assert all(100 <= x <= 103 and 100 <= y <= 102 for x, y in result.areas_of_interest[0]['detected_pixels'])


def test_effective_threshold_is_unchanged_above_the_floor():
    assert _make_service(threshold=100)._effective_threshold(scale=4.0) == 100


def test_effective_threshold_sits_just_above_the_floor_when_below_it():
    effective = _make_service(threshold=10)._effective_threshold(scale=64.0)
    assert 64.0 < effective < 64.0 + 1e-6    # admits a count of 1 (64.0), not 2 (128.0)


def test_threshold_floor_warning_is_logged_once_per_setting(monkeypatch):
    from algorithms.images.MRMap.services import MRMapService as module
    monkeypatch.setattr(module, '_floor_warnings_logged', set())

    warnings = []
    for _ in range(3):   # one service per image, as AnalyzeService creates them
        service = _make_service(threshold=10)
        monkeypatch.setattr(service.logger, 'warning', warnings.append)
        service._effective_threshold(scale=64.0)
    assert len(warnings) == 1
    assert 'threshold 10' in warnings[0]

    service = _make_service(threshold=20)
    monkeypatch.setattr(service.logger, 'warning', warnings.append)
    service._effective_threshold(scale=64.0)
    assert len(warnings) == 2


def test_threshold_above_floor_logs_nothing(monkeypatch):
    service = _make_service(threshold=100)
    warnings = []
    monkeypatch.setattr(service.logger, 'warning', warnings.append)
    service._effective_threshold(scale=4.0)
    assert warnings == []


# ---------------------------------------------------------------------------
# Confidence: absolute, not relative to the other detections in the image
# ---------------------------------------------------------------------------

def _blob_scene(*blobs):
    """12MP background (one pixel counts as 4) with single-color blobs."""
    img = _background(3000, 4000)
    for (y, x, rows, cols, color) in blobs:
        img[y:y + rows, x:x + cols] = color
    return img


RED_16PX = (1500, 2000, 4, 4, (0, 0, 255))      # 16 px -> normalized count 64
BLUE_45PX = (500, 500, 5, 9, (255, 0, 0))       # 45 px -> normalized count 180


def test_lone_detection_has_a_meaningful_confidence():
    result, _ = _process(_make_service(threshold=200), _blob_scene(RED_16PX))
    aoi = result.areas_of_interest[0]
    assert aoi['raw_score'] == 64.0
    # (200 - 64) / (200 - 4)
    assert aoi['confidence'] == pytest.approx(69.4, abs=0.05)


def test_confidence_does_not_depend_on_other_detections():
    alone, _ = _process(_make_service(threshold=200), _blob_scene(BLUE_45PX))
    together, _ = _process(_make_service(threshold=200), _blob_scene(BLUE_45PX, RED_16PX))

    blue_alone = alone.areas_of_interest[0]
    blue_together = next(a for a in together.areas_of_interest if a['area'] == 45)
    red_together = next(a for a in together.areas_of_interest if a['area'] == 16)

    assert blue_alone['confidence'] == blue_together['confidence'] == pytest.approx(10.2, abs=0.05)
    assert red_together['confidence'] > blue_together['confidence']


def test_once_only_colors_score_full_confidence():
    img = _background(3000, 4000)
    _unique_color_block(img, 1000, 1000, 3, 4)
    result, _ = _process(_make_service(threshold=200), img)
    assert result.areas_of_interest[0]['confidence'] == 100.0


def test_confidence_is_full_when_threshold_sits_on_the_floor(mrmap_service):
    floor = 64.0
    threshold = float(np.nextafter(floor, np.inf))
    bin_counts = np.full((20, 20), floor)
    areas = [{'detected_pixels': [(x, 5) for x in range(11)]}]   # mean of 11 values: not exact
    result = mrmap_service._add_confidence_scores(areas, bin_counts, threshold, floor)
    assert result[0]['confidence'] == 100.0


def test_confidence_is_clamped_to_its_range(mrmap_service):
    bin_counts = np.zeros((10, 10))
    bin_counts[0, 0] = 500.0   # above the threshold (e.g. an expanded pixel)
    bin_counts[1, 1] = 0.5     # below the floor
    areas = [{'detected_pixels': [(0, 0)]}, {'detected_pixels': [(1, 1)]}]
    result = mrmap_service._add_confidence_scores(areas, bin_counts, 100.0, 4.0)
    assert [a['confidence'] for a in result] == [0.0, 100.0]


def test_confidence_is_a_plain_float(mrmap_service):
    bin_counts = np.full((10, 10), 20.0, dtype=np.float32)
    result = mrmap_service._add_confidence_scores([{'detected_pixels': [(1, 1)]}], bin_counts, 100.0, 4.0)
    assert type(result[0]['confidence']) is float
    assert type(result[0]['raw_score']) is float


# ---------------------------------------------------------------------------
# Mask: nothing from a cluster that was filtered out
# ---------------------------------------------------------------------------

def test_cluster_over_max_area_is_left_out_of_the_mask():
    service = _make_service(min_area=1, max_area=20, combine=False, window=1)
    pixel_anom = np.zeros((60, 60), dtype=bool)
    pixel_anom[10:14, 10:14] = True      # 16 px: kept
    pixel_anom[40:46, 40:46] = True      # 36 px: over max_area

    mask, clusters = service._getMRMapsContours(pixel_anom)

    assert len(clusters) == 1
    assert int(np.count_nonzero(mask)) == 16
    assert not mask[40:46, 40:46].any()


def test_stored_mask_holds_exactly_the_aoi_pixels():
    img = _blob_scene(RED_16PX)
    k = 0
    for dy in range(6):                  # 36 px cluster of three rare colors: over max_area
        for dx in range(6):
            img[400 + dy, 400 + dx] = [(255, 0, 0), (255, 255, 0), (255, 0, 255)][k % 3]
            k += 1

    result, mask = _process(_make_service(threshold=200, max_area=20, combine=False), img)

    assert len(result.areas_of_interest) == 1
    aoi_pixels = {tuple(p) for a in result.areas_of_interest for p in a['detected_pixels']}
    mask_pixels = {(int(x), int(y)) for y, x in np.argwhere(mask > 0)}
    assert mask_pixels == aoi_pixels
    assert len(mask_pixels) == 16


# ---------------------------------------------------------------------------
# Window clustering: the labelling must reproduce pixel-by-pixel linking
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('window', [0, 1, 2, 3, 4, 5, 6, 10])
@pytest.mark.parametrize('density', [0.01, 0.05, 0.3])
def test_window_clusters_match_brute_force_linking(window, density):
    rng = np.random.default_rng(int(window * 100 + density * 1000))
    pixel_anom = rng.random((70, 90)) < density
    # Pixels on every border, where the grown squares are clipped
    pixel_anom[0, ::7] = pixel_anom[-1, ::5] = True
    pixel_anom[::6, 0] = pixel_anom[::4, -1] = True
    service = _make_service(window=window, min_area=3)

    clusters = service._window_clusters(pixel_anom)

    got = {frozenset(map(tuple, c['pixels'].tolist())) for c in clusters}
    assert got == _reference_window_clusters(pixel_anom, window, min_area=3)
    for c in clusters:
        xs, ys = c['pixels'][:, 0], c['pixels'][:, 1]
        assert c['rect'] == [xs.min(), ys.min(), xs.max(), ys.max()]


def test_window_links_at_exactly_the_window_distance():
    for window in (1, 2, 5):
        service = _make_service(window=window, min_area=1)
        near = np.zeros((40, 40), dtype=bool)
        near[10, 10] = near[10 + window, 10 + window] = True
        far = np.zeros((40, 40), dtype=bool)
        far[10, 10] = far[10, 10 + window + 1] = True
        assert len(service._window_clusters(near)) == 1
        assert len(service._window_clusters(far)) == 2


def test_window_clusters_drop_groups_below_min_area():
    service = _make_service(window=1, min_area=5)
    pixel_anom = np.zeros((30, 30), dtype=bool)
    pixel_anom[2:4, 2:4] = True          # 4 px
    pixel_anom[20:22, 20:23] = True      # 6 px
    clusters = service._window_clusters(pixel_anom)
    assert [len(c['pixels']) for c in clusters] == [6]


# ---------------------------------------------------------------------------
# AOI fields must survive the XML round trip (str() then literal_eval)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('combine', [False, True])
def test_aoi_geometry_is_plain_python_and_reloadable(combine):
    from ast import literal_eval
    img = _blob_scene(RED_16PX)
    result, _ = _process(_make_service(threshold=200, combine=combine), img)
    aoi = result.areas_of_interest[0]

    assert all(type(v) is int for point in aoi['contour'] for v in point)
    assert literal_eval(str(aoi['contour'])) == aoi['contour']
    assert literal_eval(str(aoi['center'])) == aoi['center']
    assert literal_eval(str(aoi['detected_pixels'])) == aoi['detected_pixels']
    assert type(aoi['area']) is int and type(aoi['radius']) is int


# ---------------------------------------------------------------------------
# Expansion: geometry follows the pixels, and max_area still holds
# ---------------------------------------------------------------------------

def _tarp_scene():
    """An 80x80 orange tarp (6400 px, never rare) with a 12 px rare fringe
    of the same hue on its left edge."""
    img = _background(3000, 4000)
    img[1500:1580, 2000:2080] = (0, 128, 255)
    img[1500:1512, 1999:2000] = (40, 150, 255)
    return img


def _hue_expansion_options():
    return dict(hue_expansion=DetectionExpansion.DEFAULT_HUE_EXPANSION,
                hue_expansion_sat_floor=DetectionExpansion.DEFAULT_HUE_EXPANSION_SAT_FLOOR_PCT,
                hue_expansion_val_floor=DetectionExpansion.DEFAULT_HUE_EXPANSION_VAL_FLOOR_PCT)


def test_expanded_aoi_circle_and_rect_enclose_the_expanded_pixels():
    result, mask = _process(_make_service(threshold=200, **_hue_expansion_options()), _tarp_scene())
    aoi = result.areas_of_interest[0]
    pixels = np.asarray(aoi['detected_pixels'])

    assert len(pixels) == 6412          # the fringe plus the whole tarp
    cx, cy = aoi['center']
    assert np.hypot(pixels[:, 0] - cx, pixels[:, 1] - cy).max() <= aoi['radius']
    assert aoi['contour'] == [[1999, 1500], [2079, 1500], [2079, 1579], [1999, 1579]]
    assert aoi['area'] >= len(pixels)
    assert int(np.count_nonzero(mask)) == len(pixels)
    # Confidence still describes the original detection, not the tarp
    assert aoi['raw_score'] == 48.0


def test_expansion_past_max_area_keeps_the_original_detection():
    plain, _ = _process(_make_service(threshold=200, max_area=500), _tarp_scene())
    expanded, mask = _process(
        _make_service(threshold=200, max_area=500, **_hue_expansion_options()), _tarp_scene())

    assert len(expanded.areas_of_interest) == 1
    assert expanded.areas_of_interest == plain.areas_of_interest
    assert expanded.areas_of_interest[0]['area'] == 12
    assert int(np.count_nonzero(mask)) == 12


def test_expansion_within_max_area_is_applied():
    result, _ = _process(
        _make_service(threshold=200, max_area=10000, **_hue_expansion_options()), _tarp_scene())
    assert len(result.areas_of_interest[0]['detected_pixels']) == 6412


def test_enabling_expansion_changes_nothing_when_there_is_nothing_to_add():
    img = _blob_scene(RED_16PX)
    plain, plain_mask = _process(_make_service(threshold=200), img)
    expanded, expanded_mask = _process(
        _make_service(threshold=200, threshold_expansion=DetectionExpansion.DEFAULT_THRESHOLD_EXPANSION,
                      **_hue_expansion_options()), img)

    assert expanded.areas_of_interest == plain.areas_of_interest
    assert expanded.areas_of_interest[0]['area'] == 16
    assert np.array_equal(expanded_mask, plain_mask)


def test_apply_expansion_keeps_unexpanded_aoi_pixels_in_the_mask():
    service = _make_service(min_area=1, combine=False, threshold_expansion=10)
    aoi = _aoi_from_pixels([(10, 10), (11, 10)])
    original = dict(aoi)
    expanded_bin_mask = np.zeros((50, 50), dtype=bool)   # nothing qualifies

    result, mask = service._apply_expansion([aoi], (50, 50, 3), expanded_bin_mask, None)

    assert result[0] == original
    assert mask[10, 10] == 255 and mask[10, 11] == 255
    assert int(np.count_nonzero(mask)) == 2


# ---------------------------------------------------------------------------
# HSV quantization
# ---------------------------------------------------------------------------

def test_hsv_dark_noise_is_not_scattered_over_hue_and_saturation_bins():
    rng = np.random.default_rng(3)
    patch = rng.integers(0, 10, (40, 50, 3)).astype(np.uint8)     # near-black sensor noise
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    hist = Histogram(hsv, 'HSV')
    h_bin, s_bin, v_bin = hist.quantize(hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2])
    assert not h_bin.any() and not s_bin.any()
    assert len(np.unique(v_bin)) == 1


def test_hsv_shadow_patch_is_not_reported_as_rare_colors():
    rng = np.random.default_rng(3)
    img = _background(3000, 4000)
    img[1000:1040, 1000:1050] = rng.integers(0, 10, (40, 50, 3)).astype(np.uint8)
    for colorspace in ('RGB', 'LAB', 'HSV'):
        result, _ = _process(_make_service(threshold=100, colorspace=colorspace), img)
        assert result.error_message is None
        assert not result.areas_of_interest, colorspace


def test_hsv_gray_pixels_lose_hue_but_keep_saturation():
    hist = Histogram(np.zeros((1, 1, 3), dtype=np.uint8), 'HSV')
    hue = np.array([[10, 90, 170]], dtype=np.uint8)
    saturation = np.array([[15, 15, 15]], dtype=np.uint8)     # chroma 200 * 15 / 255 = 11
    value = np.array([[200, 200, 200]], dtype=np.uint8)
    h_bin, s_bin, _ = hist.quantize(hue, saturation, value)
    assert len(np.unique(h_bin)) == 1
    assert (s_bin == hist.mapping_ch1[15]).all()


def test_hsv_dark_pixels_with_color_keep_hue_and_saturation():
    hist = Histogram(np.zeros((1, 1, 3), dtype=np.uint8), 'HSV')
    hue = np.array([[20, 120]], dtype=np.uint8)               # orange, blue
    saturation = np.array([[220, 220]], dtype=np.uint8)       # chroma 45 * 220 / 255 = 38
    value = np.array([[45, 45]], dtype=np.uint8)              # dark, but clearly colored
    h_bin, s_bin, _ = hist.quantize(hue, saturation, value)
    assert h_bin[0, 0] != h_bin[0, 1]
    assert (s_bin == hist.mapping_ch1[220]).all()


def test_hsv_red_is_not_split_at_the_hue_seam():
    hist = Histogram(np.zeros((1, 1, 3), dtype=np.uint8), 'HSV')
    # Hue wraps at red: 177-179 and 0-3 are neighbours
    assert len(set(hist.mapping_ch0[[177, 178, 179, 0, 1, 2, 3]].tolist())) == 1
    # Every hue bin still gets used, and none is wider than the others by more than a step
    counts = np.bincount(hist.mapping_ch0[:180], minlength=26)
    assert len(counts) == 26 and counts.min() >= 6 and counts.max() <= 7


def test_hsv_noisy_red_object_lands_in_one_hue_bin():
    img = _background(3000, 4000)
    rng = np.random.default_rng(11)
    # Saturated red whose hue jitters across the 179/0 seam
    patch = np.zeros((20, 20, 3), dtype=np.uint8)
    patch[:, :, 0] = rng.choice([178, 179, 0, 1, 2], (20, 20))
    patch[:, :, 1] = 230
    patch[:, :, 2] = 230
    img[100:120, 100:120] = cv2.cvtColor(patch, cv2.COLOR_HSV2BGR)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    hist = Histogram(hsv, 'HSV')
    h_bin, _, _ = hist.quantize(hsv[100:120, 100:120, 0], hsv[100:120, 100:120, 1], hsv[100:120, 100:120, 2])
    assert len(np.unique(h_bin)) == 1


# ---------------------------------------------------------------------------
# Input formats and failures
# ---------------------------------------------------------------------------

def _format_scene():
    img = _background(300, 400)
    _unique_color_block(img, 100, 100, 3, 4)
    return img


@pytest.mark.parametrize('colorspace', ['RGB', 'LAB', 'HSV'])
def test_bgra_image_is_processed_like_bgr(colorspace):
    bgr = _format_scene()
    bgra = np.dstack([bgr, np.full(bgr.shape[:2], 255, dtype=np.uint8)])
    expected, _ = _process(_make_service(colorspace=colorspace), bgr)
    result, _ = _process(_make_service(colorspace=colorspace), bgra)
    assert result.error_message is None
    assert result.areas_of_interest == expected.areas_of_interest


@pytest.mark.parametrize('colorspace', ['RGB', 'LAB', 'HSV'])
@pytest.mark.parametrize('shape', ['2d', 'single_channel'])
def test_grayscale_image_is_processed(colorspace, shape):
    gray = np.full((300, 400), 90, dtype=np.uint8)
    gray[100:103, 100:104] = np.arange(12, dtype=np.uint8).reshape(3, 4) * 20 + 10   # 12 distinct levels
    img = gray if shape == '2d' else gray[:, :, None]
    result, _ = _process(_make_service(colorspace=colorspace, min_area=5), img)
    assert result.error_message is None
    assert len(result.areas_of_interest) == 1


@pytest.mark.parametrize('colorspace', ['RGB', 'LAB', 'HSV'])
def test_sixteen_bit_image_is_refused_with_a_clear_message(colorspace, monkeypatch):
    service = _make_service(colorspace=colorspace)
    errors = []
    monkeypatch.setattr(service.logger, 'error', errors.append)
    img = _format_scene().astype(np.uint16) * 257

    result = service.process_image(img, '/photos/flight1/DJI_0001.tif', '/photos', '/out')

    assert result.areas_of_interest is None
    assert '8-bit' in result.error_message and 'uint16' in result.error_message
    assert len(errors) == 1
    assert '/photos/flight1/DJI_0001.tif' in errors[0]


def test_failure_is_logged_with_the_image_path(mrmap_service, monkeypatch):
    errors = []
    monkeypatch.setattr(mrmap_service.logger, 'error', errors.append)
    result = mrmap_service.process_image(None, '/fake/path.jpg', '/in', '/out')
    assert result.error_message == 'MRMap received no image data'
    assert len(errors) == 1 and '/fake/path.jpg' in errors[0]


def test_unsupported_channel_count_is_refused():
    result = _make_service().process_image(np.zeros((10, 10, 2), dtype=np.uint8), '/a.png', '/', '/out')
    assert 'shape' in result.error_message
