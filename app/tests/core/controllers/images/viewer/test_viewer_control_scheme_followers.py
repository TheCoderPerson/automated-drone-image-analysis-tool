"""The control-scheme preference reaches every image the results viewer shows.

"Image Viewer Controls" used to configure the main image only: the Upscale
dialog and the north-oriented popup always used the classic bindings. They
now adopt the scheme through Viewer.adopt_control_scheme and follow later
changes through Viewer.apply_control_scheme.
"""

import gc
import weakref
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

from core.controllers.images.viewer.CoordinateController import CoordinateController
from core.controllers.images.viewer.Viewer import Viewer
from core.views.images.viewer.widgets.QtImageViewer import QtImageViewer


@pytest.fixture(scope='session')
def app():
    return QApplication.instance() or QApplication([])


class _Settings:
    def __init__(self, scheme):
        self.scheme = scheme

    def get_setting(self, key, default=None):
        assert key == 'ViewerControlScheme'
        return self.scheme if self.scheme is not None else default


class _ViewerSlice:
    """The slice of Viewer these methods use, running Viewer's own code."""

    aoi_creation_mode = False
    apply_control_scheme = Viewer.apply_control_scheme
    adopt_control_scheme = Viewer.adopt_control_scheme
    _control_scheme_setting = Viewer._control_scheme_setting

    def __init__(self, scheme='classic'):
        self.settings_service = _Settings(scheme)
        self.main_image = QtImageViewer(self)
        self._scheme_followers = weakref.WeakSet()
        self.help_dialog = None


def _secondary(host):
    return QtImageViewer(host)


def test_adopting_applies_the_current_scheme(app):
    host = _ViewerSlice('standard')
    secondary = _secondary(host)
    assert secondary.control_scheme() == 'classic'

    host.adopt_control_scheme(secondary)

    assert secondary.control_scheme() == 'standard'
    assert secondary.panButton == Qt.LeftButton


def test_scheme_change_reaches_main_image_and_followers(app):
    host = _ViewerSlice('classic')
    first, second = _secondary(host), _secondary(host)
    host.adopt_control_scheme(first)
    host.adopt_control_scheme(second)

    host.settings_service.scheme = 'standard'
    host.apply_control_scheme()

    assert host.main_image.control_scheme() == 'standard'
    assert first.control_scheme() == 'standard'
    assert second.control_scheme() == 'standard'


def test_unset_preference_means_classic(app):
    host = _ViewerSlice(None)
    secondary = _secondary(host)
    secondary.set_control_scheme('standard')

    host.adopt_control_scheme(secondary)

    assert secondary.control_scheme() == 'classic'


def test_followers_are_not_kept_alive(app):
    """A closed dialog's viewer must be collectable."""
    host = _ViewerSlice('classic')
    secondary = _secondary(host)
    host.adopt_control_scheme(secondary)
    assert len(host._scheme_followers) == 1

    del secondary
    gc.collect()

    assert len(host._scheme_followers) == 0


def test_a_follower_qt_already_deleted_is_dropped_not_fatal(app):
    host = _ViewerSlice('classic')
    alive = _secondary(host)
    dead = MagicMock()
    dead.set_control_scheme.side_effect = RuntimeError("Internal C++ object already deleted")
    host._scheme_followers = {dead, alive}       # plain set: mocks aren't weak-referenceable

    host.settings_service.scheme = 'standard'
    host.apply_control_scheme()

    assert alive.control_scheme() == 'standard'
    assert dead not in host._scheme_followers


def test_visible_help_dialog_is_refreshed(app):
    host = _ViewerSlice('classic')
    host.help_dialog = MagicMock()
    host.help_dialog.isVisible.return_value = True

    host.apply_control_scheme()

    host.help_dialog.refresh_content.assert_called_once_with()


def test_hidden_help_dialog_is_left_alone(app):
    """It rebuilds itself the next time it is shown."""
    host = _ViewerSlice('classic')
    host.help_dialog = MagicMock()
    host.help_dialog.isVisible.return_value = False

    host.apply_control_scheme()

    host.help_dialog.refresh_content.assert_not_called()


# --------------------------------------------------------------------------- #
#  North-oriented popup                                                        #
# --------------------------------------------------------------------------- #

class _PopupParent(QWidget):
    """A real widget (the popup needs a QWidget parent) with the viewer bits."""

    aoi_creation_mode = False

    def __init__(self):
        super().__init__()
        self.current_image = 0
        self.images = [{'path': 'img.jpg', 'mask_path': '', 'bearing': None}]
        self.current_image_array = np.zeros((60, 80, 3), dtype=np.uint8)
        self.status_controller = MagicMock()
        self.adopted = []

    def adopt_control_scheme(self, image_viewer):
        self.adopted.append(image_viewer)
        image_viewer.set_control_scheme('standard')


def test_north_oriented_popup_adopts_the_control_scheme(app, qtbot):
    parent = _PopupParent()
    qtbot.addWidget(parent)
    controller = CoordinateController(parent)

    with patch('core.controllers.images.viewer.CoordinateController.ImageService') as image_service:
        image_service.return_value.get_camera_yaw.return_value = 90.0
        image_service.rotate_image.side_effect = lambda array, angle: array
        controller.show_north_oriented_image()

    popup = controller.north_oriented_popup
    assert popup is not None, "the popup should have opened"
    try:
        image_viewers = popup.findChildren(QtImageViewer)
        assert len(image_viewers) == 1
        assert parent.adopted == image_viewers
        assert image_viewers[0].control_scheme() == 'standard'
    finally:
        popup.close()
