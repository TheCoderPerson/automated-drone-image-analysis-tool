"""Unit tests for GalleryController — focused on pure business logic."""

import pytest
from unittest.mock import MagicMock, patch


def _mock_parent():
    parent = MagicMock()
    parent.images = []
    parent.alternative_cache_dir = None
    parent.xml_path = None
    parent.gallery_mode = False
    return parent


@pytest.fixture
def controller():
    """GalleryController with UI and model mocked to avoid Qt side-effects."""
    with patch(
        "core.controllers.images.viewer.gallery.GalleryController.GalleryUIComponent"
    ), patch(
        "core.controllers.images.viewer.gallery.GalleryController.AOIGalleryModel"
    ):
        from core.controllers.images.viewer.gallery.GalleryController import GalleryController
        return GalleryController(_mock_parent())


def _aoi(center=(50, 50), area=100, **extra):
    a = {"center": center, "radius": 10, "area": area}
    a.update(extra)
    return a


# ---------------------------------------------------------------------------
# _calculate_hue_distance
# ---------------------------------------------------------------------------

def test_hue_distance_same(controller):
    assert controller._calculate_hue_distance(45, 45) == 0


def test_hue_distance_wraparound(controller):
    assert controller._calculate_hue_distance(350, 10) == 20


def test_hue_distance_max(controller):
    assert controller._calculate_hue_distance(0, 180) == 180


# ---------------------------------------------------------------------------
# _collect_all_aois
# ---------------------------------------------------------------------------

def test_collect_aois_empty_list(controller):
    controller.parent.images = []
    assert controller._collect_all_aois() == []


def test_collect_aois_flattens_across_images(controller):
    controller.parent.images = [
        {"areas_of_interest": [_aoi(), _aoi()]},
        {"areas_of_interest": [_aoi()]},
    ]
    result = controller._collect_all_aois()
    assert len(result) == 3
    # Tuples: (img_idx, aoi_idx, aoi_data)
    assert result[0][0] == 0 and result[0][1] == 0
    assert result[1][0] == 0 and result[1][1] == 1
    assert result[2][0] == 1 and result[2][1] == 0


def _hidden_and_visible_images():
    return [
        {"hidden": True, "areas_of_interest": [_aoi(number=1), _aoi(number=2)]},
        {"hidden": False, "areas_of_interest": [_aoi(number=3)]},
    ]


def test_collect_aois_leaves_out_hidden_images_when_skip_hidden_is_on(controller):
    """A hidden image is skipped by image navigation; its AOIs used to stay
    in the gallery, so the reviewer kept being handed work they had set
    aside. Indices still address the full image list."""
    controller.parent.images = _hidden_and_visible_images()
    controller.parent.show_hidden = False

    result = controller._collect_all_aois()

    assert [(img, aoi, data["number"]) for img, aoi, data in result] == [(1, 0, 3)]


def test_collect_aois_keeps_hidden_images_when_skip_hidden_is_off(controller):
    controller.parent.images = _hidden_and_visible_images()
    controller.parent.show_hidden = True

    assert len(controller._collect_all_aois()) == 3


def test_collect_aois_shows_everything_when_the_viewer_has_no_preference(controller):
    """A viewer stand-in without show_hidden keeps the old 'show all' result."""
    from types import SimpleNamespace
    controller.parent = SimpleNamespace(images=_hidden_and_visible_images())

    assert len(controller._collect_all_aois()) == 3


def test_collect_aois_skips_images_without_aois(controller):
    controller.parent.images = [
        {"areas_of_interest": []},
        {"areas_of_interest": [_aoi()]},
        {},  # no 'areas_of_interest' key
    ]
    result = controller._collect_all_aois()
    assert len(result) == 1


# ---------------------------------------------------------------------------
# _sort_aois_global
# ---------------------------------------------------------------------------

def test_sort_global_none_returns_input(controller):
    items = [(0, 0, _aoi(area=30)), (0, 1, _aoi(area=10))]
    controller.sort_method = None
    result = controller._sort_aois_global(items)
    assert result == items


def test_sort_global_by_similarity_groups_spans_images(controller):
    from core.controllers.images.viewer.aoi.AOIController import AOIController
    from core.services.image.AOISimilarityGroupingService import aoi_sort_key
    controller.parent.images = [{"path": "a.jpg"}, {"path": "b.jpg"}]
    a0, a1, b0 = _aoi(center=(1, 1)), _aoi(center=(2, 2)), _aoi(center=(3, 3))
    ranks = {aoi_sort_key("b.jpg", b0): 0, aoi_sort_key("a.jpg", a1): 1}
    aoi_ctrl = MagicMock()
    aoi_ctrl.get_similarity_rank.side_effect = (
        lambda path, aoi: ranks.get(aoi_sort_key(path, aoi), float('inf')))
    controller.parent.aoi_controller = aoi_ctrl
    controller.sort_method = "similarity_groups"
    result = controller._sort_aois_global([(0, 0, a0), (0, 1, a1), (1, 0, b0)])
    assert [(i, j) for i, j, _ in result] == [(1, 0), (0, 1), (0, 0)]


def test_sort_global_by_area_asc(controller):
    items = [
        (0, 0, _aoi(area=30)),
        (0, 1, _aoi(area=10)),
        (1, 0, _aoi(area=20)),
    ]
    controller.sort_method = "area_asc"
    result = controller._sort_aois_global(items)
    assert [a["area"] for _, _, a in result] == [10, 20, 30]


def test_sort_global_by_area_desc(controller):
    items = [(0, 0, _aoi(area=1)), (0, 1, _aoi(area=100)), (1, 0, _aoi(area=50))]
    controller.sort_method = "area_desc"
    result = controller._sort_aois_global(items)
    assert [a["area"] for _, _, a in result] == [100, 50, 1]


def test_sort_global_by_confidence_desc(controller):
    items = [
        (0, 0, _aoi(confidence=0.5)),
        (0, 1, _aoi(confidence=0.9)),
        (1, 0, _aoi()),
    ]
    controller.sort_method = "confidence_desc"
    result = controller._sort_aois_global(items)
    assert result[0][2]["confidence"] == 0.9


def test_sort_global_by_x(controller):
    items = [
        (0, 0, _aoi(center=(50, 0))),
        (0, 1, _aoi(center=(10, 0))),
    ]
    controller.sort_method = "x"
    result = controller._sort_aois_global(items)
    assert result[0][2]["center"][0] == 10


def test_sort_global_by_y(controller):
    items = [
        (0, 0, _aoi(center=(0, 50))),
        (0, 1, _aoi(center=(0, 10))),
    ]
    controller.sort_method = "y"
    result = controller._sort_aois_global(items)
    assert result[0][2]["center"][1] == 10


@pytest.mark.parametrize("method, expected", [
    ("confidence_asc", [0.2, 0.5, None]),
    ("confidence_desc", [0.5, 0.2, None]),
])
def test_sort_global_by_confidence_puts_missing_last(controller, method, expected):
    items = [(0, 0, _aoi()), (0, 1, _aoi(confidence=0.5)), (1, 0, _aoi(confidence=0.2))]
    controller.sort_method = method
    result = controller._sort_aois_global(items)
    assert [a.get("confidence") for _, _, a in result] == expected


@pytest.mark.parametrize("method, expected", [
    ("temperature_asc", [10.0, 20.0, 30.0]),
    ("temperature_desc", [30.0, 20.0, 10.0]),
])
def test_sort_global_by_temperature_nan_goes_last_and_keeps_order(controller, method, expected):
    controller.parent.images = [{"areas_of_interest": [
        _aoi(temperature=30.0), _aoi(temperature=float("nan")), _aoi(temperature=10.0), _aoi(temperature=20.0)]}]
    controller.model._temperature_info_cache = {}
    controller.sort_method = method
    result = controller._sort_aois_global(controller._collect_all_aois())
    temps = [a["temperature"] for _, _, a in result]
    assert temps[:3] == expected
    assert temps[3] != temps[3]  # NaN


def _hue_items(controller):
    hues = {(0, 0): 10, (0, 1): 200, (0, 2): 120}
    controller._get_aoi_hue = MagicMock(side_effect=lambda i, j, aoi=None: hues[(i, j)])
    return [(0, 0, _aoi()), (0, 1, _aoi()), (0, 2, _aoi())]


def test_sort_global_by_color_orders_by_hue_distance(controller):
    controller.parent.is_thermal = False
    controller.sort_method, controller.sort_color_hue = "color", 190
    result = controller._sort_aois_global(_hue_items(controller))
    assert [j for _, j, _ in result] == [1, 2, 0]


def test_sort_global_by_color_is_skipped_on_thermal(controller):
    # The single-image list has no AOI hues on thermal datasets, so the
    # gallery must not reorder by palette colour either.
    controller.parent.is_thermal = True
    controller.sort_method, controller.sort_color_hue = "color", 190
    result = controller._sort_aois_global(_hue_items(controller))
    assert [j for _, j, _ in result] == [0, 1, 2]
    controller._get_aoi_hue.assert_not_called()


# ---------------------------------------------------------------------------
# Sort changes reorder the loaded gallery instead of reloading it
# ---------------------------------------------------------------------------

def _loaded_gallery(controller, gallery_mode=True):
    """Run a real gallery load of three AOIs over two images, colour pass finished."""
    parent = controller.parent
    parent.images = [
        {"path": "a.jpg", "areas_of_interest": [_aoi(area=300), _aoi(area=100)]},
        {"path": "b.jpg", "areas_of_interest": [_aoi(area=200)]},
    ]
    parent.is_thermal = False
    parent.gallery_mode = gallery_mode
    controller.heatmap_service = MagicMock()
    controller.model.aoi_to_row = {}
    controller.ui_component.gallery_view.currentIndex.return_value.isValid.return_value = False
    controller.load_all_aois()
    controller._on_color_calc_complete()
    controller.model.reset_mock()
    controller.heatmap_service.reset_mock()
    parent.show_gallery_loading_overlay.reset_mock()
    return controller


def _shown_areas(controller):
    items = controller.model.set_aoi_items.call_args[0][0]
    return [aoi["area"] for _, _, aoi in items]


def test_sort_change_in_gallery_mode_reorders_without_reloading(controller):
    _loaded_gallery(controller)

    controller.set_sort_method("area_asc")

    controller.model.set_aoi_items.assert_called_once()
    assert controller.model.set_aoi_items.call_args.kwargs == {
        "skip_color_calc": True, "preserve_color_cache": True}  # thumbnails and colours kept
    assert _shown_areas(controller) == [100, 200, 300]
    controller.heatmap_service.compute_heatmap.assert_not_called()
    controller.model._precalculate_color_info.assert_not_called()
    controller.parent.show_gallery_loading_overlay.assert_not_called()


def test_sort_change_keeps_the_selected_aoi_selected(controller):
    _loaded_gallery(controller)
    selected = controller.parent.images[1]["areas_of_interest"][0]   # area 200
    view = controller.ui_component.gallery_view
    view.currentIndex.return_value.isValid.return_value = True
    controller.model.get_aoi_info.return_value = (1, 0, selected)

    def set_aoi_items(items, **kwargs):     # the model keeps what it is given
        controller.model.aoi_items = items
    controller.model.set_aoi_items.side_effect = set_aoi_items

    controller.set_sort_method("area_asc")

    controller.model.index.assert_called_with(1, 0)   # [100, 200, 300]: row 1
    view.setCurrentIndex.assert_called_once_with(controller.model.index.return_value)
    view.scrollTo.assert_called_once_with(view.currentIndex.return_value)


def test_sort_change_outside_gallery_mode_waits_for_the_gallery(controller):
    _loaded_gallery(controller, gallery_mode=False)

    controller.set_sort_method("area_asc")

    controller.model.set_aoi_items.assert_not_called()
    assert controller._sort_pending is True
    assert controller.sort_method == "area_asc"


def test_sort_change_after_aois_changed_reloads(controller):
    _loaded_gallery(controller)
    controller.parent.images[1]["areas_of_interest"][0] = _aoi(area=200)  # e.g. deleted and re-added
    controller.load_all_aois = MagicMock()

    controller.set_sort_method("area_asc")

    controller.load_all_aois.assert_called_once()
    controller.model.set_aoi_items.assert_not_called()


def test_sort_change_after_an_aoi_was_added_reloads(controller):
    _loaded_gallery(controller)
    controller.parent.images[0]["areas_of_interest"].append(_aoi(area=50))
    controller.load_all_aois = MagicMock()

    controller.set_sort_method("area_asc")

    controller.load_all_aois.assert_called_once()


def test_sort_change_during_the_colour_pass_is_applied_when_it_finishes(controller):
    _loaded_gallery(controller)
    controller.load_all_aois()                  # a new load, colour pass still running
    controller.model.reset_mock()

    controller.set_sort_method("area_asc")
    controller.model.set_aoi_items.assert_not_called()

    controller.model.aoi_items = controller._collect_all_aois()
    controller._on_color_calc_complete()
    assert _shown_areas(controller) == [100, 200, 300]


def _aoi_controller_state(controller, **overrides):
    """Give the AOI controller every filter field (all off) and no sort, plus *overrides*."""
    from core.services.image.AOIFilterService import AOIFilterCriteria
    aoi_controller = controller.parent.aoi_controller
    AOIFilterCriteria().apply_to(aoi_controller)
    state = dict(sort_method=None, sort_color_hue=None)
    state.update(overrides)
    for name, value in state.items():
        setattr(aoi_controller, name, value)


def _open_gallery(controller):
    controller.model.rowCount.return_value = 0
    controller._resort_in_place = MagicMock()
    controller.load_all_aois = MagicMock()
    controller.logger = MagicMock()
    controller.toggle_gallery_mode()
    controller.logger.error.assert_not_called()


def test_opening_the_gallery_after_a_hidden_sort_change_reorders_in_place(controller):
    _loaded_gallery(controller, gallery_mode=False)
    _aoi_controller_state(controller, sort_method="area_asc")
    controller.set_sort_method("area_asc")

    _open_gallery(controller)

    controller._resort_in_place.assert_called_once()
    controller.load_all_aois.assert_not_called()
    assert (controller.sort_method, controller.sort_color_hue) == ("area_asc", None)


def test_opening_the_gallery_after_a_sort_made_in_the_aoi_list_reorders_in_place(controller):
    """The single-image sort reaches the gallery through the sync on entry."""
    _loaded_gallery(controller, gallery_mode=False)
    _aoi_controller_state(controller, sort_method="area_asc")

    _open_gallery(controller)

    controller._resort_in_place.assert_called_once()
    controller.load_all_aois.assert_not_called()
    assert controller.sort_method == "area_asc"


def test_opening_the_gallery_after_a_filter_change_reloads(controller):
    _loaded_gallery(controller, gallery_mode=False)
    _aoi_controller_state(controller, filter_area_min=50)

    _open_gallery(controller)

    controller.load_all_aois.assert_called_once()
    controller._resort_in_place.assert_not_called()


def test_opening_the_gallery_with_nothing_changed_does_nothing(controller):
    _loaded_gallery(controller, gallery_mode=False)
    _aoi_controller_state(controller)

    _open_gallery(controller)

    controller.load_all_aois.assert_not_called()
    controller._resort_in_place.assert_not_called()


# ---------------------------------------------------------------------------
# _filter_aois_global
# ---------------------------------------------------------------------------

def test_filter_global_no_filters_returns_all(controller):
    items = [(0, 0, _aoi()), (0, 1, _aoi())]
    result = controller._filter_aois_global(items)
    assert len(result) == 2


def test_filter_global_flagged_only(controller):
    items = [
        (0, 0, _aoi(flagged=True)),
        (0, 1, _aoi(flagged=False)),
        (0, 2, _aoi()),  # no flagged key
    ]
    controller.filter_flagged_only = True
    result = controller._filter_aois_global(items)
    assert len(result) == 1


def test_filter_global_by_area_min_max(controller):
    items = [
        (0, 0, _aoi(area=5)),
        (0, 1, _aoi(area=50)),
        (0, 2, _aoi(area=500)),
    ]
    controller.filter_area_min = 10
    controller.filter_area_max = 100
    result = controller._filter_aois_global(items)
    assert len(result) == 1
    assert result[0][2]["area"] == 50


def test_filter_global_by_comment(controller):
    items = [
        (0, 0, _aoi(user_comment="red thing")),
        (0, 1, _aoi(user_comment="")),
        (0, 2, _aoi(user_comment="nothing here")),
    ]
    controller.filter_comment_pattern = "red"
    result = controller._filter_aois_global(items)
    assert len(result) == 1


def test_filter_global_by_temperature_range(controller):
    # Gallery's filter calls _get_aoi_temperature(img_idx, aoi_idx) which
    # reads from a cache rather than the AOI dict directly.
    items = [
        (0, 0, _aoi(temperature=20.0)),
        (0, 1, _aoi(temperature=50.0)),
        (0, 2, _aoi()),
    ]
    controller.filter_temperature_min = 10.0
    controller.filter_temperature_max = 30.0

    def fake_temp(img_idx, aoi_idx):
        return {(0, 0): 20.0, (0, 1): 50.0, (0, 2): None}[(img_idx, aoi_idx)]

    with patch.object(controller, "_get_aoi_temperature", side_effect=fake_temp):
        result = controller._filter_aois_global(items)
    assert len(result) == 1
    # Original AOI dict still has temperature=20.0
    assert result[0][2].get("temperature") == 20.0


# ---------------------------------------------------------------------------
# set_sort_method / set_filters
# ---------------------------------------------------------------------------

def test_set_sort_method(controller):
    controller.refresh_gallery = MagicMock()
    controller.set_sort_method("area_desc")
    assert controller.sort_method == "area_desc"


def test_set_sort_method_with_hue(controller):
    controller.refresh_gallery = MagicMock()
    controller.set_sort_method("color", color_hue=120)
    assert controller.sort_method == "color"
    assert controller.sort_color_hue == 120


def test_set_filters_updates_state(controller):
    controller.refresh_gallery = MagicMock()
    controller.set_filters({
        "flagged_only": True,
        "color_hue": 90,
        "color_range": 20,
        "color_mode": "include",
        "area_min": 10,
        "area_max": 1000,
        "comment_pattern": "foo",
        "temperature_min": 5.0,
        "temperature_max": 50.0,
        "heatmap_mode": "display",
        "heatmap_threshold": 85,
    })
    assert controller.filter_flagged_only is True
    assert controller.filter_area_min == 10
    assert controller.filter_temperature_min == 5.0
    assert controller.filter_heatmap_mode == "display"


# ---------------------------------------------------------------------------
# Gallery column width computations
# ---------------------------------------------------------------------------

def test_gallery_column_width_constants(controller):
    assert controller.GALLERY_COLUMN_WIDTH == 200
    assert controller.GALLERY_OVERHEAD == 35


# ---------------------------------------------------------------------------
# clear_gallery / clear_cache
# ---------------------------------------------------------------------------

def test_clear_cache_clears_model_caches(controller):
    # The controller's own per-image AOIService cache was never read and
    # pinned decoded images; the model's caches are the ones that matter.
    controller.clear_cache()
    controller.model.clear_cache.assert_called_once()
    assert not hasattr(controller, '_aoi_service_cache')


# ---------------------------------------------------------------------------
# go_to_aoi
# ---------------------------------------------------------------------------

def test_go_to_aoi_found(controller):
    controller.model.aoi_to_row = {(0, 0): 5, (1, 2): 9}
    controller.load_all_aois = MagicMock()
    controller._select_and_activate_aoi = MagicMock()

    assert controller.go_to_aoi(1, 2) is True
    controller._select_and_activate_aoi.assert_called_once_with(9)
    controller.load_all_aois.assert_not_called()


def test_go_to_aoi_not_in_gallery(controller):
    controller.model.aoi_to_row = {(0, 0): 5}
    controller.load_all_aois = MagicMock()
    controller._select_and_activate_aoi = MagicMock()

    assert controller.go_to_aoi(3, 3) is False
    controller._select_and_activate_aoi.assert_not_called()


def test_go_to_aoi_rebuilds_stale_model(controller):
    """A stale gallery model is rebuilt once before the AOI is reported missing."""
    controller.model.aoi_to_row = {}

    def populate():
        controller.model.aoi_to_row = {(2, 1): 7}
    controller.load_all_aois = MagicMock(side_effect=populate)
    controller._select_and_activate_aoi = MagicMock()

    assert controller.go_to_aoi(2, 1) is True
    controller.load_all_aois.assert_called_once()
    controller._select_and_activate_aoi.assert_called_once_with(7)


# ---------------------------------------------------------------------------
# on_splitter_moved — the handler wired to QSplitter.splitterMoved. It is the
# only resize path the signal reaches, so it must keep the AOI header aligned
# with the AOI pane (regression: header stayed put when the gallery was
# resized because the sync lived only on the unused Viewer._on_splitter_moved).
# ---------------------------------------------------------------------------

def _splitter(sizes):
    splitter = MagicMock()
    splitter.sizes.return_value = list(sizes)
    splitter.handleWidth.return_value = 4
    return splitter


def test_on_splitter_moved_syncs_header_in_gallery_mode(controller):
    controller.parent.gallery_mode = True
    controller.update_gallery_geometry = MagicMock()
    controller.save_splitter_position = MagicMock()

    controller.on_splitter_moved(0, 1, _splitter([1400, 435]), MagicMock())

    controller.parent._sync_aoi_header_width.assert_called_once()


def test_on_splitter_moved_syncs_header_in_single_image_mode(controller):
    controller.parent.gallery_mode = False
    controller.set_splitter_to_single_column = MagicMock()

    controller.on_splitter_moved(0, 1, _splitter([1600, 250]), MagicMock())

    controller.parent._sync_aoi_header_width.assert_called_once()


# ---------------------------------------------------------------------------
# color-calc signal lifecycle — regression: opening the gallery logged Qt
# RuntimeWarnings because _disconnect_color_calc_signals tried to disconnect
# slots that were never connected (color_calc_progress/message, and complete on
# the first open). Only disconnect what we actually connected.
# ---------------------------------------------------------------------------

def test_disconnect_color_calc_skips_when_not_connected(controller):
    controller._color_calc_complete_connected = False
    controller.color_calc_progress_dialog = None

    controller._disconnect_color_calc_signals()

    controller.model.color_calc_complete.disconnect.assert_not_called()


def test_disconnect_color_calc_disconnects_complete_and_clears_flag(controller):
    controller._color_calc_complete_connected = True
    controller.color_calc_progress_dialog = None

    controller._disconnect_color_calc_signals()

    controller.model.color_calc_complete.disconnect.assert_called_once()
    assert controller._color_calc_complete_connected is False
    # The overlay-only signals are never wired here, so must never be disconnected
    controller.model.color_calc_progress.disconnect.assert_not_called()
    controller.model.color_calc_message.disconnect.assert_not_called()


def test_start_color_calc_connects_complete_and_sets_flag(controller):
    controller._color_calc_complete_connected = False
    controller.color_calc_progress_dialog = None
    controller._finalize_gallery_load = MagicMock()

    controller._start_color_calculation_with_progress([])

    controller.model.color_calc_complete.connect.assert_called_once_with(
        controller._on_color_calc_complete
    )
    assert controller._color_calc_complete_connected is True


# ---------------------------------------------------------------------------
# on_aoi_clicked must sync the single-image AOI selection (GPS-map marker,
# on-image overlay). Field report: selecting AOIs in the gallery never
# showed the marker in the map window.
# ---------------------------------------------------------------------------

def test_gallery_click_syncs_aoi_controller_selection(controller):
    parent = controller.parent
    parent.current_image = 3  # same image: no load path needed
    parent.aoi_controller.aoi_index_to_visible_index = {2: 1}
    controller._zoom_to_aoi = MagicMock()

    controller.on_aoi_clicked(3, 2, _aoi())

    parent.aoi_controller.select_aoi.assert_called_once_with(2, 1)
    controller._zoom_to_aoi.assert_called_once()


def test_gallery_click_syncs_selection_with_unmapped_visible_index(controller):
    parent = controller.parent
    parent.current_image = 0
    parent.aoi_controller.aoi_index_to_visible_index = {}
    controller._zoom_to_aoi = MagicMock()

    controller.on_aoi_clicked(0, 5, _aoi())

    parent.aoi_controller.select_aoi.assert_called_once_with(5, -1)


# ---------------------------------------------------------------------------
# Event-driven zoom-after-load: a cross-image gallery click navigates via
# parent.load_image_with_zoom and the load pipeline applies the zoom as its
# final step. No transient viewChanged handlers, no settle-window timers
# (field report lineage: first click landed un-zoomed).
# ---------------------------------------------------------------------------

def test_needs_load_click_zooms_via_the_load_pipeline(controller, wire_pending_zoom):
    parent = controller.parent
    parent.current_image = 0
    parent.aoi_controller.aoi_index_to_visible_index = {}
    wire_pending_zoom(parent, loaded_idx=1)  # pipeline consumes for image 1
    controller._zoom_to_aoi = MagicMock()
    aoi = _aoi()

    controller.on_aoi_clicked(1, 0, aoi)

    controller._zoom_to_aoi.assert_called_once_with(aoi)
    assert parent._pending_view_zoom is None  # consumed, nothing armed


def test_failed_load_leaves_no_zoom_request_armed(controller, wire_pending_zoom):
    parent = controller.parent
    parent.current_image = 0
    parent.aoi_controller.aoi_index_to_visible_index = {}
    wire_pending_zoom(parent, loaded_idx=None)  # load never consumes
    controller._zoom_to_aoi = MagicMock()

    controller.on_aoi_clicked(1, 0, _aoi())

    controller._zoom_to_aoi.assert_not_called()
    # load_image_with_zoom dropped its own unconsumed request, so a later,
    # unrelated load can never fire a stale zoom.
    assert parent._pending_view_zoom is None


def test_request_for_a_different_image_is_dropped_not_applied(controller, wire_pending_zoom):
    parent = controller.parent
    parent.current_image = 0
    parent.aoi_controller.aoi_index_to_visible_index = {}
    # Pipeline ends up loading image 5, not the requested image 1 (e.g. a
    # reentrant navigation during the load).
    wire_pending_zoom(parent, loaded_idx=5)
    controller._zoom_to_aoi = MagicMock()

    controller.on_aoi_clicked(1, 0, _aoi())

    controller._zoom_to_aoi.assert_not_called()
    assert parent._pending_view_zoom is None  # dropped as stale, not left armed


# ---------------------------------------------------------------------------
# _zoom_to_aoi with the Show Overlay toggle OFF.
#
# Field report lineage: a user whose overlay toggle was off got no zoom from
# any gallery AOI click, while the same build zoomed correctly for everyone
# who left the toggle on (its default). The handler takes the new state as an
# argument and was being called without one; the resulting TypeError was
# swallowed by _zoom_to_aoi's own except, which sat ABOVE the zoom call.
#
# A bare MagicMock parent accepts any call signature, so these tests give
# _show_overlay_change the real one - that permissiveness is what let the
# original bug through the suite.
# ---------------------------------------------------------------------------

def _overlay_off_parent(controller, handler):
    """Wire the controller's parent for 'overlay toggle currently off'."""
    parent = controller.parent
    parent.showOverlayToggle.isChecked.return_value = False
    parent._show_overlay_change = handler
    return parent


def test_zoom_happens_when_overlay_toggle_is_off(controller):
    seen = []

    def _show_overlay_change(state):  # the real signature: state is required
        seen.append(state)

    parent = _overlay_off_parent(controller, _show_overlay_change)

    controller._zoom_to_aoi(_aoi(center=(50, 50)))

    parent.main_image.zoomToCircle.assert_called_once_with((50, 50), 10.0, 1.5)
    # The toggle was switched on and the handler told the new state.
    parent.showOverlayToggle.setChecked.assert_called_once_with(True)
    assert seen == [True]


def test_zoom_survives_a_failing_overlay_handler(controller):
    """Overlay work is decoration; it must not be able to cancel the zoom."""
    def _show_overlay_change(state):
        raise RuntimeError("overlay update blew up")

    parent = _overlay_off_parent(controller, _show_overlay_change)

    controller._zoom_to_aoi(_aoi(center=(12, 34)))

    parent.main_image.zoomToCircle.assert_called_once_with((12, 34), 10.0, 1.5)


def test_badge_survives_a_failing_overlay_handler(controller):
    """The AOI number badge and ruler are separate from the compass overlay.

    They shared one try/except, so a failure enabling the compass overlay
    silently cost the badge as well.
    """
    def _show_overlay_change(state):
        raise RuntimeError("overlay update blew up")

    parent = _overlay_off_parent(controller, _show_overlay_change)
    aoi = _aoi(center=(9, 9))

    controller._zoom_to_aoi(aoi)

    parent.aoi_overlay_controller.show_for_aoi.assert_called_once_with(aoi)


def test_overlay_handler_untouched_when_toggle_already_on(controller):
    parent = controller.parent
    parent.showOverlayToggle.isChecked.return_value = True
    parent._show_overlay_change = MagicMock()

    controller._zoom_to_aoi(_aoi(center=(7, 8)))

    parent.main_image.zoomToCircle.assert_called_once_with((7, 8), 10.0, 1.5)
    parent._show_overlay_change.assert_not_called()
    parent.showOverlayToggle.setChecked.assert_not_called()


# ---------------------------------------------------------------------------
# Duplicate AOIs
# ---------------------------------------------------------------------------

def _duplicate_images():
    """#1 flagged, #2 a duplicate of #1, #3 neither."""
    return [
        {"areas_of_interest": [_aoi(number=1, flagged=True), _aoi(number=2, duplicate_of=1)]},
        {"areas_of_interest": [_aoi(number=3)]},
    ]


def test_filter_global_flagged_only_keeps_duplicates(controller):
    controller.parent.images = _duplicate_images()
    controller.filter_flagged_only = True
    items = controller._collect_all_aois()

    result = controller._filter_aois_global(items)

    assert [(img, aoi) for img, aoi, _ in result] == [(0, 0), (0, 1)]


def test_filter_global_hide_duplicates_shows_only_originals(controller):
    controller.parent.images = _duplicate_images()
    controller.filter_hide_duplicates = True
    items = controller._collect_all_aois()

    result = controller._filter_aois_global(items)

    assert [(img, aoi) for img, aoi, _ in result] == [(0, 0), (1, 0)]


def test_filter_global_hide_duplicates_keeps_orphaned_links(controller):
    images = _duplicate_images()
    images[0]["areas_of_interest"][1]["duplicate_of"] = 99   # primary was deleted
    controller.parent.images = images
    controller.filter_hide_duplicates = True

    result = controller._filter_aois_global(controller._collect_all_aois())

    assert len(result) == 3


def test_filter_global_hide_duplicates_with_flagged_only(controller):
    controller.parent.images = _duplicate_images()
    controller.filter_flagged_only = True
    controller.filter_hide_duplicates = True

    result = controller._filter_aois_global(controller._collect_all_aois())

    assert [(img, aoi) for img, aoi, _ in result] == [(0, 0)]


def test_set_filters_hide_duplicates_defaults_off(controller):
    controller.load_all_aois = MagicMock()
    controller.set_filters({"hide_duplicates": True})
    assert controller.filter_hide_duplicates is True

    controller.set_filters({"flagged_only": True})
    assert controller.filter_hide_duplicates is False


def test_sync_filters_copies_hide_duplicates(controller):
    controller.load_all_aois = MagicMock()
    controller.parent.aoi_controller.filter_hide_duplicates = True

    controller.sync_filters_from_aoi_controller()

    assert controller.filter_hide_duplicates is True


def test_refresh_review_state_reloads_when_hiding_duplicates(controller):
    controller.parent.images = _duplicate_images()
    controller.filter_hide_duplicates = True
    controller.load_all_aois = MagicMock()
    controller.ui_component.gallery_view.currentIndex.return_value.isValid.return_value = False

    controller.refresh_review_state()

    controller.load_all_aois.assert_called_once()


def test_refresh_review_state_repaints_without_reload(controller):
    controller.parent.images = _duplicate_images()
    controller.load_all_aois = MagicMock()

    controller.refresh_review_state()

    assert controller.duplicate_counts == {1: 1}
    controller.load_all_aois.assert_not_called()
    controller.ui_component.gallery_view.viewport.return_value.update.assert_called_once()


def test_refresh_review_state_reloads_and_keeps_selection_when_flag_filtered(controller):
    controller.parent.images = _duplicate_images()
    controller.filter_flagged_only = True
    controller.load_all_aois = MagicMock()
    view = controller.ui_component.gallery_view
    view.currentIndex.return_value.isValid.return_value = True
    controller.model.get_aoi_info.return_value = (0, 1, {})
    controller.model.aoi_to_row = {(0, 1): 4}

    controller.refresh_review_state()

    controller.load_all_aois.assert_called_once()
    controller.model.index.assert_called_with(4, 0)
    view.setCurrentIndex.assert_called_once_with(controller.model.index.return_value)


def test_flag_toggle_on_duplicate_delegates_to_unmark(controller):
    aoi_controller = controller.parent.aoi_controller
    aoi_controller.unmark_duplicate.return_value = True
    aoi_controller.flagged_aois = {}

    controller.toggle_aoi_flag_by_index(0, 1)

    aoi_controller.unmark_duplicate.assert_called_once_with(0, 1)
    aoi_controller.save_flagged_aoi_to_xml.assert_not_called()
    assert aoi_controller.flagged_aois == {}


def test_flag_toggle_on_plain_aoi_still_flags(controller):
    controller.parent.images = _duplicate_images()
    aoi_controller = controller.parent.aoi_controller
    aoi_controller.unmark_duplicate.return_value = False
    aoi_controller.flagged_aois = {}
    controller._refresh_gallery_flag_display = MagicMock()

    controller.toggle_aoi_flag_by_index(1, 0)

    aoi_controller.save_flagged_aoi_to_xml.assert_called_once_with(1, 0, True)
    assert aoi_controller.flagged_aois == {1: {0}}


# ---------------------------------------------------------------------------
# Freshness: the gallery follows edits made in single-image mode
# ---------------------------------------------------------------------------

def test_filter_change_while_hidden_defers_the_reload(controller):
    controller.load_all_aois = MagicMock()
    controller.parent.gallery_mode = False

    controller.set_filters({"area_min": 5})

    controller.load_all_aois.assert_not_called()
    assert controller._needs_reload is True


def test_filter_change_while_shown_reloads(controller):
    controller.load_all_aois = MagicMock()
    controller.parent.gallery_mode = True

    controller.set_sort_method('area_asc')

    controller.load_all_aois.assert_called_once()


def test_aoi_list_change_drops_that_images_caches_and_the_density_grid(controller):
    controller.filter_service.invalidate_heatmap = MagicMock()
    controller.load_all_aois = MagicMock()
    controller.parent.gallery_mode = False

    controller.on_aoi_list_changed(2)

    controller.model.invalidate_image.assert_called_once_with(2)
    controller.filter_service.invalidate_heatmap.assert_called_once()
    assert controller._needs_reload is True
    controller.load_all_aois.assert_not_called()


def test_aoi_list_change_for_any_image_drops_every_cache(controller):
    controller.filter_service.invalidate_heatmap = MagicMock()
    controller.refresh_gallery = MagicMock()
    controller.parent.gallery_mode = True

    controller.on_aoi_list_changed()

    controller.model.clear_cache.assert_called_once()
    controller.model.invalidate_image.assert_not_called()
    controller.filter_service.invalidate_heatmap.assert_called_once()
    controller.refresh_gallery.assert_called_once()


def test_flag_edit_keeps_caches_and_reloads_when_shown(controller):
    controller.refresh_gallery = MagicMock()
    controller.parent.gallery_mode = True

    controller.notify_aois_changed(0)

    controller.model.invalidate_image.assert_not_called()
    controller.model.clear_cache.assert_not_called()
    controller.refresh_gallery.assert_called_once()


def test_entering_the_gallery_reloads_only_when_something_changed(controller):
    controller.parent.aoi_controller = MagicMock()
    from core.services.image.AOIFilterService import AOIFilterCriteria
    AOIFilterCriteria().apply_to(controller.parent.aoi_controller)
    controller.parent.aoi_controller.sort_method = None
    controller.parent.aoi_controller.sort_color_hue = None
    controller._needs_reload = False

    controller.sync_filters_from_aoi_controller()
    assert controller._needs_reload is False

    controller.parent.aoi_controller.filter_area_min = 10
    controller.sync_filters_from_aoi_controller()
    assert controller._needs_reload is True
    assert controller.filter_area_min == 10


def test_reload_keeps_cached_thumbnails_unless_asked(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi()]}]
    controller._start_color_calculation_with_progress = MagicMock()

    controller.load_all_aois()
    controller.model.clear_cache.assert_not_called()

    controller.load_all_aois(reset_caches=True)
    controller.model.clear_cache.assert_called_once()
    assert controller.total_aoi_count == 1


def test_flag_on_a_stale_tile_reloads_instead_of_flagging(controller):
    aoi = _aoi()
    controller.parent.images = [{"areas_of_interest": [_aoi(), aoi]}]
    view = controller.ui_component.gallery_view
    view.currentIndex.return_value.isValid.return_value = True
    # The tile still names AOI 0, but AOI 0 is now a different dict (deleted/re-added).
    controller.model.get_aoi_info.return_value = (0, 0, aoi)
    controller.toggle_aoi_flag_by_index = MagicMock()
    controller.refresh_gallery = MagicMock()

    controller.toggle_aoi_flag()

    controller.toggle_aoi_flag_by_index.assert_not_called()
    controller.refresh_gallery.assert_called_once()


def test_flag_on_a_current_tile_flags(controller):
    aoi = _aoi()
    controller.parent.images = [{"areas_of_interest": [aoi]}]
    view = controller.ui_component.gallery_view
    view.currentIndex.return_value.isValid.return_value = True
    controller.model.get_aoi_info.return_value = (0, 0, aoi)
    controller.toggle_aoi_flag_by_index = MagicMock()

    controller.toggle_aoi_flag()

    controller.toggle_aoi_flag_by_index.assert_called_once_with(0, 0)


def test_count_label_shows_filtered_of_total(controller):
    items = [(0, 0, _aoi(area=5)), (0, 1, _aoi(area=50))]
    controller.parent.images = [{"areas_of_interest": [a for _, _, a in items]}]
    controller.model.aoi_items = items
    controller.filter_area_min = 10

    controller._finalize_gallery_load()

    controller.ui_component._update_count_label.assert_called_once_with(1, 2)


# ---------------------------------------------------------------------------
# Same decision as the AOI list
# ---------------------------------------------------------------------------

def test_filter_global_flagged_only_hides_duplicates_of_unflagged(controller):
    controller.parent.images = [
        {"areas_of_interest": [_aoi(number=1, flagged=True), _aoi(number=2)]},
        {"areas_of_interest": [_aoi(number=3, duplicate_of=1), _aoi(number=4, duplicate_of=2)]},
    ]
    controller.filter_flagged_only = True

    result = controller._filter_aois_global(controller._collect_all_aois())

    assert [(img, aoi) for img, aoi, _ in result] == [(0, 0), (1, 0)]


def test_filter_global_colour_is_not_applied_to_thermal(controller):
    controller.parent.is_thermal = True
    controller.parent.images = [{"areas_of_interest": [_aoi(color_info={"hue_degrees": 200})]}]
    controller.filter_color_hue = 0
    controller.filter_color_range = 10

    assert len(controller._filter_aois_global(controller._collect_all_aois())) == 1


def test_filter_global_comment_wildcard(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi(user_comment="red sports car"), _aoi(user_comment="car red")]}]
    controller.filter_comment_pattern = "red*car"

    result = controller._filter_aois_global(controller._collect_all_aois())

    assert [aoi for _, aoi, _ in result] == [0]


def test_gallery_shares_the_list_filter_service():
    from core.services.HeatmapService import HeatmapService
    from core.services.image.AOIFilterService import AOIFilterService
    from core.services.image.MaskFilterService import MaskFilterService
    parent = _mock_parent()
    shared = AOIFilterService(MaskFilterService(logger=MagicMock()), HeatmapService(), logger=MagicMock())
    parent.aoi_controller.filter_service = shared
    with patch(
        "core.controllers.images.viewer.gallery.GalleryController.GalleryUIComponent"
    ), patch(
        "core.controllers.images.viewer.gallery.GalleryController.AOIGalleryModel"
    ):
        from core.controllers.images.viewer.gallery.GalleryController import GalleryController
        gallery = GalleryController(parent)

    assert gallery.filter_service is shared
    assert gallery.heatmap_service is shared.heatmap_service


def test_a_dataset_without_aois_does_not_leave_the_loading_overlay_up(app):
    """End to end through the real model: zero AOIs used to hang the overlay."""
    from core.controllers.images.viewer.gallery.GalleryController import GalleryController
    parent = _mock_parent()
    parent.images = [{"path": "", "areas_of_interest": []}]
    with patch("core.controllers.images.viewer.gallery.GalleryController.GalleryUIComponent"):
        gallery = GalleryController(parent)

    gallery.load_all_aois()

    parent.show_gallery_loading_overlay.assert_called_once()
    parent.hide_gallery_loading_overlay.assert_called_once()
    gallery.model.cleanup()


# ---------------------------------------------------------------------------
# _zoom_to_aoi frames the AOI from its own size
# ---------------------------------------------------------------------------

def test_zoom_frames_the_aoi_at_one_and_a_half_times_its_diameter(controller):
    """A fixed 6x zoom showed the same window for every AOI, so a 400 px
    radius detection opened cropped to its own interior. The view is now
    1.5x the circle's diameter: 400 px radius -> a 1200 px view."""
    from core.controllers.images.viewer.gallery.GalleryController import AOI_ZOOM_DIAMETER_FACTOR
    parent = controller.parent
    parent.showOverlayToggle.isChecked.return_value = True

    controller._zoom_to_aoi({"center": (800, 600), "radius": 400})

    parent.main_image.zoomToCircle.assert_called_once_with((800, 600), 400.0, 1.5)
    parent.main_image.zoomToArea.assert_not_called()
    assert AOI_ZOOM_DIAMETER_FACTOR == 1.5


@pytest.mark.parametrize("radius", [None, 0, "", "not-a-number"])
def test_zoom_falls_back_to_the_fixed_scale_without_a_usable_radius(controller, radius):
    parent = controller.parent
    parent.showOverlayToggle.isChecked.return_value = True

    controller._zoom_to_aoi({"center": (5, 6), "radius": radius})

    parent.main_image.zoomToArea.assert_called_once_with((5, 6), 6)
    parent.main_image.zoomToCircle.assert_not_called()


def test_zoom_falls_back_when_the_viewer_cannot_frame_a_circle(controller):
    from types import SimpleNamespace
    parent = controller.parent
    parent.showOverlayToggle.isChecked.return_value = True
    parent.main_image = SimpleNamespace(zoomToArea=MagicMock())

    controller._zoom_to_aoi(_aoi(center=(5, 6)))

    parent.main_image.zoomToArea.assert_called_once_with((5, 6), 6)


# ---------------------------------------------------------------------------
# navigate_gallery_row: Up / Down move by one row of tiles and open the AOI
# ---------------------------------------------------------------------------

def _grid(controller, tiles, columns, current_row):
    """Lay the mocked gallery out as `tiles` tiles in `columns` columns."""
    controller.model.rowCount.return_value = tiles
    controller.ui_component.column_count.return_value = columns
    current = controller.ui_component.gallery_view.currentIndex.return_value
    current.isValid.return_value = current_row is not None
    current.row.return_value = current_row
    controller._select_and_activate_aoi = MagicMock()


@pytest.mark.parametrize("current_row, direction, expected", [
    (1, 1, 5),     # down one row, same column
    (5, -1, 1),    # up one row, same column
    (2, -1, None),  # already in the top row: stay
    (6, 1, 9),     # no tile directly below, but a row exists: go to the last tile
    (8, 1, None),  # in the last row: stay
    (9, 1, None),  # on the last tile: stay
], ids=["down", "up", "top-row", "ragged-last-row", "last-row", "last-tile"])
def test_navigate_gallery_row(controller, current_row, direction, expected):
    _grid(controller, tiles=10, columns=4, current_row=current_row)

    controller.navigate_gallery_row(direction)

    if expected is None:
        controller._select_and_activate_aoi.assert_not_called()
    else:
        controller._select_and_activate_aoi.assert_called_once_with(expected)


@pytest.mark.parametrize("direction, expected", [(1, 0), (-1, 9)])
def test_navigate_gallery_row_without_a_current_tile(controller, direction, expected):
    _grid(controller, tiles=10, columns=4, current_row=None)

    controller.navigate_gallery_row(direction)

    controller._select_and_activate_aoi.assert_called_once_with(expected)


def test_navigate_gallery_row_in_an_empty_gallery(controller):
    _grid(controller, tiles=0, columns=4, current_row=None)

    controller.navigate_gallery_row(1)

    controller._select_and_activate_aoi.assert_not_called()


# ---------------------------------------------------------------------------
# refresh_gallery(activate_replacement=True) carries the review on past a
# tile that left the gallery
# ---------------------------------------------------------------------------

def _gallery_rows(controller, before, after, current_row):
    """Mock a gallery whose tiles are `before` and become `after` on reload."""
    model = controller.model
    model.aoi_items = list(before)
    model.rowCount.side_effect = lambda *a: len(model.aoi_items)
    model.index.side_effect = lambda row, col: ("index", row)
    current = MagicMock()
    current.isValid.return_value = current_row is not None
    current.row.return_value = current_row
    controller.ui_component.gallery_view.currentIndex.return_value = current
    model.get_aoi_info.side_effect = (
        lambda index: model.aoi_items[index.row()] if index.isValid() else None)

    def reload():
        model.aoi_items = list(after)

    controller.load_all_aois = MagicMock(side_effect=reload)
    controller._select_and_activate_aoi = MagicMock()


def test_refresh_gallery_can_open_the_replacement_tile(controller):
    """Hiding the selected AOI's image while reviewing in the gallery: the
    neighbouring tile is opened, so the highlighted tile and the main image
    keep showing the same AOI."""
    a, b, c = _aoi(number=1), _aoi(number=2), _aoi(number=3)
    _gallery_rows(
        controller,
        before=[(0, 0, a), (1, 0, b), (2, 0, c)],
        after=[(0, 0, a), (2, 0, c)],
        current_row=1)

    assert controller.refresh_gallery(activate_replacement=True) is True

    controller._select_and_activate_aoi.assert_called_once_with(1)


def test_refresh_gallery_clamps_the_replacement_to_the_last_tile(controller):
    a, b = _aoi(number=1), _aoi(number=2)
    _gallery_rows(controller, before=[(0, 0, a), (0, 1, b)], after=[(0, 0, a)], current_row=1)

    assert controller.refresh_gallery(activate_replacement=True) is True

    controller._select_and_activate_aoi.assert_called_once_with(0)


def test_refresh_gallery_opens_no_replacement_unless_asked(controller):
    """A rebuild for any other reason (a comment saved, an AOI deleted)
    leaves nothing selected when the selected AOI is gone."""
    a, b, c = _aoi(number=1), _aoi(number=2), _aoi(number=3)
    _gallery_rows(controller, before=[(0, 0, a), (1, 0, b), (2, 0, c)], after=[(0, 0, a), (2, 0, c)], current_row=1)

    assert controller.refresh_gallery() is False

    controller.ui_component.gallery_view.setCurrentIndex.assert_not_called()
    controller._select_and_activate_aoi.assert_not_called()


def test_refresh_gallery_leaves_an_emptied_gallery_without_a_selection(controller):
    a = _aoi(number=1)
    _gallery_rows(controller, before=[(0, 0, a)], after=[], current_row=0)

    assert controller.refresh_gallery(activate_replacement=True) is False

    controller.ui_component.gallery_view.setCurrentIndex.assert_not_called()
    controller._select_and_activate_aoi.assert_not_called()
