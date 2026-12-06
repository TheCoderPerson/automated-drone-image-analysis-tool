"""Tests for Viewer._load_images: review state after missing images are dropped.

"Continue Anyway" in the missing-image prompt opens the results without the
images whose files could not be found. The flag index was built before those
images were dropped, so every flag after a dropped image was shown - and
exported - on the next image's AOI.

Viewer._load_images is exercised unbound on a stand-in (the real __init__ is
too heavy), over a real results file and the real AOIController.
"""

import inspect
import xml.etree.ElementTree as ET
from unittest.mock import MagicMock, patch

import pytest

from core.controllers.images.viewer.Viewer import Viewer
from core.services.XmlService import XmlService


def _write_results(tmp_path, present, flagged=(), hidden=()):
    """Four images x three AOIs (numbers 1..12); only *present* files exist."""
    root = ET.Element("data")
    ET.SubElement(root, "settings")
    images_xml = ET.SubElement(root, "images")
    number = 1
    for i in range(4):
        name = f"img_{i}.jpg"
        if name in present:
            (tmp_path / name).write_bytes(b"jpeg")
        image_xml = ET.SubElement(images_xml, "image", {
            "path": str(tmp_path / name), "hidden": str(name in hidden)})
        for a in range(3):
            ET.SubElement(image_xml, "areas_of_interest", {
                "center": f"({10 * a}, 10)", "radius": "3", "area": "9",
                "number": str(number), "flagged": str((i, a) in flagged)})
            number += 1
    xml_path = tmp_path / "ADIAT_Data.xml"
    ET.ElementTree(root).write(xml_path)
    return xml_path


@pytest.fixture
def loaded(tmp_path):
    """Stand-in viewer after _load_images, with img_1.jpg missing on disk.

    The reviewer had flagged AOI #8 (img_2.jpg, second AOI) and hidden
    img_1.jpg and img_3.jpg.
    """
    xml_path = _write_results(
        tmp_path,
        present={"img_0.jpg", "img_2.jpg", "img_3.jpg"},
        flagged={(2, 1)},
        hidden={"img_1.jpg", "img_3.jpg"},
    )
    viewer = MagicMock()
    viewer.tr = lambda text: text
    viewer.gallery_mode = False
    viewer.xml_service = XmlService(str(xml_path))
    viewer.xml_path = str(xml_path)
    viewer.images = viewer.xml_service.get_images()
    viewer.save_results = lambda operation, notify=True: (
        viewer.xml_service.save_xml_file(viewer.xml_path) or True)
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        viewer.aoi_controller = AOIController(viewer)

    Viewer._load_images(viewer)
    return viewer


def _flagged_numbers(viewer):
    """AOI numbers the index-keyed flag map points at (what exports read)."""
    return sorted(
        viewer.images[image_idx]["areas_of_interest"][aoi_idx]["number"]
        for image_idx, aoi_indices in viewer.aoi_controller.flagged_aois.items()
        for aoi_idx in aoi_indices
    )


def test_missing_images_are_dropped_from_the_viewer_list(loaded):
    assert [image["name"] for image in loaded.images] == ["img_0.jpg", "img_2.jpg", "img_3.jpg"]


def test_flags_stay_on_the_aois_they_were_saved_on(loaded):
    """Before: the flag on AOI #8 (img_2) was attributed to AOI #11 (img_3)."""
    assert loaded.aoi_controller.flagged_aois == {1: {1}}
    assert _flagged_numbers(loaded) == [8]
    assert loaded.images[1]["name"] == "img_2.jpg"


def test_hidden_count_covers_only_the_images_in_the_viewer(loaded):
    """img_1.jpg is hidden but not in the viewer; "Skip Hidden (n)" counts img_3 only."""
    assert loaded.hidden_image_count == 1
    assert loaded.skipHidden.setText.call_args[0][0] == "Skip Hidden (1) "


def test_a_later_flag_change_lands_on_the_right_aoi_on_disk(loaded):
    """Unflag #8 and flag #10 after the load; the file must show exactly that,
    and the dropped image's entry must come through unchanged."""
    loaded.current_image = 1
    loaded.aoi_controller.toggle_aoi_flag_by_index(1)      # AOI #8 off
    loaded.current_image = 2
    loaded.aoi_controller.toggle_aoi_flag_by_index(0)      # AOI #10 on

    on_disk = XmlService(loaded.xml_path).get_images()
    flags = {aoi["number"]: aoi["flagged"] for image in on_disk for aoi in image["areas_of_interest"]}
    assert [number for number, flagged in flags.items() if flagged] == [10]
    assert len(on_disk) == 4                                # img_1's entry is still there
    assert [aoi["number"] for aoi in on_disk[1]["areas_of_interest"]] == [4, 5, 6]
    assert _flagged_numbers(loaded) == [10]


def test_nothing_missing_indexes_flags_as_before(tmp_path):
    xml_path = _write_results(
        tmp_path, present={f"img_{i}.jpg" for i in range(4)}, flagged={(0, 0), (2, 1)})
    viewer = MagicMock()
    viewer.tr = lambda text: text
    viewer.images = XmlService(str(xml_path)).get_images()
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        viewer.aoi_controller = AOIController(viewer)

    Viewer._load_images(viewer)

    assert viewer.aoi_controller.flagged_aois == {0: {0}, 2: {1}}


def test_flags_are_only_indexed_after_missing_images_are_dropped():
    """The index must not be built in __init__ ahead of _load_images again."""
    assert "initialize_from_xml" not in inspect.getsource(Viewer.__init__)
    assert "initialize_from_xml" in inspect.getsource(Viewer._load_images)
