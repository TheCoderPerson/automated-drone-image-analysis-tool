"""Hide / unhide and arrow-key routing in the results viewer.

Covers three defects in ``Viewer.keyPressEvent`` and the hide handlers:

* Ctrl+P (Generate PDF Report) also hid the current image, because the
  ``P`` branch never looked at the modifiers.
* In gallery view Up/Down meant "unhide/hide the image" or "move the tile
  highlight" depending on which widget held keyboard focus, with nothing on
  screen saying which.
* With Skip Hidden on, hiding an image left its AOIs in the gallery.
"""

from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from core.controllers.images.viewer.Viewer import Viewer


@pytest.fixture(scope='session')
def app():
    return QApplication.instance() or QApplication([])


def _viewer(gallery_mode=False):
    viewer = MagicMock()
    viewer.grid_review_controller.handle_key.return_value = False
    viewer.gallery_mode = gallery_mode
    return viewer


def _press(viewer, key, modifiers=Qt.NoModifier):
    Viewer.keyPressEvent(viewer, QKeyEvent(QEvent.KeyPress, key, modifiers, ""))


# ---------------------------------------------------------------------------
# P / U
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("gallery_mode", [False, True])
def test_p_hides_and_u_unhides_in_both_views(app, gallery_mode):
    viewer = _viewer(gallery_mode)

    _press(viewer, Qt.Key_P)
    viewer._hide_image_change.assert_called_once_with(True)

    viewer._hide_image_change.reset_mock()
    _press(viewer, Qt.Key_U)
    viewer._hide_image_change.assert_called_once_with(False)


@pytest.mark.parametrize("modifiers", [Qt.ControlModifier, Qt.AltModifier, Qt.MetaModifier,
                                       Qt.ControlModifier | Qt.ShiftModifier])
@pytest.mark.parametrize("key", [Qt.Key_P, Qt.Key_U])
def test_a_modified_p_or_u_is_not_the_hide_shortcut(app, key, modifiers):
    """Ctrl+P is the PDF report shortcut: it must not hide the image too."""
    viewer = _viewer()

    _press(viewer, key, modifiers)

    viewer._hide_image_change.assert_not_called()


# ---------------------------------------------------------------------------
# Up / Down
# ---------------------------------------------------------------------------

def test_down_and_up_hide_and_unhide_in_single_image_view(app):
    viewer = _viewer(gallery_mode=False)

    _press(viewer, Qt.Key_Down)
    viewer._hide_image_change.assert_called_once_with(True)

    viewer._hide_image_change.reset_mock()
    _press(viewer, Qt.Key_Up)
    viewer._hide_image_change.assert_called_once_with(False)
    viewer.gallery_controller.navigate_gallery_row.assert_not_called()


@pytest.mark.parametrize("modifiers", [Qt.NoModifier, Qt.KeypadModifier],
                         ids=["plain", "mac-keypad-modifier"])
def test_down_and_up_move_between_tile_rows_in_gallery_view(app, modifiers):
    """Whatever holds focus, the arrows navigate tiles in gallery view - they
    never hide the image there."""
    viewer = _viewer(gallery_mode=True)

    _press(viewer, Qt.Key_Down, modifiers)
    viewer.gallery_controller.navigate_gallery_row.assert_called_once_with(1)

    viewer.gallery_controller.navigate_gallery_row.reset_mock()
    _press(viewer, Qt.Key_Up, modifiers)
    viewer.gallery_controller.navigate_gallery_row.assert_called_once_with(-1)
    viewer._hide_image_change.assert_not_called()


# ---------------------------------------------------------------------------
# _hide_image_change keeps the gallery in step with Skip Hidden
# ---------------------------------------------------------------------------

def _hide_stub(hidden=False, show_hidden=False, gallery_moved_on=False):
    stub = MagicMock()
    stub.images = [{'hidden': hidden, 'xml': MagicMock()}]
    stub.current_image = 0
    stub.show_hidden = show_hidden
    stub.hidden_image_count = 1 if hidden else 0
    stub.tr = lambda text: text
    stub._refresh_gallery_for_hidden_change.return_value = gallery_moved_on
    return stub


def test_hiding_an_image_refreshes_the_gallery_when_hidden_images_are_skipped():
    stub = _hide_stub(hidden=False, show_hidden=False)

    Viewer._hide_image_change(stub, True)

    assert stub.images[0]['hidden'] is True
    assert stub.hidden_image_count == 1
    stub._refresh_gallery_for_hidden_change.assert_called_once_with()
    stub._nextImageButton_clicked.assert_called_once_with()


def test_hiding_does_not_also_step_to_the_next_image_when_the_gallery_moved_on():
    """In gallery view the tile that replaced the hidden image's AOI is
    already the next thing to review; stepping the image as well would skip
    past it."""
    stub = _hide_stub(hidden=False, show_hidden=False, gallery_moved_on=True)

    Viewer._hide_image_change(stub, True)

    stub._nextImageButton_clicked.assert_not_called()


def test_hiding_leaves_the_gallery_alone_when_hidden_images_are_shown():
    stub = _hide_stub(hidden=False, show_hidden=True)

    Viewer._hide_image_change(stub, True)

    stub._refresh_gallery_for_hidden_change.assert_not_called()
    stub._nextImageButton_clicked.assert_called_once_with()


def test_rehiding_an_already_hidden_image_does_not_rebuild_the_gallery():
    stub = _hide_stub(hidden=True, show_hidden=False)

    Viewer._hide_image_change(stub, True)

    assert stub.hidden_image_count == 1
    stub._refresh_gallery_for_hidden_change.assert_not_called()


def test_unhiding_an_image_returns_its_aois_to_the_gallery():
    stub = _hide_stub(hidden=True, show_hidden=False)

    Viewer._hide_image_change(stub, False)

    assert stub.images[0]['hidden'] is False
    assert stub.hidden_image_count == 0
    stub._refresh_gallery_for_hidden_change.assert_called_once_with()
    stub._nextImageButton_clicked.assert_not_called()


# ---------------------------------------------------------------------------
# Skip Hidden checkbox and the gallery refresh helper
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("checked, expected_show_hidden", [(True, False), (False, True)])
def test_skip_hidden_toggle_refreshes_the_gallery(checked, expected_show_hidden):
    stub = MagicMock()

    Viewer._skip_hidden_clicked(stub, checked)

    assert stub.show_hidden is expected_show_hidden
    stub._refresh_gallery_for_hidden_change.assert_called_once_with()


@pytest.mark.parametrize("gallery_mode", [True, False])
def test_gallery_refresh_opens_a_replacement_tile_only_in_gallery_view(gallery_mode):
    stub = MagicMock()
    stub.gallery_mode = gallery_mode
    stub.gallery_controller.refresh_gallery.return_value = gallery_mode

    assert Viewer._refresh_gallery_for_hidden_change(stub) is gallery_mode

    stub.gallery_controller.refresh_gallery.assert_called_once_with(activate_replacement=gallery_mode)


def test_gallery_refresh_failure_is_logged_not_raised():
    stub = MagicMock()
    stub.gallery_controller.refresh_gallery.side_effect = RuntimeError("boom")

    assert Viewer._refresh_gallery_for_hidden_change(stub) is False

    stub.logger.error.assert_called_once()


def test_gallery_refresh_without_a_gallery_controller():
    stub = MagicMock(spec=['logger'])

    assert Viewer._refresh_gallery_for_hidden_change(stub) is False
