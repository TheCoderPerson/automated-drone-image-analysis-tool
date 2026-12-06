"""Tests for the gallery's colour pass over results that carry no AOI colours.

Results written without stored colours (older runs, hand-drawn AOIs) make the
gallery calculate each AOI's colour from the source image. It built one
AOIService per image and kept them all, each holding its fully decoded frame:
opening such a results file loaded every source image into memory, and did so
again on every open because nothing was stored.
"""

import gc
import weakref
import xml.etree.ElementTree as ET
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from PIL import Image

from core.services.XmlService import XmlService
from core.services.image.AOIService import AOIService

_MODEL = "core.controllers.images.viewer.gallery.AOIGalleryModel"
_GALLERY = "core.controllers.images.viewer.gallery.GalleryController"

_COLOURS = {"a.jpg": (200, 30, 30), "b.jpg": (30, 200, 30), "c.jpg": (30, 30, 200)}


def _results(tmp_path, with_colours=False):
    """Three solid-colour images x two detections; returns (xml_path, XmlService)."""
    root = ET.Element("data")
    ET.SubElement(root, "settings", {"thermal": "False"})
    images_xml = ET.SubElement(root, "images")
    number = 1
    for name, rgb in _COLOURS.items():
        Image.fromarray(np.full((60, 80, 3), rgb, dtype=np.uint8)).save(tmp_path / name, quality=95)
        image_xml = ET.SubElement(images_xml, "image", {"path": str(tmp_path / name), "hidden": "False"})
        for x in (20, 50):
            attributes = {"center": f"({x}, 30)", "radius": "6", "area": "100.0", "number": str(number)}
            if with_colours:
                attributes.update(color_rgb="(255, 0, 0)", color_hex="#ff0000", color_hue="0")
            ET.SubElement(image_xml, "areas_of_interest", attributes)
            number += 1
    xml_path = tmp_path / "ADIAT_Data.xml"
    ET.ElementTree(root).write(xml_path)
    return xml_path, XmlService(str(xml_path))


@pytest.fixture
def model(app):
    with patch(f"{_MODEL}.ThumbnailLoader"):
        from core.controllers.images.viewer.gallery.AOIGalleryModel import AOIGalleryModel
        gallery_model = AOIGalleryModel()
    yield gallery_model
    gallery_model.thumbnail_loader = None
    gallery_model.viewer = None


def _hue_is(color_info, expected):
    """JPEG rounding moves a solid colour's hue by a degree at most."""
    return color_info is not None and abs(color_info["hue_degrees"] - expected) <= 3


def _attach(model, service, current_image=None, current_array=None):
    viewer = MagicMock()
    viewer.images = service.get_images()
    viewer.current_image = current_image
    viewer.current_image_array = current_array
    model.viewer = viewer
    return viewer


def _items(viewer):
    return [(image_idx, aoi_idx, aoi)
            for image_idx, image in enumerate(viewer.images)
            for aoi_idx, aoi in enumerate(image["areas_of_interest"])]


class _TrackedAOIService(AOIService):
    """Real AOIService that records each instance, weakly, and its arguments."""

    made = []

    def __init__(self, image, img_array=None, image_service=None):
        super().__init__(image, img_array=img_array, image_service=image_service)
        _TrackedAOIService.made.append((weakref.ref(self), image["path"], img_array))


@pytest.fixture
def tracked():
    _TrackedAOIService.made = []
    with patch(f"{_MODEL}.AOIService", _TrackedAOIService):
        yield _TrackedAOIService.made


def test_no_decoded_image_is_kept_after_the_colour_pass(model, tracked, tmp_path):
    _xml_path, service = _results(tmp_path)
    viewer = _attach(model, service)

    model.set_aoi_items(_items(viewer))

    gc.collect()
    assert len(tracked) == 3
    assert [ref() for ref, _path, _array in tracked] == [None, None, None]
    assert not hasattr(model, "_aoi_service_cache")


def test_each_image_is_read_once_whatever_the_item_order(model, tracked, tmp_path):
    """The gallery hands the model sorted items; one image's AOIs need not be adjacent."""
    _xml_path, service = _results(tmp_path)
    viewer = _attach(model, service)
    items = _items(viewer)
    interleaved = items[0::2] + items[1::2]

    model.set_aoi_items(interleaved)

    assert sorted(path for _ref, path, _array in tracked) == sorted(str(tmp_path / n) for n in _COLOURS)


def test_calculated_colours_are_stored_with_the_aois(model, tracked, tmp_path):
    xml_path, service = _results(tmp_path)
    viewer = _attach(model, service)

    model.set_aoi_items(_items(viewer))

    colours = [aoi["color_info"] for image in viewer.images for aoi in image["areas_of_interest"]]
    expected = [0, 0, 120, 120, 240, 240]                    # red, green, blue images
    assert all(_hue_is(colour, hue) for colour, hue in zip(colours, expected))
    assert _hue_is(model._get_color_info(2, 1), 240)
    assert model.take_stored_color_count() == 6
    assert model.take_stored_color_count() == 0

    # They are in the document in the analysis' own format: a save and a
    # reload give them back - with the measured average, which colour
    # filtering uses to tell a grey or white AOI from a coloured one.
    service.save_xml_file(str(xml_path))
    reloaded = XmlService(str(xml_path)).get_images()
    assert [aoi["color_info"] for image in reloaded for aoi in image["areas_of_interest"]] == [
        {"rgb": aoi["color_info"]["rgb"], "hex": aoi["color_info"]["hex"],
         "hue_degrees": float(aoi["color_info"]["hue_degrees"]),
         "avg_rgb": aoi["color_info"]["avg_rgb"]}
        for image in viewer.images for aoi in image["areas_of_interest"]]


def test_a_second_gallery_load_reads_no_image(model, tracked, tmp_path):
    """Every reload used to calculate every missing colour again."""
    _xml_path, service = _results(tmp_path)
    viewer = _attach(model, service)
    model.set_aoi_items(_items(viewer))
    tracked.clear()

    model.set_aoi_items(_items(viewer))

    assert tracked == []
    assert _hue_is(model._get_color_info(1, 0), 120)


def test_the_image_on_screen_is_not_decoded_again(model, tracked, tmp_path):
    _xml_path, service = _results(tmp_path)
    on_screen = np.full((60, 80, 3), (30, 200, 30), dtype=np.uint8)
    viewer = _attach(model, service, current_image=1, current_array=on_screen)

    model.set_aoi_items(_items(viewer))

    arrays = {path: array for _ref, path, array in tracked}
    assert arrays[str(tmp_path / "b.jpg")] is on_screen
    assert arrays[str(tmp_path / "a.jpg")] is None
    assert _hue_is(viewer.images[1]["areas_of_interest"][0]["color_info"], 120)


def test_results_with_stored_colours_are_left_alone(model, tracked, tmp_path):
    """Current-format results: nothing is read, nothing is written."""
    _xml_path, service = _results(tmp_path, with_colours=True)
    viewer = _attach(model, service)
    before = ET.tostring(service.xml.getroot())

    model.set_aoi_items(_items(viewer))

    assert tracked == []
    assert model.take_stored_color_count() == 0
    assert ET.tostring(service.xml.getroot()) == before
    assert model._get_color_info(0, 0)["hex"] == "#ff0000"


def test_an_image_that_cannot_be_read_is_skipped(model, tmp_path):
    _xml_path, service = _results(tmp_path)
    viewer = _attach(model, service)
    (tmp_path / "b.jpg").unlink()

    model.set_aoi_items(_items(viewer))

    assert model._get_color_info(1, 0) is None
    assert "color_info" not in viewer.images[1]["areas_of_interest"][0]
    assert _hue_is(model._get_color_info(0, 0), 0)
    assert _hue_is(model._get_color_info(2, 0), 240)
    assert model.take_stored_color_count() == 4


# ---------------------------------------------------------------------------
# The gallery saves what the pass stored
# ---------------------------------------------------------------------------

@pytest.fixture
def controller():
    parent = MagicMock()
    parent.images = []
    parent.alternative_cache_dir = None
    parent.xml_path = None
    parent.gallery_mode = False
    with patch(f"{_GALLERY}.GalleryUIComponent"), patch(f"{_GALLERY}.AOIGalleryModel"):
        from core.controllers.images.viewer.gallery.GalleryController import GalleryController
        return GalleryController(parent)


def test_calculated_colours_are_saved_once_the_gallery_has_loaded(controller):
    controller.model.take_stored_color_count.return_value = 6
    controller.model.aoi_items = []

    controller._on_color_calc_complete()

    # Best-effort, like the other load-time backfills: logged on failure, no dialog.
    controller.parent.save_results.assert_called_once_with(
        "storing calculated AOI colours", notify=False)


def test_nothing_is_saved_when_no_colour_had_to_be_calculated(controller):
    controller.model.take_stored_color_count.return_value = 0
    controller.model.aoi_items = []

    controller._on_color_calc_complete()

    controller.parent.save_results.assert_not_called()
