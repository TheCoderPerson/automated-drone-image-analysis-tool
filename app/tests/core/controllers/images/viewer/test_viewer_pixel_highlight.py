"""Viewer.apply_pixel_highlight_settings: the live-apply hook pushed by the
viewer's highlight settings dialog and by Preferences when the highlight
color or opacity changes, and the right-click that opens the settings. The
drawing reads the settings itself, so the hook only has to redraw the current
image; these tests drive it directly against a stub."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from core.controllers.images.viewer.Viewer import Viewer


def _stub(visible=True, main_image=True, current_image=0, overlay_on=True):
    button = MagicMock()
    button.isChecked.return_value = overlay_on
    return SimpleNamespace(
        isVisible=MagicMock(return_value=visible),
        main_image=MagicMock() if main_image else None,
        current_image=current_image,
        showPOIsButton=button,
        image_load_controller=MagicMock(),
        pixel_highlight_controller=MagicMock(),
        _update_show_pois_button_style=MagicMock(),
    )


def _redraw(stub):
    return stub.image_load_controller.refresh_image_preserving_view_from_cache


def test_overlay_on_redraws_from_the_cached_image():
    stub = _stub()

    Viewer.apply_pixel_highlight_settings(stub)

    _redraw(stub).assert_called_once_with()
    stub.showPOIsButton.setChecked.assert_not_called()


def test_overlay_off_is_left_off_and_nothing_is_redrawn():
    """A change made in Preferences must not alter what the viewer is showing."""
    stub = _stub(overlay_on=False)

    Viewer.apply_pixel_highlight_settings(stub)

    _redraw(stub).assert_not_called()
    stub.showPOIsButton.setChecked.assert_not_called()


def test_the_viewers_own_dialog_switches_the_overlay_on_to_show_the_change():
    stub = _stub(overlay_on=False)

    Viewer.apply_pixel_highlight_settings(stub, show_overlay=True)

    stub.showPOIsButton.setChecked.assert_called_once_with(True)
    stub._update_show_pois_button_style.assert_called_once_with()
    _redraw(stub).assert_called_once_with()


def test_an_overlay_already_on_is_not_toggled():
    stub = _stub(overlay_on=True)

    Viewer.apply_pixel_highlight_settings(stub, show_overlay=True)

    stub.showPOIsButton.setChecked.assert_not_called()
    _redraw(stub).assert_called_once_with()


def test_an_open_settings_dialog_follows_the_change():
    """Preferences and the viewer's dialog must never show different values."""
    stub = _stub(overlay_on=False)

    Viewer.apply_pixel_highlight_settings(stub)

    stub.pixel_highlight_controller.sync_dialog.assert_called_once_with()


def test_closed_viewer_is_not_redrawn_or_switched_on():
    """Closing the viewer only hides it (MainWindow keeps the reference), so
    each Preferences step would otherwise re-render an image nobody can see."""
    stub = _stub(visible=False, overlay_on=False)

    Viewer.apply_pixel_highlight_settings(stub, show_overlay=True)

    _redraw(stub).assert_not_called()
    stub.showPOIsButton.setChecked.assert_not_called()


def test_viewer_without_an_image_widget_is_not_redrawn():
    stub = _stub(main_image=False)

    Viewer.apply_pixel_highlight_settings(stub, show_overlay=True)

    _redraw(stub).assert_not_called()


def test_viewer_before_its_first_image_is_not_redrawn():
    stub = _stub(current_image=None)

    Viewer.apply_pixel_highlight_settings(stub, show_overlay=True)

    _redraw(stub).assert_not_called()


def test_right_click_on_the_button_opens_the_settings():
    stub = _stub()

    Viewer._on_show_pois_context_menu(stub, None)

    stub.pixel_highlight_controller.open_dialog.assert_called_once_with()
    # Opening the settings is not a toggle.
    stub.showPOIsButton.setChecked.assert_not_called()
    _redraw(stub).assert_not_called()
