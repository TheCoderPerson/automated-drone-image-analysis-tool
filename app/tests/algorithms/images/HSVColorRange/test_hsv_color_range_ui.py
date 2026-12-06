"""HSV Color Range settings UI: what the operator types, picks and reloads is
what detection runs."""

import cv2
import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent

from algorithms.images.HSVColorRange.controllers.HSVColorRangeController import HSVColorRangeController
from algorithms.images.HSVColorRange.controllers.HSVColorRangeWizardController import HSVColorRangeWizardController
from algorithms.images.HSVColorRange.views.HSVColorRangeAssistant import HSVColorRangeAssistant
from algorithms.images.HSVColorRange.views.HSVRangePickerWidget import HSVRangePickerWidget
from algorithms.Shared.views.HSVColorRowWidget import HSVColorRowWidget
from helpers.ColorUtils import ColorUtils

CONFIG = {'name': 'HSVColorRange', 'label': 'Color Range (HSV)', 'controller': 'HSVColorRangeController',
          'wizard_controller': 'HSVColorRangeWizardController', 'service': 'HSVColorRangeService',
          'combine_overlapping_aois': True, 'platforms': ['Windows', 'Darwin', 'Linux'], 'type': 'RGB'}


def _xml(options):
    """Options as ADIAT_Data.xml returns them: str(value), '' when falsy."""
    return {k: (str(v) if v else '') for k, v in options.items()}


def _bounds(hsv_ranges):
    """The bounds the service runs for a colour."""
    return [(lo.tolist(), hi.tolist())
            for lo, hi in ColorUtils.hsv_ranges_to_bounds(hsv_ranges, ignore_hue_when_achromatic=True)]


def _type(qtbot, edit, text):
    """Replace a field's text the way an operator does, and commit it."""
    edit.selectAll()
    qtbot.keyClicks(edit, text)
    qtbot.keyClick(edit, Qt.Key_Return)


class _RecentColours:
    def add_hsv_color(self, config):
        pass


@pytest.fixture
def controller(qtbot):
    widget = HSVColorRangeController(CONFIG, 'Dark')
    qtbot.addWidget(widget)
    widget.recent_colors_service = _RecentColours()  # get_options must not write the operator's settings
    return widget


@pytest.fixture
def wizard(qtbot):
    widget = HSVColorRangeWizardController(CONFIG, 'Dark')
    qtbot.addWidget(widget)
    return widget


# ---------------------------------------------------------------------------
# HSVColorRowWidget
# ---------------------------------------------------------------------------

def _row(qtbot, color, **kwargs):
    row = HSVColorRowWidget(None, color, **kwargs)
    qtbot.addWidget(row)
    return row


def test_typed_100_percent_is_full_scale(qtbot):
    """A centre off the whole-percent grid used to leave a typed 100% at 253-254."""
    row = _row(qtbot, QColor(200, 61, 43))
    _type(qtbot, row.sPlusEdit, '100')
    _type(qtbot, row.vPlusEdit, '100')

    assert all(hi[1:] == [255, 255] for _, hi in _bounds(row.get_hsv_ranges()))
    assert row.sPlusEdit.text() == row.vPlusEdit.text() == '100'


def test_typed_bounds_are_the_bounds_detection_uses(qtbot):
    row = _row(qtbot, QColor(200, 61, 43))
    _type(qtbot, row.sMinEdit, '30')
    _type(qtbot, row.vMinEdit, '50')

    lo, _ = _bounds(row.get_hsv_ranges())[0]
    assert lo[1:] == [ColorUtils.fraction_to_u8(0.30), ColorUtils.fraction_to_u8(0.50)]


def test_hue_min_typed_above_the_centre_is_held_at_the_centre(qtbot):
    """Centre 120 degrees; a minimum of 130 used to select 350 degrees of hue."""
    row = _row(qtbot, QColor(0, 255, 0))
    with qtbot.waitSignal(row.changed):
        _type(qtbot, row.hMinEdit, '130')

    assert row.get_hsv_ranges()['h_minus'] == 0.0
    assert row.hMinEdit.text() == '120'
    (lo, hi), = _bounds(row.get_hsv_ranges())
    assert (lo[0], hi[0]) == (60, 60 + ColorUtils.DEFAULT_HSV_TOLERANCE[0])


def test_hue_max_typed_below_the_centre_is_held_at_the_centre(qtbot):
    row = _row(qtbot, QColor(0, 255, 0))
    _type(qtbot, row.hPlusEdit, '100')
    assert row.get_hsv_ranges()['h_plus'] == 0.0
    assert row.hPlusEdit.text() == '120'


def test_hue_min_across_zero_still_wraps(qtbot):
    """Centre 10 degrees, minimum 350: twenty degrees below, across 0."""
    row = _row(qtbot, QColor.fromHsvF(10 / 360, 1.0, 1.0))
    _type(qtbot, row.hMinEdit, '350')

    assert row.get_hsv_ranges()['h_minus'] * 360 == pytest.approx(20.0, abs=0.5)
    assert row.hMinEdit.text() == '350'
    assert _bounds(row.get_hsv_ranges())[0][0][0] == 175


def test_clearing_a_field_restores_it(qtbot):
    row = _row(qtbot, QColor(0, 255, 0))
    before = row.get_hsv_ranges()
    row.sMinEdit.clear()
    row.sMinEdit.editingFinished.emit()
    assert row.get_hsv_ranges() == before
    assert row.sMinEdit.text() != ''


def test_saved_centre_is_kept_not_rederived_from_the_swatch(qtbot):
    """A near-white on the blue side: its RGB has no hue, the saved centre does."""
    ranges = {'h': 0.6, 's': 0.0, 'v': 0.9, 'h_minus': 0.05, 'h_plus': 0.05,
              's_minus': 0.0, 's_plus': 0.3, 'v_minus': 0.2, 'v_plus': 0.1}
    row = _row(qtbot, QColor(230, 230, 230), hsv_ranges=ranges)
    assert row.get_hsv_ranges() == pytest.approx(ranges)


def test_new_colour_starts_with_the_default_tolerance(qtbot):
    row = _row(qtbot, QColor(0, 0, 255))
    stored = row.get_hsv_ranges()
    assert {k: stored[k] for k in ColorUtils.default_hsv_offsets()} == pytest.approx(ColorUtils.default_hsv_offsets())


def test_grey_swatch_shows_zero_degrees_not_minus_360(qtbot):
    row = _row(qtbot, QColor(128, 128, 128))
    assert row.colorSwatch._hsv_values[0] == 0
    assert row.get_hsv_ranges()['h'] == 0.0


def test_grey_row_says_every_hue_matches_when_the_algorithm_does(qtbot):
    row = _row(qtbot, QColor(128, 128, 128), ignore_hue_when_achromatic=True)
    assert row.hue_is_ignored()
    for edit in (row.hMinEdit, row.hPlusEdit):
        assert not edit.isEnabled()
        assert edit.text() == ''
        assert edit.placeholderText() == 'any'
        assert 'every hue' in edit.toolTip()


def test_grey_row_keeps_its_hue_fields_where_the_algorithm_does(qtbot):
    """Streaming Color Detection builds rows without the flag and keeps a hue window."""
    row = _row(qtbot, QColor(128, 128, 128))
    assert not row.hue_is_ignored()
    assert row.hMinEdit.isEnabled() and row.hMinEdit.text() != ''


def test_colour_row_keeps_its_hue_fields_with_the_flag(qtbot):
    row = _row(qtbot, QColor(255, 0, 0), ignore_hue_when_achromatic=True)
    assert row.hMinEdit.isEnabled() and row.hMinEdit.text() == '330'


# ---------------------------------------------------------------------------
# HSVRangePickerWidget
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('h, s, v', [(0.6, 0.0, 1.0), (0.6, 0.8, 0.0), (0.6, 0.05, 0.2), (0.5556, 0.0784, 0.1569)])
def test_picker_keeps_its_centre(qtbot, h, s, v):
    """Writing the hex back used to re-derive the centre from 8-bit RGB,
    wiping the hue of a grey and of black."""
    picker = HSVRangePickerWidget()
    qtbot.addWidget(picker)
    picker.set_hsv(h, s, v)
    assert (picker.h, picker.s, picker.v) == pytest.approx((h, s, v))


def test_typing_a_hex_still_sets_the_colour(qtbot):
    """'#00F' on the way to '#00FF00' is itself a valid hex; writing back its
    expanded form used to fill the field and swallow the rest."""
    picker = HSVRangePickerWidget()
    qtbot.addWidget(picker)
    picker.hex_input.selectAll()
    qtbot.keyClicks(picker.hex_input, '#00FF00')
    assert picker.hex_input.text() == '#00FF00'
    assert (picker.h, picker.s, picker.v) == pytest.approx((1 / 3, 1.0, 1.0))


# ---------------------------------------------------------------------------
# HSVColorRangeController
# ---------------------------------------------------------------------------

_PICKED = [
    {'h': 0.60, 's': 0.0, 'v': 0.9, 'h_minus': 0.05, 'h_plus': 0.05,
     's_minus': 0.0, 's_plus': 0.3, 'v_minus': 0.2, 'v_plus': 0.1},
    {'h': 0.62, 's': 0.6, 'v': 0.06, 'h_minus': 0.04, 'h_plus': 0.04,
     's_minus': 0.3, 's_plus': 0.4, 'v_minus': 0.06, 'v_plus': 0.2},
    {'h': 0.0, 's': 1.0, 'v': 1.0, 'h_minus': 0.05, 'h_plus': 0.05,
     's_minus': 0.3, 's_plus': 0.0, 'v_minus': 0.3, 'v_plus': 0.0},
]


@pytest.mark.parametrize('to_xml', [False, True], ids=['dict', 'xml-strings'])
def test_controller_round_trip_keeps_every_colour_exactly(qtbot, controller, to_xml):
    for picked in _PICKED:
        controller._on_hsv_selected_from_menu(dict(picked))
    saved = controller.get_options()

    reloaded = HSVColorRangeController(CONFIG, 'Dark')
    qtbot.addWidget(reloaded)
    reloaded.recent_colors_service = _RecentColours()
    reloaded.load_options(_xml(saved) if to_xml else saved)

    got = [c['hsv_ranges'] for c in reloaded.get_options()['hsv_configs']]
    assert got == [pytest.approx(p) for p in _PICKED]


@pytest.mark.parametrize('to_xml', [False, True], ids=['ints', 'xml-strings'])
def test_controller_loads_the_oldest_format_as_it_ran(controller, to_xml):
    """Thresholds are OpenCV units: they were read as percentages, and as XML
    strings raised TypeError."""
    legacy = {'selected_color': (255, 0, 0), 'hue_threshold': 10, 'saturation_threshold': 30, 'value_threshold': 30}
    controller.load_options(_xml(legacy) if to_xml else legacy)

    (config,) = controller.get_options()['hsv_configs']
    centre = cv2.cvtColor(np.uint8([[(255, 0, 0)]]), cv2.COLOR_RGB2HSV)[0][0]
    expected = [(lo.tolist(), hi.tolist()) for lo, hi in ColorUtils.get_hsv_color_range(centre, 10, 30, 30)]
    assert _bounds(config['hsv_ranges']) == expected


def test_controller_loads_the_hsv_window_format(controller):
    controller.load_options({'hsv_window': {'h_min': 100, 'h_max': 140, 's_min': 40, 's_max': 80,
                                            'v_min': 30, 'v_max': 90}})
    (row,) = controller.color_rows
    assert row.hMinEdit.text() == '100' and row.hPlusEdit.text() == '140'
    assert (row.sMinEdit.text(), row.sPlusEdit.text()) == ('40', '80')


def test_controller_unreadable_options_load_nothing(controller):
    controller.load_options({'hsv_configs': "[{'selected_color': (1, 2"})
    assert controller.color_rows == []


def test_controller_new_colour_uses_the_default_tolerance(controller):
    controller._on_color_selected_from_menu(QColor(0, 0, 255))
    stored = controller.color_rows[0].get_hsv_ranges()
    assert {k: stored[k] for k in ColorUtils.default_hsv_offsets()} == pytest.approx(ColorUtils.default_hsv_offsets())
    assert controller._get_initial_ranges() == pytest.approx(ColorUtils.default_hsv_offsets())


def test_controller_grey_rows_show_any_hue(controller):
    controller._on_color_selected_from_menu(QColor(200, 200, 200))
    assert controller.color_rows[0].hue_is_ignored()


def test_hue_expansion_is_described_as_display_only(controller, wizard):
    for checkbox in (controller.hueExpansionCheckBox, wizard.hueExpansionCheck):
        assert 'Display only' in checkbox.toolTip()


# ---------------------------------------------------------------------------
# HSVColorRangeWizardController
# ---------------------------------------------------------------------------

def _wizard_state(wizard):
    return [(row.get_rgb(), row.has_hsv_ranges(), row.get_tolerance_index(),
             tuple(round(row.get_hsv_ranges_fractional()[k], 6) for k in sorted(row.get_hsv_ranges_fractional())))
            for row in wizard.color_rows]


@pytest.mark.parametrize('to_xml', [False, True], ids=['dict', 'xml-strings'])
def test_wizard_round_trip_keeps_every_colour(qtbot, wizard, to_xml):
    """load_options read a key get_options never wrote, so a multi-colour
    setup reloaded as its first colour with the default preset."""
    wizard.add_color_row(QColor(255, 0, 0), tolerance_index=4)
    wizard.add_color_row(QColor(0, 0, 255), tolerance_index=0)
    wizard.add_color_row(QColor(200, 200, 200), from_hsv_picker=True, hsv_ranges=dict(_PICKED[0]))
    wizard.hueExpansionCheck.setChecked(True)
    saved = wizard.get_options()

    reloaded = HSVColorRangeWizardController(CONFIG, 'Dark')
    qtbot.addWidget(reloaded)
    reloaded.load_options(_xml(saved) if to_xml else saved)

    assert _wizard_state(reloaded) == _wizard_state(wizard)
    assert reloaded.get_options()['hsv_configs'] == [
        {'selected_color': c['selected_color'], 'hsv_ranges': pytest.approx(c['hsv_ranges'])}
        for c in saved['hsv_configs']]
    assert reloaded.hueExpansionCheck.isChecked()


def test_wizard_shows_advanced_settings_with_their_exact_ranges(wizard):
    ranges = dict(_PICKED[1])
    wizard.load_options({'hsv_configs': [{'selected_color': (6, 10, 15), 'hsv_ranges': ranges}]})
    (row,) = wizard.color_rows
    assert row.has_hsv_ranges()
    assert row.get_hsv_ranges_fractional() == pytest.approx(ranges)


def test_wizard_loads_older_colour_and_preset_lists(wizard):
    wizard.load_options({'color_ranges': str([{'selected_color': (255, 0, 0), 'tolerance_index': 3},
                                              {'selected_color': (0, 255, 0), 'tolerance_index': 1}])})
    assert [(r.get_rgb(), r.get_tolerance_index()) for r in wizard.color_rows] == [((255, 0, 0), 3), ((0, 255, 0), 1)]


def test_wizard_loads_a_single_colour_and_preset(wizard):
    wizard.load_options({'selected_color': '(255, 0, 0)', 'tolerance_index': '4'})
    assert [(r.get_rgb(), r.get_tolerance_index(), r.has_hsv_ranges()) for r in wizard.color_rows] == [
        ((255, 0, 0), 4, False)]


def test_wizard_grey_preset_row_stores_hue_zero_and_says_any_hue(wizard):
    wizard.add_color_row(QColor(128, 128, 128), tolerance_index=2)
    (config,) = wizard.get_options()['hsv_configs']
    assert config['hsv_ranges']['h'] == 0.0
    assert 'every hue' in wizard.color_rows[0].toleranceCombo.toolTip()


def test_wizard_grey_picker_row_displays_any_hue(wizard):
    wizard.add_color_row(QColor(230, 230, 230), from_hsv_picker=True, hsv_ranges=dict(_PICKED[0]))
    assert wizard.color_rows[0].hsvRangesLabel.text().startswith('H: any')


def test_wizard_picker_row_displays_the_bounds_detection_uses(wizard):
    ranges = dict(_PICKED[2], s_plus=0.0, v_plus=0.0)
    wizard.add_color_row(QColor(255, 0, 0), from_hsv_picker=True, hsv_ranges=ranges)
    (lo_a, hi_a), (lo_b, hi_b) = _bounds(ranges)
    assert wizard.color_rows[0].hsvRangesLabel.text() == (
        f"H: 342-18°, S: {lo_a[1]}-{hi_a[1]}, V: {lo_a[2]}-{hi_a[2]}")


# ---------------------------------------------------------------------------
# HSVColorRangeAssistant ("Pick from Image")
# ---------------------------------------------------------------------------

@pytest.fixture
def red_scene(tmp_path):
    """A red object whose hues straddle 0, beside green, blue and yellow."""
    rng = np.random.default_rng(1)
    hsv = np.zeros((300, 400, 3), np.uint8)
    hsv[:] = (25, 60, 110)
    hsv[20:120, 20:120] = (60, 230, 220)
    hsv[20:120, 280:380] = (115, 230, 220)
    hsv[180:280, 20:120] = (28, 230, 220)
    obj = np.zeros((300, 400), bool)
    obj[150:250, 170:270] = True
    n = int(obj.sum())
    hsv[obj, 0] = rng.choice(np.r_[174:180, 0:6], n)
    hsv[obj, 1] = rng.integers(200, 256, n)
    hsv[obj, 2] = rng.integers(190, 256, n)
    path = tmp_path / 'red.png'
    cv2.imwrite(str(path), cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR))
    return str(path), obj


@pytest.fixture
def assistant(qtbot, red_scene):
    dialog = HSVColorRangeAssistant()
    qtbot.addWidget(dialog)
    dialog.resize(1200, 800)
    dialog.show()
    assert dialog.viewer.load_image(red_scene[0])
    return dialog


def test_assistant_centres_a_red_selection_on_red(assistant, red_scene):
    """A plain mean of hues 174-179 and 0-5 is cyan, and min/max span the circle."""
    _, obj = red_scene
    assistant.viewer.selection_mask[:] = obj
    assistant.update_ranges()

    r = assistant.hsv_ranges
    assert r['h_center'] == pytest.approx(179.5, abs=1.0)
    assert r['h_minus'] < 10 and r['h_plus'] < 10


def test_assistant_range_detects_the_object_and_nothing_else(qtbot, assistant, red_scene):
    path, obj = red_scene
    assistant.viewer.selection_mask[:] = obj
    assistant.update_ranges()
    accepted = []
    assistant.rangeAccepted.connect(accepted.append)
    assistant.accept()

    picker = HSVRangePickerWidget()
    qtbot.addWidget(picker)
    picker.apply_hsv_assistant_ranges(accepted[0])
    ranges = {k: getattr(picker, k) for k in ('h', 's', 'v', 'h_minus', 'h_plus', 's_minus', 's_plus', 'v_minus', 'v_plus')}
    hsv = cv2.cvtColor(cv2.imread(path), cv2.COLOR_BGR2HSV)
    mask = np.zeros(hsv.shape[:2], bool)
    for lo, hi in ColorUtils.hsv_ranges_to_bounds(ranges):
        mask |= cv2.inRange(hsv, lo, hi) > 0

    assert mask[obj].mean() == 1.0
    assert not mask[~obj].any()


def test_assistant_ctrl_click_window_wraps_round_zero(assistant, red_scene):
    """Clicking a hue-2 pixel with tolerance 4 selects hues 178-179 and 0-6;
    the bounds used to be clamped at 0, so 178 and 179 were never selected."""
    path, obj = red_scene
    hsv = cv2.cvtColor(cv2.imread(path), cv2.COLOR_BGR2HSV)
    ys, xs = np.nonzero(obj & (hsv[..., 0] == 2))
    viewer = assistant.viewer
    viewer.radius = 0
    viewer.tolerance = 4
    viewer.ctrl_pressed = True
    pos = viewer.mapFromScene(QPointF(int(xs[0]) + 0.5, int(ys[0]) + 0.5))
    viewer.mousePressEvent(QMouseEvent(QMouseEvent.MouseButtonPress, QPointF(pos), QPointF(viewer.mapToGlobal(pos)),
                                       Qt.LeftButton, Qt.LeftButton, Qt.ControlModifier))

    selected_hues = set(hsv[viewer.selection_mask, 0].tolist())
    assert {178, 179, 0, 2} <= selected_hues
    assert selected_hues <= {178, 179, 0, 1, 2, 3, 4, 5, 6}


def test_assistant_hue_offsets_are_fractions_of_a_full_turn(assistant, red_scene):
    """An OpenCV unit is 1/180 of the circle; /179 stretched every offset."""
    assistant.viewer.selection_mask[:] = red_scene[1]
    assistant.update_ranges()
    accepted = []
    assistant.rangeAccepted.connect(accepted.append)
    assistant.accept()
    assert accepted[0]['h_minus'] == pytest.approx(assistant.hsv_ranges['h_minus'] / 180)
