"""
ImageLoadController - Handles image loading and display logic.

Manages image loading, augmentation, metadata extraction, and view state preservation.
"""

import os
import traceback
import qimage2ndarray
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QMessageBox, QApplication

from core.services.AOIInteractionLogService import REASON_IMAGE_CHANGE
from core.services.LoggerService import LoggerService
from core.services.image.ImageService import ImageService, get_aoi_circle_thickness
from core.services.image.ImageHighlightService import ImageHighlightService
from core.services.image.WingtraDataService import wingtra_agl_ft
from helpers.LocationInfo import LocationInfo
from helpers.TranslationMixin import TranslationMixin
from helpers.FormatHelper import FormatHelper


class ImageLoadController(TranslationMixin):
    """
    Controller for loading and displaying images with metadata.

    Handles image loading, augmentation (AOI circles, pixel highlighting),
    metadata extraction, and preserving zoom/pan state during reloads.
    """

    def __init__(self, parent_viewer):
        """
        Initialize the image load controller.

        Args:
            parent_viewer: The main Viewer instance
        """
        self.parent = parent_viewer
        self.logger = LoggerService()
        # The image the viewer was last switched to. load_image is the one
        # place the image on screen changes, so it is also where state that
        # belongs to the image being left (the AOI selection) is dropped.
        self._current_image_ref = None

    def load_image(self):
        """Load the image at the current index along with areas of interest and GPS data.

        The viewer has already moved to this image (current_image, and from
        here on the thumbnail strip and the GPS map). If its picture cannot
        be shown, the screen is switched to an explicit "not available" state
        for it rather than left on the previous image: everything the user
        does next - flag, hide, comment - applies to current_image.
        """
        image = None
        shown = False
        try:
            # Prevent race conditions by checking if main_image is still valid
            if not hasattr(self.parent, 'main_image') or self.parent.main_image is None or self.parent.main_image._is_destroyed:
                return

            # Clear previous status
            self.parent.messages['GPS Coordinates'] = self.parent.messages['Relative Altitude'] = self.parent.messages['Gimbal Orientation'] = None
            self.parent.messages['Estimated Average GSD'] = self.parent.messages['Temperature'] = None

            # Hide magnifying glass when loading new image
            if hasattr(self.parent, 'magnifying_glass'):
                self.parent.magnifying_glass._hide()
                # Update the enabled flag and button styling
                self.parent.magnifying_glass_enabled = self.parent.magnifying_glass.is_enabled()
                if hasattr(self.parent, 'ui_style_controller'):
                    self.parent.ui_style_controller.update_magnify_button_style()

            # Leaving an image ends the dwell interval of any selected AOI;
            # a selection on the new image starts its own interval.
            interaction_log = getattr(self.parent, 'interaction_log', None)
            if interaction_log is not None:
                interaction_log.end_current_interval(REASON_IMAGE_CHANGE)

            image = self.parent.images[self.parent.current_image]

            # The AOI selection is an index into the AOI list of the image
            # being left. Carried over, F / D / Z acted on whichever AOI sits
            # at that index on the new image - one that nothing on screen
            # showed as selected. Reloading the same image keeps it.
            if image is not self._current_image_ref:
                self._current_image_ref = image
                self.parent.aoi_controller.clear_selection()

            # A freshly loaded image invalidates the previous image's
            # selected-AOI overlay; the gallery re-shows it after zooming.
            overlay = getattr(self.parent, 'aoi_overlay_controller', None)
            if overlay is not None:
                overlay.clear()

            # Always sync the active thumbnail/index
            self._sync_thumbnail_state(image)

            # Update GPS map if it's open
            self.parent.gps_map_controller.update_current_image(self.parent.current_image)

            # Load image service
            image_path = image.get('path', '')
            mask_path = image.get('mask_path', '')
            calculated_bearing = image.get('bearing', None)  # Get calculated bearing if available

            # The file can disappear after the results were opened (a card
            # pulled, a share dropped). Returning here used to leave the
            # previous image, its name, index and AOI list on screen while
            # current_image had moved on.
            if not image_path or not os.path.isfile(image_path):
                self.logger.error(f"Image file does not exist: {image_path}")
                self._show_unavailable_image(image)
                status = getattr(self.parent, 'status_controller', None)
                if status is not None:
                    status.show_toast(
                        self.tr("Image file not found: {name}").format(name=self._image_name(image)),
                        5000, color="#F44336")
                return

            image_service = ImageService(image_path, mask_path, calculated_bearing=calculated_bearing)

            # Store reference to ImageService for later use
            self.parent.current_image_service = image_service

            # Cache the image array
            self._cache_image_array(image_service)

            # Apply image augmentations (circles, highlights)
            augmented_image = self._apply_augmentations(image_service, image, mask_path)

            # Convert to QImage
            img = QImage(qimage2ndarray.array2qimage(augmented_image))

            # Critical section: check if widget is still valid before setting image
            if not hasattr(self.parent, 'main_image') or self.parent.main_image is None or self.parent.main_image._is_destroyed:
                return

            self.parent.main_image.setImage(img)
            self._show_image_name(image['name'])

            # Load AOIs
            self.parent.aoi_controller.load_areas_of_interest(image_service.img_array, image['areas_of_interest'])

            # Notify gallery controller that image has loaded (for thumbnail generation)
            if hasattr(self.parent, 'gallery_controller'):
                self.parent.gallery_controller.on_image_loaded(self.parent.current_image)

            # Reset zoom
            self._reset_zoom_if_valid()

            self.parent.main_image.setFocus()
            self.parent.hideImageToggle.setChecked(image['hidden'])
            self.parent.indexLabel.setText(
                self.tr("(Image {current} of {total})").format(
                    current=self.parent.current_image + 1,
                    total=len(self.parent.images)
                )
            )
            # Picture, name, AOI list, hide toggle and index now all belong
            # to this image.
            shown = True

            # Update metadata displays
            self._update_metadata_displays(image_service)

            # Update overlay
            self._update_overlay(image_service)

            # The readouts above read the DEM cache-only; fetch what they
            # missed on a worker thread (the viewer recomputes on arrival).
            self._request_terrain(image_service)

            # Refresh tools that depend on GSD (person size reference, the
            # Measure tool). Stays here: later pipeline steps read
            # current_gsd_service, which this rebuilds.
            if hasattr(self.parent, '_update_person_overlay_button_enabled'):
                self.parent._update_person_overlay_button_enabled()
            # An open Measure tool measures the image now on screen, at its
            # own scale - not the scale of the image it was opened on.
            if hasattr(self.parent, '_refresh_measure_dialog'):
                self.parent._refresh_measure_dialog()

            # Grid review joins the new image last: when active it re-zooms
            # to the image's first unreviewed cell, overriding the zoom
            # reset performed above.
            if hasattr(self.parent, 'grid_review_controller'):
                self.parent.grid_review_controller.on_image_loaded()

            # A navigation that requested a zoom for this load (gallery AOI
            # click, neighbor tracking) gets it applied as the very last
            # step: the requester's intent is the newest, and nothing later
            # in the pipeline is left to stomp it. Event-driven replacement
            # for the transient viewChanged handlers and settle-window
            # timers that used to chase the zoom reset above.
            self._apply_pending_view_zoom()

            # The person overlay anchors on the view centre, so it rebuilds
            # after the zoom above rather than before it. Event-driven
            # replacement for the dialog's own 300 ms "let the navigation
            # land" wait.
            if hasattr(self.parent, '_refresh_person_reference_dialog'):
                self.parent._refresh_person_reference_dialog()

            # Surface a pending terrain degradation notice (once per session).
            # Terrain sampling happens in services and worker threads that
            # cannot own UI; image load is the steady checkpoint every review
            # session passes through.
            self._surface_terrain_degradation()

        except Exception as e:
            self._handle_load_error(e, image)
            if image is not None and not shown:
                # The load failed before this image was on screen (an
                # unreadable file, say): do not leave the previous one there.
                self._show_unavailable_image(image)

    @staticmethod
    def _image_name(image):
        """File name of an image dict, for messages."""
        return image.get('name') or os.path.basename(image.get('path', '') or '')

    def _show_unavailable_image(self, image):
        """Show *image* as the current image when its picture cannot be displayed.

        Clears what belonged to the previous image - the picture, the cached
        pixel data, the AOI list - and labels the header, index and hide
        toggle for this one, so what is on screen and what current_image
        points at are the same image. The AOI list stays empty: there is
        nothing to review without the picture, and its rows carry actions.

        Never raises: it runs on the load pipeline's failure paths.
        """
        parent = self.parent
        try:
            parent.current_image_service = None
            parent.current_image_array = None

            main_image = getattr(parent, 'main_image', None)
            if main_image is not None and not getattr(main_image, '_is_destroyed', False):
                main_image.clearImage()

            name = self._image_name(image)
            parent.fileNameLabel.setText(
                self.tr("{name} (file not available)").format(name=name))
            parent.fileNameLabel.setToolTip(image.get('path', '') or name)
            parent.hideImageToggle.setChecked(bool(image.get('hidden', False)))
            parent.indexLabel.setText(
                self.tr("(Image {current} of {total})").format(
                    current=parent.current_image + 1,
                    total=len(parent.images)
                )
            )

            parent.aoi_controller.load_areas_of_interest(None, [])
            parent.coordinate_controller.update_current_coordinates(None)

            # Tools that follow the image on screen: none of them has one now.
            if hasattr(parent, 'thermal_histogram_controller'):
                parent.thermal_histogram_controller.on_temperature_data_updated(None, [])
            if hasattr(parent, 'color_histogram_controller'):
                parent.color_histogram_controller.on_image_data_updated(None, [])
            if hasattr(parent, 'overlay'):
                parent.overlay.rotate_north_icon(None)
            if hasattr(parent, '_update_scale_bar') and main_image is not None:
                parent._update_scale_bar(main_image.getZoom())
            if hasattr(parent, '_update_person_overlay_button_enabled'):
                parent._update_person_overlay_button_enabled()
            if hasattr(parent, 'grid_review_controller'):
                parent.grid_review_controller.on_image_loaded()
        except Exception as e:
            self.logger.error(
                f"Could not show image {image.get('path', '')} as unavailable: {e}")

    def _surface_terrain_degradation(self):
        """Toast the once-per-session local-DEM degradation notice, if any.

        A coverage gap never raises this - only the local DEM failing INSIDE
        its coverage (bad paths, moved tiles, broken PROJ), where the
        operator believes they are working at 1 m and silently is not.
        """
        try:
            from core.services.terrain.TerrainService import TerrainService
            notice = TerrainService.take_degradation_notice()
        except Exception:
            return
        if not notice:
            return
        status = getattr(self.parent, 'status_controller', None)
        if status is None:
            return
        provider = notice.get('provider') or self.tr("Local terrain data")
        if notice.get('degraded_to') == 'flat':
            message = self.tr(
                "{provider} is not answering and no fallback terrain is "
                "available — some calculations assume flat terrain. Check "
                "the terrain settings in Preferences."
            ).format(provider=provider)
        else:
            message = self.tr(
                "{provider} is not answering — using ~30 m global terrain "
                "data instead. Check the terrain settings in Preferences."
            ).format(provider=provider)
        status.show_toast(message, 10000, color="#FF9800")

    def reload_image_preserving_view(self):
        """
        Reload the current image while preserving zoom and pan state.

        Respects both the draw AOI circle and highlight pixels toggles.
        """
        if not hasattr(self.parent, 'main_image') or self.parent.main_image is None:
            return

        # Save the current zoom stack and viewport to preserve state
        saved_zoom_stack = self.parent.main_image.zoomStack.copy() if self.parent.main_image.zoomStack else []
        saved_transform = self.parent.main_image.transform()

        # Save AOI list scroll position
        aoi_scroll_pos = self.parent.aoiListWidget.verticalScrollBar().value() if hasattr(self.parent, 'aoiListWidget') else 0

        # Reload just the image content without resetting view
        image = self.parent.images[self.parent.current_image]
        image_path = image.get('path', '')
        mask_path = image.get('mask_path', '')
        calculated_bearing = image.get('bearing', None)  # Get calculated bearing if available

        # Nothing of this image is on screen (its file was not available when
        # the viewer moved to it): there is nothing to redraw.
        if not self.parent.main_image.hasImage():
            return

        # Read and render everything before touching the display. The file
        # can have gone since it was shown; this runs from key handlers and
        # button slots (H, the AOI-circle toggle), where an error that
        # escapes ends the application. The picture on screen is still this
        # image, so it simply stays as it is.
        try:
            image_service = ImageService(image_path, mask_path, calculated_bearing=calculated_bearing)
            image_array = image_service.img_array
            augmented_image = self._apply_augmentations(image_service, image, mask_path)
            img = QImage(qimage2ndarray.array2qimage(augmented_image))
        except Exception as e:
            self.logger.error(f"Could not reload image {image_path}: {e}")
            status = getattr(self.parent, 'status_controller', None)
            if status is not None:
                status.show_toast(
                    self.tr("Image file is no longer available: {name}").format(
                        name=self._image_name(image)),
                    5000, color="#F44336")
            return

        # Update the cached image array
        self.parent.current_image_service = image_service
        self.parent.current_image_array = image_array

        # Temporarily block zoom stack updates
        self.parent.main_image.zoomStack = saved_zoom_stack

        # Set the new image
        self.parent.main_image.setImage(img)

        # Restore the transform exactly
        self.parent.main_image.setTransform(saved_transform)

        # Restore zoom stack
        self.parent.main_image.zoomStack = saved_zoom_stack

        # Force emit zoom to update any UI elements
        self.parent.main_image._emit_zoom_if_changed()

        # Restore AOI list scroll position
        if hasattr(self.parent, 'aoiListWidget') and aoi_scroll_pos > 0:
            self.parent.aoiListWidget.verticalScrollBar().setValue(aoi_scroll_pos)

    def refresh_image_preserving_view_from_cache(self):
        """
        Re-render the current image using cached services and preserve the view.

        This path is used by lightweight overlay updates such as thermal histogram
        hover highlighting, where reloading metadata from disk would be wasteful.
        """
        if not hasattr(self.parent, 'main_image') or self.parent.main_image is None:
            return

        image = self.parent.images[self.parent.current_image]
        image_service = getattr(self.parent, 'current_image_service', None)
        if image_service is None:
            self.reload_image_preserving_view()
            return

        saved_zoom_stack = self.parent.main_image.zoomStack.copy() if self.parent.main_image.zoomStack else []
        saved_transform = self.parent.main_image.transform()
        aoi_scroll_pos = self.parent.aoiListWidget.verticalScrollBar().value() if hasattr(self.parent, 'aoiListWidget') else 0

        mask_path = image.get('mask_path', '')
        augmented_image = self._apply_augmentations(image_service, image, mask_path)
        img = QImage(qimage2ndarray.array2qimage(augmented_image))

        self.parent.main_image.zoomStack = saved_zoom_stack
        self.parent.main_image.setImage(img)
        self.parent.main_image.setTransform(saved_transform)
        self.parent.main_image.zoomStack = saved_zoom_stack
        self.parent.main_image._emit_zoom_if_changed()

        if hasattr(self.parent, 'aoiListWidget') and aoi_scroll_pos > 0:
            self.parent.aoiListWidget.verticalScrollBar().setValue(aoi_scroll_pos)

    def refresh_display_preferences(self):
        """Redisplay the current image's unit- and format-dependent readouts.

        For a distance unit, temperature unit or coordinate format changed in
        Preferences while the viewer is open. Works from the image service
        that is already loaded and leaves the image, the zoom and the AOI
        selection alone: only the text changes, so the operator keeps their
        place.
        """
        parent = self.parent
        if getattr(parent, 'main_image', None) is None or getattr(parent, 'current_image', None) is None:
            return
        image_service = getattr(parent, 'current_image_service', None)
        if image_service is None:
            return

        # Status bar altitude and coordinates. Thermal data is re-read in the
        # new temperature unit here too, which the AOI list's average
        # temperatures are built from - so the list is rebuilt after it.
        self._update_metadata_displays(image_service)
        aoi_controller = getattr(parent, 'aoi_controller', None)
        if aoi_controller is not None:
            aoi_controller.refresh_aoi_display()

        # Scale bar, then the selected AOI's ruler.
        self._update_overlay(image_service)
        overlay = getattr(parent, 'aoi_overlay_controller', None)
        if overlay is not None:
            overlay.refresh()

    def _sync_thumbnail_state(self, image):
        """Sync the active thumbnail state."""
        if 'thumbnail' in image:
            if hasattr(self.parent.thumbnail_controller, 'ui_component') and self.parent.thumbnail_controller.ui_component:
                self.parent.thumbnail_controller.ui_component.set_active_thumbnail(image['thumbnail'])
        else:
            self.parent.thumbnail_controller.set_active_index(self.parent.current_image)

    def _cache_image_array(self, image_service):
        """Cache the image array for pixel value display."""
        has_img_array = hasattr(image_service, 'img_array')

        if has_img_array:
            try:
                img_arr = image_service.img_array
                if img_arr is not None:
                    self.parent.current_image_array = img_arr
                else:
                    self.parent.current_image_array = None
            except Exception:
                self.parent.current_image_array = None
        else:
            self.parent.current_image_array = None

    def _apply_augmentations(self, image_service, image, mask_path):
        """
        Apply image augmentations (circles, highlights).

        Args:
            image_service: ImageService instance
            image: Image dictionary
            mask_path: Path to mask file

        Returns:
            np.ndarray: Augmented image array
        """
        # Draw AOI boundaries (circles or contours) if button is enabled
        if hasattr(self.parent, 'showAOIsButton') and self.parent.showAOIsButton.isChecked():
            augmented_image = image_service.circle_areas_of_interest(
                self.parent.settings['identifier_color'],
                image['areas_of_interest'],
                thickness=get_aoi_circle_thickness(getattr(self.parent, 'settings_service', None))
            )
        else:
            # Use reference instead of copy to avoid crash
            augmented_image = image_service.img_array

        # Highlight pixels of interest if button is enabled
        if hasattr(self.parent, 'showPOIsButton') and self.parent.showPOIsButton.isChecked():
            if mask_path:
                # Use mask-based highlighting (new efficient approach)
                augmented_image = ImageHighlightService.apply_mask_highlight(
                    augmented_image,
                    mask_path,
                    self.parent.settings['identifier_color'],
                    image['areas_of_interest']
                )
            else:
                # Fall back to old method for backward compatibility
                augmented_image = ImageHighlightService.highlight_aoi_pixels(
                    augmented_image,
                    image['areas_of_interest']
                )

        histogram_controller = None
        if getattr(self.parent, 'is_thermal', False):
            histogram_controller = getattr(self.parent, 'thermal_histogram_controller', None)
        else:
            histogram_controller = getattr(self.parent, 'color_histogram_controller', None)

        if histogram_controller is not None:
            visibility_mask = histogram_controller.get_visibility_mask()
            if visibility_mask is not None:
                augmented_image = ImageHighlightService.apply_visibility_mask(
                    augmented_image,
                    visibility_mask
                )

            hover_mask = histogram_controller.get_hover_mask()
            if hover_mask is not None:
                augmented_image = ImageHighlightService.apply_boolean_mask_highlight(
                    augmented_image,
                    hover_mask,
                    highlight_color=(0, 255, 255),
                    alpha=0.55
                )

        return augmented_image

    def _reset_zoom_if_valid(self):
        """Reset zoom if main_image is valid."""
        if not hasattr(self.parent, 'main_image') or self.parent.main_image is None or getattr(self.parent.main_image, '_is_destroyed', True):
            return

        # Ensure the image is properly loaded before resetting zoom
        if not self.parent.main_image.hasImage():
            return

        # Guard resetZoom against deleted C++ object
        try:
            self.parent.main_image.resetZoom()
        except RuntimeError:
            return

    def _apply_pending_view_zoom(self):
        """Apply the zoom the initiating navigation requested for this load.

        Consumes the viewer's single pending-zoom slot (a hard dependency:
        if the Viewer API goes missing this must raise loudly, not silently
        stop applying zooms - that silence was the original field bug). A
        request made for a different image than the one that loaded is
        dropped as stale. The callable is the requester's own (it may do
        companion UI work such as the AOI overlay badge), so its failures
        are contained here rather than failing the load.
        """
        apply_zoom = self.parent.take_pending_view_zoom(self.parent.current_image)
        if apply_zoom is None:
            return
        try:
            apply_zoom()
        except Exception as e:
            self.logger.error(f"Post-load zoom request failed: {e}")

    def _show_image_name(self, name):
        """Put the image name in the header, with the full name on hover.

        The header label is clipped by the space the toolbar leaves it, and the
        names that suffer most are the ones that differ only in their tail -
        frames pulled from a video ("..._262.5s.jpg") are identical up to the
        offset that tells them apart. The tooltip gives the whole name back.

        Args:
            name (str): The image's file name.
        """
        self.parent.fileNameLabel.setText(name)
        self.parent.fileNameLabel.setToolTip(name)

    def _use_terrain(self):
        """The viewer's "use terrain elevation" preference (default on)."""
        return bool(getattr(self.parent, 'use_terrain_elevation', True))

    def refresh_altitude_readouts(self):
        """Recompute everything on screen that depends on the image altitude.

        The altitude and GSD readouts, the scale bar, and the person-size
        button the GSD gates, for the image already displayed - without
        reloading it. Used when an input to the altitude changes under an
        open image (the terrain preference, pushed from Preferences), so the
        screen does not go on showing figures computed under the old one.
        """
        image_service = getattr(self.parent, 'current_image_service', None)
        if image_service is None:
            return
        self._update_altitude_and_gsd_displays(image_service)
        self._update_overlay(image_service)
        if hasattr(self.parent, '_update_person_overlay_button_enabled'):
            self.parent._update_person_overlay_button_enabled()

    def _request_terrain(self, image_service):
        """Ask for the open image's elevation data to be downloaded, off
        the UI thread, when the readouts would use it.

        Nothing is asked for when they would not: terrain switched off,
        an operator altitude in force (it replaces the DEM AGL), or Offline
        Only (nothing may be downloaded).
        """
        prefetch = getattr(self.parent, 'terrain_prefetch', None)
        if prefetch is None or not self._use_terrain():
            return
        altitude = getattr(self.parent, 'altitude_controller', None)
        if altitude is not None and altitude.get_effective_altitude_for_current_image() is not None:
            return
        settings = getattr(self.parent, 'settings_service', None)
        if settings is not None and settings.get_bool_setting('OfflineOnly', False):
            return
        prefetch.request(image_service)

    def _update_altitude_and_gsd_displays(self, image_service):
        """Set the altitude and average-GSD status readouts.

        Both follow the viewer's terrain preference, as every other viewer
        tool does, so the readout and the tools beside it (Measure, the
        person-size reference, AOI positions) work at one altitude.

        Both read the DEM cache-only: this runs on the UI thread at every
        image load, and a tile download here stalled navigation. On a first
        visit to an area they show the reported altitude; the load requests
        the missing data off the UI thread (:meth:`_request_terrain`) and
        the viewer recomputes them when it arrives.
        """
        image = self.parent.images[self.parent.current_image]
        use_terrain = self._use_terrain()

        # GSD with custom altitude (or a Wingtra per-image AGL) if available.
        custom_alt = None
        if hasattr(self.parent, 'altitude_controller'):
            custom_alt = self.parent.altitude_controller.get_effective_altitude_for_current_image()
        avg_gsd = image_service.get_average_gsd(
            custom_altitude_ft=custom_alt, use_terrain=use_terrain, offline_only=True)
        if avg_gsd is not None:
            self.parent.messages['Estimated Average GSD'] = f"{avg_gsd}cm/px"
        else:
            self.parent.messages['Estimated Average GSD'] = None

        # Altitude, with the plane it is measured from. The same XMP tag
        # holds height above the takeoff point for DJI imagery and a
        # terrain-referenced AGL for WALDO-prepassed imagery, and the status
        # bar used to label both "Relative Altitude".
        #
        # Where the metadata carries ATO and the DEM can answer for this
        # position, both are shown: ATO is what the aircraft reported,
        # AGL is height above the ground actually being flown over, and
        # over relief they are materially different numbers.
        # Wingtra imagery has no altitude of its own; its geotags CSV
        # supplies a terrain-referenced AGL once loaded.
        readings = image_service.get_altitude_readings(
            self.parent.distance_unit,
            use_terrain=use_terrain,
            terrain_agl_ft=wingtra_agl_ft(image),
        )
        self.parent.messages['Relative Altitude'] = FormatHelper.altitude_inline(
            readings)

        # A negative altitude means the metadata cannot be trusted for GSD;
        # offer the operator the override once.
        if (readings.has_value and readings.value < 0
                and hasattr(self.parent, 'altitude_controller')):
            if self.parent.altitude_controller.custom_agl_altitude_ft is None:
                self.parent.altitude_controller.prompt_for_custom_altitude(
                    auto_triggered=True)

    def _update_metadata_displays(self, image_service):
        """Update metadata displays in status bar."""
        image = self.parent.images[self.parent.current_image]

        self._update_altitude_and_gsd_displays(image_service)

        # Gimbal orientation
        direction = image_service.get_camera_yaw()
        if direction is not None:
            self.parent.messages['Gimbal Orientation'] = f"{direction}°"
        else:
            self.parent.messages['Gimbal Orientation'] = None

        # GPS position
        position = image_service.get_position(self.parent.position_format)
        if position:
            self.parent.messages['GPS Coordinates'] = position

        # Update coordinate controller
        try:
            gps = LocationInfo.get_gps(exif_data=image_service.exif_data)
            if gps and 'latitude' in gps and 'longitude' in gps:
                self.parent.coordinate_controller.update_current_coordinates((gps['latitude'], gps['longitude']))
            else:
                self.parent.coordinate_controller.update_current_coordinates(None)
        except Exception:
            self.parent.coordinate_controller.update_current_coordinates(None)

        # Thermal data
        temperature_data = None
        if self.parent.is_thermal and hasattr(self.parent, 'thermal_controller'):
            image_path = image.get('path', '')
            temperature_data = self.parent.thermal_controller.load_thermal_data(
                image_service,
                image_path,
                self.parent.temperature_unit
            )
            # AOIs without a stored temperature (drawn by the operator, or
            # from older results) get one now that the data is here, so the
            # temperature filter and sort see the value the list shows.
            self.parent.aoi_controller.on_thermal_data_loaded(
                self.parent.current_image, temperature_data, self.parent.temperature_unit)

        if hasattr(self.parent, 'thermal_histogram_controller'):
            self.parent.thermal_histogram_controller.on_temperature_data_updated(
                temperature_data,
                image.get('areas_of_interest', [])
            )

        if hasattr(self.parent, 'color_histogram_controller'):
            self.parent.color_histogram_controller.on_image_data_updated(
                image_service.img_array if not self.parent.is_thermal else None,
                image.get('areas_of_interest', [])
            )

    def _update_overlay(self, image_service):
        """Update overlay with new image data."""
        direction = image_service.get_camera_yaw()

        # Get custom altitude (or a Wingtra per-image AGL) if available
        custom_alt = None
        if hasattr(self.parent, 'altitude_controller'):
            custom_alt = self.parent.altitude_controller.get_effective_altitude_for_current_image()
        # Cache-only, like the readout it sits beside (see
        # _update_altitude_and_gsd_displays).
        avg_gsd = image_service.get_average_gsd(
            custom_altitude_ft=custom_alt, use_terrain=self._use_terrain(), offline_only=True)

        # Update overlay with new image data - AFTER zoom reset so scene is properly set up
        if hasattr(self.parent, 'overlay'):
            self.parent.overlay.rotate_north_icon(direction)
            self.parent.overlay.update_visibility(
                self.parent.showOverlayToggle.isChecked() if hasattr(self.parent, 'showOverlayToggle') else True,
                direction,
                avg_gsd
            )
            # Explicitly refresh the scale bar. It is otherwise only updated on a
            # zoomChanged signal, which (a) does NOT fire when consecutive images
            # share the same dimensions (identical fit zoom is suppressed by the
            # >1e-6 guard), and (b) when it does fire during the zoom reset, runs
            # before the GSD is populated in messages. Either way the bar would
            # stay hidden until the user manually rescaled. By now messages holds
            # the current GSD (set in _update_metadata_displays just before this).
            if hasattr(self.parent, '_update_scale_bar') and self.parent.main_image is not None:
                self.parent._update_scale_bar(self.parent.main_image.getZoom())
            # Position the overlay after image is loaded and zoomed
            self.parent.overlay._place_overlay()

    def _handle_load_error(self, e, image):
        """Handle image loading errors.

        Args:
            e: The exception.
            image: The image dict being loaded, or None when the failure came
                before it was resolved.
        """
        error_msg = f"Error loading image {self.parent.current_image + 1}: {str(e)}"
        self.logger.error(error_msg)
        self.logger.error(f"Traceback:\n{traceback.format_exc()}")
        error_msg = f"\n{'=' * 60}\n"
        error_msg += "ERROR IN VIEWER - load_image()\n"
        error_msg += f"Image index: {self.parent.current_image}\n"
        if image:
            error_msg += f"Image path: {image.get('path', 'N/A')}\n"
            error_msg += f"Mask path: {image.get('mask_path', 'N/A')}\n"
        error_msg += f"Error: {str(e)}\n"
        error_msg += f"Traceback:\n{traceback.format_exc()}\n"
        error_msg += f"{'=' * 60}\n"
        self.logger.error(error_msg)
        # Show error to user
        QMessageBox.critical(self.parent, self.tr("Error Loading Image"), error_msg)
