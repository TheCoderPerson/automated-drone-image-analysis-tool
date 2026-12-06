"""Tests for PixelHighlightDialog: what it shows, and what it reports when the
reviewer changes the highlight color or opacity. The dialog stores nothing
itself (PixelHighlightController does), so these tests watch its signals."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor

from core.views.images.viewer.dialogs import PixelHighlightDialog as dialog_module
from core.views.images.viewer.dialogs.PixelHighlightDialog import PixelHighlightDialog


@pytest.fixture
def dialog(qtbot):
    dialog = PixelHighlightDialog(None)
    qtbot.addWidget(dialog)
    return dialog


@pytest.fixture
def picker(monkeypatch):
    """Stand in for the color picker; returns what the test tells it to."""
    state = {'result': QColor(), 'calls': []}

    def get_color(initial, parent=None, title=''):
        state['calls'].append((initial.red(), initial.green(), initial.blue()))
        return state['result']

    monkeypatch.setattr(dialog_module.QColorDialog, 'getColor', staticmethod(get_color))
    return state


def _signals(dialog):
    colors, opacities = [], []
    dialog.colorChosen.connect(colors.append)
    dialog.opacityChanged.connect(opacities.append)
    return colors, opacities


def test_a_new_dialog_shows_the_defaults(dialog):
    assert dialog.opacity() == 70
    assert dialog.opacitySlider.value() == 70
    assert dialog.color() is None
    assert not dialog.useAnalysisColorButton.isEnabled()


def test_the_dialog_does_not_block_the_viewer(dialog):
    """It stays open beside the image while the reviewer pans and changes image."""
    assert not dialog.isModal()


def test_opacity_controls_cover_the_supported_range(dialog):
    for widget in (dialog.opacitySlider, dialog.opacitySpinBox):
        assert (widget.minimum(), widget.maximum()) == (10, 100)


def test_set_values_shows_the_stored_preference_without_reporting_a_change(dialog):
    colors, opacities = _signals(dialog)

    dialog.set_values((255, 255, 0), 40, (0, 255, 0))

    assert dialog.color() == (255, 255, 0)
    assert dialog.opacity() == 40
    assert dialog.opacitySlider.value() == 40
    assert dialog.useAnalysisColorButton.isEnabled()
    assert colors == [] and opacities == []


def test_the_swatch_shows_the_chosen_color(dialog):
    dialog.set_values((255, 255, 0), 70, (0, 255, 0))

    assert "rgb(255, 255, 0)" in dialog.colorButton.styleSheet()


def test_the_swatch_shows_the_analysis_color_while_none_is_chosen(dialog):
    dialog.set_values(None, 70, (0, 85, 255))

    assert "rgb(0, 85, 255)" in dialog.colorButton.styleSheet()
    assert not dialog.useAnalysisColorButton.isEnabled()


@pytest.mark.parametrize('analysis_color', [None, 'bogus', (1, 2)])
def test_an_unusable_analysis_color_shows_the_shared_default(dialog, analysis_color):
    dialog.set_values(None, 70, analysis_color)

    assert "rgb(255, 0, 255)" in dialog.colorButton.styleSheet()


@pytest.mark.parametrize('stored, shown', [(5, 10), (250, 100), ('abc', 70), (None, 70)])
def test_set_values_never_shows_an_opacity_outside_the_range(dialog, stored, shown):
    dialog.set_values(None, stored, (0, 255, 0))

    assert dialog.opacity() == shown
    assert dialog.opacitySlider.value() == shown


def test_moving_the_slider_updates_the_spin_box_and_reports_once(dialog):
    colors, opacities = _signals(dialog)

    dialog.opacitySlider.setValue(35)

    assert dialog.opacitySpinBox.value() == 35
    assert opacities == [35]
    assert colors == []


def test_changing_the_spin_box_updates_the_slider_and_reports_once(dialog):
    _colors, opacities = _signals(dialog)

    dialog.opacitySpinBox.setValue(90)

    assert dialog.opacitySlider.value() == 90
    assert opacities == [90]


def test_setting_the_opacity_it_already_shows_reports_nothing(dialog):
    _colors, opacities = _signals(dialog)

    dialog.opacitySlider.setValue(70)
    dialog.opacitySpinBox.setValue(70)

    assert opacities == []


def test_choosing_a_color_reports_it_and_updates_the_swatch(dialog, picker, qtbot):
    colors, _opacities = _signals(dialog)
    picker['result'] = QColor(255, 128, 0)

    qtbot.mouseClick(dialog.colorButton, Qt.LeftButton)

    assert colors == [(255, 128, 0)]
    assert dialog.color() == (255, 128, 0)
    assert "rgb(255, 128, 0)" in dialog.colorButton.styleSheet()
    assert dialog.useAnalysisColorButton.isEnabled()


def test_the_picker_opens_on_the_color_in_use(dialog, picker, qtbot):
    dialog.set_values(None, 70, (0, 85, 255))
    qtbot.mouseClick(dialog.colorButton, Qt.LeftButton)   # no color chosen yet: the analysis color

    dialog.set_values((255, 255, 0), 70, (0, 85, 255))
    qtbot.mouseClick(dialog.colorButton, Qt.LeftButton)   # the chosen color

    assert picker['calls'] == [(0, 85, 255), (255, 255, 0)]


def test_cancelling_the_picker_changes_nothing(dialog, picker, qtbot):
    dialog.set_values((255, 255, 0), 70, (0, 255, 0))
    colors, _opacities = _signals(dialog)
    picker['result'] = QColor()   # an invalid color is what a cancelled picker returns

    qtbot.mouseClick(dialog.colorButton, Qt.LeftButton)

    assert colors == []
    assert dialog.color() == (255, 255, 0)


def test_use_analysis_color_reports_none_and_shows_the_analysis_color(dialog, qtbot):
    dialog.set_values((255, 255, 0), 70, (0, 255, 0))
    colors, _opacities = _signals(dialog)

    qtbot.mouseClick(dialog.useAnalysisColorButton, Qt.LeftButton)

    assert colors == [None]
    assert dialog.color() is None
    assert "rgb(0, 255, 0)" in dialog.colorButton.styleSheet()
    assert not dialog.useAnalysisColorButton.isEnabled()


def test_the_close_button_closes_the_dialog(dialog, qtbot):
    dialog.show()
    qtbot.waitExposed(dialog)

    qtbot.mouseClick(dialog.buttonBox.button(dialog.buttonBox.StandardButton.Close), Qt.LeftButton)

    assert not dialog.isVisible()
