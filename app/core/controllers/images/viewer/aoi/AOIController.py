"""
AOIController - Handles Areas of Interest (AOI) business logic for the image viewer.

This controller manages AOI data, selection, flagging, filtering, and business logic.
UI manipulation is handled by AOIUIComponent.
"""

import colorsys
import cv2
import json
import math
import numpy as np
import qtawesome as qta
import traceback
import xml.etree.ElementTree as ET
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QListWidgetItem, QPushButton,
    QMenu, QApplication, QAbstractItemView, QColorDialog, QMessageBox
)
from shiboken6 import isValid as _qt_is_valid
from PySide6.QtCore import Qt, QSize, QPoint
from PySide6.QtGui import QCursor, QColor

from core.services import AOIDuplicateService
from core.services.AOIInteractionLogService import REASON_DESELECT
from core.services.HeatmapService import HeatmapService
from core.services.LoggerService import LoggerService
from core.services.XmlService import XmlService
from core.services.image import AOIMeasurementService
from core.services.image.AOIFilterService import AOIFilterCriteria, AOIFilterService, color_hue, hue_distance
from core.services.image.MaskFilterService import MaskFilterService
from core.services.image.AOIService import AOIService
from core.services.image.AOISimilarityGroupingService import aoi_sort_key
from core.services.image.AOISortService import value_sort_key
from core.controllers.images.viewer.aoi.AOIUIComponent import AOIUIComponent
from helpers.FormatHelper import FormatHelper
from helpers.LocationInfo import LocationInfo
from helpers.WidgetHelper import guard_combo_input
from core.views.images.viewer.dialogs.AOICommentDialog import AOICommentDialog
from core.views.images.viewer.dialogs.AOIFilterDialog import AOIFilterDialog
from core.views.images.viewer.dialogs.AOISimilaritySortDialog import AOISimilaritySortDialog
from helpers.TranslationMixin import TranslationMixin


class AOIController(TranslationMixin):
    """
    Controller for managing Areas of Interest (AOI) business logic.

    Handles AOI data management, selection, flagging, filtering, and business logic.
    UI manipulation is delegated to AOIUIComponent.
    """

    def __init__(self, parent_viewer):
        """
        Initialize the AOI controller.

        Args:
            parent_viewer: The main Viewer instance
        """
        self.parent = parent_viewer
        self.logger = LoggerService()  # Create our own logger

        # AOI state
        self.selected_aoi_index = -1
        # Image the selection belongs to. An AOI index means nothing on
        # another image, so the selection is dropped when the image changes.
        self._selection_image_index = None
        self.flagged_aois = {}
        self.filter_flagged_only = False
        self.filter_hide_duplicates = False  # Hide AOIs marked as a duplicate of another AOI

        # Sort and filter state
        self.sort_method = None  # 'area_asc', 'area_desc', 'color', 'x', 'y', 'temperature_asc', 'temperature_desc', 'similarity_groups'
        self.sort_color_hue = None  # Hue value (0-360) for color-based sorting
        self.similarity_sort_ranks = {}  # aoi_sort_key -> position, for 'similarity_groups'
        # Combo index the last selection change left current. Qt emits
        # `activated` right after that change; matching it tells that
        # activation apart from a re-pick of the sort already applied.
        self._sort_activation_index = None
        self.filter_color_hue = None  # Hue value (0-360) for color filtering
        self.filter_color_range = None  # ± degrees for color filtering
        self.filter_color_mode = 'include'  # 'include' or 'exclude'
        self.filter_area_min = None  # Minimum pixel area for filtering
        self.filter_area_max = None  # Maximum pixel area for filtering
        self.filter_comment_pattern = None  # Wildcard pattern for comment filtering
        self.filter_temperature_min = None  # Minimum temperature (Celsius) for filtering
        self.filter_temperature_max = None  # Maximum temperature (Celsius) for filtering
        self.filter_heatmap_mode = 'off'  # 'off', 'filter', or 'display'
        self.filter_heatmap_threshold = 75  # Percentile threshold (0-100)
        self.filter_mask_path = None  # File path to mask image
        self.filter_mask_mode = 'include'  # 'include' or 'exclude'

        # Reading, scaling and sampling the operator's filter mask is
        # image work, not UI orchestration; the controller keeps only the
        # filter's view state (path and mode) above.
        self._mask_service = MaskFilterService(self.logger)

        # The filter decision itself, shared with the gallery (which adopts
        # this instance) so both views use one mask, one density grid and
        # one set of rules.
        self.filter_service = AOIFilterService(self._mask_service, HeatmapService(), self.logger)

        # Index mapping from original AOI index to visible container index
        # This is rebuilt when thumbnails are loaded (after sorting and filtering)
        self.aoi_index_to_visible_index = {}

        # Cache for AOIService to avoid recreating for same image
        self._cached_aoi_service = None
        self._cached_image_index = None

        # Create UI component internally
        self.ui_component = AOIUIComponent(self)

        # Initialize sort combo box
        self._initialize_sort_combo()

    def get_aoi_service(self):
        """Public access to the cached per-image AOIService.

        Other controllers (cursor-coordinates lookup) reuse the cache instead
        of re-decoding the current image's metadata.
        """
        return self._get_aoi_service()

    def invalidate_aoi_service_cache(self):
        """Drop the cached AOIService so the next access rebuilds it.

        Needed when the current image's pose metadata changes on disk without
        the image index changing (a flight-log attach or clock amendment
        restamps the XMP mid-session): the cached service still carries the
        old pose, and _get_aoi_service returns it for as long as the index
        matches - cursor GPS coordinates would be shared from the stale pose.
        """
        self._cached_aoi_service = None
        self._cached_image_index = None

    def _get_aoi_service(self):
        """
        Get or create a cached AOIService for the current image.

        Returns:
            AOIService instance for the current image, or None if no image is loaded
        """
        try:
            current_image_idx = self.parent.current_image

            # Check if we can use cached service
            if (self._cached_aoi_service is not None and
                    self._cached_image_index == current_image_idx):
                return self._cached_aoi_service

            # Create new service for current image. Reuse the viewer's already
            # built ImageService when available so the AOI colour/geometry path
            # does not re-decode the image and re-read its metadata each load.
            if current_image_idx < len(self.parent.images):
                image = self.parent.images[current_image_idx]
                self._cached_aoi_service = AOIService(
                    image,
                    image_service=getattr(self.parent, 'current_image_service', None)
                )
                self._cached_image_index = current_image_idx
                return self._cached_aoi_service

            return None
        except Exception as e:
            self.logger.error(f"Error getting AOIService: {e}")
            return None

    def refresh_sort_combo(self):
        """Refresh the sort combo box options (e.g., after thermal data is loaded)."""
        self._initialize_sort_combo()

    def initialize_from_xml(self, images):
        """Load flagged AOI information from XML data.

        Args:
            images: List of image data dictionaries
        """
        self.flagged_aois = {}
        if images:
            for img_idx, image in enumerate(images):
                if 'areas_of_interest' in image:
                    for aoi_idx, aoi in enumerate(image['areas_of_interest']):
                        # Check if this AOI is flagged in the XML data
                        flagged = aoi.get('flagged', False)
                        if flagged:
                            if img_idx not in self.flagged_aois:
                                self.flagged_aois[img_idx] = set()
                            self.flagged_aois[img_idx].add(aoi_idx)

    def calculate_aoi_average_info(self, area_of_interest, is_thermal, temperature_data, temperature_unit):
        """Calculate average color or temperature for an AOI.

        Args:
            area_of_interest (dict): AOI dictionary with center, radius, and optionally detected_pixels
            is_thermal (bool): Whether this is a thermal image
            temperature_data: Temperature data array for thermal images
            temperature_unit (str): Temperature unit ('F' or 'C')

        Returns:
            tuple: (info_text, rgb_tuple) where info_text is the formatted string and
                   rgb_tuple is (r, g, b) for colors or None for temperature
        """
        try:
            # For thermal images, calculate average temperature
            if is_thermal:
                # First check if AOI has cached temperature (from analysis)
                if 'temperature' in area_of_interest and area_of_interest['temperature'] is not None:
                    temp_c = area_of_interest['temperature']
                    # Convert to user's preferred unit
                    if temperature_unit == 'F':
                        temp_display = (temp_c * 1.8) + 32.0
                        return self.tr("Temp: {value}°F").format(value=f"{temp_display:.1f}"), None
                    else:
                        return self.tr("Temp: {value}°C").format(value=f"{temp_c:.1f}"), None

                # Fall back to calculating from temperature_data array if available
                if temperature_data is None:
                    return self.tr("Temp: N/A"), None

                center = area_of_interest['center']
                radius = area_of_interest.get('radius', 0)
                cx, cy = center
                shape = temperature_data.shape

                # Get temperature values for detected pixels or within the AOI circle
                temps = []

                # If we have detected pixels, use those for temperature
                if 'detected_pixels' in area_of_interest and area_of_interest['detected_pixels']:
                    for pixel in area_of_interest['detected_pixels']:
                        if isinstance(pixel, (list, tuple)) and len(pixel) >= 2:
                            px, py = int(pixel[0]), int(pixel[1])
                            if 0 <= py < shape[0] and 0 <= px < shape[1]:
                                temps.append(temperature_data[py][px])
                # Otherwise sample temperatures within the circle
                else:
                    for y in range(max(0, cy - radius), min(shape[0], cy + radius + 1)):
                        for x in range(max(0, cx - radius), min(shape[1], cx + radius + 1)):
                            # Check if pixel is within circle
                            if (x - cx) ** 2 + (y - cy) ** 2 <= radius ** 2:
                                temps.append(temperature_data[y][x])

                if temps:
                    avg_temp = sum(temps) / len(temps)
                    return self.tr("Avg Temp: {value}° {unit}").format(
                        value=f"{avg_temp:.1f}", unit=temperature_unit), None
                else:
                    return None, None

            # For non-thermal images, use the representative color.
            else:
                # Prefer the color computed at analysis time from the actual
                # detected pixels (persisted as color_info). Recomputing here is
                # unreliable: detected_pixels are not persisted for AOIs larger
                # than 100 px (see XmlService.save_xml), so the live path falls
                # back to sampling the whole AOI circle -- including background --
                # which skews the hue. The gallery already prefers color_info, so
                # using it here keeps the AOI list and gallery swatches consistent.
                color_info = area_of_interest.get('color_info')
                if color_info and color_info.get('rgb') is not None:
                    hex_color = color_info.get('hex', '')
                    hue_degrees = int(round(float(color_info.get('hue_degrees', 0))))
                    full_sat_rgb = tuple(color_info['rgb'])
                    return self.tr("Hue: {hue}° {hex}").format(hue=hue_degrees, hex=hex_color), full_sat_rgb

                # Fall back to a live calculation when no cached color is available
                # (e.g. user-created AOIs or legacy result files without color_info).
                aoi_service = self._get_aoi_service()
                if not aoi_service:
                    return None, None

                color_result = aoi_service.get_aoi_representative_color(area_of_interest)
                if color_result:
                    # Return hue angle, hex color, and RGB tuple for the color square
                    hex_color = color_result['hex']
                    hue_degrees = color_result['hue_degrees']
                    full_sat_rgb = color_result['rgb']
                    return self.tr("Hue: {hue}° {hex}").format(hue=hue_degrees, hex=hex_color), full_sat_rgb

        except Exception as e:
            self.logger.error(f"Error calculating AOI average info: {e}")
            return None, None

        return None, None

    def load_areas_of_interest(self, augmented_image, areas_of_interest):
        """Load areas of interest thumbnails for a given image (delegated to UI component).

        Args:
            augmented_image: The image array to create thumbnails from
            areas_of_interest: List of AOI dictionaries
        """
        current_image = getattr(self.parent, 'current_image', None)
        if current_image != self._selection_image_index:
            # The previous image's selection index would name a different
            # AOI here; F would have flagged it.
            self.selected_aoi_index = -1
            self._selection_image_index = None
        if self.ui_component:
            self.ui_component.load_areas_of_interest(augmented_image, areas_of_interest)

    def area_of_interest_click(self, x, y, img):
        """Handles clicks on area of interest thumbnails.

        Selects the AOI as well as zooming to it: the thumbnail is the
        natural click target, but only clicks on the surrounding container
        frame used to reach select_aoi - so the list styling, the on-image
        overlay and the GPS-map marker never followed thumbnail clicks.

        Args:
            x (int): X coordinate of the cursor.
            y (int): Y coordinate of the cursor.
            img (QtImageViewer): The clicked thumbnail image viewer.
        """
        name = img.objectName() or ''
        if name.startswith('highlight'):
            try:
                aoi_index = int(name[len('highlight'):])
            except ValueError:
                aoi_index = -1
            if aoi_index >= 0:
                visible_index = self.aoi_index_to_visible_index.get(aoi_index, -1)
                self.select_aoi(aoi_index, visible_index)
        self.parent.main_image.zoomToArea(img.center, 6)

    def get_selected_aoi(self):
        """Get the currently selected AOI data and index.

        Returns:
            tuple: (aoi_data, aoi_index) or None if no AOI is selected
        """
        if self.selected_aoi_index < 0:
            return None

        try:
            if not hasattr(self.parent, 'images') or not hasattr(self.parent, 'current_image'):
                return None

            image = self.parent.images[self.parent.current_image]
            if 'areas_of_interest' not in image:
                return None

            areas_of_interest = image['areas_of_interest']
            if self.selected_aoi_index >= len(areas_of_interest):
                return None

            return (areas_of_interest[self.selected_aoi_index], self.selected_aoi_index)

        except Exception as e:
            self.logger.error(f"Error getting selected AOI: {e}")
            return None

    def select_aoi(self, aoi_index, visible_index):
        """Select an AOI and update the visual selection.

        Args:
            aoi_index (int): Index of the AOI in the full list (-1 to deselect)
            visible_index (int): Index of the AOI in the visible containers list
        """
        # Set new selection (business logic)
        self.selected_aoi_index = aoi_index
        self._selection_image_index = getattr(self.parent, 'current_image', None) if aoi_index >= 0 else None

        # Review-activity log: every selection path (sidebar click, gallery
        # click, Shift+F, jump-to-number, arrow keys) converges on this
        # method, so this single hook counts each view exactly once.
        interaction_log = getattr(self.parent, 'interaction_log', None)
        if interaction_log is not None:
            if aoi_index >= 0:
                selected = self.get_selected_aoi()
                aoi_number = selected[0].get('number') if selected else None
                mode = 'gallery' if getattr(self.parent, 'gallery_mode', False) else 'single'
                interaction_log.record_selection(aoi_number, mode)
            else:
                interaction_log.end_current_interval(REASON_DESELECT)

        # Delegate UI updates to UI component
        if self.ui_component:
            # Clear ALL container styles first
            for i, container in enumerate(self.ui_component.get_aoi_containers()):
                self.ui_component.update_aoi_selection_style(container, False)

            # Apply selection style to the clicked container
            if aoi_index >= 0 and visible_index >= 0 and visible_index < len(self.ui_component.get_aoi_containers()):
                container = self.ui_component.get_aoi_containers()[visible_index]
                self.ui_component.update_aoi_selection_style(container, True)
                container.update()
                container.repaint()

                # Scroll the AOI list to bring the selected item into view
                self.ui_component.scroll_to_aoi(visible_index)

        # Update AOI on GPS map if available
        if hasattr(self.parent, 'gps_map_controller') and self.parent.gps_map_controller:
            self.parent.gps_map_controller.update_aoi_on_map()

        # Sync selection to gallery (if it exists). A deselect has no tile to
        # find, and looking for one walks the whole gallery model.
        if aoi_index >= 0 and hasattr(self.parent, 'gallery_controller'):
            # Only sync if actually in gallery mode to avoid unnecessary work
            if hasattr(self.parent, 'gallery_mode') and self.parent.gallery_mode:
                self.parent.gallery_controller.sync_selection_from_aoi_controller(
                    self.parent.current_image, aoi_index
                )

        # Update the on-image selected-AOI overlay (number badge + ruler).
        overlay = getattr(self.parent, 'aoi_overlay_controller', None)
        if overlay is not None:
            selected = self.get_selected_aoi()
            if selected is not None:
                overlay.show_for_aoi(selected[0])
            else:
                overlay.clear()

    def clear_selection(self):
        """Deselect the current AOI, if any.

        Called by the image load pipeline when the image on screen changes:
        the selection is an index into the previous image's AOI list and
        means nothing on another image.
        """
        if self.selected_aoi_index >= 0:
            self.select_aoi(-1, -1)

    def find_aoi_by_number(self, number):
        """Resolve a run-wide AOI number to its (image_index, aoi_index).

        Args:
            number (int): The run-wide unique AOI number.

        Returns:
            tuple | None: (image_index, aoi_index), or None if no AOI in the
                project carries that number.
        """
        for image_index, image in enumerate(getattr(self.parent, 'images', None) or []):
            for aoi_index, aoi in enumerate(image.get('areas_of_interest', [])):
                if aoi.get('number') == number:
                    return (image_index, aoi_index)
        return None

    def go_to_aoi_number(self, number):
        """Select and scroll to the AOI with the given run-wide number.

        Works in both gallery mode and single-image mode. Shows a transient
        status message when no AOI carries the requested number or when the
        AOI exists but is hidden by the active filter.

        Args:
            number (int): The run-wide unique AOI number to navigate to.

        Returns:
            bool: True if the AOI was found and revealed.
        """
        location = self.find_aoi_by_number(number)
        if location is None:
            self._show_aoi_jump_message(
                self.tr("No AOI #{number} in this analysis.").format(number=number)
            )
            return False

        image_index, aoi_index = location

        # Gallery mode: the gallery controller owns the flattened model and
        # knows how to reveal a specific row.
        if (getattr(self.parent, 'gallery_mode', False)
                and hasattr(self.parent, 'gallery_controller')):
            if self.parent.gallery_controller.go_to_aoi(image_index, aoi_index):
                return True
            self._show_aoi_jump_message(
                self.tr("AOI #{number} is hidden by the current filter.").format(number=number)
            )
            return False

        # Single-image mode: load the parent image, then select the AOI.
        if self.parent.current_image != image_index:
            self.parent.current_image = image_index
            self.parent._load_image()
        if not self._select_and_reveal_aoi(aoi_index):
            self._show_aoi_jump_message(
                self.tr("AOI #{number} is hidden by the current filter.").format(number=number)
            )
            return False
        return True

    def _select_and_reveal_aoi(self, aoi_index):
        """Select an AOI in single-image mode and zoom the main image to it.

        Args:
            aoi_index (int): Index of the AOI within the current image.

        Returns:
            bool: True if the AOI is visible (not filtered out) and was selected.
        """
        visible_index = self.aoi_index_to_visible_index.get(aoi_index)
        if visible_index is None and self.ui_component is not None:
            # The visible-index map can be stale (for example right after a
            # new AOI was created); rebuild the AOI list once and retry.
            self.ui_component.refresh_aoi_display()
            visible_index = self.aoi_index_to_visible_index.get(aoi_index)
        if visible_index is None:
            return False
        self.select_aoi(aoi_index, visible_index)
        try:
            image = self.parent.images[self.parent.current_image]
            aois = image.get('areas_of_interest', [])
            if 0 <= aoi_index < len(aois):
                center = aois[aoi_index].get('center')
                if center and hasattr(self.parent, 'main_image'):
                    self.parent.main_image.zoomToArea(center, 6)
        except Exception as e:
            self.logger.error(f"Error zooming to AOI during jump: {e}")
        return True

    def _show_aoi_jump_message(self, message):
        """Show a transient status message about an AOI jump.

        Args:
            message (str): The already-translated message to display.
        """
        status_controller = getattr(self.parent, 'status_controller', None)
        if status_controller is not None and hasattr(status_controller, 'show_toast'):
            status_controller.show_toast(message, 3000, color="#FFA500")
        else:
            self.logger.info(message)

    def find_aoi_at_position(self, x, y):
        """Find the AOI at the given cursor position.

        This method checks ALL AOIs geometrically (regardless of current filtering/sorting)
        and then looks up the visible index from the mapping built when thumbnails were loaded.

        Args:
            x (int): X coordinate in image space
            y (int): Y coordinate in image space

        Returns:
            tuple: (aoi_index, visible_index) where:
                   - Both >= 0: AOI found and visible in thumbnail bar
                   - aoi_index >= 0, visible_index == -1: AOI found but filtered out
                   - Both == -1: No AOI at cursor position
        """
        # Return if cursor is outside the image
        if x < 0 or y < 0:
            return (-1, -1)

        # Get current image and its AOIs
        if not hasattr(self.parent, 'images') or not hasattr(self.parent, 'current_image'):
            return (-1, -1)

        image = self.parent.images[self.parent.current_image]
        if 'areas_of_interest' not in image:
            return (-1, -1)

        areas_of_interest = image['areas_of_interest']

        # Check each AOI geometrically to see if cursor is within it
        # We check ALL AOIs regardless of filtering to detect if cursor is over a filtered-out AOI
        for aoi_index, aoi in enumerate(areas_of_interest):
            # Get AOI center and radius
            center = aoi['center']
            radius = aoi.get('radius', 0)

            # Check if cursor is within the AOI circle
            cx, cy = center
            distance_squared = (x - cx) ** 2 + (y - cy) ** 2
            if distance_squared <= radius ** 2:
                # Found an AOI at cursor position
                # Look up visible index from mapping (built when thumbnails were loaded)
                visible_index = self.aoi_index_to_visible_index.get(aoi_index, -1)
                return (aoi_index, visible_index)

        return (-1, -1)

    def save_flagged_aoi_to_xml(self, image_index, aoi_index, is_flagged):
        """Save the flagged status of an AOI to XML.

        Args:
            image_index (int): Index of the image
            aoi_index (int): Index of the AOI within the image
            is_flagged (bool): Whether the AOI is flagged
        """
        if hasattr(self.parent, 'images') and 0 <= image_index < len(self.parent.images):
            image = self.parent.images[image_index]
            if 'areas_of_interest' in image and 0 <= aoi_index < len(image['areas_of_interest']):
                aoi = image['areas_of_interest'][aoi_index]
                aoi['flagged'] = is_flagged
                if is_flagged:
                    # Flagged and duplicate are exclusive: a flagged AOI is reported itself
                    aoi.pop('duplicate_of', None)

                # Update the XML element if it exists
                if 'xml' in aoi and aoi['xml'] is not None:
                    self._sync_review_state_to_xml(aoi)
                    self.parent.save_results(
                        f"{'flagging' if is_flagged else 'unflagging'} AOI "
                        f"{aoi.get('number', aoi_index)} of {image.get('path', image_index)}")

    def save_aoi_comment_to_xml(self, image_index, aoi_index, comment):
        """Save a user comment for an AOI to XML.

        Args:
            image_index (int): Index of the image
            aoi_index (int): Index of the AOI within the image
            comment (str): The user comment text
        """
        if hasattr(self.parent, 'images') and 0 <= image_index < len(self.parent.images):
            image = self.parent.images[image_index]
            if 'areas_of_interest' in image and 0 <= aoi_index < len(image['areas_of_interest']):
                aoi = image['areas_of_interest'][aoi_index]
                aoi['user_comment'] = comment

                # Update the XML element if it exists
                if 'xml' in aoi and aoi['xml'] is not None:
                    if comment:
                        aoi['xml'].set('user_comment', str(comment))
                    else:
                        # Remove attribute if comment is empty
                        if 'user_comment' in aoi['xml'].attrib:
                            del aoi['xml'].attrib['user_comment']

                    self.parent.save_results(
                        f"saving the comment on AOI {aoi.get('number', aoi_index)} "
                        f"of {image.get('path', image_index)}")

    def set_aoi_flags_bulk(self, items, flagged):
        """Set the flag state on multiple AOIs with a single XML save.

        Args:
            items: Iterable of (image_index, aoi_index) pairs.
            flagged (bool): Desired flag state for every item.

        Returns:
            int: Number of AOIs actually updated.
        """
        touched_images = set()
        applied = 0
        for image_index, aoi_index in items:
            aoi = self._get_aoi_safe(image_index, aoi_index)
            if aoi is None:
                continue
            aoi['flagged'] = flagged
            # An explicit flag/unflag decision replaces a duplicate mark
            aoi.pop('duplicate_of', None)
            self._sync_review_state_to_xml(aoi)

            flagged_set = self.flagged_aois.setdefault(image_index, set())
            if flagged:
                flagged_set.add(aoi_index)
            else:
                flagged_set.discard(aoi_index)
            touched_images.add(image_index)
            applied += 1

        if touched_images:
            self._save_xml_and_refresh_bulk(touched_images)
        return applied

    def set_aoi_comments_bulk(self, items, comment):
        """Set the same comment on multiple AOIs with a single XML save.

        An empty comment clears the comment (mirrors save_aoi_comment_to_xml).

        Args:
            items: Iterable of (image_index, aoi_index) pairs.
            comment (str): Comment text to apply to every item.

        Returns:
            int: Number of AOIs actually updated.
        """
        touched_images = set()
        applied = 0
        for image_index, aoi_index in items:
            aoi = self._get_aoi_safe(image_index, aoi_index)
            if aoi is None:
                continue
            aoi['user_comment'] = comment
            if aoi.get('xml') is not None:
                if comment:
                    aoi['xml'].set('user_comment', str(comment))
                elif 'user_comment' in aoi['xml'].attrib:
                    del aoi['xml'].attrib['user_comment']
            touched_images.add(image_index)
            applied += 1

        if touched_images:
            self._save_xml_and_refresh_bulk(touched_images)
        return applied

    def set_aoi_duplicates_bulk(self, items, primary):
        """Mark AOIs as duplicates of a primary AOI with a single XML save.

        See AOIDuplicateService.mark_duplicates for the linking rules (a
        duplicate's own flag is cleared; links stay one level deep).

        Args:
            items: Iterable of (image_index, aoi_index) pairs to mark.
            primary: (image_index, aoi_index) of the AOI they duplicate.

        Returns:
            AOIDuplicateService.DuplicateChange: ``primary`` is the AOI actually
                linked to (None if unusable) and ``count`` how many were marked.
        """
        change = AOIDuplicateService.mark_duplicates(self.parent.images, items, primary)
        self._apply_review_state_change(change.touched)
        return change

    def clear_aoi_duplicates_bulk(self, items):
        """Remove the duplicate mark from AOIs with a single XML save.

        Returns:
            AOIDuplicateService.DuplicateChange
        """
        change = AOIDuplicateService.clear_duplicates(self.parent.images, items)
        self._apply_review_state_change(change.touched)
        return change

    def unmark_duplicate(self, image_index, aoi_index):
        """Remove the duplicate mark from one AOI if it has one.

        The flag toggles call this first: on a duplicate the flag shows in the
        duplicate colour, and toggling it switches the duplicate mark off rather
        than flagging the AOI on top of it.

        Returns:
            bool: True if the AOI was a duplicate (and no longer is).
        """
        aoi = self._get_aoi_safe(image_index, aoi_index)
        if aoi is None or not AOIDuplicateService.is_duplicate(self.parent.images, aoi):
            return False
        primary_number = AOIDuplicateService.get_duplicate_of(aoi)
        self.clear_aoi_duplicates_bulk([(image_index, aoi_index)])
        if hasattr(self.parent, 'status_controller'):
            self.parent.status_controller.show_toast(
                self.tr("AOI #{number} is no longer a duplicate of AOI #{primary}").format(
                    number=aoi.get('number'), primary=primary_number),
                2500, color="#808080")
        return True

    def _sync_review_state_to_xml(self, aoi):
        """Write an AOI's flag and duplicate link to its XML element (no save)."""
        if aoi is None or aoi.get('xml') is None:
            return
        xml_element = aoi['xml']
        xml_element.set('flagged', str(bool(aoi.get('flagged', False))))
        duplicate_of = AOIDuplicateService.get_duplicate_of(aoi)
        if duplicate_of is not None:
            xml_element.set('duplicate_of', str(duplicate_of))
        elif 'duplicate_of' in xml_element.attrib:
            del xml_element.attrib['duplicate_of']

    def _apply_review_state_change(self, refs):
        """Persist flag/duplicate changes on *refs* with one save and refresh the views."""
        touched_images = set()
        for image_index, aoi_index in refs:
            aoi = self._get_aoi_safe(image_index, aoi_index)
            if aoi is None:
                continue
            self._sync_review_state_to_xml(aoi)
            flagged_set = self.flagged_aois.setdefault(image_index, set())
            if aoi.get('flagged', False):
                flagged_set.add(aoi_index)
            else:
                flagged_set.discard(aoi_index)
            touched_images.add(image_index)

        if not touched_images:
            return

        self.parent.save_results("saving duplicate AOI changes")

        if getattr(self.parent, 'current_image', None) in touched_images and self.ui_component:
            self.ui_component.refresh_aoi_display()

        gallery_controller = getattr(self.parent, 'gallery_controller', None)
        if gallery_controller:
            try:
                gallery_controller.refresh_review_state()
            except Exception as e:
                self.logger.error(f"Error refreshing gallery after duplicate change: {e}")

        # Marking a flagged AOI as a duplicate unflags it, which the GPS map shows
        gps_map_controller = getattr(self.parent, 'gps_map_controller', None)
        map_dialog = getattr(gps_map_controller, 'map_dialog', None) if gps_map_controller else None
        if map_dialog is not None and map_dialog.isVisible():
            try:
                gps_map_controller.extract_gps_data()
                current_gps_index = next(
                    (i for i, data in enumerate(gps_map_controller.gps_data)
                     if data['index'] == self.parent.current_image), None)
                if current_gps_index is not None:
                    map_dialog.update_gps_data(gps_map_controller.gps_data, current_gps_index)
            except Exception as e:
                self.logger.error(f"Error refreshing GPS map after duplicate change: {e}")

    def _get_aoi_safe(self, image_index, aoi_index):
        """Return the AOI dict at (image_index, aoi_index), or None if invalid."""
        if image_index is None or aoi_index is None:
            return None
        if not hasattr(self.parent, 'images'):
            return None
        if not (0 <= image_index < len(self.parent.images)):
            return None
        aois = self.parent.images[image_index].get('areas_of_interest', [])
        if not (0 <= aoi_index < len(aois)):
            return None
        return aois[aoi_index]

    def _save_xml_and_refresh_bulk(self, touched_images):
        """Persist bulk AOI edits with one XML save and refresh affected displays."""
        self.parent.save_results("saving bulk AOI changes")

        if getattr(self.parent, 'current_image', None) in touched_images and self.ui_component:
            self.ui_component.refresh_aoi_display()

        if hasattr(self.parent, 'gallery_controller') and self.parent.gallery_controller:
            try:
                self.parent.gallery_controller.refresh_gallery()
            except Exception:
                pass

    def edit_aoi_comment(self, aoi_index, image_idx=None):
        """Open dialog to edit the comment for an AOI.

        Args:
            aoi_index (int): Index of the AOI to edit comment for
            image_idx (int, optional): Index of the AOI's parent image. If
                None, the currently displayed image is used. Gallery mode
                passes this explicitly because the selected AOI may live on
                a different image than the one on screen.
        """
        if aoi_index < 0:
            return

        if image_idx is None:
            image_idx = self.parent.current_image

        if image_idx < 0 or image_idx >= len(self.parent.images):
            return

        image = self.parent.images[image_idx]
        if 'areas_of_interest' not in image or aoi_index >= len(image['areas_of_interest']):
            return

        aoi = image['areas_of_interest'][aoi_index]
        current_comment = aoi.get('user_comment', '')

        # Open comment dialog
        dialog = AOICommentDialog(self.parent, current_comment)

        if dialog.exec():
            # User clicked OK - save the comment
            new_comment = dialog.get_comment()
            self.save_aoi_comment_to_xml(image_idx, aoi_index, new_comment)

            # Refresh the single-image AOI display if the edit was for the
            # currently displayed image.
            if image_idx == self.parent.current_image and self.ui_component:
                self.ui_component.refresh_aoi_display()

            # Refresh the gallery view if it exists so the comment icon
            # state updates immediately.
            if hasattr(self.parent, 'gallery_controller') and self.parent.gallery_controller:
                try:
                    self.parent.gallery_controller.refresh_gallery()
                except Exception:
                    pass

            # Show confirmation toast
            if hasattr(self.parent, 'status_controller'):
                if new_comment:
                    self.parent.status_controller.show_toast(self.tr("Comment saved"), 2000, color="#00C853")
                else:
                    self.parent.status_controller.show_toast(self.tr("Comment cleared"), 2000, color="#808080")

    def toggle_aoi_flag(self):
        """Toggle the flag status of the currently selected AOI."""
        if not self.has_actionable_selection():
            return
        # Delegate to index-based toggle (suppresses comment dialog)
        self.toggle_aoi_flag_by_index(self.selected_aoi_index)

    def has_actionable_selection(self):
        """True when the selected AOI is on this image and shown in the list.

        A keyboard action must never reach an AOI the operator cannot see:
        one hidden by a filter applied after it was selected, or one on an
        image the selection was not made on.
        """
        if self.selected_aoi_index < 0:
            return False
        if self._selection_image_index != getattr(self.parent, 'current_image', None):
            return False
        return self.selected_aoi_index in self.aoi_index_to_visible_index

    def toggle_aoi_flag_by_index(self, aoi_index):
        """Toggle the flag status of the specified AOI without launching dialogs.

        Args:
            aoi_index (int): Index of the AOI to toggle
        """
        if aoi_index is None or aoi_index < 0:
            return

        # On a duplicate the toggle switches the duplicate mark off
        if self.unmark_duplicate(self.parent.current_image, aoi_index):
            return

        # Get or create flagged set for current image
        if self.parent.current_image not in self.flagged_aois:
            self.flagged_aois[self.parent.current_image] = set()

        flagged_set = self.flagged_aois[self.parent.current_image]

        # Toggle flag status
        is_now_flagged = aoi_index not in flagged_set
        if is_now_flagged:
            flagged_set.add(aoi_index)
        else:
            flagged_set.remove(aoi_index)

        # Save to XML
        self.save_flagged_aoi_to_xml(self.parent.current_image, aoi_index, is_now_flagged)

        # Refresh the AOI display to show/hide flag icon (UI component handles this)
        if self.ui_component:
            self.ui_component.refresh_aoi_display()

        # A flagged-only gallery gains or loses this tile
        self._notify_gallery_aois_changed(self.parent.current_image)

        # Update GPS map if it's open to reflect flagged status change
        if hasattr(self.parent, 'gps_map_controller') and self.parent.gps_map_controller.map_dialog:
            if self.parent.gps_map_controller.map_dialog.isVisible():
                # Re-extract GPS data to update has_flagged status
                self.parent.gps_map_controller.extract_gps_data()
                # Find the current image index in GPS data
                current_gps_index = None
                for i, data in enumerate(self.parent.gps_map_controller.gps_data):
                    if data['index'] == self.parent.current_image:
                        current_gps_index = i
                        break
                # Update the map with refreshed data
                if current_gps_index is not None:
                    self.parent.gps_map_controller.map_dialog.update_gps_data(
                        self.parent.gps_map_controller.gps_data,
                        current_gps_index
                    )

    def show_aoi_context_menu(self, pos, label_widget, center, pixel_area, avg_info=None, aoi_index=None, image_idx=None):
        """Show context menu for AOI coordinate label with copy option.

        Args:
            pos: Position where the context menu was requested (relative to label_widget)
            label_widget: The QLabel widget that was right-clicked
            center: Tuple of (x, y) coordinates of the AOI center
            pixel_area: The area of the AOI in pixels
            avg_info: Average color/temperature information string
            aoi_index: Index of the AOI
            image_idx: Optional parent-image index for gallery mode. None means
                the copy will target the currently displayed image.
        """
        menu = QMenu(label_widget)

        # Style the menu to match the application theme
        menu.setStyleSheet("""
            QMenu {
                background-color: #2b2b2b;
                border: 1px solid #555555;
                color: white;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 20px;
                border-radius: 3px;
            }
            QMenu::item:selected {
                background-color: #505050;
            }
        """)

        # Add copy action
        copy_action = menu.addAction(self.tr("Copy Data"))
        copy_action.triggered.connect(
            lambda: self.copy_aoi_data(center, pixel_area, avg_info, aoi_index, image_idx=image_idx)
        )

        # Add find-similar action
        similar_action = menu.addAction(self.tr("Find Similar AOIs"))
        similar_action.setEnabled(aoi_index is not None and hasattr(self.parent, 'similarity_controller'))
        similar_action.triggered.connect(
            lambda: self.parent.similarity_controller.find_similar_for_selected(
                image_idx=image_idx, aoi_idx=aoi_index)
        )

        # Duplicate marking: link to the AOI it repeats, or undo that link
        target_image_idx = image_idx if image_idx is not None else getattr(self.parent, 'current_image', None)
        aoi = self._get_aoi_safe(target_image_idx, aoi_index)
        if aoi is not None and AOIDuplicateService.is_duplicate(self.parent.images, aoi):
            duplicate_action = menu.addAction(self.tr("Not a Duplicate of AOI #{number}").format(
                number=AOIDuplicateService.get_duplicate_of(aoi)))
            duplicate_action.triggered.connect(
                lambda: self.unmark_duplicate(target_image_idx, aoi_index))
        else:
            duplicate_action = menu.addAction(self.tr("Mark as Duplicate..."))
            duplicate_action.setEnabled(aoi is not None and hasattr(self.parent, 'similarity_controller'))
            duplicate_action.triggered.connect(
                lambda: self.parent.similarity_controller.mark_duplicate_for_selected(
                    image_idx=target_image_idx, aoi_idx=aoi_index)
            )

        # Get the current cursor position (global coordinates)
        global_pos = QCursor.pos()

        # Show menu at cursor position
        menu.exec(global_pos)

    def copy_aoi_data(self, center, pixel_area, avg_info=None, aoi_index=None, image_idx=None):
        """Copy AOI data to clipboard including image name, coordinates, and GPS.

        Args:
            center: Tuple of (x, y) coordinates of the AOI center
            pixel_area: The area of the AOI in pixels
            avg_info: Average color/temperature information string
            aoi_index: Index of the AOI
            image_idx: Optional parent-image index. If None, uses the currently
                displayed image. Gallery mode passes this explicitly so AOIs
                from images other than the one on screen can be copied.
        """
        if image_idx is None:
            image_idx = self.parent.current_image

        if image_idx < 0 or image_idx >= len(self.parent.images):
            return

        # Get image information
        image = self.parent.images[image_idx]
        image_name = image.get('name', 'Unknown')

        # Get image GPS coordinates. For the currently displayed image the
        # viewer already has a formatted string cached in self.parent.messages;
        # for any other image we compute it from EXIF so gallery copies produce
        # the same output.
        if image_idx == self.parent.current_image:
            image_gps_coords = self.parent.messages.get('GPS Coordinates', 'N/A')
        else:
            image_gps_coords = 'N/A'
            try:
                img_service = AOIService(image).image_service
                gps_exif = LocationInfo.get_gps(exif_data=img_service.exif_data)
                if gps_exif:
                    position_format = getattr(self.parent, 'position_format', 'Decimal Degrees')
                    image_gps_coords = LocationInfo.format_coordinates(
                        gps_exif['latitude'], gps_exif['longitude'], position_format
                    )
            except Exception as e:
                self.logger.error(f"Error reading image GPS for clipboard copy: {e}")

        # Get user comment if available
        user_comment = ""
        if aoi_index is not None and 'areas_of_interest' in image:
            if aoi_index < len(image['areas_of_interest']):
                aoi = image['areas_of_interest'][aoi_index]
                user_comment = aoi.get('user_comment', '')

        # Calculate AOI GPS coordinates with metadata
        gps_result = self.calculate_aoi_gps(aoi_index, return_metadata=True, image_idx=image_idx)

        if gps_result:
            aoi_gps_coords = gps_result['coords_text']
            elevation_source = gps_result.get('elevation_source', 'flat')
            terrain_elev = gps_result.get('terrain_elevation_m')
        else:
            aoi_gps_coords = "N/A"
            elevation_source = None
            terrain_elev = None

        # Format the data for clipboard
        clipboard_text = f"Image: {image_name}\n"

        # Add user comment if present
        if user_comment:
            clipboard_text += f"User Comment: {user_comment}\n"

        clipboard_text += (
            f"AOI Coordinates: X={center[0]}, Y={center[1]}\n"
            f"AOI Area: {pixel_area:.0f} px\n"
        )

        # Add average info if available
        if avg_info:
            clipboard_text += f"Average: {avg_info}\n"

        clipboard_text += f"Image GPS Coordinates: {image_gps_coords}\n"
        clipboard_text += f"AOI GPS Coordinates: {aoi_gps_coords}\n"

        # Add elevation source info
        if elevation_source == 'terrain' and terrain_elev is not None:
            clipboard_text += f"Elevation Method: Terrain-corrected ({terrain_elev:.1f}m terrain elevation)"
        else:
            clipboard_text += "Elevation Method: Flat terrain assumed"

        # Copy to clipboard
        QApplication.clipboard().setText(clipboard_text)

        # Show confirmation toast
        if hasattr(self.parent, 'status_controller'):
            self.parent.status_controller.show_toast(self.tr("AOI data copied"), 2000, color="#00C853")

    def calculate_aoi_gps(self, aoi_index, return_metadata=False, image_idx=None):
        """Calculate GPS coordinates for a specific AOI.

        Args:
            aoi_index: Index of the AOI
            return_metadata: If True, return dict with coordinates and elevation source info
            image_idx: Optional parent-image index. If None, uses the currently
                displayed image. Gallery mode passes this explicitly.

        Returns:
            If return_metadata=False: String with formatted GPS coordinates or "N/A"
            If return_metadata=True: Dict with 'coords_text', 'lat', 'lon', 'elevation_source', etc.
        """
        try:
            if aoi_index is None or aoi_index < 0:
                return "N/A" if not return_metadata else None

            if image_idx is None:
                image_idx = self.parent.current_image

            if image_idx < 0 or image_idx >= len(self.parent.images):
                return "N/A" if not return_metadata else None

            image = self.parent.images[image_idx]
            if 'areas_of_interest' not in image or aoi_index >= len(image['areas_of_interest']):
                return "N/A" if not return_metadata else None

            aoi = image['areas_of_interest'][aoi_index]

            # The image on screen reuses the cached service built on the
            # viewer's already-loaded ImageService; any other image gets its own
            aoi_service = (self._get_aoi_service() if image_idx == self.parent.current_image else None) \
                or AOIService(image)

            # Get custom altitude if available
            custom_alt_ft = None
            if hasattr(self.parent, 'custom_agl_altitude_ft') and self.parent.custom_agl_altitude_ft and self.parent.custom_agl_altitude_ft > 0:
                custom_alt_ft = self.parent.custom_agl_altitude_ft

            # Check if terrain is enabled in preferences
            use_terrain = getattr(self.parent, 'use_terrain_elevation', True)

            # Calculate AOI GPS coordinates with full metadata
            result = aoi_service.calculate_gps_with_metadata(image, aoi, custom_alt_ft, use_terrain)

            if result:
                lat, lon = result.latitude, result.longitude

                # Get position format preference
                position_format = getattr(self.parent, 'position_format', 'Decimal Degrees')

                # Use LocationInfo for formatting
                coords_text = LocationInfo.format_coordinates(lat, lon, position_format)

                if return_metadata:
                    return {
                        'coords_text': coords_text,
                        'lat': lat,
                        'lon': lon,
                        'elevation_source': result.elevation_source,
                        'terrain_elevation_m': result.terrain_elevation_m,
                        'effective_agl_m': result.effective_agl_m,
                        'terrain_resolution_m': result.terrain_resolution_m
                    }
                return coords_text

            return "N/A" if not return_metadata else None

        except Exception as e:
            self.logger.error(f"Error calculating AOI GPS: {e}")
            return "N/A" if not return_metadata else None

    def show_aoi_location(self, aoi_index, image_idx=None, anchor_widget=None, anchor_point=None):
        """Calculate and show GPS location for an AOI.

        Args:
            aoi_index: Index of the AOI
            image_idx: Optional image index (for gallery mode). If None, uses current image.
            anchor_widget: Optional widget to anchor the popup to (for single-image mode)
            anchor_point: Optional QPoint in global coordinates to anchor the popup to (for gallery mode)
        """
        try:
            # Use provided image index or current image
            if image_idx is None:
                image_idx = self.parent.current_image

            if image_idx < 0 or image_idx >= len(self.parent.images):
                self.parent.status_controller.show_toast(self.tr("Invalid image index"), 3000, color="#F44336")
                return

            image = self.parent.images[image_idx]
            if 'areas_of_interest' not in image or aoi_index >= len(image['areas_of_interest']):
                self.parent.status_controller.show_toast(self.tr("Invalid AOI index"), 3000, color="#F44336")
                return

            aoi = image['areas_of_interest'][aoi_index]

            # The image on screen reuses the cached service built on the
            # viewer's already-loaded ImageService; any other image gets its own
            aoi_service = (self._get_aoi_service() if image_idx == self.parent.current_image else None) \
                or AOIService(image)

            # Get custom altitude if available
            custom_alt_ft = None
            if hasattr(self.parent, 'custom_agl_altitude_ft') and self.parent.custom_agl_altitude_ft and self.parent.custom_agl_altitude_ft > 0:
                custom_alt_ft = self.parent.custom_agl_altitude_ft

            # Check if terrain is enabled in preferences
            use_terrain = getattr(self.parent, 'use_terrain_elevation', True)

            # Calculate AOI GPS coordinates with metadata
            result = aoi_service.calculate_gps_with_metadata(image, aoi, custom_alt_ft, use_terrain)

            if not result:
                # Collect diagnostic information for the user to share
                try:
                    # Get basic info from image service
                    img_service = aoi_service.image_service
                    gps_exif = LocationInfo.get_gps(exif_data=img_service.exif_data)

                    diag_info = {
                        "error": "Could not calculate AOI location",
                        "image_path": str(image.get('path', 'N/A')),
                        "aoi_center": aoi.get('center', 'N/A'),
                        "custom_alt_ft": custom_alt_ft,
                        "use_terrain_preference": use_terrain,
                        "drone_make": img_service.drone_make if hasattr(img_service, 'drone_make') else 'N/A',
                        # Above the takeoff point, not above the terrain -
                        # the distinction that matters when this fails.
                        "reported_ato_m": img_service.get_relative_altitude('m'),
                        "altitude_reference": img_service.get_altitude_reference(),
                        "reported_asl_m": img_service.get_asl_altitude('m'),
                        "camera_pitch": img_service.get_camera_pitch(),
                        "camera_yaw": img_service.get_camera_yaw(),
                        "camera_intrinsics": img_service.get_camera_intrinsics(),
                        "gps_exif": gps_exif,
                        "image_shape": img_service.img_array.shape[:2] if hasattr(img_service, 'img_array') and img_service.img_array is not None else 'N/A'
                    }

                    # Deduce possible reasons for failure
                    reasons = []
                    if not gps_exif:
                        reasons.append("Missing GPS coordinates in image EXIF data.")
                    if not diag_info["camera_intrinsics"]:
                        reasons.append("Camera model not recognized or missing focal length/sensor data in database.")

                    altitude_m = custom_alt_ft * 0.3048 if custom_alt_ft else diag_info["reported_ato_m"]
                    if altitude_m is None or altitude_m <= 0:
                        reasons.append(
                            f"Invalid altitude for calculation: {altitude_m}m. Ensure the image "
                            "carries altitude metadata (drone-dji:RelativeAltitude) or set a "
                            "custom altitude.")

                    if diag_info["camera_pitch"] is not None and diag_info["camera_pitch"] > -5:
                        reasons.append(f"Camera pitch ({diag_info['camera_pitch']}°) is too close to horizontal; the AOI might be above the horizon.")

                    diag_info["potential_reasons"] = reasons

                    # Copy to clipboard
                    diag_json = json.dumps(diag_info, indent=4)
                    QApplication.clipboard().setText(diag_json)

                    self.parent.status_controller.show_toast(
                        self.tr("Could not calculate AOI location. Diagnostic info copied to clipboard!"),
                        6000,
                        color="#F44336"
                    )
                except Exception as diag_err:
                    self.logger.error(f"Error generating diagnostic info: {diag_err}")
                    self.parent.status_controller.show_toast(self.tr("Could not calculate AOI location"), 3000, color="#F44336")
                return

            lat, lon = result.latitude, result.longitude

            # Get position format preference
            position_format = getattr(self.parent, 'position_format', 'Decimal Degrees')

            # Format coordinates
            coord_text = LocationInfo.format_coordinates(lat, lon, position_format)

            # Add elevation source indicator
            if result.elevation_source == 'terrain':
                # Terrain elevation was used. Shown in the operator's own
                # DistanceUnit: this sits beside a status bar in feet, and
                # a popup answering in metres reads as a different system.
                unit = getattr(self.parent, 'distance_unit', 'ft')
                source_icon = "🏔️"
                elevation = FormatHelper.format_elevation(
                    result.terrain_elevation_m, unit)
                if elevation:
                    source_tooltip = self.tr("Terrain elevation: {value}").format(
                        value=elevation)
                else:
                    source_tooltip = self.tr("Terrain-corrected")
                if result.terrain_resolution_m:
                    # The DEM's own sample spacing - 1 m means local USGS
                    # 3DEP answered, ~38 m the global online source.
                    resolution = FormatHelper.format_elevation(
                        result.terrain_resolution_m, unit, places=0)
                    source_tooltip += self.tr(" (~{value} resolution)").format(
                        value=resolution)
            else:
                # Flat terrain assumed
                source_icon = "⬜"
                source_tooltip = self.tr("Flat terrain assumed")

            # Show popup using coordinate controller's method
            if hasattr(self.parent, 'coordinate_controller'):
                # Build display text with elevation source
                display_text = f"{coord_text} {source_icon}"

                # The AOI's position travels with this popup only. It used to
                # be written into the coordinate controller's viewer-level
                # coordinates (the image's own position), where it stayed:
                # the status-bar popup then showed the image's coordinates in
                # its title and shared this AOI's.
                self.parent.coordinate_controller.show_coordinates_popup(
                    display_text,
                    anchor_widget=anchor_widget,
                    anchor_point=anchor_point,
                    tooltip=source_tooltip,
                    decimal_coords=(lat, lon)
                )
            else:
                # Fallback: show simple message with source
                self.parent.status_controller.show_toast(
                    self.tr("AOI Location: {coordinates} {source}").format(
                        coordinates=coord_text, source=source_icon),
                    5000,
                    color="#00C853"
                )

        except Exception as e:
            self.logger.error(f"Error showing AOI location: {e}")
            self.parent.status_controller.show_toast(
                self.tr("Error calculating location: {error}").format(error=str(e)), 3000, color="#F44336")

    def calculate_hue_distance(self, hue1, hue2):
        """Calculate the circular distance between two hue values.

        Args:
            hue1: First hue value (0-360)
            hue2: Second hue value (0-360)

        Returns:
            float: Shortest distance between hues (0-180)
        """
        return hue_distance(hue1, hue2)

    def get_aoi_color_info(self, aoi):
        """Representative colour of an AOI on the current image, or None.

        None on thermal imagery: its "colour" is a palette entry, not
        something a hue filter or sort can mean.
        """
        try:
            if self._is_thermal():
                return None
            if aoi.get('color_info'):
                # Analysis-time colour: no image decode needed.
                return aoi['color_info']

            # Use cached AOIService for current image
            aoi_service = self._get_aoi_service()
            if not aoi_service:
                return None

            # Prefer the analysis-time color so color sort/filter matches the hue
            # shown on the AOI swatch (see get_cached_or_representative_color).
            return aoi_service.get_cached_or_representative_color(aoi)
        except Exception as e:
            self.logger.error(f"Error getting AOI colour: {e}")
            return None

    def current_temperature_data(self):
        """Temperature array of the image on screen, or None if it is not loaded yet."""
        thermal = getattr(self.parent, 'thermal_controller', None)
        if thermal is None or not hasattr(thermal, 'temperature_data_for'):
            return None
        images = getattr(self.parent, 'images', None) or []
        current = getattr(self.parent, 'current_image', None)
        if not isinstance(current, int) or not (0 <= current < len(images)):
            return None
        return thermal.temperature_data_for(images[current].get('path'))

    def on_thermal_data_loaded(self, image_index, temperature_data, temperature_unit):
        """Measure the temperature of this image's AOIs that have none stored.

        Kept in memory (Celsius, like analysis): the list then shows, and the
        temperature filter and sort then use, one value per AOI.
        """
        images = getattr(self.parent, 'images', None) or []
        if temperature_data is None or not (0 <= image_index < len(images)):
            return
        filled = AOIMeasurementService.backfill_temperatures(
            images[image_index].get('areas_of_interest', []), temperature_data, temperature_unit)
        if not filled:
            return
        if image_index == getattr(self.parent, 'current_image', None) and self.ui_component:
            self.ui_component.refresh_aoi_display()
        self._notify_gallery_aois_changed(image_index)

    def _measure_new_aoi(self, aoi):
        """Give an operator-drawn AOI the colour or temperature analysis would have."""
        try:
            if self._is_thermal():
                value = AOIMeasurementService.average_temperature(self.current_temperature_data(), aoi)
                if value is not None:
                    aoi['temperature'] = AOIMeasurementService.to_celsius(value, self._temperature_unit())
                return
            aoi_service = self._get_aoi_service()
            if aoi_service is not None:
                color_info = AOIMeasurementService.color_info_from_result(
                    aoi_service.get_aoi_representative_color(aoi))
                if color_info:
                    aoi['color_info'] = color_info
        except Exception as e:
            self.logger.error(f"Could not measure the new AOI at {aoi.get('center')}: {e}")

    def _notify_gallery_aois_changed(self, image_index=None):
        """Tell the gallery an edit here changed AOIs it may be showing.

        For edits that keep every AOI at its index (flag, comment, duplicate
        marks); an AOI added or removed goes through
        _notify_gallery_aoi_list_changed.
        """
        gallery = getattr(self.parent, 'gallery_controller', None)
        if gallery is None or not hasattr(gallery, 'notify_aois_changed'):
            return
        try:
            gallery.notify_aois_changed(image_index)
        except Exception as e:
            self.logger.error(f"Error refreshing the gallery after an AOI change on image {image_index}: {e}")

    def get_aoi_hue(self, aoi):
        """Get the hue value for an AOI.

        Args:
            aoi: AOI dictionary

        Returns:
            float: Hue value (0-360), or None when it cannot be calculated or
            the AOI is grey/white/black (see AOIFilterService.color_hue)
        """
        return color_hue(self.get_aoi_color_info(aoi))

    def sort_aois_with_indices(self, areas_of_interest):
        """Sort AOIs based on current sort method, preserving original indices.

        Args:
            areas_of_interest: List of AOI dictionaries

        Returns:
            list: List of tuples (aoi, original_index) sorted by current method
        """
        # Create list of (aoi, index) tuples
        aois_with_indices = list(enumerate(areas_of_interest))

        if self.sort_method is None:
            # No sorting, return as-is
            return aois_with_indices

        try:
            if self.sort_method == 'area_asc':
                # Sort by pixel area, smallest first
                aois_with_indices.sort(key=lambda x: x[1].get('area', 0))

            elif self.sort_method == 'area_desc':
                # Sort by pixel area, largest first
                aois_with_indices.sort(key=lambda x: x[1].get('area', 0), reverse=True)

            elif self.sort_method == 'confidence_asc':
                # Sort by confidence, lowest first; AOIs without one go last
                aois_with_indices.sort(key=lambda x: value_sort_key(x[1].get('confidence')))

            elif self.sort_method == 'confidence_desc':
                # Sort by confidence, highest first; AOIs without one go last
                aois_with_indices.sort(key=lambda x: value_sort_key(x[1].get('confidence'), descending=True))

            elif self.sort_method == 'color':
                # Sort by hue distance from target color
                if self.sort_color_hue is not None:
                    def color_sort_key(item):
                        idx, aoi = item
                        hue = self.get_aoi_hue(aoi)
                        if hue is None:
                            return 999999  # Put items without hue at the end
                        return self.calculate_hue_distance(hue, self.sort_color_hue)

                    aois_with_indices.sort(key=color_sort_key)

            elif self.sort_method == 'x':
                # Sort by X coordinate, smallest first
                aois_with_indices.sort(key=lambda x: x[1]['center'][0])

            elif self.sort_method == 'y':
                # Sort by Y coordinate, smallest first
                aois_with_indices.sort(key=lambda x: x[1]['center'][1])

            elif self.sort_method == 'temperature_asc':
                # Sort by temperature, lowest first (Celsius); missing/NaN go last
                aois_with_indices.sort(key=lambda x: value_sort_key(x[1].get('temperature')))

            elif self.sort_method == 'temperature_desc':
                # Sort by temperature, highest first (Celsius); missing/NaN go last
                aois_with_indices.sort(key=lambda x: value_sort_key(x[1].get('temperature'), descending=True))

            elif self.sort_method == 'similarity_groups':
                # Keep this image's AOIs in the dataset-wide group order
                image_path = self.parent.images[self.parent.current_image].get('path')
                aois_with_indices.sort(key=lambda x: self.get_similarity_rank(image_path, x[1]))

        except Exception as e:
            self.logger.error(f"Error sorting AOIs: {e}")

        return aois_with_indices

    def filter_aois_with_indices(self, aois_with_indices, img_idx):
        """Filter AOIs based on current filter settings.

        The decision is AOIFilterService's, shared with the gallery so the two
        views cannot disagree about the same AOI; this controller supplies the
        facts it holds (flag state, colour, temperature).

        Args:
            aois_with_indices: List of tuples (original_index, aoi)
            img_idx: Image index the AOIs belong to

        Returns:
            list: Filtered list of tuples (original_index, aoi)
        """
        criteria = self.get_filter_criteria()
        if not criteria.is_active(self._is_thermal()):
            return list(aois_with_indices)
        items = [(img_idx, original_idx, aoi) for original_idx, aoi in aois_with_indices]
        kept = self.filter_service.filter_items(
            items, getattr(self.parent, 'images', None) or [], criteria,
            is_flagged=lambda i, a, _aoi: a in self.flagged_aois.get(i, set()),
            color_of=lambda _i, _a, aoi: self.get_aoi_color_info(aoi),
            temperature_of=lambda _i, _a, aoi: aoi.get('temperature'),
            is_thermal=self._is_thermal(),
            temperature_unit=self._temperature_unit())
        return [(original_idx, aoi) for _, original_idx, aoi in kept]

    def get_filter_criteria(self):
        """The current filter settings as an AOIFilterCriteria."""
        return AOIFilterCriteria.from_controller(self)

    def _is_thermal(self):
        return getattr(self.parent, 'is_thermal', False) is True

    def _temperature_unit(self):
        unit = getattr(self.parent, 'temperature_unit', 'C')
        return unit if unit in ('C', 'F') else 'C'

    def _get_scaled_mask(self, width, height):
        """Binary mask at these dimensions, or None.

        Delegates to :class:`~core.services.image.MaskFilterService.MaskFilterService`.
        """
        return self._mask_service.get_scaled_mask(width, height)

    def _invalidate_mask_cache(self):
        """Drop the loaded mask and every scaled copy of it."""
        self._mask_service.invalidate()

    def set_sort_method(self, method, color_hue=None):
        """Set the sort method for AOIs.

        Args:
            method: Sort method ('area_asc', 'area_desc', 'color', 'x', 'y', or None)
            color_hue: Hue value (0-360) for color-based sorting (optional)
        """
        self.sort_method = method
        self.sort_color_hue = color_hue

        # Update combo box selection
        self._update_combo_selection()

        # Refresh AOI display
        self.refresh_aoi_display()

        # Always sync to gallery (it's kept alive)
        if hasattr(self.parent, 'gallery_controller'):
            self.parent.gallery_controller.set_sort_method(method, color_hue)

    def set_filters(self, filters):
        """Set filter settings for AOIs.

        Args:
            filters: Dict with filter settings {
                'flagged_only': bool,
                'hide_duplicates': bool,
                'color_hue': int or None,
                'color_range': int or None,
                'area_min': float or None,
                'area_max': float or None,
                'comment_filter': str or None,
                'temperature_min': float or None,
                'temperature_max': float or None
            }
        """
        criteria = AOIFilterCriteria.from_filters(filters)
        criteria.apply_to(self)
        # set_mask_path is a no-op when unchanged, so the scaling cache
        # survives a filter pass that did not touch the mask.
        self._mask_service.set_mask_path(criteria.mask_path)

        # Refresh AOI display
        self.refresh_aoi_display()

        # Always sync to gallery (it's kept alive)
        if hasattr(self.parent, 'gallery_controller'):
            self.parent.gallery_controller.set_filters(filters)

        self._report_filter_problems()
        self.update_filter_indicator()

    def _report_filter_problems(self):
        """Tell the operator when a filter they turned on cannot be applied.

        An unreadable mask is not applied (hiding every AOI would be worse),
        which used to happen silently: the filter looked on and did nothing.
        """
        problem = self.filter_service.mask_problem()
        if problem is None:
            return
        status = getattr(self.parent, 'status_controller', None)
        if status is not None:
            status.show_toast(
                self.tr("Mask filter not applied: the mask image could not be read"), 5000, color="#F44336")

    def filter_status_text(self):
        """One-line description of the active filters for tooltips, or ''."""
        criteria = self.get_filter_criteria()
        names = {
            'flagged': self.tr("flagged only"),
            'duplicates': self.tr("duplicates hidden"),
            'comment': self.tr("comment"),
            'color': self.tr("color"),
            'area': self.tr("pixel area"),
            'temperature': self.tr("temperature"),
            'heatmap': self.tr("detection density"),
            'mask': self.tr("image mask"),
        }
        active = [names[key] for key in criteria.active_filters(self._is_thermal())]
        if not active:
            return ''
        text = self.tr("Active filters: {filters}").format(filters=", ".join(active))
        if self.filter_service.mask_problem() is not None:
            text += "\n" + self.tr("The mask image could not be read, so the mask filter is not applied.")
        return text

    def update_filter_indicator(self):
        """Show on the Filter button whether any filter is narrowing the AOIs.

        Both the AOI list and the gallery are filtered by the same settings,
        but only the list's header said so ("N of M"); in gallery mode an
        active filter left no trace.
        """
        button = getattr(self.parent, 'filterButton', None)
        style = getattr(self.parent, 'ui_style_controller', None)
        if button is None:
            return
        status = self.filter_status_text()
        try:
            if style is not None:
                style.update_toolbutton_style(button, bool(status), 'filter_active')
            base = self.tr("Filter AOIs by flag, comment, color, pixel area, temperature, density or mask")
            button.setToolTip(base + ("\n" + status if status else ''))
        except RuntimeError:
            # The button was destroyed with the viewer window.
            pass

    def refresh_aoi_display(self):
        """Refresh the AOI display with current sort/filter settings (delegated to UI component)."""
        if self.ui_component:
            self.ui_component.refresh_aoi_display()

    def _color_sort_available(self):
        """Color sort needs AOI hues, which thermal datasets do not have.

        The single-image list reads no hue on thermal images (get_aoi_hue), so
        a Color sort there would leave the list in its default order while the
        gallery reordered by the palette colours - the two views disagreed.
        """
        return not getattr(self.parent, 'is_thermal', False)

    def _initialize_sort_combo(self):
        """Initialize the sort combo box with options.

        Signals stay blocked while the items are rebuilt: clearing and refilling
        the combo moves its current item, and that must not re-apply (or reset)
        the sort that is already in effect.
        """
        if not hasattr(self.parent, 'aoiSortComboBox'):
            return

        combo = self.parent.aoiSortComboBox
        guard_combo_input(combo)

        was_blocked = combo.blockSignals(True)
        try:
            self._populate_sort_combo(combo)
        finally:
            combo.blockSignals(was_blocked)

    def _populate_sort_combo(self, combo):
        """Fill *combo* with the sort options and select the applied sort."""
        # Clear existing items
        combo.clear()

        # Define sort options with their display text, data, and icons
        sort_options = [
            (self.tr("Default"), None, qta.icon('fa6s.sort', color='#888888')),
            (self.tr("Pixel Area (Smallest First)"), 'area_asc', qta.icon('fa6s.arrow-up', color='#4CAF50')),
            (self.tr("Pixel Area (Largest First)"), 'area_desc', qta.icon('fa6s.arrow-down', color='#4CAF50')),
            (self.tr("Confidence (Highest First)"), 'confidence_desc', qta.icon('fa6s.star', color='#FFD700')),
            (self.tr("Confidence (Lowest First)"), 'confidence_asc', qta.icon('fa6s.star-half-stroke', color='#FFD700')),
            (self.tr("Temperature (Lowest First)"), 'temperature_asc', qta.icon('fa6s.temperature-low', color='#2196F3')),
            (self.tr("Temperature (Highest First)"), 'temperature_desc', qta.icon('fa6s.temperature-high', color='#F44336')),
            (self.tr("Color (Closest to Target)"), 'color', qta.icon('fa6s.palette', color='#CCCCCC')),
            (self.tr("Left to Right"), 'x', qta.icon('fa6s.arrow-right', color='#2196F3')),
            (self.tr("Top to Bottom"), 'y', qta.icon('fa6s.arrow-down', color='#2196F3')),
            (self.tr("Similar & Nearby (Groups)"), 'similarity_groups',
             qta.icon('fa6s.object-group', color='#9C27B0'))
        ]

        # Check if dataset has thermal data and AOIs have temperature values
        is_thermal = hasattr(self.parent, 'is_thermal') and self.parent.is_thermal

        # Debug logging
        # self.logger.debug(f"Sort combo initialization: is_thermal={is_thermal}")

        # Also check if any AOI actually has temperature data
        has_temperature_data = False
        temp_count = 0
        total_aois_checked = 0
        if is_thermal and hasattr(self.parent, 'images'):
            for image in self.parent.images:
                aois = image.get('areas_of_interest', [])
                for aoi in aois:
                    total_aois_checked += 1
                    if 'temperature' in aoi and aoi['temperature'] is not None:
                        has_temperature_data = True
                        temp_count += 1
                        # Debug first few
                        if temp_count <= 3:
                            # self.logger.debug(f"  Found temperature in AOI: {aoi.get('temperature')}°C at {aoi.get('center')}")
                            pass
                        # Found temperature, can break early after checking a few
                        if temp_count >= 5:
                            break
                if temp_count >= 5:
                    break

        # self.logger.debug(
        #     f"Sort combo: has_temperature_data={has_temperature_data}, "
        #     f"found {temp_count} AOIs with temperature "
        #     f"(checked {total_aois_checked} total AOIs)"
        # )

        # Add items dynamically
        for idx, (text, data, icon) in enumerate(sort_options):
            combo.addItem(icon, text, data)

            unavailable_reason = None
            if data in ['temperature_asc', 'temperature_desc'] and not has_temperature_data:
                unavailable_reason = self.tr("Temperature sorting unavailable (no thermal data)")
            elif data == 'color' and not self._color_sort_available():
                unavailable_reason = self.tr(
                    "Color sorting unavailable for thermal images - sort by Temperature instead")

            if unavailable_reason:
                item = combo.model().item(idx)
                item.setEnabled(False)
                item.setToolTip(unavailable_reason)

            # Thermal AOIs have no detection colour (only a palette entry), so
            # a colour sort would order them by the palette - and the AOI list
            # and gallery disagreed about it.
            if data == 'color' and is_thermal:
                item = combo.model().item(idx)
                item.setEnabled(False)
                item.setToolTip(self.tr("Color sorting unavailable for thermal imagery"))

        # Set current selection based on current sort method
        if self.sort_method is None:
            combo.setCurrentIndex(0)  # "Default"
        else:
            for i in range(combo.count()):
                if combo.itemData(i) == self.sort_method:
                    combo.setCurrentIndex(i)
                    break

    def on_sort_combo_changed(self, text):
        """Handle sort combo box selection change."""
        if not hasattr(self.parent, 'aoiSortComboBox'):
            return

        combo = self.parent.aoiSortComboBox
        current_data = combo.currentData()

        try:
            if current_data is None:
                # "Default" selected - no sorting
                self.set_sort_method(None)
            elif current_data == 'color':
                if not self._color_sort_available():
                    self._update_combo_selection()
                    return
                # Color-based sorting - show color picker to let user choose target color
                target_hue = self._show_color_picker_for_sort()

                if target_hue is not None:
                    # User selected a color
                    self.set_sort_method(current_data, color_hue=target_hue)
                else:
                    # User cancelled - revert to previous sort method
                    self._update_combo_selection()
            elif current_data == 'similarity_groups':
                self._start_similarity_group_sort()
            else:
                # Other sort methods (area_asc, area_desc, x, y)
                self.set_sort_method(current_data)
        finally:
            # Whatever item the handling left current (the new one, or the
            # previous one after a cancel) is what Qt's `activated` reports next.
            self._sort_activation_index = combo.currentIndex()

    def on_sort_combo_activated(self, index):
        """Re-picking Color or "Similar & Nearby" while it is applied re-opens its settings.

        currentTextChanged does not fire for the item that is already current,
        so `activated` is the only way back into the color picker or the
        grouping settings. Qt also emits `activated` after every selection
        change (and after a cancelled one, with the restored item); those
        were handled by on_sort_combo_changed and are skipped here so no
        dialog opens twice.
        """
        if not hasattr(self.parent, 'aoiSortComboBox'):
            return
        if index == self._sort_activation_index:
            self._sort_activation_index = None
            return
        self._sort_activation_index = None

        combo = self.parent.aoiSortComboBox
        data = combo.itemData(index)
        if data is None or data != self.sort_method:
            return
        if data == 'color':
            self._repick_color_sort()
        elif data == 'similarity_groups':
            self._start_similarity_group_sort()

    def _repick_color_sort(self):
        """Let the user change the target color of the Color sort already applied.

        Cancelling keeps the current target.
        """
        if not self._color_sort_available():
            return
        target_hue = self._show_color_picker_for_sort()
        if target_hue is not None:
            self.set_sort_method('color', color_hue=target_hue)

    def _start_similarity_group_sort(self):
        """Ask for the grouping settings, then group every AOI in the background.

        The sort is applied by apply_similarity_groups once the grouping
        finishes; until then (and on cancel or failure) the current sort stays.
        """
        similarity_controller = getattr(self.parent, 'similarity_controller', None)
        if similarity_controller is None:
            self._update_combo_selection()
            return

        dialog = AOISimilaritySortDialog(self.parent, getattr(self.parent, 'distance_unit', 'm'))
        if not dialog.exec():
            self._update_combo_selection()
            return

        started = similarity_controller.sort_by_similarity_groups(
            dialog.get_max_distance_m(), dialog.get_min_similarity())
        if not started:
            self._update_combo_selection()

    def apply_similarity_groups(self, result):
        """Apply a finished SimilarityGroupingResult as the current sort.

        Args:
            result: SimilarityGroupingResult from AOISimilarityGroupingService.
        """
        self.similarity_sort_ranks = dict(result.ranks)
        self.set_sort_method('similarity_groups')

    def get_similarity_rank(self, image_path, aoi):
        """Position of an AOI in the "Similar & Nearby" order.

        AOIs added since the grouping ran have no rank and sort after all
        grouped ones (stable sort keeps them in their usual order).
        """
        return self.similarity_sort_ranks.get(aoi_sort_key(image_path, aoi), float('inf'))

    def restore_sort_selection(self):
        """Point the sort combo back at the sort that is actually applied."""
        self._update_combo_selection()

    def _update_combo_selection(self):
        """Update combo box selection to match current sort method.

        Display-only: signals are blocked so syncing the combo never re-runs a
        sort (or re-opens the color picker / similarity settings).
        """
        if not hasattr(self.parent, 'aoiSortComboBox'):
            return

        # A programmatic sync is never followed by `activated`; forget any
        # pending selection so it cannot swallow the user's next re-pick.
        self._sort_activation_index = None

        combo = self.parent.aoiSortComboBox
        was_blocked = combo.blockSignals(True)
        try:
            if self.sort_method is None:
                combo.setCurrentIndex(0)  # "No Sort"
            else:
                for i in range(combo.count()):
                    if combo.itemData(i) == self.sort_method:
                        combo.setCurrentIndex(i)
                        break
        finally:
            combo.blockSignals(was_blocked)

    def _get_reference_hue_from_settings(self):
        """Extract reference hue from parent settings.

        Returns:
            int: Hue value (0-360) or None if not available
        """
        try:
            # Get selected_color from settings
            if hasattr(self.parent, 'settings'):
                options = self.parent.settings.get('options', {})
                selected_color = options.get('selected_color')

                if selected_color:
                    # selected_color could be a list/tuple [r, g, b] or a QColor
                    if isinstance(selected_color, (list, tuple)) and len(selected_color) >= 3:
                        # RGB tuple/list
                        r, g, b = selected_color[0], selected_color[1], selected_color[2]
                        # Normalize to 0-1 range
                        r_norm = r / 255.0 if r > 1 else r
                        g_norm = g / 255.0 if g > 1 else g
                        b_norm = b / 255.0 if b > 1 else b
                        # Convert to HSV and extract hue
                        h, _, _ = colorsys.rgb_to_hsv(r_norm, g_norm, b_norm)
                        return int(h * 360)
                    else:
                        # Try to treat as QColor
                        try:
                            if isinstance(selected_color, QColor):
                                h, _, _, _ = selected_color.getHsv()
                                return h
                        except Exception:
                            pass

            return None

        except Exception as e:
            self.logger.error(f"Error extracting reference hue from settings: {e}")
            return None

    def _show_color_picker_for_sort(self):
        """Show color picker dialog for user to select target color for sorting.

        Returns:
            int: Hue value (0-359), or None if the user cancelled or picked a
                color with no hue (white, grey, black)
        """
        try:
            # Try to get initial color from current sort_color_hue or settings
            initial_color = QColor(Qt.white)

            # Check if we have a current sort color hue
            if self.sort_color_hue is not None:
                # Convert hue to RGB for color dialog
                r, g, b = colorsys.hsv_to_rgb(self.sort_color_hue / 360.0, 1.0, 1.0)
                initial_color = QColor(int(r * 255), int(g * 255), int(b * 255))
            else:
                # Try to get from settings as fallback
                settings_hue = self._get_reference_hue_from_settings()
                if settings_hue is not None:
                    r, g, b = colorsys.hsv_to_rgb(settings_hue / 360.0, 1.0, 1.0)
                    initial_color = QColor(int(r * 255), int(g * 255), int(b * 255))

            # Open color dialog
            color = QColorDialog.getColor(
                initial_color,
                self.parent,
                self.tr("Select Target Color for Sorting"),
                QColorDialog.DontUseNativeDialog  # Use Qt dialog for consistency
            )

            if not color.isValid():
                # User cancelled
                return None

            # Qt hue is 0-359, or -1 for achromatic colors (white, greys,
            # black). Those have no hue to measure distance from; treating
            # them as 0 silently sorted by red.
            h = color.getHsv()[0]
            if h < 0:
                if hasattr(self.parent, 'status_controller'):
                    self.parent.status_controller.show_toast(
                        self.tr("White, grey and black have no hue to sort by - pick a color"),
                        4000,
                        color="#FFA726"
                    )
                return None
            return h

        except Exception as e:
            self.logger.error(f"Error showing color picker for sort: {e}")
            return None

    def open_filter_dialog(self):
        """Open the filter dialog."""
        # Get current filter settings
        current_filters = self.get_filter_criteria().to_filters()
        if current_filters['color_range'] is None:
            current_filters['color_range'] = 30

        images = getattr(self.parent, 'images', None) or []
        # Computed here even if gallery mode hasn't been entered yet; image
        # dimensions the results file lacks are read from the files once.
        heatmap_available = self.filter_service.ensure_heatmap(images)
        missing_dimensions = sum(
            1 for image in images
            if image.get('areas_of_interest') and self.filter_service.image_dimensions(image) is None)

        dialog = AOIFilterDialog(self.parent, current_filters, self._temperature_unit(), self._is_thermal(),
                                 heatmap_available=heatmap_available,
                                 heatmap_service=self.filter_service.heatmap_service,
                                 missing_dimensions=missing_dimensions)
        if dialog.exec():
            # User clicked Apply
            filters = dialog.get_filters()
            self.set_filters(filters)

    def _next_aoi_number(self):
        """Return the next unused run-wide AOI number.

        User-created AOIs get a number one past the current maximum so the
        identifier never collides with an existing AOI or one that was
        previously deleted.

        Returns:
            int: The number to assign to a newly created AOI.
        """
        highest = 0
        for image in getattr(self.parent, 'images', None) or []:
            for aoi in image.get('areas_of_interest', []):
                number = aoi.get('number')
                if isinstance(number, int) and number > highest:
                    highest = number
        return highest + 1

    def create_aoi_from_circle(self, center_x, center_y, radius):
        """Create a new AOI from a user-drawn circle.

        Args:
            center_x (int): X coordinate of circle center
            center_y (int): Y coordinate of circle center
            radius (int): Radius of the circle in pixels
        """
        try:
            # Get current image
            if not hasattr(self.parent, 'images') or not hasattr(self.parent, 'current_image'):
                return

            image = self.parent.images[self.parent.current_image]

            # Get pixel color at center point
            if hasattr(self.parent, 'current_image_array') and self.parent.current_image_array is not None:
                img_array = self.parent.current_image_array
            else:
                return

            # Validate coordinates
            height, width = img_array.shape[:2]
            if not (0 <= center_y < height and 0 <= center_x < width):
                self.logger.error(f"Center coordinates ({center_x}, {center_y}) out of bounds")
                return

            # Get RGB values at center
            r, g, b = img_array[center_y, center_x]

            # Convert to HSV to get hue
            r_norm, g_norm, b_norm = r / 255.0, g / 255.0, b / 255.0
            h, s, v = colorsys.rgb_to_hsv(r_norm, g_norm, b_norm)

            # Calculate area: 2/3 of the circle area
            circle_area = math.pi * radius * radius
            aoi_area = (2.0 / 3.0) * circle_area

            # Create AOI dictionary
            new_aoi = {
                'center': (center_x, center_y),
                'radius': radius,
                'area': aoi_area,
                'number': self._next_aoi_number(),
                'flagged': False,
                'user_comment': '',
                'user_created': True  # Mark as manually created
            }

            # Measure it the way analysis measures detections, so the colour
            # and temperature filters see a drawn AOI as the list shows it.
            self._measure_new_aoi(new_aoi)

            # Add to current image's areas of interest
            if 'areas_of_interest' not in image:
                image['areas_of_interest'] = []

            image['areas_of_interest'].append(new_aoi)

            # Create XML element and add to image XML
            if 'xml' in image and image['xml'] is not None:
                image_xml = image['xml']

                # Create new area_of_interest XML element
                aoi_xml = ET.SubElement(image_xml, 'area_of_interest')
                aoi_xml.set('center', str((center_x, center_y)))
                aoi_xml.set('radius', str(radius))
                aoi_xml.set('area', str(aoi_area))
                aoi_xml.set('number', str(new_aoi['number']))
                aoi_xml.set('flagged', 'False')
                aoi_xml.set('user_created', 'True')
                if new_aoi.get('temperature') is not None:
                    aoi_xml.set('temperature', str(new_aoi['temperature']))
                XmlService.write_color_info(aoi_xml, new_aoi.get('color_info'))

                # Store reference to XML element
                new_aoi['xml'] = aoi_xml

                self.parent.save_results(
                    f"adding AOI {new_aoi['number']} to {image.get('path', '')}")

            # The gallery has no tile for the new AOI until it is rebuilt.
            self._notify_gallery_aoi_list_changed(self.parent.current_image)

            # Show success message with hue information
            hue_degrees = int(h * 360)
            if hasattr(self.parent, 'status_controller'):
                if self._is_thermal():
                    message = self.tr("AOI created: Area {area} px").format(area=f"{aoi_area:.0f}")
                else:
                    message = self.tr("AOI created: Hue {hue}°, Area {area} px").format(
                        hue=hue_degrees, area=f"{aoi_area:.0f}")
                self.parent.status_controller.show_toast(message, 3000, color="#00C853")

            # Reload the image to display the new AOI
            self.parent._load_image()

        except Exception as e:
            self.logger.error(f"Error creating AOI from circle: {e}")
            self.logger.error(traceback.format_exc())

    def _notify_gallery_aoi_list_changed(self, image_index=None):
        """Tell the gallery that an AOI was added to or removed from an image.

        Args:
            image_index: The image whose AOI list changed, so the gallery can
                drop only that image's cached entries; None for any.
        """
        gallery_controller = getattr(self.parent, 'gallery_controller', None)
        if gallery_controller is None:
            return
        try:
            gallery_controller.on_aoi_list_changed(image_index)
        except Exception as e:
            self.logger.error(f"Error rebuilding the gallery after an AOI list change: {e}")

    def enter_creation_mode(self):
        """Enter AOI creation mode - user can click and drag to draw a circle."""
        if not hasattr(self.parent, 'main_image') or self.parent.main_image is None:
            return

        self.parent.aoi_creation_mode = True
        self.parent.main_image.viewport().setCursor(Qt.CrossCursor)

        # Show instruction toast
        if hasattr(self.parent, 'status_controller'):
            self.parent.status_controller.show_toast(
                self.tr("AOI Creation Mode: Click and drag to draw circle"),
                3000,
                color="#FFA500"
            )

    def exit_creation_mode(self):
        """Exit AOI creation mode and clean up."""
        self.parent.aoi_creation_mode = False
        self.parent.aoi_creation_start = None
        self.parent.aoi_creation_current = None

        # Remove preview circle if it exists
        if self.parent.aoi_creation_preview_item is not None:
            if hasattr(self.parent, 'main_image') and self.parent.main_image is not None:
                self.parent.main_image.scene.removeItem(self.parent.aoi_creation_preview_item)
            self.parent.aoi_creation_preview_item = None

        # Restore normal cursor
        if hasattr(self.parent, 'main_image') and self.parent.main_image is not None:
            self.parent.main_image.viewport().setCursor(Qt.ArrowCursor)

    def delete_aoi(self, aoi_index):
        """Delete an AOI from the current image. Only allows deletion of user-created AOIs.

        Args:
            aoi_index (int): Index of the AOI to delete
        """
        try:
            if aoi_index is None or aoi_index < 0:
                return

            # Get current image
            if not hasattr(self.parent, 'images') or not hasattr(self.parent, 'current_image'):
                return

            image = self.parent.images[self.parent.current_image]

            # Check if AOI exists
            if 'areas_of_interest' not in image or aoi_index >= len(image['areas_of_interest']):
                return

            aoi = image['areas_of_interest'][aoi_index]

            # Only allow deletion of user-created AOIs. The flag is the whole
            # test (XmlService sets it for every AOI it reads, old files
            # included). A missing 'detected_pixels' list says nothing: it is
            # not persisted for detections over 100 pixels, which made every
            # larger algorithm AOI deletable after a reload.
            is_user_created = bool(aoi.get('user_created', False))

            if not is_user_created:
                QMessageBox.warning(
                    self.parent,
                    self.tr("Cannot Delete AOI"),
                    self.tr(
                        "Only manually created AOIs can be deleted. "
                        "Algorithm-detected AOIs cannot be deleted."
                    )
                )
                return

            # Show confirmation dialog
            reply = QMessageBox.question(
                self.parent,
                self.tr("Delete AOI"),
                self.tr(
                    "Are you sure you want to delete this AOI? This action cannot be undone."
                ),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )

            if reply != QMessageBox.Yes:
                return

            # Remove from XML if it exists
            aoi = image['areas_of_interest'][aoi_index]

            # Its duplicates have nothing left to point at: release them
            released = AOIDuplicateService.release_duplicates_of(self.parent.images, aoi.get('number'))
            for ref in released.touched:
                self._sync_review_state_to_xml(self._get_aoi_safe(*ref))

            if 'xml' in aoi and aoi['xml'] is not None:
                xml_element = aoi['xml']
                image_xml = image.get('xml')
                if image_xml is not None:
                    image_xml.remove(xml_element)

            # Keep flagged_aois in step with the list after the pop below: drop the
            # deleted index, then shift every later flagged index down by one. The
            # shift must happen whether or not the deleted AOI was itself flagged,
            # or a flagged AOI after it loses its flag in the sidebar and exports.
            img_idx = self.parent.current_image
            if img_idx in self.flagged_aois:
                flagged_set = self.flagged_aois[img_idx]
                flagged_set.discard(aoi_index)
                new_flagged_set = set()
                for idx in flagged_set:
                    if idx > aoi_index:
                        new_flagged_set.add(idx - 1)
                    else:
                        new_flagged_set.add(idx)
                self.flagged_aois[img_idx] = new_flagged_set

            # Remove the AOI from the list
            image['areas_of_interest'].pop(aoi_index)

            # Clear selection if the deleted AOI was selected
            if self.selected_aoi_index == aoi_index:
                self.selected_aoi_index = -1
            elif self.selected_aoi_index > aoi_index:
                # Decrement selection index if it was after the deleted AOI
                self.selected_aoi_index -= 1

            self.parent.save_results(
                f"deleting AOI {aoi.get('number', aoi_index)} from {image.get('path', '')}")

            # Every later AOI on this image just moved up one index; the
            # gallery addresses its tiles by that index.
            self._notify_gallery_aoi_list_changed(img_idx)

            # Show success message
            if hasattr(self.parent, 'status_controller'):
                self.parent.status_controller.show_toast(
                    self.tr("AOI deleted"),
                    2000,
                    color="#FFA726"
                )

            # Reload the image to update the display
            self.parent._load_image()

        except Exception as e:
            self.logger.error(f"Error deleting AOI: {e}")
            self.logger.error(traceback.format_exc())
