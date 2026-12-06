"""Sidebar AOI list: the selection highlight survives a rebuild."""

from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QApplication

from core.controllers.images.viewer.aoi.AOIUIComponent import AOIUIComponent


@pytest.fixture(scope='session')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def component(app):
    aoi_controller = MagicMock()
    aoi_controller.parent.settings = {'identifier_color': [255, 0, 255]}
    aoi_controller.parent.images = [{'areas_of_interest': []}]
    aoi_controller.selected_aoi_index = -1
    return AOIUIComponent(aoi_controller)


def _aoi(**extra):
    aoi = {'center': (10, 10), 'radius': 5, 'area': 20, 'number': 1}
    aoi.update(extra)
    return aoi


def _container(component, original_index):
    # augmented_image=None is the deferred-thumbnail path: frame only.
    return component._create_aoi_container(original_index, 0, _aoi(), None, set())


# ---------------------------------------------------------------------------
# Selection highlight
# ---------------------------------------------------------------------------

def test_rebuilt_container_of_the_selected_aoi_keeps_its_highlight(component):
    """Flagging an AOI rebuilds the whole list. The selection survived the
    rebuild but the highlight did not, so F / Z / D kept acting on an AOI
    that nothing on screen pointed at."""
    component.aoi_controller.selected_aoi_index = 2

    container = _container(component, original_index=2)

    assert "rgba(255, 0, 255, 40)" in container.styleSheet()


def test_other_containers_stay_unhighlighted(component):
    component.aoi_controller.selected_aoi_index = 2

    container = _container(component, original_index=1)

    assert "transparent" in container.styleSheet()
    assert "rgba(" not in container.styleSheet()


def test_no_selection_highlights_nothing(component):
    container = _container(component, original_index=0)

    assert "rgba(" not in container.styleSheet()
