"""Tests for the HSV Color Range settings screens.

Covers the path from what the user configures (main widget, wizard, range
picker, pick-from-image assistant, View Range preview) to what the detection
service receives, so that every screen describes a range the same way the
service reads it.
"""

import os
import tempfile
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor

from algorithms.images.HSVColorRange.controllers.HSVColorRangeController import HSVColorRangeController
from algorithms.images.HSVColorRange.controllers.HSVColorRangeWizardController import HSVColorRangeWizardController
from algorithms.images.HSVColorRange.services.HSVColorRangeService import HSVColorRangeService
from algorithms.images.HSVColorRange.views.HSVColorRangeAssistant import HSVColorRangeAssistant
from algorithms.images.HSVColorRange.views.HSVRangePickerWidget import HSVRangePickerWidget
from algorithms.Shared.views.ColorRangeDialog import ColorRangeDialog
from algorithms.Shared.views.HSVColorRangeRangeViewer import HSVColorRangeRangeViewer
from algorithms.Shared.views.HSVColorRowWidget import HSVColorRowWidget
from algorithms.Shared.views.HSVColorRowWizardWidget import HSVColorRowWizardWidget
from helpers.ColorUtils import ColorUtils

CONFIG = {
    'name': 'HSVColorRange',
    'label': 'Color Range (HSV)',
    'controller': 'HSVColorRangeController',
    'wizard_controller': 'HSVColorRangeWizardController',
    'service': 'HSVColorRangeService',
    'combine_overlapping_aois': True,
    'platforms': ['Windows', 'Darwin'],
    'type': 'RGB',
}

RANGE_KEYS = ('h', 's', 'v', 'h_minus', 'h_plus', 's_minus', 's_plus', 'v_minus', 'v_plus')


@pytest.fixture
def controller(qtbot):
    widget = HSVColorRangeController(CONFIG, 'Dark')
    qtbot.addWidget(widget)
    # get_options records the colours it returns as "recent"; keep that out of stored settings
    widget.recent_colors_service = MagicMock()
    return widget


@pytest.fixture
def wizard(qtbot):
    widget = HSVColorRangeWizardController(CONFIG, 'Dark')
    qtbot.addWidget(widget)
    return widget


def _new_wizard(qtbot):
    widget = HSVColorRangeWizardController(CONFIG, 'Dark')
    qtbot.addWidget(widget)
    return widget


def _hue_strip(saturation=200, value=200):
    """HSV image holding every OpenCV hue once."""
    strip = np.zeros((1, 180, 3), dtype=np.uint8)
    strip[0, :, 0] = np.arange(180)
    strip[0, :, 1] = saturation
    strip[0, :, 2] = value
    return strip


def _matched_hues(mask):
    return np.nonzero(mask[0])[0].tolist()


def _image_with_patch(rgb, background=(0, 0, 255)):
    img = np.zeros((80, 120, 3), dtype=np.uint8)
    img[:, :] = background[::-1]
    img[20:40, 30:60] = rgb[::-1]
    return img


def _detect(options, img):
    service = HSVColorRangeService(identifier=(255, 0, 0), min_area=1, max_area=0, aoi_radius=2,
                                   combine_aois=False, options=options)
    with tempfile.TemporaryDirectory() as tmpdir:
        return service.process_image(img, os.path.join(tmpdir, "t.jpg"), tmpdir, tmpdir)


def _ranges(h, h_minus, h_plus, s=1.0, v=1.0, sv_width=0.2):
    return {'h': h, 's': s, 'v': v, 'h_minus': h_minus, 'h_plus': h_plus,
            's_minus': sv_width, 's_plus': sv_width, 'v_minus': sv_width, 'v_plus': sv_width}


# ---------------------------------------------------------------------------
# Colour row (main widget)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("rgb", [(255, 255, 255), (128, 128, 128), (0, 0, 0)])
def test_row_gives_hueless_colours_a_valid_hue(qtbot, rgb):
    """Qt reports hue -1 for white, grey and black; the row must not store it."""
    row = HSVColorRowWidget(color=QColor(*rgb))
    qtbot.addWidget(row)

    assert row.get_hsv_ranges()['h'] == 0.0

    # ...and neither must later colour changes
    row.set_color(QColor(200, 30, 30))
    row.set_color(QColor(*rgb))
    assert row.get_hsv_ranges()['h'] == 0.0
    row._on_color_changed(QColor(*rgb))
    assert row.get_hsv_ranges()['h'] == 0.0


def test_row_default_hue_range_is_twenty_opencv_units(qtbot):
    row = HSVColorRowWidget(color=QColor(30, 60, 220))
    qtbot.addWidget(row)
    ranges = row.get_hsv_ranges()

    assert ColorUtils.hue_width_fraction_to_cv(ranges['h_minus']) == 20
    assert ColorUtils.hue_width_fraction_to_cv(ranges['h_plus']) == 20

    row.set_color(QColor(30, 220, 60))
    assert ColorUtils.hue_width_fraction_to_cv(row.get_hsv_ranges()['h_minus']) == 20


def test_row_legacy_hue_widths_are_opencv_units(qtbot):
    row = HSVColorRowWidget(color=QColor(30, 60, 220), h_minus=15, h_plus=10,
                            s_minus=20, s_plus=30, v_minus=40, v_plus=50)
    qtbot.addWidget(row)
    ranges = row.get_hsv_ranges()

    assert ColorUtils.hue_width_fraction_to_cv(ranges['h_minus']) == 15
    assert ColorUtils.hue_width_fraction_to_cv(ranges['h_plus']) == 10
    assert (ranges['s_minus'], ranges['s_plus'], ranges['v_minus'], ranges['v_plus']) == (0.2, 0.3, 0.4, 0.5)


def test_row_keeps_saved_centre_when_it_describes_the_colour(qtbot):
    """Reloading settings must not shift the centre the ranges were built around."""
    saved = _ranges(0.61234, 0.05, 0.05, s=0.8123, v=0.7456)
    color = QColor.fromHsvF(saved['h'], saved['s'], saved['v'])
    row = HSVColorRowWidget(color=QColor(color.red(), color.green(), color.blue()), hsv_ranges=saved)
    qtbot.addWidget(row)

    ranges = row.get_hsv_ranges()
    assert (ranges['h'], ranges['s'], ranges['v']) == (saved['h'], saved['s'], saved['v'])


def test_row_uses_the_colour_when_saved_centre_describes_another(qtbot):
    saved = _ranges(0.5, 0.05, 0.05)       # cyan
    row = HSVColorRowWidget(color=QColor(255, 0, 0), hsv_ranges=saved)
    qtbot.addWidget(row)

    ranges = row.get_hsv_ranges()
    assert (ranges['h'], ranges['s'], ranges['v']) == (0.0, 1.0, 1.0)
    assert ranges['h_minus'] == 0.05


def test_row_hueless_colour_keeps_its_saved_hue(qtbot):
    saved = _ranges(0.3, 0.05, 0.05, s=0.0, v=128 / 255)
    row = HSVColorRowWidget(color=QColor(128, 128, 128), hsv_ranges=saved)
    qtbot.addWidget(row)

    assert row.get_hsv_ranges()['h'] == 0.3


@pytest.mark.parametrize("rgb", [(255, 255, 255), (128, 128, 128), (0, 0, 0)])
def test_hueless_colour_added_in_main_widget_is_detected(controller, rgb):
    """End to end: picking white, grey or black used to fail every image."""
    controller.add_color_row(QColor(*rgb))
    options = controller.get_options()

    result = _detect(options, _image_with_patch(rgb))

    assert result.error_message is None
    assert len(result.areas_of_interest) == 1
    assert len(result.areas_of_interest[0]['detected_pixels']) == 20 * 30


# ---------------------------------------------------------------------------
# View Range preview
# ---------------------------------------------------------------------------

@pytest.fixture(scope='module')
def range_viewer(app):
    """One View Range dialog shared by the mask tests (building its palettes is slow)."""
    viewer = HSVColorRangeRangeViewer(hsv_ranges_list=[{'hsv_ranges': _ranges(0.0, 20 / 360, 20 / 360)}])
    yield viewer
    viewer.deleteLater()


def test_view_range_dialog_builds_from_fractional_ranges(range_viewer):
    assert range_viewer.selectedLayout.count() == 3
    assert range_viewer.unselectedLayout.count() == 3


@pytest.mark.parametrize("hsv_ranges", [
    _ranges(0.0, 20 / 360, 20 / 360),            # red, wraps below 0
    _ranges(350 / 360, 10 / 360, 30 / 360),      # wraps above 179
    _ranges(280 / 360, 20 / 360, 20 / 360),      # no wrap
    _ranges(0.25, 0.5, 0.5),                     # whole circle
    _ranges(-1.0, 20 / 180, 20 / 180, s=0.0, v=1.0, sv_width=0.5),  # white saved with Qt's hue -1
], ids=["red", "wraps-high", "no-wrap", "full-circle", "invalid-hue"])
def test_view_range_shows_exactly_what_the_service_detects(range_viewer, hsv_ranges):
    """The preview used to clamp hue before testing for a wrap, hiding half of every red range."""
    service = HSVColorRangeService((255, 0, 0), 1, 0, 2, False, {})
    for saturation, value in ((200, 200), (255, 255), (20, 250)):
        palette = _hue_strip(saturation, value)
        preview = range_viewer.generate_combined_hsv_mask(palette, [{'rgb': (0, 0, 0), 'hsv_ranges': hsv_ranges}])
        detected = service._create_mask_from_hsv_ranges(palette, hsv_ranges)
        assert np.array_equal(preview, detected)


def test_view_range_wraps_hue_for_opencv_unit_configs(range_viewer):
    """Configs given as an RGB centre plus OpenCV-unit widths (the streaming screens)."""
    config = {'rgb': (255, 0, 0), 'hue_minus': 10, 'hue_plus': 10,
              'sat_minus': 100, 'sat_plus': 100, 'val_minus': 100, 'val_plus': 100}
    mask = range_viewer.generate_combined_hsv_mask(_hue_strip(), [config])
    assert _matched_hues(mask) == list(range(0, 11)) + list(range(170, 180))

    config = dict(config, rgb=(255, 0, 42), hue_minus=5, hue_plus=15)    # hue 175
    mask = range_viewer.generate_combined_hsv_mask(_hue_strip(), [config])
    assert _matched_hues(mask) == list(range(0, 11)) + list(range(170, 180))


def test_view_range_combines_several_colours(range_viewer):
    configs = [{'hsv_ranges': _ranges(0.0, 5 / 180, 5 / 180)},
               {'rgb': (0, 0, 255), 'hue_minus': 2, 'hue_plus': 2,
                'sat_minus': 100, 'sat_plus': 100, 'val_minus': 100, 'val_plus': 100}]
    mask = range_viewer.generate_combined_hsv_mask(_hue_strip(255, 255), configs)
    assert _matched_hues(mask) == list(range(0, 6)) + list(range(118, 123)) + list(range(175, 180))


def test_legacy_import_paths_resolve_to_the_shared_classes():
    from algorithms.images.HSVColorRange.controllers.HSVColorRangeViewerController import (
        HSVColorRangeRangeViewer as LegacyViewer)
    from algorithms.images.HSVColorRange.views.HSVColorRowWizardWidget import (
        HSVColorRowWizardWidget as LegacyWizardRow)

    assert LegacyViewer is HSVColorRangeRangeViewer
    assert LegacyWizardRow is HSVColorRowWizardWidget


# ---------------------------------------------------------------------------
# Main widget controller
# ---------------------------------------------------------------------------

def test_controller_view_range_passes_each_rows_ranges_unchanged(controller):
    controller.add_color_row(QColor(255, 0, 0))
    controller.add_color_row(QColor(30, 60, 220))

    with patch('algorithms.images.HSVColorRange.controllers.HSVColorRangeController.HSVColorRangeRangeViewer') as viewer:
        controller.view_range_button_clicked()

    viewer.assert_called_once()
    passed = viewer.call_args.kwargs['hsv_ranges_list']
    assert [entry['rgb'] for entry in passed] == [(255, 0, 0), (30, 60, 220)]
    assert [entry['hsv_ranges'] for entry in passed] == [row.get_hsv_ranges() for row in controller.color_rows]
    viewer.return_value.exec.assert_called_once()


def test_controller_options_survive_a_save_and_reload(controller, qtbot):
    saved = _ranges(0.61234, 15 / 180, 10 / 180, s=0.8123, v=0.7456)
    controller._on_hsv_selected_from_menu(saved)
    controller.add_color_row(QColor(255, 255, 255))
    options = controller.get_options()

    reloaded = HSVColorRangeController(CONFIG, 'Dark')
    qtbot.addWidget(reloaded)
    reloaded.recent_colors_service = MagicMock()
    # Options come back from ADIAT_Data.xml as strings
    reloaded.load_options({key: str(value) for key, value in options.items()})

    assert reloaded.get_options() == options
    first = options['hsv_configs'][0]['hsv_ranges']
    assert (first['h'], first['s'], first['v']) == (saved['h'], saved['s'], saved['v'])


def test_controller_legacy_threshold_keys_are_rounded_not_truncated(controller):
    controller._on_hsv_selected_from_menu(_ranges(0.6, 15 / 180, 15 / 180, s=0.8, v=0.7, sv_width=0.5))
    options = controller.get_options()

    assert options['hue_threshold'] == 15
    assert options['saturation_threshold'] == 128
    assert options['value_threshold'] == 128


@pytest.mark.parametrize("options", [
    {'hsv_configs': [{'hsv_ranges': _ranges(240 / 360, 0.05, 0.05)}]},
    {'hsv_configs': [{'selected_color': None, 'hsv_ranges': _ranges(240 / 360, 0.05, 0.05)}]},
    {'hsv_ranges': _ranges(240 / 360, 0.05, 0.05)},
    {'hsv_ranges': str(_ranges(240 / 360, 0.05, 0.05)), 'selected_color': None},
], ids=["config-without-colour", "config-with-null-colour", "legacy-ranges-only", "legacy-ranges-as-string"])
def test_controller_loads_ranges_saved_without_a_selected_color(controller, options):
    """These entries used to be dropped silently, leaving an empty colour list."""
    controller.load_options(options)

    assert len(controller.color_rows) == 1
    assert controller.color_rows[0].get_rgb() == (0, 0, 255)
    assert controller.color_rows[0].get_hsv_ranges()['h_minus'] == 0.05


def test_controller_loads_oldest_threshold_format_in_opencv_units(controller):
    """Thresholds are stored in OpenCV units; saturation/value used to be read as percentages."""
    options = {'selected_color': (30, 60, 220), 'hue_threshold': 10,
               'saturation_threshold': 51, 'value_threshold': 102}
    controller.load_options(options)

    ranges = controller.color_rows[0].get_hsv_ranges()
    assert ColorUtils.hue_width_fraction_to_cv(ranges['h_minus']) == 10
    assert ColorUtils.hue_width_fraction_to_cv(ranges['h_plus']) == 10
    assert ranges['s_minus'] == pytest.approx(0.2)
    assert ranges['s_plus'] == pytest.approx(0.2)
    assert ranges['v_minus'] == pytest.approx(0.4)
    assert ranges['v_plus'] == pytest.approx(0.4)

    # The row then describes the same window the service builds from those keys
    palette = np.zeros((1, 1, 3), dtype=np.uint8)
    for offset, expected in ((51, 255), (52, 0)):
        target = cv2.cvtColor(np.uint8([[[30, 60, 220]]]), cv2.COLOR_RGB2HSV)[0][0].astype(int)
        palette[0, 0] = (target[0], target[1] - offset, target[2])
        assert ColorUtils.hsv_mask_from_fraction_ranges(palette, ranges)[0, 0] == expected


def test_controller_ignores_unreadable_saved_colours(controller):
    controller.load_options({'hsv_configs': [
        {'selected_color': None, 'hsv_ranges': None},
        {'selected_color': (1, 2), 'hsv_ranges': None},
        {'selected_color': (1, 2, 'x'), 'hsv_ranges': {'h': 0.5}},
        {'selected_color': (30, 60, 220), 'hsv_ranges': _ranges(0.6, 0.05, 0.05)},
    ]})
    assert [row.get_rgb() for row in controller.color_rows] == [(30, 60, 220)]


# ---------------------------------------------------------------------------
# Wizard
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("index", range(len(HSVColorRowWizardWidget.TOLERANCE_PRESETS)))
def test_wizard_preset_reaches_the_service_at_its_stated_width(wizard, index):
    """Dividing by 179 and truncating made "Moderate" (15) arrive as 14."""
    h_range, s_range, v_range = HSVColorRowWizardWidget.TOLERANCE_PRESETS[index][1]
    wizard.add_color_row(QColor(30, 60, 220), index)

    ranges = wizard.get_options()['hsv_configs'][0]['hsv_ranges']
    window = ColorUtils.hsv_fraction_ranges_to_cv_window(ranges)

    assert (window['h_minus'], window['h_plus']) == (h_range, h_range)
    target = cv2.cvtColor(np.uint8([[[30, 60, 220]]]), cv2.COLOR_RGB2HSV)[0][0].astype(int)
    assert window['s_low'] == max(0, target[1] - s_range)
    assert window['v_low'] == max(0, target[2] - v_range)


def test_wizard_options_restore_presets_and_custom_ranges(wizard, qtbot):
    """Back/Next in the wizard reloads its own options; that used to read the wrong key."""
    custom = _ranges(0.61234, 12 / 180, 7 / 180, s=0.8123, v=0.7456)
    wizard.add_color_row(QColor(255, 0, 0), 3)
    wizard._on_hsv_selected_from_picker(dict(custom, center_hsv=(110, 207, 190)))
    wizard.add_color_row(QColor(255, 255, 255), 0)
    options = wizard.get_options()

    reloaded = _new_wizard(qtbot)
    reloaded.load_options(options)

    assert [row.has_hsv_ranges() for row in reloaded.color_rows] == [False, True, False]
    assert [row.get_tolerance_index() for row in reloaded.color_rows if not row.has_hsv_ranges()] == [3, 0]
    assert {key: reloaded.color_rows[1].get_hsv_ranges_fractional()[key] for key in RANGE_KEYS} == custom
    assert reloaded.get_options() == options

    # ...and from the string form options take when saved to ADIAT_Data.xml
    from_strings = _new_wizard(qtbot)
    from_strings.load_options({key: str(value) for key, value in options.items()})
    assert from_strings.get_options() == options


def test_wizard_options_are_readable_by_the_main_widget(wizard, controller):
    wizard.add_color_row(QColor(255, 0, 0), 3)
    wizard._on_hsv_selected_from_picker(_ranges(0.61234, 12 / 180, 7 / 180, s=0.8123, v=0.7456))
    options = wizard.get_options()

    controller.load_options(options)

    wizard_ranges = [config['hsv_ranges'] for config in options['hsv_configs']]
    main_ranges = [{key: row.get_hsv_ranges()[key] for key in RANGE_KEYS} for row in controller.color_rows]
    assert main_ranges == wizard_ranges


def test_wizard_loads_settings_written_by_the_main_widget(wizard):
    preset_old_form = dict(_ranges(0.0, 15 / 179, 15 / 179), s_minus=75 / 255, s_plus=75 / 255,
                           v_minus=75 / 255, v_plus=75 / 255)
    custom = _ranges(0.61234, 12 / 180, 7 / 180, s=0.8123, v=0.7456)
    custom_rgb = QColor.fromHsvF(custom['h'], custom['s'], custom['v'])
    wizard.load_options({'hsv_configs': [
        {'selected_color': (255, 0, 0), 'hsv_ranges': preset_old_form},
        {'selected_color': (custom_rgb.red(), custom_rgb.green(), custom_rgb.blue()), 'hsv_ranges': custom},
        {'hsv_ranges': _ranges(240 / 360, 0.3, 0.3)},
    ]})

    first, second, third = wizard.color_rows
    assert not first.has_hsv_ranges() and first.get_tolerance_index() == 2
    assert second.has_hsv_ranges() and second.get_hsv_ranges_fractional() == custom
    assert third.has_hsv_ranges() and third.get_rgb() == (0, 0, 255)


@pytest.mark.parametrize("options, expected_index", [
    ({'color_ranges': [{'selected_color': (255, 0, 0), 'tolerance_index': 4}]}, 4),
    ({'color_ranges': "[{'selected_color': (255, 0, 0)}]"}, 2),
    ({'selected_color': (255, 0, 0), 'tolerance_index': 1}, 1),
    ({'selected_color': '(255, 0, 0)'}, 2),
], ids=["list-with-index", "list-as-string", "single-with-index", "single-as-string"])
def test_wizard_still_loads_older_option_formats(wizard, options, expected_index):
    wizard.load_options(options)

    assert len(wizard.color_rows) == 1
    assert wizard.color_rows[0].get_rgb() == (255, 0, 0)
    assert not wizard.color_rows[0].has_hsv_ranges()
    assert wizard.color_rows[0].get_tolerance_index() == expected_index


def test_wizard_load_options_replaces_existing_rows_and_skips_bad_entries(wizard):
    wizard.add_color_row(QColor(1, 2, 3))
    wizard.load_options({'hsv_configs': [
        {'selected_color': 'garbage(', 'hsv_ranges': None},
        'not-a-dict',
        {'selected_color': (30, 60, 220), 'tolerance_index': 1},
    ]})

    assert [row.get_rgb() for row in wizard.color_rows] == [(30, 60, 220)]
    assert wizard.color_rows[0].get_tolerance_index() == 1


def test_wizard_picker_selection_uses_the_fractional_centre(wizard):
    picked = dict(_ranges(359 / 360, 0.05, 0.05), center_hsv=(0, 255, 255))
    wizard._on_hsv_selected_from_picker(picked)

    expected = QColor.fromHsvF(359 / 360, 1.0, 1.0)
    assert wizard.color_rows[0].get_rgb() == (expected.red(), expected.green(), expected.blue())
    assert wizard.color_rows[0].get_hsv_ranges_fractional() == picked


def test_wizard_picker_selection_accepts_opencv_centre_only(wizard):
    wizard._on_hsv_selected_from_picker({'center_hsv': (120, 255, 255)})
    assert wizard.color_rows[0].get_rgb() == (0, 0, 255)

    wizard._on_hsv_selected_from_picker({'unrelated': 1})
    assert len(wizard.color_rows) == 1


def test_wizard_view_range_passes_fractional_ranges_for_both_row_kinds(wizard):
    custom = _ranges(0.61234, 12 / 180, 7 / 180, s=0.8123, v=0.7456)
    wizard.add_color_row(QColor(255, 0, 0), 2)
    wizard._on_hsv_selected_from_picker(custom)

    with patch('algorithms.images.HSVColorRange.controllers.HSVColorRangeWizardController.HSVColorRangeRangeViewer') as viewer:
        wizard.view_range_button_clicked()

    passed = viewer.call_args.kwargs['hsv_ranges_list']
    assert passed[0]['rgb'] == (255, 0, 0)
    assert ColorUtils.hue_width_fraction_to_cv(passed[0]['hsv_ranges']['h_minus']) == 15
    assert passed[1]['hsv_ranges'] == custom
    # What the preview is given is what the service is given
    assert [entry['hsv_ranges'] for entry in passed] == [c['hsv_ranges'] for c in wizard.get_options()['hsv_configs']]


@pytest.mark.parametrize("rgb", [(255, 255, 255), (128, 128, 128), (0, 0, 0)])
def test_hueless_colour_added_in_wizard_is_detected(wizard, rgb):
    wizard.add_color_row(QColor(*rgb), 2)
    options = wizard.get_options()

    assert options['hsv_configs'][0]['hsv_ranges']['h'] == 0.0
    result = _detect(options, _image_with_patch(rgb))
    assert result.error_message is None
    assert len(result.areas_of_interest) == 1


def test_wizard_row_recognises_presets_in_old_and_new_form():
    for index, (_label, (h_range, s_range, v_range)) in enumerate(HSVColorRowWizardWidget.TOLERANCE_PRESETS):
        for hue_units in (179.0, 180.0):
            ranges = {'h': 0.1, 's': 0.5, 'v': 0.5,
                      'h_minus': h_range / hue_units, 'h_plus': h_range / hue_units,
                      's_minus': s_range / 255, 's_plus': s_range / 255,
                      'v_minus': v_range / 255, 'v_plus': v_range / 255}
            assert HSVColorRowWizardWidget.tolerance_index_for_ranges(ranges) == index

    assert HSVColorRowWizardWidget.tolerance_index_for_ranges(_ranges(0.1, 0.07, 0.07)) is None
    assert HSVColorRowWizardWidget.tolerance_index_for_ranges({'h': 0.1}) is None
    assert HSVColorRowWizardWidget.tolerance_index_for_ranges(None) is None


# ---------------------------------------------------------------------------
# Range picker
# ---------------------------------------------------------------------------

def test_range_picker_reports_rounded_opencv_values(qtbot):
    picker = HSVRangePickerWidget()
    qtbot.addWidget(picker)
    picker.h, picker.s, picker.v = 280 / 360, 0.5, 1.0
    picker.h_minus = picker.h_plus = 20 / 360
    picker.s_minus = picker.s_plus = 75 / 255
    picker.v_minus = picker.v_plus = 0.2

    ranges = picker.get_hsv_ranges()

    assert ranges['center'] == (140, 128, 255)
    assert ranges['ranges'] == ((10, 10), (75, 75), (51, 51))


def test_range_picker_applies_assistant_ranges_on_the_180_unit_scale(qtbot):
    picker = HSVRangePickerWidget()
    qtbot.addWidget(picker)
    picker.apply_hsv_assistant_ranges({
        'h_center': 90, 's_center': 255, 'v_center': 127.5,
        'h_minus': 10 / 180, 'h_plus': 5 / 180, 's_minus': 0.1, 's_plus': 0.2, 'v_minus': 0.3, 'v_plus': 0.4})

    assert (picker.h, picker.s, picker.v) == (0.5, 1.0, 0.5)
    assert picker.get_hsv_ranges()['center'][0] == 90
    assert picker.get_hsv_ranges()['ranges'][0] == (10, 5)


def test_range_picker_keeps_the_exact_centre_of_dark_pale_colours(qtbot):
    """The centre used to be snapped to the 8-bit hex field, moving the hue of such colours."""
    picker = HSVRangePickerWidget()
    qtbot.addWidget(picker)
    picker.apply_hsv_assistant_ranges({
        'h_center': 16.4, 's_center': 60, 'v_center': 50,
        'h_minus': 2.4 / 180, 'h_plus': 2.6 / 180, 's_minus': 0.1, 's_plus': 0.1, 'v_minus': 0.1, 'v_plus': 0.1})

    assert picker.h == pytest.approx(16.4 / 180)
    assert (picker.s, picker.v) == (pytest.approx(60 / 255), pytest.approx(50 / 255))
    ranges = picker.get_hsv_ranges()
    assert ranges['center'] == (16, 60, 50)
    assert ranges['ranges'][0] == (2, 3)

    # Dragging the hue ring or the SV square keeps exact values too
    picker.on_hue_changed(0.123456, 0.01, 0.02)
    assert picker.h == 0.123456
    picker.set_hsv(0.654321, 0.2345, 0.1987)
    assert (picker.h, picker.s, picker.v) == (0.654321, 0.2345, 0.1987)


def test_range_picker_typed_hex_sets_the_colour_and_is_left_as_typed(qtbot):
    picker = HSVRangePickerWidget()
    qtbot.addWidget(picker)
    picker.hex_input.setText("#808080")

    assert picker.hex_input.text() == "#808080"
    assert (picker.s, picker.v) == (0.0, pytest.approx(128 / 255))

    picker.hex_input.setText("#1E3CDC")
    assert picker.hsv_to_rgb(picker.h, picker.s, picker.v) == (30, 60, 220)
    assert picker.hex_input.text() == "#1E3CDC"


def test_color_range_dialog_applies_assistant_ranges_on_the_180_unit_scale(qtbot):
    dialog = ColorRangeDialog()
    qtbot.addWidget(dialog)
    dialog.apply_image_picker_ranges({
        'h_center': 179.6, 's_center': 255, 'v_center': 255,
        'h_minus': 3 / 180, 'h_plus': 4 / 180, 's_minus': 0.1, 's_plus': 0.2, 'v_minus': 0.3, 'v_plus': 0.4})

    result = dialog.get_hsv_ranges()
    assert 0.0 <= result['h'] < 1.0
    # 179.6 units is nearer to hue 0 than to 179
    assert ColorUtils.hue_fraction_to_cv(result['h']) == 0
    assert (ColorUtils.hue_width_fraction_to_cv(result['h_minus']),
            ColorUtils.hue_width_fraction_to_cv(result['h_plus'])) == (3, 4)


# ---------------------------------------------------------------------------
# Pick-from-image assistant
# ---------------------------------------------------------------------------

def _write_png(tmp_path, hsv_image):
    path = str(tmp_path / "assistant.png")
    assert cv2.imwrite(path, cv2.cvtColor(hsv_image, cv2.COLOR_HSV2BGR))
    return path


@pytest.fixture
def red_scene(tmp_path):
    """A 40x60 image: red on the left (hues either side of 0), green on the right."""
    hsv = np.zeros((40, 60, 3), dtype=np.uint8)
    hsv[:, :, 1] = 220
    hsv[:, :, 2] = 220
    hsv[:, :30, 0] = np.tile(np.array([178, 179, 0, 1, 2, 1, 0, 179, 178, 0], dtype=np.uint8), 3)
    hsv[:, 30:, 0] = 60
    return _write_png(tmp_path, hsv)


@pytest.fixture
def assistant(qtbot, red_scene):
    dialog = HSVColorRangeAssistant()
    qtbot.addWidget(dialog)
    assert dialog.viewer.load_image(red_scene)
    return dialog


def _accepted_ranges(dialog):
    received = []
    dialog.rangeAccepted.connect(received.append)
    dialog.accept()
    assert len(received) == 1
    return received[0]


def _as_settings(accepted):
    """Convert the assistant's output the way the range picker does."""
    return {'h': ColorUtils.cv_hue_to_fraction(accepted['h_center']) % 1.0,
            's': accepted['s_center'] / 255, 'v': accepted['v_center'] / 255,
            **{key: accepted[key] for key in ('h_minus', 'h_plus', 's_minus', 's_plus', 'v_minus', 'v_plus')}}


def test_assistant_red_selection_gives_a_narrow_red_range(assistant):
    """A plain average of red hues is cyan, with a range covering nearly the whole circle."""
    viewer = assistant.viewer
    red_hues = set(np.unique(viewer.image_hsv[:, :30, 0]).tolist())
    assert min(red_hues) <= 2 and max(red_hues) >= 177      # the scene really straddles 0
    viewer.selection_mask[:, :30] = True
    assistant.update_ranges()

    centre = assistant.hsv_ranges['h_center']
    assert min(centre, 180 - centre) < 1.0
    assert assistant.hsv_ranges['h_minus'] + assistant.hsv_ranges['h_plus'] <= 6

    mask = ColorUtils.hsv_mask_from_fraction_ranges(viewer.image_hsv, _as_settings(_accepted_ranges(assistant)))
    assert np.all(mask[:, :30] == 255)
    assert not np.any(mask[:, 30:])


def test_assistant_range_label_shows_the_wrapped_hue_range(assistant):
    assistant.viewer.selection_mask[:, :30] = True
    assistant.update_ranges()

    low, high = (int(part.rstrip('°')) for part in assistant.h_range_label.text().split('-'))
    assert low > 300 and high < 60
    assert assistant.h_center_label.text() in ("0°", "358°")


def test_assistant_preview_matches_detection(assistant, qtbot):
    assistant.viewer.selection_mask[:, :30] = True
    with patch.object(ColorUtils, 'hsv_mask_from_fraction_ranges',
                      wraps=ColorUtils.hsv_mask_from_fraction_ranges) as mask_builder:
        assistant.update_ranges()

    # The preview is built from the same ranges that accept() hands on
    preview_ranges = mask_builder.call_args.args[1]
    assert preview_ranges == pytest.approx(_as_settings(_accepted_ranges(assistant)))
    assert not assistant.preview_label.pixmap().isNull()


def test_assistant_ordinary_selection_reproduces_the_sampled_range(assistant):
    """Samples 14, 16 and 19 used to come out as 14-18 after two truncations."""
    hsv = np.zeros((10, 30, 3), dtype=np.uint8)
    hsv[:, :, 1:] = 200
    hsv[:, :10, 0], hsv[:, 10:20, 0], hsv[:, 20:, 0] = 14, 16, 19
    assistant.viewer.image_hsv = hsv
    assistant.viewer.image = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    assistant.viewer.selection_mask = np.ones((10, 30), dtype=bool)
    assistant.update_ranges()

    settings = _as_settings(_accepted_ranges(assistant))
    strip = np.zeros((1, 180, 3), dtype=np.uint8)
    strip[0, :, 0] = np.arange(180)
    strip[0, :, 1:] = 200
    assert _matched_hues(ColorUtils.hsv_mask_from_fraction_ranges(strip, settings)) == [14, 15, 16, 17, 18, 19]


def test_assistant_hue_buffers_widen_the_range_in_degrees(assistant):
    assistant.viewer.selection_mask[:, 30:] = True      # green, hue 60
    assistant.h_minus_buffer.setValue(10)               # degrees
    assistant.h_plus_buffer.setValue(20)
    assistant.update_ranges()

    settings = _as_settings(_accepted_ranges(assistant))
    actual_hue = int(assistant.viewer.image_hsv[0, 30, 0])
    window = ColorUtils.hsv_fraction_ranges_to_cv_window(settings)
    assert window['center'][0] == actual_hue
    assert (window['h_minus'], window['h_plus']) == (5, 10)


def test_assistant_click_on_red_selects_red_only(assistant, qtbot):
    """Clicking red used to select every hue between the samples, i.e. nearly the whole image."""
    viewer = assistant.viewer
    viewer.radius = 3
    viewer.tolerance = 2
    viewer.ctrl_pressed = True
    assistant.show()
    qtbot.waitExposed(assistant)

    qtbot.mouseClick(viewer.viewport(), Qt.LeftButton, Qt.ControlModifier,
                     viewer.mapFromScene(QPointF(4.5, 20.5)))

    assert np.all(viewer.selection_mask[:, :30])
    assert not np.any(viewer.selection_mask[:, 30:])
    low, high = viewer.selected_hsv_ranges[-1][:2]
    assert low > high        # stored as a wrapped range


def test_assistant_reset_displays_handles_empty_selection(assistant):
    assistant.viewer.selection_mask[:, :30] = True
    assistant.update_ranges()
    assistant.viewer.selection_mask[:] = False
    assistant.update_ranges()

    assert assistant.hsv_ranges['h_center'] == 0
    assert assistant.get_fraction_ranges()['h'] == 0.0
