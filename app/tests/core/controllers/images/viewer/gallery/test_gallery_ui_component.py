"""GalleryUIComponent: the tile grid's column count and keyboard routing
while the gallery holds focus."""

from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QEvent, QSize, QStringListModel, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QAbstractItemView, QApplication, QListView

from core.controllers.images.viewer.gallery.GalleryUIComponent import GalleryUIComponent


@pytest.fixture(scope='session')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def component(app):
    return GalleryUIComponent(MagicMock())


# ---------------------------------------------------------------------------
# column_count
# ---------------------------------------------------------------------------

def _gallery_view(qtbot, tiles, width):
    """A list view laid out the way create_gallery_widget lays out the gallery."""
    view = QListView()
    qtbot.addWidget(view)
    view.setViewMode(QListView.IconMode)
    view.setResizeMode(QListView.Adjust)
    view.setUniformItemSizes(True)
    view.setWrapping(True)
    view.setFlow(QListView.LeftToRight)
    view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    view.setFrameShape(QListView.NoFrame)
    view.setGridSize(QSize(200, 200))
    view.setModel(QStringListModel([f"tile {i}" for i in range(tiles)]))
    view.resize(width, 500)
    view.show()
    qtbot.waitExposed(view)
    QApplication.processEvents()
    return view


@pytest.mark.parametrize("tiles, width, expected", [
    (10, 650, 3),   # room for three 200 px tiles
    (10, 450, 2),
    (10, 250, 1),
    (2, 850, 2),    # fewer tiles than would fit in a row
    (1, 650, 1),
])
def test_column_count_follows_the_view_layout(component, qtbot, tiles, width, expected):
    component.gallery_view = _gallery_view(qtbot, tiles, width)

    assert component.column_count() == expected


def test_column_count_of_an_empty_gallery_is_one(component, qtbot):
    component.gallery_view = _gallery_view(qtbot, 0, 650)

    assert component.column_count() == 1


def test_column_count_without_a_view_is_one(component):
    component.gallery_view = None

    assert component.column_count() == 1


# ---------------------------------------------------------------------------
# Keys while the gallery view has focus
# ---------------------------------------------------------------------------

def _key(component, key, modifiers=Qt.NoModifier):
    component.gallery_view = MagicMock()
    event = QKeyEvent(QEvent.KeyPress, key, modifiers, "")
    return component.eventFilter(component.gallery_view, event), event


@pytest.mark.parametrize("key, direction", [(Qt.Key_Down, 1), (Qt.Key_Up, -1)])
def test_up_and_down_open_the_tile_in_the_next_row(component, key, direction):
    """Left to QListView these keys only moved the highlight: the main image
    stayed on another AOI while F flagged the highlighted one."""
    consumed, _ = _key(component, key)

    assert consumed is True
    component.gallery_controller.navigate_gallery_row.assert_called_once_with(direction)


@pytest.mark.parametrize("key, direction", [(Qt.Key_Right, 1), (Qt.Key_Left, -1)])
def test_left_and_right_still_step_through_tiles(component, key, direction):
    consumed, _ = _key(component, key)

    assert consumed is True
    component.gallery_controller.navigate_gallery_aoi.assert_called_once_with(direction)


@pytest.mark.parametrize("key", [Qt.Key_P, Qt.Key_U, Qt.Key_F, Qt.Key_D])
def test_viewer_shortcuts_are_forwarded_to_the_window(component, key):
    """P and U were missing from the forwarded set, so hide/unhide did
    nothing while the gallery held focus - the list view's type-ahead search
    swallowed them."""
    consumed, event = _key(component, key)

    assert consumed is True
    component.gallery_view.window.return_value.keyPressEvent.assert_called_once_with(event)
