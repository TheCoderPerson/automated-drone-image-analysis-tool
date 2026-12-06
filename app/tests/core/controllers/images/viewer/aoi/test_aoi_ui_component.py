"""Tests for how the AOI list applies selection and scroll state after a build.

Large lists are built in batches, so "highlight the selected AOI", "scroll to
it" and "go back to where the list was scrolled" cannot be applied by whoever
started the build: the rows do not exist yet. The caller records the intent
and AOIUIComponent._on_list_built consumes it once every row exists.

The rows themselves are stubbed; these tests are about the sequencing.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QListWidget

from core.controllers.images.viewer.aoi.AOIUIComponent import AOIUIComponent


def _aois(count):
    return [{"center": (i, i), "radius": 5, "area": 10} for i in range(count)]


@pytest.fixture
def component(qtbot):
    """An AOIUIComponent over a real QListWidget with row creation stubbed."""
    list_widget = QListWidget()
    qtbot.addWidget(list_widget)
    parent = SimpleNamespace(aoiListWidget=list_widget, current_image=0, images=[{}],
                             current_image_array=object())
    controller = SimpleNamespace(
        parent=parent,
        flagged_aois={},
        aoi_index_to_visible_index={},
        selected_aoi_index=-1,
        sort_aois_with_indices=lambda aois: list(enumerate(aois)),
        filter_aois_with_indices=lambda aois, img_idx: aois,
    )
    ui = AOIUIComponent(controller)
    # Each row is a distinct stand-in object, in creation order.
    ui._create_aoi_container = MagicMock(side_effect=lambda *args, **kwargs: MagicMock(name="row"))
    ui._update_count_label = MagicMock()
    ui._show_progress_widget = MagicMock()
    ui._update_progress_widget = MagicMock()
    ui._remove_progress_widget = MagicMock()
    ui.update_aoi_selection_style = MagicMock()
    ui.scroll_to_aoi = MagicMock()
    ui.set_scroll_position = MagicMock()
    yield ui
    ui.batch_timer.stop()


def _finish_batches(ui):
    """Run the batched build to completion without waiting on its timer."""
    ui.batch_timer.stop()
    while ui.is_building():
        ui._process_next_batch()


def test_small_list_is_built_immediately(component):
    component.load_areas_of_interest(None, _aois(5))

    assert not component.is_building()
    assert len(component.aoi_containers) == 5


def test_rebuild_restores_highlight_of_selected_aoi(component):
    component.aoi_controller.selected_aoi_index = 3

    component.load_areas_of_interest(None, _aois(5))

    component.update_aoi_selection_style.assert_called_once_with(component.aoi_containers[3], True)


def test_rebuild_highlights_selected_aoi_at_its_sorted_position(component):
    # Sorted so that AOI 3 is shown first.
    component.aoi_controller.sort_aois_with_indices = lambda aois: list(reversed(list(enumerate(aois))))
    component.aoi_controller.selected_aoi_index = 3

    component.load_areas_of_interest(None, _aois(4))

    component.update_aoi_selection_style.assert_called_once_with(component.aoi_containers[0], True)


def test_no_highlight_when_selected_aoi_is_filtered_out(component):
    component.aoi_controller.filter_aois_with_indices = lambda aois, img_idx: aois[:2]
    component.aoi_controller.selected_aoi_index = 3

    component.load_areas_of_interest(None, _aois(5))

    component.update_aoi_selection_style.assert_not_called()


def test_scroll_position_is_restored_after_a_small_rebuild(component):
    component.load_areas_of_interest(None, _aois(5), restore_scroll_position=120)

    component.set_scroll_position.assert_called_once_with(120)


def test_plain_load_does_not_touch_scroll_position(component):
    component.load_areas_of_interest(None, _aois(5))

    component.set_scroll_position.assert_not_called()
    component.scroll_to_aoi.assert_not_called()


def test_large_list_restores_scroll_only_once_every_row_exists(component):
    component.load_areas_of_interest(None, _aois(150), restore_scroll_position=900)

    # Still building: restoring now would clamp to a list that is too short.
    assert component.is_building()
    component.set_scroll_position.assert_not_called()

    _finish_batches(component)

    assert len(component.aoi_containers) == 150
    component.set_scroll_position.assert_called_once_with(900)


def test_large_list_highlights_and_reveals_selection_when_build_ends(component):
    component.aoi_controller.selected_aoi_index = 140
    component.load_areas_of_interest(None, _aois(150))
    component._process_next_batch()                     # rows 0-49 exist, 140 does not

    component.request_reveal_selection()

    component.scroll_to_aoi.assert_not_called()
    component.update_aoi_selection_style.assert_not_called()

    _finish_batches(component)

    component.update_aoi_selection_style.assert_called_once_with(component.aoi_containers[140], True)
    component.scroll_to_aoi.assert_called_once_with(140)


def test_reveal_takes_precedence_over_restoring_scroll(component):
    component.aoi_controller.selected_aoi_index = 120
    component.load_areas_of_interest(None, _aois(150), restore_scroll_position=40)
    component.request_reveal_selection()

    _finish_batches(component)

    component.scroll_to_aoi.assert_called_once_with(120)
    component.set_scroll_position.assert_not_called()


def test_reveal_is_applied_at_once_when_list_is_complete(component):
    component.aoi_controller.selected_aoi_index = 2
    component.load_areas_of_interest(None, _aois(5))
    component.update_aoi_selection_style.reset_mock()

    component.request_reveal_selection()

    component.scroll_to_aoi.assert_called_once_with(2)


def test_new_build_supersedes_pending_requests(component):
    component.aoi_controller.selected_aoi_index = 120
    component.load_areas_of_interest(None, _aois(150), restore_scroll_position=40)
    component.request_reveal_selection()

    # The user moves to another image before the first build finishes.
    component.aoi_controller.selected_aoi_index = -1
    component.load_areas_of_interest(None, _aois(3))

    assert not component.is_building()
    assert len(component.aoi_containers) == 3
    component.scroll_to_aoi.assert_not_called()
    component.set_scroll_position.assert_not_called()


def test_requests_are_consumed_once(component):
    component.aoi_controller.selected_aoi_index = 1
    component.load_areas_of_interest(None, _aois(5), restore_scroll_position=60)
    component.set_scroll_position.reset_mock()

    component._on_list_built()

    component.set_scroll_position.assert_not_called()
    component.scroll_to_aoi.assert_not_called()


def test_refresh_keeps_selection_and_returns_to_scroll_position(component):
    aois = _aois(6)
    component.aoi_controller.parent.images = [{"areas_of_interest": aois}]
    component.aoi_controller.selected_aoi_index = 4
    component.get_scroll_position = MagicMock(return_value=75)

    component.refresh_aoi_display()

    assert component.aoi_controller.selected_aoi_index == 4
    component.update_aoi_selection_style.assert_called_once_with(component.aoi_containers[4], True)
    component.set_scroll_position.assert_called_once_with(75)
