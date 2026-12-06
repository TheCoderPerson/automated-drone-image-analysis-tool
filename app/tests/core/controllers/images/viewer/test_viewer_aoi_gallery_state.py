"""Viewer-level glue for AOI flags and the gallery.

The Viewer itself is not constructed (it needs a full results folder); its
methods are run against stand-ins, as other viewer suites do.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from core.controllers.images.viewer.Viewer import Viewer


def _image(path, flagged=()):
    return {
        'path': str(path),
        'areas_of_interest': [
            {'center': (10, 10), 'radius': 5, 'area': 20, 'flagged': index in flagged}
            for index in range(2)
        ],
    }


def _aoi_controller(parent):
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        return AOIController(parent)


def test_flags_follow_their_image_when_a_missing_file_is_dropped(tmp_path):
    # Three images in the results file; the first one's file is gone.
    present_a = tmp_path / "DJI_0002.JPG"
    present_b = tmp_path / "DJI_0003.JPG"
    present_a.write_bytes(b"x")
    present_b.write_bytes(b"x")
    viewer = MagicMock()
    viewer.images = [
        _image(tmp_path / "DJI_0001.JPG"),
        _image(present_a),
        _image(present_b, flagged={1}),
    ]
    viewer.aoi_controller = _aoi_controller(viewer)
    # As Viewer.__init__ does: flags are read before the image list is validated.
    viewer.aoi_controller.initialize_from_xml(viewer.images)
    assert viewer.aoi_controller.flagged_aois == {2: {1}}

    Viewer._load_images(viewer)

    assert [image['name'] for image in viewer.images] == ["DJI_0002.JPG", "DJI_0003.JPG"]
    # The flagged AOI's image is now index 1. Exports read this index.
    assert viewer.aoi_controller.flagged_aois == {1: {1}}


def test_flag_index_unchanged_when_every_file_is_present(tmp_path):
    paths = [tmp_path / f"DJI_000{n}.JPG" for n in (1, 2)]
    for path in paths:
        path.write_bytes(b"x")
    viewer = MagicMock()
    viewer.images = [_image(paths[0], flagged={0}), _image(paths[1], flagged={1})]
    viewer.aoi_controller = _aoi_controller(viewer)
    viewer.aoi_controller.initialize_from_xml(viewer.images)

    Viewer._load_images(viewer)

    assert viewer.aoi_controller.flagged_aois == {0: {0}, 1: {1}}


def test_load_images_before_controllers_exist(tmp_path):
    present = tmp_path / "DJI_0001.JPG"
    present.write_bytes(b"x")
    viewer = SimpleNamespace(images=[_image(present), _image(tmp_path / "missing.JPG")])

    Viewer._load_images(viewer)

    assert len(viewer.images) == 1


def test_closing_the_viewer_saves_gallery_width_and_stops_gallery_timers():
    viewer = MagicMock()
    viewer._save_splitter_position = lambda: Viewer._save_splitter_position(viewer)
    calls = MagicMock()
    calls.attach_mock(viewer.gallery_controller.save_splitter_position, 'save')
    calls.attach_mock(viewer.gallery_controller.clear_cache, 'clear')
    event = MagicMock()

    Viewer.closeEvent(viewer, event)

    viewer.gallery_controller.save_splitter_position.assert_called_once_with(viewer.image_gallery_splitter)
    # Saved while the gallery is still intact.
    assert [call[0] for call in calls.mock_calls] == ['save', 'clear']
    viewer.gallery_controller.ui_component.cleanup.assert_called_once()
    event.accept.assert_called_once()
