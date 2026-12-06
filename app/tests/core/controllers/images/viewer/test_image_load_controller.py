"""Tests for ImageLoadController overlay handling."""

from unittest.mock import MagicMock

from core.controllers.images.viewer.image.ImageLoadController import ImageLoadController


def _controller():
    parent = MagicMock()
    parent.main_image.getZoom.return_value = 2.5
    parent.showOverlayToggle.isChecked.return_value = True
    controller = ImageLoadController(parent)
    return controller, parent


def _image_service():
    svc = MagicMock()
    svc.get_camera_yaw.return_value = 90.0
    svc.get_average_gsd.return_value = 3.2
    return svc


def test_update_overlay_refreshes_scale_bar_on_load():
    """The scale bar must be refreshed at load with the current zoom, so it
    appears without the user having to manually rescale (regression: it was
    only updated on a zoomChanged signal that often does not fire)."""
    controller, parent = _controller()

    controller._update_overlay(_image_service())

    parent._update_scale_bar.assert_called_once_with(2.5)
    parent.overlay.rotate_north_icon.assert_called_once()
    parent.overlay.update_visibility.assert_called_once()
    parent.overlay._place_overlay.assert_called()


def test_update_overlay_skips_scale_bar_when_no_image():
    """No scale-bar refresh is attempted when there is no main image."""
    controller, parent = _controller()
    parent.main_image = None

    controller._update_overlay(_image_service())

    parent._update_scale_bar.assert_not_called()


# --------------------------------------------------------------------------- #
#  _apply_pending_view_zoom: the load pipeline's final step, consuming the    #
#  zoom the initiating navigation requested (Viewer.request_zoom_after_load)  #
# --------------------------------------------------------------------------- #

def test_apply_pending_view_zoom_invokes_the_consumed_request():
    controller, parent = _controller()
    parent.current_image = 4
    apply_zoom = MagicMock()
    parent.take_pending_view_zoom = MagicMock(return_value=apply_zoom)

    controller._apply_pending_view_zoom()

    parent.take_pending_view_zoom.assert_called_once_with(4)
    apply_zoom.assert_called_once_with()


def test_applied_zoom_logs_nothing():
    """Success path: no log line, at any level. One per gallery AOI click."""
    controller, parent = _controller()
    parent.current_image = 4
    parent.main_image.zoomStack = [object()]        # the zoom took effect
    parent.take_pending_view_zoom = MagicMock(return_value=MagicMock())
    controller.logger = MagicMock()

    controller._apply_pending_view_zoom()

    controller.logger.warning.assert_not_called()
    controller.logger.debug.assert_not_called()
    controller.logger.info.assert_not_called()


def test_unzoomed_landing_logs_nothing():
    """Nor when the requested zoom declined: the guards are silent by design."""
    controller, parent = _controller()
    parent.current_image = 4
    parent.main_image.zoomStack = []                # the zoom did NOT take
    parent.take_pending_view_zoom = MagicMock(return_value=MagicMock())
    controller.logger = MagicMock()

    controller._apply_pending_view_zoom()

    controller.logger.warning.assert_not_called()


def test_apply_pending_view_zoom_noop_when_nothing_pending():
    controller, parent = _controller()
    parent.take_pending_view_zoom = MagicMock(return_value=None)

    controller._apply_pending_view_zoom()  # nothing to invoke, no error


def test_apply_pending_view_zoom_contains_request_failures():
    """A failing zoom callable must not fail the image load."""
    controller, parent = _controller()
    parent.take_pending_view_zoom = MagicMock(
        return_value=MagicMock(side_effect=RuntimeError("boom")))

    controller._apply_pending_view_zoom()  # logged, not raised


def test_apply_pending_view_zoom_requires_the_viewer_api():
    """A missing take_pending_view_zoom must raise loudly, not no-op.

    Silently skipping the consumption step would mean every requested zoom
    stops applying (gallery clicks land un-zoomed - the original field
    bug) with no error anywhere. The pipeline treats the Viewer API as a
    hard dependency.
    """
    import pytest
    controller, parent = _controller()
    del parent.take_pending_view_zoom  # MagicMock: removes the auto-attr

    with pytest.raises(AttributeError):
        controller._apply_pending_view_zoom()


def test_image_name_is_shown_with_the_full_name_on_hover():
    """The header clips the name, and video frames differ only in the tail
    ("..._262.5s.jpg") - the part that gets cut off is the part that
    identifies the image, so hovering has to give the whole name back."""
    controller, parent = _controller()
    name = 'DJI_20260815165537_0001_Z.MP4_262.5s.jpg'

    controller._show_image_name(name)

    parent.fileNameLabel.setText.assert_called_once_with(name)
    parent.fileNameLabel.setToolTip.assert_called_once_with(name)


# --------------------------------------------------------------------------- #
#  The AOI selection is told about every load, before the AOI list is built   #
# --------------------------------------------------------------------------- #

def test_load_reports_the_image_to_the_aoi_controller_before_listing_aois(tmp_path):
    """An AOI index only means something within one image. The load tells the
    AOI controller which image is coming (so a selection from another image
    is dropped) before the list is rebuilt and highlighted."""
    import numpy as np
    from unittest.mock import patch

    image_file = tmp_path / "frame.jpg"
    image_file.write_bytes(b"not decoded: ImageService is patched")
    controller, parent = _controller()
    parent.main_image._is_destroyed = False
    parent.current_image = 1
    parent.images = [
        {"path": "unused.jpg", "name": "unused.jpg", "areas_of_interest": [], "hidden": False},
        {"path": str(image_file), "name": "frame.jpg", "areas_of_interest": [{"center": (5, 5)}], "hidden": False},
    ]
    order = []
    parent.aoi_controller.on_image_loading.side_effect = lambda idx: order.append(("loading", idx))
    parent.aoi_controller.load_areas_of_interest.side_effect = lambda *a: order.append(("list", len(a[1])))
    pixels = np.zeros((10, 10, 3), dtype=np.uint8)

    with patch("core.controllers.images.viewer.image.ImageLoadController.ImageService") as service_cls, \
            patch.object(controller, "_apply_augmentations", return_value=pixels), \
            patch.object(controller, "_cache_image_array"), \
            patch.object(controller, "_update_metadata_displays"), \
            patch.object(controller, "_update_overlay"):
        service_cls.return_value.img_array = pixels
        controller.load_image()

    assert order == [("loading", 1), ("list", 1)]


def test_load_of_a_missing_file_still_drops_the_old_selection():
    """The previous image's AOIs are not the ones on screen either way."""
    controller, parent = _controller()
    parent.main_image._is_destroyed = False
    parent.current_image = 0
    parent.images = [{"path": "/nonexistent/frame.jpg", "name": "frame.jpg", "areas_of_interest": []}]

    controller.load_image()

    parent.aoi_controller.on_image_loading.assert_called_once_with(0)
    parent.aoi_controller.load_areas_of_interest.assert_not_called()
