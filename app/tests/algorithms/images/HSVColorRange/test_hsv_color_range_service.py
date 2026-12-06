import pytest
import numpy as np
import cv2
import tempfile
import os
from algorithms.images.HSVColorRange.services.HSVColorRangeService import HSVColorRangeService
from algorithms.images.HSVColorRange.services.HSVColorRangeOptions import parse_hsv_configs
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


_OFFSETS = {'h_minus': 0.05, 'h_plus': 0.05, 's_minus': 0.1, 's_plus': 0.1, 'v_minus': 0.1, 'v_plus': 0.1}


def _service(options, min_area=1):
    return HSVColorRangeService(identifier=(255, 255, 0), min_area=min_area, max_area=0,
                                aoi_radius=5, combine_aois=False, options=options)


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


def test_mask_selects_exactly_the_hues_typed_across_zero(hsv_color_range_service):
    """'H 200-20' around red must detect 200-360 and 0-20 degrees: OpenCV hue
    100-179 and 0-10. Scaling by 179 and truncating gave 101-179 and 0-9."""
    every_hue = np.zeros((1, 180, 3), dtype=np.uint8)
    every_hue[0, :, 0] = np.arange(180)
    every_hue[0, :, 1:] = 255
    hsv_ranges = {'h': 0.0, 's': 1.0, 'v': 1.0, 'h_minus': 160 / 360, 'h_plus': 20 / 360,
                  's_minus': 0.5, 's_plus': 0.0, 'v_minus': 0.5, 'v_plus': 0.0}

    mask = hsv_color_range_service._create_mask_from_hsv_ranges(every_hue, hsv_ranges)

    assert set(np.nonzero(mask[0])[0].tolist()) == set(range(100, 180)) | set(range(0, 11))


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


def test_pixel_distances_zero_at_centre_one_at_range_edge(hsv_color_range_service):
    """0 is the configured colour exactly; 1 is the edge of the range set.

    Centre (90, 153, 204) in OpenCV units; offsets 9 hue units, 25.5 S/V.
    """
    pixels = np.array([[90, 153, 204],      # the centre
                       [99, 153, 204],      # hue at its upper edge
                       [90, 128, 204]],     # saturation at its lower edge (rounded)
                      dtype=np.uint8)

    d = hsv_color_range_service._pixel_distances(pixels)

    assert d[0] == pytest.approx(0.0)
    assert d[1] == pytest.approx(np.sqrt(2.0 / 4.0))
    assert d[2] == pytest.approx(np.sqrt((25 / 25.5) ** 2 / 4.0), rel=1e-6)


def test_pixel_distances_measures_hue_round_the_circle():
    """A red target at hue 0: hue 178 is 2 units away, not 178."""
    service = _service({'hsv_configs': [{'selected_color': (255, 0, 0), 'hsv_ranges': {
        'h': 0.0, 's': 1.0, 'v': 1.0, 'h_minus': 4 / 180, 'h_plus': 4 / 180,
        's_minus': 0.2, 's_plus': 0.0, 'v_minus': 0.2, 'v_plus': 0.0}}]})

    d = service._pixel_distances(np.array([[178, 255, 255], [2, 255, 255]], dtype=np.uint8))

    assert d[0] == pytest.approx(d[1])
    assert d[0] == pytest.approx(np.sqrt(2.0 * 0.25 / 4.0))


def test_pixel_distances_score_each_pixel_against_the_colour_that_detected_it():
    """Two colours: a pixel exactly on the second colour scores 0, however far
    it is from the first. The old score measured everything from the first."""
    service = _service({'hsv_configs': [
        {'selected_color': (0, 0, 255), 'hsv_ranges': {'h': 240 / 360, 's': 1.0, 'v': 1.0, **_OFFSETS}},
        {'selected_color': (255, 255, 0), 'hsv_ranges': {'h': 60 / 360, 's': 1.0, 'v': 1.0, **_OFFSETS}},
    ]})

    d = service._pixel_distances(np.array([[30, 255, 255], [120, 255, 255]], dtype=np.uint8))

    assert d.tolist() == pytest.approx([0.0, 0.0])


def test_add_confidence_scores(hsv_color_range_service):
    """Pixels exactly on the configured colour score 100."""
    hsv_image = np.zeros((100, 100, 3), dtype=np.uint8)
    hsv_image[45:48, 45:48] = [90, 153, 204]
    areas_of_interest = [{'center': (46, 46), 'radius': 10, 'detected_pixels': [(45, 45), (46, 46), (47, 47)]}]

    result = hsv_color_range_service._add_confidence_scores(areas_of_interest, hsv_image)

    assert result is areas_of_interest
    assert result[0]['confidence'] == 100.0
    assert result[0]['raw_score'] == 0.0
    assert result[0]['score_type'] == 'color_distance'
    assert result[0]['score_method'] == 'mean'


def test_add_confidence_scores_is_absolute_not_relative_to_other_aois(hsv_color_range_service):
    """A lone detection near the edge of the range must not score 100 just
    because nothing else in the image matched worse - nor a lone exact match
    score 0. The old per-image normalisation did both."""
    hsv_image = np.zeros((40, 40, 3), dtype=np.uint8)
    hsv_image[5, 5] = [90, 153, 204]    # exact
    hsv_image[20, 20] = [98, 175, 225]  # near the edge on every channel

    exact = hsv_color_range_service._add_confidence_scores([{'detected_pixels': [(5, 5)]}], hsv_image)[0]
    edge = hsv_color_range_service._add_confidence_scores([{'detected_pixels': [(20, 20)]}], hsv_image)[0]

    assert exact['confidence'] == 100.0
    assert 0.0 < edge['confidence'] < 25.0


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
    mask = hsv_color_range_service._apply_hue_expansion_aois(aois, (30, 30, 3), hsv_image)
    assert mask.sum() == 0
    assert aois == [{'center': (10, 10), 'radius': 5, 'detected_pixels': []}]


# ---------------------------------------------------------------------------
# _add_confidence_scores edge paths
# ---------------------------------------------------------------------------

def test_add_confidence_scores_ignores_holes_in_the_outline(hsv_color_range_service):
    """detected_pixels fill an AOI's outline, holes included. A hole did not
    match the colour and says nothing about how well the rest did; the old
    score counted it as a perfect match."""
    hsv_image = np.zeros((20, 20, 3), dtype=np.uint8)
    hsv_image[2:12, 2:12] = [90, 153, 204]   # an exact ring...
    hsv_image[5:9, 5:9] = [0, 0, 30]         # ...round a dark hole
    hsv_image[2, 2] = [98, 175, 225]         # one pixel near the range edge
    pixels = [(x, y) for y in range(2, 12) for x in range(2, 12)]

    (aoi,) = hsv_color_range_service._add_confidence_scores([{'detected_pixels': pixels}], hsv_image)

    matched = 100 - 16
    edge = hsv_color_range_service._pixel_distances(np.array([[98, 175, 225]], dtype=np.uint8))[0]
    assert aoi['raw_score'] == pytest.approx(edge / matched, abs=1e-3)


def test_pixel_distances_nan_outside_every_range(hsv_color_range_service):
    d = hsv_color_range_service._pixel_distances(np.array([[0, 0, 30], [90, 153, 204]], dtype=np.uint8))
    assert np.isnan(d[0])
    assert d[1] == 0.0


def test_add_confidence_scores_aoi_without_pixels_gets_zero(hsv_color_range_service):
    aois = [{'center': (10, 10), 'detected_pixels': []}]
    result = hsv_color_range_service._add_confidence_scores(aois, np.zeros((30, 30, 3), dtype=np.uint8))
    assert result[0]['confidence'] == 0.0
    assert result[0]['score_type'] == 'color_distance'


def test_add_confidence_scores_ignores_scale_factor(hsv_color_range_service):
    """Scoring runs before AOIs are scaled to original resolution, so the
    processing scale factor must not be applied to detected_pixels again.
    Applying it sampled the wrong pixels - and, past the frame's far half,
    none - at every Processing Resolution below 100%."""
    hsv_color_range_service.set_scale_factor(0.5)
    hsv_image = np.zeros((30, 30, 3), dtype=np.uint8)
    hsv_image[20, 20] = [90, 153, 204]

    result = hsv_color_range_service._add_confidence_scores([{'detected_pixels': [(20, 20)]}], hsv_image)

    assert result[0]['confidence'] == 100.0


@pytest.mark.parametrize("scale_factor", [1.0, 0.5, 0.25])
def test_confidence_independent_of_processing_resolution(scale_factor):
    """End to end through process_image as AnalyzeService drives it: an exact
    match scores 100 and a match near the range edge scores well below it, at
    every Processing Resolution. Below 100% both used to score the same."""
    service = _service({'hsv_configs': [{'selected_color': (0, 0, 0), 'hsv_ranges': {
        'h': 120 / 360, 's': 0.8, 'v': 0.8, 'h_minus': 10 / 180, 'h_plus': 10 / 180,
        's_minus': 0.2, 's_plus': 0.2, 'v_minus': 0.2, 'v_plus': 0.2}}]})
    service.set_scale_factor(scale_factor)
    hsv = np.zeros((120, 120, 3), dtype=np.uint8)
    hsv[10:30, 10:30] = [60, 204, 204]     # exact
    hsv[80:100, 80:100] = [69, 246, 246]   # near the edge
    img = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)

    with tempfile.TemporaryDirectory() as tmpdir:
        result = service.process_image(img, os.path.join(tmpdir, "t.jpg"), tmpdir, tmpdir)

    by_x = {aoi['center'][0] < 60: aoi['confidence'] for aoi in result.areas_of_interest}
    assert by_x[True] == pytest.approx(100.0, abs=1.0)
    assert by_x[False] < 50.0


# ---------------------------------------------------------------------------
# Windowed hue expansion equivalence vs the old full-frame implementation
# ---------------------------------------------------------------------------

from algorithms import DetectionExpansion


def _reference_hue_expansion(service, areas_of_interest, img_shape, hsv_image):
    """The pre-windowing full-frame flood, kept as the oracle for the mask."""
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
        combined_mask[expanded] = 255

    return combined_mask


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
    """The windowed flood draws exactly the full-frame flood's pixels, and
    leaves the AOIs as they were detected."""
    import copy
    service = _hue_expansion_service()
    passed = copy.deepcopy(aois)
    actual_mask = service._apply_hue_expansion_aois(passed, hsv.shape, hsv)
    expected_mask = _reference_hue_expansion(service, copy.deepcopy(aois), hsv.shape, hsv)

    assert np.array_equal(actual_mask, expected_mask)
    assert passed == aois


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
    mask = service._apply_hue_expansion_aois(
        [_hue_aoi([(100, 150), (101, 150)])], hsv.shape, hsv)
    assert np.nonzero(mask)[1].max() >= 2290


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
# Hue expansion is for display only
# ---------------------------------------------------------------------------

def _first_ranges(service):
    return parse_hsv_configs(service.options)[0]['hsv_ranges']


def _run(service, img):
    """process_image, returning the result and the stored mask."""
    import tifffile
    with tempfile.TemporaryDirectory() as tmpdir:
        result = service.process_image(img, os.path.join(tmpdir, "t.jpg"), tmpdir, tmpdir)
        mask = None
        if result.output_path:
            stored = tifffile.imread(os.path.join(tmpdir, result.output_path))
            mask = stored if stored.ndim == 2 else stored[0]
    return result, mask


def _expansion_scene():
    """A saturated green core inside a paler green halo: the core is detected,
    the halo is outside the range but within the expansion's hue window."""
    hsv = np.zeros((200, 200, 3), dtype=np.uint8)
    hsv[:, :] = [120, 200, 200]           # blue background
    hsv[60:140, 60:140] = [60, 120, 200]  # halo: same hue, lower saturation
    hsv[90:110, 90:110] = [60, 240, 200]  # core: detected
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


def _expansion_options(hue_expansion):
    return {'hsv_configs': [{'selected_color': (0, 0, 0), 'hsv_ranges': {
        'h': 120 / 360, 's': 240 / 255, 'v': 200 / 255, 'h_minus': 5 / 180, 'h_plus': 5 / 180,
        's_minus': 20 / 255, 's_plus': 15 / 255, 'v_minus': 20 / 255, 'v_plus': 20 / 255}}],
        'hue_expansion': hue_expansion, 'hue_expansion_sat_floor': 35, 'hue_expansion_val_floor': 20}


def test_hue_expansion_does_not_change_the_detection():
    """Every AOI field - pixels, area, position, radius, confidence - is what
    the detection found, with expansion on or off."""
    img = _expansion_scene()
    plain, _ = _run(_service(_expansion_options(0), min_area=1), img)
    expanded, _ = _run(_service(_expansion_options(5), min_area=1), img)

    assert len(plain.areas_of_interest) == len(expanded.areas_of_interest) == 1
    assert expanded.areas_of_interest == plain.areas_of_interest
    assert expanded.areas_of_interest[0]['area'] == 400


def test_hue_expansion_adds_the_halo_to_the_displayed_mask():
    """The viewer highlights the stored mask: expansion shows the halo there."""
    img = _expansion_scene()
    _, plain_mask = _run(_service(_expansion_options(0), min_area=1), img)
    _, expanded_mask = _run(_service(_expansion_options(5), min_area=1), img)

    assert np.count_nonzero(plain_mask) == 400
    assert np.count_nonzero(expanded_mask) == 80 * 80
    assert np.all(expanded_mask[plain_mask > 0] > 0)


def test_hue_expansion_keeps_detected_blobs_below_min_area_in_the_mask():
    """Expansion only adds to the mask. Replacing it with the expanded AOIs
    dropped every matching pixel that did not form an AOI."""
    hsv = np.zeros((100, 100, 3), dtype=np.uint8)
    hsv[:, :] = [120, 200, 200]
    hsv[10:30, 10:30] = [60, 240, 200]  # an AOI
    hsv[70:72, 70:72] = [60, 240, 200]  # 4 px: below min_area, in the mask
    img = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)

    _, plain_mask = _run(_service(_expansion_options(0), min_area=50), img)
    _, expanded_mask = _run(_service(_expansion_options(5), min_area=50), img)

    assert plain_mask[71, 71] > 0
    assert expanded_mask[71, 71] > 0


# ---------------------------------------------------------------------------
# White, grey and black targets
# ---------------------------------------------------------------------------

def test_achromatic_target_matches_every_hue():
    """A white target has no hue; its range must not keep only reddish whites.
    White with a hue window built round hue 0 dropped cool, shaded whites."""
    service = _service({'hsv_configs': [{'selected_color': (250, 250, 250), 'hsv_ranges': {
        'h': 0.0, 's': 0.02, 'v': 0.98, 'h_minus': 10 / 180, 'h_plus': 10 / 180,
        's_minus': 0.02, 's_plus': 0.12, 'v_minus': 0.15, 'v_plus': 0.02}}]})
    pixels = np.array([[[0, 20, 245], [100, 20, 245], [150, 20, 245]]], dtype=np.uint8)

    mask = service._create_mask_from_hsv_ranges(pixels, _first_ranges(service))

    assert mask[0].tolist() == [255, 255, 255]
    d = service._pixel_distances(pixels[0])
    assert d[0] == pytest.approx(d[1]) == pytest.approx(d[2])


def test_chromatic_target_keeps_its_hue_window():
    service = _service({'hsv_configs': [{'selected_color': (0, 0, 0), 'hsv_ranges': {
        'h': 0.0, 's': 0.8, 'v': 0.8, 'h_minus': 10 / 180, 'h_plus': 10 / 180,
        's_minus': 0.2, 's_plus': 0.2, 'v_minus': 0.2, 'v_plus': 0.2}}]})
    pixels = np.array([[[0, 204, 204], [100, 204, 204]]], dtype=np.uint8)

    mask = service._create_mask_from_hsv_ranges(pixels, _first_ranges(service))

    assert mask[0].tolist() == [255, 0]


# ---------------------------------------------------------------------------
# Saved option formats
# ---------------------------------------------------------------------------

def test_legacy_thresholds_run_with_their_original_bounds(test_image):
    """selected_color + thresholds (OpenCV units) detects exactly what
    ColorUtils.get_hsv_color_range defined for it."""
    options = {'selected_color': (100, 150, 200), 'hue_threshold': 8, 'saturation_threshold': 20, 'value_threshold': 20}
    service = _service(options)
    target = cv2.cvtColor(np.uint8([[[100, 150, 200]]]), cv2.COLOR_RGB2HSV)[0][0]
    from helpers.ColorUtils import ColorUtils
    expected = ColorUtils.get_hsv_color_range(target, 8, 20, 20)

    got = service._specs[0]['bounds']

    assert [(lo.tolist(), hi.tolist()) for lo, hi in got] == [(lo.tolist(), hi.tolist()) for lo, hi in expected]


def test_xml_round_tripped_legacy_options_run():
    """ADIAT_Data.xml hands every option back as a string, '' for a stored 0."""
    service = _service({'selected_color': '(100, 150, 200)', 'hue_threshold': '8',
                        'saturation_threshold': '', 'value_threshold': '20'})
    hsv = np.zeros((60, 60, 3), dtype=np.uint8)
    hsv[10:30, 10:30] = cv2.cvtColor(np.uint8([[[100, 150, 200]]]), cv2.COLOR_RGB2HSV)[0][0]
    img = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)

    result, _ = _run(service, img)

    assert result.error_message is None
    assert len(result.areas_of_interest) == 1


def test_unreadable_options_fail_clearly():
    service = _service({'hsv_configs': "[{'selected_color': (1, 2, 3), 'hsv_ranges': "})
    result, _ = _run(service, np.zeros((20, 20, 3), dtype=np.uint8))
    assert "Unreadable HSV Color Range options" in result.error_message
