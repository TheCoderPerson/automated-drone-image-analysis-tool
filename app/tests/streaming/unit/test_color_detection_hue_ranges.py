"""Hue handling in live-video colour detection.

Colour ranges reach the service as fractions of the hue circle and the settings
screens keep them as whole OpenCV units. These tests pin the conversion between
the two (hue 0-179, wrapping at 180) and the path from a screen to the service.
"""

import cv2
import numpy as np
import pytest
from unittest.mock import Mock, patch
from PySide6.QtGui import QColor

from algorithms.streaming.ColorDetection.controllers.ColorDetectionController import ColorDetectionController
from algorithms.streaming.ColorDetection.controllers.ColorDetectionWizardController import ColorDetectionWizardController
from algorithms.streaming.ColorDetection.services.ColorDetectionService import ColorDetectionService, HSVConfig
from algorithms.streaming.ColorDetection.views.ColorDetectionControlWidget import ColorDetectionControlWidget


def _ranges(hue, minus, plus, s_minus=0.5, v_minus=0.5):
    """Fractional range for a fully saturated, bright colour, hue given in OpenCV units."""
    return {
        'h': hue / 180, 's': 1.0, 'v': 1.0,
        'h_minus': minus / 180, 'h_plus': plus / 180,
        's_minus': s_minus, 's_plus': 0.0,
        'v_minus': v_minus, 'v_plus': 0.0,
    }


def _service(hsv_ranges_list=None, hsv_ranges=None):
    service = ColorDetectionService()
    service.update_config(HSVConfig(
        target_color_rgb=(255, 0, 0),
        hsv_ranges_list=hsv_ranges_list,
        hsv_ranges=hsv_ranges,
        min_area=100,
        max_area=50000,
        morphology_enabled=False,
    ))
    return service


def _bounds(service):
    """The service's cv2.inRange bounds as plain tuples."""
    return [
        (tuple(int(value) for value in lower), tuple(int(value) for value in upper))
        for lower, upper in service._hsv_ranges
    ]


def _hue_spans(service):
    return sorted((lower[0], upper[0]) for lower, upper in _bounds(service))


def _frame_with_squares(*hues, saturation=255, value=255):
    """Black BGR frame with one 30x30 square per hue (OpenCV units), left to right."""
    hsv = np.zeros((70, 20 + 50 * len(hues), 3), dtype=np.uint8)
    for index, hue in enumerate(hues):
        left = 20 + 50 * index
        hsv[20:50, left:left + 30] = (hue, saturation, value)
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


def _square_index(detection):
    """Which square of _frame_with_squares a detection sits on."""
    return (detection.centroid[0] - 20) // 50


@pytest.fixture
def controller(qapp, algorithm_config, mock_logger):
    with patch('algorithms.streaming.ColorDetection.controllers.ColorDetectionController.LoggerService',
               return_value=mock_logger):
        controller = ColorDetectionController(algorithm_config, 'dark')
    yield controller
    controller.cleanup()


def _screen_range(color, hue_minus=20, hue_plus=20, sat=50, val=50):
    """A colour range as the settings screens store it: whole OpenCV units."""
    return {
        'name': 'Color_1', 'color': color,
        'hue_minus': hue_minus, 'hue_plus': hue_plus,
        'sat_minus': sat, 'sat_plus': sat,
        'val_minus': val, 'val_plus': val,
    }


# --------------------------------------------------------------------------
# Service: fractional ranges -> OpenCV bounds
# --------------------------------------------------------------------------

def test_hue_centre_and_widths_use_the_180_unit_circle():
    """Half way round the circle is hue 90, and a 20-unit width stays 20 units."""
    service = _service([_ranges(90, 20, 20)])

    assert _bounds(service) == [((70, 127, 127), (110, 255, 255))]


@pytest.mark.parametrize("width", range(0, 91, 3))
def test_every_whole_hue_width_survives_the_conversion(width):
    service = _service([_ranges(90, width, width)])

    low, high = max(0, 90 - width), min(179, 90 + width)
    assert _hue_spans(service) == [(low, high)]


def test_red_range_is_split_across_the_hue_boundary():
    """A range centred on hue 0 covers the hues just below 180 as well."""
    service = _service([_ranges(0, 10, 10)])

    assert _hue_spans(service) == [(0, 10), (170, 179)]


def test_single_range_is_split_across_the_hue_boundary():
    """The older single-range setting takes the same path."""
    service = _service(hsv_ranges=_ranges(175, 10, 10))

    assert _hue_spans(service) == [(0, 5), (165, 179)]


def test_range_covering_the_whole_circle_is_one_full_span():
    service = _service([_ranges(40, 90, 90)])

    assert _hue_spans(service) == [(0, 179)]


@pytest.mark.parametrize("hue", [-1.0, -0.25])
def test_colour_without_a_hue_still_gets_a_range(hue):
    """Qt reports hue -1 for white, grey and black; it must not disable detection."""
    ranges = _ranges(0, 20, 20)
    ranges.update({'h': hue, 's': 0.0, 's_minus': 0.0, 's_plus': 0.2})
    service = _service([ranges])

    assert service._hsv_ranges, "no usable range was built"
    for lower, upper in _bounds(service):
        assert all(0 <= value <= 255 for value in lower + upper)
        assert lower[0] <= upper[0] <= 179


def test_red_is_detected_on_both_sides_of_the_hue_boundary():
    service = _service([_ranges(0, 10, 10)])
    frame = _frame_with_squares(175, 5, 60)

    detections = service.detect_colors(frame, 0.0)

    assert sorted(_square_index(d) for d in detections) == [0, 1]


def test_detection_after_a_wrapped_colour_keeps_its_own_colour_id():
    """Red takes two inRange bounds; the colour that follows it is still colour 1."""
    service = _service([_ranges(0, 10, 10), _ranges(120, 10, 10)])
    frame = _frame_with_squares(175, 5, 120)

    detections = service.detect_colors(frame, 0.0)

    assert {_square_index(d): d.color_id for d in detections} == {0: 0, 1: 0, 2: 1}


def test_unmatched_region_is_assigned_to_the_nearest_colour():
    """A region outside every range goes to the colour whose centre is closest in hue."""
    service = _service([_ranges(60, 5, 5), _ranges(120, 5, 5)])
    frame = _frame_with_squares(50)
    contour = np.array([[[20, 20]], [[49, 20]], [[49, 49]], [[20, 49]]], dtype=np.int32)
    config = service.get_config()

    detections = service._process_contours([contour], 0.0, config, frame, service._hsv_ranges)

    assert [d.color_id for d in detections] == [0]


def test_nearest_colour_measures_hue_around_the_circle():
    """Hue 178 is 2 units from red at 0 and 58 from blue at 120."""
    service = _service([_ranges(120, 5, 5), _ranges(0, 1, 1)])
    frame = _frame_with_squares(178)
    contour = np.array([[[20, 20]], [[49, 20]], [[49, 49]], [[20, 49]]], dtype=np.int32)
    config = service.get_config()

    detections = service._process_contours([contour], 0.0, config, frame, service._hsv_ranges)

    assert [d.color_id for d in detections] == [1]


# --------------------------------------------------------------------------
# Settings screens -> service
# --------------------------------------------------------------------------

def test_controller_hands_the_service_the_units_shown_on_screen(controller):
    """Green +/-20 hue units on screen is hue 40-80 in the service."""
    config = controller._convert_to_hsv_config({'color_ranges': [_screen_range(QColor(0, 255, 0))]})
    service = ColorDetectionService()
    service.update_config(config)

    assert _bounds(service) == [((40, 205, 205), (80, 255, 255))]


def test_controller_red_range_reaches_the_service_wrapped(controller):
    config = controller._convert_to_hsv_config({'color_ranges': [_screen_range(QColor(255, 0, 0))]})
    service = ColorDetectionService()
    service.update_config(config)

    assert _hue_spans(service) == [(0, 20), (160, 179)]


@pytest.mark.parametrize("color", [QColor(255, 255, 255), QColor(128, 128, 128), QColor(0, 0, 0)])
def test_controller_accepts_a_colour_without_a_hue(controller, color):
    config = controller._convert_to_hsv_config({'color_ranges': [_screen_range(color)]})
    service = ColorDetectionService()
    service.update_config(config)

    assert service._hsv_ranges, "no usable range was built"


def test_control_widget_keeps_whole_hue_units_through_its_rows(qapp):
    """Showing ranges in the row widgets and reading them back changes nothing."""
    widget = ColorDetectionControlWidget()
    widths = [(1, 2), (15, 30), (20, 20), (51, 60), (61, 7), (89, 90)]
    widget.color_ranges = [
        _screen_range(QColor(0, 255, 0), hue_minus=minus, hue_plus=plus, sat=37, val=141)
        for minus, plus in widths
    ]

    widget._update_color_ranges_display()
    config = widget.get_config()

    assert [(r['hue_minus'], r['hue_plus']) for r in config['color_ranges']] == widths
    assert {(r['sat_minus'], r['sat_plus'], r['val_minus'], r['val_plus']) for r in config['color_ranges']} == {(37, 37, 141, 141)}


def test_control_widget_picker_selection_keeps_the_chosen_colour_and_widths(qapp):
    """A colour picked half way round the circle is hue 90 with the widths chosen."""
    widget = ColorDetectionControlWidget()
    widget.recent_colors_service = Mock()
    widget._on_hsv_selected_from_picker({
        'h': 0.5, 's': 1.0, 'v': 1.0,
        'h_minus': 20 / 180, 'h_plus': 25 / 180,
        's_minus': 0.2, 's_plus': 0.2, 'v_minus': 0.2, 'v_plus': 0.2,
    })

    added = widget.color_ranges[-1]
    assert (added['hue_minus'], added['hue_plus']) == (20, 25)
    assert (added['sat_minus'], added['val_plus']) == (51, 51)
    assert added['color'].rgb() == QColor(0, 255, 255).rgb()


def test_wizard_options_keep_whole_hue_units(qapp):
    """Ranges loaded into the wizard come back out in the same whole units."""
    wizard = ColorDetectionWizardController(config={}, theme='dark')
    wizard.recent_colors_service = Mock()
    widths = [(15, 30), (20, 20), (51, 60), (61, 7)]
    wizard.load_options({'color_ranges': [
        _screen_range(QColor(0, 255, 0), hue_minus=minus, hue_plus=plus, sat=37, val=141)
        for minus, plus in widths
    ]})

    saved = wizard.get_options()['color_ranges']

    assert [(r['hue_minus'], r['hue_plus']) for r in saved] == widths
    assert {(r['sat_minus'], r['sat_plus'], r['val_minus'], r['val_plus']) for r in saved} == {(37, 37, 141, 141)}
