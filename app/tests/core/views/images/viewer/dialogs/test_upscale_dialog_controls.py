"""The Upscale dialog follows the Image Viewer Controls preference.

Its image used the classic bindings whatever the preference said, its hint
line described a "right-click to pan" that neither scheme has, and - having
no host window to refit for it - it kept its first fit when resized.
"""

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

from core.views.images.viewer.dialogs import UpscaleDialog as upscale_module
from core.views.images.viewer.dialogs.UpscaleDialog import UpscaleDialog


@pytest.fixture(scope='session')
def app():
    return QApplication.instance() or QApplication([])


def _settings_stub(scheme):
    class _Settings:
        def get_setting(self, key, default=None):
            if key == 'ViewerControlScheme':
                return scheme if scheme is not None else default
            return default

        def get_bool_setting(self, key, default_value=False):
            return default_value

    return _Settings


def _image():
    return np.zeros((120, 160, 3), dtype=np.uint8)


def _standalone(qtbot, monkeypatch, scheme):
    """A dialog with no results viewer behind it; settings never touch disk."""
    monkeypatch.setattr(upscale_module, 'SettingsService', _settings_stub(scheme))
    dialog = UpscaleDialog(image_array=_image())
    qtbot.addWidget(dialog)
    return dialog


class _ViewerParent(QWidget):
    """Stands in for the results viewer that opens the dialog."""

    def __init__(self, scheme):
        super().__init__()
        self.scheme = scheme
        self.adopted = []

    def adopt_control_scheme(self, image_viewer):
        self.adopted.append(image_viewer)
        image_viewer.set_control_scheme(self.scheme)


def test_standalone_dialog_reads_the_preference(app, qtbot, monkeypatch):
    dialog = _standalone(qtbot, monkeypatch, 'standard')
    assert dialog.image_viewer.control_scheme() == 'standard'
    assert dialog.image_viewer.panButton == Qt.LeftButton


def test_standalone_dialog_defaults_to_classic(app, qtbot, monkeypatch):
    dialog = _standalone(qtbot, monkeypatch, None)
    assert dialog.image_viewer.control_scheme() == 'classic'


def test_unreadable_preference_falls_back_to_classic(app, qtbot, monkeypatch):
    class _Broken:
        def get_setting(self, key, default=None):
            raise OSError("settings store unavailable")

        def get_bool_setting(self, key, default_value=False):
            return default_value

    monkeypatch.setattr(upscale_module, 'SettingsService', _Broken)
    dialog = UpscaleDialog(image_array=_image())
    qtbot.addWidget(dialog)

    assert dialog.image_viewer.control_scheme() == 'classic'


def test_dialog_opened_from_the_viewer_registers_with_it(app, qtbot, monkeypatch):
    """Registering is what lets a later preference change reach this image."""
    monkeypatch.setattr(upscale_module, 'SettingsService', _settings_stub('classic'))
    parent = _ViewerParent('standard')
    qtbot.addWidget(parent)

    dialog = UpscaleDialog(parent, image_array=_image())

    assert parent.adopted == [dialog.image_viewer]
    assert dialog.image_viewer.control_scheme() == 'standard'


def test_hint_names_the_classic_pan_gesture(app, qtbot, monkeypatch):
    dialog = _standalone(qtbot, monkeypatch, 'classic')
    text = dialog.info_label.text()
    assert "right-drag to pan" in text
    assert "right-click to pan" not in text
    assert "160 × 120" in text, "the resolution details are still shown"


def test_hint_names_the_standard_pan_gesture(app, qtbot, monkeypatch):
    dialog = _standalone(qtbot, monkeypatch, 'standard')
    text = dialog.info_label.text()
    assert "drag to pan" in text
    assert "right-drag" not in text


def test_hint_follows_a_live_scheme_change(app, qtbot, monkeypatch):
    dialog = _standalone(qtbot, monkeypatch, 'classic')

    dialog.image_viewer.set_control_scheme('standard')

    assert "right-drag" not in dialog.info_label.text()
    assert "drag to pan" in dialog.info_label.text()


def test_image_refits_when_the_dialog_is_resized(app, qtbot, monkeypatch):
    dialog = _standalone(qtbot, monkeypatch, 'classic')
    dialog.show()
    qtbot.waitExposed(dialog)
    image_viewer = dialog.image_viewer

    def fills_viewport():
        visible = image_viewer.mapToScene(image_viewer.viewport().rect()).boundingRect()
        scene = image_viewer.sceneRect()
        slack = min(visible.width() / scene.width(), visible.height() / scene.height())
        return visible.contains(scene) and slack < 1.05

    assert fills_viewport()

    dialog.resize(640, 520)
    QApplication.processEvents()
    assert fills_viewport(), "shrinking the dialog must not crop the image"

    dialog.resize(1200, 900)
    QApplication.processEvents()
    assert fills_viewport(), "enlarging the dialog must enlarge the image"
