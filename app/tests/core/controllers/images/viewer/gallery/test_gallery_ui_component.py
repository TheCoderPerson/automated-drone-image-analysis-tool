"""Tests for the gallery list view: visible rows, scrolling, keys and header.

These run against a real QListView (built by GalleryUIComponent itself) over a
minimal stand-in model, with the controller mocked.
"""

import math

import pytest
from unittest.mock import MagicMock

from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QWheelEvent

from core.controllers.images.viewer.gallery.GalleryUIComponent import GalleryUIComponent

GRID = 200  # tile cell size set by create_gallery_widget


class _Rows(QAbstractListModel):
    """A model with rows but no content, recording thumbnail requests."""

    def __init__(self, count):
        super().__init__()
        self._count = count
        self.queued = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self._count

    def data(self, index, role=Qt.DisplayRole):
        return None

    def queue_thumbnails_for_range(self, start_row, end_row, high_priority=False):
        self.queued.append((start_row, end_row, high_priority))

    def get_aoi_info(self, index):
        return None


@pytest.fixture
def gallery(qtbot):
    """A shown gallery view, several columns wide and a few lines tall."""
    controller = MagicMock()
    controller.parent.gallery_mode = False
    ui = GalleryUIComponent(controller)
    widget = ui.create_gallery_widget()
    qtbot.addWidget(widget)
    widget.resize(860, 650)
    widget.show()
    qtbot.waitExposed(widget)
    yield ui
    ui.cleanup()


def _fill(ui, count):
    model = _Rows(count)
    ui.set_model(model)
    ui.gallery_view.executeDelayedItemsLayout()
    model.queued.clear()
    return model


def _expected_columns(ui):
    return ui.gallery_view.viewport().width() // GRID


def _key(key):
    return QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier)


def _wheel(angle_y, pixel_y=0):
    return QWheelEvent(QPointF(50, 50), QPointF(50, 50), QPoint(0, pixel_y), QPoint(0, angle_y),
                       Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)


# ---------------------------------------------------------------------------
# Which rows are on screen
# ---------------------------------------------------------------------------

def test_columns_per_line_matches_the_layout(gallery):
    _fill(gallery, 60)
    columns = gallery.columns_per_line()

    assert columns == _expected_columns(gallery) >= 2
    view, model = gallery.gallery_view, gallery.gallery_view.model()
    first_line_top = view.visualRect(model.index(0, 0)).top()
    assert view.visualRect(model.index(columns - 1, 0)).top() == first_line_top
    assert view.visualRect(model.index(columns, 0)).top() > first_line_top


def test_visible_rows_at_the_top(gallery):
    _fill(gallery, 60)
    columns = gallery.columns_per_line()
    lines_showing = math.ceil(gallery.gallery_view.viewport().height() / GRID)

    assert gallery._visible_row_range() == (0, lines_showing * columns - 1)


def test_visible_rows_after_scrolling_to_the_end(gallery):
    _fill(gallery, 60)
    bar = gallery.gallery_view.verticalScrollBar()
    assert bar.maximum() > 0

    bar.setValue(bar.maximum())
    first, last = gallery._visible_row_range()

    assert last == 59
    assert 0 < first < 59
    # Everything reported really is inside the viewport, and its neighbours are not.
    view, model = gallery.gallery_view, gallery.gallery_view.model()
    assert view.visualRect(model.index(first, 0)).bottom() >= 0
    assert view.visualRect(model.index(first - 1, 0)).bottom() < 0


def test_visible_rows_when_everything_fits(gallery):
    _fill(gallery, 3)

    assert gallery._visible_row_range() == (0, 2)
    assert gallery.get_visible_range() == (0, 2)


def test_no_visible_rows_without_a_model_or_rows(gallery):
    assert gallery._visible_row_range() is None
    assert gallery.get_visible_range() == (0, 0)
    assert gallery._load_visible_thumbnails() is False

    _fill(gallery, 0)
    assert gallery._visible_row_range() is None
    assert gallery._load_visible_thumbnails() is False


def test_visible_thumbnails_are_queued_first_and_at_high_priority(gallery):
    model = _fill(gallery, 200)
    first, last = gallery._visible_row_range()

    assert gallery._load_visible_thumbnails() is True

    assert model.queued[0] == (first, last, True)
    # Rows just past the visible ones follow, in the background.
    assert model.queued[1:] == [(last + 1, last + 20, False)]


def test_scrolled_view_queues_the_rows_now_on_screen(gallery):
    model = _fill(gallery, 200)
    bar = gallery.gallery_view.verticalScrollBar()
    bar.setValue(bar.maximum())
    gallery.scroll_timer.stop()
    model.queued.clear()

    gallery._load_visible_thumbnails()

    first, last, high_priority = model.queued[0]
    assert (last, high_priority) == (199, True)
    assert first > 150


def test_filling_a_visible_gallery_queues_its_visible_rows(gallery):
    # set_model -> modelReset/_on_model_changed path
    model = _Rows(60)
    gallery.set_model(model)
    model.queued.clear()

    model.beginResetModel()
    model.endResetModel()

    assert model.queued, "visible thumbnails were not requested after the model changed"
    assert model.queued[0][0] == 0 and model.queued[0][2] is True
    assert gallery._initial_thumbnails_loaded is True


# ---------------------------------------------------------------------------
# Scrolling
# ---------------------------------------------------------------------------

def test_scroll_pause_reloads_visible_thumbnails_once(gallery):
    _fill(gallery, 200)
    gallery._load_visible_thumbnails = MagicMock()

    # Many scroll events (each used to add another connection to the timer)...
    for value in range(10, 110, 10):
        gallery._on_scroll(value)
    assert gallery.scroll_timer.isActive()

    # ...then the pause.
    gallery.scroll_timer.stop()
    gallery.scroll_timer.timeout.emit()

    gallery._load_visible_thumbnails.assert_called_once()


def test_scrollbar_movement_arms_the_debounce_timer(gallery):
    _fill(gallery, 200)

    gallery.gallery_view.verticalScrollBar().setValue(300)

    assert gallery.scroll_timer.isActive()


def test_cleanup_stops_the_debounce_timer(gallery):
    gallery._on_scroll(10)

    gallery.cleanup()

    assert not gallery.scroll_timer.isActive()


@pytest.mark.parametrize("deltas, expected", [
    ([120], [1]),
    ([-120], [-1]),
    ([240], [2]),
    ([-30, -30, -30, -30], [0, 0, 0, -1]),      # high-resolution wheel: 4 events = 1 notch
    ([-30, -30, -30, -30, -30], [0, 0, 0, -1, 0]),
    ([90, -40, -80], [0, 0, -1]),               # reversing starts a new gesture
    ([0], [0]),
    ([150, 90], [1, 1]),                        # remainder carries over
])
def test_consume_wheel_notches(gallery, deltas, expected):
    assert [gallery._consume_wheel_notches(delta) for delta in deltas] == expected


def test_wheel_notch_scrolls_one_page_of_whole_lines(gallery):
    _fill(gallery, 200)
    view = gallery.gallery_view
    page = max(1, view.viewport().height() // GRID) * GRID

    view.wheelEvent(_wheel(-120))

    assert view.verticalScrollBar().value() == page


def test_fine_wheel_movement_scrolls_one_page_per_accumulated_notch(gallery):
    _fill(gallery, 200)
    view = gallery.gallery_view
    page = max(1, view.viewport().height() // GRID) * GRID

    values = []
    for _ in range(4):
        view.wheelEvent(_wheel(-30))
        values.append(view.verticalScrollBar().value())

    # Four quarter-notch events are one notch, not four pages.
    assert values == [0, 0, 0, page]


def test_horizontal_wheel_movement_does_not_scroll(gallery):
    _fill(gallery, 200)
    view = gallery.gallery_view
    view.verticalScrollBar().setValue(400)
    event = QWheelEvent(QPointF(50, 50), QPointF(50, 50), QPoint(0, 0), QPoint(120, 0),
                        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)

    view.wheelEvent(event)

    assert view.verticalScrollBar().value() == 400


def test_pixel_precise_wheel_events_are_left_to_the_view(gallery):
    _fill(gallery, 200)
    gallery._consume_wheel_notches = MagicMock(return_value=0)

    gallery.gallery_view.wheelEvent(_wheel(-16, pixel_y=-8))  # trackpad

    gallery._consume_wheel_notches.assert_not_called()


# ---------------------------------------------------------------------------
# Keys
# ---------------------------------------------------------------------------

def test_arrow_keys_move_the_selection_through_the_controller(gallery):
    controller = gallery.gallery_controller
    view = gallery.gallery_view

    assert gallery.eventFilter(view, _key(Qt.Key_Right)) is True
    assert gallery.eventFilter(view, _key(Qt.Key_Left)) is True
    assert gallery.eventFilter(view, _key(Qt.Key_Down)) is True
    assert gallery.eventFilter(view, _key(Qt.Key_Up)) is True

    assert [call.args[0] for call in controller.navigate_gallery_aoi.call_args_list] == [1, -1]
    assert [call.args[0] for call in controller.navigate_gallery_lines.call_args_list] == [1, -1]


def test_page_keys_move_by_the_lines_that_fit(gallery):
    _fill(gallery, 200)
    controller = gallery.gallery_controller
    lines = gallery.lines_per_page()
    assert lines == max(1, gallery.gallery_view.viewport().height() // GRID)

    gallery.eventFilter(gallery.gallery_view, _key(Qt.Key_PageDown))
    gallery.eventFilter(gallery.gallery_view, _key(Qt.Key_PageUp))

    assert [call.args[0] for call in controller.navigate_gallery_lines.call_args_list] == [lines, -lines]


def test_home_and_end_go_to_the_ends(gallery):
    controller = gallery.gallery_controller

    gallery.eventFilter(gallery.gallery_view, _key(Qt.Key_Home))
    gallery.eventFilter(gallery.gallery_view, _key(Qt.Key_End))

    assert [call.kwargs for call in controller.navigate_gallery_to_end.call_args_list] == [
        {'first': True}, {'first': False}]


def test_real_down_key_does_not_move_the_highlight_behind_the_controllers_back(gallery, qtbot):
    # Left to QListView, Down moved the highlight without showing that AOI.
    _fill(gallery, 60)
    view = gallery.gallery_view
    view.setCurrentIndex(view.model().index(0, 0))

    qtbot.keyClick(view, Qt.Key_Down)

    gallery.gallery_controller.navigate_gallery_lines.assert_called_once_with(1)
    assert view.currentIndex().row() == 0  # only the (mocked) controller may move it


@pytest.mark.parametrize("key", [Qt.Key_F, Qt.Key_P, Qt.Key_U, Qt.Key_S, Qt.Key_G, Qt.Key_Escape])
def test_other_keys_reach_the_viewer_window(gallery, key):
    gallery.gallery_widget.keyPressEvent = MagicMock()
    event = _key(key)

    assert gallery.eventFilter(gallery.gallery_view, event) is True

    gallery.gallery_widget.keyPressEvent.assert_called_once_with(event)


@pytest.mark.parametrize("key", [Qt.Key_Tab, Qt.Key_Backtab])
def test_tab_stays_with_the_view_for_focus_traversal(gallery, key):
    gallery.gallery_widget.keyPressEvent = MagicMock()

    assert gallery.eventFilter(gallery.gallery_view, _key(key)) is False

    gallery.gallery_widget.keyPressEvent.assert_not_called()


# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------

def _gallery_mode_parent(gallery, aoi_counts):
    parent = gallery.gallery_controller.parent
    parent.gallery_mode = True
    parent.images = [{'areas_of_interest': [{}] * count} for count in aoi_counts]
    return parent.areaCountLabel


def test_header_shows_filtered_count_of_total(gallery):
    label = _gallery_mode_parent(gallery, [3, 2])

    gallery._update_count_label(2)

    label.setText.assert_called_once_with("2 of 5 Areas")


def test_header_shows_plain_count_when_nothing_is_filtered(gallery):
    label = _gallery_mode_parent(gallery, [3, 2])

    gallery._update_count_label(5)

    label.setText.assert_called_once_with("5 Areas of Interest")


def test_header_handles_a_filter_that_matches_nothing(gallery):
    label = _gallery_mode_parent(gallery, [1])

    gallery._update_count_label(0)

    label.setText.assert_called_once_with("0 of 1 Area")


def test_header_is_left_alone_outside_gallery_mode(gallery):
    parent = gallery.gallery_controller.parent
    parent.gallery_mode = False

    gallery._update_count_label(4)

    parent.areaCountLabel.setText.assert_not_called()
