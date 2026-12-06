"""Show Pixels of Interest / Show AOIs toggles (Viewer key routing and redraw).

H and Ctrl+I flip the highlight. Two things went wrong with a flip:

- a held key auto-repeats, and each repeat flipped it again, so the
  highlight strobed and ended in whichever state the last repeat left;
- every flip re-read and decoded the photo from disk although nothing about
  the photo changes, which is what made the strobe slow enough to see.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from core.controllers.images.viewer.Viewer import Viewer


@pytest.fixture(scope='session')
def app():
    return QApplication.instance() or QApplication([])


def _viewer(highlight_on=False):
    viewer = MagicMock()
    viewer.grid_review_controller.handle_key.return_value = False
    viewer.gallery_mode = False
    viewer.showPOIsButton.isChecked.return_value = highlight_on
    return viewer


def _press(viewer, key, modifiers=Qt.NoModifier, auto_repeat=False):
    Viewer.keyPressEvent(viewer, QKeyEvent(QEvent.KeyPress, key, modifiers, "", auto_repeat))


@pytest.mark.parametrize('key, modifiers', [(Qt.Key_H, Qt.NoModifier), (Qt.Key_I, Qt.ControlModifier)])
def test_a_key_press_flips_the_highlight_once(app, key, modifiers):
    viewer = _viewer(highlight_on=False)

    _press(viewer, key, modifiers)

    viewer.showPOIsButton.setChecked.assert_called_once_with(True)
    viewer._highlight_pixels_change.assert_called_once()


@pytest.mark.parametrize('key, modifiers', [(Qt.Key_H, Qt.NoModifier), (Qt.Key_I, Qt.ControlModifier)])
def test_a_held_key_does_not_flip_the_highlight_again(app, key, modifiers):
    """Ten auto-repeats used to be ten flips and ten full image reloads."""
    viewer = _viewer(highlight_on=True)

    for _ in range(10):
        _press(viewer, key, modifiers, auto_repeat=True)

    viewer.showPOIsButton.setChecked.assert_not_called()
    viewer._highlight_pixels_change.assert_not_called()


def test_a_held_ctrl_h_does_not_reopen_image_adjustments(app):
    viewer = _viewer()

    _press(viewer, Qt.Key_H, Qt.ControlModifier, auto_repeat=True)

    viewer._open_image_adjustment_dialog.assert_not_called()


def test_releasing_and_pressing_again_flips_it_back(app):
    viewer = _viewer(highlight_on=True)

    _press(viewer, Qt.Key_H)

    viewer.showPOIsButton.setChecked.assert_called_once_with(False)


def _toggle_stub():
    stub = SimpleNamespace(image_load_controller=MagicMock(), aoi_overlay_controller=MagicMock())
    stub._redraw_current_image_overlays = lambda: Viewer._redraw_current_image_overlays(stub)
    return stub


def test_highlight_toggle_redraws_from_the_photo_in_memory():
    stub = _toggle_stub()

    Viewer._highlight_pixels_change(stub, True)

    stub.image_load_controller.refresh_image_preserving_view_from_cache.assert_called_once_with()
    stub.image_load_controller.reload_image_preserving_view.assert_not_called()


def test_aoi_circle_toggle_redraws_from_the_photo_in_memory():
    stub = _toggle_stub()

    Viewer._draw_aoi_circle_change(stub, False)

    stub.image_load_controller.refresh_image_preserving_view_from_cache.assert_called_once_with()
    stub.image_load_controller.reload_image_preserving_view.assert_not_called()
    stub.aoi_overlay_controller.refresh.assert_called_once_with()
