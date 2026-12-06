"""Space in Grid Review: the key has to get from the focused image to the mode.

Every image load gives the main image keyboard focus, and the image binds
Space to hold-to-pan. Grid Review binds Space (next cell) and Shift+Space
(previous cell) in Viewer.keyPressEvent - which the image never forwarded
Space to. These tests drive a real QtImageViewer with real key events and a
real GridReviewController, joined by the real Viewer.claims_image_key.
"""

from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QKeyEvent, QPixmap
from PySide6.QtWidgets import QApplication

from core.controllers.images.viewer.Viewer import Viewer
from core.views.images.viewer.widgets.QtImageViewer import QtImageViewer


@pytest.fixture(scope='session')
def app():
    return QApplication.instance() or QApplication([])


class _ViewerHost:
    """The slice of Viewer the image talks to, using Viewer's own methods."""

    aoi_creation_mode = False
    claims_image_key = Viewer.claims_image_key

    def __init__(self):
        self.main_image = None
        self.grid_review_controller = None

    def keyPressEvent(self, ev):
        # What Viewer.keyPressEvent does first: grid review gets the key.
        self.grid_review_controller.handle_key(ev)


def _image_viewer(qtbot, host):
    image = QtImageViewer(host)
    qtbot.addWidget(image)
    pixmap = QPixmap(800, 600)
    pixmap.fill(Qt.darkGray)
    image.setImage(pixmap)
    image.resize(400, 300)
    image.show()
    qtbot.waitExposed(image)
    return image


@pytest.fixture
def rig(app, qtbot):
    """(host, main image, grid controller) wired the way the viewer wires them."""
    host = _ViewerHost()
    host.main_image = _image_viewer(qtbot, host)
    with patch("core.controllers.images.viewer.grid.GridReviewController.GridOverlayItem"):
        from core.controllers.images.viewer.grid.GridReviewController import GridReviewController
        parent = MagicMock()
        parent.images = [{'xml': MagicMock(), 'path': 'a.jpg', 'hidden': False,
                          'grid_review': None, 'areas_of_interest': []}]
        parent.current_image = 0
        parent.gallery_mode = False
        parent.messages = {}
        parent.main_image._is_destroyed = False
        parent.main_image.sceneRect.return_value = QRectF(0, 0, 800, 600)
        parent._get_current_image_gsd.return_value = None
        parent.settings_service.get_setting.return_value = None
        parent.settings_service.get_bool_setting.return_value = True
        controller = GridReviewController(parent)
        host.grid_review_controller = controller
        yield host, host.main_image, controller
        # Space marks cells, which arms the debounced save; disarm it before
        # the parent goes or it fires during a later test.
        controller._save_timer.stop()
        parent.reset_mock()
        controller.parent = None


def _send_space(image, modifiers=Qt.NoModifier, auto_repeat=False):
    """Deliver Space the way Qt does to the focused widget."""
    QApplication.sendEvent(image, QKeyEvent(QEvent.KeyPress, Qt.Key_Space, modifiers, '', auto_repeat))


def test_space_on_the_focused_image_advances_grid_review(rig):
    _host, image, controller = rig
    controller.activate()
    assert controller.current_cell == 0

    _send_space(image)

    assert controller.current_cell == 1, "Space must reach grid review from the image"
    assert image._space_held is False, "and must not arm hold-to-pan as well"


def test_holding_space_on_the_focused_image_advances_one_cell(rig):
    """Before Space reached grid review from the image, the image ate the
    auto-repeats; now they must not each mark a cell reviewed."""
    _host, image, controller = rig
    controller.activate()

    _send_space(image)
    for _ in range(15):
        _send_space(image, auto_repeat=True)

    assert controller.current_cell == 1
    assert controller.parent.images[0]['grid_review']['reviewed'] == {0}
    assert image._space_held is False, "a held Space does not arm the pan either"


def test_shift_space_on_the_focused_image_steps_grid_review_back(rig):
    _host, image, controller = rig
    controller.activate()
    _send_space(image)
    _send_space(image)
    assert controller.current_cell == 2

    _send_space(image, Qt.ShiftModifier)

    assert controller.current_cell == 1


def test_space_still_arms_pan_when_grid_review_is_off(rig):
    _host, image, controller = rig
    assert controller.active is False

    _send_space(image)

    assert image._space_held is True
    assert controller.active is False, "Space must not start the mode either"


def test_space_returns_to_pan_after_grid_review_exits(rig):
    _host, image, controller = rig
    controller.activate()
    controller.deactivate()

    _send_space(image)

    assert image._space_held is True


def test_only_the_main_image_is_claimed(rig, qtbot):
    """The north-oriented popup's image shares this host; grid review runs on
    the main image and has no business taking that window's Space."""
    host, _image, controller = rig
    controller.activate()
    popup_image = _image_viewer(qtbot, host)

    _send_space(popup_image)

    assert popup_image._space_held is True
    assert controller.current_cell == 0


def test_claims_image_key_tolerates_a_viewer_without_grid_review(app):
    """Early in construction the controller does not exist yet."""
    host = _ViewerHost()
    del host.grid_review_controller
    host.main_image = object()
    event = QKeyEvent(QEvent.KeyPress, Qt.Key_Space, Qt.NoModifier)

    assert Viewer.claims_image_key(host, event, host.main_image) is False
