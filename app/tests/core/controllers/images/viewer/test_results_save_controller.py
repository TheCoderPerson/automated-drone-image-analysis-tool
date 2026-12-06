"""Tests for ResultsSaveController - the one path that writes the results file.

A failed write used to be handled differently by every caller: flags and
comments swallowed it (the viewer showed changes that were never on disk) and
hiding an image let it escape into the excepthook that ends the application.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from core.controllers.images.viewer.ResultsSaveController import ResultsSaveController
from core.controllers.images.viewer.Viewer import Viewer
from core.services.XmlService import XmlService

_MODULE = "core.controllers.images.viewer.ResultsSaveController"

_XML = """<data><settings/><images>
<image path="a.jpg" hidden="False"><areas_of_interest center="(5, 5)" radius="3" area="9" number="1" flagged="False"/></image>
</images></data>"""


@pytest.fixture
def viewer(tmp_path):
    """Stand-in viewer over a real results file, with a recording toast."""
    xml_path = tmp_path / "ADIAT_Data.xml"
    xml_path.write_text(_XML)
    stand_in = SimpleNamespace(
        xml_service=XmlService(str(xml_path)),
        xml_path=str(xml_path),
        status_controller=MagicMock(),
    )
    stand_in.results_save_controller = ResultsSaveController(stand_in)
    return stand_in


def _fail_writes(viewer, error=None):
    viewer.xml_service.save_xml_file = MagicMock(
        side_effect=error or PermissionError(13, "Permission denied"))


def _restore_writes(viewer):
    viewer.xml_service.save_xml_file = XmlService.save_xml_file.__get__(viewer.xml_service)


def test_a_successful_save_writes_the_file_and_says_nothing(viewer):
    controller = viewer.results_save_controller
    viewer.xml_service.get_images()[0]["xml"].set("hidden", "True")

    with patch(f"{_MODULE}.QMessageBox") as box:
        assert controller.save("hiding image a.jpg") is True

    assert XmlService(viewer.xml_path).get_images()[0]["hidden"] is True
    assert controller.has_unsaved_changes is False
    box.warning.assert_not_called()
    viewer.status_controller.show_toast.assert_not_called()


def test_a_failed_save_is_logged_with_context_and_shown_to_the_user(viewer):
    controller = viewer.results_save_controller
    controller.logger = MagicMock()
    _fail_writes(viewer)

    with patch(f"{_MODULE}.QMessageBox") as box:
        assert controller.save("flagging AOI 1 of a.jpg") is False

    logged = controller.logger.error.call_args[0][0]
    assert viewer.xml_path in logged
    assert "flagging AOI 1 of a.jpg" in logged
    assert "Permission denied" in logged
    box.warning.assert_called_once()
    assert viewer.xml_path in box.warning.call_args[0][2]
    assert controller.has_unsaved_changes is True


def test_repeated_failures_use_a_toast_instead_of_a_dialog_per_change(viewer):
    controller = viewer.results_save_controller
    _fail_writes(viewer)

    with patch(f"{_MODULE}.QMessageBox") as box:
        controller.save("flagging AOI 1")
        controller.save("flagging AOI 2")
        controller.save("flagging AOI 3")

    assert box.warning.call_count == 1
    assert viewer.status_controller.show_toast.call_count == 2


def test_the_next_successful_save_writes_what_failed_and_says_so(viewer):
    controller = viewer.results_save_controller
    aoi = viewer.xml_service.get_images()[0]["areas_of_interest"][0]
    aoi["xml"].set("flagged", "True")
    _fail_writes(viewer)
    with patch(f"{_MODULE}.QMessageBox"):
        assert controller.save("flagging AOI 1") is False
    assert XmlService(viewer.xml_path).get_images()[0]["areas_of_interest"][0]["flagged"] is False

    _restore_writes(viewer)
    viewer.status_controller.reset_mock()
    with patch(f"{_MODULE}.QMessageBox") as box:
        assert controller.save("hiding image a.jpg") is True

    # The earlier flag rode along with this write.
    assert XmlService(viewer.xml_path).get_images()[0]["areas_of_interest"][0]["flagged"] is True
    assert controller.has_unsaved_changes is False
    viewer.status_controller.show_toast.assert_called_once()
    box.warning.assert_not_called()

    # A new failure after a recovery gets the dialog again.
    _fail_writes(viewer)
    with patch(f"{_MODULE}.QMessageBox") as box:
        controller.save("flagging AOI 1")
    box.warning.assert_called_once()


def test_a_best_effort_save_fails_quietly_and_is_not_an_unsaved_review_change(viewer):
    controller = viewer.results_save_controller
    controller.logger = MagicMock()
    _fail_writes(viewer, OSError(30, "Read-only file system"))

    with patch(f"{_MODULE}.QMessageBox") as box:
        assert controller.save("backfilling AOI numbers", notify=False) is False

    controller.logger.error.assert_called_once()
    box.warning.assert_not_called()
    viewer.status_controller.show_toast.assert_not_called()
    assert controller.has_unsaved_changes is False


def test_save_without_a_results_file_reports_failure(viewer):
    viewer.xml_path = None
    assert viewer.results_save_controller.save("flagging AOI 1") is False


# ---------------------------------------------------------------------------
# confirm_close
# ---------------------------------------------------------------------------

def test_closing_with_nothing_unsaved_does_not_write_or_ask(viewer):
    viewer.xml_service.save_xml_file = MagicMock()
    with patch(f"{_MODULE}.QMessageBox") as box:
        assert viewer.results_save_controller.confirm_close() is True
    viewer.xml_service.save_xml_file.assert_not_called()
    box.question.assert_not_called()


def test_closing_retries_the_save_before_asking(viewer):
    controller = viewer.results_save_controller
    _fail_writes(viewer)
    with patch(f"{_MODULE}.QMessageBox"):
        controller.save("flagging AOI 1")

    _restore_writes(viewer)
    with patch(f"{_MODULE}.QMessageBox") as box:
        assert controller.confirm_close() is True
    box.question.assert_not_called()
    assert controller.has_unsaved_changes is False


@pytest.mark.parametrize("answer_yes", [True, False])
def test_closing_with_changes_that_still_cannot_be_saved_is_the_users_call(viewer, answer_yes):
    controller = viewer.results_save_controller
    _fail_writes(viewer)
    with patch(f"{_MODULE}.QMessageBox") as box:
        box.Yes, box.No = 1, 0
        controller.save("flagging AOI 1")
        box.question.return_value = box.Yes if answer_yes else box.No
        assert controller.confirm_close() is answer_yes
        box.question.assert_called_once()

        # Discarding is final; keeping the viewer open keeps the changes pending.
        assert controller.has_unsaved_changes is (not answer_yes)


# ---------------------------------------------------------------------------
# Viewer wiring
# ---------------------------------------------------------------------------

def _hide_stub(viewer):
    """The attributes Viewer._hide_image_change touches, over the real save path."""
    image = viewer.xml_service.get_images()[0]
    stub = MagicMock()
    stub.tr = lambda text: text
    stub.images = [image]
    stub.current_image = 0
    stub.hidden_image_count = 0
    stub.xml_service = viewer.xml_service
    stub.xml_path = viewer.xml_path
    stub.results_save_controller = ResultsSaveController(stub)
    stub.save_results = lambda operation, notify=True: Viewer.save_results(stub, operation, notify)
    return stub, image


def test_hiding_an_image_survives_a_results_file_that_cannot_be_written(viewer):
    """The unguarded save here raised out of keyPressEvent into the app's
    excepthook, which exits the process."""
    stub, image = _hide_stub(viewer)
    _fail_writes(viewer)

    with patch(f"{_MODULE}.QMessageBox") as box:
        Viewer._hide_image_change(stub, True)

    box.warning.assert_called_once()
    # The change stays applied in the viewer and is retried with the next save.
    assert image["hidden"] is True
    assert image["xml"].get("hidden") == "True"
    assert stub.hidden_image_count == 1
    stub._nextImageButton_clicked.assert_called_once()
    assert stub.results_save_controller.has_unsaved_changes is True


def test_hiding_an_image_is_written_to_the_results_file(viewer):
    stub, image = _hide_stub(viewer)

    Viewer._hide_image_change(stub, True)

    assert XmlService(viewer.xml_path).get_images()[0]["hidden"] is True


def test_close_is_refused_while_the_user_keeps_unsaved_changes():
    stub = MagicMock()
    stub.results_save_controller.confirm_close.return_value = False
    event = MagicMock()

    Viewer.closeEvent(stub, event)

    event.ignore.assert_called_once()
    event.accept.assert_not_called()
    # Nothing was torn down: the viewer stays usable.
    stub.thumbnail_controller.cleanup.assert_not_called()
    stub.interaction_log.end_session.assert_not_called()


def test_close_flushes_pending_grid_marks_before_deciding():
    order = []
    stub = MagicMock()
    stub._threads = []
    stub.grid_review_controller.cleanup.side_effect = lambda: order.append("grid")
    stub.results_save_controller.confirm_close.side_effect = lambda: order.append("confirm") or True
    event = MagicMock()

    with patch("core.controllers.images.TerrainAcquisitionController.TerrainAcquisitionController"):
        Viewer.closeEvent(stub, event)

    assert order == ["grid", "confirm"]
    event.accept.assert_called_once()
