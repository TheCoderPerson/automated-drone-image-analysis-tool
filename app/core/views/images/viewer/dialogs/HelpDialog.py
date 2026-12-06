"""
HelpDialog - Displays keyboard shortcuts, button functions, and mouse controls.

Shows a comprehensive help dialog with all viewer functionality. The frame
comes from resources/views/images/viewer/HelpDialog.ui; the help text is
assembled here as HTML because it embeds the viewer's own toolbar icons, and
every visible phrase in it goes through self.tr() so it is translated.
"""

import base64

from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtWidgets import QDialog

from core.views.images.viewer.ui.HelpDialog_ui import Ui_HelpDialog
from helpers.TranslationMixin import TranslationMixin

# Layout and colours only: no text, so nothing here needs translating.
_STYLE = """
    body { font-family: Arial, sans-serif; }
    h2 { color: #2196F3; margin-top: 20px; margin-bottom: 10px; }
    h3 { color: #1976D2; margin-top: 15px; margin-bottom: 8px; }
    h4 { color: #1976D2; margin-top: 12px; margin-bottom: 6px; }
    table { width: 100%; border-collapse: collapse; margin-bottom: 15px; }
    td { padding: 8px; border-bottom: 1px solid #ddd; }
    td:first-child { font-weight: bold; width: 30%; }
    .section { margin-bottom: 20px; }
    .button-icon {
        display: inline-block;
        width: 35px;
        height: 35px;
        text-align: center;
        line-height: 35px;
        font-size: 20px;
        background: linear-gradient(145deg, #4a4a4a, #2a2a2a);
        border: 1px solid #555;
        border-radius: 4px;
        margin-right: 8px;
        vertical-align: middle;
        box-shadow: 2px 2px 4px rgba(0,0,0,0.3);
    }
"""

_ICON_STYLE = ("vertical-align: middle; margin-right: 8px; "
               "border: 1px solid #555; border-radius: 3px; "
               "background: #3a3a3a; padding: 3px;")


def _table(rows):
    cells = ''.join(f'<tr><td>{key}</td><td>{text}</td></tr>' for key, text in rows)
    return f'<table>{cells}</table>'


def _h3(title):
    return f'<h3>{title}</h3>'


def _h4(title):
    return f'<h4>{title}</h4>'


def _bullets(items):
    return '<ul>' + ''.join(f'<li>{item}</li>' for item in items) + '</ul>'


class HelpDialog(TranslationMixin, QDialog, Ui_HelpDialog):
    """Dialog displaying viewer help information."""

    def __init__(self, parent=None):
        """
        Initialize the help dialog.

        Args:
            parent: Parent widget (main viewer)
        """
        super().__init__(parent)
        self.parent_viewer = parent
        # Don't use WindowStaysOnTopHint as it blocks modal dialogs; the
        # dialog stays visible and the user can bring it to the front.
        self.setupUi(self)
        self.close_button.clicked.connect(self.close)
        self.help_text.setHtml(self.get_help_content())

    def showEvent(self, event):
        """Rebuild the content each time the dialog is shown.

        The viewer keeps one Help dialog and re-shows it, and the mouse
        controls it describes depend on a preference that can change in
        between.
        """
        self.refresh_content()
        super().showEvent(event)

    def refresh_content(self):
        """Regenerate the help text, keeping the reader's scroll position."""
        scroll_bar = self.help_text.verticalScrollBar()
        position = scroll_bar.value()
        self.help_text.setHtml(self.get_help_content())
        scroll_bar.setValue(position)

    def _active_control_scheme(self):
        """The viewer's current control scheme id, or None when unknown."""
        main_image = getattr(self.parent_viewer, 'main_image', None)
        reader = getattr(main_image, 'control_scheme', None)
        scheme = reader() if callable(reader) else None
        return scheme if scheme in ('classic', 'standard') else None

    def _main_image_controls_html(self):
        """Pan/zoom controls for the main image, for both control schemes.

        The left and right mouse buttons are bound by the "Image Viewer
        Controls" preference, so both sets are listed and the active one is
        marked; everything else works the same in either scheme.

        Returns:
            str: HTML for the "Main Image Area" part of the mouse section.
        """
        active = self._active_control_scheme()
        in_use = self.tr("(in use)")

        def heading(label, scheme):
            marked = scheme is not None and scheme == active
            return _h4(f'{label} {in_use}' if marked else label)

        box_zoom = self.tr("Draw a rectangle to zoom to that section")
        pan = self.tr("Pan the image")
        classic = _table([
            (self.tr("Left Click + Drag"), box_zoom),
            (self.tr("Right Click + Drag"), pan),
        ])
        standard = _table([
            (self.tr("Left Click + Drag"), pan),
            (self.tr("Shift + Left Click + Drag"), box_zoom),
        ])
        shared = _table([
            (self.tr("Scroll Wheel"), self.tr("Zoom in/out toward the cursor")),
            (self.tr("+ / - keys"), self.tr("Zoom in/out, centered on the cursor")),
            (self.tr("Double Click"), self.tr("Reset the zoom to show the whole image")),
            (self.tr("Shift + Scroll Wheel"), self.tr("Pan the zoomed image")),
            (self.tr("Space + Left Click + Drag"),
             self.tr("Pan the image. In Grid Review mode Space moves to the next cell instead")),
            (self.tr("Right Click"),
             self.tr("Open the image menu: copy or show the GPS coordinates under the cursor, "
                     "open that location in Google Maps, and zoom to fit, in or out")),
            (self.tr("Middle Click"), self.tr("Open or close the magnifier")),
            (self.tr("While measuring"),
             self.tr("With the Measure tool open, a click places a point (a quick second "
                     "click places the next one) and every pan and zoom control above "
                     "keeps working")),
        ])
        note = self.tr("The left and right buttons follow the Image Viewer Controls setting "
                       "in Preferences. The Upscale and north-oriented image windows use the "
                       "same controls.")
        return (
            f'<p>{note}</p>'
            + heading(self.tr("ADIAT classic controls"), 'classic') + classic
            + heading(self.tr("Standard controls"), 'standard') + standard
            + heading(self.tr("Both control schemes"), None) + shared
        )

    def icon_to_base64(self, icon, size=25):
        """
        Convert a QIcon to base64 encoded PNG string.

        Args:
            icon: QIcon to convert
            size: Size of the icon in pixels

        Returns:
            str: Base64 encoded PNG data URL
        """
        if icon.isNull():
            return ""

        # Convert icon to pixmap
        pixmap = icon.pixmap(size, size)

        # Convert pixmap to PNG bytes
        byte_array = QByteArray()
        buffer = QBuffer(byte_array)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        pixmap.save(buffer, "PNG")
        buffer.close()

        # Encode to base64
        base64_data = base64.b64encode(byte_array.data()).decode('utf-8')
        return f"data:image/png;base64,{base64_data}"

    def get_button_icons(self):
        """
        Extract button icons from the parent viewer.

        Returns:
            dict: Dictionary of button names to base64 encoded icon data
        """
        icons = {}

        if not self.parent_viewer:
            return icons

        # Get icons from toolbar buttons
        button_mapping = {
            'gallery': 'galleryModeButton',
            'show_aois': 'showAOIsButton',
            'show_pois': 'showPOIsButton',
            'gps_map': 'GPSMapButton',
            'rotate': 'rotateImageButton',
            'adjustments': 'adjustmentsButton',
            'measure': 'measureButton',
            'person_overlay': 'personOverlayButton',
            'magnify': 'magnifyButton',
            'kml': 'kmlButton',
            'pdf': 'pdfButton',
            'zip': 'zipButton',
            'filter': 'filterButton',
            'previous': 'previousImageButton',
            'next': 'nextImageButton',
            'help': 'helpButton'
        }

        for key, button_name in button_mapping.items():
            if hasattr(self.parent_viewer, button_name):
                button = getattr(self.parent_viewer, button_name)
                icon = button.icon()
                icons[key] = self.icon_to_base64(icon)

        return icons

    def get_help_content(self):
        """
        Generate HTML help content in the current UI language.

        Returns:
            str: HTML formatted help content
        """
        icons = self.get_button_icons()

        def tool(key, label):
            if icons.get(key):
                icon = f'<img src="{icons[key]}" width="25" height="25" style="{_ICON_STYLE}" />'
            else:
                icon = '<span class="button-icon">?</span>'
            return f'{icon} {label}'

        def section(title, body):
            return f'<div class="section"><h2>{title}</h2>{body}</div>'

        shortcuts = _table([
            (self.tr("→ (Right Arrow)"), self.tr("Next image (Gallery View: next AOI)")),
            (self.tr("← (Left Arrow)"), self.tr("Previous image (Gallery View: previous AOI)")),
            (self.tr("↑ (Up Arrow) or U"),
             self.tr("Unhide/show current image (Gallery View: ↑ opens the AOI in the row above; use U to "
                     "unhide)")),
            (self.tr("↓ (Down Arrow) or P"),
             self.tr("Hide current image (Gallery View: ↓ opens the AOI in the row below; use P to hide)")),
            (self.tr("Shift + F"), self.tr("Select AOI at cursor position")),
            ("F", self.tr("Flag/unflag currently selected AOI")),
            ("R", self.tr("Show north-oriented view of current image (rotated based on bearing)")),
            ("H", self.tr("Toggle highlight pixels of interest")),
            ("M", self.tr("Open GPS map view")),
            ("A", self.tr("Open the Align Image dialog to manually refine the image's FOV and GPS "
                          "accuracy against satellite imagery")),
            ("C", self.tr("Enter AOI creation mode")),
            ("G", self.tr("Toggle between Gallery View (all images) and Single Image View")),
            ("E", self.tr("Upscale currently visible portion of image")),
            ("Z", self.tr("Track selected AOI across neighboring images (shows where AOI appears in "
                          "flight path)")),
            (self.tr("Shift + Z"), self.tr("Find visually similar AOIs (ranks all other AOIs by color/size "
                                           "similarity to the selected AOI)")),
            ("D", self.tr("Mark the selected AOI as a duplicate (another sighting) of a flagged AOI - pick "
                          "it from the closest, most alike matches. Press D on a duplicate to remove the "
                          "mark")),
            ("S", self.tr("Toggle Grid Review Mode — sweep the image cell by cell at a fixed zoom. While "
                          "active: Space marks the cell reviewed and advances (rolling into the next image), "
                          "arrow keys move without marking, X toggles the current cell, Backspace steps "
                          "back, Esc exits. Reviewed cells are saved with the results. (The grid does not "
                          "appear in the north-oriented R view.)")),
            (self.tr("Shift + S"), self.tr("Open Grid Review settings (grid size, auto-mark, 3×3 focus "
                                           "guide, GSD-based suggestion, and “apply this grid size to all "
                                           "images”)")),
            (self.tr("Shift + O"), self.tr("Override altitude for all images (manually set the height above "
                                           "the ground being flown over, for GSD calculations)")),
            (self.tr("Shift + W"), self.tr("Load a Wingtra geotags CSV (each photo's heading, tilt and "
                                           "altitude for Wingtra imagery). CSVs beside the source images are "
                                           "offered automatically when the results open. Once geotags are "
                                           "loaded, Shift + W loads another flight's CSV or removes them")),
            (self.tr("Ctrl + H"), self.tr("Open image adjustments dialog")),
            (self.tr("Ctrl + M"), self.tr("Open measure tool")),
            (self.tr("Ctrl + P"), self.tr("Open person size reference tool (requires GSD)")),
            (self.tr("Scroll Wheel"), self.tr("Zoom in/out on image")),
        ])

        toolbar = (
            _h3(self.tr("View & Analysis Controls"))
            + _table([
                (tool('gallery', self.tr("Gallery Mode")),
                 self.tr("Toggle Gallery layout (same as G key) to browse all AOIs in a grid.")),
                (tool('show_aois', self.tr("Show AOIs")), self.tr("Show or hide AOI circles in the viewer.")),
                (tool('show_pois', self.tr("Show POIs")),
                 self.tr("Highlight pixels of interest on the main image (same as H key).")),
                (tool('gps_map', self.tr("GPS Map")),
                 self.tr("Open the interactive GPS map window to visualize image locations.")),
                (tool('rotate', self.tr("North View")),
                 self.tr("View the image rotated to true north based on drone heading (same as R key).")),
                (tool('magnify', self.tr("Magnify")),
                 self.tr("Toggle the magnifying glass to inspect fine details at the cursor.")),
                (tool('adjustments', self.tr("Adjustments")),
                 self.tr("Open the image adjustments dialog (exposure, highlights, shadows, clarity).")),
                (tool('measure', self.tr("Measure")), self.tr("Open the measurement tool for distance measurements.")),
                (tool('person_overlay', self.tr("Person Size Reference")),
                 self.tr("Drop a draggable, to-scale person silhouette on the image (standing/sitting/recumbent "
                         "at adult/child/infant sizes). Requires GSD; disabled when GSD is unavailable.")),
            ])
            + _h3(self.tr("Export & Sharing"))
            + _table([
                (tool('kml', self.tr("Map Export")),
                 self.tr("Open the export dialog to generate KML files or upload directly to CalTopo.")),
                (tool('pdf', self.tr("PDF Export")), self.tr("Create a PDF report with AOIs, comments, and imagery.")),
                (tool('zip', self.tr("ZIP Export")),
                 self.tr("Export images, AOI cutouts, and metadata as a ZIP archive.")),
            ])
            + _h3(self.tr("Navigation & Filtering"))
            + _table([
                (tool('previous', self.tr("Previous Image")),
                 self.tr("Navigate to the previous image (respects Skip Hidden).")),
                (tool('next', self.tr("Next Image")), self.tr("Navigate to the next image (respects Skip Hidden).")),
                (tool('filter', self.tr("Filter AOIs")),
                 self.tr("Open the AOI filter dialog to show only AOIs that match specific criteria.")),
            ])
        )

        toggles = _table([
            (self.tr("Show Overlay"), self.tr("Display compass, scale bar, and north arrow overlay on image")),
            (self.tr("Highlight Pixels"),
             self.tr("Toggle drawing the highlight of pixels of interest (same as H key)")),
            (self.tr("Show AOIs"), self.tr("Display Areas of Interest (AOIs) circles on the image")),
            (self.tr("Skip Hidden"), self.tr("Skip hidden images when navigating with arrow keys")),
            (self.tr("Hide Image Toggle"), self.tr("Toggle current image hidden/visible state")),
        ])

        mouse = (
            _h3(self.tr("Main Image Area"))
            + self._main_image_controls_html()
            + _h3(self.tr("AOI Thumbnail Panel"))
            + _table([
                (self.tr("Left Click"), self.tr("Jump to that image")),
                (self.tr("Right Click"), self.tr("Copy AOI Data (GPS coordinates, color, etc) to clipboard")),
            ])
        )

        aoi_management = _table([
            (self.tr("⬍ Sort Button"),
             self.tr("Sort AOIs by various criteria (color, size, and distance). <b>Similar &amp; Nearby "
                     "(Groups)</b> places AOIs that look alike and are close together on the ground next to "
                     "each other; pick it again to change its distance and similarity")),
            (self.tr("⊙ Filter Button"), self.tr("Filter AOIs by status (flagged, color, and size range)")),
            (self.tr("AOI List Item Click"), self.tr("Select and view that AOI in the main image")),
        ])

        gps = _table([
            (self.tr("GPS Coordinates Link"),
             self.tr("Click on GPS coordinates in status bar to:") + _bullets([
                 self.tr("Copy coordinates to clipboard"),
                 self.tr("Open in Google Maps"),
                 self.tr("Open in CalTopo"),
                 self.tr("Show on GPS map"),
             ])),
            (self.tr("Jump To Field"), self.tr("Enter image number and press Enter to jump directly to that image")),
            (self.tr("Previous/Next Buttons"),
             self.tr("Navigate to previous/next image (respects “Skip Hidden” setting)")),
        ])

        altitude = (
            self.tr("<b>Altitude:</b> The drone's altitude, followed by the reference plane it is measured "
                    "from (<b>ATO</b> or <b>AGL</b>). ADIAT distinguishes three reference planes and never "
                    "labels one as another:")
            + _bullets([
                self.tr("<b>ATO</b> (above takeoff) &mdash; height above the point the drone took off from. "
                        "This is what a DJI image records, and it does not change when the terrain below the "
                        "aircraft rises."),
                self.tr("<b>AGL</b> (above ground level) &mdash; height above the terrain directly beneath the "
                        "aircraft. Equal to ATO over flat ground, and different from it by the full terrain "
                        "change everywhere else. ADIAT derives this from a DEM for live telemetry and for "
                        "WALDO-processed imagery."),
                self.tr("<b>MSL</b> (mean sea level) &mdash; height above sea level, used for comparing "
                        "against maps and other aircraft."),
            ])
            + self.tr("Exports spell out which plane a number is measured from, and the live telemetry overlay "
                      "shows all three with a tooltip naming where its AGL came from.")
        )
        status_bar = (
            '<p>' + self.tr("The bottom status bar displays:") + '</p>'
            + _bullets([
                self.tr("<b>GPS Coordinates:</b> Latitude and longitude of current image (clickable)"),
                altitude,
                self.tr("<b>Estimated Average GSD:</b> The estimated Ground Sampling Distance (cm/px) "
                        "calculated from the drone's relative altitude. WARNING, may not be accurate"),
                self.tr("<b>Color Values:</b> The RGB, HSV, or temperature pixel value at the current "
                        "cursor position"),
                self.tr("<b>Drone Orientation:</b> Drone bearing angle"),
            ])
        )

        tips = _bullets([
            self.tr("Use <b>Shift+F</b> to quickly select AOIs without clicking on them precisely"),
            self.tr("Press <b>F</b> to flag important AOIs for quick filtering later"),
            self.tr("Use the <b>magnifying glass</b> to inspect fine details without zooming the entire view"),
            self.tr("Left-click an AOI's document icon to add <b>comments</b> for that AOI. Comments are "
                    "exported in reports and CalTopo markers"),
            self.tr("The <b>measure tool</b> uses the estimated GSD for calculating measurements. WARNING it "
                    "may not be accurate"),
            self.tr("Press <b>M</b> to open the GPS map and see the spatial distribution of all images and "
                    "selected AOI"),
            self.tr("Press <b>R</b> to view images oriented to true north based on drone heading"),
            self.tr("Press <b>Z</b> to track a selected AOI across neighboring images - useful for verifying "
                    "if a detection appears in multiple overlapping shots"),
            self.tr("Press <b>Shift+Z</b> (or right-click an AOI thumbnail and choose <b>Find Similar "
                    "AOIs</b>) to rank all other AOIs by visual similarity - useful for finding other "
                    "detections of the same object or material"),
            self.tr("Sort by <b>Similar &amp; Nearby (Groups)</b> to review repeat detections of the same "
                    "object (or the same kind of false positive) together"),
            self.tr("In the similar-AOI results, <b>check thumbnails</b> to select them, then use "
                    "<b>Flag</b>, <b>Unflag</b>, or <b>Comment</b> to update all checked AOIs at once"),
            self.tr("When the same object shows up in several images, flag the best view and mark the others "
                    "as <b>duplicates</b>: press <b>D</b> on each one, or use <b>Mark Duplicate</b> in the "
                    "Shift+Z results. Duplicates show a purple flag and “#46 &rarr; #12” on their number. "
                    "Reports list the object once, at the flagged AOI's position, with “Also seen in” naming "
                    "every duplicate's image and AOI number. Check <b>Hide Duplicate AOIs</b> in the filter to "
                    "show only the originals"),
        ])

        body = (
            '<h1 style="color: #1565C0; text-align: center;">' + self.tr("ADIAT Image Viewer Help") + '</h1>'
            + section(self.tr("⌨️ Keyboard Shortcuts"), shortcuts)
            + section(self.tr("Toolbar Buttons"), toolbar)
            + section(self.tr("⚙️ Toggles and Checkboxes"), toggles)
            + section(self.tr("🖱️ Mouse Controls"), mouse)
            + section(self.tr("🎯 AOI Management"), aoi_management)
            + section(self.tr("📍 GPS and Navigation"), gps)
            + section(self.tr("📊 Status Bar Information"), status_bar)
            + section(self.tr("💡 Tips"), tips)
        )
        return f'<html><head><style>{_STYLE}</style></head><body>{body}</body></html>'
