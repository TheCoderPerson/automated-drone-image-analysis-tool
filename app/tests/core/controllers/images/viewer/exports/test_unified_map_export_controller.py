"""Unit tests for UnifiedMapExportController."""

import pytest
from unittest.mock import MagicMock, patch, call
from PySide6.QtWidgets import QDialog

from core.controllers.images.viewer.exports.UnifiedMapExportController import (
    UnifiedMapExportController,
    UnifiedMapExportThread,
    CoveragePodExportThread,
)


def _parent():
    parent = MagicMock()
    parent.images = [
        {"path": "a.jpg", "hidden": False, "areas_of_interest": [{"id": 1}], "name": "A"},
        {"path": "b.jpg", "hidden": False, "areas_of_interest": [{"id": 2}], "name": "B"},
    ]
    parent.aoi_controller.flagged_aois = {0: {0}}
    parent.altitude_controller.get_effective_altitude.return_value = None
    parent.use_terrain_elevation = True
    parent.status_controller = MagicMock()
    parent.distance_unit = 'ft'
    return parent


@pytest.fixture
def controller():
    return UnifiedMapExportController(_parent())


# ---------------------------------------------------------------------------
# Thread behavior
# ---------------------------------------------------------------------------

def test_thread_cancel_sets_flag():
    thread = UnifiedMapExportThread(
        MagicMock(), MagicMock(), [], {},
        include_locations=False,
        include_images_without_flagged_aois=False,
        include_flagged_aois=False,
        include_coverage=False,
        output_path="/out.kml",
    )
    assert thread.is_cancelled() is False
    thread.cancel()
    assert thread.is_cancelled() is True


def test_thread_emits_finished_when_nothing_to_do():
    kml_service = MagicMock()
    thread = UnifiedMapExportThread(
        kml_service, MagicMock(),
        [{"path": "a.jpg", "hidden": False}],
        {},
        include_locations=False,
        include_images_without_flagged_aois=False,
        include_flagged_aois=False,
        include_coverage=False,
        output_path="/out.kml",
    )
    received = []
    thread.completed.connect(lambda: received.append(True))
    thread.run()
    assert received == [True]
    kml_service.save_kml.assert_called_once_with("/out.kml")


def test_thread_emits_error_on_exception():
    kml_service = MagicMock()
    kml_service.generate_image_locations_kml.side_effect = RuntimeError("fail")
    thread = UnifiedMapExportThread(
        kml_service, MagicMock(),
        [{"path": "a.jpg", "hidden": False}],
        {},
        include_locations=True,
        include_images_without_flagged_aois=True,
        include_flagged_aois=False,
        include_coverage=False,
        output_path="/out.kml",
    )
    errors = []
    thread.errorOccurred.connect(lambda msg: errors.append(msg))
    thread.run()
    assert len(errors) == 1
    assert "fail" in errors[0]


def test_thread_location_filter_skips_hidden_images():
    kml_service = MagicMock()
    thread = UnifiedMapExportThread(
        kml_service, MagicMock(),
        [
            {"path": "a.jpg", "hidden": True},
            {"path": "b.jpg", "hidden": False},
        ],
        {1: {0}},
        include_locations=True,
        include_images_without_flagged_aois=False,
        include_flagged_aois=False,
        include_coverage=False,
        output_path="/out.kml",
    )
    thread.run()
    # Only non-hidden image with flagged aoi should have been passed
    call_images = kml_service.generate_image_locations_kml.call_args[0][0]
    assert all(not img.get("hidden") for img in call_images)


# ---------------------------------------------------------------------------
# Controller callbacks
# ---------------------------------------------------------------------------

def test_on_progress_updated_forwards(controller):
    controller.progress_dialog = MagicMock()
    controller._on_progress_updated(1, 10, "msg")
    controller.progress_dialog.update_progress.assert_called_once_with(1, 10, "msg")


def test_on_export_finished_shows_toast(controller):
    controller.progress_dialog = MagicMock()
    controller._on_export_finished()
    controller.progress_dialog.accept.assert_called_once()
    controller.parent.status_controller.show_toast.assert_called_once()


def test_on_export_cancelled_never_terminates_or_blocks_on_the_thread(controller):
    """The worker stops at its own cancel check. terminate() could kill it
    inside a file write or a terrain read, and wait() froze the window."""
    controller.progress_dialog = MagicMock()
    controller.progress_dialog.isVisible.return_value = True
    controller.export_thread = MagicMock()
    controller.export_thread.isRunning.return_value = True

    controller._on_export_cancelled()

    controller.export_thread.terminate.assert_not_called()
    controller.export_thread.wait.assert_not_called()
    controller.progress_dialog.reject.assert_called_once()
    controller.parent.status_controller.show_toast.assert_called_once()
    assert controller._kml_export_outcome == 'cancelled'


def test_on_export_error_shows_critical(controller):
    controller.progress_dialog = MagicMock()
    controller.progress_dialog.isVisible.return_value = True
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.QMessageBox"
    ) as MockQMB:
        controller._on_export_error("boom")

    MockQMB.critical.assert_called_once()


# ---------------------------------------------------------------------------
# show_export_dialog flow: selection validation
# ---------------------------------------------------------------------------

def test_show_export_dialog_cancelled_by_user(controller):
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.MapExportDialog"
    ) as MockDialog:
        MockDialog.return_value.exec.return_value = QDialog.Rejected
        controller.show_export_dialog()


def test_show_export_dialog_no_data_selected_warns(controller):
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.MapExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.QMessageBox"
    ) as MockQMB:
        d = MockDialog.return_value
        d.exec.return_value = QDialog.Accepted
        d.get_export_type.return_value = "kml"
        d.should_include_locations.return_value = False
        d.should_include_images_without_flagged_aois.return_value = False
        d.should_include_flagged_aois.return_value = False
        d.should_include_coverage.return_value = False
        d.should_include_pod.return_value = False
        d.should_show_pod_on_map.return_value = False
        d.should_include_images.return_value = False

        controller.show_export_dialog()

    MockQMB.warning.assert_called_once()


def test_show_export_dialog_kml_export_calls_kml_method(controller):
    controller._export_to_kml = MagicMock()
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.MapExportDialog"
    ) as MockDialog:
        d = MockDialog.return_value
        d.exec.return_value = QDialog.Accepted
        d.get_export_type.return_value = "kml"
        d.should_include_locations.return_value = True
        d.should_include_images_without_flagged_aois.return_value = False
        d.should_include_flagged_aois.return_value = False
        d.should_include_coverage.return_value = False
        d.should_include_pod.return_value = False
        d.should_show_pod_on_map.return_value = False

        controller.show_export_dialog()

    controller._export_to_kml.assert_called_once()


def test_show_export_dialog_caltopo_method_cancelled(controller):
    controller._export_to_caltopo = MagicMock()
    controller._export_to_caltopo_via_api = MagicMock()
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.MapExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.CalTopoMethodDialog"
    ) as MockMethod:
        d = MockDialog.return_value
        d.exec.return_value = QDialog.Accepted
        d.get_export_type.return_value = "caltopo"
        d.should_include_locations.return_value = True
        d.should_include_images_without_flagged_aois.return_value = False
        d.should_include_flagged_aois.return_value = False
        d.should_include_coverage.return_value = False
        d.should_include_pod.return_value = False
        d.should_show_pod_on_map.return_value = False
        d.should_include_images.return_value = True
        MockMethod.return_value.exec.return_value = QDialog.Rejected

        controller.show_export_dialog()

    controller._export_to_caltopo.assert_not_called()
    controller._export_to_caltopo_via_api.assert_not_called()


def test_show_export_dialog_caltopo_api_path(controller):
    controller._export_to_caltopo_via_api = MagicMock()
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.MapExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.CalTopoMethodDialog"
    ) as MockMethod:
        d = MockDialog.return_value
        d.exec.return_value = QDialog.Accepted
        d.get_export_type.return_value = "caltopo"
        d.should_include_locations.return_value = True
        d.should_include_images_without_flagged_aois.return_value = False
        d.should_include_flagged_aois.return_value = False
        d.should_include_coverage.return_value = False
        d.should_include_pod.return_value = False
        d.should_show_pod_on_map.return_value = False
        d.should_include_images.return_value = True
        MockMethod.return_value.exec.return_value = QDialog.Accepted
        MockMethod.return_value.get_selected_method.return_value = "api"

        controller.show_export_dialog()

    controller._export_to_caltopo_via_api.assert_called_once()


def test_show_export_dialog_caltopo_browser_path(controller):
    controller._export_to_caltopo = MagicMock()
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.MapExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.CalTopoMethodDialog"
    ) as MockMethod:
        d = MockDialog.return_value
        d.exec.return_value = QDialog.Accepted
        d.get_export_type.return_value = "caltopo"
        d.should_include_locations.return_value = True
        d.should_include_images_without_flagged_aois.return_value = False
        d.should_include_flagged_aois.return_value = False
        d.should_include_coverage.return_value = False
        d.should_include_pod.return_value = False
        d.should_show_pod_on_map.return_value = False
        d.should_include_images.return_value = True
        MockMethod.return_value.exec.return_value = QDialog.Accepted
        MockMethod.return_value.get_selected_method.return_value = "browser"

        controller.show_export_dialog()

    controller._export_to_caltopo.assert_called_once()


def test_export_to_kml_file_dialog_cancelled(controller):
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.QFileDialog"
    ) as MockFile:
        MockFile.getSaveFileName.return_value = ("", "")
        assert controller._export_to_kml(True, False, True, False) is None


# ---------------------------------------------------------------------------
# POD pass: standalone thread + controller wiring
# ---------------------------------------------------------------------------

def test_pod_dir_for_kml():
    import os
    d = UnifiedMapExportController._pod_dir_for_kml(os.path.join("out", "mission.kml"))
    assert d == os.path.join("out", "mission_coverage_eac")


def _make_result(cancelled=False, skipped=None, image_count=1,
                 dem_fallback_frames=0, stats=None, canopy_coverage_fraction=None,
                 altitude_anchor_m=None, altitude_source_counts=None):
    r = MagicMock()
    r.cancelled = cancelled
    # Real values: _pod_completion_summary iterates skipped and does arithmetic.
    r.skipped = skipped if skipped is not None else []
    r.image_count = image_count
    r.dem_fallback_frames = dem_fallback_frames
    r.canopy_coverage_fraction = canopy_coverage_fraction
    # Real values (not MagicMocks): the summary formats these numerically.
    r.altitude_anchor_m = altitude_anchor_m
    r.altitude_source_counts = altitude_source_counts
    r.stats = stats if stats is not None else {}
    return r


def test_pod_thread_completes_and_writes(tmp_path):
    pod_service = MagicMock()
    result = _make_result(cancelled=False)
    pod_service.calculate.return_value = result
    thread = CoveragePodExportThread(pod_service, [{"path": "a"}], str(tmp_path))

    completed, finished = [], []
    thread.podCompleted.connect(lambda r: completed.append(r))
    thread.completed.connect(lambda: finished.append(True))
    with patch(
        "core.services.coverage.writers.write_all_outputs"
    ) as mock_write:
        thread.run()

    # calculate was driven with progress + cancel plumbing.
    assert pod_service.calculate.called
    _, kwargs = pod_service.calculate.call_args
    assert "progress_callback" in kwargs and "cancel_check" in kwargs
    mock_write.assert_called_once()
    assert completed == [result]
    assert finished == [True]


def test_pod_thread_cancelled_result_does_not_write(tmp_path):
    pod_service = MagicMock()
    pod_service.calculate.return_value = _make_result(cancelled=True)
    thread = CoveragePodExportThread(pod_service, [], str(tmp_path))

    canceled, completed = [], []
    thread.canceled.connect(lambda: canceled.append(True))
    thread.podCompleted.connect(lambda r: completed.append(r))
    with patch("core.services.coverage.writers.write_all_outputs") as mock_write:
        thread.run()

    assert canceled == [True]
    assert completed == []
    mock_write.assert_not_called()


def test_pod_thread_emits_error(tmp_path):
    pod_service = MagicMock()
    pod_service.calculate.side_effect = RuntimeError("kaboom")
    thread = CoveragePodExportThread(pod_service, [], str(tmp_path))
    errors = []
    thread.errorOccurred.connect(lambda m: errors.append(m))
    thread.run()
    assert len(errors) == 1 and "kaboom" in errors[0]


def test_on_pod_completed_populates_cache_with_fingerprint(controller):
    """The cached result carries the terrain/canopy config fingerprint so a
    later source change can mark it stale."""
    controller.parent.pod_result_cache = MagicMock()
    controller.parent.settings_service.get_setting.side_effect = \
        lambda k, default='': {'TerrainProviderId': 'usgs_3dep_local'}.get(k, '')
    result = _make_result()
    controller._on_pod_completed(result)
    args = controller.parent.pod_result_cache.set_result.call_args.args
    assert args[0] is result
    assert isinstance(args[1], str) and 'usgs_3dep_local' in args[1]


def test_run_pod_public_wrapper_delegates(controller):
    """run_pod (the GPS-map entry point) drives the same POD flow as Map Export."""
    controller._run_pod_export = MagicMock()
    controller.run_pod("C:/results/coverage_eac")
    controller._run_pod_export.assert_called_once_with("C:/results/coverage_eac", True)
    controller._run_pod_export.reset_mock()
    controller.run_pod("C:/results/coverage_eac", show_on_map=False)
    controller._run_pod_export.assert_called_once_with("C:/results/coverage_eac", False)


def test_pod_only_export_is_valid(controller):
    """A POD-only selection must pass validation and trigger the POD pass."""
    controller._export_to_kml = MagicMock(return_value="C:/tmp/mission.kml")
    controller._run_pod_export = MagicMock()
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.MapExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.QMessageBox"
    ) as MockQMB:
        d = MockDialog.return_value
        d.exec.return_value = QDialog.Accepted
        d.get_export_type.return_value = "kml"
        d.should_include_locations.return_value = False
        d.should_include_images_without_flagged_aois.return_value = False
        d.should_include_flagged_aois.return_value = False
        d.should_include_coverage.return_value = False
        d.should_include_pod.return_value = True
        d.should_show_pod_on_map.return_value = True

        controller.show_export_dialog()

    MockQMB.warning.assert_not_called()
    controller._run_pod_export.assert_called_once()


# ---------------------------------------------------------------------------
# POD controller slots: error / cancel / finished-show-on-map
# ---------------------------------------------------------------------------

def test_on_pod_error_rejects_dialog_logs_and_shows_critical(controller):
    """_on_pod_error rejects the visible dialog, logs, and shows a critical box."""
    controller.logger = MagicMock()
    controller.pod_progress_dialog = MagicMock()
    controller.pod_progress_dialog.isVisible.return_value = True
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.QMessageBox"
    ) as MockQMB:
        controller._on_pod_error("boom")

    controller.pod_progress_dialog.reject.assert_called_once()
    controller.logger.error.assert_called_once()
    assert "boom" in controller.logger.error.call_args[0][0]
    MockQMB.critical.assert_called_once()


def test_on_pod_error_skips_reject_when_not_visible(controller):
    """When the dialog is not visible, no reject() is issued but critical still shows."""
    controller.logger = MagicMock()
    controller.pod_progress_dialog = MagicMock()
    controller.pod_progress_dialog.isVisible.return_value = False
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.QMessageBox"
    ) as MockQMB:
        controller._on_pod_error("boom")

    controller.pod_progress_dialog.reject.assert_not_called()
    MockQMB.critical.assert_called_once()


def test_on_pod_cancelled_rejects_and_toasts_without_terminating(controller):
    """_on_pod_cancelled never terminates or waits on the running thread."""
    controller.pod_thread = MagicMock()
    controller.pod_thread.isRunning.return_value = True
    controller.pod_progress_dialog = MagicMock()
    controller.pod_progress_dialog.isVisible.return_value = True

    controller._on_pod_cancelled()

    controller.pod_thread.terminate.assert_not_called()
    controller.pod_thread.wait.assert_not_called()
    controller.pod_progress_dialog.reject.assert_called_once()
    controller.parent.status_controller.show_toast.assert_called_once()


def test_on_pod_cancelled_no_terminate_when_thread_not_running(controller):
    """A non-running thread is not terminated, but the dialog/toast still resolve."""
    controller.pod_thread = MagicMock()
    controller.pod_thread.isRunning.return_value = False
    controller.pod_progress_dialog = MagicMock()
    controller.pod_progress_dialog.isVisible.return_value = True

    controller._on_pod_cancelled()

    controller.pod_thread.terminate.assert_not_called()
    controller.pod_thread.wait.assert_not_called()
    controller.pod_progress_dialog.reject.assert_called_once()
    controller.parent.status_controller.show_toast.assert_called_once()


def test_on_pod_finished_shows_on_map_when_requested(controller):
    """When a pending result exists and show-on-map was requested, the overlay is shown."""
    controller.pod_progress_dialog = MagicMock()
    controller._pending_pod_result = _make_result()
    controller._show_pod_on_map_requested = True

    gmc = MagicMock()
    controller.parent.gps_map_controller = gmc

    controller._on_pod_finished()

    controller.pod_progress_dialog.accept.assert_called_once()
    controller.parent.status_controller.show_toast.assert_called_once()
    # show_map() must be called before enable_pod_overlay().
    assert gmc.mock_calls == [call.show_map(), call.enable_pod_overlay()]
    # Pending result is cleared after handling.
    assert controller._pending_pod_result is None


def test_on_pod_finished_no_map_when_not_requested(controller):
    """With show-on-map not requested, the overlay is left untouched."""
    controller.pod_progress_dialog = MagicMock()
    controller._pending_pod_result = _make_result()
    controller._show_pod_on_map_requested = False

    gmc = MagicMock()
    controller.parent.gps_map_controller = gmc

    controller._on_pod_finished()

    gmc.show_map.assert_not_called()
    gmc.enable_pod_overlay.assert_not_called()
    assert controller._pending_pod_result is None


def test_on_pod_finished_no_map_when_no_pending_result(controller):
    """Without a pending result, the overlay is not shown even if requested."""
    controller.pod_progress_dialog = MagicMock()
    controller._pending_pod_result = None
    controller._show_pod_on_map_requested = True

    gmc = MagicMock()
    controller.parent.gps_map_controller = gmc

    controller._on_pod_finished()

    gmc.show_map.assert_not_called()
    gmc.enable_pod_overlay.assert_not_called()


# ---------------------------------------------------------------------------
# CalTopo branch of show_export_dialog with include_pod
# ---------------------------------------------------------------------------

def test_show_export_dialog_caltopo_with_pod_folder_chosen(controller):
    """CalTopo + POD: a chosen folder starts the POD export with that directory."""
    controller._export_to_caltopo = MagicMock()
    controller._run_pod_export = MagicMock()
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.MapExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.CalTopoMethodDialog"
    ) as MockMethod, patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.QFileDialog"
    ) as MockFile:
        d = MockDialog.return_value
        d.exec.return_value = QDialog.Accepted
        d.get_export_type.return_value = "caltopo"
        d.should_include_locations.return_value = True
        d.should_include_images_without_flagged_aois.return_value = False
        d.should_include_flagged_aois.return_value = False
        d.should_include_coverage.return_value = False
        d.should_include_pod.return_value = True
        d.should_show_pod_on_map.return_value = True
        d.should_include_images.return_value = True
        MockMethod.return_value.exec.return_value = QDialog.Accepted
        MockMethod.return_value.get_selected_method.return_value = "browser"
        MockFile.getExistingDirectory.return_value = "/pod/folder"

        controller.show_export_dialog()

    controller._export_to_caltopo.assert_called_once()
    controller._run_pod_export.assert_called_once_with("/pod/folder", True)


def test_show_export_dialog_caltopo_with_pod_folder_cancelled(controller):
    """CalTopo + POD: an empty folder selection does not start the POD export."""
    controller._export_to_caltopo = MagicMock()
    controller._run_pod_export = MagicMock()
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.MapExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.CalTopoMethodDialog"
    ) as MockMethod, patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.QFileDialog"
    ) as MockFile:
        d = MockDialog.return_value
        d.exec.return_value = QDialog.Accepted
        d.get_export_type.return_value = "caltopo"
        d.should_include_locations.return_value = True
        d.should_include_images_without_flagged_aois.return_value = False
        d.should_include_flagged_aois.return_value = False
        d.should_include_coverage.return_value = False
        d.should_include_pod.return_value = True
        d.should_show_pod_on_map.return_value = False
        d.should_include_images.return_value = True
        MockMethod.return_value.exec.return_value = QDialog.Accepted
        MockMethod.return_value.get_selected_method.return_value = "browser"
        MockFile.getExistingDirectory.return_value = ""

        controller.show_export_dialog()

    controller._export_to_caltopo.assert_called_once()
    controller._run_pod_export.assert_not_called()


# ---------------------------------------------------------------------------
# POD overlay embedding in the exported KML/KMZ
# ---------------------------------------------------------------------------

_BOX = {"north": 30.66, "south": 30.65, "east": -97.95, "west": -97.96}


def _controller_with_kml_context(tmp_path, target_name="export.kml"):
    ctrl = UnifiedMapExportController(_parent())
    ctrl._kml_pod_target = str(tmp_path / target_name)
    ctrl._last_kml_service = MagicMock()
    ctrl._pod_last_output_dir = str(tmp_path / "export_coverage_eac")
    return ctrl


def test_on_pod_finished_embeds_overlay_for_kml_export(tmp_path):
    """A KML export with POD gets the heatmap embedded and the file re-saved."""
    ctrl = _controller_with_kml_context(tmp_path)
    kml_service = ctrl._last_kml_service
    kml_path = ctrl._kml_pod_target
    ctrl.pod_progress_dialog = MagicMock()
    result = _make_result()
    result.stats = {"mean_eac_covered": 0.62}
    ctrl._pending_pod_result = result
    ctrl._show_pod_on_map_requested = False

    with patch("core.services.coverage.writers.write_pod_overlay_png",
               return_value=_BOX) as mock_png:
        ctrl._on_pod_finished()

    mock_png.assert_called_once()
    png_path = mock_png.call_args.args[1]
    assert png_path.endswith("eac_overlay.png")
    kml_service.add_pod_overlay.assert_called_once()
    kwargs = kml_service.add_pod_overlay.call_args.kwargs
    assert kwargs["packed"] is False
    # Relative sidecar href, forward slashes, pointing into the POD folder.
    assert kwargs["href"] == "export_coverage_eac/eac_overlay.png"
    assert "62" in kwargs["description"]
    kml_service.save_kml.assert_called_once_with(kml_path)
    assert ctrl._kml_pod_target is None   # one-shot


def test_on_pod_finished_packs_overlay_for_kmz_export(tmp_path):
    """A .kmz target packs the PNG into the archive instead of a sidecar href."""
    ctrl = _controller_with_kml_context(tmp_path, target_name="export.kmz")
    kml_service = ctrl._last_kml_service
    ctrl.pod_progress_dialog = MagicMock()
    ctrl._pending_pod_result = _make_result()
    ctrl._show_pod_on_map_requested = False

    with patch("core.services.coverage.writers.write_pod_overlay_png",
               return_value=_BOX):
        ctrl._on_pod_finished()

    kwargs = kml_service.add_pod_overlay.call_args.kwargs
    assert kwargs["packed"] is True
    assert kwargs["href"] is None


def test_on_pod_finished_no_embed_without_kml_context(controller):
    """POD runs launched outside a KML export (map button, CalTopo) do not embed."""
    controller.pod_progress_dialog = MagicMock()
    controller._pending_pod_result = _make_result()
    controller._show_pod_on_map_requested = False
    controller._kml_pod_target = None
    controller._last_kml_service = MagicMock()

    with patch("core.services.coverage.writers.write_pod_overlay_png") as mock_png:
        controller._on_pod_finished()

    mock_png.assert_not_called()
    controller._last_kml_service.add_pod_overlay.assert_not_called()


def test_embed_failure_warns_but_leaves_export_intact(tmp_path):
    """An embedding failure warns (products still on disk) and never raises."""
    ctrl = _controller_with_kml_context(tmp_path)
    ctrl.pod_progress_dialog = MagicMock()
    ctrl._pending_pod_result = _make_result()
    ctrl._show_pod_on_map_requested = False

    with patch("core.services.coverage.writers.write_pod_overlay_png",
               side_effect=RuntimeError("reproject failed")), \
         patch("core.controllers.images.viewer.exports.UnifiedMapExportController.QMessageBox") as mb:
        ctrl._on_pod_finished()   # must not raise

    mb.warning.assert_called_once()
    assert "reproject failed" in mb.warning.call_args.args[2]
    ctrl._last_kml_service.save_kml.assert_not_called()


def test_pod_cancel_and_error_clear_kml_embed_target(tmp_path):
    """A cancelled or failed POD pass must not leave a stale embed target that
    a later, unrelated POD run would then write into the old KML."""
    for trigger in ("cancel", "error"):
        ctrl = _controller_with_kml_context(tmp_path)
        ctrl.pod_thread = MagicMock()
        ctrl.pod_thread.isRunning.return_value = False
        ctrl.pod_progress_dialog = MagicMock()
        ctrl.pod_progress_dialog.isVisible.return_value = False
        with patch("core.controllers.images.viewer.exports.UnifiedMapExportController.QMessageBox"):
            if trigger == "cancel":
                ctrl._on_pod_cancelled()
            else:
                ctrl._on_pod_error("boom")
        assert ctrl._kml_pod_target is None, trigger


def test_export_dialog_kml_with_pod_sets_embed_target(controller, tmp_path):
    """The KML+POD flow arms the embed target with the chosen file path."""
    kml_path = str(tmp_path / "out.kml")
    controller._export_to_kml = MagicMock(return_value=kml_path)
    controller._run_pod_export = MagicMock()
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.MapExportDialog"
    ) as MockDialog:
        d = MockDialog.return_value
        d.exec.return_value = QDialog.Accepted
        d.get_export_type.return_value = "kml"
        d.should_include_locations.return_value = True
        d.should_include_images_without_flagged_aois.return_value = False
        d.should_include_flagged_aois.return_value = False
        d.should_include_coverage.return_value = False
        d.should_include_pod.return_value = True
        d.should_show_pod_on_map.return_value = False

        controller.show_export_dialog()

    assert controller._kml_pod_target == kml_path
    controller._run_pod_export.assert_called_once()


# ---------------------------------------------------------------------------
# Honest POD completion summary
# ---------------------------------------------------------------------------

def test_pod_summary_clean_run_is_green(controller):
    msg, color = controller._pod_completion_summary(_make_result())
    assert msg == "EAC complete"
    assert color == "#00C853"


def test_pod_summary_none_result_is_generic_green(controller):
    msg, color = controller._pod_completion_summary(None)
    assert msg == "EAC complete"
    assert color == "#00C853"


def test_pod_summary_hidden_skips_do_not_degrade(controller):
    """User-hidden frames are a choice, not a data problem."""
    result = _make_result(skipped=[("a.jpg", "hidden")], image_count=5)
    msg, color = controller._pod_completion_summary(result)
    assert color == "#00C853"


def test_pod_summary_reports_skipped_and_no_dem_counts(controller):
    result = _make_result(
        skipped=[("a.jpg", "no_dem"), ("b.jpg", "no_dem_at_nadir"),
                 ("c.jpg", "no_pose"), ("d.jpg", "hidden")],
        image_count=7)
    msg, color = controller._pod_completion_summary(result)
    assert color == "#FFA726"
    assert "3 of 10 frames skipped" in msg
    assert "(2 without elevation data)" in msg


def test_pod_summary_mentions_fallback_on_clean_run(controller):
    result = _make_result(dem_fallback_frames=4)
    msg, color = controller._pod_completion_summary(result)
    assert color == "#00C853"
    assert "4" in msg and "online" in msg


# --- camera-elevation basis -------------------------------------------------

def test_pod_summary_reports_takeoff_elevation_in_viewer_units(controller):
    """The anchor is the one number that reveals a GPS-altitude datum mismatch,
    so it is shown for the user to check against the known launch point."""
    result = _make_result(altitude_anchor_m=900.0,
                          altitude_source_counts={'anchor': 12})

    msg, color = controller._pod_completion_summary(result)

    assert "takeoff elevation 2953 ft" in msg
    assert color == "#00C853"


def test_pod_summary_reports_takeoff_elevation_in_metres(controller):
    controller.parent.distance_unit = 'm'
    result = _make_result(altitude_anchor_m=900.0,
                          altitude_source_counts={'anchor': 12})

    msg, _ = controller._pod_completion_summary(result)

    assert "takeoff elevation 900 m" in msg


def test_pod_summary_warns_when_no_takeoff_elevation_was_validated(controller):
    """Without an anchor POD is skewed wherever the ground is off launch level."""
    result = _make_result(altitude_source_counts={'agl_nadir': 12})

    msg, color = controller._pod_completion_summary(result)

    assert "no takeoff elevation" in msg
    assert color == "#FFA726"


def test_pod_summary_stays_quiet_for_an_all_override_run(controller):
    """An explicit AGL is the user's own assertion — nothing to warn about."""
    result = _make_result(altitude_source_counts={'agl_override': 12})

    msg, color = controller._pod_completion_summary(result)

    assert "takeoff elevation" not in msg
    assert color == "#00C853"


def test_pod_summary_tolerates_a_legacy_result_without_altitude_fields(controller):
    """Back-compat: a cached result from before the anchor existed still reads."""
    result = _make_result()
    del result.altitude_anchor_m
    del result.altitude_source_counts

    msg, color = controller._pod_completion_summary(result)

    assert msg == "EAC complete"
    assert color == "#00C853"


def test_on_pod_finished_toasts_summary(controller):
    """The toast shows the computed summary, not an unconditional 'complete'."""
    controller.pod_progress_dialog = MagicMock()
    controller._pending_pod_result = _make_result(
        skipped=[("a.jpg", "no_dem")], image_count=1)
    controller._show_pod_on_map_requested = False

    controller._on_pod_finished()

    args, kwargs = controller.parent.status_controller.show_toast.call_args
    assert "skipped" in args[0]
    assert kwargs.get("color") == "#FFA726"


# ---------------------------------------------------------------------------
# POD runs over the full flight set, not just AOI images (coverage semantics)
# ---------------------------------------------------------------------------

def test_pod_image_set_uses_full_flight_when_available(controller):
    """POD coverage must consider every captured image, not just the AOI
    subset in the result XML."""
    controller.parent.images = [
        {'path': '/f/a.jpg', 'name': 'a', 'bearing': 90, 'areas_of_interest': [{}]},
    ]
    controller.parent.source_images = [
        {'path': '/f/a.jpg', 'name': 'a', 'has_aoi': True},
        {'path': '/f/b.jpg', 'name': 'b', 'has_aoi': False},
        {'path': '/f/c.jpg', 'name': 'c', 'has_aoi': False},
    ]
    pod_images = controller._pod_image_set()
    assert [im.get('path') for im in pod_images] == ['/f/a.jpg', '/f/b.jpg', '/f/c.jpg']
    # The AOI image keeps its rich dict (bearing preserved); source-only images
    # keep their own entry.
    assert pod_images[0].get('bearing') == 90
    assert pod_images[1] == {'path': '/f/b.jpg', 'name': 'b', 'has_aoi': False}


def test_pod_keeps_the_wingtra_geotag_of_frames_without_an_aoi(controller):
    """A Wingtra frame has no heading or altitude of its own: dropping the
    geotag of a frame without an AOI cost POD its footprint."""
    controller.parent.images = [{'path': '/f/a.jpg', 'name': 'a', 'areas_of_interest': [{}]}]
    source_only = {'path': '/f/b.jpg', 'name': 'b', 'bearing': 270.0,
                   'geotag_pitch': -88.0, 'geotag_roll': 1.5, 'wingtra_agl_ft': 400.0}
    controller.parent.source_images = [{'path': '/f/a.jpg', 'name': 'a'}, source_only]

    pod_images = controller._pod_image_set()

    assert pod_images[1]['wingtra_agl_ft'] == 400.0
    assert pod_images[1]['bearing'] == 270.0
    assert pod_images[1]['geotag_pitch'] == -88.0
    # A copy: POD must not write into the viewer's own list.
    assert pod_images[1] is not source_only


def test_pod_image_set_falls_back_to_aoi_subset_without_source(controller):
    controller.parent.images = [{'path': '/f/a.jpg', 'name': 'a'}]
    controller.parent.source_images = None
    assert controller._pod_image_set() == [{'path': '/f/a.jpg', 'name': 'a'}]


def test_run_pod_export_passes_full_flight_set(controller):
    """_run_pod_export hands the full flight set (not parent.images) to the
    POD thread and sizes the progress bar to it."""
    from unittest.mock import patch

    controller.parent.images = [{'path': '/f/a.jpg', 'name': 'a'}]
    controller.parent.source_images = [
        {'path': '/f/a.jpg', 'name': 'a', 'has_aoi': True},
        {'path': '/f/b.jpg', 'name': 'b', 'has_aoi': False},
    ]
    _mod = "core.controllers.images.viewer.exports.UnifiedMapExportController"
    with patch.object(controller, '_build_pod_service', return_value=MagicMock()), \
         patch(f"{_mod}.CoveragePodExportThread") as MockThread, \
         patch(f"{_mod}.ExportProgressDialog") as MockProg, \
         patch(f"{_mod}.QApplication"):
        MockProg.return_value.exec.return_value = QDialog.Accepted
        controller._run_pod_export("/out", show_on_map=False)

    passed_images = MockThread.call_args.args[1]
    assert [im.get('path') for im in passed_images] == ['/f/a.jpg', '/f/b.jpg']


# ---------------------------------------------------------------------------
# POD completion: canopy-coverage note
# ---------------------------------------------------------------------------

def test_pod_summary_notes_partial_canopy_coverage(controller):
    """A canopy source that didn't cover the whole searched area is surfaced
    (missing canopy silently overstates POD there)."""
    result = _make_result(canopy_coverage_fraction=0.78)
    msg, _color = controller._pod_completion_summary(result)
    assert "canopy data covered 78% of the searched area" in msg


def test_pod_summary_no_canopy_note_when_fully_covered(controller):
    result = _make_result(canopy_coverage_fraction=1.0)
    msg, color = controller._pod_completion_summary(result)
    assert "canopy" not in msg
    assert color == "#00C853"


def test_pod_summary_no_canopy_note_when_unconfigured(controller):
    result = _make_result(canopy_coverage_fraction=None)
    msg, _color = controller._pod_completion_summary(result)
    assert "canopy" not in msg


def test_pod_summary_canopy_note_combines_with_skips(controller):
    """The canopy note appends to an amber skip summary too."""
    result = _make_result(skipped=[("a.jpg", "no_dem")], image_count=1,
                          canopy_coverage_fraction=0.5)
    msg, color = controller._pod_completion_summary(result)
    assert color == "#FFA726"
    assert "skipped" in msg
    assert "canopy data covered 50% of the searched area" in msg


def test_thread_flagged_aoi_description_lists_other_sightings():
    kml_service = MagicMock()
    images = [
        {"path": "a.jpg", "name": "a.jpg", "hidden": False,
         "areas_of_interest": [{"number": 1, "flagged": True, "center": (5, 5), "area": 10}]},
        {"path": "b.jpg", "name": "b.jpg", "hidden": False,
         "areas_of_interest": [{"number": 2, "duplicate_of": 1, "center": (5, 5), "area": 10}]},
    ]
    thread = UnifiedMapExportThread(
        kml_service, MagicMock(), images, {0: {0}},
        include_locations=False,
        include_images_without_flagged_aois=False,
        include_flagged_aois=True,
        include_coverage=False,
        output_path="/out.kml",
    )
    module = "core.controllers.images.viewer.exports.UnifiedMapExportController"
    with patch(f"{module}.ImageService"), \
            patch(f"{module}.LocationInfo.get_gps", return_value={"latitude": 1.0, "longitude": 2.0}), \
            patch(f"{module}.AOIService") as mock_aoi_service:
        mock_aoi_service.return_value.calculate_gps_with_custom_altitude.return_value = (1.0, 2.0)
        mock_aoi_service.return_value.get_cached_or_representative_color.return_value = None
        thread.run()

    kml_service.add_aoi_placemark.assert_called_once()
    description = kml_service.add_aoi_placemark.call_args[0][3]
    assert "Also seen in: b.jpg (AOI #2)" in description


def test_thread_flagged_aois_share_one_pixel_less_image_service():
    """Placemarks need metadata only: each image is opened once, without its
    pixels, and every AOI on it reuses that service. Built bare, AOIService
    decoded the full frame again - twice per flagged AOI."""
    kml_service = MagicMock()
    images = [{"path": "a.jpg", "name": "a.jpg", "hidden": False,
               "areas_of_interest": [{"flagged": True, "center": (5, 5), "area": 10},
                                     {"flagged": True, "center": (9, 9), "area": 10}]}]
    thread = UnifiedMapExportThread(
        kml_service, MagicMock(), images, {0: {0, 1}},
        include_locations=False,
        include_images_without_flagged_aois=False,
        include_flagged_aois=True,
        include_coverage=False,
        output_path="/out.kml",
    )
    module = "core.controllers.images.viewer.exports.UnifiedMapExportController"
    with patch(f"{module}.ImageService") as mock_image_service, \
            patch(f"{module}.LocationInfo.get_gps", return_value={"latitude": 1.0, "longitude": 2.0}), \
            patch(f"{module}.AOIService") as mock_aoi_service:
        mock_aoi_service.return_value.calculate_gps_with_custom_altitude.return_value = (1.0, 2.0)
        mock_aoi_service.return_value.get_cached_or_representative_color.return_value = None
        thread.run()

    assert kml_service.add_aoi_placemark.call_count == 2
    assert mock_image_service.call_count == 1
    assert mock_image_service.call_args.kwargs.get('defer_load') is True
    assert mock_aoi_service.call_args_list
    assert all(c.kwargs.get('image_service') is mock_image_service.return_value
               for c in mock_aoi_service.call_args_list)


# ---------------------------------------------------------------------------
# Export review fixes: image selection, altitude, omissions, cancel, labels
# ---------------------------------------------------------------------------

MODULE = "core.controllers.images.viewer.exports.UnifiedMapExportController"


def _flight():
    """Two viewer images (the ones with AOIs) inside a five-frame flight."""
    a = {"path": "a.jpg", "name": "a.jpg", "hidden": False,
         "areas_of_interest": [{"number": 46, "flagged": True, "center": (5, 5), "area": 10}]}
    b = {"path": "b.jpg", "name": "b.jpg", "hidden": False,
         "areas_of_interest": [{"number": 47, "center": (5, 5), "area": 10}]}
    extras = [{"path": f"n{i}.jpg", "name": f"n{i}.jpg", "has_aoi": False} for i in range(3)]
    return [a, b], [a, extras[0], b, extras[1], extras[2]]


def _thread(images, flagged, flight_images=None, kml_service=None, coverage_service=None, **flags):
    options = dict(include_locations=False, include_images_without_flagged_aois=False,
                   include_flagged_aois=False, include_coverage=False)
    options.update(flags)
    return UnifiedMapExportThread(
        kml_service or MagicMock(), coverage_service or MagicMock(), images, flagged,
        output_path="/out.kml", flight_images=flight_images, logger=MagicMock(), **options)


def _run_flagged(thread, image_gps={"latitude": 1.0, "longitude": 2.0}, aoi_gps=(1.5, 2.5)):
    with patch(f"{MODULE}.ImageService"), \
            patch(f"{MODULE}.LocationInfo.get_gps", return_value=image_gps), \
            patch(f"{MODULE}.AOIService") as mock_aoi_service:
        mock_aoi_service.return_value.calculate_gps_with_custom_altitude.return_value = aoi_gps
        mock_aoi_service.return_value.get_cached_or_representative_color.return_value = None
        thread.run()
    return mock_aoi_service


def test_coverage_is_computed_from_the_whole_flight():
    """Coverage means the ground photographed. It was drawn from the frames
    exported as markers - with only flagged AOIs selected, the footprint of
    the one flagged image stood in for the entire flight."""
    images, flight = _flight()
    coverage_service = MagicMock()
    coverage_service.calculate_coverage_extents.return_value = {'polygons': [], 'image_count': 0}
    thread = _thread(images, {0: {0}}, flight, coverage_service=coverage_service,
                     include_flagged_aois=True, include_coverage=True)
    _run_flagged(thread)

    covered = coverage_service.calculate_coverage_extents.call_args[0][0]
    assert [img["path"] for img in covered] == [img["path"] for img in flight]


def test_coverage_does_not_depend_on_the_marker_selection():
    images, flight = _flight()
    for flags in ({"include_locations": True, "include_images_without_flagged_aois": False},
                  {"include_flagged_aois": True}, {}):
        thread = _thread(images, {0: {0}}, flight, include_coverage=True, **flags)
        assert len(thread.images_for_coverage()) == 5, flags


def test_coverage_leaves_out_hidden_images():
    images, flight = _flight()
    images[1]["hidden"] = True
    thread = _thread(images, {}, flight, include_coverage=True)
    assert "b.jpg" not in [img["path"] for img in thread.images_for_coverage()]
    assert len(thread.images_for_coverage()) == 4


def test_coverage_falls_back_to_the_viewer_images_without_a_flight_set():
    images, _ = _flight()
    thread = _thread(images, {}, None, include_coverage=True)
    assert thread.images_for_coverage() == images


def test_locations_cover_every_frame_when_unflagged_images_are_included():
    """"Include images without flagged AOIs" means the flight, not just the
    frames the results file lists (those are the ones with a detection)."""
    images, flight = _flight()
    kml_service = MagicMock()
    thread = _thread(images, {0: {0}}, flight, kml_service=kml_service,
                     include_locations=True, include_images_without_flagged_aois=True)
    thread.run()
    located = kml_service.generate_image_locations_kml.call_args[0][0]
    assert len(located) == 5


def test_locations_are_limited_to_flagged_images_when_asked():
    images, flight = _flight()
    kml_service = MagicMock()
    thread = _thread(images, {0: {0}, 1: set()}, flight, kml_service=kml_service,
                     include_locations=True, include_images_without_flagged_aois=False)
    thread.run()
    located = kml_service.generate_image_locations_kml.call_args[0][0]
    assert [img["path"] for img in located] == ["a.jpg"]


def test_flagged_aoi_position_uses_the_images_wingtra_agl():
    """Wingtra frames carry no RelativeAltitude; without their per-image AGL
    the AOI was placed with no altitude at all - at the drone's position."""
    images, flight = _flight()
    images[0]["wingtra_agl_ft"] = 312.5
    thread = _thread(images, {0: {0}}, flight, include_flagged_aois=True)
    mock_aoi_service = _run_flagged(thread)
    args = mock_aoi_service.return_value.calculate_gps_with_custom_altitude.call_args[0]
    assert args[2] == 312.5


def test_operator_override_outranks_the_wingtra_agl():
    images, flight = _flight()
    images[0]["wingtra_agl_ft"] = 312.5
    thread = UnifiedMapExportThread(
        MagicMock(), MagicMock(), images, {0: {0}},
        include_locations=False, include_images_without_flagged_aois=False,
        include_flagged_aois=True, include_coverage=False, output_path="/out.kml",
        custom_altitude_ft=250.0, logger=MagicMock())
    mock_aoi_service = _run_flagged(thread)
    args = mock_aoi_service.return_value.calculate_gps_with_custom_altitude.call_args[0]
    assert args[2] == 250.0


def test_placemark_is_named_by_the_aois_run_wide_number():
    """The viewer calls it #46; so must every export."""
    images, flight = _flight()
    kml_service = MagicMock()
    thread = _thread(images, {0: {0}}, flight, kml_service=kml_service, include_flagged_aois=True)
    _run_flagged(thread)
    name, _, _, description = kml_service.add_aoi_placemark.call_args[0][:4]
    assert name == "a.jpg - AOI #46"
    assert "AOI #46\n" in description
    assert "AOI Index" not in description


def test_unnumbered_aoi_falls_back_to_its_position():
    images = [{"path": "a.jpg", "name": "a.jpg",
               "areas_of_interest": [{"center": (1, 1), "area": 1}, {"center": (2, 2), "area": 1}]}]
    kml_service = MagicMock()
    thread = _thread(images, {0: {1}}, None, kml_service=kml_service, include_flagged_aois=True)
    _run_flagged(thread)
    assert kml_service.add_aoi_placemark.call_args[0][0] == "a.jpg - AOI 2"


def test_flagged_aois_without_image_gps_are_reported_not_dropped():
    """These used to vanish while the export announced success."""
    images, flight = _flight()
    images[0]["areas_of_interest"].append({"number": 48, "center": (9, 9), "area": 4})
    kml_service = MagicMock()
    thread = _thread(images, {0: {0, 1}}, flight, kml_service=kml_service, include_flagged_aois=True)
    done = []
    thread.completed.connect(lambda: done.append(True))
    _run_flagged(thread, image_gps=None)

    kml_service.add_aoi_placemark.assert_not_called()
    assert thread.unplaced_aois == [
        ("a.jpg", "AOI #46", UnifiedMapExportThread.UNPLACED_NO_GPS),
        ("a.jpg", "AOI #48", UnifiedMapExportThread.UNPLACED_NO_GPS),
    ]
    assert thread.placed_aois == 0
    assert done == [True]
    thread.logger.warning.assert_called()


def test_unreadable_image_is_reported_with_context():
    images, flight = _flight()
    thread = _thread(images, {0: {0}}, flight, include_flagged_aois=True)
    with patch(f"{MODULE}.ImageService", side_effect=OSError("truncated file")):
        thread.run()
    assert thread.unplaced_aois == [("a.jpg", "AOI #46", UnifiedMapExportThread.UNPLACED_ERROR)]
    logged = thread.logger.error.call_args[0][0]
    assert "a.jpg" in logged and "truncated file" in logged


def test_aoi_placed_at_image_position_is_counted_as_approximate():
    images, flight = _flight()
    kml_service = MagicMock()
    thread = _thread(images, {0: {0}}, flight, kml_service=kml_service, include_flagged_aois=True)
    _run_flagged(thread, aoi_gps=None)
    assert (thread.placed_aois, thread.approximate_aois, thread.unplaced_aois) == (0, 1, [])
    assert "Image GPS (calculation failed)" in kml_service.add_aoi_placemark.call_args[0][3]


def test_export_records_version_and_altitude_override_in_the_document():
    from core.services.export.ExportProvenanceService import ExportProvenance
    images, flight = _flight()
    kml_service = MagicMock()
    provenance = ExportProvenance(version="2.2.0 Test", altitude_override=250.0, use_terrain=False)
    thread = UnifiedMapExportThread(
        kml_service, MagicMock(), images, {0: {0}},
        include_locations=False, include_images_without_flagged_aois=False,
        include_flagged_aois=True, include_coverage=False, output_path="/out.kml",
        custom_altitude_ft=250.0, provenance=provenance, logger=MagicMock())
    _run_flagged(thread)

    name, lines = kml_service.set_document_info.call_args[0]
    assert name == "ADIAT Map Export"
    assert "Generated by ADIAT 2.2.0 Test" in lines
    assert any("250.0 ft" in line for line in lines)
    assert "Terrain elevation data: not used" in lines
    # The placemark carries the override too: it outlives its document.
    assert "Manual AGL altitude override: 250.0 ft" in kml_service.add_aoi_placemark.call_args[0][3]


def test_export_records_a_cancelled_run_in_the_document():
    from core.services.export.ExportProvenanceService import ExportProvenance
    images, flight = _flight()
    kml_service = MagicMock()
    provenance = ExportProvenance(
        version="2.2.0 Test",
        run_status={'cancelled': True, 'images_total': 50, 'images_failed': 0})
    thread = UnifiedMapExportThread(
        kml_service, MagicMock(), images, {0: {0}},
        include_locations=False, include_images_without_flagged_aois=False,
        include_flagged_aois=True, include_coverage=False, output_path="/out.kml",
        provenance=provenance, logger=MagicMock())
    _run_flagged(thread)

    _name, lines = kml_service.set_document_info.call_args[0]
    assert lines[0] == "Generated by ADIAT 2.2.0 Test"
    assert lines[1].startswith("Analysis run: CANCELLED - PARTIAL RESULTS. Not all 50 images")


def test_placemark_is_silent_about_an_override_that_was_not_used():
    from core.services.export.ExportProvenanceService import ExportProvenance
    images, flight = _flight()
    kml_service = MagicMock()
    thread = UnifiedMapExportThread(
        kml_service, MagicMock(), images, {0: {0}},
        include_locations=False, include_images_without_flagged_aois=False,
        include_flagged_aois=True, include_coverage=False, output_path="/out.kml",
        provenance=ExportProvenance(version="2.2.0"), logger=MagicMock())
    _run_flagged(thread)
    assert "override" not in kml_service.add_aoi_placemark.call_args[0][3]


def test_cancelled_export_writes_no_file_and_reports_only_cancel():
    images, flight = _flight()
    kml_service = MagicMock()
    thread = _thread(images, {0: {0}}, flight, kml_service=kml_service, include_flagged_aois=True)
    outcomes = []
    thread.completed.connect(lambda: outcomes.append("completed"))
    thread.canceled.connect(lambda: outcomes.append("canceled"))
    thread.cancel()
    _run_flagged(thread)
    assert outcomes == ["canceled"]
    kml_service.save_kml.assert_not_called()


def test_success_signal_does_not_fire_again_when_the_thread_ends(qtbot):
    """`finished = Signal()` is QThread's own signal under PySide, so the
    success handler ran once more whenever run() returned - including after
    a cancel, which then announced "completed successfully"."""
    thread = _thread([], {}, None)
    outcomes = []
    thread.completed.connect(lambda: outcomes.append("completed"))
    thread.canceled.connect(lambda: outcomes.append("canceled"))
    thread.cancel()
    with qtbot.waitSignal(thread.finished, timeout=5000):
        thread.start()
    thread.wait(5000)
    qtbot.wait(50)
    assert outcomes == ["canceled"]


def test_pod_success_signal_does_not_fire_after_a_cancel(qtbot, tmp_path):
    pod_service = MagicMock()
    pod_service.calculate.return_value = _make_result(cancelled=True)
    thread = CoveragePodExportThread(pod_service, [], str(tmp_path))
    outcomes = []
    thread.completed.connect(lambda: outcomes.append("completed"))
    thread.canceled.connect(lambda: outcomes.append("canceled"))
    with qtbot.waitSignal(thread.finished, timeout=5000):
        thread.start()
    thread.wait(5000)
    qtbot.wait(50)
    assert outcomes == ["canceled"]


def _run_kml_export(controller, tmp_path, ending):
    """Drive _export_to_kml with the thread and dialog replaced; *ending* is
    the controller slot the "thread" calls while the dialog is up."""
    out = str(tmp_path / "out.kml")
    controller.parent.source_images = []
    with patch(f"{MODULE}.QFileDialog") as mock_file, \
            patch(f"{MODULE}.UnifiedMapExportThread") as mock_thread, \
            patch(f"{MODULE}.ExportProgressDialog") as mock_dialog, \
            patch(f"{MODULE}.QApplication"), \
            patch(f"{MODULE}.QMessageBox"):
        mock_file.getSaveFileName.return_value = (out, "")
        mock_thread.return_value.total_steps.return_value = 3
        mock_thread.return_value.unplaced_aois = []
        mock_thread.return_value.approximate_aois = 0
        mock_thread.return_value.include_coverage = False
        mock_dialog.return_value.exec.side_effect = lambda: ending(controller)
        result = controller._export_to_kml(True, False, True, False)
    return out, result, mock_thread


def test_cancelled_kml_export_returns_no_path(controller, tmp_path):
    """show_export_dialog starts the EAC pass when it is handed a path; a
    cancelled export used to hand one back for a file that was never written."""
    _, result, _ = _run_kml_export(controller, tmp_path, lambda c: c._on_export_cancelled())
    assert result is None


def test_failed_kml_export_returns_no_path(controller, tmp_path):
    _, result, _ = _run_kml_export(controller, tmp_path, lambda c: c._on_export_error("boom"))
    assert result is None


def test_finished_kml_export_returns_its_path(controller, tmp_path):
    out, result, _ = _run_kml_export(controller, tmp_path, lambda c: c._on_export_finished())
    assert result == out


def test_kml_export_hands_the_thread_the_whole_flight_and_provenance(controller, tmp_path):
    def ending(c):
        c._on_export_finished()
    out = str(tmp_path / "out.kml")
    viewer_images = controller.parent.images
    controller.parent.source_images = [
        viewer_images[0], {"path": "n.jpg", "name": "n.jpg", "has_aoi": False}, viewer_images[1]]
    controller.parent.altitude_controller.get_effective_altitude.return_value = 250.0
    controller.parent.app_version = "2.2.0 Test"
    with patch(f"{MODULE}.QFileDialog") as mock_file, \
            patch(f"{MODULE}.UnifiedMapExportThread") as mock_thread, \
            patch(f"{MODULE}.ExportProgressDialog") as mock_dialog, \
            patch(f"{MODULE}.QApplication"):
        mock_file.getSaveFileName.return_value = (out, "")
        mock_thread.return_value.total_steps.return_value = 3
        mock_thread.return_value.unplaced_aois = []
        mock_thread.return_value.approximate_aois = 0
        mock_thread.return_value.include_coverage = False
        mock_dialog.return_value.exec.side_effect = lambda: ending(controller)
        controller._export_to_kml(True, True, True, True)

    kwargs = mock_thread.call_args.kwargs
    assert [img["path"] for img in kwargs["flight_images"]] == ["a.jpg", "n.jpg", "b.jpg"]
    assert kwargs["flight_images"][0] is viewer_images[0]
    assert kwargs["provenance"].version == "2.2.0 Test"
    assert kwargs["provenance"].altitude_override_ft == 250.0
    assert mock_thread.call_args[0][9] == 250.0     # custom_altitude_ft


def test_pod_is_not_started_after_a_cancelled_kml_export(controller):
    controller._export_to_kml = MagicMock(return_value=None)
    controller._run_pod_export = MagicMock()
    with patch(f"{MODULE}.MapExportDialog") as mock_dialog:
        d = mock_dialog.return_value
        d.exec.return_value = QDialog.Accepted
        d.get_export_type.return_value = "kml"
        d.should_include_locations.return_value = True
        d.should_include_images_without_flagged_aois.return_value = False
        d.should_include_flagged_aois.return_value = True
        d.should_include_coverage.return_value = False
        d.should_include_pod.return_value = True
        d.should_show_pod_on_map.return_value = True
        controller.show_export_dialog()

    controller._run_pod_export.assert_not_called()
    assert controller._kml_pod_target is None


def _finished_thread(**attrs):
    thread = MagicMock()
    thread.unplaced_aois = attrs.get("unplaced_aois", [])
    thread.approximate_aois = attrs.get("approximate_aois", 0)
    thread.include_coverage = attrs.get("include_coverage", False)
    thread.coverage_polygon_count = attrs.get("coverage_polygon_count", 1)
    return thread


def test_finished_export_with_omitted_aois_warns_instead_of_celebrating(controller):
    controller.progress_dialog = MagicMock()
    controller.export_thread = _finished_thread(unplaced_aois=[
        ("a.jpg", "AOI #46", UnifiedMapExportThread.UNPLACED_NO_GPS),
        ("b.jpg", "AOI #47", UnifiedMapExportThread.UNPLACED_ERROR)])
    with patch(f"{MODULE}.QMessageBox") as mock_box:
        controller._on_export_finished()

    mock_box.warning.assert_called_once()
    message = mock_box.warning.call_args[0][2]
    assert "2 flagged AOI(s) are NOT on the map" in message
    assert "a.jpg - AOI #46: image has no GPS position" in message
    assert "b.jpg - AOI #47: image could not be read" in message
    controller.parent.status_controller.show_toast.assert_not_called()
    assert controller._kml_export_outcome == 'finished'


def test_long_omission_lists_are_capped(controller):
    controller.progress_dialog = MagicMock()
    unplaced = [(f"img{i}.jpg", f"AOI #{i}", UnifiedMapExportThread.UNPLACED_NO_GPS) for i in range(25)]
    controller.export_thread = _finished_thread(unplaced_aois=unplaced)
    with patch(f"{MODULE}.QMessageBox") as mock_box:
        controller._on_export_finished()
    message = mock_box.warning.call_args[0][2]
    assert "25 flagged AOI(s)" in message
    assert "img9.jpg" in message and "img10.jpg" not in message
    assert "15 more" in message


def test_finished_export_without_a_coverage_polygon_says_so(controller):
    controller.progress_dialog = MagicMock()
    controller.export_thread = _finished_thread(include_coverage=True, coverage_polygon_count=0)
    with patch(f"{MODULE}.QMessageBox") as mock_box:
        controller._on_export_finished()
    assert "No coverage area could be calculated" in mock_box.warning.call_args[0][2]


def test_approximate_aois_get_an_amber_toast(controller):
    controller.progress_dialog = MagicMock()
    controller.export_thread = _finished_thread(approximate_aois=3)
    with patch(f"{MODULE}.QMessageBox") as mock_box:
        controller._on_export_finished()
    mock_box.warning.assert_not_called()
    text = controller.parent.status_controller.show_toast.call_args[0][0]
    assert "3 AOI(s)" in text
    assert controller.parent.status_controller.show_toast.call_args.kwargs["color"] == "#FFA726"


def test_clean_export_still_gets_the_success_toast(controller):
    controller.progress_dialog = MagicMock()
    controller.export_thread = _finished_thread()
    with patch(f"{MODULE}.QMessageBox") as mock_box:
        controller._on_export_finished()
    mock_box.warning.assert_not_called()
    assert controller.parent.status_controller.show_toast.call_args.kwargs["color"] == "#00C853"


def test_real_kml_document_carries_provenance_and_numbered_placemark(tmp_path):
    """End to end through the real KML service: what lands in the file."""
    from core.services.export.ExportProvenanceService import ExportProvenance
    from core.services.export.KMLGeneratorService import KMLGeneratorService
    images, flight = _flight()
    out = tmp_path / "out.kml"
    coverage_service = MagicMock()
    coverage_service.calculate_coverage_extents.return_value = {
        'polygons': [{'coordinates': [(1.0, 2.0), (1.0, 2.1), (1.1, 2.1)], 'area_sqm': 5000.0}],
        'image_count': 5, 'skipped_count': 0}
    thread = UnifiedMapExportThread(
        KMLGeneratorService(custom_altitude_ft=250.0), coverage_service, images, {0: {0}},
        include_locations=False, include_images_without_flagged_aois=False,
        include_flagged_aois=True, include_coverage=True, output_path=str(out),
        custom_altitude_ft=250.0, flight_images=flight,
        provenance=ExportProvenance(version="2.2.0 Test", altitude_override=250.0), logger=MagicMock())
    _run_flagged(thread)

    text = out.read_text(encoding="utf-8")
    assert "Generated by ADIAT 2.2.0 Test" in text
    assert "Manual AGL altitude override: 250.0 ft (76.2 m)" in text
    assert "a.jpg - AOI #46" in text
    assert "Images contributing: 5" in text
    assert thread.coverage_polygon_count == 1


def test_thread_progress_text_is_translation_ready():
    """Every status line the dialog shows goes through tr()."""
    import inspect
    source = inspect.getsource(UnifiedMapExportThread) + inspect.getsource(CoveragePodExportThread)
    for text in ("Exporting image locations...", "Exporting flagged AOIs...",
                 "Calculating coverage extent...", "Saving map file...", "Writing EAC outputs..."):
        assert f'self.tr("{text}")' in source, text


# ---------------------------------------------------------------------------
# The dialog's choices are remembered between exports
# ---------------------------------------------------------------------------

def test_show_export_dialog_starts_from_and_remembers_the_last_choices(controller):
    options_service = MagicMock()
    options_service.load_map_options.return_value = {'export_type': 'caltopo'}
    controller._export_options_service = options_service
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.MapExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.QMessageBox"
    ):
        d = MockDialog.return_value
        d.exec.return_value = QDialog.Accepted
        d.get_options.return_value = {'export_type': 'kml'}
        for getter in ('should_include_locations', 'should_include_flagged_aois',
                       'should_include_coverage', 'should_include_pod'):
            getattr(d, getter).return_value = False

        controller.show_export_dialog()

    d.set_options.assert_called_once_with({'export_type': 'caltopo'})
    options_service.save_map_options.assert_called_once_with({'export_type': 'kml'})


def test_a_cancelled_dialog_remembers_nothing(controller):
    options_service = MagicMock()
    options_service.load_map_options.return_value = {}
    controller._export_options_service = options_service
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.MapExportDialog"
    ) as MockDialog:
        MockDialog.return_value.exec.return_value = QDialog.Rejected
        controller.show_export_dialog()

    options_service.save_map_options.assert_not_called()


def test_the_caltopo_method_dialog_offers_sign_out(controller):
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.MapExportDialog"
    ) as MockDialog, patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.CalTopoMethodDialog"
    ) as MockMethod:
        d = MockDialog.return_value
        d.exec.return_value = QDialog.Accepted
        d.get_export_type.return_value = "caltopo"
        d.should_include_locations.return_value = True
        d.should_include_pod.return_value = False
        MockMethod.return_value.exec.return_value = QDialog.Rejected

        controller.show_export_dialog()

    MockMethod.return_value.sign_out_requested.connect.assert_called_once_with(controller.sign_out_of_caltopo)


def test_sign_out_delegates_to_the_caltopo_controller(controller):
    with patch(
        "core.controllers.images.viewer.exports.UnifiedMapExportController.CalTopoExportController"
    ) as MockCalTopo:
        MockCalTopo.return_value.sign_out_of_caltopo.return_value = True
        assert controller.sign_out_of_caltopo() is True
    MockCalTopo.return_value.sign_out_of_caltopo.assert_called_once()
