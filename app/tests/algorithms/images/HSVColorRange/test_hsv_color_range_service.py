import pytest
import numpy as np
import cv2
import tempfile
import os
from algorithms.images.HSVColorRange.services.HSVColorRangeService import HSVColorRangeService
from algorithms.AlgorithmService import AnalysisResult


@pytest.fixture
def hsv_color_range_service():
    """Fixture providing an HSVColorRangeService instance."""
    options = {
        'hsv_configs': [
            {
                'selected_color': (100, 150, 200),
                'hsv_ranges': {
                    'h': 0.5,
                    's': 0.6,
                    'v': 0.8,
                    'h_minus': 0.05,
                    'h_plus': 0.05,
                    's_minus': 0.1,
                    's_plus': 0.1,
                    'v_minus': 0.1,
                    'v_plus': 0.1
                }
            }
        ]
    }
    return HSVColorRangeService(
        identifier=(100, 150, 200),
        min_area=10,
        max_area=1000,
        aoi_radius=5,
        combine_aois=True,
        options=options
    )


@pytest.fixture
def test_image():
    """Create a test image with colored regions."""
    img = np.zeros((200, 200, 3), dtype=np.uint8)
    # Add a colored region (BGR format)
    img[50:100, 50:100] = [200, 150, 100]  # RGB(100, 150, 200) in BGR
    return img


def test_hsv_color_range_service_initialization(hsv_color_range_service):
    """Test HSVColorRangeService initialization."""
    assert hsv_color_range_service.name == 'HSVColorRange'
    assert hsv_color_range_service.target_color_hsv is not None


def test_hsv_color_range_service_legacy_format():
    """Test HSVColorRangeService with legacy hsv_ranges format."""
    # Convert RGB to HSV
    rgb_color = np.uint8([[[100, 150, 200]]])
    hsv_color = cv2.cvtColor(rgb_color, cv2.COLOR_RGB2HSV)[0][0]

    options = {
        'hsv_ranges': {
            'h': hsv_color[0] / 179.0,
            's': hsv_color[1] / 255.0,
            'v': hsv_color[2] / 255.0,
            'h_minus': 0.05,
            'h_plus': 0.05,
            's_minus': 0.1,
            's_plus': 0.1,
            'v_minus': 0.1,
            'v_plus': 0.1
        }
    }
    service = HSVColorRangeService(
        identifier=(100, 150, 200),
        min_area=10,
        max_area=1000,
        aoi_radius=5,
        combine_aois=True,
        options=options
    )
    assert service.name == 'HSVColorRange'


def test_hsv_color_range_service_old_window_format():
    """Test HSVColorRangeService with old hsv_window format."""
    options = {
        'hsv_window': {
            'h_min': 170,
            'h_max': 10,
            's_min': 50,
            's_max': 100,
            'v_min': 50,
            'v_max': 100
        }
    }
    service = HSVColorRangeService(
        identifier=(100, 150, 200),
        min_area=10,
        max_area=1000,
        aoi_radius=5,
        combine_aois=True,
        options=options
    )
    assert service.name == 'HSVColorRange'


def test_create_mask_from_hsv_ranges(hsv_color_range_service):
    """Test _create_mask_from_hsv_ranges method."""
    hsv_image = np.zeros((100, 100, 3), dtype=np.uint8)
    hsv_image[50:70, 50:70] = [90, 150, 200]  # HSV values

    hsv_ranges = {
        'h': 90 / 179.0,
        's': 150 / 255.0,
        'v': 200 / 255.0,
        'h_minus': 0.05,
        'h_plus': 0.05,
        's_minus': 0.1,
        's_plus': 0.1,
        'v_minus': 0.1,
        'v_plus': 0.1
    }

    mask = hsv_color_range_service._create_mask_from_hsv_ranges(hsv_image, hsv_ranges)

    assert mask.shape == (100, 100)
    assert mask.dtype == np.uint8


def test_create_mask_from_hsv_ranges_wraparound(hsv_color_range_service):
    """Test _create_mask_from_hsv_ranges with hue wraparound."""
    hsv_image = np.zeros((100, 100, 3), dtype=np.uint8)

    # Test lower wraparound (h_low < 0)
    hsv_ranges = {
        'h': 5 / 179.0,  # Very low hue
        's': 128 / 255.0,
        'v': 200 / 255.0,
        'h_minus': 0.1,  # Will cause wraparound
        'h_plus': 0.05,
        's_minus': 0.1,
        's_plus': 0.1,
        'v_minus': 0.1,
        'v_plus': 0.1
    }

    mask = hsv_color_range_service._create_mask_from_hsv_ranges(hsv_image, hsv_ranges)
    assert mask.shape == (100, 100)


def test_process_image_single_config(hsv_color_range_service, test_image):
    """Test processing an image with single HSV config."""
    with tempfile.TemporaryDirectory() as tmpdir:
        input_dir = tmpdir
        output_dir = os.path.join(tmpdir, "output")
        os.makedirs(output_dir, exist_ok=True)
        full_path = os.path.join(input_dir, "test.jpg")

        result = hsv_color_range_service.process_image(test_image, full_path, input_dir, output_dir)

        assert isinstance(result, AnalysisResult)
        assert result.input_path == full_path
        assert result.error_message is None


def test_process_image_multiple_configs(test_image):
    """Test processing with multiple HSV configs."""
    options = {
        'hsv_configs': [
            {
                'selected_color': (100, 150, 200),
                'hsv_ranges': {
                    'h': 0.5,
                    's': 0.6,
                    'v': 0.8,
                    'h_minus': 0.05,
                    'h_plus': 0.05,
                    's_minus': 0.1,
                    's_plus': 0.1,
                    'v_minus': 0.1,
                    'v_plus': 0.1
                }
            },
            {
                'selected_color': (200, 100, 50),
                'hsv_ranges': {
                    'h': 0.1,
                    's': 0.4,
                    'v': 0.8,
                    'h_minus': 0.05,
                    'h_plus': 0.05,
                    's_minus': 0.1,
                    's_plus': 0.1,
                    'v_minus': 0.1,
                    'v_plus': 0.1
                }
            }
        ]
    }
    service = HSVColorRangeService(
        identifier=(100, 150, 200),
        min_area=10,
        max_area=1000,
        aoi_radius=5,
        combine_aois=True,
        options=options
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        input_dir = tmpdir
        output_dir = os.path.join(tmpdir, "output")
        os.makedirs(output_dir, exist_ok=True)
        full_path = os.path.join(input_dir, "test.jpg")

        result = service.process_image(test_image, full_path, input_dir, output_dir)

        assert isinstance(result, AnalysisResult)
        assert result.error_message is None


def test_calculate_hsv_distances(hsv_color_range_service):
    """Test HSV distance calculation."""
    hsv_image = np.zeros((100, 100, 3), dtype=np.uint8)
    hsv_image[50:70, 50:70] = [90, 150, 200]

    target_hsv = np.array([90, 150, 200])
    mask = np.zeros((100, 100), dtype=np.uint8)
    mask[50:70, 50:70] = 255

    distances = hsv_color_range_service._calculate_hsv_distances(hsv_image, target_hsv, mask)

    assert distances.shape == (100, 100)
    assert distances.dtype == np.float32
    # Distances in the masked region should be low (good match)
    assert np.mean(distances[50:70, 50:70]) < 0.1


def test_add_confidence_scores(hsv_color_range_service):
    """Test adding confidence scores to AOIs."""
    areas_of_interest = [
        {
            'center': (50, 50),
            'radius': 10,
            'detected_pixels': [(45, 45), (46, 46), (47, 47)]
        }
    ]

    hsv_distances = np.zeros((100, 100), dtype=np.float32)
    hsv_distances[45:48, 45:48] = 0.1  # Low distance = good match

    mask = np.zeros((100, 100), dtype=np.uint8)
    mask[45:48, 45:48] = 255

    result = hsv_color_range_service._add_confidence_scores(
        areas_of_interest, hsv_distances, mask
    )

    assert len(result) == 1
    assert 'confidence' in result[0]
    assert 'score_type' in result[0]
    assert result[0]['score_type'] == 'color_distance'


def test_process_image_no_color_selected():
    """Test processing with no color selected (should return error)."""
    options = {}
    service = HSVColorRangeService(
        identifier=(100, 150, 200),
        min_area=10,
        max_area=1000,
        aoi_radius=5,
        combine_aois=True,
        options=options
    )

    test_image = np.zeros((100, 100, 3), dtype=np.uint8)

    with tempfile.TemporaryDirectory() as tmpdir:
        input_dir = tmpdir
        output_dir = os.path.join(tmpdir, "output")
        os.makedirs(output_dir, exist_ok=True)
        full_path = os.path.join(input_dir, "test.jpg")

        result = service.process_image(test_image, full_path, input_dir, output_dir)

        assert isinstance(result, AnalysisResult)
        assert result.error_message is not None


# ---------------------------------------------------------------------------
# _percent_to_u8 module helper
# ---------------------------------------------------------------------------

def test_percent_to_u8_various_inputs():
    from algorithms.images.HSVColorRange.services.HSVColorRangeService import _percent_to_u8
    assert _percent_to_u8(0) == 0
    assert _percent_to_u8(100) == 255
    assert _percent_to_u8(-10) == 0
    assert _percent_to_u8(150) == 255
    assert _percent_to_u8(None) == 0
    assert _percent_to_u8("bad") == 0


# ---------------------------------------------------------------------------
# Hue wraparound — upper and lower bounds
# ---------------------------------------------------------------------------

def test_create_mask_handles_upper_wraparound(hsv_color_range_service):
    hsv_image = np.zeros((50, 50, 3), dtype=np.uint8)
    hsv_image[10:20, 10:20] = [5, 200, 200]  # pixel at hue=5 (close to wrap)

    # Hue=175, range pushes h_high > 179
    hsv_ranges = {
        'h': 175 / 179.0,
        's': 200 / 255.0,
        'v': 200 / 255.0,
        'h_minus': 0.05,
        'h_plus': 0.1,  # bumps h_high past 179
        's_minus': 0.5, 's_plus': 0.5,
        'v_minus': 0.5, 'v_plus': 0.5,
    }
    mask = hsv_color_range_service._create_mask_from_hsv_ranges(hsv_image, hsv_ranges)
    # Pixels near hue=5 should be detected via wraparound
    assert mask[15, 15] == 255


def test_create_mask_no_wraparound(hsv_color_range_service):
    hsv_image = np.zeros((30, 30, 3), dtype=np.uint8)
    hsv_image[5:15, 5:15] = [90, 200, 200]  # center of valid range

    hsv_ranges = {
        'h': 90 / 179.0,
        's': 200 / 255.0,
        'v': 200 / 255.0,
        'h_minus': 0.05, 'h_plus': 0.05,
        's_minus': 0.2, 's_plus': 0.2,
        'v_minus': 0.2, 'v_plus': 0.2,
    }
    mask = hsv_color_range_service._create_mask_from_hsv_ranges(hsv_image, hsv_ranges)
    assert mask[10, 10] == 255


# ---------------------------------------------------------------------------
# String-encoded configs (literal_eval path)
# ---------------------------------------------------------------------------

def test_init_parses_hsv_configs_as_string():
    options = {
        'hsv_configs': (
            "[{'selected_color': (100, 150, 200), "
            "'hsv_ranges': {'h': 0.5, 's': 0.5, 'v': 0.5, "
            "'h_minus': 0.05, 'h_plus': 0.05, "
            "'s_minus': 0.1, 's_plus': 0.1, "
            "'v_minus': 0.1, 'v_plus': 0.1}}]"
        ),
    }
    service = HSVColorRangeService(
        identifier=(100, 150, 200),
        min_area=10, max_area=1000, aoi_radius=5, combine_aois=True,
        options=options,
    )
    assert service.target_color_hsv is not None


def test_process_image_parses_string_configs():
    options = {
        'hsv_configs': [
            {
                'selected_color': "(100, 150, 200)",
                'hsv_ranges': "{'h': 0.5, 's': 0.5, 'v': 0.5, 'h_minus': 0.05, 'h_plus': 0.05, 's_minus': 0.1, 's_plus': 0.1, 'v_minus': 0.1, 'v_plus': 0.1}",
            }
        ],
    }
    service = HSVColorRangeService(
        identifier=(100, 150, 200),
        min_area=10, max_area=1000, aoi_radius=5, combine_aois=True,
        options=options,
    )
    img = np.zeros((50, 50, 3), dtype=np.uint8)
    with tempfile.TemporaryDirectory() as tmpdir:
        result = service.process_image(img, os.path.join(tmpdir, "t.jpg"), tmpdir, tmpdir)
    assert isinstance(result, AnalysisResult)


# ---------------------------------------------------------------------------
# Legacy target-color fallback path
# ---------------------------------------------------------------------------

def test_process_image_uses_target_color_fallback(test_image):
    options = {
        'selected_color': (100, 150, 200),
        'hue_threshold': 15,
        'saturation_threshold': 40,
        'value_threshold': 40,
    }
    service = HSVColorRangeService(
        identifier=(100, 150, 200),
        min_area=1, max_area=10000, aoi_radius=2, combine_aois=False,
        options=options,
    )
    with tempfile.TemporaryDirectory() as tmpdir:
        result = service.process_image(test_image, os.path.join(tmpdir, "t.jpg"), tmpdir, tmpdir)
    assert isinstance(result, AnalysisResult)
    assert result.error_message is None


# ---------------------------------------------------------------------------
# hsv_configs with empty ranges
# ---------------------------------------------------------------------------

def test_process_image_hsv_configs_without_ranges_returns_error():
    options = {'hsv_configs': [{'selected_color': (100, 150, 200)}]}
    service = HSVColorRangeService(
        identifier=(100, 150, 200),
        min_area=1, max_area=10000, aoi_radius=2, combine_aois=False,
        options=options,
    )
    img = np.zeros((50, 50, 3), dtype=np.uint8)
    with tempfile.TemporaryDirectory() as tmpdir:
        result = service.process_image(img, os.path.join(tmpdir, "t.jpg"), tmpdir, tmpdir)
    assert result.error_message is not None


# ---------------------------------------------------------------------------
# hsv_window wraparound path
# ---------------------------------------------------------------------------

def test_process_image_old_hsv_window_wraparound():
    # h_min > h_max triggers wraparound branch
    options = {
        'hsv_window': {
            'h_min': 350, 'h_max': 10,
            's_min': 40, 's_max': 100,
            'v_min': 40, 'v_max': 100,
        }
    }
    service = HSVColorRangeService(
        identifier=(255, 0, 0),
        min_area=1, max_area=10000, aoi_radius=2, combine_aois=False,
        options=options,
    )
    img = np.zeros((50, 50, 3), dtype=np.uint8)
    img[10:20, 10:20] = [0, 0, 200]  # red
    with tempfile.TemporaryDirectory() as tmpdir:
        result = service.process_image(img, os.path.join(tmpdir, "t.jpg"), tmpdir, tmpdir)
    assert isinstance(result, AnalysisResult)


# ---------------------------------------------------------------------------
# Hue expansion path (with mocked DetectionExpansion)
# ---------------------------------------------------------------------------

def test_hue_expansion_enabled_invokes_expansion_helpers():
    options = {
        'hsv_configs': [{
            'selected_color': (100, 150, 200),
            'hsv_ranges': {
                'h': 0.5, 's': 0.5, 'v': 0.5,
                'h_minus': 0.05, 'h_plus': 0.05,
                's_minus': 0.3, 's_plus': 0.3,
                'v_minus': 0.3, 'v_plus': 0.3,
            },
        }],
        'hue_expansion': 10,
        'hue_expansion_sat_floor': 20,
        'hue_expansion_val_floor': 20,
    }
    service = HSVColorRangeService(
        identifier=(100, 150, 200),
        min_area=1, max_area=10000, aoi_radius=2, combine_aois=False,
        options=options,
    )
    img = np.zeros((60, 60, 3), dtype=np.uint8)
    # Fill image with color that should match the configured HSV center
    import cv2 as _cv2
    hsv_center = np.uint8([[[90, 128, 128]]])
    bgr = _cv2.cvtColor(hsv_center, _cv2.COLOR_HSV2BGR)[0][0]
    img[20:40, 20:40] = bgr

    with tempfile.TemporaryDirectory() as tmpdir:
        result = service.process_image(img, os.path.join(tmpdir, "t.jpg"), tmpdir, tmpdir)
    # Path exercised; result should be an AnalysisResult regardless of AOI count
    assert isinstance(result, AnalysisResult)


# ---------------------------------------------------------------------------
# _apply_hue_expansion_aois with empty pixels
# ---------------------------------------------------------------------------

def test_apply_hue_expansion_skips_aoi_without_pixels(hsv_color_range_service):
    hsv_image = np.zeros((30, 30, 3), dtype=np.uint8)
    aois = [{'center': (10, 10), 'radius': 5, 'detected_pixels': []}]
    result_aois, mask = hsv_color_range_service._apply_hue_expansion_aois(aois, (30, 30, 3), hsv_image)
    assert mask.sum() == 0
    assert result_aois == aois


# ---------------------------------------------------------------------------
# _add_confidence_scores edge paths
# ---------------------------------------------------------------------------

def test_add_confidence_scores_empty_mask_returns_unchanged(hsv_color_range_service):
    aois = [{'center': (10, 10), 'detected_pixels': [(10, 10)]}]
    distances = np.ones((30, 30), dtype=np.float32)
    mask = np.zeros((30, 30), dtype=np.uint8)  # empty
    result = hsv_color_range_service._add_confidence_scores(aois, distances, mask)
    assert result is aois


def test_add_confidence_scores_aoi_without_pixels_gets_zero(hsv_color_range_service):
    aois = [{'center': (10, 10), 'detected_pixels': []}]
    distances = np.ones((30, 30), dtype=np.float32)
    mask = np.zeros((30, 30), dtype=np.uint8)
    mask[10, 10] = 255
    result = hsv_color_range_service._add_confidence_scores(aois, distances, mask)
    assert result[0]['confidence'] == 0.0
    assert result[0]['score_type'] == 'color_distance'


# ---------------------------------------------------------------------------
# Windowed hue expansion equivalence vs the old full-frame implementation
# ---------------------------------------------------------------------------

from algorithms import DetectionExpansion


def _reference_hue_expansion(service, areas_of_interest, img_shape, hsv_image):
    """The pre-windowing full-frame implementation, kept as the oracle."""
    h, w = int(img_shape[0]), int(img_shape[1])
    combined_mask = np.zeros((h, w), dtype=np.uint8)

    for aoi in areas_of_interest:
        original_pixels = aoi.get('detected_pixels') or []
        if not original_pixels:
            continue
        coords = np.asarray(original_pixels, dtype=np.int32)
        coords[:, 0] = np.clip(coords[:, 0], 0, w - 1)
        coords[:, 1] = np.clip(coords[:, 1], 0, h - 1)

        seed_mask = np.zeros((h, w), dtype=bool)
        seed_mask[coords[:, 1], coords[:, 0]] = True
        cluster_rect = [int(coords[:, 0].min()), int(coords[:, 1].min()),
                        int(coords[:, 0].max()), int(coords[:, 1].max())]
        safety_cap = DetectionExpansion.compute_safety_cap(cluster_rect)

        seed_hues = hsv_image[coords[:, 1], coords[:, 0], 0]
        mean_hue = DetectionExpansion.circular_mean_hue(seed_hues)
        if mean_hue is None:
            combined_mask[seed_mask] = 255
            continue

        hue_ok = DetectionExpansion.hue_distance_mask(
            hsv_image, mean_hue, service.hue_expansion,
            sat_floor=service.hue_expansion_sat_floor,
            val_floor=service.hue_expansion_val_floor)
        expanded, cap_hit = DetectionExpansion.expand_hue_flood(seed_mask, hue_ok, safety_cap)
        if cap_hit:
            expanded = seed_mask

        ys2, xs2 = np.where(expanded)
        if len(xs2) == 0:
            continue
        aoi['detected_pixels'] = np.stack([xs2, ys2], axis=1).tolist()
        aoi['area'] = int(round(DetectionExpansion.convex_hull_area_from_mask(expanded)))
        combined_mask[expanded] = 255

    return areas_of_interest, combined_mask


def _hue_expansion_service():
    options = {
        'hsv_configs': [{'selected_color': (200, 30, 30),
                         'hsv_ranges': {'h_minus': 0.05, 'h_plus': 0.05,
                                        's_minus': 0.1, 's_plus': 0.1,
                                        'v_minus': 0.1, 'v_plus': 0.1}}],
        'hue_expansion': 5,
        'hue_expansion_sat_floor': 35,
        'hue_expansion_val_floor': 20,
    }
    return HSVColorRangeService(
        identifier=(255, 255, 0), min_area=1, max_area=0,
        aoi_radius=10, combine_aois=True, options=options
    )


def _hue_aoi(pixels):
    return {'center': (int(pixels[0][0]), int(pixels[0][1])), 'radius': 10,
            'area': len(pixels), 'detected_pixels': [list(p) for p in pixels]}


def _assert_hue_expansion_equivalent(aois, hsv):
    import copy
    service = _hue_expansion_service()
    actual, actual_mask = service._apply_hue_expansion_aois(
        copy.deepcopy(aois), hsv.shape, hsv)
    expected, expected_mask = _reference_hue_expansion(
        service, copy.deepcopy(aois), hsv.shape, hsv)

    assert np.array_equal(actual_mask, expected_mask)
    for got, want in zip(actual, expected):
        assert sorted(map(tuple, got['detected_pixels'])) == sorted(map(tuple, want['detected_pixels']))
        assert got['area'] == want['area']


def test_windowed_hue_expansion_matches_full_frame_locally():
    hsv = np.zeros((400, 600, 3), dtype=np.uint8)
    hsv[:, :, 0] = 120
    hsv[:, :, 1] = 200
    hsv[:, :, 2] = 200
    hsv[190:214, 290:330, 0] = 2  # matching patch around the seeds
    aois = [_hue_aoi([(300, 200), (301, 200), (300, 201)])]

    _assert_hue_expansion_equivalent(aois, hsv)


def test_windowed_hue_expansion_follows_ribbon_across_windows():
    hsv = np.zeros((300, 2400, 3), dtype=np.uint8)
    hsv[:, :, 0] = 120
    hsv[:, :, 1] = 200
    hsv[:, :, 2] = 200
    hsv[149:152, 80:2300, 0] = 3
    aois = [_hue_aoi([(100, 150), (101, 150)])]

    _assert_hue_expansion_equivalent(aois, hsv)

    service = _hue_expansion_service()
    expanded, _ = service._apply_hue_expansion_aois(
        [_hue_aoi([(100, 150), (101, 150)])], hsv.shape, hsv)
    assert max(p[0] for p in expanded[0]['detected_pixels']) >= 2290


def test_windowed_hue_expansion_cap_hit_matches_full_frame():
    hsv = np.zeros((500, 800, 3), dtype=np.uint8)
    hsv[:, :, 0] = 3       # entire frame matches the seed hue
    hsv[:, :, 1] = 200
    hsv[:, :, 2] = 200
    aois = [_hue_aoi([(400, 250), (401, 250)])]

    _assert_hue_expansion_equivalent(aois, hsv)


def test_windowed_hue_expansion_seed_at_corner():
    hsv = np.zeros((200, 200, 3), dtype=np.uint8)
    hsv[:, :, 0] = 120
    hsv[:, :, 1] = 200
    hsv[:, :, 2] = 200
    hsv[0:6, 0:6, 0] = 3
    aois = [_hue_aoi([(1, 1), (1, 2)])]

    _assert_hue_expansion_equivalent(aois, hsv)


# ---------------------------------------------------------------------------
# Hue convention, colours without a hue, input formats and saved-setting formats
# ---------------------------------------------------------------------------

from algorithms.images.HSVColorRange.services.HSVColorRangeService import MAX_HSV_DISTANCE


def _fraction_ranges(h, h_minus, h_plus, s, v, sv_width=0.2):
    return {'h': h, 's': s, 'v': v, 'h_minus': h_minus, 'h_plus': h_plus,
            's_minus': sv_width, 's_plus': sv_width, 'v_minus': sv_width, 'v_plus': sv_width}


def _config_for_rgb(rgb, h_width=10 / 180, sv_width=0.2):
    """A saved colour entry whose ranges are centred on an RGB colour."""
    hsv = [int(value) for value in cv2.cvtColor(np.uint8([[list(rgb)]]), cv2.COLOR_RGB2HSV)[0][0]]
    return {
        'selected_color': rgb,
        'hsv_ranges': _fraction_ranges(hsv[0] / 180, h_width, h_width, hsv[1] / 255, hsv[2] / 255, sv_width),
    }


def _new_service(options, min_area=1, max_area=0, combine_aois=False):
    return HSVColorRangeService(identifier=(255, 0, 0), min_area=min_area, max_area=max_area,
                                aoi_radius=2, combine_aois=combine_aois, options=options)


def _image_with_patches(patches, shape=(80, 120), background=(0, 0, 0)):
    """BGR image with ((y0, y1, x0, x1), (r, g, b)) patches on a plain background."""
    img = np.zeros((shape[0], shape[1], 3), dtype=np.uint8)
    img[:, :] = background[::-1]
    for (y0, y1, x0, x1), rgb in patches:
        img[y0:y1, x0:x1] = rgb[::-1]
    return img


def _process(service, img):
    with tempfile.TemporaryDirectory() as tmpdir:
        return service.process_image(img, os.path.join(tmpdir, "t.jpg"), tmpdir, tmpdir)


def _hue_strip_image():
    strip = np.zeros((1, 180, 3), dtype=np.uint8)
    strip[0, :, 0] = np.arange(180)
    strip[0, :, 1:] = 200
    return strip


def test_mask_matches_requested_hue_window_exactly(hsv_color_range_service):
    # 280 degrees +/-20 degrees is OpenCV hues 130-150. Scaling by 179 and
    # truncating used to give 130-148.
    ranges = _fraction_ranges(280 / 360, 20 / 360, 20 / 360, 200 / 255, 200 / 255)
    mask = hsv_color_range_service._create_mask_from_hsv_ranges(_hue_strip_image(), ranges)
    assert np.nonzero(mask[0])[0].tolist() == list(range(130, 151))


def test_mask_keeps_a_one_unit_hue_width(hsv_color_range_service):
    # +/-2 degrees is +/-1 OpenCV unit; it used to truncate to +/-0
    ranges = _fraction_ranges(0.5, 2 / 360, 2 / 360, 200 / 255, 200 / 255)
    mask = hsv_color_range_service._create_mask_from_hsv_ranges(_hue_strip_image(), ranges)
    assert np.nonzero(mask[0])[0].tolist() == [89, 90, 91]


def test_mask_full_circle_hue_range_matches_every_hue(hsv_color_range_service):
    ranges = _fraction_ranges(0.25, 0.5, 0.5, 200 / 255, 200 / 255)
    mask = hsv_color_range_service._create_mask_from_hsv_ranges(_hue_strip_image(), ranges)
    assert int(np.count_nonzero(mask)) == 180


@pytest.mark.parametrize("rgb", [(255, 255, 255), (128, 128, 128), (0, 0, 0)])
def test_process_image_colour_saved_with_qt_hue_of_minus_one(rgb):
    """White, grey and black were saved with hue -1, which failed every image."""
    value = rgb[0] / 255
    options = {'hsv_configs': [{
        'selected_color': rgb,
        'hsv_ranges': _fraction_ranges(-1.0, 20 / 180, 20 / 180, 0.0, value, sv_width=0.1),
    }]}
    background = (0, 0, 255) if rgb != (0, 0, 255) else (0, 255, 0)
    img = _image_with_patches([((20, 40, 30, 60), rgb)], background=background)

    result = _process(_new_service(options), img)

    assert result.error_message is None
    assert len(result.areas_of_interest) == 1
    assert len(result.areas_of_interest[0]['detected_pixels']) == 20 * 30


@pytest.mark.parametrize("options_builder", [
    lambda config: {'hsv_configs': [{'hsv_ranges': config['hsv_ranges']}]},
    lambda config: {'hsv_ranges': config['hsv_ranges']},
    lambda config: {'hsv_ranges': str(config['hsv_ranges'])},
], ids=["config-without-colour", "legacy-ranges-only", "legacy-ranges-as-string"])
def test_process_image_saved_ranges_without_selected_color(options_builder):
    """Ranges saved without a picked colour used to crash while scoring."""
    rgb = (30, 60, 220)
    options = options_builder(_config_for_rgb(rgb))
    img = _image_with_patches([((20, 40, 30, 60), rgb)])

    result = _process(_new_service(options), img)

    assert result.error_message is None
    assert len(result.areas_of_interest) == 1
    # Scored against the centre of the ranges, which is the patch colour
    assert result.areas_of_interest[0]['confidence'] == 100.0


def test_process_image_oldest_format_colour_and_thresholds_still_detects():
    rgb = (30, 60, 220)
    options = {'selected_color': rgb, 'hue_threshold': 10, 'saturation_threshold': 40, 'value_threshold': 40}
    img = _image_with_patches([((20, 40, 30, 60), rgb), ((50, 70, 80, 110), (30, 200, 60))])

    result = _process(_new_service(options), img)

    assert result.error_message is None
    assert len(result.areas_of_interest) == 1
    assert result.areas_of_interest[0]['confidence'] == 100.0


def _blue_on_black(dtype, layout):
    rgb = (30, 60, 220)
    img = _image_with_patches([((20, 40, 30, 60), rgb)])
    if layout == 'bgra':
        img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
    if dtype == np.uint16:
        img = img.astype(np.uint16) * 257
    elif dtype == np.float32:
        img = img.astype(np.float32) / 255.0
    return img


@pytest.mark.parametrize("dtype, layout", [
    (np.uint8, 'bgr'), (np.uint8, 'bgra'), (np.uint16, 'bgr'), (np.uint16, 'bgra'), (np.float32, 'bgr'),
])
def test_process_image_accepts_other_bit_depths_and_alpha(dtype, layout):
    """16-bit and alpha-channel files are decoded unchanged and must still be analysed."""
    result = _process(_new_service({'hsv_configs': [_config_for_rgb((30, 60, 220))]}), _blue_on_black(dtype, layout))

    assert result.error_message is None
    assert len(result.areas_of_interest) == 1
    assert result.areas_of_interest[0]['center'] == pytest.approx((44, 29), abs=1)


@pytest.mark.parametrize("shape", [(80, 120), (80, 120, 1)])
def test_process_image_accepts_greyscale(shape):
    grey = np.zeros(shape, dtype=np.uint8)
    grey[20:40, 30:60] = 255
    options = {'hsv_configs': [{
        'selected_color': (255, 255, 255),
        'hsv_ranges': _fraction_ranges(0.0, 0.1, 0.1, 0.0, 1.0, sv_width=0.1),
    }]}

    result = _process(_new_service(options), grey)

    assert result.error_message is None
    assert len(result.areas_of_interest) == 1


def test_process_image_unsupported_depth_reports_clear_error():
    img = np.zeros((40, 40, 3), dtype=np.int32)
    result = _process(_new_service({'hsv_configs': [_config_for_rgb((30, 60, 220))]}), img)
    assert "unsupported image depth" in result.error_message


def test_process_image_unsupported_shape_reports_clear_error():
    img = np.zeros((40, 40, 2), dtype=np.uint8)
    result = _process(_new_service({'hsv_configs': [_config_for_rgb((30, 60, 220))]}), img)
    assert "unsupported image shape" in result.error_message


# ---------------------------------------------------------------------------
# Confidence: fixed scale, nearest configured colour, processing resolution
# ---------------------------------------------------------------------------

def test_confidence_from_distance_is_a_fixed_scale():
    assert HSVColorRangeService._confidence_from_distance(0.0) == 100.0
    assert HSVColorRangeService._confidence_from_distance(MAX_HSV_DISTANCE) == 0.0
    assert HSVColorRangeService._confidence_from_distance(MAX_HSV_DISTANCE / 2) == 50.0
    assert HSVColorRangeService._confidence_from_distance(MAX_HSV_DISTANCE * 3) == 0.0


def test_lone_exact_match_scores_full_confidence():
    """A single AOI used to be normalised against itself and score 0."""
    rgb = (30, 60, 220)
    result = _process(_new_service({'hsv_configs': [_config_for_rgb(rgb)]}),
                      _image_with_patches([((20, 40, 30, 60), rgb)]))

    assert len(result.areas_of_interest) == 1
    assert result.areas_of_interest[0]['confidence'] == 100.0
    assert result.areas_of_interest[0]['raw_score'] == 0.0


def test_confidence_does_not_depend_on_other_aois_in_the_image():
    exact, close = (30, 60, 220), (40, 80, 200)
    service_options = {'hsv_configs': [_config_for_rgb(exact, sv_width=0.3)]}

    alone = _process(_new_service(service_options), _image_with_patches([((50, 70, 80, 110), close)]))
    together = _process(_new_service(service_options),
                        _image_with_patches([((20, 40, 30, 60), exact), ((50, 70, 80, 110), close)]))

    assert len(alone.areas_of_interest) == 1
    assert len(together.areas_of_interest) == 2
    close_alone = alone.areas_of_interest[0]['confidence']
    exact_together, close_together = [aoi['confidence'] for aoi in together.areas_of_interest]
    assert exact_together == 100.0
    assert 0.0 < close_alone < 100.0
    assert close_together == close_alone


@pytest.mark.parametrize("order", [(0, 1), (1, 0)], ids=["match-is-second-colour", "match-is-first-colour"])
def test_confidence_scores_against_the_nearest_configured_colour(order):
    """Only the first configured colour used to be scored."""
    colours = [(220, 40, 40), (30, 60, 220)]
    configs = [_config_for_rgb(colours[order[0]]), _config_for_rgb(colours[order[1]])]
    img = _image_with_patches([((20, 40, 30, 60), (30, 60, 220))])

    result = _process(_new_service({'hsv_configs': configs}), img)

    assert len(result.areas_of_interest) == 1
    assert result.areas_of_interest[0]['confidence'] == 100.0


def test_calculate_hsv_distances_takes_minimum_over_targets(hsv_color_range_service):
    hsv_image = np.zeros((2, 2, 3), dtype=np.uint8)
    hsv_image[0, 0] = [10, 200, 200]
    hsv_image[0, 1] = [120, 100, 100]
    mask = np.zeros((2, 2), dtype=np.uint8)
    mask[0, :] = 255

    distances = hsv_color_range_service._calculate_hsv_distances(
        hsv_image, [np.array([10, 200, 200]), np.array([120, 100, 100])], mask)

    assert distances[0, 0] == 0.0
    assert distances[0, 1] == 0.0
    assert distances[1, 0] == 0.0  # not detected, not scored


def test_calculate_hsv_distances_hue_wraps_at_180(hsv_color_range_service):
    hsv_image = np.zeros((1, 2, 3), dtype=np.uint8)
    hsv_image[0, 0] = [179, 200, 200]   # one unit below hue 0
    hsv_image[0, 1] = [1, 200, 200]     # one unit above hue 0
    mask = np.full((1, 2), 255, dtype=np.uint8)

    distances = hsv_color_range_service._calculate_hsv_distances(hsv_image, np.array([0, 200, 200]), mask)

    expected = np.sqrt(2.0) * (1 / 180)
    assert distances[0, 0] == pytest.approx(expected, rel=1e-5)
    assert distances[0, 1] == pytest.approx(expected, rel=1e-5)


def test_calculate_hsv_distances_empty_inputs(hsv_color_range_service):
    hsv_image = np.zeros((4, 4, 3), dtype=np.uint8)
    empty_mask = np.zeros((4, 4), dtype=np.uint8)
    full_mask = np.full((4, 4), 255, dtype=np.uint8)
    assert not hsv_color_range_service._calculate_hsv_distances(hsv_image, [0, 0, 0], empty_mask).any()
    assert not hsv_color_range_service._calculate_hsv_distances(hsv_image, [], full_mask).any()


def test_add_confidence_scores_uses_processing_resolution_coords(hsv_color_range_service):
    """AOI pixels are already at processing resolution inside process_image.

    They used to be scaled down a second time, so at reduced resolution the
    score was read from the wrong pixels.
    """
    hsv_color_range_service.set_scale_factor(0.5)
    aois = [{'center': (20, 20), 'detected_pixels': [(20, 20)]}]
    distances = np.zeros((30, 30), dtype=np.float32)
    distances[20, 20] = 0.2
    mask = np.zeros((30, 30), dtype=np.uint8)
    mask[20, 20] = 255

    result = hsv_color_range_service._add_confidence_scores(aois, distances, mask)

    assert result[0]['raw_score'] == pytest.approx(0.2, abs=1e-3)
    assert result[0]['confidence'] == HSVColorRangeService._confidence_from_distance(0.2)
    assert result[0]['score_method'] == 'mean'


def test_add_confidence_scores_ignores_out_of_bounds_pixels(hsv_color_range_service):
    aois = [{'center': (5, 5), 'detected_pixels': [(5, 5), (500, 5), (5, -3)]}]
    distances = np.full((30, 30), 0.3, dtype=np.float32)
    mask = np.full((30, 30), 255, dtype=np.uint8)

    result = hsv_color_range_service._add_confidence_scores(aois, distances, mask)

    assert result[0]['raw_score'] == pytest.approx(0.3, abs=1e-3)


@pytest.mark.parametrize("scale", [0.5, 0.25])
def test_confidence_is_the_same_at_reduced_processing_resolution(scale):
    exact, close = (30, 60, 220), (40, 80, 200)
    options = {'hsv_configs': [_config_for_rgb(exact, sv_width=0.3)]}
    full = _image_with_patches([((40, 120, 40, 120), exact), ((200, 280, 240, 320), close)], shape=(320, 480))
    reduced = cv2.resize(full, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)

    full_result = _process(_new_service(options), full)
    reduced_service = _new_service(options)
    reduced_service.set_scale_factor(scale)
    reduced_result = _process(reduced_service, reduced)

    full_scores = [aoi['confidence'] for aoi in full_result.areas_of_interest]
    reduced_scores = [aoi['confidence'] for aoi in reduced_result.areas_of_interest]
    assert len(full_scores) == 2
    assert full_scores[0] == 100.0 and 0.0 < full_scores[1] < 100.0
    assert reduced_scores == full_scores


# ---------------------------------------------------------------------------
# Hue expansion: merged AOIs, maximum area, geometry
# ---------------------------------------------------------------------------

def _stripe_hsv(shape=(60, 120), stripe=(20, 30, 10, 110)):
    """HSV image: hue-120 background with one hue-3 stripe (y0, y1, x0, x1)."""
    hsv = np.zeros((shape[0], shape[1], 3), dtype=np.uint8)
    hsv[:, :, 0] = 120
    hsv[:, :, 1] = 200
    hsv[:, :, 2] = 200
    y0, y1, x0, x1 = stripe
    hsv[y0:y1, x0:x1, 0] = 3
    return hsv


def _seed_aoi(pixels, raw_score=None):
    xs = [p[0] for p in pixels]
    ys = [p[1] for p in pixels]
    aoi = {'center': (int(np.mean(xs)), int(np.mean(ys))), 'radius': 4, 'area': len(pixels),
           'contour': [list(p) for p in pixels], 'detected_pixels': [list(p) for p in pixels]}
    if raw_score is not None:
        aoi['raw_score'] = raw_score
        aoi['confidence'] = HSVColorRangeService._confidence_from_distance(raw_score)
    return aoi


def _expansion_service(max_area=0):
    options = {'hsv_configs': [_config_for_rgb((200, 30, 30))],
               'hue_expansion': 5, 'hue_expansion_sat_floor': 35, 'hue_expansion_val_floor': 20}
    return HSVColorRangeService(identifier=(255, 255, 0), min_area=1, max_area=max_area,
                                aoi_radius=10, combine_aois=True, options=options)


def test_hue_expansion_merges_aois_that_grow_into_each_other():
    """Two seeds on one object used to come back as two identical AOIs."""
    hsv = _stripe_hsv()
    left = _seed_aoi([(12, 24), (13, 24)], raw_score=0.1)
    right = _seed_aoi([(100, 25), (101, 25), (102, 25), (103, 25), (104, 25), (105, 25)], raw_score=0.4)

    expanded, mask = _expansion_service()._apply_hue_expansion_aois([left, right], hsv.shape, hsv)

    assert len(expanded) == 1
    assert len(expanded[0]['detected_pixels']) == 10 * 100
    assert int(np.count_nonzero(mask)) == 10 * 100
    # Score is the mean over both sets of original pixels: (0.1*2 + 0.4*6) / 8
    assert expanded[0]['raw_score'] == pytest.approx(0.325, abs=1e-3)
    assert expanded[0]['confidence'] == HSVColorRangeService._confidence_from_distance(0.325)


def test_hue_expansion_merges_three_seeds_and_keeps_separate_objects_apart():
    hsv = _stripe_hsv()
    hsv[45:50, 10:20, 0] = 3     # a second, unconnected object
    seeds = [_seed_aoi([(12, 24), (13, 24)]), _seed_aoi([(60, 25), (61, 25)]),
             _seed_aoi([(100, 25), (101, 25)]), _seed_aoi([(12, 47), (13, 47)])]

    expanded, mask = _expansion_service()._apply_hue_expansion_aois(seeds, hsv.shape, hsv)

    assert sorted(len(aoi['detected_pixels']) for aoi in expanded) == [5 * 10, 10 * 100]
    assert int(np.count_nonzero(mask)) == 5 * 10 + 10 * 100
    # Sorted top to bottom, like the base class's output
    assert [aoi['center'][1] for aoi in expanded] == sorted(aoi['center'][1] for aoi in expanded)


def test_hue_expansion_updates_centre_radius_and_outline():
    """Centre and radius used to stay on the seed while the pixels grew."""
    hsv = _stripe_hsv()
    seed = _seed_aoi([(12, 24), (13, 24)])

    expanded, _ = _expansion_service()._apply_hue_expansion_aois([seed], hsv.shape, hsv)

    aoi = expanded[0]
    assert aoi['center'] == pytest.approx((59, 24), abs=1)
    pixels = np.asarray(aoi['detected_pixels'], dtype=np.float64)
    reach = np.hypot(pixels[:, 0] - aoi['center'][0], pixels[:, 1] - aoi['center'][1]).max()
    assert reach <= aoi['radius']
    outline = np.asarray(aoi['contour'])
    assert outline[:, 0].min() == 10 and outline[:, 0].max() == 109
    assert outline[:, 1].min() == 20 and outline[:, 1].max() == 29
    assert aoi['area'] == pytest.approx(99 * 9, abs=2)


def test_hue_expansion_leaves_geometry_alone_when_nothing_grows():
    hsv = _stripe_hsv(stripe=(24, 25, 12, 14))    # the object is exactly the seed
    seed = _seed_aoi([(12, 24), (13, 24)])
    before = (seed['center'], seed['radius'], [list(p) for p in seed['contour']])

    expanded, _ = _expansion_service()._apply_hue_expansion_aois([seed], hsv.shape, hsv)

    assert (expanded[0]['center'], expanded[0]['radius'], expanded[0]['contour']) == before
    assert sorted(map(tuple, expanded[0]['detected_pixels'])) == [(12, 24), (13, 24)]


def test_hue_expansion_respects_maximum_area():
    """Expansion past the maximum area is not applied; the detection is kept as it was."""
    hsv = _stripe_hsv()
    seed = _seed_aoi([(12, 24), (13, 24)])
    before = (seed['center'], seed['radius'])

    expanded, mask = _expansion_service(max_area=200)._apply_hue_expansion_aois([seed], hsv.shape, hsv)

    assert len(expanded) == 1
    assert sorted(map(tuple, expanded[0]['detected_pixels'])) == [(12, 24), (13, 24)]
    assert (expanded[0]['center'], expanded[0]['radius']) == before
    assert int(np.count_nonzero(mask)) == 2


def test_hue_expansion_within_maximum_area_is_applied():
    hsv = _stripe_hsv()
    seed = _seed_aoi([(12, 24), (13, 24)])

    expanded, _ = _expansion_service(max_area=5000)._apply_hue_expansion_aois([seed], hsv.shape, hsv)

    assert len(expanded[0]['detected_pixels']) == 10 * 100


def test_process_image_with_hue_expansion_reports_one_aoi_per_object():
    """End to end: a red object whose core matches twice is reported once."""
    core = (220, 30, 30)
    halo = (200, 90, 80)     # same hue family, outside the saturation range
    img = _image_with_patches([((20, 40, 10, 110), halo), ((25, 35, 15, 30), core), ((25, 35, 90, 105), core)])
    options = {'hsv_configs': [_config_for_rgb(core, sv_width=0.1)],
               'hue_expansion': 8, 'hue_expansion_sat_floor': 20, 'hue_expansion_val_floor': 20}

    without = _process(_new_service({'hsv_configs': options['hsv_configs']}), img)
    with_expansion = _process(_new_service(options), img)

    assert len(without.areas_of_interest) == 2
    assert len(with_expansion.areas_of_interest) == 1
    assert len(with_expansion.areas_of_interest[0]['detected_pixels']) == 20 * 100
