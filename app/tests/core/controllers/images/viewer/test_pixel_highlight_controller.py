"""Tests for PixelHighlightController: it opens the highlight settings dialog,
stores what the reviewer picks as a viewer preference and has the viewer
redraw. Nothing here may touch the result file - the viewer stub has no
xml_service at all, so any attempt to save would fail the test."""

from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QWidget

from core.controllers.images.viewer.PixelHighlightController import PixelHighlightController


class _Settings:
    """A SettingsService stand-in holding plain values."""

    def __init__(self, **values):
        self.values = dict(values)

    def get_setting(self, name, default_value=None):
        value = self.values.get(name)
        return value if value is not None else default_value

    def set_setting(self, name, value):
        self.values[name] = value


class _ViewerStub(QWidget):
    """The parts of the Viewer the controller uses."""

    def __init__(self, analysis_color=(0, 255, 0), **stored):
        super().__init__()
        self.settings = {'identifier_color': analysis_color}
        self.settings_service = _Settings(**stored)
        self.apply_pixel_highlight_settings = MagicMock()


@pytest.fixture
def viewer(qtbot):
    viewer = _ViewerStub()
    qtbot.addWidget(viewer)
    return viewer


def test_no_dialog_exists_until_it_is_asked_for(viewer):
    assert PixelHighlightController(viewer).dialog is None


def test_open_dialog_shows_the_stored_preference(qtbot):
    viewer = _ViewerStub(PixelHighlightColor='255,255,0', PixelHighlightOpacity='45')
    qtbot.addWidget(viewer)
    controller = PixelHighlightController(viewer)

    controller.open_dialog()

    assert controller.dialog.isVisible()
    assert controller.dialog.color() == (255, 255, 0)
    assert controller.dialog.opacity() == 45


def test_open_dialog_with_nothing_stored_shows_the_analysis_color_at_70_percent(viewer):
    controller = PixelHighlightController(viewer)

    controller.open_dialog()

    assert controller.dialog.color() is None
    assert controller.dialog.opacity() == 70
    assert "rgb(0, 255, 0)" in controller.dialog.colorButton.styleSheet()


def test_opening_the_dialog_changes_nothing(viewer):
    controller = PixelHighlightController(viewer)

    controller.open_dialog()

    assert viewer.settings_service.values == {}
    viewer.apply_pixel_highlight_settings.assert_not_called()


def test_opening_twice_reuses_the_one_dialog(viewer):
    controller = PixelHighlightController(viewer)
    controller.open_dialog()
    first = controller.dialog

    controller.open_dialog()

    assert controller.dialog is first


def test_reopening_picks_up_a_preference_changed_elsewhere(viewer):
    controller = PixelHighlightController(viewer)
    controller.open_dialog()
    controller.dialog.close()
    viewer.settings_service.set_setting('PixelHighlightOpacity', 25)

    controller.open_dialog()

    assert controller.dialog.opacity() == 25


def test_sync_dialog_updates_an_open_dialog_without_storing_or_redrawing(viewer):
    """Preferences changed the setting: the open dialog follows, and that is all."""
    controller = PixelHighlightController(viewer)
    controller.open_dialog()
    viewer.settings_service.values.update(PixelHighlightColor='0,0,255', PixelHighlightOpacity=30)
    before = dict(viewer.settings_service.values)

    controller.sync_dialog()

    assert controller.dialog.color() == (0, 0, 255)
    assert controller.dialog.opacity() == 30
    assert viewer.settings_service.values == before
    viewer.apply_pixel_highlight_settings.assert_not_called()


def test_sync_dialog_before_the_dialog_exists_does_nothing(viewer):
    PixelHighlightController(viewer).sync_dialog()   # must not raise or create a dialog


def test_changing_the_opacity_stores_it_and_redraws_with_the_overlay_shown(viewer):
    controller = PixelHighlightController(viewer)
    controller.open_dialog()

    controller.dialog.opacitySlider.setValue(40)

    assert viewer.settings_service.values == {'PixelHighlightOpacity': 40}
    viewer.apply_pixel_highlight_settings.assert_called_once_with(show_overlay=True)


def test_choosing_a_color_stores_it_and_redraws_with_the_overlay_shown(viewer):
    controller = PixelHighlightController(viewer)
    controller.open_dialog()

    controller.dialog.colorChosen.emit((255, 128, 0))

    assert viewer.settings_service.values == {'PixelHighlightColor': '255,128,0'}
    viewer.apply_pixel_highlight_settings.assert_called_once_with(show_overlay=True)


def test_going_back_to_the_analysis_color_clears_the_stored_color(qtbot):
    viewer = _ViewerStub(PixelHighlightColor='255,255,0')
    qtbot.addWidget(viewer)
    controller = PixelHighlightController(viewer)
    controller.open_dialog()

    controller.dialog.useAnalysisColorButton.click()

    assert viewer.settings_service.values['PixelHighlightColor'] == ''
    viewer.apply_pixel_highlight_settings.assert_called_once_with(show_overlay=True)


def test_a_result_file_without_a_color_shows_the_shared_default(qtbot):
    viewer = _ViewerStub()
    viewer.settings = {}
    qtbot.addWidget(viewer)
    controller = PixelHighlightController(viewer)

    controller.open_dialog()

    assert "rgb(255, 0, 255)" in controller.dialog.colorButton.styleSheet()


def test_close_dialog_closes_an_open_dialog(viewer):
    controller = PixelHighlightController(viewer)
    controller.open_dialog()

    controller.close_dialog()

    assert not controller.dialog.isVisible()


def test_close_dialog_before_the_dialog_exists_does_nothing(viewer):
    PixelHighlightController(viewer).close_dialog()   # must not raise
