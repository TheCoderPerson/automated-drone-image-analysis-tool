"""Tests for a results viewer whose load the user cancelled.

When source images are missing and the user cancels the "locate them"
prompt, Viewer.__init__ returns early. MainWindow then called show() on the
half-built window: showEvent raised AttributeError, which left the button's
slot for the excepthook that ends the application.
"""

from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtWidgets import QMainWindow

from core.controllers.images.viewer.Viewer import Viewer

_MODULE = "core.controllers.images.viewer.Viewer"

_RESULTS = """<data><settings input_dir="/nowhere" thermal="False"/><images>
<image path="{image}" hidden="False" width="640" height="480">
<areas_of_interest center="(5, 5)" radius="3" area="9" number="1" flagged="False"/>
</image></images></data>"""


class _Settings:
    """Stand-in SettingsService: defaults only, nothing read from or written
    to the user's real settings."""

    def get_setting(self, name, default_value=None):
        return default_value

    def get_bool_setting(self, name, default_value=False):
        return default_value

    def set_setting(self, name, value):
        pass


@pytest.fixture
def cancelled_viewer(qtbot, tmp_path):
    """A real Viewer built over results whose image is missing, with the
    user cancelling the prompt to locate it."""
    xml_path = tmp_path / "ADIAT_Data.xml"
    xml_path.write_text(_RESULTS.format(image=str(tmp_path / "missing.jpg")))

    with patch(f"{_MODULE}.SettingsService", _Settings), \
            patch(f"{_MODULE}.ResultsLoadingDialog"), \
            patch(f"{_MODULE}.QMessageBox") as message_box, \
            patch(f"{_MODULE}.PathValidationController") as path_validation:
        path_validation.return_value.validate_and_fix_paths.return_value = False
        viewer = Viewer(str(xml_path), 'Lat/Long - Decimal Degrees', 'Fahrenheit', 'Feet', False, 'Dark')
    qtbot.addWidget(viewer)
    viewer.message_box = message_box
    return viewer


def test_a_cancelled_load_is_reported_to_the_caller(cancelled_viewer):
    assert cancelled_viewer.load_cancelled is True
    cancelled_viewer.message_box.critical.assert_called_once()


def test_a_cancelled_viewer_can_be_shown_without_raising_and_stays_hidden(cancelled_viewer, qtbot):
    """show() is what MainWindow did next; it must be harmless."""
    cancelled_viewer.show()
    cancelled_viewer.showMaximized()
    qtbot.wait(10)

    assert cancelled_viewer.isVisible() is False


def test_a_cancelled_load_ends_the_review_log_session_at_once(tmp_path, qtbot):
    """The cleanup used to be a deferred close(); once the caller dropped the
    viewer that never ran, and the review-activity session stayed open."""
    xml_path = tmp_path / "ADIAT_Data.xml"
    xml_path.write_text(_RESULTS.format(image=str(tmp_path / "missing.jpg")))

    with patch(f"{_MODULE}.SettingsService", _Settings), \
            patch(f"{_MODULE}.ResultsLoadingDialog"), \
            patch(f"{_MODULE}.QMessageBox"), \
            patch(f"{_MODULE}.AOIInteractionLogService") as log_service, \
            patch(f"{_MODULE}.PathValidationController") as path_validation:
        path_validation.return_value.validate_and_fix_paths.return_value = False
        viewer = Viewer(str(xml_path), 'Lat/Long - Decimal Degrees', 'Fahrenheit', 'Feet', False, 'Dark')
        qtbot.addWidget(viewer)

        # Before __init__ returned - no event loop turn needed.
        log_service.return_value.end_session.assert_called_once()


def test_a_viewer_that_loaded_normally_is_shown(qtbot):
    """The guard only concerns cancelled loads."""
    viewer = Viewer.__new__(Viewer)
    QMainWindow.__init__(viewer)
    qtbot.addWidget(viewer)
    viewer.load_cancelled = False
    viewer.main_image = None
    viewer._gallery_setup_pending = False
    viewer._threads = []

    viewer.show()

    assert viewer.isVisible() is True
    viewer.hide()
