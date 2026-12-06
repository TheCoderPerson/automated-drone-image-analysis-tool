"""Tests for the gallery's scroll debounce.

The debounce timer's timeout was connected to its handler again on every
scroll event. Connections accumulate, so after N scroll events one pause in
scrolling ran the handler N times - a hitch that grew for as long as the
gallery stayed open.
"""

from unittest.mock import MagicMock

import pytest

from core.controllers.images.viewer.gallery.GalleryUIComponent import GalleryUIComponent


@pytest.fixture
def component(app):
    ui_component = GalleryUIComponent(MagicMock())
    ui_component._load_visible_thumbnails = MagicMock()
    yield ui_component
    ui_component.scroll_timer.stop()


def _scroll(component, qtbot, events):
    """Deliver a burst of scroll events, then wait for the debounce to fire."""
    with qtbot.waitSignal(component.scroll_timer.timeout, timeout=3000):
        for value in range(events):
            component._on_scroll(value)


def test_a_burst_of_scrolling_loads_thumbnails_once(component, qtbot):
    _scroll(component, qtbot, events=300)

    assert component._load_visible_thumbnails.call_count == 1


def test_later_scrolling_does_not_repeat_earlier_bursts(component, qtbot):
    """Before: the second pause ran the handler once per event ever seen."""
    _scroll(component, qtbot, events=300)
    component._load_visible_thumbnails.reset_mock()

    _scroll(component, qtbot, events=1)

    assert component._load_visible_thumbnails.call_count == 1


def test_scrolling_restarts_the_pending_call_instead_of_adding_one(component):
    component._on_scroll(0)
    component._on_scroll(10)

    assert component.scroll_timer.isActive()
    assert component.scroll_timer.isSingleShot()
    component._load_visible_thumbnails.assert_not_called()
