"""
AOIGalleryModel - Qt Model for efficient virtual scrolling of AOI thumbnails.

This model provides a flattened view of all AOIs from all images, supporting
lazy loading and efficient rendering of large datasets.
"""

from collections import OrderedDict
from PySide6.QtCore import QAbstractListModel, Qt, QModelIndex, QSize, QThread, Signal, Slot, QTimer
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QPixmap, QIcon, QImage, QColor
import numpy as np
import qimage2ndarray
from pathlib import Path
from typing import Dict, Tuple, Optional
from core.services.LoggerService import LoggerService
from core.services.image.AOIService import AOIService
from core.services.cache.ColorCacheService import ColorCacheService
from core.services.cache.TemperatureCacheService import TemperatureCacheService
from .ThumbnailLoader import ThumbnailLoader


class AOIGalleryModel(QAbstractListModel):
    """
    Model for displaying AOIs from all images in a gallery view.

    Supports virtual scrolling, lazy thumbnail loading, and efficient rendering
    of large datasets (1000+ AOIs).
    """

    # Signals for color calculation progress
    color_calc_progress = Signal(int, int)  # (current, total)
    color_calc_message = Signal(str)  # status message
    color_calc_complete = Signal()  # calculation complete

    # Upper bound on thumbnails held in memory. A 180x180 pixmap is about
    # 130 KB, so this caps the cache near 250 MB however many AOIs a run has.
    # Evicted thumbnails are reloaded from the dataset's disk cache on demand.
    MAX_MEMORY_THUMBNAILS = 2000

    def __init__(self, parent=None):
        super().__init__(parent)
        self.logger = LoggerService()

        # Data storage: list of (image_index, aoi_index, aoi_data) tuples
        self.aoi_items = []

        # Reference to parent viewer for accessing images
        self.viewer = None

        # Fast in-memory cache: {(image_idx, aoi_idx): QIcon}, least recently
        # used first, bounded by MAX_MEMORY_THUMBNAILS.
        self.thumbnail_cache: "OrderedDict[Tuple[int, int], QIcon]" = OrderedDict()

        # Thumbnail size
        self.thumbnail_size = QSize(180, 180)

        # Placeholder icon (gray square)
        self.placeholder_icon = self._create_placeholder_icon()

        # Background thumbnail loader
        self.thumbnail_loader = ThumbnailLoader(self)
        self.thumbnail_loader.thumbnail_ready.connect(self._on_thumbnail_ready)
        self.thumbnail_loader.batch_complete.connect(self._on_batch_complete)

        # Index mapping for fast lookups
        self.row_to_aoi: Dict[int, Tuple[int, int]] = {}  # row -> (image_idx, aoi_idx)
        self.aoi_to_row: Dict[Tuple[int, int], int] = {}  # (image_idx, aoi_idx) -> row

        # Pre-computed color info cache: {(image_idx, aoi_idx): color_info_dict}
        self._color_info_cache: Dict[Tuple[int, int], Optional[dict]] = {}

        # Colours calculated here for AOIs whose result file carries none
        # (legacy files, user-drawn AOIs): {id(aoi): (aoi, color_info)}.
        # Keyed by the AOI itself, not its position, so the work survives
        # AOIs being added or removed. Holding the AOI keeps its id unique.
        self._calculated_colors: Dict[int, Tuple[dict, Optional[dict]]] = {}

        # Color cache service for per-dataset cached colors
        self.color_cache_service: Optional[ColorCacheService] = None

        # Temperature info cache: {(image_idx, aoi_idx): temperature_celsius}
        self._temperature_info_cache: Dict[Tuple[int, int], Optional[float]] = {}

        # Temperature cache service for per-dataset cached temperatures
        self.temperature_cache_service: Optional[TemperatureCacheService] = None

        self.dataset_dir: Optional[Path] = None

        # Cancellation flag for color calculation
        self._cancel_color_calc = False

        # Batch queuing timer for thumbnails (to avoid blocking UI)
        self._batch_queue_timer = QTimer()
        self._batch_queue_timer.setSingleShot(False)
        self._batch_queue_timer.timeout.connect(self._process_batch_queue)
        self._batch_queue_items = []  # List of (start_row, end_row, high_priority) tuples to queue
        self._batch_queue_index = 0  # Current position in batch queue
        self._batch_size = 50  # Queue 50 thumbnails per batch

    def set_viewer(self, viewer):
        """Set reference to the parent viewer."""
        self.viewer = viewer

    def set_dataset_directory(self, xml_path: str):
        """
        Set the dataset directory for accessing per-dataset caches.

        Args:
            xml_path: Path to the XML file (used to determine dataset directory)
        """
        try:
            self.dataset_dir = Path(xml_path).parent
            thumbnail_cache_dir = self.dataset_dir / '.thumbnails'

            # Color and temperature cache data is stored in XML, not JSON files
            # Cache services are not needed in viewer - data comes from XML
            self.color_cache_service = None
            self.temperature_cache_service = None

            # Update thumbnail loader with dataset cache directory
            if thumbnail_cache_dir.exists():
                self.thumbnail_loader.set_dataset_cache_dir(str(thumbnail_cache_dir))
                # self.logger.info(f"Using per-dataset thumbnail cache from {thumbnail_cache_dir}")
            else:
                # self.logger.debug(f"No thumbnail cache found at {thumbnail_cache_dir}, will use global cache")
                pass

        except Exception as e:
            self.logger.error(f"Error setting dataset directory: {e}")
            self.color_cache_service = None

    def _create_placeholder_icon(self):
        """Create a placeholder icon for thumbnails that haven't loaded yet."""
        pixmap = QPixmap(self.thumbnail_size)
        pixmap.fill(QColor(60, 60, 60))
        return QIcon(pixmap)

    @Slot(int, int, QIcon)
    def _on_thumbnail_ready(self, image_idx: int, aoi_idx: int, icon: QIcon):
        """Handle thumbnail ready signal from background loader."""
        # Add to cache, dropping the least recently used thumbnails beyond
        # the memory bound.
        cache_key = (image_idx, aoi_idx)
        self.thumbnail_cache[cache_key] = icon
        self.thumbnail_cache.move_to_end(cache_key)
        while len(self.thumbnail_cache) > self.MAX_MEMORY_THUMBNAILS:
            self.thumbnail_cache.popitem(last=False)

        # Find row and emit dataChanged
        if cache_key in self.aoi_to_row:
            row = self.aoi_to_row[cache_key]
            index = self.index(row, 0)
            self.dataChanged.emit(index, index, [Qt.DecorationRole])

    @Slot(int)
    def _on_batch_complete(self, count: int):
        """Handle batch complete signal."""
        # self.logger.debug(f"Loaded {count} thumbnails")

    def set_aoi_items(self, items, skip_color_calc=False, preserve_color_cache=False):
        """
        Set the AOI items to display.

        Args:
            items: List of (image_index, aoi_index, aoi_data) tuples
            skip_color_calc: If True, skip automatic color calculation (for manual threading)
            preserve_color_cache: If True, every (image_index, aoi_index) still
                names the same AOI as before (the same data re-sorted or
                re-filtered), so the position-keyed caches stay valid. If
                False, AOIs may have moved and those caches are discarded.
        """
        self.beginResetModel()

        # Clear old data
        self.aoi_items = items

        if not preserve_color_cache:
            # Positions may now name different AOIs: drop everything keyed by
            # position, and abandon loads already running for the old layout.
            self.thumbnail_cache.clear()
            self.thumbnail_loader.clear_queue()
            self._color_info_cache.clear()
            self._temperature_info_cache.clear()
        # Otherwise thumbnails are kept, including those of AOIs a filter
        # currently hides, so clearing the filter does not load them again.
        # Memory stays bounded by MAX_MEMORY_THUMBNAILS.

        # Rebuild index mappings for O(1) lookups
        self.row_to_aoi.clear()
        self.aoi_to_row.clear()

        for row, (img_idx, aoi_idx, aoi_data) in enumerate(items):
            key = (img_idx, aoi_idx)
            self.row_to_aoi[row] = key
            self.aoi_to_row[key] = row

        self.endResetModel()

        # Pre-calculate color information for all AOIs (if not skipped)
        if not skip_color_calc:
            self._precalculate_color_info()

        # Pre-load temperature information for all AOIs (from cache)
        self._precalculate_temperature_info()

        # Start loading visible thumbnails
        # Do this after endResetModel so the view can request data and trigger data() calls
        # which will also queue thumbnails via _get_thumbnail_icon()
        self._queue_visible_thumbnails()

    def rowCount(self, parent=QModelIndex()):
        """Return the number of AOIs."""
        if parent.isValid():
            return 0
        return len(self.aoi_items)

    def data(self, index, role=Qt.DisplayRole):
        """
        Return data for the given index and role.

        Args:
            index: QModelIndex of the item
            role: Qt.ItemDataRole

        Returns:
            Data for the requested role
        """
        if not index.isValid() or index.row() >= len(self.aoi_items):
            return None

        image_idx, aoi_idx, aoi_data = self.aoi_items[index.row()]

        if role == Qt.DecorationRole:
            # Return thumbnail icon
            return self._get_thumbnail_icon(image_idx, aoi_idx, aoi_data)

        elif role == Qt.DisplayRole:
            # Return display text (shown below thumbnail)
            return self._get_display_text(image_idx, aoi_idx, aoi_data)

        elif role == Qt.ToolTipRole:
            # Return tooltip with detailed info
            return self._get_tooltip_text(image_idx, aoi_idx, aoi_data)

        elif role == Qt.UserRole:
            # Return raw data for custom rendering with color info
            color_info = self._get_color_info(image_idx, aoi_idx)
            return {
                'image_idx': image_idx,
                'aoi_idx': aoi_idx,
                'aoi_data': aoi_data,
                'color_info': color_info
            }

        return None

    def _get_thumbnail_icon(self, image_idx, aoi_idx, aoi_data):
        """
        Get thumbnail icon for an AOI using multi-level caching.

        Args:
            image_idx: Index of the parent image
            aoi_idx: Index of the AOI within the image
            aoi_data: AOI dictionary

        Returns:
            QIcon - cached thumbnail or placeholder
        """
        cache_key = (image_idx, aoi_idx)

        # Check in-memory cache first (fastest)
        if cache_key in self.thumbnail_cache:
            self.thumbnail_cache.move_to_end(cache_key)
            return self.thumbnail_cache[cache_key]

        # Queue for background loading if needed
        # This ensures thumbnails are queued even if _load_visible_thumbnails() hasn't been called yet
        if self.viewer and image_idx < len(self.viewer.images):
            image = self.viewer.images[image_idx]
            # Use path for loading the actual image
            image_path = image.get('path', '')
            # Use xml_path for legacy cache lookups (original path before relocation)
            xml_path = image.get('xml_path', '')

            if image_path:
                # Check if this thumbnail is already queued to avoid duplicate requests
                # The thumbnail loader tracks its own queue, so we can always queue it
                # Queue for background loading (non-blocking)
                self.thumbnail_loader.queue_thumbnail(
                    image_idx, aoi_idx, image_path, aoi_data,
                    xml_path=xml_path,
                    high_priority=False  # Will be set to high priority if visible
                )

        # Return placeholder while loading
        return self.placeholder_icon

    def _queue_visible_thumbnails(self):
        """Queue visible thumbnails for priority loading (asynchronously to avoid blocking UI)."""
        # Don't queue all items at once - this blocks the UI with large datasets
        # Instead, only queue visible items initially, and let the UI component
        # trigger loading of visible thumbnails when the view is ready
        # The UI component will call _load_visible_thumbnails() which queues visible items
        # For now, do nothing - let the UI component handle it
        pass

    def queue_thumbnails_for_range(self, start_row: int, end_row: int, high_priority: bool = False):
        """
        Queue thumbnails for a range of rows (batched to avoid blocking UI).

        Args:
            start_row: Start row index
            end_row: End row index (inclusive)
            high_priority: Whether these are high priority (visible)
        """
        if not self.viewer:
            return

        # Clamp to valid range
        start_row = max(0, start_row)
        end_row = min(end_row, len(self.aoi_items) - 1)

        if start_row > end_row or len(self.aoi_items) == 0:
            return

        # For high priority (visible) items, queue immediately in small batches
        # For low priority (off-screen) items, use batched async queuing
        if high_priority:
            # Queue visible items immediately but in small batches to avoid blocking
            self._queue_range_batched(start_row, end_row, high_priority=True, batch_size=20)
        else:
            # Queue off-screen items asynchronously using timer
            self._queue_range_batched(start_row, end_row, high_priority=False, batch_size=50)

    def _queue_range_batched(self, start_row: int, end_row: int, high_priority: bool, batch_size: int):
        """
        Queue thumbnails for a range in batches to avoid blocking the UI.

        Args:
            start_row: Start row index
            end_row: End row index (inclusive)
            high_priority: Whether these are high priority
            batch_size: Number of items to queue per batch
        """
        # Process in batches to avoid blocking UI
        current_row = start_row

        # Process first batch immediately (for high priority visible items)
        batch_end = min(current_row + batch_size - 1, end_row)
        self._process_thumbnail_queue_batch(current_row, batch_end, high_priority)
        current_row = batch_end + 1

        # If there are more items, queue them asynchronously
        if current_row <= end_row:
            # Add remaining items to batch queue
            self._batch_queue_items.append((current_row, end_row, high_priority))

            # Start timer if not already running
            if not self._batch_queue_timer.isActive():
                self._batch_queue_timer.start(10)  # Process every 10ms

    def _process_batch_queue(self):
        """Process the next batch of thumbnail queue items."""
        if not self._batch_queue_items:
            self._batch_queue_timer.stop()
            return

        # Process one batch from the queue
        start_row, end_row, high_priority = self._batch_queue_items[0]
        batch_size = 20 if high_priority else 50

        # Process a batch
        batch_end = min(start_row + batch_size - 1, end_row)
        self._process_thumbnail_queue_batch(start_row, batch_end, high_priority)

        # Update or remove the queue item
        if batch_end >= end_row:
            # This range is complete, remove it
            self._batch_queue_items.pop(0)
        else:
            # Update start_row for next batch
            self._batch_queue_items[0] = (batch_end + 1, end_row, high_priority)

        # Allow UI to process events between batches
        QApplication.processEvents()

    def _process_thumbnail_queue_batch(self, start_row: int, end_row: int, high_priority: bool):
        """
        Process a single batch of thumbnail queueing.

        Args:
            start_row: Start row index
            end_row: End row index (inclusive)
            high_priority: Whether these are high priority
        """
        for row in range(start_row, min(end_row + 1, len(self.aoi_items))):
            if row < 0 or row >= len(self.aoi_items):
                continue

            image_idx, aoi_idx, aoi_data = self.aoi_items[row]
            cache_key = (image_idx, aoi_idx)

            # Skip if already cached
            if cache_key in self.thumbnail_cache:
                continue

            # Get image path
            if image_idx < len(self.viewer.images):
                image = self.viewer.images[image_idx]
                # Use path for loading the actual image
                image_path = image.get('path', '')
                # Use xml_path for legacy cache lookups (original path before relocation)
                xml_path = image.get('xml_path', '')

                if image_path:
                    self.thumbnail_loader.queue_thumbnail(
                        image_idx, aoi_idx, image_path, aoi_data,
                        xml_path=xml_path,
                        high_priority=high_priority
                    )

    def _get_display_text(self, image_idx, aoi_idx, aoi_data):
        """Get display text for an AOI item."""
        try:
            number = aoi_data.get('number')
            aoi_label = f"AOI #{number}" if number is not None else f"AOI {aoi_idx}"

            if not self.viewer or image_idx >= len(self.viewer.images):
                return aoi_label

            image = self.viewer.images[image_idx]
            image_name = image.get('name', f'Image {image_idx}')

            # Get confidence if available. Confidence is stored as a
            # percentage (0-100), the same scale the tooltip prints.
            confidence = aoi_data.get('confidence')
            if confidence is not None:
                return f"{image_name}\n{aoi_label} - {confidence:.1f}%"
            else:
                return f"{image_name}\n{aoi_label}"

        except Exception:
            number = aoi_data.get('number') if isinstance(aoi_data, dict) else None
            return f"AOI #{number}" if number is not None else f"AOI {aoi_idx}"

    def _get_tooltip_text(self, image_idx, aoi_idx, aoi_data):
        """Get tooltip text with detailed AOI information."""
        try:
            if not self.viewer or image_idx >= len(self.viewer.images):
                return ""

            image = self.viewer.images[image_idx]
            image_name = image.get('name', f'Image {image_idx}')

            number = aoi_data.get('number')
            if number is not None:
                aoi_line = self.tr("AOI #{number}").format(number=number)
            else:
                aoi_line = self.tr("AOI Index: {index}").format(index=aoi_idx)
            lines = [self.tr("Image: {name}").format(name=image_name), aoi_line]

            # Add AOI details
            center = aoi_data.get('center')
            if center:
                lines.append(self.tr("Center: ({x}, {y})").format(x=f"{center[0]:.0f}", y=f"{center[1]:.0f}"))

            area = aoi_data.get('area')
            if area:
                lines.append(self.tr("Area: {area} px²").format(area=f"{area:.0f}"))

            # Add color information (hue degrees and hex color)
            color_info = self._get_color_info(image_idx, aoi_idx)
            if color_info:
                hue_degrees = color_info.get('hue_degrees')
                hex_color = color_info.get('hex')
                if hue_degrees is not None and hex_color:
                    # Whole degrees, as the single-image AOI list shows it
                    # (the value reloads from XML as a float).
                    lines.append(self.tr("Hue: {hue}° ({hex})").format(
                        hue=int(round(float(hue_degrees))), hex=hex_color))

            # Add temperature information (for thermal datasets)
            temp_info = self._get_temperature_info(image_idx, aoi_idx)
            if temp_info is not None:
                # Get temperature unit from viewer settings
                temp_unit = 'C'
                if self.viewer and hasattr(self.viewer, 'temperature_unit'):
                    temp_unit = self.viewer.temperature_unit

                # Convert temperature if needed
                if temp_unit == 'F':
                    temp_display = (temp_info * 1.8) + 32.0
                    lines.append(self.tr("Temperature: {value}°F").format(value=f"{temp_display:.1f}"))
                else:
                    lines.append(self.tr("Temperature: {value}°C").format(value=f"{temp_info:.1f}"))

            confidence = aoi_data.get('confidence')
            if confidence is not None:
                lines.append(self.tr("Confidence: {value}%").format(value=f"{confidence:.1f}"))

            flagged = aoi_data.get('flagged', False)
            if flagged:
                lines.append(self.tr("🚩 Flagged"))

            comment = aoi_data.get('user_comment', '').strip()
            if comment:
                lines.append(self.tr("Comment: {comment}").format(comment=comment))

            return '\n'.join(lines)

        except Exception:
            return ""

    def clear_cache(self):
        """Clear the thumbnail cache to free memory."""
        self.thumbnail_cache.clear()
        self.thumbnail_loader.clear_queue()
        self._color_info_cache.clear()
        self._calculated_colors.clear()

    def cleanup(self):
        """Cleanup resources when model is destroyed."""
        # Stop batch queue timer
        if hasattr(self, '_batch_queue_timer'):
            self._batch_queue_timer.stop()
            self._batch_queue_items.clear()

        if hasattr(self, 'thumbnail_loader'):
            self.thumbnail_loader.shutdown()

    def get_aoi_info(self, index):
        """
        Get AOI information for the given model index.

        Args:
            index: QModelIndex

        Returns:
            Tuple of (image_idx, aoi_idx, aoi_data) or None
        """
        if not index.isValid() or index.row() >= len(self.aoi_items):
            return None
        return self.aoi_items[index.row()]

    def prefetch_current_image_thumbnails(self):
        """
        Prioritize loading thumbnails for the current image.
        This is called after an image loads to quickly populate its thumbnails.
        """
        if not self.viewer:
            return

        try:
            current_idx = self.viewer.current_image

            # Find all AOIs from current image and queue them
            rows_to_queue = []
            for row in range(len(self.aoi_items)):
                image_idx, aoi_idx, aoi_data = self.aoi_items[row]

                # Only queue for current image
                if image_idx == current_idx:
                    rows_to_queue.append(row)

            # Queue with high priority
            if rows_to_queue:
                start_row = min(rows_to_queue)
                end_row = max(rows_to_queue)
                self.queue_thumbnails_for_range(start_row, end_row, high_priority=True)

        except Exception as e:
            self.logger.error(f"Error prefetching thumbnails: {e}")

    def _precalculate_color_info(self):
        """
        Pre-calculate color information for all AOIs to avoid expensive calculations during scrolling.

        Uses the colour stored with each AOI when there is one and calculates
        the rest. Emits progress signals for UI updates, and always emits
        ``color_calc_complete`` unless the calculation was cancelled, because
        the gallery's loading overlay is taken down by that signal.
        """
        if not self.viewer or not self.aoi_items:
            # Nothing to calculate is still a completed calculation.
            self.color_calc_complete.emit()
            return

        total_aois = len(self.aoi_items)
        # self.logger.info(f"Loading color info for {total_aois} AOIs...")
        self.color_calc_message.emit(
            self.tr("Loading color information for {count} AOIs...").format(count=total_aois)
        )

        # One decoded image at a time. AOIService decodes the full image, so
        # keeping a service per image held every image of a legacy result set
        # in memory for the life of the viewer. Items arrive grouped by image,
        # so holding only the current image's service costs no extra decodes.
        service_image_idx = None
        aoi_service = None

        try:
            cached_count = 0
            calculated_count = 0
            self._cancel_color_calc = False

            for idx, (img_idx, aoi_idx, aoi_data) in enumerate(self.aoi_items):
                # Check for cancellation
                if self._cancel_color_calc:
                    # self.logger.info("Color calculation cancelled")
                    self.color_calc_message.emit(self.tr("Calculation cancelled"))
                    return

                cache_key = (img_idx, aoi_idx)
                current_progress = idx + 1

                # Emit progress every 10 items or on last item
                if current_progress % 10 == 0 or current_progress == total_aois:
                    self.color_calc_progress.emit(current_progress, total_aois)
                    self.color_calc_message.emit(
                        self.tr("Processing AOI {current}/{total} (Cached: {cached}, Calculated: {calculated})").format(
                            current=current_progress, total=total_aois,
                            cached=cached_count, calculated=calculated_count
                        )
                    )
                    # Process events to keep UI responsive
                    QApplication.processEvents()

                # Get color info from XML (color_info is in AOI dict)
                if 'color_info' in aoi_data and aoi_data['color_info']:
                    self._color_info_cache[cache_key] = aoi_data['color_info']
                    cached_count += 1
                    continue

                # Calculated on an earlier pass for this same AOI
                remembered = self._calculated_colors.get(id(aoi_data))
                if remembered is not None and remembered[0] is aoi_data:
                    self._color_info_cache[cache_key] = remembered[1]
                    cached_count += 1
                    continue

                # Not known yet, calculate it
                color_info = None
                if img_idx < len(self.viewer.images):
                    if service_image_idx != img_idx:
                        aoi_service = None  # release the previous image first
                        aoi_service = AOIService(self.viewer.images[img_idx])
                        service_image_idx = img_idx
                    color_result = aoi_service.get_aoi_representative_color(aoi_data)
                    if color_result:
                        color_info = {
                            'rgb': color_result['rgb'],
                            'hex': color_result['hex'],
                            'hue_degrees': color_result['hue_degrees']
                        }
                        calculated_count += 1

                # Note: calculated colors live in memory only. For persistence,
                # use the backfill cache service to save them to XML.
                self._color_info_cache[cache_key] = color_info
                self._calculated_colors[id(aoi_data)] = (aoi_data, color_info)

            if cached_count > 0:
                completion_msg = self.tr("Loaded {cached} colors from cache, calculated {calculated}").format(
                    cached=cached_count, calculated=calculated_count
                )
            else:
                completion_msg = self.tr("Calculated {calculated} colors (no cache available)").format(
                    calculated=calculated_count
                )
            # self.logger.info(completion_msg)
            self.color_calc_message.emit(completion_msg)

            # Force a refresh of all items to show the color swatches
            if self.aoi_items:
                self.dataChanged.emit(
                    self.index(0, 0),
                    self.index(len(self.aoi_items) - 1, 0),
                    [Qt.UserRole]  # UserRole contains color_info
                )

            self.color_calc_complete.emit()

        except Exception as e:
            self.logger.error(f"Error loading color info for the gallery: {e}")
            self.color_calc_message.emit(
                self.tr("Error loading color info: {error}").format(error=e)
            )
            self.color_calc_complete.emit()

    def cancel_color_calculation(self):
        """Cancel the ongoing color calculation."""
        self._cancel_color_calc = True

    def _precalculate_temperature_info(self):
        """
        Pre-load temperature information for all AOIs from cache.

        Temperature values are already calculated during analysis and stored in the cache.
        This method loads them into memory for fast tooltip access.
        """
        if not self.viewer or not self.aoi_items:
            return

        # total_aois = len(self.aoi_items)
        loaded_count = 0

        # self.logger.info(f"Loading temperature info for {total_aois} AOIs...")

        try:
            for img_idx, aoi_idx, aoi_data in self.aoi_items:
                cache_key = (img_idx, aoi_idx)

                # Get temperature from XML (temperature is in AOI dict)
                if 'temperature' in aoi_data and aoi_data['temperature'] is not None:
                    self._temperature_info_cache[cache_key] = aoi_data['temperature']
                    loaded_count += 1
                else:
                    self._temperature_info_cache[cache_key] = None

            if loaded_count > 0:
                # self.logger.info(f"Loaded {loaded_count} temperatures from cache")
                pass

        except Exception as e:
            self.logger.error(f"Error loading temperature info: {e}")

    def _get_color_info(self, image_idx, aoi_idx):
        """
        Get color information for an AOI from cache.

        Args:
            image_idx: Index of the image containing the AOI
            aoi_idx: Index of the AOI within the image

        Returns:
            dict with 'rgb', 'hex', and 'hue_degrees' keys, or None
        """
        # Return cached color info (already pre-calculated)
        cache_key = (image_idx, aoi_idx)
        return self._color_info_cache.get(cache_key)

    def _get_temperature_info(self, image_idx, aoi_idx):
        """
        Get temperature information for an AOI from cache.

        Args:
            image_idx: Index of the image containing the AOI
            aoi_idx: Index of the AOI within the image

        Returns:
            float: Temperature in Celsius, or None if not available
        """
        # Return cached temperature info (already pre-calculated)
        cache_key = (image_idx, aoi_idx)
        return self._temperature_info_cache.get(cache_key)
