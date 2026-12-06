"""pytest-qt tests for AOIUIComponent: the single-image AOI list.

These run the real component against a real QListWidget, driven by the real
AOIController, with only the surrounding Viewer replaced by a small stand-in.
"""

import numpy as np
import pytest
from unittest.mock import MagicMock
from PySide6.QtWidgets import QLabel, QListWidget

SELECTED_STYLE = "rgba(255, 0, 255, 40)"


class _FakeViewer:
    """Just enough of Viewer for AOIUIComponent + AOIController."""

    def __init__(self, images):
        self.images = images
        self.current_image = 0
        self.is_thermal = False
        self.temperature_unit = "C"
        self.gallery_mode = False
        self.settings = {"identifier_color": [255, 0, 255]}
        self.aoiListWidget = QListWidget()
        self.areaCountLabel = QLabel()
        self.current_image_array = np.zeros((200, 200, 3), dtype=np.uint8)
        self.xml_service = MagicMock()
        self.xml_path = "results.xml"
        self.status_controller = MagicMock()
        self.gps_map_controller = MagicMock()
        self.gps_map_controller.map_dialog = None

    def crop_image(self, img, x0, y0, x1, y1):
        return img[max(0, y0):max(1, y1), max(0, x0):max(1, x1)]


def _aoi(center, area, **extra):
    aoi = {
        "center": center,
        "radius": 8,
        "area": area,
        "color_info": {"rgb": (255, 0, 0), "hex": "#ff0000", "hue_degrees": 0.0, "avg_rgb": (200, 20, 20)},
    }
    aoi.update(extra)
    return aoi


@pytest.fixture
def viewer(qtbot):
    aois = [
        _aoi((50, 50), 10, number=1),
        _aoi((120, 120), 900, number=2),
        _aoi((160, 60), 400, number=3),
    ]
    fake = _FakeViewer([
        {"areas_of_interest": aois},
        {"areas_of_interest": [_aoi((30, 30), 20, number=4), _aoi((90, 90), 30, number=5)]},
    ])
    qtbot.addWidget(fake.aoiListWidget)
    qtbot.addWidget(fake.areaCountLabel)
    return fake


@pytest.fixture
def controller(viewer):
    from core.controllers.images.viewer.aoi.AOIController import AOIController
    ctrl = AOIController(viewer)
    viewer.aoi_controller = ctrl
    ctrl.ui_component.refresh_aoi_display()
    return ctrl


def _highlighted(controller):
    """Original AOI indices of the containers drawn as selected."""
    return [
        container.property("aoi_index")
        for container in controller.ui_component.aoi_containers
        if SELECTED_STYLE in container.styleSheet()
    ]


def test_list_shows_every_aoi(controller, viewer):
    assert len(controller.ui_component.aoi_containers) == 3
    assert viewer.areaCountLabel.text() == "3 Areas of Interest"
    assert _highlighted(controller) == []


def test_highlight_survives_a_refresh(controller):
    """Regression: flagging or commenting any AOI rebuilt the list and the
    selected AOI lost its highlight while staying selected."""
    controller.select_aoi(0, 0)
    assert _highlighted(controller) == [0]

    controller.toggle_aoi_flag_by_index(1)  # triggers refresh_aoi_display

    assert controller.selected_aoi_index == 0
    assert _highlighted(controller) == [0]


def test_highlight_follows_the_aoi_when_sorting_moves_it(controller):
    controller.select_aoi(0, 0)

    controller.sort_method = "area_desc"  # AOI 0 (smallest) moves to the end
    controller.ui_component.refresh_aoi_display()

    assert controller.aoi_index_to_visible_index[0] == 2
    assert _highlighted(controller) == [0]
    assert SELECTED_STYLE in controller.ui_component.aoi_containers[2].styleSheet()


def test_selection_is_dropped_when_a_filter_hides_the_selected_aoi(controller, viewer):
    """Regression: a filtered-out AOI stayed selected, so the F key flagged
    an AOI that was no longer on screen."""
    aois = viewer.images[0]["areas_of_interest"]
    controller.select_aoi(0, 0)

    controller.filter_area_min = 100.0  # hides AOI 0 (10 px)
    controller.ui_component.refresh_aoi_display()

    assert viewer.areaCountLabel.text() == "2 of 3 Areas"
    assert 0 not in controller.aoi_index_to_visible_index
    assert controller.selected_aoi_index == -1
    assert _highlighted(controller) == []

    controller.toggle_aoi_flag()  # the F key
    assert not aois[0].get("flagged", False)
    viewer.xml_service.save_xml_file.assert_not_called()


def test_selection_is_kept_when_the_filter_still_shows_it(controller):
    controller.select_aoi(1, 1)

    controller.filter_area_min = 100.0  # AOI 1 (900 px) stays
    controller.ui_component.refresh_aoi_display()

    assert controller.selected_aoi_index == 1
    assert _highlighted(controller) == [1]


def test_unflagging_under_flagged_only_filter_clears_the_selection(controller, viewer):
    """The AOI leaves the list when its flag goes; a second F must not
    silently re-flag something no longer shown."""
    aois = viewer.images[0]["areas_of_interest"]
    controller.select_aoi(2, 2)
    controller.toggle_aoi_flag()
    assert aois[2]["flagged"] is True

    controller.filter_flagged_only = True
    controller.ui_component.refresh_aoi_display()
    assert controller.selected_aoi_index == 2
    assert _highlighted(controller) == [2]

    controller.toggle_aoi_flag()  # unflag: AOI 2 is filtered out now
    assert aois[2]["flagged"] is False
    assert controller.selected_aoi_index == -1

    controller.toggle_aoi_flag()  # nothing selected: no effect
    assert aois[2]["flagged"] is False


def test_new_image_starts_with_nothing_highlighted(controller, viewer):
    """Regression: the selected index carried over to the next image and
    would have highlighted (and flagged) the AOI sharing that index."""
    controller.select_aoi(1, 1)

    viewer.current_image = 1
    controller.on_image_loading(1)  # what ImageLoadController does on load
    controller.load_areas_of_interest(viewer.current_image_array, viewer.images[1]["areas_of_interest"])

    assert len(controller.ui_component.aoi_containers) == 2
    assert controller.selected_aoi_index == -1
    assert _highlighted(controller) == []


def test_clicking_a_container_selects_and_highlights_it(controller, qtbot):
    from PySide6.QtCore import Qt
    controller.ui_component.aoi_containers[1].show()

    qtbot.mouseClick(controller.ui_component.aoi_containers[1], Qt.LeftButton)

    assert controller.selected_aoi_index == 1
    assert _highlighted(controller) == [1]


def _delete_icons(container):
    return [label for label in container.findChildren(QLabel) if label.toolTip() == "Delete this AOI"]


def test_delete_icon_only_on_reviewer_drawn_aois(qtbot):
    """Regression: any detection without a stored pixel list (every one over
    100 px after a reload) was offered for deletion."""
    from core.controllers.images.viewer.aoi.AOIController import AOIController
    detection = _aoi((50, 50), 400, contour=[[40, 40], [60, 40], [60, 60]])
    drawn = {"center": (120, 120), "radius": 8, "area": 134.0, "user_created": True}
    legacy_drawn = {"center": (160, 60), "radius": 8, "area": 134.0, "flagged": False}
    fake = _FakeViewer([{"areas_of_interest": [detection, drawn, legacy_drawn]}])
    qtbot.addWidget(fake.aoiListWidget)
    qtbot.addWidget(fake.areaCountLabel)
    ctrl = AOIController(fake)
    fake.aoi_controller = ctrl
    ctrl.ui_component.refresh_aoi_display()

    containers = ctrl.ui_component.aoi_containers
    assert [len(_delete_icons(c)) for c in containers] == [0, 1, 1]
