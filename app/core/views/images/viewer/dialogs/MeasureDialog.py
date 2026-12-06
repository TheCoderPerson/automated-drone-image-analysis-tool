"""Measure tool: ground distance, and object height from a shadow.

A non-modal dialog over the results viewer. The operator clicks two points
on the main image; the dialog shows the ground distance between them, or -
in shadow mode - estimates the height of an object from the length and
direction of its shadow.

The arithmetic lives in services (``MeasurementService``,
``ShadowHeightEstimator``); this dialog only collects clicks, draws the
overlay and reports results.
"""

import math
from html import escape

from PySide6.QtCore import Qt, QLineF, QPointF, Signal, Slot
from PySide6.QtGui import QBrush, QColor, QFont, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import (
    QDialog, QGraphicsEllipseItem, QGraphicsItem, QGraphicsLineItem,
    QGraphicsPolygonItem, QGraphicsTextItem,
)

from core.services.image.MeasurementService import (
    GroundLength, GsdInput, MeasureContext, MeasurementService,
)
import core.services.shadow.ShadowHeightEstimator as shadow_codes
from core.services.shadow.ShadowEstimateRunner import ShadowEstimateRunner
from core.services.shadow.ShadowHeightEstimator import ShadowHeightEstimator
from core.views.images.viewer.ui.MeasureDialog_ui import Ui_MeasureDialog
from helpers.FormatHelper import FormatHelper
from helpers.TranslationMixin import TranslationMixin

# Overlay geometry, in screen pixels. Every overlay item ignores the view's
# zoom (markers and labels via ItemIgnoresTransformations, lines via
# cosmetic pens), so it stays the same size and style at any zoom without
# being rebuilt - rebuilding on zoom is what used to repaint the gold
# shadow markers red and green.
MARKER_RADIUS_PX = 5
LINE_WIDTH_PX = 2
ARROW_SIZE_PX = 10
OVERLAY_Z = 50

LENGTH_POINT_COLOUR = QColor(255, 0, 0)
LENGTH_LINE_COLOUR = QColor(0, 255, 0)
RUBBER_BAND_COLOUR = QColor(255, 255, 0)
SHADOW_COLOUR = QColor(255, 215, 0)

# Below this tilt the camera model and the frame average agree to well
# under a pixel's worth of scale, so the hint does not mention it.
TILT_NOTE_MIN_DEG = 1.0


class MeasureDialog(TranslationMixin, QDialog, Ui_MeasureDialog):
    """Measure ground distances and shadow heights on the main image."""

    # The operator's GSD in cm/px, or None when they went back to the
    # image's own scale. The viewer keeps it so it survives re-opening.
    manualGsdChanged = Signal(object)
    # A shadow estimate finished: the ShadowHeightResult, or None when the
    # estimate failed. Emitted after the dialog has shown it.
    shadowEstimateFinished = Signal(object)

    def __init__(self, parent, image_viewer, manual_gsd, distance_unit, context=None):
        """Initialize the measure dialog.

        Args:
            parent: Parent widget (the Viewer).
            image_viewer: The main QtImageViewer.
            manual_gsd: A GSD in cm/px the operator entered earlier, or None
                to use each image's own scale.
            distance_unit: Distance unit preference ('m'/'ft', or the stored
                'Meters'/'Feet').
            context: MeasureContext for the image on screen.
        """
        super().__init__(parent)
        self.setupUi(self)
        self.image_viewer = image_viewer
        self.distance_unit = distance_unit
        self._context = context or MeasureContext()
        self._gsd_input = (GsdInput(GsdInput.VALID, float(manual_gsd))
                           if manual_gsd is not None and manual_gsd > 0
                           else GsdInput(GsdInput.EMPTY))

        # Measurement state
        self.first_point = None
        self.second_point = None
        self.measuring = False
        self.last_ground_length = None

        # Shadow-measurement state
        self.shadow_mode = False
        self.shadow_estimator = None  # created on the first shadow estimate
        self._shadow_runner = None
        self._shadow_request_id = None
        self._last_shadow_result = None

        # Graphics items
        self.line_item = None
        self.point1_item = None
        self.point2_item = None
        self.temp_line_item = None
        self.distance_text_item = None
        # The B/T labels beside the shadow end points belong with the points;
        # the arrow and result label belong with the result. Separate lists,
        # so re-running the estimate ("Use Anyway") replaces the result
        # without deleting the labels - and nothing is removed twice.
        self._shadow_point_labels = []
        self.shadow_graphics = []

        self._torn_down = False

        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)
        self.shadow_group.setVisible(False)
        self.shadow_override_button.setVisible(False)
        self._update_instructions_text()
        self._show_gsd_field()
        self._refresh_gsd_hint()

        self.connectSignals()
        # Plain left clicks become measurement points; wheel zoom, the zoom
        # keys and panning keep working, so the operator can still navigate
        # to what they are measuring. A press on a person tool handle stays
        # the handle's (over_items=False): grabbing one to move it used to
        # plant a measurement point instead.
        begin_capture = getattr(self.image_viewer, 'begin_point_capture', None)
        if callable(begin_capture):
            begin_capture(self, over_items=False)

    # ------------------------------------------------------------------
    # setup
    # ------------------------------------------------------------------

    def connectSignals(self):
        """Connect signals and slots."""
        self.image_viewer.leftMouseButtonPressed.connect(self.onImageClick)
        self.image_viewer.mousePositionOnImageChanged.connect(self.onMouseMove)
        self.gsd_input.textEdited.connect(self.onGsdChanged)
        self.gsd_input.editingFinished.connect(self._on_gsd_editing_finished)
        self.gsd_reset_button.clicked.connect(self.reset_gsd)
        self.shadow_mode_checkbox.toggled.connect(self._on_shadow_mode_toggled)
        self.shadow_override_button.clicked.connect(self._on_shadow_override_clicked)
        self.clear_button.clicked.connect(self.clearMeasurement)
        self.close_button.clicked.connect(self.close)

    def _update_instructions_text(self):
        """Refresh the instruction copy for the active measurement mode."""
        if self.shadow_mode:
            self.instructions.setText(self.tr(
                "Click the BASE of the object first, then the TIP of its shadow."
            ))
        else:
            self.instructions.setText(self.tr(
                "Click on the image to place the first point,\n"
                "then click again to place the second point."
            ))

    def showEvent(self, event):
        """Override showEvent to ensure dialog receives focus on macOS."""
        super().showEvent(event)
        # On macOS, non-modal dialogs with WindowStaysOnTopHint need explicit focus
        self.activateWindow()
        self.raise_()
        self.gsd_input.setFocus()

    # ------------------------------------------------------------------
    # what the viewer pushes in
    # ------------------------------------------------------------------

    def set_context(self, context):
        """Adopt the scale of a newly displayed image.

        Called when the dialog opens and on every image load. Points placed
        on the previous image mean nothing on this one, so they are cleared.
        """
        self._context = context or MeasureContext()
        self.clearMeasurement()
        if self._gsd_input.state == GsdInput.EMPTY:
            self._show_gsd_field()
        self._refresh_gsd_hint()

    @property
    def context(self):
        """The MeasureContext for the image on screen."""
        return self._context

    def set_distance_unit(self, distance_unit):
        """Show results in a new distance unit (Preferences changed)."""
        self.distance_unit = distance_unit
        if self.shadow_mode:
            if self._last_shadow_result is not None:
                self._render_shadow_result_in_dialog(self._last_shadow_result)
                self._render_shadow_result_on_image(self._last_shadow_result)
        elif self.first_point is not None and self.second_point is not None:
            self.calculateDistance()

    # ------------------------------------------------------------------
    # GSD field
    # ------------------------------------------------------------------

    @property
    def manual_gsd(self):
        """The operator's GSD in cm/px, or None to use the image's scale."""
        return self._gsd_input.value if self._gsd_input.state == GsdInput.VALID else None

    def onGsdChanged(self, text):
        """The operator edited the GSD field.

        A valid number becomes a manual GSD applied uniformly to every
        image; an empty field returns to each image's own scale; anything
        else is reported as invalid and measures nothing - it is never
        silently replaced by an older value.
        """
        self._gsd_input = MeasurementService.parse_gsd(text)
        if self._gsd_input.state == GsdInput.VALID:
            self.manualGsdChanged.emit(self._gsd_input.value)
        elif self._gsd_input.state == GsdInput.EMPTY:
            self.manualGsdChanged.emit(None)
        self._refresh_gsd_hint()
        if not self.shadow_mode and self.first_point is not None and self.second_point is not None:
            self.calculateDistance()

    def _on_gsd_editing_finished(self):
        """An emptied field shows the image's own GSD again."""
        if self._gsd_input.state == GsdInput.EMPTY:
            self._show_gsd_field()

    def reset_gsd(self):
        """Discard the operator's GSD and use each image's own scale."""
        self._gsd_input = GsdInput(GsdInput.EMPTY)
        self.manualGsdChanged.emit(None)
        self._show_gsd_field()
        self._refresh_gsd_hint()
        if not self.shadow_mode and self.first_point is not None and self.second_point is not None:
            self.calculateDistance()

    def _show_gsd_field(self):
        """Write the GSD in use into the field without marking it manual."""
        if self._gsd_input.state == GsdInput.VALID:
            text = MeasurementService.format_gsd(self._gsd_input.value)
        elif self._context.average_gsd_cm:
            text = MeasurementService.format_gsd(self._context.average_gsd_cm)
        else:
            text = ""
        if self.gsd_input.text() != text:
            self.gsd_input.setText(text)

    def _refresh_gsd_hint(self):
        """Say where the GSD comes from, or why there is none."""
        state = self._gsd_input.state
        error = False
        if state == GsdInput.INVALID:
            hint = self.tr("Not a valid GSD. Enter a positive number such as 2.5.")
            error = True
        elif state == GsdInput.VALID:
            hint = self.tr("Manual GSD: applied uniformly to every image until you reset it.")
        elif not self._context.has_scale:
            hint = self.tr("This image has no GSD. Enter one to measure distances.")
        else:
            tilt = self._context.tilt_deg
            if tilt is not None and tilt >= TILT_NOTE_MIN_DEG:
                hint = self.tr(
                    "Average for this image. The camera is tilted {tilt}° from "
                    "straight down, so the scale changes across the frame: "
                    "distances are measured with the camera model, not this average."
                ).format(tilt=f"{tilt:.0f}")
            else:
                hint = self.tr("From this image.")
        self.gsd_hint.setText(hint)
        self.gsd_hint.setStyleSheet(
            "QLabel { color: #d32f2f; font-size: 9pt; }" if error
            else "QLabel { color: gray; font-size: 9pt; }")
        self.gsd_reset_button.setEnabled(state != GsdInput.EMPTY)

    # ------------------------------------------------------------------
    # clicks and the rubber band
    # ------------------------------------------------------------------

    def _point_on_image(self, x, y):
        """Whether a scene position lies on the displayed image."""
        has_image = getattr(self.image_viewer, 'hasImage', None)
        if callable(has_image) and not has_image():
            return False
        return bool(self.image_viewer.sceneRect().contains(QPointF(x, y)))

    def onImageClick(self, x, y, viewer):
        """Handle a left click on the image.

        Args:
            x: X coordinate in image space
            y: Y coordinate in image space
            viewer: The image viewer that was clicked
        """
        if viewer is not self.image_viewer or self._torn_down:
            return
        # A shadow trace started while Measure is open has the clicks until
        # it ends; on the shared signal each trace click also became a
        # measurement point.
        click_is_for = getattr(self.image_viewer, 'click_is_for', None)
        if callable(click_is_for) and not click_is_for(self):
            return
        # A point off the image has no ground position (and no meaning).
        if not self._point_on_image(x, y):
            return

        point = QPointF(x, y)
        if not self.measuring:
            self.clearMeasurement()
            self.first_point = point
            self.measuring = True
            if self.shadow_mode:
                self.point1_item = self._add_marker(point, fill=SHADOW_COLOUR)
                self._add_shadow_point_label(self.tr("B"), point)
            else:
                self.point1_item = self._add_marker(point, fill=LENGTH_POINT_COLOUR)
            return

        self.second_point = point
        self.measuring = False
        self._remove_item(self.temp_line_item)
        self.temp_line_item = None

        if self.shadow_mode:
            # Hollow ring on the tip tells the two ends apart when zoomed out.
            self.point2_item = self._add_marker(point, outline=SHADOW_COLOUR)
            self._add_shadow_point_label(self.tr("T"), point)
            self.line_item = self._add_line(self.first_point, point, SHADOW_COLOUR)
            self._start_shadow_estimate()
        else:
            self.point2_item = self._add_marker(point, fill=LENGTH_POINT_COLOUR)
            self.line_item = self._add_line(self.first_point, point, LENGTH_LINE_COLOUR)
            self.calculateDistance()

    def onMouseMove(self, pos):
        """Follow the cursor with a dashed line from the first point.

        Args:
            pos: QPoint with the image pixel under the cursor, or (-1, -1)
                when the cursor is off the image.
        """
        if not self.measuring or self.first_point is None or self._torn_down:
            return
        if pos.x() < 0 or pos.y() < 0:
            # Off the image: hide the line rather than drag it to (-1, -1).
            if self.temp_line_item is not None:
                self.temp_line_item.setVisible(False)
            return
        # The signal reports the pixel; the line ends at its centre.
        end = QPointF(pos.x() + 0.5, pos.y() + 0.5)
        if self.temp_line_item is None:
            colour = SHADOW_COLOUR if self.shadow_mode else RUBBER_BAND_COLOUR
            self.temp_line_item = self._add_line(self.first_point, end, colour, dashed=True)
        else:
            self.temp_line_item.setLine(QLineF(self.first_point, end))
            self.temp_line_item.setVisible(True)

    def _on_shadow_mode_toggled(self, checked):
        """Switch the dialog between length and shadow-height modes.

        Toggling clears the current measurement and swaps which result
        groups are visible.
        """
        self.shadow_mode = checked
        self.clearMeasurement()
        self.gsd_group.setVisible(not checked)
        self.distance_group.setVisible(not checked)
        self.shadow_group.setVisible(checked)
        self.setWindowTitle(self.tr("Measure Shadow Height") if checked else self.tr("Measure Distance"))
        self._update_instructions_text()

    # ------------------------------------------------------------------
    # distance
    # ------------------------------------------------------------------

    def calculateDistance(self):
        """Calculate and display the distance between the two points."""
        if self.first_point is None or self.second_point is None:
            return

        self._remove_item(self.distance_text_item)
        self.distance_text_item = None
        self.last_ground_length = None
        self.distance_display.setToolTip("")

        if self._gsd_input.state == GsdInput.INVALID:
            self.distance_display.setText(self.tr("Invalid GSD"))
            return

        result = MeasurementService.ground_length(
            (self.first_point.x(), self.first_point.y()),
            (self.second_point.x(), self.second_point.y()),
            self._context, self.manual_gsd)
        self.last_ground_length = result

        if result.outcome == GroundLength.NO_GSD:
            self.distance_display.setText(self.tr("No GSD value"))
            return
        if result.outcome == GroundLength.ABOVE_HORIZON:
            self.distance_display.setText(self.tr("Point above the horizon"))
            self.distance_display.setToolTip(self.tr(
                "One of the points looks at or above the horizon, so it has "
                "no position on the ground to measure to."))
            return

        distance_str = FormatHelper.format_measured_distance(result.length_cm, self.distance_unit)
        self.distance_display.setText(distance_str)
        if result.method == GroundLength.METHOD_MANUAL:
            self.distance_display.setToolTip(self.tr("Measured with the GSD you entered."))
        elif result.method == GroundLength.METHOD_CAMERA_MODEL:
            self.distance_display.setToolTip(self.tr(
                "Measured by projecting both points to the ground with the "
                "image's camera model, which accounts for camera tilt."))
        else:
            self.distance_display.setToolTip(self.tr("Measured with the image's average GSD."))

        mid = (self.first_point + self.second_point) / 2.0
        self.distance_text_item = self._add_label(
            mid,
            '<div style="background-color: rgba(0, 0, 0, 180); color: #00ff00; padding: 2px;">'
            f'{escape(distance_str)}</div>',
            point_size=12)

    # ------------------------------------------------------------------
    # shadow height
    # ------------------------------------------------------------------

    def _runner(self):
        """The shared background runner, connected on first use."""
        if self._shadow_runner is None:
            self._shadow_runner = ShadowEstimateRunner.instance()
            self._shadow_runner.finished.connect(self._on_shadow_estimate_finished)
        return self._shadow_runner

    def _start_shadow_estimate(self, allow_azimuth_override=False):
        """Estimate the height from the two clicks, off the GUI thread.

        The estimate reads metadata and samples the terrain model - over the
        network on a cold cache - so it runs in the background and the
        dialog says so meanwhile.
        """
        self._clear_shadow_result_overlays()
        self._last_shadow_result = None
        self.shadow_details.setText("")
        self.shadow_warnings.setText("")
        self.shadow_override_button.setVisible(False)

        image = self._context.image
        if not image or not image.get('path'):
            self.shadow_height_display.setText(self.tr("Image metadata unavailable"))
            return

        if self.shadow_estimator is None:
            self.shadow_estimator = ShadowHeightEstimator()

        self.shadow_height_display.setText(self.tr("Estimating…"))
        self._shadow_request_id = self._runner().submit(
            self.shadow_estimator.estimate,
            dict(image),
            (self.first_point.x(), self.first_point.y()),
            (self.second_point.x(), self.second_point.y()),
            allow_azimuth_override=allow_azimuth_override,
            use_terrain=self._context.use_terrain,
            agl_override_m=self._context.agl_override_m,
        )

    @Slot(int, object)
    def _on_shadow_estimate_finished(self, request_id, result):
        """Show a finished estimate - unless the operator has moved on."""
        if self._torn_down or request_id != self._shadow_request_id:
            return
        self._shadow_request_id = None
        if isinstance(result, Exception):
            self.shadow_height_display.setText(self.tr("Estimate failed"))
            self.shadow_warnings.setText(str(result))
            self.shadowEstimateFinished.emit(None)
            return
        self._last_shadow_result = result
        self._render_shadow_result_in_dialog(result)
        self._render_shadow_result_on_image(result)
        self.shadowEstimateFinished.emit(result)

    @property
    def shadow_estimate_pending(self):
        """Whether a shadow estimate is running for the current clicks."""
        return self._shadow_request_id is not None

    def _on_shadow_override_clicked(self):
        """Re-run the most recent shadow measurement with the azimuth gate relaxed."""
        if self.first_point is None or self.second_point is None:
            return
        self._start_shadow_estimate(allow_azimuth_override=True)

    def _format_length(self, value_m):
        """Format a length (in metres) per the user's distance-unit preference."""
        return FormatHelper.format_length(value_m, self.distance_unit)

    def _render_shadow_result_in_dialog(self, result):
        """Update the result group with the estimator's verdict."""
        if result.confidence == 'rejected':
            self.shadow_height_display.setText(self.tr("Rejected"))
            self.shadow_details.setText("")
            self.shadow_warnings.setText(self._rejection_text(result))
            self.shadow_override_button.setVisible(bool(result.azimuth_override_available))
            return

        height_str = self._format_length(result.height_m)
        sigma_str = self._format_length(result.sigma_m)
        self.shadow_height_display.setText(f"{height_str} ± {sigma_str}")

        lines = [
            self.tr("Sun: elevation {elevation}°, azimuth {azimuth}°").format(
                elevation=_deg(result.sun_elev_deg), azimuth=_deg(result.sun_az_deg)),
            self.tr("Shadow azimuth measured {azimuth}° (Δ {delta}°)").format(
                azimuth=_deg(result.measured_shadow_az_deg),
                delta=_deg(result.delta_az_deg, signed=True)),
            self.tr("Horizontal distance: {distance}, terrain Δh: {delta_h}").format(
                distance=self._format_length(result.horizontal_dist_m),
                delta_h=self._format_length(result.elev_delta_m)),
        ]
        source = self._elevation_source_text(result.dem_source)
        if result.terrain_resolution_m:
            lines.append(self.tr("Elevation source: {source} ({resolution} m)").format(
                source=source, resolution=f"{result.terrain_resolution_m:.1f}"))
        else:
            lines.append(self.tr("Elevation source: {source}").format(source=source))
        self.shadow_details.setText("\n".join(lines))
        self.shadow_warnings.setText("\n".join(self._warning_texts(result)))
        self.shadow_override_button.setVisible(False)

    def _elevation_source_text(self, source):
        """Name the ground-elevation source in the operator's language."""
        if source == 'terrain':
            return self.tr("terrain model (DEM)")
        if source == 'flat':
            return self.tr("none (flat ground assumed)")
        if source == 'refined':
            return self.tr("image alignment")
        if source == 'refined_terrain':
            return self.tr("image alignment and terrain model")
        if source == 'user':
            return self.tr("position set by the operator")
        if not source:
            return self.tr("n/a")
        return str(source)  # unknown names pass through rather than vanish

    def _rejection_text(self, result):
        """The rejection reason in the operator's language."""
        code = result.rejection_code
        params = result.rejection_params or {}
        if code == shadow_codes.REJECT_EXIF_UNREADABLE:
            return self.tr("Could not read the image's EXIF metadata: {error}").format(
                error=params.get('error', ''))
        if code == shadow_codes.REJECT_CAPTURE_TIME_UNRESOLVED:
            return self.tr(
                "Cannot tell when the image was taken in UTC, so the sun's position is "
                "unknown. This needs GPSDateStamp and GPSTimeStamp, DateTimeOriginal "
                "with OffsetTimeOriginal, or an XMP CreateDate/ModifyDate with a time "
                "zone offset.")
        if code == shadow_codes.REJECT_IMAGE_UNREADABLE:
            return self.tr("Could not load the image to place the clicks on the ground: {error}").format(
                error=params.get('error', ''))
        if code == shadow_codes.REJECT_NO_GPS:
            return self.tr(
                "Cannot place the clicks on the ground: the image has no GPS "
                "coordinates in its EXIF.")
        if code == shadow_codes.REJECT_NO_CAMERA_PROFILE:
            camera = params.get('camera')
            if camera:
                return self.tr(
                    "Cannot place the clicks on the ground: drones.csv has no camera "
                    "profile for {camera} (sensor size and focal length are needed).").format(
                        camera=camera)
            return self.tr(
                "Cannot place the clicks on the ground: drones.csv has no camera "
                "profile for this camera (sensor size and focal length are needed).")
        if code == shadow_codes.REJECT_AIRFRAME_NO_AGL:
            return self.tr(
                "Cannot place the clicks on the ground: this airframe imagery has no "
                "altitude. The WALDO pre-pass writes per-image altitude and gimbal "
                "angles into the XMP when the results are opened; reopen them and "
                "let it finish.")
        if code == shadow_codes.REJECT_NO_ALTITUDE:
            return self.tr(
                "Cannot place the clicks on the ground: the image has no "
                "RelativeAltitude in its XMP and no terrain-derived altitude. Check "
                "that the drone recorded altitude, or set an altitude override.")
        if code == shadow_codes.REJECT_PITCH_ABOVE_HORIZON:
            return self.tr(
                "Cannot place the clicks on the ground: the camera pitch is {pitch}°, "
                "level with or above the horizon.").format(pitch=_deg(params.get('pitch')))
        if code == shadow_codes.REJECT_MISSED_GROUND:
            if params.get('point') == shadow_codes.POINT_TIP:
                return self.tr(
                    "The shadow-tip click could not be placed on the ground: its line "
                    "of sight misses the terrain data or is above the horizon. Click "
                    "on the ground.")
            return self.tr(
                "The base click could not be placed on the ground: its line of sight "
                "misses the terrain data or is above the horizon. Click on the ground.")
        if code == shadow_codes.REJECT_SAME_GROUND_POINT:
            return self.tr(
                "The base and shadow-tip clicks land on the same ground point. Pick "
                "two clearly different points.")
        if code == shadow_codes.REJECT_SUN_TOO_LOW:
            return self.tr(
                "The sun is too low ({elevation}°). Shadow geometry is unreliable "
                "below 5°.").format(elevation=_deg(params.get('elevation')))
        if code == shadow_codes.REJECT_SUN_TOO_HIGH:
            return self.tr(
                "The sun is nearly overhead ({elevation}°). Shadows are too short to "
                "measure reliably above 85°.").format(elevation=_deg(params.get('elevation')))
        if code == shadow_codes.REJECT_AZIMUTH_MISMATCH:
            return self.tr(
                "The drawn line is {delta}° off the expected shadow direction (sun "
                "azimuth {azimuth}°). Click the object's base first, then the tip of "
                "its shadow.").format(
                    delta=_deg(params.get('delta'), signed=True),
                    azimuth=_deg(params.get('sun_az')))
        if code == shadow_codes.REJECT_NON_POSITIVE_HEIGHT:
            return self.tr(
                "The computed height is zero or negative ({height}). The base and "
                "tip clicks are probably reversed.").format(
                    height=self._format_length(params.get('height_m')))
        return result.rejection_reason or self.tr("Rejected")

    def _warning_texts(self, result):
        """The estimate's warnings in the operator's language."""
        codes = getattr(result, 'warning_codes', None)
        if not codes:
            return [w for w in result.warnings if w]
        texts = []
        for code, params in codes:
            if code == shadow_codes.WARN_NO_DEM:
                texts.append(self.tr(
                    "No terrain model covers this location, so flat ground is assumed "
                    "and the estimate ignores slope."))
            elif code == shadow_codes.WARN_AZIMUTH_OVERRIDE:
                texts.append(self.tr(
                    "The shadow direction is {delta}° off the expected direction. "
                    "Override accepted, but the estimate is sensitive to this "
                    "mismatch.").format(delta=_deg(params.get('delta'))))
            elif code == shadow_codes.WARN_AZIMUTH:
                texts.append(self.tr(
                    "The shadow direction differs from the expected one by {delta}°; "
                    "the result may be inaccurate.").format(delta=_deg(params.get('delta'))))
        return texts

    def _build_image_label_text(self, result):
        """The short result label drawn beside the shadow line."""
        if result.confidence == 'rejected':
            return self.tr("Rejected")
        return self.tr("H ≈ {height} ± {sigma}  ☉ {elevation}° az {azimuth}°").format(
            height=self._format_length(result.height_m),
            sigma=self._format_length(result.sigma_m),
            elevation=_deg(result.sun_elev_deg, places=0),
            azimuth=_deg(result.sun_az_deg, places=0))

    def _render_shadow_result_on_image(self, result):
        """Overlay the result label and a base-to-tip arrow on the image."""
        self._clear_shadow_result_overlays()
        if self.first_point is None or self.second_point is None:
            return

        mid = (self.first_point + self.second_point) / 2.0
        dx = self.second_point.x() - self.first_point.x()
        dy = self.second_point.y() - self.first_point.y()
        length = math.hypot(dx, dy)
        if length > 0:
            # Built in screen pixels around the midpoint. The view only
            # scales uniformly, so the scene direction is the screen one.
            ux, uy = dx / length, dy / length
            s = ARROW_SIZE_PX
            arrow = QGraphicsPolygonItem(QPolygonF([
                QPointF(ux * s, uy * s),
                QPointF(-uy * s * 0.5, ux * s * 0.5),
                QPointF(uy * s * 0.5, -ux * s * 0.5),
            ]))
            arrow.setPos(mid)
            arrow.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            arrow.setBrush(QBrush(SHADOW_COLOUR))
            pen = QPen(SHADOW_COLOUR, 1)
            pen.setCosmetic(True)
            arrow.setPen(pen)
            self.shadow_graphics.append(self._add_item(arrow))

        # Colour-coded by confidence so a glance at the image tells you
        # whether to trust the number.
        if result.confidence == 'rejected':
            text_color = 'red'
        elif result.confidence == 'warning':
            text_color = '#ffcc00'
        else:
            text_color = '#ffd700'
        label = self._add_label(
            mid,
            f'<div style="background-color: rgba(0,0,0,180); color: {text_color}; '
            f'padding: 2px; font-weight: bold;">{escape(self._build_image_label_text(result))}</div>',
            offset=(ARROW_SIZE_PX, ARROW_SIZE_PX), point_size=11)
        self.shadow_graphics.append(label)

    def _clear_shadow_result_overlays(self):
        """Remove the result arrow and label; keep the points, line and B/T."""
        for item in self.shadow_graphics:
            self._remove_item(item)
        self.shadow_graphics = []

    # ------------------------------------------------------------------
    # overlay items
    # ------------------------------------------------------------------

    def _add_item(self, item):
        """Put an overlay item on the viewer's scene above the image."""
        item.setZValue(OVERLAY_Z)
        item.setAcceptedMouseButtons(Qt.NoButton)
        scene = getattr(self.image_viewer, 'scene', None)
        if scene is not None:
            scene.addItem(item)
        return item

    @staticmethod
    def _remove_item(item):
        """Take an overlay item off whatever scene still holds it."""
        if item is None:
            return
        try:
            scene = item.scene()
            if scene is not None:
                scene.removeItem(item)
        except RuntimeError:
            pass  # the C++ item went with its scene

    def _add_marker(self, point, fill=None, outline=None):
        """A point marker of constant screen size.

        Pass ``fill`` for a filled disc; pass only ``outline`` for a hollow
        ring (the shadow tip).
        """
        r = MARKER_RADIUS_PX
        item = QGraphicsEllipseItem(-r, -r, 2 * r, 2 * r)
        item.setPos(point)
        item.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
        if fill is not None:
            item.setBrush(QBrush(fill))
            pen = QPen(QColor(255, 255, 255), 1.5)
        else:
            item.setBrush(QBrush(Qt.NoBrush))
            pen = QPen(outline, 2.5)
        pen.setCosmetic(True)
        item.setPen(pen)
        return self._add_item(item)

    def _add_line(self, start, end, colour, dashed=False):
        """A line between two scene points, drawn at constant screen width."""
        item = QGraphicsLineItem(QLineF(start, end))
        pen = QPen(colour, LINE_WIDTH_PX, Qt.DashLine if dashed else Qt.SolidLine)
        pen.setCosmetic(True)
        item.setPen(pen)
        return self._add_item(item)

    def _add_label(self, anchor, html, offset=(8, 8), point_size=12):
        """A text label at constant screen size, offset from ``anchor`` in screen pixels."""
        item = QGraphicsTextItem()
        font = QFont()
        font.setPointSize(point_size)
        font.setBold(True)
        item.setFont(font)
        item.setHtml(html)
        item.setPos(anchor)
        item.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
        item.setTransform(QTransform.fromTranslate(*offset))
        return self._add_item(item)

    def _add_shadow_point_label(self, letter, point):
        """Add a 'B' / 'T' glyph next to a shadow end point."""
        colour = SHADOW_COLOUR
        label = self._add_label(
            point,
            f'<div style="color: rgb({colour.red()},{colour.green()},{colour.blue()}); '
            f'font-weight: bold;">{escape(letter)}</div>',
            offset=(MARKER_RADIUS_PX + 2, -(MARKER_RADIUS_PX + 20)), point_size=10)
        self._shadow_point_labels.append(label)

    def clearMeasurement(self):
        """Clear all measurement graphics and results."""
        for item in [self.line_item, self.point1_item, self.point2_item,
                     self.temp_line_item, self.distance_text_item,
                     *self._shadow_point_labels, *self.shadow_graphics]:
            self._remove_item(item)

        self.line_item = None
        self.point1_item = None
        self.point2_item = None
        self.temp_line_item = None
        self.distance_text_item = None
        self._shadow_point_labels = []
        self.shadow_graphics = []
        self.first_point = None
        self.second_point = None
        self.measuring = False
        self.last_ground_length = None
        # A running estimate is for points that no longer exist.
        self._shadow_request_id = None
        self._last_shadow_result = None
        self.distance_display.setText("--")
        self.distance_display.setToolTip("")
        self.shadow_height_display.setText("--")
        self.shadow_details.setText("")
        self.shadow_warnings.setText("")
        self.shadow_override_button.setVisible(False)

    # ------------------------------------------------------------------
    # closing
    # ------------------------------------------------------------------

    def _teardown(self):
        """Release the viewer: stop taking its clicks and clear the overlay.

        Runs once, however the dialog closes. Escape and reject() end in
        done() without a closeEvent, so cleanup that lived only in
        closeEvent left the viewer capturing clicks for a hidden dialog.
        """
        if self._torn_down:
            return
        self._torn_down = True
        self._shadow_request_id = None
        if self._shadow_runner is not None:
            try:
                self._shadow_runner.finished.disconnect(self._on_shadow_estimate_finished)
            except (RuntimeError, TypeError):
                pass
        try:
            self.image_viewer.leftMouseButtonPressed.disconnect(self.onImageClick)
            self.image_viewer.mousePositionOnImageChanged.disconnect(self.onMouseMove)
            end_capture = getattr(self.image_viewer, 'end_point_capture', None)
            if callable(end_capture):
                end_capture(self)
        except (RuntimeError, TypeError):
            pass  # the viewer is already being destroyed
        self.clearMeasurement()

    def done(self, result):
        """Close, by any route - Close, Escape, the title bar, or the viewer."""
        self._teardown()
        super().done(result)

    def closeEvent(self, event):
        """Handle dialog close event."""
        self._teardown()
        super().closeEvent(event)


def _deg(value, signed=False, places=1):
    """An angle for display; '?' when the estimator did not produce one."""
    if value is None:
        return "?"
    return f"{value:+.{places}f}" if signed else f"{value:.{places}f}"
