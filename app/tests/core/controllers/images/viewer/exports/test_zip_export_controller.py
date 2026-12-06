"""Unit tests for ZipExportController."""

import os
import tempfile
from pathlib import Path

import pytest
from unittest.mock import MagicMock, patch
from PySide6.QtWidgets import QDialog

from core.controllers.images.viewer.exports.ZipExportController import (
    ZipExportController,
    ZipExportThread,
)


def _parent():
    parent = MagicMock()
    parent.aoi_controller.flagged_aois = {}
    parent.xml_path = None
    parent.xml_service = None
    parent.settings = {"identifier_color": (255, 0, 0)}
    parent.showAOIsButton.isChecked.return_value = True
    parent.showPOIsButton.isChecked.return_value = False
    return parent


@pytest.fixture
def controller():
    return ZipExportController(_parent())


# ---------------------------------------------------------------------------
# ZipExportThread behavior
# ---------------------------------------------------------------------------

def test_thread_cancel_sets_flag():
    thread = ZipExportThread(MagicMock(), [], "native", "/out.zip")
    assert thread._cancel is False
    thread.cancel()
    assert thread._cancel is True


def test_thread_emits_canceled_when_native_cancelled():
    controller = MagicMock()
    thread = ZipExportThread(controller, [{"path": "a.jpg"}], "native", "/out.zip")
    thread._cancel = True  # pre-cancel

    cancelled = []
    thread.canceled.connect(lambda: cancelled.append(True))

    with patch("core.controllers.images.viewer.exports.ZipExportController.tempfile.mkdtemp") as mock_mkdtemp:
        mock_mkdtemp.return_value = tempfile.mkdtemp(prefix="test_zip_")
        thread.run()

    assert cancelled == [True]


def test_thread_success_on_native_export():
    controller = MagicMock()
    thread = ZipExportThread(controller, [{"path": "a.jpg"}], "native", "/out.zip")
    successes = []
    thread.success.connect(lambda: successes.append(True))

    with patch("core.controllers.images.viewer.exports.ZipExportController.ZipBundleService"):
        thread.run()

    assert successes == [True]
    controller._export_native_prepare.assert_called_once()
    controller._export_native_copy_one.assert_called_once()
    controller._export_native_finalize.assert_called_once()


def test_thread_success_on_augmented_export():
    controller = MagicMock()
    thread = ZipExportThread(controller, [{"path": "a.jpg"}], "augmented", "/out.zip")
    successes = []
    thread.success.connect(lambda: successes.append(True))

    with patch("core.controllers.images.viewer.exports.ZipExportController.ZipBundleService"):
        thread.run()

    assert successes == [True]
    controller._export_augmented_one.assert_called_once()


def test_thread_error_on_exception():
    controller = MagicMock()
    controller._export_native_prepare.side_effect = RuntimeError("fail")
    thread = ZipExportThread(controller, [{"path": "a.jpg"}], "native", "/out.zip")
    errors = []
    thread.errorOccurred.connect(lambda msg: errors.append(msg))

    thread.run()
    assert errors == ["fail"]


# ---------------------------------------------------------------------------
# Controller callbacks
# ---------------------------------------------------------------------------

def test_on_zip_success_shows_toast(controller):
    """The viewer's toasts live on its status controller (#15): the success
    message used to go to a method the viewer does not have, and vanished."""
    controller.progress_dialog = MagicMock()
    controller._on_zip_success()
    controller.progress_dialog.accept.assert_called_once()
    controller.parent.status_controller.show_toast.assert_called_once()
    assert controller.parent.status_controller.show_toast.call_args.args[0] == "ZIP file created"


def test_on_zip_success_is_never_silent_without_a_toast_surface():
    parent = MagicMock(spec=[])  # no status_controller, no _show_toast
    controller = ZipExportController(parent)
    controller.progress_dialog = MagicMock()
    with patch("core.controllers.images.viewer.exports.ZipExportController.QMessageBox") as box:
        controller._on_zip_success()
    box.information.assert_called_once()


def test_on_zip_error_rejects_dialog(controller):
    controller.progress_dialog = MagicMock()
    controller.progress_dialog.isVisible.return_value = True
    controller._show_error = MagicMock()
    controller._on_zip_error("fail")
    controller.progress_dialog.reject.assert_called_once()
    controller._show_error.assert_called_once()


def test_on_zip_cancelled_neither_kills_nor_waits_on_the_thread(controller):
    """Cancel is cooperative: the worker stops between images and removes its
    own staging folder. terminate() cut that cleanup short; wait() froze the
    window while it ran."""
    thread = MagicMock()
    thread.isRunning.return_value = True
    controller.zip_thread = thread
    controller.progress_dialog = MagicMock()
    controller.progress_dialog.isVisible.return_value = True

    with patch(
        "core.controllers.images.viewer.exports.ZipExportController.release_when_finished"
    ) as release:
        controller._on_zip_cancelled()

    thread.terminate.assert_not_called()
    thread.wait.assert_not_called()
    release.assert_called_once_with(thread)
    controller.progress_dialog.reject.assert_called_once()
    controller.parent.status_controller.show_toast.assert_called_once()


def test_on_progress_updated_forwards(controller):
    controller.progress_dialog = MagicMock()
    controller._on_progress_updated(5, 10, "Copying a.jpg")
    controller.progress_dialog.update_progress.assert_called_once_with(5, 10, "Copying a.jpg")


# ---------------------------------------------------------------------------
# export_zip flow — dialog cancelled
# ---------------------------------------------------------------------------

def test_export_zip_dialog_cancelled_returns_false(controller):
    with patch(
        "core.controllers.images.viewer.exports.ZipExportController.ZipExportDialog"
    ) as MockDialog:
        MockDialog.return_value.exec.return_value = QDialog.Rejected
        assert controller.export_zip([]) is False


def test_export_zip_file_dialog_cancelled_returns_false(controller):
    with patch(
        "core.controllers.images.viewer.exports.ZipExportController.ZipExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.ZipExportController.QFileDialog"
    ) as MockFile:
        MockDialog.return_value.exec.return_value = QDialog.Accepted
        MockDialog.return_value.get_export_mode.return_value = "native"
        MockDialog.return_value.should_include_images_without_flagged_aois.return_value = True
        MockFile.getSaveFileName.return_value = ("", "")
        assert controller.export_zip([]) is False


def test_export_zip_no_visible_images_tells_the_user():
    parent = _parent()
    controller = ZipExportController(parent)
    images = [{"path": "a.jpg", "hidden": True}]  # all hidden

    with patch(
        "core.controllers.images.viewer.exports.ZipExportController.ZipExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.ZipExportController.QFileDialog"
    ) as MockFile:
        MockDialog.return_value.exec.return_value = QDialog.Accepted
        MockDialog.return_value.get_export_mode.return_value = "native"
        MockDialog.return_value.should_include_images_without_flagged_aois.return_value = True
        MockFile.getSaveFileName.return_value = ("/out.zip", "*.zip")

        with patch(
            "core.controllers.images.viewer.exports.ZipExportController.QMessageBox"
        ) as box:
            result = controller.export_zip(images)

    assert result is False
    box.warning.assert_called_once()


def test_export_zip_filters_by_flagged_when_checkbox_unchecked():
    parent = _parent()
    parent._show_toast = MagicMock()
    parent.aoi_controller.flagged_aois = {0: {0}}  # only image 0 has a flagged AOI
    controller = ZipExportController(parent)

    images = [
        {"path": "a.jpg", "hidden": False, "areas_of_interest": [{"id": 1}]},
        {"path": "b.jpg", "hidden": False, "areas_of_interest": [{"id": 2}]},
    ]

    with patch(
        "core.controllers.images.viewer.exports.ZipExportController.ZipExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.ZipExportController.QFileDialog"
    ) as MockFile, patch(
        "core.controllers.images.viewer.exports.ZipExportController.ExportProgressDialog"
    ) as MockProgressDialog, patch(
        "core.controllers.images.viewer.exports.ZipExportController.ZipExportThread"
    ):
        MockDialog.return_value.exec.return_value = QDialog.Accepted
        MockDialog.return_value.get_export_mode.return_value = "native"
        MockDialog.return_value.should_include_images_without_flagged_aois.return_value = False
        MockFile.getSaveFileName.return_value = ("/out.zip", "*.zip")
        MockProgressDialog.return_value.exec.return_value = QDialog.Accepted

        result = controller.export_zip(images)

    assert result is True


# ---------------------------------------------------------------------------
# Native export path logic
# ---------------------------------------------------------------------------

def test_export_native_prepare_builds_context():
    controller = ZipExportController(_parent())
    with tempfile.TemporaryDirectory() as staging:
        images = [{"path": "/tmp/some.jpg"}]
        controller._export_native_prepare(images, staging)
        ctx = controller._native_ctx
        assert ctx["staging_root"] == staging
        assert os.path.exists(ctx["images_root"])
        assert os.path.exists(ctx["results_root"])


def test_export_native_copy_one_skips_missing_file():
    controller = ZipExportController(_parent())
    with tempfile.TemporaryDirectory() as staging:
        controller._native_ctx = {
            "images_root": os.path.join(staging, "images"),
            "input_dir": staging,
        }
        os.makedirs(controller._native_ctx["images_root"], exist_ok=True)
        # Path doesn't exist
        controller._export_native_copy_one({"path": "/nonexistent.jpg"}, staging)
        # No crash, no files copied
        assert not any(Path(controller._native_ctx["images_root"]).iterdir())


def test_export_native_copy_one_copies_existing_file():
    controller = ZipExportController(_parent())
    with tempfile.TemporaryDirectory() as staging:
        # Create a real source file
        src_path = os.path.join(staging, "src_image.jpg")
        Path(src_path).write_bytes(b"fake image")

        controller._native_ctx = {
            "images_root": os.path.join(staging, "images"),
            "input_dir": staging,
        }
        os.makedirs(controller._native_ctx["images_root"], exist_ok=True)

        controller._export_native_copy_one({"path": src_path}, staging)
        # File should have been copied
        expected = os.path.join(controller._native_ctx["images_root"], "src_image.jpg")
        assert os.path.exists(expected)


# ---------------------------------------------------------------------------
# _show_toast and _show_error
# ---------------------------------------------------------------------------

def test_show_toast_uses_the_viewers_status_controller():
    parent = _parent()
    controller = ZipExportController(parent)
    assert controller._show_toast("hi", 1000, "#ff0000") is True
    parent.status_controller.show_toast.assert_called_once_with("hi", 1000, color="#ff0000")


def test_show_toast_falls_back_to_a_parent_toast_method():
    parent = MagicMock(spec=["_show_toast"])
    controller = ZipExportController(parent)
    assert controller._show_toast("hi", 1000, "#ff0000") is True
    parent._show_toast.assert_called_once_with("hi", 1000, "#ff0000")


def test_show_toast_no_handler_reports_that_nothing_was_shown():
    parent = MagicMock(spec=[])
    controller = ZipExportController(parent)
    assert controller._show_toast("hi") is False  # and does not raise


# ---------------------------------------------------------------------------
# Results-only export mode (XML + masks, no images)
# ---------------------------------------------------------------------------
def test_thread_results_only_calls_the_results_stager():
    controller = MagicMock()
    images = [{"path": "a.jpg"}, {"path": "b.jpg"}]
    thread = ZipExportThread(controller, images, "results_only", "/out.zip")
    successes = []
    thread.success.connect(lambda: successes.append(True))

    with patch("core.controllers.images.viewer.exports.ZipExportController.ZipBundleService"):
        thread.run()

    assert successes == [True]
    controller._export_results_only.assert_called_once()
    assert [c.args[0] for c in controller._export_aoi_thumbnails.call_args_list] == images
    controller._export_native_prepare.assert_not_called()
    controller._export_augmented_one.assert_not_called()


def test_export_zip_results_only_hands_every_image_to_the_thread():
    """Results-only carries the whole run, hidden images included, so every
    AOI's close-up travels with the XML."""
    controller = ZipExportController(_parent())
    images = [{"path": "a.jpg", "hidden": False}, {"path": "b.jpg", "hidden": True}]

    with patch(
        "core.controllers.images.viewer.exports.ZipExportController.ZipExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.ZipExportController.QFileDialog"
    ) as MockFile, patch(
        "core.controllers.images.viewer.exports.ZipExportController.ExportProgressDialog"
    ) as MockProgressDialog, patch(
        "core.controllers.images.viewer.exports.ZipExportController.ZipExportThread"
    ) as MockThread:
        MockDialog.return_value.exec.return_value = QDialog.Accepted
        MockDialog.return_value.get_export_mode.return_value = "results_only"
        MockDialog.return_value.should_include_images_without_flagged_aois.return_value = False
        MockFile.getSaveFileName.return_value = ("/out.zip", "*.zip")
        MockProgressDialog.return_value.exec.return_value = QDialog.Accepted

        controller.export_zip(images)

    assert MockThread.call_args.args[1] == images


def test_aoi_thumbnails_decode_the_image_when_no_array_is_given(tmp_path):
    """Results-only has no decoded image to hand over, so the helper reads the
    pixels itself; images without AOIs or without a file are skipped."""
    import cv2
    import numpy as np

    controller = ZipExportController(_parent())
    src_path = str(tmp_path / "DJI_0007.tif")
    cv2.imwrite(src_path, np.zeros((200, 200, 3), dtype=np.uint8))
    staging = tmp_path / "staging"

    controller._export_aoi_thumbnails(
        {"path": src_path, "areas_of_interest": [{"center": (100, 100), "radius": 10, "number": 3}]},
        str(staging))
    controller._export_aoi_thumbnails({"path": src_path, "areas_of_interest": []}, str(staging))
    controller._export_aoi_thumbnails(
        {"path": str(tmp_path / "gone.tif"), "areas_of_interest": [{"center": (1, 1), "radius": 1}]},
        str(staging))

    assert os.listdir(staging / "aoi_thumbnails") == ["DJI_0007_AOI3.jpg"]


def _results_xml(images):
    """A minimal real results XML: (path, mask_path_attr) per image."""
    blocks = []
    for path, mask in images:
        mask_attr = ' mask_path="' + mask + '"' if mask else ''
        blocks.append('<image path="' + path + '"' + mask_attr + ' hidden="False"/>')
    return ('<data><settings input_dir="in" output_dir="out" algorithm="X">'
            '<options/></settings><images>' + "".join(blocks) + '</images></data>')


def test_export_results_only_stages_xml_and_masks(tmp_path):
    # A real results layout: XML beside two mask TIFFs, one referenced twice.
    results_dir = tmp_path / "ADIAT_Results"
    results_dir.mkdir()
    (results_dir / "a_mask.tif").write_text("mask-a")
    (results_dir / "b_mask.tif").write_text("mask-b")
    xml_path = results_dir / "ADIAT_Data.xml"
    xml_path.write_text(_results_xml([
        ("C:/orig/1.jpg", "a_mask.tif"),
        ("C:/orig/2.jpg", "a_mask.tif"),      # duplicate reference
        ("C:/orig/3.jpg", "b_mask.tif"),
        ("C:/orig/4.jpg", "gone_mask.tif"),   # missing on disk
        ("C:/orig/5.jpg", ""),
    ]))

    parent = _parent()
    parent.xml_path = str(xml_path)
    parent.xml_service = None
    controller = ZipExportController(parent)

    staging = tmp_path / "staging"
    staging.mkdir()
    controller._export_results_only(str(staging))

    staged = staging / "ADIAT_Results"
    assert (staged / "a_mask.tif").read_text() == "mask-a"
    assert (staged / "b_mask.tif").read_text() == "mask-b"
    assert not (staged / "gone_mask.tif").exists()
    # In-tree references keep their relative names in the staged XML; the
    # missing mask is disclosed instead of silently dropped.
    from core.services.XmlService import XmlService
    staged_imgs = XmlService(str(staged / "ADIAT_Data.xml")).get_images()
    masks = [img['xml'].get('mask_path') for img in staged_imgs]
    assert masks[:3] == ["a_mask.tif", "a_mask.tif", "b_mask.tif"]
    missing_note = (staged / "MISSING_MASKS.txt").read_text()
    assert "gone_mask.tif" in missing_note
    # Nothing else travels: no images/ tree, original XML untouched.
    assert not (staging / "images").exists()
    assert 'mask_path="a_mask.tif"' in xml_path.read_text()


def test_export_results_only_without_xml_raises(tmp_path):
    parent = _parent()
    parent.xml_path = str(tmp_path / "missing.xml")
    controller = ZipExportController(parent)

    with pytest.raises(FileNotFoundError):
        controller._export_results_only(str(tmp_path))


# ---------------------------------------------------------------------------
# PR #149 review regression (B5): external masks must travel INSIDE the
# archive and never write outside staging.
# ---------------------------------------------------------------------------

def _tree_files(root):
    out = []
    for base, _dirs, files in os.walk(root):
        for name in files:
            out.append(os.path.join(base, name))
    return out


def test_b5_external_masks_travel_inside_the_archive(tmp_path):
    """An XML relinked to masks OUTSIDE its results folder (path recovery
    legitimately persists such absolute paths) must still produce a complete,
    self-contained bundle: masks staged under the archive, references
    rewritten, and nothing written outside the staging tree."""
    import zipfile

    source = tmp_path / "source"
    results_dir = source / "review" / "ADIAT_Results"
    results_dir.mkdir(parents=True)
    shared = source / "shared_masks"
    shared.mkdir()
    (shared / "a.tif").write_text("external-a")
    other = source / "other_masks"
    other.mkdir()
    (other / "a.tif").write_text("external-a2")     # same basename, elsewhere
    (results_dir / "local.tif").write_text("local")

    xml_path = results_dir / "ADIAT_Data.xml"
    xml_path.write_text(_results_xml([
        ("C:/orig/1.jpg", str(shared / "a.tif").replace("\\", "/")),
        ("C:/orig/2.jpg", str(other / "a.tif").replace("\\", "/")),
        ("C:/orig/3.jpg", "local.tif"),
    ]))
    original_xml_text = xml_path.read_text()

    parent = _parent()
    parent.xml_path = str(xml_path)
    controller = ZipExportController(parent)

    staging = tmp_path / "staging"
    staging.mkdir()
    before_outside = set(_tree_files(source))
    controller._export_results_only(str(staging))

    # Nothing was written outside the staging tree, and the original XML
    # is byte-identical.
    assert set(_tree_files(source)) == before_outside
    assert xml_path.read_text() == original_xml_text

    # Zip the staging tree, extract elsewhere, and resolve every staged
    # mask reference against the extracted XML's location.
    zip_path = tmp_path / "bundle.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for f in _tree_files(staging):
            zf.write(f, os.path.relpath(f, staging))
    extract = tmp_path / "extracted"
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(extract)

    from core.services.XmlService import XmlService
    staged_xml = extract / "ADIAT_Results" / "ADIAT_Data.xml"
    contents = set()
    for img in XmlService(str(staged_xml)).get_images():
        mask = img.get('mask_path', '')
        assert mask, "every reference survived"
        assert os.path.exists(mask), f"unresolvable staged mask: {mask}"
        resolved = os.path.realpath(mask)
        assert resolved.startswith(
            os.path.realpath(str(extract)) + os.sep), "mask escaped the bundle"
        with open(mask, encoding="utf-8") as fh:
            contents.add(fh.read())
    # Both same-basename externals AND the local mask arrived intact.
    assert contents == {"external-a", "external-a2", "local"}
    assert not (extract / "ADIAT_Results" / "MISSING_MASKS.txt").exists()


def test_b5_other_drive_mask_is_contained(tmp_path, monkeypatch):
    """A mask on another Windows drive (relpath raises ValueError) lands under
    external_masks/ instead of escaping the staging tree."""
    results_dir = tmp_path / "ADIAT_Results"
    results_dir.mkdir()
    mask = tmp_path / "z_drive_mask.tif"
    mask.write_text("z-drive")
    xml_path = results_dir / "ADIAT_Data.xml"
    xml_path.write_text(_results_xml([
        ("C:/orig/1.jpg", str(mask).replace("\\", "/"))]))

    real_relpath = os.path.relpath

    def cross_drive_relpath(path, start=os.curdir):
        if os.path.normcase(str(mask)) in os.path.normcase(str(path)):
            raise ValueError("path is on mount 'Z:', start on mount 'C:'")
        return real_relpath(path, start)

    parent = _parent()
    parent.xml_path = str(xml_path)
    controller = ZipExportController(parent)
    staging = tmp_path / "staging"
    staging.mkdir()
    monkeypatch.setattr(
        "core.controllers.images.viewer.exports.ZipExportController.os.path.relpath",
        cross_drive_relpath)
    controller._export_results_only(str(staging))

    staged = staging / "ADIAT_Results"
    assert (staged / "external_masks" / "z_drive_mask.tif").read_text() == "z-drive"
    from core.services.XmlService import XmlService
    imgs = XmlService(str(staged / "ADIAT_Data.xml")).get_images()
    assert imgs[0]['xml'].get('mask_path') == "external_masks/z_drive_mask.tif"


# ---------------------------------------------------------------------------
# Augmented export: AOI circle colour and thickness
# ---------------------------------------------------------------------------

def test_export_zip_snapshots_circle_thickness_before_starting_the_thread():
    """The render thread must not read QSettings, so export_zip captures the
    preference on the GUI thread."""
    parent = _parent()
    parent.settings_service.get_setting.side_effect = (
        lambda key, default=None: '8' if key == 'AOICircleThickness' else default)
    controller = ZipExportController(parent)
    images = [{"path": "a.jpg", "hidden": False, "areas_of_interest": []}]

    with patch(
        "core.controllers.images.viewer.exports.ZipExportController.ZipExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.ZipExportController.QFileDialog"
    ) as MockFile, patch(
        "core.controllers.images.viewer.exports.ZipExportController.ExportProgressDialog"
    ) as MockProgressDialog, patch(
        "core.controllers.images.viewer.exports.ZipExportController.ZipExportThread"
    ):
        MockDialog.return_value.exec.return_value = QDialog.Accepted
        MockDialog.return_value.get_export_mode.return_value = "augmented"
        MockDialog.return_value.should_include_images_without_flagged_aois.return_value = True
        MockFile.getSaveFileName.return_value = ("/out.zip", "*.zip")
        MockProgressDialog.return_value.exec.return_value = QDialog.Accepted

        controller.export_zip(images)

    assert controller._aoi_circle_thickness == 8


def test_augmented_export_draws_circles_in_the_identifier_colour_and_weight():
    """The exported JPEG must carry the operator's colour (red, not blue) at
    the chosen weight."""
    import cv2
    import numpy as np

    controller = ZipExportController(_parent())  # identifier_color is red
    controller._aoi_circle_thickness = 8
    aoi = {"center": (50, 50), "radius": 20}

    with tempfile.TemporaryDirectory() as tmp_dir:
        src_path = os.path.join(tmp_dir, "src.tif")  # lossless, and piexif-readable
        cv2.imwrite(src_path, np.zeros((100, 100, 3), dtype=np.uint8))
        staging = os.path.join(tmp_dir, "staging")

        with patch("core.controllers.images.viewer.exports.ZipExportController.MetaDataHelper"):
            controller._export_augmented_one({"path": src_path, "areas_of_interest": [aoi]}, staging)

        exported = cv2.imread(os.path.join(staging, "images", "src.jpg"))  # BGR

    # 23 px above centre: inside the 8 px band, clear of its JPEG-softened edges.
    blue, green, red = (int(c) for c in exported[27, 50])
    assert red > 200
    assert blue < 60 and green < 60
    # 25 px above centre: outside a default 2 px circle, inside the heavy one.
    assert int(exported[25, 50][2]) > 200


def test_augmented_export_writes_a_named_close_up_per_aoi():
    """Each AOI gets a loose JPEG in aoi_thumbnails/, named by its run-wide
    number (the #N the viewer shows), or its position when it has none."""
    import cv2
    import numpy as np

    controller = ZipExportController(_parent())
    aois = [{"center": (50, 50), "radius": 10, "number": 42}, {"center": (150, 150), "radius": 10}]

    with tempfile.TemporaryDirectory() as tmp_dir:
        src_path = os.path.join(tmp_dir, "DJI_0001.tif")
        cv2.imwrite(src_path, np.zeros((200, 200, 3), dtype=np.uint8))
        staging = os.path.join(tmp_dir, "staging")

        with patch("core.controllers.images.viewer.exports.ZipExportController.MetaDataHelper"):
            controller._export_augmented_one({"path": src_path, "areas_of_interest": aois}, staging)

        written = sorted(os.listdir(os.path.join(staging, "aoi_thumbnails")))

    assert written == ["DJI_0001_AOI2.jpg", "DJI_0001_AOI42.jpg"]


# ---------------------------------------------------------------------------
# Native / augmented bundles: end to end through the worker
# ---------------------------------------------------------------------------

def _native_dataset(tmp_path, input_dir_in_xml=None, image_dir=None):
    """A real results folder and three source images; returns (parent, images).

    Args:
        tmp_path: pytest temp dir.
        input_dir_in_xml: The input folder the XML records (defaults to where
            the images are).
        image_dir: Where the images actually are (defaults to ``flight/``).
    """
    import zipfile  # noqa: F401  (imported for the callers' convenience)
    from core.services.XmlService import XmlService

    image_dir = image_dir or (tmp_path / "flight")
    image_dir.mkdir(parents=True, exist_ok=True)
    results_dir = tmp_path / "out" / "ADIAT_Results"
    results_dir.mkdir(parents=True)

    names = ["DJI_0001.JPG", "DJI_0002.JPG", "DJI_0003.JPG"]
    blocks = []
    for name in names:
        (image_dir / name).write_bytes(b"jpeg-" + name.encode())
        (results_dir / f"{name}_mask.tif").write_text("mask-" + name)
        blocks.append(
            f'<image path="{image_dir / name}" mask_path="{name}_mask.tif" hidden="False">'
            f'<areas_of_interest center="(10, 10)" radius="5" area="20" number="{len(blocks) + 1}"/>'
            f'</image>')
    recorded_input = input_dir_in_xml if input_dir_in_xml is not None else str(image_dir)
    xml_path = results_dir / "ADIAT_Data.xml"
    xml_path.write_text(
        f'<data><settings input_dir="{recorded_input}" output_dir="{tmp_path / "out"}" '
        f'algorithm="X"><options/></settings><images>{"".join(blocks)}</images></data>')

    parent = _parent()
    parent.xml_path = str(xml_path)
    parent.xml_service = XmlService(str(xml_path))
    parent.app_version = "9.9.9 Test"
    parent.altitude_controller.get_effective_altitude.return_value = 250.0
    parent.use_terrain_elevation = True
    return parent, parent.xml_service.get_images()


def _run_bundle(parent, images, export_mode, out_zip):
    """Run the real export worker synchronously; returns (outcome, archive names)."""
    import zipfile

    controller = ZipExportController(parent)
    controller._export_ctx = controller._snapshot_export_context(export_mode)
    thread = ZipExportThread(controller, images, export_mode, str(out_zip))
    outcome = []
    thread.success.connect(lambda: outcome.append("success"))
    thread.errorOccurred.connect(lambda message: outcome.append(f"error: {message}"))
    thread.canceled.connect(lambda: outcome.append("canceled"))
    thread.run()
    names = []
    if os.path.exists(out_zip):
        with zipfile.ZipFile(out_zip) as archive:
            names = sorted(archive.namelist())
    return outcome, names


def _bundle_xml_paths(out_zip, tmp_path):
    """The image paths the bundle's XML records, after unpacking it."""
    import zipfile
    from core.services.XmlService import XmlService

    unpacked = tmp_path / "unpacked"
    with zipfile.ZipFile(out_zip) as archive:
        archive.extractall(unpacked)
    service = XmlService(str(unpacked / "ADIAT_Results" / "ADIAT_Data.xml"))
    return [image_xml.get('path') for image_xml in service.xml.getroot().find('images')], unpacked


def test_native_export_leaves_the_viewers_live_xml_untouched(tmp_path):
    """#1: the bundle's XML is a copy. Rewriting the live tree made the next
    save write ../images/... paths over the original results file."""
    parent, images = _native_dataset(tmp_path)
    live_before = [image['xml'].get('path') for image in images]

    outcome, names = _run_bundle(parent, images, "native", tmp_path / "bundle.zip")

    assert outcome == ["success"]
    assert [image['xml'].get('path') for image in images] == live_before
    assert all(os.path.isabs(path) for path in live_before)
    # ... while the bundle's own copy is portable.
    bundled, _ = _bundle_xml_paths(tmp_path / "bundle.zip", tmp_path)
    assert bundled == ["../images/DJI_0001.JPG", "../images/DJI_0002.JPG", "../images/DJI_0003.JPG"]
    # A save after the export writes the original paths, not the bundle's.
    parent.xml_service.save_xml_file(parent.xml_path)
    assert "../images/" not in open(parent.xml_path, encoding="utf-8").read()


def test_native_export_keeps_relinked_images_inside_the_bundle(tmp_path):
    """#2: images relinked away from the recorded input folder used to be
    copied outside the staging tree, shipping an XML-only bundle."""
    relinked = tmp_path / "archive" / "2026" / "flight"
    parent, images = _native_dataset(
        tmp_path, input_dir_in_xml=str(tmp_path / "original" / "gone"), image_dir=relinked)

    outcome, names = _run_bundle(parent, images, "native", tmp_path / "bundle.zip")

    assert outcome == ["success"]
    assert [name for name in names if name.startswith("images/")] == [
        "images/DJI_0001.JPG", "images/DJI_0002.JPG", "images/DJI_0003.JPG"]
    assert not any(".." in name for name in names)
    # The recipient's viewer resolves every image the XML lists.
    bundled, unpacked = _bundle_xml_paths(tmp_path / "bundle.zip", tmp_path)
    for path in bundled:
        assert os.path.exists(os.path.normpath(os.path.join(unpacked, "ADIAT_Results", path)))


def test_native_export_xml_lists_exactly_the_bundled_images(tmp_path):
    """#3: with the flagged-AOI filter on, the XML used to list every image
    while only the flagged ones were copied."""
    parent, images = _native_dataset(tmp_path)

    outcome, names = _run_bundle(parent, [images[1]], "native", tmp_path / "bundle.zip")

    assert outcome == ["success"]
    assert [name for name in names if name.startswith("images/")] == ["images/DJI_0002.JPG"]
    bundled, _ = _bundle_xml_paths(tmp_path / "bundle.zip", tmp_path)
    assert bundled == ["../images/DJI_0002.JPG"]
    # Only that image's mask travels, and the live results still list all three.
    assert [name for name in names if name.endswith("_mask.tif")] == [
        "ADIAT_Results/DJI_0002.JPG_mask.tif"]
    assert len(parent.xml_service.xml.getroot().find('images')) == 3


def test_native_export_discloses_images_missing_on_disk(tmp_path):
    parent, images = _native_dataset(tmp_path)
    os.remove(images[2]['path'])

    outcome, names = _run_bundle(parent, images, "native", tmp_path / "bundle.zip")

    assert outcome == ["success"]
    assert "ADIAT_Results/MISSING_IMAGES.txt" in names
    assert "images/DJI_0003.JPG" not in names


def test_bundle_records_the_adiat_version_and_altitude_override(tmp_path):
    """#4: the manual altitude override is stored in no results file, so the
    bundle states it (and the version) for whoever has to reproduce positions."""
    import zipfile

    parent, images = _native_dataset(tmp_path)

    for mode in ("native", "results_only"):
        out_zip = tmp_path / f"{mode}.zip"
        outcome, names = _run_bundle(parent, images, mode, out_zip)
        assert outcome == ["success"]
        assert "ADIAT_Export_Info.txt" in names
        with zipfile.ZipFile(out_zip) as archive:
            info = archive.read("ADIAT_Export_Info.txt").decode("utf-8")
        assert "Generated by ADIAT 9.9.9 Test" in info
        assert "Manual AGL altitude override: 250.0 ft (76.2 m)" in info
        assert "Terrain elevation data: used" in info


def test_bundle_states_a_cancelled_run_up_front(tmp_path):
    """A bundle of partial results must not pass for a complete search: the
    info file says so beside the version, ahead of the settings block."""
    import zipfile

    parent, images = _native_dataset(tmp_path)
    parent.xml_service.set_run_status(cancelled=True, images_total=3, images_failed=0)

    outcome, _ = _run_bundle(parent, images, "native", tmp_path / "bundle.zip")

    assert outcome == ["success"]
    with zipfile.ZipFile(tmp_path / "bundle.zip") as archive:
        info = archive.read("ADIAT_Export_Info.txt").decode("utf-8")
    status = "Analysis run: CANCELLED - PARTIAL RESULTS. Not all 3 images were analyzed"
    assert status in info
    assert info.index(status) < info.index("Settings in effect")


def test_bundle_of_older_results_says_the_status_was_not_recorded(tmp_path):
    import zipfile

    parent, images = _native_dataset(tmp_path)  # written without a run status

    outcome, _ = _run_bundle(parent, images, "results_only", tmp_path / "bundle.zip")

    assert outcome == ["success"]
    with zipfile.ZipFile(tmp_path / "bundle.zip") as archive:
        info = archive.read("ADIAT_Export_Info.txt").decode("utf-8")
    assert "Analysis run status: not recorded" in info


def test_bundle_states_when_no_altitude_override_was_set(tmp_path):
    import zipfile

    parent, images = _native_dataset(tmp_path)
    parent.altitude_controller.get_effective_altitude.return_value = None
    del parent.custom_agl_altitude_ft

    outcome, _ = _run_bundle(parent, images, "native", tmp_path / "bundle.zip")

    assert outcome == ["success"]
    with zipfile.ZipFile(tmp_path / "bundle.zip") as archive:
        info = archive.read("ADIAT_Export_Info.txt").decode("utf-8")
    assert "Manual AGL altitude override: none" in info


def test_cancelled_bundle_writes_no_archive_and_removes_its_staging(tmp_path):
    parent, images = _native_dataset(tmp_path)
    controller = ZipExportController(parent)
    controller._export_ctx = controller._snapshot_export_context("native")
    out_zip = tmp_path / "bundle.zip"
    thread = ZipExportThread(controller, images, "native", str(out_zip))
    outcome = []
    thread.canceled.connect(lambda: outcome.append("canceled"))
    thread.success.connect(lambda: outcome.append("success"))

    original_copy = controller._export_native_copy_one

    def copy_then_cancel(img, staging_root):
        original_copy(img, staging_root)
        thread.cancel()                      # arrives while the export is running
    controller._export_native_copy_one = copy_then_cancel

    with patch(
        "core.controllers.images.viewer.exports.ZipExportController.tempfile.mkdtemp",
        return_value=str(tmp_path / "staging")
    ):
        os.makedirs(tmp_path / "staging")
        thread.run()

    assert outcome == ["canceled"]
    assert not out_zip.exists()
    assert not (tmp_path / "staging").exists()


def test_augmented_export_keeps_relinked_images_inside_the_bundle(tmp_path):
    """#2 for the augmented mode: same relative-path escape, same fix."""
    import cv2
    import numpy as np

    relinked = tmp_path / "elsewhere"
    relinked.mkdir()
    for name in ("a.tif", "a.tiff"):         # both render to a.jpg
        cv2.imwrite(str(relinked / name), np.zeros((40, 40, 3), dtype=np.uint8))
    parent = _parent()
    controller = ZipExportController(parent)
    controller._export_ctx = {'input_dir': str(tmp_path / "recorded" / "gone"),
                              'show_aois': False, 'show_pois': False,
                              'identifier_color': (255, 0, 0)}
    images = [{"path": str(relinked / "a.tif"), "areas_of_interest": []},
              {"path": str(relinked / "a.tiff"), "areas_of_interest": []}]
    staging = tmp_path / "staging"

    controller._export_augmented_prepare(images)
    with patch("core.controllers.images.viewer.exports.ZipExportController.MetaDataHelper"):
        for image in images:
            controller._export_augmented_one(image, str(staging))

    written = sorted(os.listdir(staging / "images"))
    assert len(written) == 2                 # neither overwrote the other
    assert "a.jpg" in written
    assert sorted(os.listdir(tmp_path)) == ["elsewhere", "staging"]   # nothing escaped


def test_progress_text_is_translation_ready():
    """Worker progress goes through tr(); it used to be hard-coded English."""
    controller = MagicMock()
    thread = ZipExportThread(controller, [{"path": "a.jpg"}], "native", "/out.zip")
    messages = []
    thread.progressUpdated.connect(lambda current, total, message: messages.append(message))

    with patch.object(ZipExportThread, "tr", side_effect=lambda text: f"<{text}>"), \
            patch("core.controllers.images.viewer.exports.ZipExportController.ZipBundleService"):
        thread.run()

    assert messages == ["<Copying {name}>".format(name="a.jpg"), "<Finalizing export...>"]


# ---------------------------------------------------------------------------
# The dialog's choices are remembered between exports
# ---------------------------------------------------------------------------

def test_export_zip_starts_from_and_remembers_the_last_choices(controller):
    options_service = MagicMock()
    options_service.load_zip_options.return_value = {'export_mode': 'augmented'}
    controller._export_options_service = options_service
    with patch(
        "core.controllers.images.viewer.exports.ZipExportController.ZipExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.ZipExportController.QFileDialog"
    ) as MockFile:
        dialog = MockDialog.return_value
        dialog.exec.return_value = QDialog.Accepted
        dialog.get_export_mode.return_value = "native"
        dialog.get_options.return_value = {'export_mode': 'native'}
        MockFile.getSaveFileName.return_value = ("", "")
        controller.export_zip([])

    dialog.set_options.assert_called_once_with({'export_mode': 'augmented'})
    options_service.save_zip_options.assert_called_once_with({'export_mode': 'native'})


def test_export_zip_cancelled_dialog_remembers_nothing(controller):
    options_service = MagicMock()
    options_service.load_zip_options.return_value = {}
    controller._export_options_service = options_service
    with patch(
        "core.controllers.images.viewer.exports.ZipExportController.ZipExportDialog"
    ) as MockDialog:
        MockDialog.return_value.exec.return_value = QDialog.Rejected
        controller.export_zip([])

    options_service.save_zip_options.assert_not_called()


# ---------------------------------------------------------------------------
# Native export must not touch the viewer's live results document
# ---------------------------------------------------------------------------

def _native_results(tmp_path):
    """A results folder with two source images and a parent over the live XML."""
    import xml.etree.ElementTree as ET
    from core.services.XmlService import XmlService

    input_dir = tmp_path / "input"
    results_dir = tmp_path / "out" / "ADIAT_Results"
    input_dir.mkdir()
    results_dir.mkdir(parents=True)
    root = ET.Element("data")
    ET.SubElement(root, "settings", {"input_dir": str(input_dir), "thermal": "False"})
    images_xml = ET.SubElement(root, "images")
    for name in ("a.jpg", "b.jpg"):
        (input_dir / name).write_bytes(b"jpeg")
        image_xml = ET.SubElement(images_xml, "image", {"path": str(input_dir / name), "hidden": "False"})
        ET.SubElement(image_xml, "areas_of_interest",
                      {"center": "(5, 5)", "radius": "3", "area": "9", "number": "1", "flagged": "False"})
    xml_path = results_dir / "ADIAT_Data.xml"
    ET.ElementTree(root).write(xml_path)

    parent = _parent()
    parent.xml_path = str(xml_path)
    parent.xml_service = XmlService(str(xml_path))
    return parent, xml_path, input_dir


def _run_native_export(controller, images, staging):
    controller._export_native_prepare(images, staging)
    for image in images:
        controller._export_native_copy_one(image, staging)
    controller._export_native_finalize(staging)
    return os.path.join(staging, "ADIAT_Results", "ADIAT_Data.xml")


def test_native_export_leaves_the_live_results_document_untouched(tmp_path):
    """The export rewrote image paths on the viewer's own XML tree, so the
    next flag or comment saved "../images/<name>" into ADIAT_Data.xml and the
    next open could not find any source image."""
    import xml.etree.ElementTree as ET
    from core.services.XmlService import XmlService

    parent, xml_path, input_dir = _native_results(tmp_path)
    controller = ZipExportController(parent)
    live = parent.xml_service
    images = live.get_images()
    before = ET.tostring(live.xml.getroot())
    staging = tmp_path / "staging"
    staging.mkdir()

    exported_xml = _run_native_export(controller, images, str(staging))

    # Byte-for-byte the same document, same element objects.
    assert ET.tostring(live.xml.getroot()) == before
    assert images[0]["xml"].get("path") == str(input_dir / "a.jpg")

    # The bundle still carries the portable, relative paths.
    exported_paths = [el.get("path") for el in ET.parse(exported_xml).getroot().find("images")]
    assert exported_paths == ["../images/a.jpg", "../images/b.jpg"]
    assert (staging / "images" / "a.jpg").exists()

    # The regression: an ordinary save after the export keeps the real paths on disk.
    live.save_xml_file(str(xml_path))
    assert [image["path"] for image in XmlService(str(xml_path)).get_images()] == [
        str(input_dir / "a.jpg"), str(input_dir / "b.jpg")]


def test_native_export_twice_in_a_session_gives_the_same_paths(tmp_path):
    """With the live tree rewritten, a second export resolved its already
    relative paths against the wrong folder."""
    import xml.etree.ElementTree as ET

    parent, _xml_path, _input_dir = _native_results(tmp_path)
    controller = ZipExportController(parent)
    images = parent.xml_service.get_images()
    exported = []
    for run in ("one", "two"):
        staging = tmp_path / run
        staging.mkdir()
        xml = _run_native_export(controller, images, str(staging))
        exported.append([el.get("path") for el in ET.parse(xml).getroot().find("images")])

    assert exported[0] == exported[1] == ["../images/a.jpg", "../images/b.jpg"]


def test_native_export_carries_the_review_as_the_viewer_shows_it(tmp_path):
    """The copy is taken from the live document, not re-read from disk: a
    flag a failed save has not written yet still travels in the bundle."""
    import xml.etree.ElementTree as ET

    parent, _xml_path, _input_dir = _native_results(tmp_path)
    controller = ZipExportController(parent)
    images = parent.xml_service.get_images()
    images[1]["areas_of_interest"][0]["xml"].set("flagged", "True")   # not saved to disk
    staging = tmp_path / "staging"
    staging.mkdir()

    exported_xml = _run_native_export(controller, images, str(staging))

    flags = [el.find("areas_of_interest").get("flagged")
             for el in ET.parse(exported_xml).getroot().find("images")]
    assert flags == ["False", "True"]


def test_export_zip_copies_the_document_before_the_worker_starts(tmp_path):
    """The copy is made on the calling (GUI) thread, so the export thread
    never reads the document the viewer keeps saving."""
    parent, _xml_path, _input_dir = _native_results(tmp_path)
    parent._show_toast = MagicMock()
    controller = ZipExportController(parent)
    controller._export_options_service = MagicMock()  # keep off real QSettings
    controller._export_options_service.load_zip_options.return_value = {}
    images = parent.xml_service.get_images()
    seen = {}

    def thread_factory(ctrl, imgs, mode, output):
        staged = ctrl._export_ctx.get("staged_xml") or (None, {})
        seen["snapshot"] = staged[0]
        return MagicMock()

    with patch(
        "core.controllers.images.viewer.exports.ZipExportController.ZipExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.ZipExportController.QFileDialog"
    ) as MockFile, patch(
        "core.controllers.images.viewer.exports.ZipExportController.ExportProgressDialog"
    ) as MockProgressDialog, patch(
        "core.controllers.images.viewer.exports.ZipExportController.ZipExportThread",
        side_effect=thread_factory,
    ):
        MockDialog.return_value.exec.return_value = QDialog.Accepted
        MockDialog.return_value.get_export_mode.return_value = "native"
        MockDialog.return_value.should_include_images_without_flagged_aois.return_value = True
        MockFile.getSaveFileName.return_value = (str(tmp_path / "out.zip"), "*.zip")
        MockProgressDialog.return_value.exec.return_value = QDialog.Accepted

        assert controller.export_zip(images) is True

    assert seen["snapshot"] is not None
    assert seen["snapshot"] is not parent.xml_service
    assert seen["snapshot"].xml is not parent.xml_service.xml


# ---------------------------------------------------------------------------
# Wingtra geotags travel with the bundle
# ---------------------------------------------------------------------------

def _native_layout(tmp_path):
    """Input imagery with its geotags CSV, and a results XML linked to it."""
    from core.services.XmlService import XmlService

    input_dir = tmp_path / "input"
    (input_dir / "flight1").mkdir(parents=True)
    image = input_dir / "flight1" / "DSC00001.JPG"
    image.write_bytes(b"jpeg")
    csv_path = input_dir / "flight1" / "geotags.csv"
    csv_path.write_text("# image name,...\n")
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    xml_path = results_dir / "ADIAT_Data.xml"
    xml_path.write_text(
        f'<data><settings input_dir="{input_dir}" output_dir="{results_dir}" algorithm="X">'
        f'<options/></settings><images><image path="{image}" hidden="False"/></images></data>')
    service = XmlService(str(xml_path))
    service.set_wingtra_geotags([str(csv_path)], "loaded")
    service.save_xml_file(str(xml_path))
    return image, csv_path, xml_path, service


def test_native_export_bundles_the_geotags_beside_the_images(tmp_path):
    """The link used to name the operator's absolute path, so the recipient
    lost the geotags and with them every footprint and AGL."""
    from core.services.XmlService import XmlService

    image, csv_path, xml_path, live = _native_layout(tmp_path)
    parent = _parent()
    parent.xml_path = str(xml_path)
    parent.xml_service = live
    controller = ZipExportController(parent)
    staging = tmp_path / "staging"
    staging.mkdir()

    images = [{'path': str(image)}]
    controller._export_native_prepare(images, str(staging))
    controller._export_native_copy_one(images[0], str(staging))
    controller._export_native_finalize(str(staging))

    bundled = staging / "images" / "flight1" / "geotags.csv"
    assert bundled.exists()
    staged = XmlService(str(staging / "ADIAT_Results" / "ADIAT_Data.xml"))
    link = staged.get_wingtra_geotags()
    assert link['status'] == 'loaded'
    assert link['csv_paths'] == [str(bundled)]
    assert 'path="../images/flight1/geotags.csv"' in (staging / "ADIAT_Results" / "ADIAT_Data.xml").read_text()


def test_native_export_leaves_the_live_xml_alone(tmp_path):
    """The staging rewrite used to mutate the viewer's own XmlService, so
    the next save pointed the real results at the deleted staging folder."""
    image, csv_path, xml_path, live = _native_layout(tmp_path)
    parent = _parent()
    parent.xml_path = str(xml_path)
    parent.xml_service = live
    controller = ZipExportController(parent)
    staging = tmp_path / "staging"
    staging.mkdir()

    images = [{'path': str(image)}]
    controller._export_native_prepare(images, str(staging))
    controller._export_native_finalize(str(staging))

    assert live.get_images()[0]['path'] == str(image)
    assert live.get_wingtra_geotags()['csv_paths'] == [str(csv_path)]
    assert 'staging' not in xml_path.read_text()


def test_results_only_export_bundles_the_geotags(tmp_path):
    from core.services.XmlService import XmlService

    image, csv_path, xml_path, live = _native_layout(tmp_path)
    parent = _parent()
    parent.xml_path = str(xml_path)
    controller = ZipExportController(parent)
    staging = tmp_path / "staging"
    staging.mkdir()

    controller._export_results_only(str(staging))

    bundled = staging / "ADIAT_Results" / "geotags" / "geotags.csv"
    assert bundled.exists()
    link = XmlService(str(staging / "ADIAT_Results" / "ADIAT_Data.xml")).get_wingtra_geotags()
    assert link['csv_paths'] == [str(bundled)]
    # The original is untouched.
    assert XmlService(str(xml_path)).get_wingtra_geotags()['csv_paths'] == [str(csv_path)]


def test_a_missing_geotags_csv_keeps_its_original_link(tmp_path):
    image, csv_path, xml_path, live = _native_layout(tmp_path)
    csv_path.unlink()
    parent = _parent()
    parent.xml_path = str(xml_path)
    controller = ZipExportController(parent)
    staging = tmp_path / "staging"
    staging.mkdir()

    controller._export_results_only(str(staging))

    from core.services.XmlService import XmlService
    link = XmlService(str(staging / "ADIAT_Results" / "ADIAT_Data.xml")).get_wingtra_geotags()
    assert link['csv_paths'] == [str(csv_path)]
    assert not (staging / "ADIAT_Results" / "geotags").exists()


def test_declined_geotags_bundle_nothing(tmp_path):
    image, csv_path, xml_path, live = _native_layout(tmp_path)
    live.set_wingtra_geotags([], "declined")
    live.save_xml_file(str(xml_path))
    parent = _parent()
    parent.xml_path = str(xml_path)
    controller = ZipExportController(parent)
    staging = tmp_path / "staging"
    staging.mkdir()

    controller._export_results_only(str(staging))

    assert not (staging / "ADIAT_Results" / "geotags").exists()
