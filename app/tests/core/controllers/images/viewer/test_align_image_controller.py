"""Tests for AlignImageController's estimate/heading wiring.

The controller seeds the Align Image dialog with the footprint estimate and the
camera heading used to build it, so the photo starts oriented to match the map.
"""

from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtWidgets import QApplication, QDialog

from core.controllers.images.viewer.AlignImageController import AlignImageController


_DIALOG = "core.controllers.images.viewer.AlignImageController.AlignImageDialog"
_CES = "core.controllers.images.viewer.AlignImageController.CoverageExtentService"


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


def _controller(image):
    parent = MagicMock()
    parent.images = [image]
    parent.current_image = 0
    parent.custom_agl_altitude_ft = None
    parent.use_terrain_elevation = True
    return AlignImageController(parent)


def test_get_estimated_corners_returns_service_yaw(app):
    """The heading the estimate used is returned alongside the corners."""
    controller = _controller({'path': 'x.jpg'})
    corners_in = [(1.0, 1.0), (1.0, 2.0), (2.0, 2.0), (2.0, 1.0)]
    with patch(_CES) as ces:
        service = ces.return_value
        service.get_image_fov_corners.return_value = corners_in
        service.last_camera_yaw = 42.0
        corners, yaw = controller._get_estimated_corners(
            {'path': 'x.jpg'}, {'latitude': 40.0, 'longitude': -105.0})

    assert yaw == 42.0
    assert len(corners) == 4


def test_get_estimated_corners_fallback_square_yaw_none(app):
    """A failed estimate falls back to a square and reports no heading."""
    controller = _controller({'path': 'x.jpg'})
    with patch(_CES) as ces:
        ces.return_value.get_image_fov_corners.side_effect = RuntimeError("boom")
        corners, yaw = controller._get_estimated_corners(
            {'path': 'x.jpg'}, {'latitude': 40.0, 'longitude': -105.0})

    assert yaw is None
    assert len(corners) == 4


def test_open_dialog_uses_camera_yaw_as_rotation(app):
    """Camera yaw from the estimate is passed as the dialog's rotation."""
    image = {'path': 'x.jpg', 'bearing': 12.0}
    controller = _controller(image)
    corners = [(1.0, 1.0), (1.0, 2.0), (2.0, 2.0), (2.0, 1.0)]
    with patch.object(controller, '_get_image_gps',
                      return_value={'latitude': 40.0, 'longitude': -105.0}), \
            patch.object(controller, '_get_estimated_corners',
                         return_value=(corners, 97.5)), \
            patch.object(controller, '_is_offline_only', return_value=False), \
            patch(_DIALOG) as dialog_cls:
        dialog_cls.return_value.exec.return_value = QDialog.DialogCode.Rejected
        controller.open_dialog()

    # AlignImageDialog(parent, image_path, estimated_corners, bearing, ...)
    args, _ = dialog_cls.call_args
    assert args[3] == pytest.approx(97.5)


def test_open_dialog_falls_back_to_bearing_when_no_yaw(app):
    """With no camera yaw available the image's bearing orients the photo."""
    image = {'path': 'x.jpg', 'bearing': 12.0}
    controller = _controller(image)
    corners = [(1.0, 1.0), (1.0, 2.0), (2.0, 2.0), (2.0, 1.0)]
    with patch.object(controller, '_get_image_gps',
                      return_value={'latitude': 40.0, 'longitude': -105.0}), \
            patch.object(controller, '_get_estimated_corners',
                         return_value=(corners, None)), \
            patch.object(controller, '_is_offline_only', return_value=False), \
            patch(_DIALOG) as dialog_cls:
        dialog_cls.return_value.exec.return_value = QDialog.DialogCode.Rejected
        controller.open_dialog()

    args, _ = dialog_cls.call_args
    assert args[3] == pytest.approx(12.0)


# ---------------------------------------------------------------------------
# saving the alignment
# ---------------------------------------------------------------------------

_CORNERS = [(1.0, 1.0), (1.0, 2.0), (2.0, 2.0), (2.0, 1.0)]


def test_saved_alignment_goes_through_the_shared_save_path(app):
    image = {'path': 'x.jpg'}
    controller = _controller(image)
    controller.parent.save_results.return_value = True

    with patch.object(controller, '_toast') as toast:
        controller._save_alignment(image, {'corners': _CORNERS, 'rotation': 5.0})

    controller.parent.save_results.assert_called_once()
    assert 'x.jpg' in controller.parent.save_results.call_args[0][0]
    assert image['fov_alignment']['rotation'] == 5.0
    toast.assert_called_once()


def test_alignment_is_not_announced_as_saved_when_the_write_failed(app):
    """The unguarded save here raised into the app's excepthook; and a failed
    write must not be followed by "Image alignment saved"."""
    image = {'path': 'x.jpg'}
    controller = _controller(image)
    controller.parent.save_results.return_value = False

    with patch.object(controller, '_toast') as toast:
        controller._save_alignment(image, {'corners': _CORNERS, 'rotation': 5.0})

    # Still applied for this session; the save path reported the failure.
    assert image['fov_alignment']['corners'] == [tuple(c) for c in _CORNERS]
    toast.assert_not_called()
