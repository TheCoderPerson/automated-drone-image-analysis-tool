"""
UnifiedMapExportController - Handles unified map export functionality.

This controller coordinates all map export operations, combining image locations,
flagged AOIs, and coverage extent into a single export to either KML file or CalTopo.
"""

from PySide6.QtWidgets import QFileDialog, QMessageBox, QDialog, QApplication
from core.views.images.viewer.dialogs.MapExportDialog import MapExportDialog
from core.views.images.viewer.dialogs.ExportProgressDialog import ExportProgressDialog
from core.services import AOIDuplicateService
from core.services.export.KMLGeneratorService import KMLGeneratorService
from core.services.image.CoverageExtentService import CoverageExtentService
from core.services.LoggerService import LoggerService
from core.controllers.images.viewer.exports.CalTopoExportController import CalTopoExportController
from PySide6.QtCore import QThread, Signal
from core.services.image.ImageService import ImageService
from core.services.image.AOIService import AOIService
from core.views.images.viewer.dialogs.CalTopoMethodDialog import CalTopoMethodDialog
from core.services.image.WingtraDataService import resolve_altitude_ft
from core.services.export.ExportOptionsService import ExportOptionsService
from core.services.export.ExportProvenanceService import ExportProvenance
from helpers.FormatHelper import FormatHelper
from helpers.LocationInfo import LocationInfo
from helpers.ThreadHelper import release_when_finished
from helpers.TranslationMixin import TranslationMixin
import simplekml
import traceback


class UnifiedMapExportThread(QThread):
    """Thread for generating unified map exports."""

    # "The export succeeded". Deliberately not called ``finished``: a
    # ``finished = Signal()`` has the same signature as QThread's own and
    # PySide binds the name to *that* signal, which also fires whenever
    # run() returns. The success handler therefore ran a second time after
    # every export - and once after every cancel and every error, announcing
    # "completed successfully" for an export that had just been abandoned.
    completed = Signal()
    errorOccurred = Signal(str)
    progressUpdated = Signal(int, int, str)
    canceled = Signal()

    # Why a flagged AOI did not become a placemark. Stable codes: the
    # controller turns them into the operator's language.
    UNPLACED_NO_GPS = 'no_gps'
    UNPLACED_ERROR = 'error'

    def __init__(self, kml_service, coverage_service, images, flagged_aois,
                 include_locations, include_images_without_flagged_aois, include_flagged_aois, include_coverage,
                 output_path, custom_altitude_ft=None, use_terrain=True,
                 flight_images=None, provenance=None, logger=None):
        """
        Initialize the export thread.

        Args:
            kml_service: KMLGeneratorService instance
            coverage_service: CoverageExtentService instance
            images: The viewer's image list (images with AOIs); ``flagged_aois``
                is keyed by index into this list.
            flagged_aois: Dictionary mapping image indices to flagged AOI indices
            include_locations: Whether to include image locations
            include_images_without_flagged_aois: Whether to include images without flagged AOIs in location export
            include_flagged_aois: Whether to include flagged AOIs
            include_coverage: Whether to include coverage extent
            output_path: Path to save the KML file
            custom_altitude_ft: Optional custom altitude in feet
            use_terrain: Whether to use terrain elevation data
            flight_images: Every image of the flight, including the frames
                that produced no detection. Coverage is computed from these;
                ``images`` is used when it is not given.
            provenance: Optional ExportProvenance written into the document.
            logger: Optional LoggerService instance
        """
        super().__init__()
        self.kml_service = kml_service
        self.coverage_service = coverage_service
        self.images = images
        self.flagged_aois = flagged_aois
        self.include_locations = include_locations
        self.include_images_without_flagged_aois = include_images_without_flagged_aois
        self.include_flagged_aois = include_flagged_aois
        self.include_coverage = include_coverage
        self.output_path = output_path
        self.custom_altitude_ft = custom_altitude_ft
        self.use_terrain = use_terrain
        self.flight_images = flight_images if flight_images else images
        self.provenance = provenance
        self.logger = logger or LoggerService()
        self._cancelled = False

        # What actually reached the document, read by the controller once the
        # thread has finished. A completed export is not the same thing as a
        # complete one: AOIs whose image has no usable position are left out,
        # and the operator has to be told which.
        self.placed_aois = 0
        self.approximate_aois = 0       # placed at the image position instead
        self.unplaced_aois = []         # [(image name, AOI label, reason code)]
        self.coverage_image_count = 0
        self.coverage_skipped_count = 0
        self.coverage_polygon_count = 0

    def cancel(self):
        """Cancel the export operation."""
        self._cancelled = True

    def is_cancelled(self):
        """Check if operation is cancelled."""
        return self._cancelled

    def _has_flagged_aois(self, img_idx):
        """Whether the viewer image at *img_idx* has at least one flagged AOI."""
        return bool(self.flagged_aois.get(img_idx))

    def images_for_locations(self):
        """The images that get a location marker.

        With "Include images without flagged AOIs" on, that is every frame of
        the flight - not only the ones the results file lists, which are the
        frames that produced a detection.
        """
        if not self.include_locations:
            return []
        if self.include_images_without_flagged_aois:
            pool = self.flight_images
        else:
            pool = [img for img_idx, img in enumerate(self.images) if self._has_flagged_aois(img_idx)]
        return [img for img in pool if not img.get('hidden', False)]

    def images_for_coverage(self):
        """The images the coverage area is computed from: the whole flight.

        Coverage answers "what ground was photographed", which depends on
        every frame and not on which of them happened to be exported as a
        marker. Tying it to the marker selection drew the searched area as
        the footprint of the flagged frames alone - a few scattered patches
        standing in for a flight that covered everything between them.
        """
        if not self.include_coverage:
            return []
        return [img for img in self.flight_images if not img.get('hidden', False)]

    def flagged_aoi_count(self):
        """How many flagged AOIs the export will try to place."""
        if not self.include_flagged_aois:
            return 0
        total = 0
        for img_idx, aoi_indices in self.flagged_aois.items():
            if img_idx >= len(self.images) or self.images[img_idx].get('hidden', False):
                continue
            aoi_count = len(self.images[img_idx].get('areas_of_interest', []))
            total += sum(1 for aoi_idx in aoi_indices if aoi_idx < aoi_count)
        return total

    def total_steps(self):
        """Progress steps for the whole export, for sizing a progress bar."""
        return len(self.images_for_locations()) + self.flagged_aoi_count() + len(self.images_for_coverage())

    def run(self):
        """Execute the export operation."""
        try:
            images_for_locations = self.images_for_locations()
            images_for_coverage = self.images_for_coverage()
            total_aois = self.flagged_aoi_count()
            total_steps = len(images_for_locations) + total_aois + len(images_for_coverage)
            current_step = 0

            if self.provenance is not None:
                self.kml_service.set_document_info("ADIAT Map Export", self.provenance.lines())

            # Export image locations
            if self.include_locations:
                self.progressUpdated.emit(current_step, total_steps, self.tr("Exporting image locations..."))

                def location_progress(current, total, message):
                    if self.is_cancelled():
                        return
                    self.progressUpdated.emit(current_step + current, total_steps, message)

                self.kml_service.generate_image_locations_kml(
                    images_for_locations,
                    progress_callback=location_progress,
                    cancel_check=self.is_cancelled
                )

                if self.is_cancelled():
                    self.canceled.emit()
                    return

                current_step += len(images_for_locations)

            # Export flagged AOIs
            if self.include_flagged_aois:
                self.progressUpdated.emit(current_step, total_steps, self.tr("Exporting flagged AOIs..."))
                if not self._add_flagged_aois(current_step, total_steps):
                    self.canceled.emit()
                    return
                current_step += total_aois

            # Export coverage extent
            if self.include_coverage:
                self.progressUpdated.emit(current_step, total_steps, self.tr("Calculating coverage extent..."))
                if not self._add_coverage(images_for_coverage, current_step, total_steps):
                    self.canceled.emit()
                    return

            # Nothing is on disk yet, so a cancel up to here leaves no file.
            if self.is_cancelled():
                self.canceled.emit()
                return

            self.progressUpdated.emit(total_steps, total_steps, self.tr("Saving map file..."))
            self.kml_service.save_kml(self.output_path)

            self.completed.emit()

        except Exception as e:
            error_msg = f"{str(e)}\n\n{traceback.format_exc()}"
            self.errorOccurred.emit(error_msg)

    def _record_unplaced(self, image, image_name, aoi_indices, reason):
        """Note every flagged AOI of *image* as left out of the document."""
        aois = image.get('areas_of_interest', [])
        for aoi_idx in sorted(aoi_indices):
            if aoi_idx < len(aois):
                self.unplaced_aois.append((image_name, FormatHelper.aoi_label(aois[aoi_idx], aoi_idx), reason))

    def _add_flagged_aois(self, current_step, total_steps):
        """Add a placemark for every flagged AOI.

        Returns:
            bool: False when the export was cancelled part-way.
        """
        current_aoi = 0
        duplicate_sightings = AOIDuplicateService.sightings_by_primary(self.images)

        for img_idx, aoi_indices in self.flagged_aois.items():
            if self.is_cancelled():
                return False

            if img_idx >= len(self.images):
                continue

            image = self.images[img_idx]

            # Skip hidden images
            if image.get('hidden', False):
                continue

            image_name = image.get('name', f'Image {img_idx + 1}')
            image_path = image.get('path', '')
            aois = image.get('areas_of_interest', [])

            try:
                # Metadata only, shared by this image's AOIs below:
                # placemarks never need the decoded pixels
                calculated_bearing = image.get('bearing', None)
                image_service = ImageService(image_path, image.get('mask_path', ''),
                                             calculated_bearing=calculated_bearing, defer_load=True)

                # Get GPS from EXIF data
                image_gps = LocationInfo.get_gps(exif_data=image_service.exif_data)
            except Exception as e:
                # These used to vanish: the export finished, reported
                # success, and the AOIs were simply not in the file.
                self.logger.error(f"Map export: could not read {image_path or image_name} for its flagged AOIs: {e}")
                self._record_unplaced(image, image_name, aoi_indices, self.UNPLACED_ERROR)
                continue

            if not image_gps:
                self.logger.warning(
                    f"Map export: {image_name} has no GPS position; its flagged AOIs were left out of the map")
                self._record_unplaced(image, image_name, aoi_indices, self.UNPLACED_NO_GPS)
                continue

            # This image's Wingtra AGL when there is no operator override -
            # the same order the GPS map and the stand-alone KML use, so an
            # exported AOI lands where the map shows it.
            altitude_ft = resolve_altitude_ft(image, self.custom_altitude_ft)

            for aoi_idx in sorted(aoi_indices):
                if self.is_cancelled():
                    return False

                if aoi_idx >= len(aois):
                    continue

                aoi = aois[aoi_idx]
                aoi_label = FormatHelper.aoi_label(aoi, aoi_idx)

                # Update progress
                current_aoi += 1
                self.progressUpdated.emit(
                    current_step + current_aoi,
                    total_steps,
                    self.tr("Processing {image} - {aoi}...").format(image=image_name, aoi=aoi_label)
                )

                try:
                    self._add_aoi_placemark(image, image_name, image_service, image_gps, aoi, aoi_label,
                                            altitude_ft, duplicate_sightings)
                except Exception as e:
                    self.logger.error(f"Map export: could not add {aoi_label} of {image_name}: {e}")
                    self.unplaced_aois.append((image_name, aoi_label, self.UNPLACED_ERROR))

        return True

    def _add_aoi_placemark(self, image, image_name, image_service, image_gps, aoi, aoi_label,
                           altitude_ft, duplicate_sightings):
        """Add one flagged AOI to the document."""
        center = aoi.get('center', [0, 0])
        area = aoi.get('area', 0)

        # Calculate AOI GPS coordinates with fallback
        aoi_lat = image_gps['latitude']
        aoi_lon = image_gps['longitude']
        estimated = False

        # Try to calculate precise AOI GPS
        aoi_service = AOIService(image, image_service=image_service)
        try:
            result = aoi_service.calculate_gps_with_custom_altitude(image, aoi, altitude_ft, self.use_terrain)

            if result:
                aoi_lat, aoi_lon = result
                estimated = True
                gps_note = "Estimated AOI GPS\n"
            else:
                gps_note = "Image GPS (calculation failed)\n"
        except Exception as e:
            self.logger.warning(f"Map export: AOI position calculation failed for {aoi_label} of {image_name}: {e}")
            gps_note = "Image GPS (calculation error)\n"

        # Get color information
        color_info = ""
        marker_rgb = None
        try:
            color_result = aoi_service.get_cached_or_representative_color(aoi)
            if color_result:
                marker_rgb = color_result['rgb']
                color_info = f"Color: Hue: {color_result['hue_degrees']}° {color_result['hex']}\n"
        except Exception:
            pass

        # Named by the AOI's run-wide number - the "#46" the viewer shows -
        # so the placemark, the CalTopo marker, the report and the ZIP
        # close-up all point at the same detection.
        placemark_name = f"{image_name} - {aoi_label}"

        # Get user comment
        user_comment = aoi.get('user_comment', '')

        # Build description
        description = ""
        if user_comment:
            description = f'"{user_comment}"\n\n'

        # Add confidence info if available
        confidence_info = ""
        if 'confidence' in aoi:
            confidence = aoi['confidence']
            score_type = aoi.get('score_type', 'unknown')
            confidence_info = f"Confidence: {confidence:.1f}% ({score_type})\n"

        description += (
            f"Flagged AOI from {image_name}\n"
            f"{gps_note}"
            f"{aoi_label}\n"
            f"Center: ({center[0]}, {center[1]})\n"
            f"Area: {area:.0f} pixels\n"
            f"{confidence_info}"
            f"{color_info}"
        )
        sightings_line = AOIDuplicateService.sightings_line(aoi, duplicate_sightings)
        if sightings_line:
            description += f"{sightings_line}\n"
        # A position computed with the operator's override cannot be
        # reproduced from the image alone, and a placemark often outlives
        # its document (copied into another map), so it says so itself.
        if self.provenance is not None and self.provenance.altitude_override_ft is not None:
            description += f"{self.provenance.altitude_line()}\n"

        # Add placemark to KML
        self.kml_service.add_aoi_placemark(
            placemark_name,
            aoi_lat,
            aoi_lon,
            description,
            marker_rgb
        )

        if estimated:
            self.placed_aois += 1
        else:
            self.approximate_aois += 1

    def _add_coverage(self, images_for_coverage, current_step, total_steps):
        """Add the coverage polygon(s) for the flight.

        Returns:
            bool: False when the export was cancelled part-way.
        """
        def coverage_progress(current, total, message):
            if self.is_cancelled():
                return
            self.progressUpdated.emit(current_step + current, total_steps, message)

        coverage_data = self.coverage_service.calculate_coverage_extents(
            images_for_coverage,
            progress_callback=coverage_progress,
            cancel_check=self.is_cancelled
        )

        if self.is_cancelled():
            return False

        polygons = (coverage_data or {}).get('polygons') or []
        self.coverage_image_count = (coverage_data or {}).get('image_count', 0) or 0
        self.coverage_skipped_count = (coverage_data or {}).get('skipped_count', 0) or 0
        self.coverage_polygon_count = len(polygons)

        # Add coverage polygons to the KML
        for idx, polygon_data in enumerate(polygons):
            coords = polygon_data['coordinates']
            area_sqm = polygon_data['area_sqm']
            area_sqkm = area_sqm / 1_000_000
            area_acres = area_sqm / 4046.86

            if len(polygons) == 1:
                poly_name = "Coverage Extent"
            else:
                poly_name = f"Coverage Area {idx + 1}"

            # Convert coordinates to KML format (lon, lat)
            kml_coords = [(lon, lat) for lat, lon in coords]

            # Create polygon
            pol = self.kml_service.kml.newpolygon(name=poly_name)
            pol.outerboundaryis = kml_coords

            pol.description = (
                f"Coverage area: {area_sqkm:.3f} km² ({area_acres:.2f} acres)\n"
                f"Area in square meters: {area_sqm:.0f} m²\n"
                f"Number of corners: {len(coords)}\n"
                f"Images contributing: {self.coverage_image_count}"
            )

            # Style the polygon
            pol.style.linestyle.color = simplekml.Color.rgb(0, 100, 200)
            pol.style.linestyle.width = 2
            pol.style.polystyle.color = simplekml.Color.changealphaint(100, simplekml.Color.rgb(0, 150, 255))
            pol.style.polystyle.outline = 1

        return True


class CoveragePodExportThread(QThread):
    """Thread for the Probability-of-Detection pass (compute + write outputs).

    Runs independently of the KML/CalTopo export so the existing export path is
    untouched. Emits ``podCompleted`` with the CoverageResult on success.
    """

    # Success only - see UnifiedMapExportThread.completed for why this is
    # not named ``finished``. Under that name a cancelled or failed POD pass
    # ended with a "POD coverage complete" toast.
    completed = Signal()
    errorOccurred = Signal(str)
    progressUpdated = Signal(int, int, str)
    canceled = Signal()
    podCompleted = Signal(object)

    def __init__(self, pod_service, images, output_dir):
        super().__init__()
        self.pod_service = pod_service
        self.images = images
        self.output_dir = output_dir
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def is_cancelled(self):
        return self._cancelled

    def run(self):
        try:
            from core.services.coverage.writers import write_all_outputs
            result = self.pod_service.calculate(
                self.images,
                progress_callback=lambda c, t, m: self.progressUpdated.emit(c, t, m),
                cancel_check=self.is_cancelled,
            )
            if result.cancelled or self.is_cancelled():
                self.canceled.emit()
                return
            self.progressUpdated.emit(1, 1, self.tr("Writing POD outputs..."))
            write_all_outputs(result, self.output_dir)
            self.podCompleted.emit(result)
            self.completed.emit()
        except Exception as e:
            self.errorOccurred.emit(f"{str(e)}\n\n{traceback.format_exc()}")


class UnifiedMapExportController(TranslationMixin):
    """
    Controller for managing unified map export functionality.

    Handles showing the export dialog and coordinating exports based on user selections.
    """

    # A message box listing hundreds of AOIs helps nobody; the log has them all.
    _MAX_LISTED_OMISSIONS = 10

    def __init__(self, parent_viewer, logger=None):
        """
        Initialize the unified map export controller.

        Args:
            parent_viewer: The main Viewer instance
            logger: Optional LoggerService instance
        """
        self.parent = parent_viewer
        self.logger = logger or LoggerService()
        self.export_thread = None
        self.progress_dialog = None
        # How the last KML export ended: 'finished', 'cancelled', 'error', or
        # None while it runs. Only a finished export has a file a POD pass
        # can embed its overlay into.
        self._kml_export_outcome = None
        self.pod_thread = None
        self.pod_progress_dialog = None
        self._pending_pod_result = None
        # KML/KMZ path a completed POD pass should embed its overlay into
        # (None outside a KML export with POD selected), plus the service
        # holding that document and the folder the POD products landed in.
        self._kml_pod_target = None
        self._last_kml_service = None
        self._pod_last_output_dir = None
        self._export_options_service = None

    def _export_options(self):
        """Where the dialog's choices are remembered between exports."""
        if self._export_options_service is None:
            self._export_options_service = ExportOptionsService(logger=self.logger)
        return self._export_options_service

    def sign_out_of_caltopo(self):
        """Forget the CalTopo logins saved on this computer (asks first)."""
        return CalTopoExportController(self.parent, self.logger).sign_out_of_caltopo()

    def show_export_dialog(self):
        """Show the unified map export dialog and handle export based on selections."""
        try:
            # Show export options dialog, as the operator last left it
            dialog = MapExportDialog(self.parent)
            dialog.set_options(self._export_options().load_map_options())

            if dialog.exec() != QDialog.Accepted:
                return  # User cancelled
            self._export_options().save_map_options(dialog.get_options())

            # Get user selections
            export_type = dialog.get_export_type()
            include_locations = dialog.should_include_locations()
            include_images_without_flagged_aois = dialog.should_include_images_without_flagged_aois()
            include_flagged_aois = dialog.should_include_flagged_aois()
            include_coverage = dialog.should_include_coverage()
            include_images = dialog.should_include_images() if export_type == 'caltopo' else False
            aoi_photo_mode = dialog.get_aoi_photo_mode() if export_type == 'caltopo' else 'full'
            include_pod = dialog.should_include_pod()
            show_pod_on_map = dialog.should_show_pod_on_map()

            # Validate selections (POD is a valid stand-alone selection).
            if not (include_locations or include_flagged_aois or include_coverage or include_pod):
                QMessageBox.warning(
                    self.parent,
                    self.tr("No Data Selected"),
                    self.tr("Please select at least one type of data to export.")
                )
                return

            # Handle export based on type
            if export_type == 'kml':
                self._kml_pod_target = None
                kml_path = self._export_to_kml(include_locations, include_images_without_flagged_aois,
                                               include_flagged_aois, include_coverage)
                if include_pod and kml_path:
                    # Embed the heatmap into the just-saved document when the
                    # POD pass completes (see _embed_pod_overlay_in_kml).
                    self._kml_pod_target = kml_path
                    self._run_pod_export(self._pod_dir_for_kml(kml_path), show_pod_on_map)
            else:  # caltopo
                # Show method selection dialog
                method_dialog = CalTopoMethodDialog(self.parent)
                method_dialog.sign_out_requested.connect(self.sign_out_of_caltopo)

                if method_dialog.exec() != QDialog.Accepted:
                    return  # User cancelled method selection

                method = method_dialog.get_selected_method()
                if method == 'api':
                    self._export_to_caltopo_via_api(include_locations, include_images_without_flagged_aois,
                                                    include_flagged_aois, include_coverage, include_images, aoi_photo_mode)
                else:  # browser
                    self._export_to_caltopo(include_locations, include_images_without_flagged_aois, include_flagged_aois,
                                            include_coverage, include_images, aoi_photo_mode)
                if include_pod:
                    pod_dir = QFileDialog.getExistingDirectory(
                        self.parent, self.tr("Select folder for POD coverage files"))
                    if pod_dir:
                        self._run_pod_export(pod_dir, show_pod_on_map)

        except Exception as e:
            self.logger.error(f"Error in unified map export: {str(e)}")
            QMessageBox.critical(
                self.parent,
                self.tr("Export Error"),
                self.tr("An error occurred during export:\n{error}").format(error=str(e))
            )

    def _export_to_kml(self, include_locations, include_images_without_flagged_aois, include_flagged_aois, include_coverage):
        """
        Export to KML file.

        Args:
            include_locations: Whether to include image locations
            include_images_without_flagged_aois: Whether to include images without flagged AOIs in location export
            include_flagged_aois: Whether to include flagged AOIs
            include_coverage: Whether to include coverage extent
        """
        try:
            # Show file save dialog (KMZ packs the POD overlay image into a
            # single self-contained file; plain KML references it as a sidecar).
            file_name, _ = QFileDialog.getSaveFileName(
                self.parent,
                self.tr("Save Map Export"),
                "",
                self.tr("KML files (*.kml);;KMZ files (*.kmz)")
            )

            if not file_name:  # User cancelled
                return None

            # Get custom altitude if available
            custom_alt = None
            if hasattr(self.parent, 'altitude_controller'):
                custom_alt = self.parent.altitude_controller.get_effective_altitude()

            # Get terrain preference
            use_terrain = getattr(self.parent, 'use_terrain_elevation', True)

            # Create services
            kml_service = KMLGeneratorService(custom_altitude_ft=custom_alt, use_terrain=use_terrain)
            coverage_service = CoverageExtentService(custom_altitude_ft=custom_alt, logger=self.logger, use_terrain=use_terrain)
            # Keep the document so a following POD pass can embed its overlay
            # and re-save (see _embed_pod_overlay_in_kml).
            self._last_kml_service = kml_service

            flagged_aois = self.parent.aoi_controller.flagged_aois
            flight_images = self._flight_image_set()

            # Create export thread
            release_when_finished(self.export_thread)
            self.export_thread = UnifiedMapExportThread(
                kml_service,
                coverage_service,
                self.parent.images,
                flagged_aois,
                include_locations,
                include_images_without_flagged_aois,
                include_flagged_aois,
                include_coverage,
                file_name,
                custom_alt,
                use_terrain,
                flight_images=flight_images,
                provenance=ExportProvenance.from_viewer(self.parent),
                logger=self.logger,
            )
            thread = self.export_thread

            # Create progress dialog
            self.progress_dialog = ExportProgressDialog(
                self.parent,
                title=self.tr("Generating Map Export"),
                total_items=thread.total_steps()
            )
            self.progress_dialog.set_title(self.tr("Exporting map data..."))

            # Connect signals
            self._kml_export_outcome = None
            thread.completed.connect(self._on_export_finished)
            thread.errorOccurred.connect(self._on_export_error)
            thread.progressUpdated.connect(self._on_progress_updated)
            thread.canceled.connect(self._on_export_cancelled)

            # Connect cancel button
            self.progress_dialog.cancel_requested.connect(thread.cancel)

            # Start the thread
            thread.start()

            # Show progress dialog
            self.progress_dialog.show()
            QApplication.processEvents()

            # Block until the thread reports how it ended.
            self.progress_dialog.exec()

            # A cancelled or failed export wrote no file. Returning its path
            # anyway started a POD pass for a document that does not exist.
            if self._kml_export_outcome != 'finished':
                return None
            return file_name

        except Exception as e:
            self.logger.error(f"Error exporting to KML: {str(e)}")
            QMessageBox.critical(
                self.parent,
                self.tr("Export Error"),
                self.tr("Failed to export to KML:\n{error}").format(error=str(e))
            )
            return None

    @staticmethod
    def _pod_dir_for_kml(kml_path):
        """Sibling subfolder next to the KML for the POD product set."""
        import os
        base = os.path.splitext(os.path.basename(kml_path))[0]
        return os.path.join(os.path.dirname(kml_path), f"{base}_coverage_pod")

    def _build_pod_service(self):
        """Construct a CoveragePodService from settings (fresh TerrainService for
        thread safety; canopy factory is optional until it ships)."""
        from core.services.terrain.TerrainService import TerrainService
        from core.services.coverage.params import PodParams
        from core.services.coverage.CoveragePodService import CoveragePodService

        settings = getattr(self.parent, 'settings_service', None)
        terrain = TerrainService(settings_service=settings)
        canopy = None
        try:
            from core.services.terrain.CanopyServiceFactory import create_canopy_service
            canopy = create_canopy_service(settings)
        except Exception:
            canopy = None

        custom_alt = None
        if hasattr(self.parent, 'altitude_controller'):
            custom_alt = self.parent.altitude_controller.get_effective_altitude()
        params = PodParams.from_settings(settings)
        return CoveragePodService(terrain, canopy, params,
                                  custom_altitude_ft=custom_alt, logger=self.logger)

    def run_pod(self, output_dir, show_on_map=True):
        """Public entry point for a standalone POD calculation (no KML/CalTopo
        export required) — used by the GPS Map View's Calculate POD button."""
        self._run_pod_export(output_dir, show_on_map)

    def _pod_image_set(self):
        """The image set POD coverage is computed over (see _flight_image_set)."""
        return self._flight_image_set()

    def _flight_image_set(self):
        """The FULL flight capture set (every image the drone took), not just
        the AOI-flagged subset the result XML carries. Coverage/POD answers
        "how well was this area searched", which depends on every frame,
        whether or not it flagged an AOI - and so does a location marker for
        "every image", which is what the option asks for.

        AOI images keep their richer dicts (bearing, mask, hidden, wingtra AGL)
        so POD reuses any computed geometry hints; source-only captures become
        minimal {path, name} entries (pose/GSD come from their EXIF/XMP). Falls
        back to the AOI subset when the full set is unavailable (e.g. the source
        folder is offline)."""
        source = getattr(self.parent, 'source_images', None)
        images = getattr(self.parent, 'images', None) or []
        if not source or not isinstance(source, (list, tuple)):
            return images
        by_path = {img.get('path'): img for img in images if img.get('path')}
        return [by_path.get(e.get('path')) or {'path': e.get('path'), 'name': e.get('name')}
                for e in source]

    def _run_pod_export(self, output_dir, show_on_map):
        """Run the POD pass on the full flight capture set (see _pod_image_set),
        write outputs, cache the result, and optionally show it on the map."""
        try:
            pod_service = self._build_pod_service()
        except Exception as e:
            self.logger.error(f"Failed to build POD service: {e}")
            QMessageBox.critical(
                self.parent, self.tr("POD Error"),
                self.tr("Could not start the POD calculation:\n{error}").format(error=str(e)))
            return

        self._pending_pod_result = None
        self._show_pod_on_map_requested = show_on_map
        self._pod_last_output_dir = output_dir

        pod_images = self._pod_image_set()
        self.pod_progress_dialog = ExportProgressDialog(
            self.parent, title=self.tr("Coverage / POD"), total_items=len(pod_images) + 2)
        self.pod_progress_dialog.set_title(self.tr("Calculating probability of detection..."))

        release_when_finished(self.pod_thread)
        self.pod_thread = CoveragePodExportThread(pod_service, pod_images, output_dir)
        self.pod_thread.podCompleted.connect(self._on_pod_completed)
        self.pod_thread.completed.connect(self._on_pod_finished)
        self.pod_thread.errorOccurred.connect(self._on_pod_error)
        self.pod_thread.progressUpdated.connect(self._on_pod_progress)
        self.pod_thread.canceled.connect(self._on_pod_cancelled)
        self.pod_progress_dialog.cancel_requested.connect(self.pod_thread.cancel)

        self.pod_thread.start()
        self.pod_progress_dialog.show()
        QApplication.processEvents()
        self.pod_progress_dialog.exec()

    def _on_pod_progress(self, current, total, message):
        if self.pod_progress_dialog:
            self.pod_progress_dialog.update_progress(current, total, message)
            QApplication.processEvents()

    def _on_pod_completed(self, result):
        self._pending_pod_result = result
        cache = getattr(self.parent, 'pod_result_cache', None)
        if cache is not None:
            # Record the terrain/canopy config so a later source change can
            # mark this result stale instead of silently re-rendering it.
            from core.services.coverage.CoverageResultCache import config_fingerprint
            fingerprint = config_fingerprint(getattr(self.parent, 'settings_service', None))
            cache.set_result(result, fingerprint)

    def _pod_completion_summary(self, result):
        """(message, color) telling the truth about a finished POD pass.

        A run where frames were skipped (beyond user-hidden ones) must not
        read identically to a clean run: it reports the skip count, singling
        out missing elevation data since that is user-fixable (download tiles).
        Fallback-served frames are surfaced as information, not a warning.
        """
        if result is None:
            return self.tr("POD coverage complete"), "#00C853"
        from core.services.coverage.contracts import (
            SKIP_HIDDEN, SKIP_NO_DEM, SKIP_NO_DEM_AT_NADIR)

        skipped = [s for s in (result.skipped or []) if s[1] != SKIP_HIDDEN]
        fallback = getattr(result, 'dem_fallback_frames', 0)
        if not skipped:
            if fallback:
                msg = self.tr(
                    "POD coverage complete — {count} frame(s) used online "
                    "elevation (outside local DEM)").format(count=fallback)
            else:
                msg = self.tr("POD coverage complete")
            color = "#00C853"
        else:
            attempted = result.image_count + len(skipped)
            no_dem = sum(1 for _, r in skipped if r in (SKIP_NO_DEM, SKIP_NO_DEM_AT_NADIR))
            msg = self.tr("POD complete — {skipped} of {total} frames skipped").format(
                skipped=len(skipped), total=attempted)
            if no_dem:
                msg += " " + self.tr("({count} without elevation data)").format(count=no_dem)
            color = "#FFA726"

        # Canopy that didn't cover the whole searched area silently overstates
        # POD there (no attenuation on bare-treated ground), so surface it.
        frac = getattr(result, 'canopy_coverage_fraction', None)
        if frac is not None and frac < 0.99:
            msg += " " + self.tr(
                "(canopy data covered {pct}% of the searched area)").format(
                    pct=int(round(frac * 100)))

        # Camera elevation basis. The takeoff elevation is the one number that
        # reveals a GPS-altitude datum mismatch (which the pipeline cannot detect
        # on its own), so it is shown for the user to check against the launch
        # point; falling back to reported AGL skews POD wherever the ground is
        # not at launch elevation, which is a warning.
        anchor = getattr(result, 'altitude_anchor_m', None)
        sources = getattr(result, 'altitude_source_counts', None) or {}
        if anchor is not None:
            msg += " " + self.tr("(takeoff elevation {elev})").format(
                elev=self._format_elevation(anchor))
        elif sources.get('agl_nadir'):
            msg += " " + self.tr(
                "(no takeoff elevation — POD is approximate over changing terrain)")
            color = "#FFA726"
        return msg, color

    def _format_elevation(self, elevation_m):
        """Elevation in the viewer's distance unit, for display only."""
        if getattr(self.parent, 'distance_unit', 'ft') == 'ft':
            return self.tr("{value} ft").format(value=int(round(elevation_m * 3.28084)))
        return self.tr("{value} m").format(value=int(round(elevation_m)))

    def _on_pod_finished(self):
        if self.pod_progress_dialog:
            self.pod_progress_dialog.accept()
        # Embed the heatmap into the exported KML/KMZ before anything else so
        # the file on disk is complete by the time the user is told about it.
        if self._pending_pod_result is not None and self._kml_pod_target:
            self._embed_pod_overlay_in_kml(self._pending_pod_result)
        if hasattr(self.parent, 'status_controller'):
            message, color = self._pod_completion_summary(self._pending_pod_result)
            self.parent.status_controller.show_toast(message, 5000, color=color)
        # Show on the viewer map if requested and the overlay is available.
        if self._pending_pod_result is not None and getattr(self, '_show_pod_on_map_requested', False):
            controller = getattr(self.parent, 'gps_map_controller', None)
            if controller is not None and hasattr(controller, 'enable_pod_overlay'):
                try:
                    controller.show_map()
                    controller.enable_pod_overlay()
                except Exception as e:
                    self.logger.warning(f"Could not show POD overlay: {e}")
        self._pending_pod_result = None

    def _embed_pod_overlay_in_kml(self, result):
        """Embed the POD heatmap into the exported document as a GroundOverlay.

        The plain export was already saved (crash-safe); this re-saves it with
        the overlay added. A ``.kmz`` target packs the PNG into the archive
        (self-contained); a ``.kml`` target references the PNG written into the
        sibling POD products folder. Failure leaves the original export intact
        and is surfaced as a warning, not an error.
        """
        kml_path = self._kml_pod_target
        self._kml_pod_target = None
        kml_service = self._last_kml_service
        if kml_service is None:
            return
        try:
            import os
            from core.services.coverage.writers import write_pod_overlay_png

            os.makedirs(self._pod_last_output_dir, exist_ok=True)
            png_path = os.path.join(self._pod_last_output_dir, "pod_overlay.png")
            box = write_pod_overlay_png(result, png_path)

            packed = str(kml_path).lower().endswith('.kmz')
            href = None
            if not packed:
                href = os.path.relpath(
                    png_path, os.path.dirname(os.path.abspath(kml_path))
                ).replace(os.sep, '/')

            description = self.tr(
                "Terrain and canopy aware probability-of-detection heatmap.")
            mean_pod = (result.stats or {}).get('mean_pod_covered')
            if mean_pod is not None:
                description += "\n" + self.tr(
                    "Mean POD over covered area: {pod}%").format(pod=round(mean_pod * 100))

            kml_service.add_pod_overlay(
                png_path, box, name=self.tr("POD Coverage"),
                description=description, packed=packed, href=href)
            kml_service.save_kml(kml_path)
            self.logger.info(f"POD overlay embedded into {kml_path}")
        except Exception as e:
            # The GeoTIFF products still exist; only the KML embedding failed.
            self.logger.error(f"Failed to embed POD overlay into {kml_path}: {e}")
            QMessageBox.warning(
                self.parent, self.tr("POD Overlay"),
                self.tr("The POD coverage was computed, but embedding it into the "
                        "exported file failed:\n{error}\n\nThe POD GeoTIFF products "
                        "were still written next to the export.").format(error=str(e)))

    def _on_pod_cancelled(self):
        self._kml_pod_target = None
        # The worker has stopped at a cancel check and is returning from
        # run(). It is never terminated: killing a thread inside a terrain
        # read or a file write leaves locks held and half-written products.
        release_when_finished(self.pod_thread)
        if self.pod_progress_dialog and self.pod_progress_dialog.isVisible():
            self.pod_progress_dialog.reject()
        if hasattr(self.parent, 'status_controller'):
            self.parent.status_controller.show_toast(
                self.tr("POD calculation cancelled"), 3000, color="#FFA726")

    def _on_pod_error(self, error_message):
        self._kml_pod_target = None
        if self.pod_progress_dialog and self.pod_progress_dialog.isVisible():
            self.pod_progress_dialog.reject()
        self.logger.error(f"POD export error: {error_message}")
        QMessageBox.critical(
            self.parent, self.tr("POD Error"),
            self.tr("POD calculation failed:\n{error}").format(error=error_message))

    def _export_to_caltopo(self, include_locations, include_images_without_flagged_aois, include_flagged_aois,
                           include_coverage, include_images=True, aoi_photo_mode='full'):
        """
        Export to CalTopo using browser-based authentication.

        Args:
            include_locations: Whether to include image locations
            include_images_without_flagged_aois: Whether to include images without flagged AOIs in location export
            include_flagged_aois: Whether to include flagged AOIs
            include_coverage: Whether to include coverage extent polygons
            include_images: Whether to upload photos to CalTopo markers
            aoi_photo_mode: Photo(s) to attach to flagged AOI markers ('full', 'thumbnail', or 'both')
        """
        try:
            # Use the existing CalTopo export controller
            caltopo_controller = CalTopoExportController(self.parent, self.logger)

            # Export markers and polygons based on selections
            exported = caltopo_controller.export_to_caltopo(
                self.parent.images,
                self.parent.aoi_controller.flagged_aois,
                include_flagged_aois=include_flagged_aois,
                include_locations=include_locations,
                include_images_without_flagged_aois=include_images_without_flagged_aois,
                include_coverage_area=include_coverage,
                include_images=include_images,
                aoi_photo_mode=aoi_photo_mode
            )
            # Discarding this made every failed export indistinguishable from a
            # successful one at this level.
            if not exported:
                self.logger.warning("CalTopo browser export did not complete")
            return exported

        except Exception as e:
            self.logger.error(f"Error exporting to CalTopo: {str(e)}")
            QMessageBox.critical(
                self.parent,
                self.tr("Export Error"),
                self.tr("Failed to export to CalTopo:\n{error}").format(error=str(e))
            )
            return False

    def _export_to_caltopo_via_api(self, include_locations, include_images_without_flagged_aois, include_flagged_aois,
                                   include_coverage, include_images=True, aoi_photo_mode='full'):
        """
        Export to CalTopo using API-based authentication.

        Args:
            include_locations: Whether to include image locations
            include_images_without_flagged_aois: Whether to include images without flagged AOIs in location export
            include_flagged_aois: Whether to include flagged AOIs
            include_coverage: Whether to include coverage extent polygons
            include_images: Whether to upload photos to CalTopo markers
            aoi_photo_mode: Photo(s) to attach to flagged AOI markers ('full', 'thumbnail', or 'both')
        """
        try:
            # Use the CalTopo export controller with API method
            caltopo_controller = CalTopoExportController(self.parent, self.logger)

            # Export markers and polygons based on selections using API
            caltopo_controller.export_to_caltopo_via_api(
                self.parent.images,
                self.parent.aoi_controller.flagged_aois,
                include_flagged_aois=include_flagged_aois,
                include_locations=include_locations,
                include_images_without_flagged_aois=include_images_without_flagged_aois,
                include_coverage_area=include_coverage,
                include_images=include_images,
                aoi_photo_mode=aoi_photo_mode
            )

        except Exception as e:
            self.logger.error(f"Error exporting to CalTopo via API: {str(e)}")
            QMessageBox.critical(
                self.parent,
                self.tr("Export Error"),
                self.tr("Failed to export to CalTopo:\n{error}").format(error=str(e))
            )

    def _on_progress_updated(self, current, total, message):
        """Handle progress updates from the export thread."""
        if self.progress_dialog:
            self.progress_dialog.update_progress(current, total, message)
            QApplication.processEvents()

    def _on_export_finished(self):
        """Handle successful completion of export."""
        self._kml_export_outcome = 'finished'
        if self.progress_dialog:
            self.progress_dialog.accept()

        problems = self._export_shortfalls(self.export_thread)
        if problems:
            # "Completed successfully" was shown even when flagged AOIs were
            # missing from the file. A map handed to a search team with a
            # detection silently absent is the failure that matters here.
            self.logger.warning("Map export completed with omissions: " + " | ".join(problems))
            QMessageBox.warning(
                self.parent,
                self.tr("Map Export Incomplete"),
                self.tr("The map file was saved, but it does not contain everything that was requested:")
                + "\n\n" + "\n\n".join(problems)
            )
            return

        if not hasattr(self.parent, 'status_controller'):
            return
        approximate = self._count(getattr(self.export_thread, 'approximate_aois', 0))
        if approximate:
            # On the map, but at the drone's position rather than their own.
            # Each placemark says so; the operator should know to look.
            self.parent.status_controller.show_toast(
                self.tr("Map export completed - {count} AOI(s) are marked at their image's "
                        "position (see each marker's description)").format(count=approximate),
                6000,
                color="#FFA726"
            )
            return
        self.parent.status_controller.show_toast(
            self.tr("Map export completed successfully!"),
            3000,
            color="#00C853"
        )

    @staticmethod
    def _count(value):
        """A thread counter as an int; 0 for anything that is not one."""
        if isinstance(value, bool) or not isinstance(value, int):
            return 0
        return max(0, value)

    def _export_shortfalls(self, thread):
        """What a finished export left out, as operator-readable paragraphs.

        Args:
            thread: The finished UnifiedMapExportThread (or None).

        Returns:
            list[str]: Empty when the document holds everything requested.
        """
        problems = []
        unplaced = getattr(thread, 'unplaced_aois', None)
        if isinstance(unplaced, list) and unplaced:
            reasons = {
                UnifiedMapExportThread.UNPLACED_NO_GPS: self.tr("image has no GPS position"),
                UnifiedMapExportThread.UNPLACED_ERROR: self.tr("image could not be read"),
            }
            shown = [
                self.tr("{image} - {aoi}: {reason}").format(
                    image=image_name, aoi=aoi_label, reason=reasons.get(reason, reason))
                for image_name, aoi_label, reason in unplaced[:self._MAX_LISTED_OMISSIONS]
            ]
            text = self.tr("{count} flagged AOI(s) are NOT on the map:").format(count=len(unplaced))
            text += "\n" + "\n".join(shown)
            remaining = len(unplaced) - len(shown)
            if remaining > 0:
                text += "\n" + self.tr("... and {count} more (see the log).").format(count=remaining)
            problems.append(text)

        if (getattr(thread, 'include_coverage', False) is True
                and getattr(thread, 'coverage_polygon_count', None) == 0):
            problems.append(self.tr(
                "No coverage area could be calculated: none of the images has the position, "
                "altitude and camera data a footprint needs."))
        return problems

    def _on_export_cancelled(self):
        """Handle cancellation of export."""
        self._kml_export_outcome = 'cancelled'
        # The worker stopped at a cancel check before anything was written
        # and is returning from run(); it is never terminated.
        release_when_finished(self.export_thread)
        if self.progress_dialog and self.progress_dialog.isVisible():
            self.progress_dialog.reject()

        if hasattr(self.parent, 'status_controller'):
            self.parent.status_controller.show_toast(
                self.tr("Map export cancelled"),
                3000,
                color="#FFA726"
            )

    def _on_export_error(self, error_message):
        """Handle errors during export."""
        self._kml_export_outcome = 'error'
        if self.progress_dialog and self.progress_dialog.isVisible():
            self.progress_dialog.reject()

        self.logger.error(f"Map export error: {error_message}")
        QMessageBox.critical(
            self.parent,
            self.tr("Export Error"),
            self.tr("Map export failed:\n{error}").format(error=error_message)
        )
