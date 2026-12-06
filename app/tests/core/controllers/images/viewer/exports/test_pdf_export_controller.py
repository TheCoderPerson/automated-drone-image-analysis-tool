"""Unit tests for PDFExportController."""

import pytest
from unittest.mock import MagicMock, patch
from PySide6.QtWidgets import QDialog

from core.controllers.images.viewer.exports.PDFExportController import (
    PDFExportController,
    PdfGenerationThread,
)


@pytest.fixture
def controller():
    parent = MagicMock()
    return PDFExportController(parent)


# ---------------------------------------------------------------------------
# PdfGenerationThread
# ---------------------------------------------------------------------------

def test_thread_cancel_only_asks_the_worker_to_stop():
    """canceled is the worker's report that it HAS stopped; emitting it from
    cancel() let the controller kill a thread that was still writing."""
    thread = PdfGenerationThread(MagicMock(), "/out.pdf")
    cancelled = []
    thread.canceled.connect(lambda: cancelled.append(True))
    thread.cancel()
    assert thread._is_canceled is True
    assert cancelled == []


def test_thread_reports_cancel_not_success_when_generation_was_cancelled():
    """generate_report returns quietly on a cancel; that used to be reported
    as a successfully generated report."""
    pdf_gen = MagicMock()
    thread = PdfGenerationThread(pdf_gen, "/out.pdf")

    def generate(output_path, progress_callback=None, cancel_check=None):
        thread.cancel()
        assert cancel_check() is True
        return None

    pdf_gen.generate_report.side_effect = generate
    outcomes = []
    thread.success.connect(lambda: outcomes.append("success"))
    thread.canceled.connect(lambda: outcomes.append("canceled"))
    thread.errorOccurred.connect(lambda msg: outcomes.append("error"))

    thread.run()

    assert outcomes == ["canceled"]


def test_thread_reports_an_error_after_a_cancel_as_the_cancel():
    pdf_gen = MagicMock()
    thread = PdfGenerationThread(pdf_gen, "/out.pdf")

    def generate(output_path, progress_callback=None, cancel_check=None):
        thread.cancel()
        raise RuntimeError("interrupted")

    pdf_gen.generate_report.side_effect = generate
    outcomes = []
    thread.canceled.connect(lambda: outcomes.append("canceled"))
    thread.errorOccurred.connect(lambda msg: outcomes.append("error"))

    thread.run()

    assert outcomes == ["canceled"]


def test_thread_emits_success_on_completion():
    pdf_gen = MagicMock()
    pdf_gen.generate_report.return_value = None  # No error
    thread = PdfGenerationThread(pdf_gen, "/out.pdf")
    successes = []
    thread.success.connect(lambda: successes.append(True))
    thread.run()
    assert successes == [True]


def test_thread_emits_error_on_generator_error():
    pdf_gen = MagicMock()
    pdf_gen.generate_report.return_value = "generation failed"
    thread = PdfGenerationThread(pdf_gen, "/out.pdf")
    errors = []
    thread.errorOccurred.connect(lambda msg: errors.append(msg))
    thread.run()
    assert errors == ["generation failed"]


def test_thread_emits_error_on_exception():
    pdf_gen = MagicMock()
    pdf_gen.generate_report.side_effect = RuntimeError("boom")
    thread = PdfGenerationThread(pdf_gen, "/out.pdf")
    errors = []
    thread.errorOccurred.connect(lambda msg: errors.append(msg))
    thread.run()
    assert errors == ["boom"]


def test_thread_skips_run_when_pre_cancelled():
    pdf_gen = MagicMock()
    thread = PdfGenerationThread(pdf_gen, "/out.pdf")
    thread._is_canceled = True
    cancelled = []
    thread.canceled.connect(lambda: cancelled.append(True))
    thread.run()
    pdf_gen.generate_report.assert_not_called()
    assert cancelled == [True]


# ---------------------------------------------------------------------------
# Controller callbacks
# ---------------------------------------------------------------------------

def test_on_progress_updated_forwards(controller):
    controller.progress_dialog = MagicMock()
    controller._on_progress_updated(5, 10, "working")
    controller.progress_dialog.update_progress.assert_called_once_with(5, 10, "working")


def test_on_pdf_generation_finished_shows_success(controller):
    controller.progress_dialog = MagicMock()
    with patch(
        "core.controllers.images.viewer.exports.PDFExportController.QMessageBox"
    ) as MockQMB:
        controller._on_pdf_generation_finished()
    controller.progress_dialog.accept.assert_called_once()
    MockQMB.information.assert_called_once()


def test_on_pdf_generation_cancelled_rejects_dialog(controller):
    controller.progress_dialog = MagicMock()
    controller.progress_dialog.isVisible.return_value = True
    controller.pdf_thread = MagicMock()
    controller.pdf_thread.isRunning.return_value = False

    controller._on_pdf_generation_cancelled()

    controller.progress_dialog.reject.assert_called_once()


def test_on_pdf_generation_cancelled_never_kills_the_thread(controller):
    """terminate() cut the worker off mid-write, leaving a truncated PDF and
    its temporary images behind; wait() froze the window."""
    controller.progress_dialog = MagicMock()
    controller.pdf_thread = MagicMock()
    controller.pdf_thread.isRunning.return_value = True

    with patch("core.controllers.images.viewer.exports.PDFExportController.release_when_finished") as release:
        controller._on_pdf_generation_cancelled()

    controller.pdf_thread.terminate.assert_not_called()
    controller.pdf_thread.wait.assert_not_called()
    release.assert_called_once_with(controller.pdf_thread)
    controller.parent.status_controller.show_toast.assert_called_once()
    assert controller._outcome == 'cancelled'


def test_on_pdf_generation_error_shows_error(controller):
    controller.progress_dialog = MagicMock()
    controller.progress_dialog.isVisible.return_value = True
    controller._show_error = MagicMock()
    controller._on_pdf_generation_error("bad thing")
    controller._show_error.assert_called_once()


def test_show_toast_goes_through_the_status_controller():
    """The viewer's toasts belong to its status controller; the old lookup
    for a parent._show_toast the viewer does not have dropped them all."""
    parent = MagicMock()
    controller = PDFExportController(parent)
    assert controller._show_toast("hello", 2000, "#fff") is True
    parent.status_controller.show_toast.assert_called_once_with("hello", 2000, color="#fff")


def test_show_toast_falls_back_to_a_parent_toast():
    parent = MagicMock(spec=['_show_toast'])
    controller = PDFExportController(parent)
    controller._show_toast("hello", 2000, "#fff")
    parent._show_toast.assert_called_once_with("hello", 2000, "#fff")


def test_show_error_falls_back_to_messagebox_when_parent_lacks_handler():
    parent = MagicMock(spec=[])  # parent has no _show_error method
    controller = PDFExportController(parent)
    with patch(
        "core.controllers.images.viewer.exports.PDFExportController.QMessageBox"
    ) as MockQMB:
        controller._show_error("err")
    MockQMB.critical.assert_called_once()


# ---------------------------------------------------------------------------
# Export flow: dialog cancelled → returns False
# ---------------------------------------------------------------------------

def test_export_pdf_dialog_cancelled_returns_false(controller):
    with patch(
        "core.controllers.images.viewer.exports.PDFExportController.PDFExportDialog"
    ) as MockDialog:
        MockDialog.return_value.exec.return_value = QDialog.Rejected
        result = controller.export_pdf([], {})
    assert result is False


# ---------------------------------------------------------------------------
# Image filtering
# ---------------------------------------------------------------------------

def test_export_pdf_no_flagged_no_include_returns_false(controller):
    images = [
        {"path": "a.jpg", "areas_of_interest": [{"id": 1}], "hidden": False},
        {"path": "b.jpg", "areas_of_interest": [{"id": 2}], "hidden": False},
    ]
    flagged_aois = {}  # nothing flagged

    with patch(
        "core.controllers.images.viewer.exports.PDFExportController.PDFExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.PDFExportController.QMessageBox"
    ):
        dialog = MockDialog.return_value
        dialog.exec.return_value = QDialog.Accepted
        dialog.get_organization.return_value = "Org"
        dialog.get_search_name.return_value = "Search"
        dialog.get_include_images_without_flagged_aois.return_value = False
        dialog.get_map_tile_source.return_value = "OSM"

        result = controller.export_pdf(images, flagged_aois)
    assert result is False


def test_export_pdf_no_images_include_all_returns_false(controller):
    images = []  # no images at all
    flagged_aois = {}

    with patch(
        "core.controllers.images.viewer.exports.PDFExportController.PDFExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.PDFExportController.QMessageBox"
    ):
        dialog = MockDialog.return_value
        dialog.exec.return_value = QDialog.Accepted
        dialog.get_organization.return_value = "Org"
        dialog.get_search_name.return_value = "Search"
        dialog.get_include_images_without_flagged_aois.return_value = True
        dialog.get_map_tile_source.return_value = "OSM"

        result = controller.export_pdf(images, flagged_aois)
    assert result is False


def test_export_pdf_file_dialog_cancelled_returns_false(controller):
    images = [{"path": "a.jpg", "areas_of_interest": [{"id": 1}], "hidden": False}]
    flagged_aois = {0: {0}}

    with patch(
        "core.controllers.images.viewer.exports.PDFExportController.PDFExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.PDFExportController.QFileDialog"
    ) as MockFileDialog, patch(
        "core.controllers.images.viewer.exports.PDFExportController.QMessageBox"
    ):
        dialog = MockDialog.return_value
        dialog.exec.return_value = QDialog.Accepted
        dialog.get_organization.return_value = "Org"
        dialog.get_search_name.return_value = "Search"
        dialog.get_include_images_without_flagged_aois.return_value = False
        dialog.get_map_tile_source.return_value = "OSM"

        MockFileDialog.getSaveFileName.return_value = ("", "")  # cancelled
        result = controller.export_pdf(images, flagged_aois)
    assert result is False


def test_export_pdf_lists_duplicates_found_outside_the_filtered_copy(controller):
    """Duplicates are unflagged, so the filtered report images drop them; the
    generator gets their sightings from the full image list instead."""
    images = [
        {"path": "a.jpg", "name": "a.jpg", "hidden": False,
         "areas_of_interest": [{"number": 1, "flagged": True}]},
        {"path": "b.jpg", "name": "b.jpg", "hidden": False,
         "areas_of_interest": [{"number": 2, "duplicate_of": 1}]},
    ]
    module = "core.controllers.images.viewer.exports.PDFExportController"
    with patch(f"{module}.PDFExportDialog") as MockDialog, \
            patch(f"{module}.QFileDialog") as MockFileDialog, \
            patch(f"{module}.QMessageBox"), \
            patch(f"{module}.PdfGeneratorService") as MockGenerator, \
            patch(f"{module}.ExportProgressDialog"), \
            patch(f"{module}.PdfGenerationThread"):
        dialog = MockDialog.return_value
        dialog.exec.return_value = QDialog.Accepted
        dialog.get_include_images_without_flagged_aois.return_value = False
        MockFileDialog.getSaveFileName.return_value = ("/tmp/out.pdf", "")

        controller.export_pdf(images, {0: {0}})

    generator = MockGenerator.return_value
    assert [img["name"] for img in MockGenerator.call_args.kwargs["images"]] == ["a.jpg"]
    sightings = generator.duplicate_sightings[1]
    assert [(s.image_name, s.number) for s in sightings] == [("b.jpg", 2)]


# ---------------------------------------------------------------------------
# What the report contains
# ---------------------------------------------------------------------------

def test_report_images_keep_only_flagged_aois_and_number_them():
    from core.services.export.PdfGeneratorService import REPORT_POSITION, REPORT_WITHOUT_AOIS
    aois = [{"center": (1, 1)}, {"center": (2, 2)}, {"center": (3, 3)}]
    images = [{"path": "a.jpg", "areas_of_interest": aois}]

    report = PDFExportController._report_images(images, {0: {2}}, False)

    assert [aoi["center"] for aoi in report[0]["areas_of_interest"]] == [(3, 3)]
    assert report[0]["areas_of_interest"][0][REPORT_POSITION] == 2
    assert REPORT_WITHOUT_AOIS not in report[0]
    # The viewer's own dicts are untouched
    assert REPORT_POSITION not in aois[2]
    assert images[0]["areas_of_interest"] is aois


def test_report_images_include_an_unflagged_image_without_its_aois():
    """It used to keep every unflagged AOI - a page each."""
    from core.services.export.PdfGeneratorService import REPORT_WITHOUT_AOIS
    images = [
        {"path": "flagged.jpg", "areas_of_interest": [{"id": 1}]},
        {"path": "plain.jpg", "areas_of_interest": [{"id": 2}, {"id": 3}, {"id": 4}]},
        {"path": "hidden.jpg", "hidden": True, "areas_of_interest": [{"id": 5}]},
    ]

    included = PDFExportController._report_images(images, {0: {0}}, True)
    excluded = PDFExportController._report_images(images, {0: {0}}, False)

    assert [img["path"] for img in included] == ["flagged.jpg", "plain.jpg"]
    assert included[1]["areas_of_interest"] == []
    assert included[1][REPORT_WITHOUT_AOIS] is True
    assert len(images[1]["areas_of_interest"]) == 3
    assert [img["path"] for img in excluded] == ["flagged.jpg"]


def _run_export(controller, images, flagged, include=False, start_effect=None):
    module = "core.controllers.images.viewer.exports.PDFExportController"
    with patch(f"{module}.PDFExportDialog") as MockDialog, \
            patch(f"{module}.QFileDialog") as MockFileDialog, \
            patch(f"{module}.QMessageBox"), \
            patch(f"{module}.PdfGeneratorService") as MockGenerator, \
            patch(f"{module}.ExportProgressDialog") as MockProgress, \
            patch(f"{module}.PdfGenerationThread") as MockThread:
        MockGenerator.report_steps.side_effect = lambda imgs: len(imgs)
        dialog = MockDialog.return_value
        dialog.exec.return_value = QDialog.Accepted
        dialog.get_include_images_without_flagged_aois.return_value = include
        MockFileDialog.getSaveFileName.return_value = ("/tmp/out.pdf", "")
        if start_effect is not None:
            MockThread.return_value.start.side_effect = start_effect
        result = controller.export_pdf(images, flagged)
    return result, MockGenerator, MockProgress, MockThread


def test_export_snapshots_the_override_for_the_report():
    """Read on the GUI thread from the viewer's altitude controller - the
    attribute the report used to read does not exist on the viewer."""
    parent = MagicMock()
    parent.altitude_controller.get_effective_altitude.return_value = 250.0
    parent.app_version = "2.2.0"
    controller = PDFExportController(parent)
    images = [{"path": "a.jpg", "name": "a.jpg", "areas_of_interest": [{"number": 1}]}]

    result, MockGenerator, _, _ = _run_export(controller, images, {0: {0}})

    assert result is True
    provenance = MockGenerator.return_value.provenance
    assert provenance.altitude_override_ft == 250.0
    assert provenance.version == "2.2.0"
    assert MockGenerator.return_value.all_images_for_map is images


def test_export_does_not_reopen_a_dialog_the_worker_already_closed(controller):
    """A report finished during the processEvents() after show() closed the
    dialog; exec() then reopened it with nothing left to close it."""
    images = [{"path": "a.jpg", "name": "a.jpg", "areas_of_interest": [{"number": 1}]}]

    def finish_immediately():
        controller._on_pdf_generation_finished()

    with patch("core.controllers.images.viewer.exports.PDFExportController.QMessageBox"):
        result, _, MockProgress, _ = _run_export(
            controller, images, {0: {0}}, start_effect=finish_immediately)

    assert result is True
    MockProgress.return_value.exec.assert_not_called()


def test_export_waits_on_the_dialog_while_the_report_runs(controller):
    images = [{"path": "a.jpg", "name": "a.jpg", "areas_of_interest": [{"number": 1}]}]

    result, _, MockProgress, MockThread = _run_export(controller, images, {0: {0}})

    assert result is True
    MockProgress.return_value.exec.assert_called_once()
    MockThread.return_value.cancel.assert_not_called()
