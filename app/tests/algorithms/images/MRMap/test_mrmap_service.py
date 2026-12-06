import pytest
import numpy as np
import cv2
import tempfile
import os
from collections import deque
from unittest.mock import MagicMock
from algorithms.images.MRMap.services.MRMapService import (
    MRMapService, Histogram, BinCountTable, REFERENCE_PIXEL_COUNT, _percent_to_u8)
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


def _two_color_image(rare_pixels, shape=(100, 100), background=(10, 10, 10), rare=(250, 250, 250)):
    """A uniform image with the given (x, y) pixels set to a second color."""
    img = np.empty(shape + (3,), dtype=np.uint8)
    img[:, :] = background
    for x, y in rare_pixels:
        img[y, x] = rare
    return img


def _bin_counts(img, rows=1, cols=1, scale=1.0, colorspace='RGB'):
    return BinCountTable.build(Histogram(img, colorspace), rows, cols, scale)


def test_add_confidence_scores(mrmap_service):
    """Test adding confidence scores to AOIs."""
    pixels = [(45, 45), (46, 46), (47, 47)]
    areas_of_interest = [
        {
            'center': (50, 50),
            'radius': 10,
            'detected_pixels': pixels
        }
    ]

    # Three pixels share the rare color: bin count 3 against a limit of 100
    bin_counts = _bin_counts(_two_color_image(pixels))

    result = mrmap_service._add_confidence_scores(areas_of_interest, bin_counts, 100.0)

    assert len(result) == 1
    assert result[0]['score_type'] == 'rarity'
    assert result[0]['score_method'] == 'mean'
    assert result[0]['raw_score'] == 3.0
    # Between a single-pixel color (count 1 -> 100) and the limit (100 -> 0)
    assert result[0]['confidence'] == pytest.approx((100 - 3) / (100 - 1) * 100, abs=0.05)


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
# Rectangle helpers
# ---------------------------------------------------------------------------

def test_first_overlapping_separated():
    rects = np.array([[0, 0, 5, 5]])
    assert MRMapService._first_overlapping(rects, (10, 10, 15, 15)) is None


def test_first_overlapping_touching():
    # Corner touching still counts as overlap (inclusive bounds)
    rects = np.array([[0, 0, 5, 5]])
    assert MRMapService._first_overlapping(rects, (5, 5, 10, 10)) == 0


def test_first_overlapping_contained():
    rects = np.array([[0, 0, 10, 10]])
    assert MRMapService._first_overlapping(rects, (2, 2, 4, 4)) == 0


def test_first_overlapping_returns_the_earliest_match():
    # Both the second and third rectangles overlap; the earlier one wins,
    # which is what makes the merge order the scan order
    rects = np.array([[50, 50, 60, 60], [0, 0, 10, 10], [5, 5, 20, 20]])
    assert MRMapService._first_overlapping(rects, (8, 8, 9, 9)) == 1


def test_first_overlapping_with_no_rectangles():
    assert MRMapService._first_overlapping(np.empty((0, 4), dtype=np.int64), (0, 0, 1, 1)) is None


def test_overlapping_clusters_merge_into_one_rectangle():
    """Two separate components whose bounding rectangles overlap become one
    cluster spanning both."""
    service = MRMapService((255, 0, 0), 1, 0, 0, False, {'window': 1})
    pixel_anom = np.zeros((40, 40), dtype=bool)
    # An L whose bounding rect is [0..10, 0..10], and a dot inside that rect
    # but more than one pixel away from the L itself
    pixel_anom[0, 0:11] = True
    pixel_anom[0:11, 0] = True
    pixel_anom[6, 6] = True

    mask, clusters = service._getMRMapsContours(pixel_anom)

    assert len(clusters) == 1
    assert clusters[0]['rect'] == [0, 0, 10, 10]
    assert len(clusters[0]['pixels']) == int(pixel_anom.sum())
    assert np.array_equal(mask > 0, pixel_anom)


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


def test_process_image_logs_which_file_and_algorithm_failed(mrmap_service):
    """A bare str(e) in the results XML says a frame failed but not which
    frame or which algorithm, which is unusable on a folder of thousands.
    """
    mrmap_service.logger = MagicMock()

    result = mrmap_service.process_image(None, "/fake/path.jpg", "/in", "/out")

    assert result.error_message is not None
    assert mrmap_service.logger.error.called
    logged = " ".join(
        str(call.args[0]) for call in mrmap_service.logger.error.call_args_list)
    assert "/fake/path.jpg" in logged
    assert "MRMap" in logged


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
    bin_counts = _bin_counts(_two_color_image([(10, 10)], shape=(50, 50)))

    result = mrmap_service._add_confidence_scores(areas, bin_counts, 100.0)
    assert result[0]['confidence'] == 0.0
    assert result[0]['score_type'] == 'rarity'


def test_add_confidence_scores_ignores_out_of_bounds_pixels(mrmap_service):
    areas = [{'center': (10, 10), 'radius': 5, 'detected_pixels': [(500, 500)]}]
    bin_counts = _bin_counts(_two_color_image([(10, 10)], shape=(50, 50)))

    result = mrmap_service._add_confidence_scores(areas, bin_counts, 100.0)
    assert result[0]['confidence'] == 0.0


def test_confidence_of_a_lone_detection_reflects_its_rarity(mrmap_service):
    """Scores used to be min-max normalised over the image's own detections,
    so the only detection in an image scored 0.0 however rare its color was."""
    pixels = [(20, 20)]
    areas = [{'center': (20, 20), 'radius': 5, 'detected_pixels': pixels}]
    bin_counts = _bin_counts(_two_color_image(pixels))

    result = mrmap_service._add_confidence_scores(areas, bin_counts, 100.0)

    # A color found in exactly one pixel is the rarest a detection can be
    assert result[0]['confidence'] == 100.0


def test_confidence_does_not_depend_on_other_detections(mrmap_service):
    """The same object must score the same whatever else is in the image:
    a per-image ranking made confidence incomparable between images."""
    target = [(20, 20), (21, 20), (22, 20), (20, 21), (21, 21)]

    alone = _two_color_image(target, shape=(100, 100))
    with_company = alone.copy()
    with_company[70:72, 70:90] = (10, 250, 10)   # 40 pixels of a third color
    with_company[5, 5] = (250, 10, 10)           # and a one-pixel fourth

    scores = []
    for img in (alone, with_company):
        areas = [{'center': (21, 20), 'radius': 5, 'detected_pixels': list(target)}]
        result = mrmap_service._add_confidence_scores(areas, _bin_counts(img), 100.0)
        scores.append(result[0]['confidence'])

    assert scores[0] == scores[1]
    assert 0.0 < scores[0] < 100.0


def test_confidence_orders_detections_by_rarity(mrmap_service):
    rare = [(10, 10), (11, 10)]
    common = [(60 + i, 60) for i in range(30)]
    img = _two_color_image(rare)
    for x, y in common:
        img[y, x] = (10, 250, 10)
    areas = [
        {'center': (10, 10), 'radius': 5, 'detected_pixels': rare},
        {'center': (75, 60), 'radius': 20, 'detected_pixels': common},
    ]

    result = mrmap_service._add_confidence_scores(areas, _bin_counts(img), 100.0)

    assert result[0]['confidence'] > result[1]['confidence'] > 0.0
    assert result[0]['raw_score'] == 2.0
    assert result[1]['raw_score'] == 30.0


def test_confidence_is_clipped_and_json_friendly(mrmap_service):
    """A color at or above the limit scores 0, never negative, and the
    stored values are plain Python floats (they are written to XML)."""
    pixels = [(x, 50) for x in range(40)]
    areas = [{'center': (20, 50), 'radius': 20, 'detected_pixels': pixels}]

    result = mrmap_service._add_confidence_scores(areas, _bin_counts(_two_color_image(pixels)), 30.0)

    assert result[0]['confidence'] == 0.0
    assert type(result[0]['confidence']) is float
    assert type(result[0]['raw_score']) is float


def test_process_image_scores_a_lone_detection_above_zero():
    """End to end: one rare object in an otherwise uniform image."""
    service = MRMapService((255, 0, 0), 1, 0, 5, True,
                           {'threshold': 100, 'window': 5, 'colorspace': 'RGB'})
    img = np.empty((1000, 1200, 3), dtype=np.uint8)
    img[:, :] = (40, 90, 40)
    # 1.2 MP normalises one pixel to a count of 40, so a two-pixel color
    # (count 80) is under a threshold of 100
    img[500, 600:602] = (240, 60, 200)

    with tempfile.TemporaryDirectory() as tmpdir:
        result = service.process_image(img, os.path.join(tmpdir, 'a.jpg'), tmpdir, tmpdir)

    assert result.error_message is None
    assert len(result.areas_of_interest) == 1
    aoi = result.areas_of_interest[0]
    assert aoi['raw_score'] == 80.0
    assert aoi['confidence'] == pytest.approx((100 - 80) / (100 - 40) * 100, abs=0.05)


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
    mask = service._apply_expansion(aois, (50, 50, 3), None, None)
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
    mask = service._apply_expansion(aois, (50, 50, 3), expanded_bin_mask, None)
    assert mask.sum() > 0


def test_apply_expansion_without_contour_uses_pixel_bounds():
    service = _service_with_expansion(threshold_expansion=10)
    aois = [{
        'center': (10, 10),
        'detected_pixels': [(8, 8), (12, 12)],
        # No contour key
    }]
    expanded_bin_mask = np.ones((50, 50), dtype=bool)
    mask = service._apply_expansion(aois, (50, 50, 3), expanded_bin_mask, None)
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
    mask = service._apply_expansion(aois, (50, 50, 3), None, hsv_img)
    assert mask.sum() > 0


def test_apply_expansion_is_display_only():
    """The expansion fills the mask the viewer highlights; the AOI keeps its
    detected pixels and area, so filters and everything downstream see the
    detection itself."""
    service = _service_with_expansion(threshold_expansion=10)
    aois = [{
        'center': (10, 10),
        'area': 2,
        'detected_pixels': [(8, 8), (12, 12)],
        'contour': [[5, 5], [15, 5], [15, 15], [5, 15]],
    }]
    before = [dict(aoi) for aoi in aois]
    expanded_bin_mask = np.zeros((50, 50), dtype=bool)
    expanded_bin_mask[5:16, 5:16] = True

    mask = service._apply_expansion(aois, (50, 50, 3), expanded_bin_mask, None)

    assert aois == before
    assert (mask[5:16, 5:16] == 255).all()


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

    ch0_mapped = hist.mapping_ch0[img[:, :, 0]]
    ch1_mapped = hist.mapping_ch1[img[:, :, 1]]
    ch2_mapped = hist.mapping_ch2[img[:, :, 2]]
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
# full-frame implementation's expanded pixels exactly, including
# window-regrowth and cap cases.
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
            # On a cap hit the in-rectangle selection comes back on its own
            threshold_selected, _ = DetectionExpansion.expand_threshold_mrmap(
                expanded_bin_mask, cluster_rect, (h, w), safety_cap)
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

        combined_mask[selected] = 255

    return combined_mask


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

    actual_mask = service._apply_expansion(actual_aois, shape, expanded_bin_mask, hsv_img)
    expected_mask = _reference_apply_expansion(service, expected_aois, shape, expanded_bin_mask, hsv_img)

    assert np.array_equal(actual_mask, expected_mask)
    assert actual_aois == aois   # display only: the AOIs are untouched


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
    mask = service._apply_expansion([_aoi_from_pixels(seeds)], hsv.shape, None, hsv)
    assert np.nonzero(mask)[1].max() >= 2890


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


def test_threshold_expansion_is_capped_like_hue_expansion():
    """Threshold expansion had no cap at all: where the object's color ran on
    into a large surface, one small detection grew to cover it. Past the cap
    the flood is dropped and the in-rectangle selection is kept."""
    shape = (600, 900)
    bin_mask = np.ones(shape, dtype=bool)  # the whole frame passes the expanded threshold
    seeds = [(450, 300), (451, 300), (450, 301), (452, 302)]
    aois = [_aoi_from_pixels(seeds)]

    service = _expansion_service(hue_expansion=0)
    service.logger = MagicMock()
    mask = service._apply_expansion(aois, shape, bin_mask, None)

    # Everything inside the cluster rectangle [450..452, 300..302], nothing beyond
    ys, xs = np.nonzero(mask)
    assert set(zip(xs.tolist(), ys.tolist())) == {(x, y) for x in range(450, 453) for y in range(300, 303)}
    # Display only: the AOI keeps the pixels it was detected with
    assert {tuple(p) for p in aois[0]['detected_pixels']} == set(seeds)

    warnings = [str(call.args[0]) for call in service.logger.warning.call_args_list]
    assert len(warnings) == 1  # once per AOI, not once per window regrowth
    assert 'threshold expansion cap' in warnings[0]
    assert str(aois[0]['center']) in warnings[0]


def test_threshold_expansion_below_the_cap_still_floods():
    """The cap must not clip an ordinary expansion."""
    shape = (400, 600)
    bin_mask = np.zeros(shape, dtype=bool)
    bin_mask[180:220, 280:330] = True  # 2,000 px blob around the seeds, under the 10,000 floor
    seeds = [(300, 200), (301, 200)]
    aois = [_aoi_from_pixels(seeds)]

    service = _expansion_service(hue_expansion=0)
    service.logger = MagicMock()
    mask = service._apply_expansion(aois, shape, bin_mask, None)

    assert int(np.count_nonzero(mask)) == 2000
    assert {tuple(p) for p in aois[0]['detected_pixels']} == set(seeds)
    assert not service.logger.warning.called


def test_windowed_threshold_cap_hit_matches_full_frame():
    """A threshold flood that only exceeds the cap after the window has
    regrown must still be judged against the cap, as the full frame is."""
    shape = (500, 3000)
    bin_mask = np.zeros(shape, dtype=bool)
    bin_mask[195:206, 95:110] = True
    bin_mask[190:211, 110:2900] = True  # ~58,000 px tail, far past the cap
    seeds = [(100, 200), (101, 200)]
    aois = [_aoi_from_pixels(seeds)]

    service = _expansion_service(hue_expansion=0)
    _assert_expansion_equivalent(service, aois, shape, bin_mask, None)


def test_process_image_threshold_expansion_does_not_swallow_the_frame():
    """End to end: a speck whose neighbours' colors pass the expanded
    threshold everywhere must not come back as a frame-sized AOI."""
    rng = np.random.default_rng(5)
    img = rng.integers(0, 256, (400, 400, 3), dtype=np.uint8)
    service = MRMapService((255, 0, 0), 1, 0, 5, False, {
        'threshold': 1, 'window': 1, 'colorspace': 'RGB', 'threshold_expansion': 10 ** 9})

    with tempfile.TemporaryDirectory() as tmpdir:
        result = service.process_image(img, os.path.join(tmpdir, 'a.jpg'), tmpdir, tmpdir)

    assert result.error_message is None
    assert result.areas_of_interest
    for aoi in result.areas_of_interest:
        xs = [p[0] for p in aoi['contour']]
        ys = [p[1] for p in aoi['contour']]
        rect_area = (max(xs) - min(xs) + 1) * (max(ys) - min(ys) + 1)
        # Bounded by the cluster rectangle, which a 160,000 px frame is not
        assert len(aoi['detected_pixels']) <= rect_area


# ---------------------------------------------------------------------------
# Options: defaults, stored forms, validation
# ---------------------------------------------------------------------------

def _service(options, min_area=1, max_area=0, aoi_radius=0, combine=False):
    return MRMapService((255, 0, 0), min_area, max_area, aoi_radius, combine, options)


@pytest.mark.parametrize('options', [{}, None])
def test_missing_options_take_the_widget_defaults(options):
    """A headless run that names only what it changes (batch CLI) used to
    fail on the first option it left out - including 'segments', which the
    service did not even use."""
    service = _service(options)
    assert service.threshold == 100
    assert service.segments == 1
    assert service.window_size == 5
    assert service.colorspace == 'LAB'


def test_partial_options_keep_the_rest_at_their_defaults():
    service = _service({'threshold': 40})
    assert service.threshold == 40
    assert (service.segments, service.window_size, service.colorspace) == (1, 5, 'LAB')


def test_options_are_read_in_the_string_form_xml_gives_them():
    """XmlService returns every stored option as a string."""
    service = _service({'threshold': '150', 'segments': '4', 'window': '3', 'colorspace': 'HSV'})
    assert service.threshold == 150 and isinstance(service.threshold, int)
    assert service.segments == 4 and isinstance(service.segments, int)
    assert service.window_size == 3 and isinstance(service.window_size, int)
    assert service.colorspace == 'HSV'


def test_numeric_options_tolerate_float_spellings():
    service = _service({'threshold': '100.0', 'segments': 4.0, 'window': '5.0'})
    assert service.threshold == 100
    assert service.segments == 4
    assert service.window_size == 5


def test_fractional_threshold_is_kept():
    assert _service({'threshold': '12.5'}).threshold == 12.5


@pytest.mark.parametrize('empty', [None, ''])
def test_empty_option_values_take_the_default(empty):
    service = _service({'threshold': empty, 'segments': empty, 'window': empty, 'colorspace': empty})
    assert (service.threshold, service.segments, service.window_size, service.colorspace) == (100, 1, 5, 'LAB')


@pytest.mark.parametrize('spelling', ['lab', 'Lab', ' LAB ', 'LAB'])
def test_colorspace_is_case_insensitive(spelling):
    """'lab' used to fall through to the RGB branch without a word."""
    assert _service({'colorspace': spelling}).colorspace == 'LAB'


def test_lowercase_colorspace_really_runs_in_that_colorspace():
    rng = np.random.default_rng(11)
    img = rng.integers(0, 256, (120, 160, 3), dtype=np.uint8)

    def flagged(colorspace):
        service = _service({'threshold': 200, 'colorspace': colorspace})
        captured = {}

        def store_mask(input_file, output_file, mask, **kwargs):
            captured['mask'] = mask.copy()
            return 'm.tif'
        service.store_mask = store_mask
        with tempfile.TemporaryDirectory() as tmpdir:
            result = service.process_image(img, os.path.join(tmpdir, 'a.jpg'), tmpdir, tmpdir)
        assert result.error_message is None
        return captured['mask']

    assert np.array_equal(flagged('hsv'), flagged('HSV'))
    assert not np.array_equal(flagged('hsv'), flagged('RGB'))


def test_unknown_colorspace_is_refused():
    with pytest.raises(ValueError, match="colorspace.*'XYZ'"):
        _service({'colorspace': 'XYZ'})


@pytest.mark.parametrize('name', ['threshold', 'segments', 'window'])
def test_non_numeric_option_names_itself(name):
    with pytest.raises(ValueError, match=f"'{name}'.*'many'"):
        _service({name: 'many'})


@pytest.mark.parametrize('value', ['nan', 'inf', float('nan')])
def test_non_finite_option_is_refused(value):
    with pytest.raises(ValueError, match="'threshold'"):
        _service({'threshold': value})


@pytest.mark.parametrize('value', [0, -4, '0'])
def test_segments_below_one_is_refused(value):
    with pytest.raises(ValueError, match="'segments'"):
        _service({'segments': value})


# ---------------------------------------------------------------------------
# Image segments
# ---------------------------------------------------------------------------

def _regional_image():
    """Left half dark, right half red, with a small red patch in the left half.

    Red is common in the image as a whole and rare in the left half.
    """
    img = np.empty((100, 200, 3), dtype=np.uint8)
    img[:, :100] = (10, 10, 10)
    img[:, 100:] = (10, 10, 240)
    img[30:33, 20:23] = (10, 10, 240)
    return img


def test_segments_judge_rarity_within_each_segment():
    """The Image Segments setting was read and then ignored: every value
    produced the same output."""
    hist = Histogram(_regional_image(), 'RGB')

    whole = BinCountTable.build(hist, 1, 1, 1.0).mask_below(100)
    halves = BinCountTable.build(hist, 1, 2, 1.0).mask_below(100)

    assert not whole.any()  # 5,009 red pixels: not rare in the image
    expected = np.zeros((100, 200), dtype=bool)
    expected[30:33, 20:23] = True  # 9 red pixels: rare in the left half
    assert np.array_equal(halves, expected)


def test_process_image_detects_a_locally_rare_color_only_with_segments():
    img = _regional_image()
    # 20,000 px normalises one pixel to 2,400; the patch counts 21,600
    options = {'threshold': 30000, 'window': 2, 'colorspace': 'RGB'}

    results = {}
    for segments in (1, 2):
        service = _service(dict(options, segments=segments), aoi_radius=3)
        with tempfile.TemporaryDirectory() as tmpdir:
            results[segments] = service.process_image(img, os.path.join(tmpdir, 'a.jpg'), tmpdir, tmpdir)
        assert results[segments].error_message is None

    assert not results[1].areas_of_interest
    assert len(results[2].areas_of_interest) == 1
    aoi = results[2].areas_of_interest[0]
    assert {tuple(p) for p in aoi['detected_pixels']} == {(x, y) for x in range(20, 23) for y in range(30, 33)}


@pytest.mark.parametrize('segments', [1, 2, 4, 6, 9, 16, 25, 36])
@pytest.mark.parametrize('shape', [(120, 160), (97, 131)])
def test_segment_counts_match_the_shared_segment_grid(segments, shape):
    """Every pixel's count is the number of same-bin pixels in its piece of
    AlgorithmService.split_image - the grid every segmented algorithm uses."""
    rng = np.random.default_rng(segments)
    img = rng.integers(0, 256, shape + (3,), dtype=np.uint8)
    service = _service({'segments': segments, 'colorspace': 'RGB'})
    hist = Histogram(img, 'RGB')
    rows, cols = service._segment_grid(*shape)
    table = BinCountTable.build(hist, rows, cols, 3.0)

    ys, xs = np.mgrid[0:shape[0], 0:shape[1]]
    got = table.counts_at(xs.ravel(), ys.ravel()).reshape(shape)

    pieces = service.split_image(hist.fused_index, segments)
    assert len(pieces) * len(pieces[0]) == rows * cols
    expected = np.concatenate([
        np.concatenate([np.bincount(piece.ravel(), minlength=26 ** 3)[piece] * 3.0 for piece in row], axis=1)
        for row in pieces
    ], axis=0)

    assert np.array_equal(got, expected)
    for limit in (3.5, 9.5, 50):
        assert np.array_equal(table.mask_below(limit), expected < limit)


@pytest.mark.parametrize('segments', [2, 4, 6, 9, 16, 25, 36])
def test_dividing_the_image_never_unflags_a_pixel(segments):
    """A segment holds no more of a color than the whole image does, and
    the normalisation is the whole image's either way."""
    rng = np.random.default_rng(100 + segments)
    img = rng.integers(0, 256, (150, 210, 3), dtype=np.uint8) // 24 * 24
    service = _service({'segments': segments})
    hist = Histogram(img, 'RGB')

    whole = BinCountTable.build(hist, 1, 1, 2.0).mask_below(40)
    divided = BinCountTable.build(hist, *service._segment_grid(150, 210), 2.0).mask_below(40)

    assert whole.any()
    assert not (whole & ~divided).any()
    assert divided.sum() > whole.sum()


def test_segment_grid_never_exceeds_the_image():
    service = _service({'segments': 36})
    assert service._segment_grid(1000, 1000) == (6, 6)
    assert service._segment_grid(3, 4) == (3, 4)

    tiny = np.zeros((3, 4, 3), dtype=np.uint8)
    with tempfile.TemporaryDirectory() as tmpdir:
        result = service.process_image(tiny, os.path.join(tmpdir, 'a.jpg'), tmpdir, tmpdir)
    assert result.error_message is None


def test_single_segment_table_matches_the_histogram():
    rng = np.random.default_rng(3)
    img = rng.integers(0, 256, (60, 80, 3), dtype=np.uint8)
    hist = Histogram(img, 'LAB')
    table = BinCountTable.build(hist, 1, 1, 7.0)

    ys, xs = np.mgrid[0:60, 0:80]
    assert np.array_equal(table.counts_at(xs.ravel(), ys.ravel()).reshape(60, 80),
                          hist.bin_count_for_image() * 7.0)
    assert table.shape == (60, 80)
    assert table.scale == 7.0


@pytest.mark.parametrize('block', [1, 7, 64, 1 << 20])
def test_count_bins_in_blocks_matches_one_bincount(monkeypatch, block):
    """Counting is done a block of rows at a time to bound bincount's int64
    copy of its input; the result must not depend on the block size."""
    import algorithms.images.MRMap.services.MRMapService as mrmap_module
    monkeypatch.setattr(mrmap_module, 'COUNT_BLOCK_PIXELS', block)
    rng = np.random.default_rng(block)
    fused = rng.integers(0, 26 ** 3, (37, 53)).astype(np.uint16)

    def direct(values):
        return np.bincount(values.ravel(), minlength=26 ** 3).astype(np.float64)

    region = fused[5:30, 11:40]  # a strided view, as a segment is
    for values in (fused, region, fused[3], fused[:0]):
        got = Histogram.count_bins(values)
        assert got.dtype == np.float64
        assert np.array_equal(got, direct(values))


def test_histogram_can_release_its_image():
    img = np.zeros((20, 20, 3), dtype=np.uint8)
    hist = Histogram(img, 'RGB')
    hist.release_image()

    assert hist.image_array is None
    # Bin counting needs only the fused index
    assert hist.bin_count_for_image().shape == (20, 20)
    assert BinCountTable.build(hist, 2, 2, 1.0).mask_below(1000).all()


# ---------------------------------------------------------------------------
# Anomaly limit: the threshold must not go dead on small images
# ---------------------------------------------------------------------------

def test_anomaly_limit_is_the_threshold_where_the_threshold_works():
    service = _service({'threshold': 100})
    assert service._anomaly_limit(1.0) == 100    # 48 MP
    assert service._anomaly_limit(4.0) == 100    # 12 MP
    assert service._anomaly_limit(50.0) == 100   # exactly two pixels' worth


def test_anomaly_limit_floors_at_a_single_pixel_color():
    service = _service({'threshold': 100})
    assert service._anomaly_limit(64.0) == 128.0   # 12 MP at 25%
    assert service._anomaly_limit(400.0) == 800.0  # 12 MP at 10%


@pytest.mark.parametrize('threshold', [1, 10, 100, 200])
def test_small_image_still_detects_a_unique_color(threshold):
    """On a 12 MP image at 25% resolution one pixel normalises to a count of
    64, so no threshold up to 64 could flag anything: every image came back
    with no areas of interest and nothing said why."""
    img = np.empty((750, 1000, 3), dtype=np.uint8)  # 0.75 MP -> scale 64
    img[:, :] = (30, 80, 30)
    img[400, 500] = (250, 40, 220)
    service = _service({'threshold': threshold, 'colorspace': 'RGB'}, aoi_radius=4)

    with tempfile.TemporaryDirectory() as tmpdir:
        result = service.process_image(img, os.path.join(tmpdir, 'a.jpg'), tmpdir, tmpdir)

    assert result.error_message is None
    assert len(result.areas_of_interest) == 1
    assert result.areas_of_interest[0]['detected_pixels'] == [[500, 400]]


@pytest.mark.parametrize('threshold', [70, 100, 130, 200, 1000])
def test_floor_leaves_working_thresholds_unchanged(threshold):
    """Where the threshold already flagged something, the flagged set is
    exactly what the plain rule (count * scale < threshold) gives."""
    rng = np.random.default_rng(threshold)
    # A few common colors, plus scattered pixels in colors held by one,
    # two or a handful of pixels each
    img = (rng.integers(0, 4, (750, 1000, 3)) * 60).astype(np.uint8)
    ys, xs = rng.integers(0, 750, 3000), rng.integers(0, 1000, 3000)
    img[ys, xs] = rng.integers(0, 256, (3000, 3)) // 32 * 32 + 8
    scale = REFERENCE_PIXEL_COUNT / (750 * 1000)
    assert scale == 64.0
    service = _service({'threshold': threshold, 'colorspace': 'RGB'})
    hist = Histogram(img, 'RGB')
    table = BinCountTable.build(hist, 1, 1, scale)

    flagged = table.mask_below(service._anomaly_limit(scale))
    plain = (hist.bin_count_for_image() * scale) < threshold

    assert plain.any()
    assert np.array_equal(flagged, plain)


def test_threshold_expansion_limit_never_drops_below_the_detection_limit():
    """With the floor in force the expanded mask must still contain the
    pixels the detection came from."""
    img = np.empty((750, 1000, 3), dtype=np.uint8)
    img[:, :] = (30, 80, 30)
    img[400, 500] = (250, 40, 220)
    service = _service({'threshold': 1, 'colorspace': 'RGB', 'threshold_expansion': 1}, aoi_radius=4)

    with tempfile.TemporaryDirectory() as tmpdir:
        result = service.process_image(img, os.path.join(tmpdir, 'a.jpg'), tmpdir, tmpdir)

    assert result.error_message is None
    assert result.areas_of_interest[0]['detected_pixels'] == [[500, 400]]


# ---------------------------------------------------------------------------
# Clustering equivalence: the vectorised labelling must reproduce the
# per-pixel breadth-first search it replaced, cluster for cluster.
# ---------------------------------------------------------------------------

def _reference_clusters(pixel_anom, window_size, min_area):
    """The pre-vectorisation implementation, kept as the oracle."""
    visited = np.zeros_like(pixel_anom, dtype=bool)
    clusters = []
    height, width = pixel_anom.shape

    def overlap(rect1, rect2):
        return not (rect1[2] < rect2[0] or rect1[0] > rect2[2] or rect1[3] < rect2[1] or rect1[1] > rect2[3])

    for y, x in zip(*np.where(pixel_anom)):
        if visited[y, x]:
            continue
        queue = deque([(x, y)])
        rect = [x, y, x, y]
        pixels = []
        while queue:
            px, py = queue.popleft()
            if visited[py, px] or not pixel_anom[py, px]:
                continue
            visited[py, px] = True
            pixels.append((int(px), int(py)))
            rect = [min(rect[0], px), min(rect[1], py), max(rect[2], px), max(rect[3], py)]
            x0, x1 = np.clip([px - window_size, px + window_size + 1], 0, width)
            y0, y1 = np.clip([py - window_size, py + window_size + 1], 0, height)
            for dy, dx in np.argwhere(pixel_anom[y0:y1, x0:x1] & ~visited[y0:y1, x0:x1]):
                queue.append((x0 + dx, y0 + dy))

        if len(pixels) >= min_area:
            for existing in clusters:
                if overlap(existing['rect'], rect):
                    existing['rect'] = [min(existing['rect'][0], rect[0]), min(existing['rect'][1], rect[1]),
                                        max(existing['rect'][2], rect[2]), max(existing['rect'][3], rect[3])]
                    existing['pixels'].extend(pixels)
                    break
            else:
                clusters.append({'rect': rect, 'pixels': pixels})
    return clusters


def _assert_clusters_equivalent(pixel_anom, window, min_area):
    service = _service({'window': window}, min_area=min_area)
    mask, clusters = service._getMRMapsContours(pixel_anom)
    expected = _reference_clusters(pixel_anom, window, min_area)

    # Same clusters, in the same order, with the same rectangles and pixels
    assert [[int(v) for v in c['rect']] for c in clusters] == [[int(v) for v in c['rect']] for c in expected]
    for got, want in zip(clusters, expected):
        assert sorted(map(tuple, np.asarray(got['pixels']).tolist())) == sorted(want['pixels'])

    expected_mask = np.zeros(pixel_anom.shape, dtype=np.uint8)
    for cluster in expected:
        coords = np.asarray(cluster['pixels'])
        expected_mask[coords[:, 1], coords[:, 0]] = 255
    assert np.array_equal(mask, expected_mask)
    return clusters


@pytest.mark.parametrize('window', range(1, 11))
@pytest.mark.parametrize('density', [0.004, 0.02])
def test_clustering_matches_reference_search(window, density):
    rng = np.random.default_rng(window * 1000 + int(density * 1000))
    pixel_anom = rng.random((90, 130)) < density
    # A few solid shapes among the speckle, including ones on the frame edge
    pixel_anom[0:4, 0:9] = True
    pixel_anom[86:90, 120:130] = True
    pixel_anom[40:43, 60:75] = True

    for min_area in (1, 3, 12):
        _assert_clusters_equivalent(pixel_anom, window, min_area)


def test_clustering_links_at_exactly_the_window_distance():
    """Pixels `window` apart on both axes link; one further do not."""
    window = 4
    linked = np.zeros((30, 30), dtype=bool)
    linked[5, 5] = linked[9, 9] = True
    apart = np.zeros((30, 30), dtype=bool)
    apart[5, 5] = apart[10, 9] = True

    assert len(_assert_clusters_equivalent(linked, window, 2)) == 1
    assert _assert_clusters_equivalent(apart, window, 2) == []


def test_clustering_merge_order_is_the_scan_order():
    """Rectangle merging is a single pass in the order a row-by-row scan
    meets each component, and the result depends on that order. The
    vectorised version must make the same choices."""
    pixel_anom = np.zeros((60, 60), dtype=bool)
    # An L (rect [10..30, 10..30]) met first; a dot inside the L's rectangle
    # but not near it; and a bar that overlaps only the grown rectangle
    pixel_anom[10, 10:31] = True
    pixel_anom[10:31, 10] = True
    pixel_anom[25, 25] = True
    pixel_anom[40, 28:45] = True
    pixel_anom[31:41, 44] = True

    _assert_clusters_equivalent(pixel_anom, 1, 1)


def test_clustering_returns_pixels_as_xy_integer_array():
    pixel_anom = np.zeros((20, 20), dtype=bool)
    pixel_anom[3, 7] = pixel_anom[4, 8] = True
    _, clusters = _service({'window': 2})._getMRMapsContours(pixel_anom)

    pixels = clusters[0]['pixels']
    assert pixels.shape == (2, 2)
    assert np.issubdtype(pixels.dtype, np.integer)
    assert sorted(map(tuple, pixels.tolist())) == [(7, 3), (8, 4)]
    assert all(type(v) is int for v in clusters[0]['rect'])


# ---------------------------------------------------------------------------
# Combine pass equivalence: per-region masks must give the full-frame result
# ---------------------------------------------------------------------------

def _reference_combined_pixels(base_aois, shape):
    """Pixel sets of the combined AOIs, the pre-optimisation full-frame way."""
    height, width = shape
    original = np.zeros((height, width), dtype=np.uint8)
    temp_mask = np.zeros((height, width), dtype=np.uint8)
    for aoi in base_aois:
        coords = np.asarray(aoi['detected_pixels'])
        original[coords[:, 1], coords[:, 0]] = 255
        cv2.circle(temp_mask, tuple(aoi['center']), aoi['radius'], 255, -1)

    contours, _ = cv2.findContours(temp_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    while True:
        for cnt in contours:
            (mx, my), mradius = cv2.minEnclosingCircle(cnt)
            cv2.circle(temp_mask, (int(mx), int(my)), int(mradius), 255, -1)
        next_contours, _ = cv2.findContours(temp_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if len(next_contours) == len(contours):
            contours = next_contours
            break
        contours = next_contours

    results = []
    for cnt in contours:
        region = np.zeros((height, width), dtype=np.uint8)
        cv2.drawContours(region, [cnt], -1, 255, thickness=-1)
        ys, xs = np.where(cv2.bitwise_and(original, region) > 0)
        if len(xs) == 0:
            continue
        (cx, cy), radius = cv2.minEnclosingCircle(cnt)
        results.append(((int(cx), int(cy)), int(radius), sorted(zip(xs.tolist(), ys.tolist()))))
    return sorted(results, key=lambda item: (item[0][1], item[0][0]))


@pytest.mark.parametrize('seed', [1, 2, 3])
def test_combine_pass_matches_full_frame_reference(seed):
    rng = np.random.default_rng(seed)
    shape = (400, 600)
    pixel_anom = np.zeros(shape, dtype=bool)
    # Groups of small blobs, each group close enough to combine and the
    # groups far enough apart to stay separate regions away from the origin
    for gx, gy in [(100, 80), (420, 90), (250, 300), (520, 330), (30, 370)]:
        for _ in range(5):
            x, y = gx + int(rng.integers(-14, 15)), gy + int(rng.integers(-14, 15))
            pixel_anom[y:y + int(rng.integers(1, 4)), x:x + int(rng.integers(1, 5))] = True
    pixel_anom[0:3, 0:3] = True          # touching the top-left corner
    pixel_anom[397:400, 590:600] = True  # and the bottom-right

    options = {'window': 2}
    _, clusters = _service(options, aoi_radius=6)._getMRMapsContours(pixel_anom)
    base, base_count = _service(options, aoi_radius=6, combine=False)._build_aois_from_clusters(clusters, shape + (3,))
    combined, combined_count = _service(options, aoi_radius=6, combine=True)._build_aois_from_clusters(
        clusters, shape + (3,))

    expected = _reference_combined_pixels(base, shape)

    assert combined_count == base_count == len(base)
    assert 4 <= len(combined) < len(base)  # several regions, and something actually combined
    got = [(tuple(a['center']), a['radius'], sorted(map(tuple, a['detected_pixels']))) for a in combined]
    assert got == expected
    for aoi in combined:
        assert aoi['area'] == len(aoi['detected_pixels'])
        xs = [p[0] for p in aoi['detected_pixels']]
        ys = [p[1] for p in aoi['detected_pixels']]
        assert aoi['contour'] == [[min(xs), min(ys)], [max(xs), min(ys)], [max(xs), max(ys)], [min(xs), max(ys)]]


def _mrmap_at_half_resolution(min_area, max_area):
    """A 2x2 cluster at 50% Processing Resolution: 16 original-image pixels."""
    service = MRMapService(identifier=(255, 0, 0), min_area=min_area, max_area=max_area, aoi_radius=0,
                           combine_aois=False, options={'threshold': 95, 'segments': 1, 'window': 1,
                                                        'colorspace': 'RGB'})
    service.set_scale_factor(0.5)
    pixel_anom = np.zeros((30, 30), dtype=bool)
    pixel_anom[10:12, 10:12] = True
    _, clusters = service._getMRMapsContours(pixel_anom)
    aois, _ = service._build_aois_from_clusters(clusters, (30, 30, 3))
    return service, aois


@pytest.mark.parametrize('min_area, max_area, kept', [
    (16, 0, True), (17, 0, False), (1, 16, True), (1, 15, False),
])
def test_mrmap_area_limits_are_in_original_pixels_at_reduced_resolution(min_area, max_area, kept):
    """Min/Max Area mean image pixels at every Processing Resolution; the
    limits used to be scaled down and truncated instead."""
    _, aois = _mrmap_at_half_resolution(min_area, max_area)
    assert (aois is not None) is kept


def test_mrmap_reported_area_is_in_original_pixels():
    service, aois = _mrmap_at_half_resolution(1, 0)
    (aoi,) = service.transform_aois_to_original_resolution(aois)
    assert aoi['area'] == 16


def test_mrmap_aoi_radius_is_in_original_pixels_at_reduced_resolution():
    """Two 2x2 clusters 60 image pixels apart at 10%: separate AOIs whose
    circles are their 7-pixel extent plus AOI Radius 5. AOI Radius used to be
    added in analysed pixels, which made it act like 50 and merged them."""
    service = MRMapService(identifier=(255, 0, 0), min_area=1, max_area=0, aoi_radius=5, combine_aois=True,
                           options={'threshold': 95, 'segments': 1, 'window': 1, 'colorspace': 'RGB'})
    service.set_scale_factor(0.1)
    pixel_anom = np.zeros((50, 50), dtype=bool)
    pixel_anom[20:22, 10:12] = True
    pixel_anom[20:22, 16:18] = True
    _, clusters = service._getMRMapsContours(pixel_anom)
    aois, _ = service._build_aois_from_clusters(clusters, (50, 50, 3))

    assert len(aois) == 2
    assert [a['radius'] for a in service.transform_aois_to_original_resolution(aois)] == [12, 12]


# ---------------------------------------------------------------------------
# Threshold and hue expansion are display only (process_image)
# ---------------------------------------------------------------------------

@pytest.fixture(scope='module')
def jacket_image():
    """An orange 'jacket' on grass: a small bright core MRMap finds rare, and a
    large shaded body of the same hue that it does not - the case expansion
    exists for."""
    import cv2
    rng = np.random.default_rng(1)
    h, w = 1500, 2000
    hsv = np.empty((h, w, 3), np.uint8)
    hsv[..., 0] = rng.integers(38, 46, (h, w))
    hsv[..., 1] = rng.integers(120, 140, (h, w))
    hsv[..., 2] = rng.integers(90, 110, (h, w))
    yy, xx = np.ogrid[0:h, 0:w]
    d = np.hypot(xx - 200, yy - 300)
    body, core = d <= 30, d <= 6
    hsv[body, 0] = 15 + rng.integers(-2, 3, body.sum())
    hsv[body, 1] = rng.integers(150, 200, body.sum())
    hsv[body, 2] = rng.integers(100, 160, body.sum())
    hsv[core, 1] = rng.integers(190, 256, core.sum())
    hsv[core, 2] = rng.integers(190, 256, core.sum())
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


def _run_mrmap(img, max_area=0, **expansion):
    options = {'threshold': 100, 'segments': 1, 'window': 5, 'colorspace': 'HSV', **expansion}
    service = MRMapService((0, 255, 0), 10, max_area, 5, False, options)
    masks = []
    service.store_mask = lambda full_path, output_path, mask, *a, **k: masks.append(mask.copy()) or 'mask.tif'
    with tempfile.TemporaryDirectory() as tmpdir:
        result = service.process_image(img, os.path.join(tmpdir, 'jacket.png'), tmpdir, tmpdir)
    assert result.error_message is None
    return result.areas_of_interest, (masks[0] > 0) if masks else None


_EXPANSIONS = {
    'threshold': {'threshold_expansion': 400},
    'hue': {'hue_expansion': DetectionExpansion.DEFAULT_HUE_EXPANSION,
            'hue_expansion_sat_floor': DetectionExpansion.DEFAULT_HUE_EXPANSION_SAT_FLOOR_PCT,
            'hue_expansion_val_floor': DetectionExpansion.DEFAULT_HUE_EXPANSION_VAL_FLOOR_PCT},
}


@pytest.mark.parametrize('expansion', list(_EXPANSIONS), ids=list(_EXPANSIONS))
def test_expansion_only_grows_the_highlight(jacket_image, expansion):
    """The AOIs - count, pixels, area, circle, confidence - are exactly as
    detected; only the saved mask the viewer highlights grows."""
    plain_aois, plain_mask = _run_mrmap(jacket_image)
    aois, mask = _run_mrmap(jacket_image, **_EXPANSIONS[expansion])

    assert plain_aois
    assert aois == plain_aois
    assert (mask | ~plain_mask).all()          # everything detected is still highlighted
    assert mask.sum() > plain_mask.sum()


def test_hue_expansion_highlights_the_whole_object(jacket_image):
    """The jacket core is ~110 pixels; its 2,800-pixel body is highlighted."""
    _, mask = _run_mrmap(jacket_image, **_EXPANSIONS['hue'])
    yy, xx = np.ogrid[0:mask.shape[0], 0:mask.shape[1]]
    body = np.hypot(xx - 200, yy - 300) <= 30
    assert mask[body].mean() > 0.9


def test_expansion_does_not_change_the_area_filter(jacket_image):
    """Max Object Area applies to the detection: a limit just below the
    jacket's detected size excludes it with or without expansion, and one
    just above keeps it however far the highlight grows."""
    (aoi,) = _run_mrmap(jacket_image)[0]
    both = {**_EXPANSIONS['threshold'], **_EXPANSIONS['hue']}
    assert _run_mrmap(jacket_image, max_area=aoi['area'] - 1, **both)[0] is None
    assert _run_mrmap(jacket_image, max_area=aoi['area'], **both)[0] == [aoi]
