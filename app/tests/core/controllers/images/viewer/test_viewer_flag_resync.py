"""Tests for Viewer._load_images keeping the flagged-AOI index in step.

Regression coverage for flags landing on the wrong image: the flagged index
is keyed by image position and was built before images with a missing file
were dropped from the list ("Continue Anyway"), so every image after a
missing one showed, filtered and exported another image's flags.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from core.controllers.images.viewer.Viewer import Viewer


def _image(path, flags):
    return {
        "path": str(path),
        "areas_of_interest": [
            {"center": (10 * i, 10), "radius": 5, "area": 20, "flagged": flagged}
            for i, flagged in enumerate(flags)
        ],
    }


def _aoi_controller(images):
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        parent = MagicMock()
        parent.is_thermal = False
        parent.images = images
        controller = AOIController(parent)
    controller.initialize_from_xml(images)
    return controller


def test_flags_follow_their_images_when_a_missing_file_is_dropped(tmp_path):
    present_a = tmp_path / "a.jpg"
    present_c = tmp_path / "c.jpg"
    present_a.write_bytes(b"x")
    present_c.write_bytes(b"x")
    images = [
        _image(present_a, [False, False]),
        _image(tmp_path / "missing.jpg", [False]),
        _image(present_c, [False, True]),          # the only flagged AOI
    ]
    controller = _aoi_controller(images)
    assert controller.flagged_aois == {2: {1}}     # numbering of the full list
    viewer = SimpleNamespace(images=list(images), aoi_controller=controller)

    Viewer._load_images(viewer)

    assert [img["name"] for img in viewer.images] == ["a.jpg", "c.jpg"]
    assert controller.flagged_aois == {1: {1}}     # c.jpg is image 1 now

    # The flagged-only filter and the exports read this index.
    controller.filter_flagged_only = True
    shown = controller.filter_aois_with_indices(
        list(enumerate(viewer.images[1]["areas_of_interest"])), 1)
    assert [idx for idx, _ in shown] == [1]
    assert controller.filter_aois_with_indices(
        list(enumerate(viewer.images[0]["areas_of_interest"])), 0) == []


def test_index_unchanged_when_no_file_is_missing(tmp_path):
    paths = [tmp_path / name for name in ("a.jpg", "b.jpg")]
    for path in paths:
        path.write_bytes(b"x")
    images = [_image(paths[0], [True]), _image(paths[1], [False, True])]
    controller = _aoi_controller(images)
    viewer = SimpleNamespace(images=list(images), aoi_controller=controller)

    Viewer._load_images(viewer)

    assert len(viewer.images) == 2
    assert controller.flagged_aois == {0: {0}, 1: {1}}


def test_load_images_before_the_aoi_controller_exists(tmp_path):
    """_load_images must not depend on construction order."""
    path = tmp_path / "a.jpg"
    path.write_bytes(b"x")
    viewer = SimpleNamespace(images=[_image(path, [True])])

    Viewer._load_images(viewer)

    assert len(viewer.images) == 1
