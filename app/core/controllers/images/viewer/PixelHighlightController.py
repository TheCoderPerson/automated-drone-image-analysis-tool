"""
PixelHighlightController - The reviewer's color and opacity for Show Pixels of Interest.

Opens the settings dialog from the viewer, stores what the reviewer picks as a
viewer preference (SettingsService, never the result file) and has the viewer
redraw the current image so each change is seen as it is made.
"""

from core.services.image.ImageHighlightService import (
    get_pixel_highlight_color,
    get_pixel_highlight_opacity,
    set_pixel_highlight_color,
    set_pixel_highlight_opacity,
)
from core.views.images.viewer.dialogs.PixelHighlightDialog import PixelHighlightDialog
from helpers.ColorUtils import DEFAULT_IDENTIFIER_COLOR


class PixelHighlightController:
    """Owns the pixel highlight settings dialog of one viewer."""

    def __init__(self, parent_viewer):
        """
        Args:
            parent_viewer: The main Viewer instance.
        """
        self.parent = parent_viewer
        self.dialog = None

    def open_dialog(self):
        """Show the settings dialog beside the image, creating it on first use.

        The dialog is not modal: the reviewer keeps panning, zooming and
        moving between images while it is open, which is the point of
        adjusting a highlight by eye.
        """
        if self.dialog is None:
            self.dialog = PixelHighlightDialog(self.parent)
            self.dialog.colorChosen.connect(self._on_color_chosen)
            self.dialog.opacityChanged.connect(self._on_opacity_changed)
        self.sync_dialog()
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def sync_dialog(self):
        """Show the stored preference in the dialog, if there is one.

        Called before the dialog is shown and whenever the preference is
        changed elsewhere (the Preferences dialog), so the two never disagree.
        """
        if self.dialog is None:
            return
        settings_service = getattr(self.parent, 'settings_service', None)
        self.dialog.set_values(
            get_pixel_highlight_color(settings_service),
            get_pixel_highlight_opacity(settings_service),
            self._analysis_color()
        )

    def close_dialog(self):
        """Close the dialog if it is open (the viewer is closing)."""
        if self.dialog is not None:
            self.dialog.close()

    def _analysis_color(self):
        """The color the open analysis was run with."""
        return (getattr(self.parent, 'settings', None) or {}).get(
            'identifier_color', DEFAULT_IDENTIFIER_COLOR)

    def _on_color_chosen(self, rgb):
        """Store the chosen color (None: the analysis color) and show it."""
        set_pixel_highlight_color(self.parent.settings_service, rgb)
        self.parent.apply_pixel_highlight_settings(show_overlay=True)

    def _on_opacity_changed(self, opacity):
        """Store the chosen opacity and show it."""
        set_pixel_highlight_opacity(self.parent.settings_service, opacity)
        self.parent.apply_pixel_highlight_settings(show_overlay=True)
