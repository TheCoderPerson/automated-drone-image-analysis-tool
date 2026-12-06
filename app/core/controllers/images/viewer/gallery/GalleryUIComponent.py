"""
GalleryUIComponent - Handles UI display for the AOI gallery view.

This component manages the QListView with grid layout, custom delegates,
and visual rendering of AOIs from all loaded images.
"""

from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                               QListView, QPushButton, QFrame,
                               QAbstractItemView, QStyledItemDelegate, QStyle,
                               QStyleOptionViewItem, QApplication)
from PySide6.QtCore import Qt, QSize, QRect, QTimer, Signal, QModelIndex, QEvent, QObject, QPoint
from PySide6.QtGui import QPainter, QColor, QPen, QFont, QFontMetrics, QPixmap, QIcon, QKeyEvent
from shiboken6 import isValid as _qt_is_valid
import qtawesome as qta

from core.services.LoggerService import LoggerService
from helpers.TranslationMixin import TranslationMixin


class AOIGalleryDelegate(QStyledItemDelegate):
    """Custom delegate for rendering AOI gallery items with overlays."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.thumbnail_size = QSize(180, 180)
        self.item_spacing = 10
        # Cache the size hint for consistency and performance
        # Only thumbnail + spacing, no text overlay needed
        self._cached_size_hint = QSize(190, 190)
        self.gallery_controller = None  # Will be set by GalleryUIComponent

        # Create flag icons (same as single-image mode)
        self.flag_icon_active = qta.icon('fa6s.flag', color='#FF7043').pixmap(16, 16)
        self.flag_icon_inactive = qta.icon('fa6s.flag', color='#808080').pixmap(16, 16)

        # Create location icon
        self.location_icon = qta.icon('fa6s.location-dot', color='#4CAF50').pixmap(16, 16)

        # Create comment icons — gold when an AOI has a comment, gray otherwise,
        # matching the single-image view's color convention.
        self.comment_icon_active = qta.icon('fa6s.comment', color='#FFD700').pixmap(16, 16)
        self.comment_icon_inactive = qta.icon('fa6s.comment', color='#808080').pixmap(16, 16)

    def sizeHint(self, option, index):
        """Return the size hint for each item."""
        # Return cached size hint for consistency and performance
        return self._cached_size_hint

    def paint(self, painter, option, index):
        """Custom paint for AOI gallery items."""
        painter.save()

        try:
            # Get data from model
            icon = index.data(Qt.DecorationRole)
            user_data = index.data(Qt.UserRole)

            if not user_data:
                painter.restore()
                return

            aoi_data = user_data.get('aoi_data', {})

            # Calculate layout rectangles
            thumbnail_rect = QRect(
                option.rect.left() + self.item_spacing // 2,
                option.rect.top() + self.item_spacing // 2,
                self.thumbnail_size.width(),
                self.thumbnail_size.height()
            )

            # Draw selection highlight if selected
            if option.state & QStyle.State_Selected:
                painter.fillRect(option.rect, QColor(100, 150, 255, 50))
                painter.setPen(QPen(QColor(100, 150, 255), 2))
                painter.drawRect(option.rect.adjusted(1, 1, -1, -1))

            # Draw thumbnail background
            painter.fillRect(thumbnail_rect, QColor(40, 40, 40))

            # Draw thumbnail image
            if icon and not icon.isNull():
                pixmap = icon.pixmap(self.thumbnail_size)
                # Center the pixmap in the thumbnail rect
                scaled_size = pixmap.size().scaled(self.thumbnail_size, Qt.KeepAspectRatio)
                x_offset = (self.thumbnail_size.width() - scaled_size.width()) // 2
                y_offset = (self.thumbnail_size.height() - scaled_size.height()) // 2
                target_rect = QRect(
                    thumbnail_rect.left() + x_offset,
                    thumbnail_rect.top() + y_offset,
                    scaled_size.width(),
                    scaled_size.height()
                )
                painter.drawPixmap(target_rect, pixmap)

            # Draw thumbnail border
            painter.setPen(QPen(QColor(100, 100, 100), 1))
            painter.drawRect(thumbnail_rect)

            # Draw the run-wide AOI number badge in the top-left corner.
            number = aoi_data.get('number')
            if number is not None:
                self._draw_number_badge(painter, thumbnail_rect, number)

            # Draw bottom-right icon cluster: flag | comment | location.
            # Positions are reflowed from the original flag/location pair so
            # the new comment icon can slot between them without overlap.
            icon_y = thumbnail_rect.bottom() - 20

            flagged = aoi_data.get('flagged', False)
            flag_icon = self.flag_icon_active if flagged else self.flag_icon_inactive
            painter.drawPixmap(thumbnail_rect.right() - 60, icon_y, flag_icon)

            has_comment = bool(aoi_data.get('user_comment', '').strip())
            comment_icon = self.comment_icon_active if has_comment else self.comment_icon_inactive
            painter.drawPixmap(thumbnail_rect.right() - 40, icon_y, comment_icon)

            painter.drawPixmap(thumbnail_rect.right() - 20, icon_y, self.location_icon)

            # Draw color swatch indicator (bottom-left corner of thumbnail)
            color_info = user_data.get('color_info')
            if color_info:
                color_rgb = color_info.get('rgb')
                if color_rgb:
                    # 12x12 pixel swatch in bottom-left corner
                    swatch_size = 12
                    swatch_rect = QRect(
                        thumbnail_rect.left() + 5,
                        thumbnail_rect.bottom() - swatch_size - 5,
                        swatch_size,
                        swatch_size
                    )
                    # Draw fully opaque color swatch
                    painter.fillRect(swatch_rect, QColor(color_rgb[0], color_rgb[1], color_rgb[2]))
                    # Draw white border (1px)
                    painter.setPen(QPen(QColor(255, 255, 255), 1))
                    painter.drawRect(swatch_rect)

        except Exception:
            # Fallback to default rendering on error
            pass

        painter.restore()

    def _draw_number_badge(self, painter, thumbnail_rect, number):
        """Draw the run-wide AOI number badge in the thumbnail's top-left corner.

        Args:
            painter: The active QPainter.
            thumbnail_rect: The thumbnail's QRect.
            number: The AOI's run-wide unique number.
        """
        painter.save()
        text = f"#{number}"
        font = QFont()
        font.setPointSize(9)
        font.setBold(True)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        padding_x, padding_y = 5, 2
        badge_rect = QRect(
            thumbnail_rect.left() + 4,
            thumbnail_rect.top() + 4,
            metrics.horizontalAdvance(text) + padding_x * 2,
            metrics.height() + padding_y * 2,
        )
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 180))
        painter.drawRoundedRect(badge_rect, 4, 4)
        painter.setPen(QPen(QColor(255, 255, 255)))
        painter.drawText(badge_rect, Qt.AlignCenter, text)
        painter.restore()


class GalleryUIComponent(TranslationMixin, QObject):
    """
    UI component for the AOI gallery view.

    Manages the QListView with grid layout and handles visual display.
    """

    # Signal for when an AOI is clicked
    aoi_clicked = Signal(int, int)  # image_idx, aoi_idx
    # Emitted when the view is first laid out with a valid size
    view_ready = Signal()

    @staticmethod
    def _snap_wheel_scroll_value(scroll_up, current, scroll_amount,
                                 minimum, maximum, grid_row_height):
        """Compute the page-at-a-time wheel scroll target, snapped to rows.

        Snaps to row boundaries for clean alignment, but always allows reaching
        the very bottom even when the scroll range is not an exact multiple of a
        row height. Without the bottom guard, snapping the target down to the
        nearest row boundary strands the view a fraction of a row short of the
        end, so the final wheel notch cannot reach the last row.

        Args:
            scroll_up (bool): True when scrolling toward the top.
            current (int): Current scrollbar value.
            scroll_amount (int): Pixels to advance per wheel notch.
            minimum (int): Scrollbar minimum.
            maximum (int): Scrollbar maximum.
            grid_row_height (int): Height of one grid row in pixels.

        Returns:
            int: The scrollbar value to set.
        """
        if scroll_up:
            target = max(minimum, current - scroll_amount)
            return (target // grid_row_height) * grid_row_height
        target = min(maximum, current + scroll_amount)
        if target >= maximum:
            return maximum
        return (target // grid_row_height) * grid_row_height

    # One notch of a standard mouse wheel, in the eighths of a degree that
    # QWheelEvent.angleDelta reports.
    WHEEL_NOTCH = 120

    def _consume_wheel_notches(self, delta_y):
        """Turn a wheel movement into whole notches, carrying the remainder.

        The gallery scrolls a page per notch. Devices that report finer
        movement (free-spinning wheels, some trackpads) send many small deltas
        for what the user feels as one notch; treating each event as a notch
        scrolled a page for every few pixels of movement. Deltas therefore
        accumulate here until they amount to a notch.

        Args:
            delta_y (int): Vertical angleDelta of one wheel event.

        Returns:
            int: Whole notches to act on now (positive scrolls up, negative
                down, 0 when the movement so far is less than a notch).
        """
        if delta_y == 0:
            return 0
        # A change of direction starts a new gesture.
        if (delta_y > 0) != (self._wheel_remainder > 0):
            self._wheel_remainder = 0
        self._wheel_remainder += delta_y
        notches = int(self._wheel_remainder / self.WHEEL_NOTCH)  # truncates toward zero
        self._wheel_remainder -= notches * self.WHEEL_NOTCH
        return notches

    def __init__(self, gallery_controller):
        """
        Initialize the gallery UI component.

        Args:
            gallery_controller: Reference to the GalleryController
        """
        super().__init__()
        self.gallery_controller = gallery_controller
        self.logger = LoggerService()

        # UI elements (will be set by controller)
        self.gallery_widget = None
        self.gallery_view = None
        self.count_label = None

        # Track when the view has a valid geometry and initial thumbnails are queued
        self._initial_thumbnails_loaded = False

        # Scroll debounce timer for performance. Connected once here:
        # connecting inside the scroll handler added another connection per
        # scroll event, so one pause ran the handler once for every event.
        self.scroll_timer = QTimer()
        self.scroll_timer.setSingleShot(True)
        self.scroll_timer.setInterval(100)  # 100ms debounce
        self.scroll_timer.timeout.connect(self._handle_scroll_end)

        # Wheel movement not yet amounting to a whole notch
        self._wheel_remainder = 0

    def create_gallery_widget(self, parent=None):
        """
        Create the main gallery widget.

        Args:
            parent: Parent widget

        Returns:
            QWidget: The gallery widget
        """
        # Create main widget
        widget = QWidget(parent)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)

        # Create header with controls
        header = self._create_header_widget()
        layout.addWidget(header)

        # Create gallery list view
        self.gallery_view = QListView()
        self.gallery_view.setViewMode(QListView.IconMode)
        self.gallery_view.setResizeMode(QListView.Adjust)
        self.gallery_view.setUniformItemSizes(True)  # Items have consistent size for better performance
        self.gallery_view.setSpacing(10)
        self.gallery_view.setWrapping(True)
        self.gallery_view.setFlow(QListView.LeftToRight)
        self.gallery_view.setSelectionMode(QAbstractItemView.SingleSelection)
        self.gallery_view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.gallery_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # Enable keyboard focus so keyboard shortcuts work
        self.gallery_view.setFocusPolicy(Qt.StrongFocus)

        # Override keyPressEvent to forward F key to parent window (like QtImageViewer does)
        original_keyPressEvent = self.gallery_view.keyPressEvent

        def keyPressEvent(event):
            # Arrow keys and F key are handled in eventFilter (which reliably
            # intercepts before the C++ QListView::keyPressEvent runs).
            # This fallback only handles keys not caught by the event filter.
            original_keyPressEvent(event)
        self.gallery_view.keyPressEvent = keyPressEvent

        # Override wheelEvent for page-at-a-time scrolling
        gridRowHeight = 200  # Must match setGridSize() below

        def wheelEvent(event):
            viewportHeight = self.gallery_view.viewport().height()
            if viewportHeight <= 0 or gridRowHeight <= 0:
                QListView.wheelEvent(self.gallery_view, event)
                return

            # Trackpads report the distance moved in pixels; let the view
            # scroll by that distance rather than paging.
            if not event.pixelDelta().isNull():
                QListView.wheelEvent(self.gallery_view, event)
                return

            # A page per whole notch. A purely horizontal movement, or one
            # still short of a notch, scrolls nothing.
            notches = self._consume_wheel_notches(event.angleDelta().y())
            if notches == 0:
                event.accept()
                return

            # Calculate full rows visible, scroll by that many rows
            rowsPerPage = max(1, viewportHeight // gridRowHeight)
            scrollAmount = rowsPerPage * gridRowHeight

            scrollBar = self.gallery_view.verticalScrollBar()
            newValue = scrollBar.value()
            for _ in range(abs(notches)):
                newValue = self._snap_wheel_scroll_value(
                    scroll_up=notches > 0,
                    current=newValue,
                    scroll_amount=scrollAmount,
                    minimum=scrollBar.minimum(),
                    maximum=scrollBar.maximum(),
                    grid_row_height=gridRowHeight,
                )

            scrollBar.setValue(newValue)
            event.accept()

        self.gallery_view.wheelEvent = wheelEvent

        # Set fixed grid size for consistent columns
        self.gallery_view.setGridSize(QSize(200, 200))  # Width, Height (thumbnail + spacing)

        # Set custom delegate
        delegate = AOIGalleryDelegate(self.gallery_view)
        delegate.gallery_controller = self.gallery_controller
        self.gallery_view.setItemDelegate(delegate)

        # Style the view
        self.gallery_view.setStyleSheet("""
            QListView {
                background-color: #2b2b2b;
                border: 1px solid #555;
                border-radius: 4px;
            }
            QListView::item {
                background-color: transparent;
            }
            QListView::item:hover {
                background-color: rgba(100, 150, 255, 30);
            }
        """)

        # Connect signals
        self.gallery_view.clicked.connect(self._on_item_clicked)
        self.gallery_view.verticalScrollBar().valueChanged.connect(self._on_scroll)

        # Listen for layout/visibility changes and handle flag button clicks
        self.gallery_view.installEventFilter(self)
        self.gallery_view.viewport().installEventFilter(self)

        # Connect to view signals to trigger thumbnail loading when view becomes visible
        # (handled in eventFilter and showEvent)

        layout.addWidget(self.gallery_view)

        self.gallery_widget = widget
        return widget

    def _create_header_widget(self):
        """Create the header widget (empty - main AOI title is used instead)."""
        # Return empty widget - the main AOI header title will be updated instead
        header = QWidget()
        header.setFixedHeight(0)  # Make it invisible
        header.setMaximumHeight(0)

        # Keep count_label for internal tracking (but don't display it)
        self.count_label = QLabel(self.tr("0 AOIs"))
        self.count_label.setVisible(False)  # Hidden - we'll update main title instead

        return header

    def set_model(self, model):
        """Set the data model for the gallery view."""
        if self.gallery_view:
            self.gallery_view.setModel(model)
            # Connect model changes to update header
            model.modelReset.connect(self._on_model_changed)
            model.rowsInserted.connect(lambda *_: self._on_model_changed())
            # Update count label (will update header if in gallery mode)
            self._update_count_label(model.rowCount())
            # Connect model readiness signals to trigger initial thumbnail loading
            model.modelReset.connect(self._on_model_ready)
            model.rowsInserted.connect(lambda *_: self._on_model_ready())

    def _on_model_changed(self):
        """Handle model changes - update header and reload thumbnails if in gallery mode."""
        if self.gallery_view and self.gallery_view.model():
            count = self.gallery_view.model().rowCount()
            self._update_count_label(count)

            # When model changes (e.g., after filtering/sorting), reload visible thumbnails
            # Reset the flag so thumbnails can be reloaded
            self._initial_thumbnails_loaded = False

            # Always trigger thumbnail loading when model changes
            # The model's _queue_visible_thumbnails() queues initial items, but we need to
            # ensure visible items are prioritized
            if self.gallery_widget and self.gallery_widget.isVisible():
                # Check if viewport is ready
                viewport_rect = self.gallery_view.viewport().rect() if self.gallery_view else QRect()
                if viewport_rect.width() > 0 and viewport_rect.height() > 0:
                    self._initial_thumbnails_loaded = self._load_visible_thumbnails()

    def _update_count_label(self, count):
        """Update the count label with the number of AOIs."""
        if self.count_label:
            label = self.tr("AOI") if count == 1 else self.tr("AOIs")
            self.count_label.setText(
                self.tr("{count} {label}").format(count=count, label=label)
            )

        # Also update the main AOI header title when in gallery mode
        if (self.gallery_controller and
                hasattr(self.gallery_controller.parent, 'gallery_mode') and
                self.gallery_controller.parent.gallery_mode and
                hasattr(self.gallery_controller.parent, 'areaCountLabel')):
            self._update_main_aoi_header(count)

    def _total_aoi_count(self):
        """Count every AOI in the run, before any filter is applied."""
        images = getattr(self.gallery_controller.parent, 'images', None)
        try:
            return sum(len(image.get('areas_of_interest', [])) for image in images)
        except TypeError:
            return None

    def _update_main_aoi_header(self, count):
        """Update the main AOI header title to show gallery mode with count."""
        if (self.gallery_controller and
                hasattr(self.gallery_controller.parent, 'areaCountLabel')):
            area_count_label = self.gallery_controller.parent.areaCountLabel
            if area_count_label:
                total = self._total_aoi_count()
                if isinstance(total, int) and count < total:
                    # A filter is hiding AOIs: say so, as the single-image
                    # list does ("3 of 12 Areas").
                    area_label = self.tr("Area") if total == 1 else self.tr("Areas")
                    area_count_label.setText(
                        self.tr("{filtered} of {total} {label}").format(
                            filtered=count, total=total, label=area_label
                        )
                    )
                    return

                # Format: "# Areas of Interest" (matching single-image format)
                area_label = (
                    self.tr("Area of Interest")
                    if count == 1
                    else self.tr("Areas of Interest")
                )
                area_count_label.setText(
                    self.tr("{count} {label}").format(count=count, label=area_label)
                )

    def _on_item_clicked(self, index):
        """Handle item click in the gallery."""
        try:
            if not index.isValid():
                return

            # Set the clicked item as the current selection (needed for keyboard shortcuts)
            self.gallery_view.setCurrentIndex(index)
            # Give focus to the gallery view so keyboard shortcuts work
            self.gallery_view.setFocus()

            # Get AOI info from model
            model = self.gallery_view.model()
            aoi_info = model.get_aoi_info(index)

            if aoi_info:
                image_idx, aoi_idx, aoi_data = aoi_info
                # Notify controller
                self.gallery_controller.on_aoi_clicked(image_idx, aoi_idx, aoi_data)

        except Exception as e:
            self.logger.error(f"Error handling gallery item click: {e}")

    def _on_scroll(self, value):
        """Handle scroll events for lazy loading."""
        # Debounce scroll events: (re)start the timer; _handle_scroll_end
        # runs once, after scrolling has paused.
        self.scroll_timer.start()

    def _handle_scroll_end(self):
        """Handle scroll end for potential optimizations."""
        # Trigger loading of visible thumbnails after scroll
        self._load_visible_thumbnails()

    def cleanup(self):
        """Stop pending work when the viewer closes."""
        self.scroll_timer.stop()

    def _view_is_alive(self):
        """Return True while the list view's C++ object still exists."""
        return self.gallery_view is not None and _qt_is_valid(self.gallery_view)

    def _visible_row_range(self):
        """Find the first and last model rows inside the viewport.

        Rows are located by their laid-out rectangles. Asking the view which
        item sits at the viewport's corners does not work: tiles are inset
        within their grid cell, so the corners land in the gutter between
        tiles and match nothing.

        Returns:
            tuple: (first_row, last_row), or None when the view has no rows
                or has not been laid out yet.
        """
        if not self._view_is_alive():
            return None
        view = self.gallery_view
        model = view.model()
        if model is None:
            return None
        count = model.rowCount()
        viewport_height = view.viewport().height()
        if count == 0 or viewport_height <= 0:
            return None

        # Apply any layout the view has scheduled but not yet performed, so
        # the rectangles below describe the current rows.
        view.executeDelayedItemsLayout()
        if not view.visualRect(model.index(0, 0)).isValid():
            return None

        # Rows are laid out top to bottom, so both ends can be bisected.
        low, high = 0, count - 1
        while low < high:
            middle = (low + high) // 2
            if view.visualRect(model.index(middle, 0)).bottom() < 0:
                low = middle + 1
            else:
                high = middle
        first = low

        low, high = first, count - 1
        while low < high:
            middle = (low + high + 1) // 2
            if view.visualRect(model.index(middle, 0)).top() >= viewport_height:
                high = middle - 1
            else:
                low = middle
        return (first, low)

    def columns_per_line(self):
        """Return how many tiles the view currently lays out on one line."""
        if not self._view_is_alive():
            return 1
        view = self.gallery_view
        model = view.model()
        count = model.rowCount() if model is not None else 0
        if count == 0:
            return 1
        view.executeDelayedItemsLayout()
        first_top = view.visualRect(model.index(0, 0)).top()
        columns = 1
        while columns < count and view.visualRect(model.index(columns, 0)).top() == first_top:
            columns += 1
        return columns

    def lines_per_page(self):
        """Return how many whole lines of tiles fit in the viewport."""
        if not self._view_is_alive():
            return 1
        line_height = self.gallery_view.gridSize().height()
        if line_height <= 0:
            return 1
        return max(1, self.gallery_view.viewport().height() // line_height)

    def _load_visible_thumbnails(self):
        """Queue thumbnails for currently visible items.

        Returns:
            bool: True when the visible rows were found and queued; False
                when the view is not laid out yet (the caller should try
                again on the next layout or resize).
        """
        try:
            visible = self._visible_row_range()
            if visible is None:
                return False

            model = self.gallery_view.model()
            start_row, end_row = visible

            # Use the model's new queueing method
            # Queue visible with high priority
            model.queue_thumbnails_for_range(start_row, end_row, high_priority=True)

            # Queue buffer zones with normal priority
            buffer_start = max(0, start_row - 20)
            buffer_end = min(model.rowCount() - 1, end_row + 20)

            # Before visible
            if buffer_start < start_row:
                model.queue_thumbnails_for_range(buffer_start, start_row - 1, high_priority=False)

            # After visible
            if buffer_end > end_row:
                model.queue_thumbnails_for_range(end_row + 1, buffer_end, high_priority=False)

            return True

        except Exception as e:
            self.logger.error(f"Error queuing visible thumbnails: {e}")
            return False

    def _on_model_ready(self):
        """Triggered when the model resets or rows are inserted."""
        try:
            # Always reload thumbnails when model resets (model may have been filtered/sorted)
            if self.gallery_widget and self.gallery_widget.isVisible():
                # Reset flag to allow reloading
                self._initial_thumbnails_loaded = False
                # Load thumbnails if viewport is ready
                model = self.gallery_view.model() if self.gallery_view else None
                viewport_rect = self.gallery_view.viewport().rect() if self.gallery_view else QRect()
                if model and model.rowCount() > 0 and viewport_rect.width() > 0 and viewport_rect.height() > 0:
                    self._initial_thumbnails_loaded = self._load_visible_thumbnails()
                    if self._initial_thumbnails_loaded and not hasattr(self, '_view_ready_emitted'):
                        self.view_ready.emit()
                        self._view_ready_emitted = True
        except Exception:
            # self.logger.debug(f"Error in _on_model_ready: {e}")
            pass

    def eventFilter(self, obj, event):
        """Watch for the first time the view/viewport has a valid size, handle flag button clicks, and keyboard events."""
        try:
            # Intercept arrow keys on the gallery view to navigate AOIs
            # Note: no modifier check for arrows (Mac reports KeypadModifier
            # for arrow keys), matching Viewer.keyPressEvent behaviour
            if (obj is self.gallery_view and
                    event.type() == QEvent.KeyPress):
                if event.key() == Qt.Key_Right:
                    self.gallery_controller.navigate_gallery_aoi(1)
                    return True
                if event.key() == Qt.Key_Left:
                    self.gallery_controller.navigate_gallery_aoi(-1)
                    return True
                # Vertical movement is handled here too, for the same reason
                # as Left/Right: every way of moving the highlight must also
                # show that AOI. Left to the view, these keys moved the
                # highlight to an AOI whose image was not on screen, and F
                # then flagged an AOI the user could not see.
                vertical_moves = {
                    Qt.Key_Down: lambda: self.gallery_controller.navigate_gallery_lines(1),
                    Qt.Key_Up: lambda: self.gallery_controller.navigate_gallery_lines(-1),
                    Qt.Key_PageDown: lambda: self.gallery_controller.navigate_gallery_lines(self.lines_per_page()),
                    Qt.Key_PageUp: lambda: self.gallery_controller.navigate_gallery_lines(-self.lines_per_page()),
                    Qt.Key_Home: lambda: self.gallery_controller.navigate_gallery_to_end(first=True),
                    Qt.Key_End: lambda: self.gallery_controller.navigate_gallery_to_end(first=False),
                }
                move = vertical_moves.get(event.key())
                if move is not None:
                    move()
                    return True
                # Forward every other key to the parent window so the Viewer's
                # shortcuts fire even when the gallery has keyboard focus.
                # Without this, QAbstractItemView's keyboard-search feature
                # swallows letter keys before Viewer.keyPressEvent sees them.
                # All keys are forwarded rather than a list of known
                # shortcuts: a list has to be kept in step with the Viewer by
                # hand, and the keys it missed (P, U, S, ...) silently did
                # nothing here. Tab stays with the view for focus traversal.
                if event.key() not in (Qt.Key_Tab, Qt.Key_Backtab):
                    window = self.gallery_view.window()
                    if window is not None:
                        window.keyPressEvent(event)
                    return True

            # Handle mouse clicks on the thumbnail's interactive icons and
            # right-click copy. Both left- and right-click are handled from a
            # single branch so the hit-testing and thumbnail-rect calculation
            # are not duplicated.
            if (obj == self.gallery_view.viewport() and
                    event.type() == QEvent.MouseButtonPress and
                    event.button() in (Qt.LeftButton, Qt.RightButton)):
                # Get the item at the click position
                index = self.gallery_view.indexAt(event.pos())
                if index.isValid():
                    # Get model and delegate
                    model = self.gallery_view.model()
                    delegate = self.gallery_view.itemDelegate()

                    if model and delegate and hasattr(delegate, 'gallery_controller'):
                        # Get item rect
                        option = QStyleOptionViewItem()
                        option.initFrom(self.gallery_view)
                        option.rect = self.gallery_view.visualRect(index)

                        # Check if click is on flag button using delegate's logic
                        user_data = index.data(Qt.UserRole)
                        if user_data:
                            image_idx = user_data.get('image_idx')
                            aoi_idx = user_data.get('aoi_idx')
                            aoi_data = user_data.get('aoi_data', {}) or {}

                            if image_idx is not None and aoi_idx is not None:
                                # Calculate thumbnail rect
                                thumbnail_size = QSize(180, 180)
                                item_spacing = 10
                                thumbnail_rect = QRect(
                                    option.rect.left() + item_spacing // 2,
                                    option.rect.top() + item_spacing // 2,
                                    thumbnail_size.width(),
                                    thumbnail_size.height()
                                )

                                aoi_controller = None
                                if hasattr(delegate.gallery_controller.parent, 'aoi_controller'):
                                    aoi_controller = delegate.gallery_controller.parent.aoi_controller

                                # Right-click on the thumbnail copies AOI data
                                # via the same context menu used by single-image view.
                                if event.button() == Qt.RightButton:
                                    if thumbnail_rect.contains(event.pos()):
                                        if self.gallery_view.currentIndex() != index:
                                            self.gallery_view.setCurrentIndex(index)
                                        if aoi_controller:
                                            aoi_controller.show_aoi_context_menu(
                                                event.pos(),
                                                self.gallery_view,
                                                aoi_data.get('center', (0, 0)),
                                                aoi_data.get('area', 0),
                                                None,
                                                aoi_idx,
                                                image_idx=image_idx,
                                            )
                                        event.accept()
                                        return True
                                    # Right-clicks outside the thumbnail fall through.
                                    return False

                                # Left-click handlers below.

                                # Flag icon — leftmost of the bottom-right cluster.
                                flag_rect = QRect(thumbnail_rect.right() - 60, thumbnail_rect.bottom() - 20, 16, 16)
                                if flag_rect.contains(event.pos()):
                                    # Ensure this item is selected before toggling
                                    if self.gallery_view.currentIndex() != index:
                                        self.gallery_view.setCurrentIndex(index)
                                    # Toggle flag
                                    if delegate.gallery_controller:
                                        delegate.gallery_controller.toggle_aoi_flag_by_index(image_idx, aoi_idx)
                                    # Prevent the click from propagating to cause other selections
                                    event.accept()
                                    return True

                                # Comment icon — middle of the bottom-right cluster.
                                comment_rect = QRect(thumbnail_rect.right() - 40, thumbnail_rect.bottom() - 20, 16, 16)
                                if comment_rect.contains(event.pos()):
                                    if self.gallery_view.currentIndex() != index:
                                        self.gallery_view.setCurrentIndex(index)
                                    if aoi_controller:
                                        aoi_controller.edit_aoi_comment(aoi_idx, image_idx=image_idx)
                                    event.accept()
                                    return True

                                # Location icon — rightmost of the bottom-right cluster.
                                location_rect = QRect(thumbnail_rect.right() - 20, thumbnail_rect.bottom() - 20, 16, 16)
                                if location_rect.contains(event.pos()):
                                    # Ensure this item is selected
                                    if self.gallery_view.currentIndex() != index:
                                        self.gallery_view.setCurrentIndex(index)
                                    # Show AOI location - get the visual rect for anchoring
                                    visual_rect = self.gallery_view.visualRect(index)
                                    anchor_point = self.gallery_view.mapToGlobal(visual_rect.bottomRight())
                                    if aoi_controller:
                                        aoi_controller.show_aoi_location(aoi_idx, image_idx, anchor_point=anchor_point)
                                    # Prevent the click from propagating
                                    event.accept()
                                    return True

            # Watch for the first time the view/viewport has a valid size
            if event.type() in (QEvent.Show, QEvent.Resize, QEvent.LayoutRequest):
                if (self.gallery_widget and self.gallery_widget.isVisible() and
                        not self._initial_thumbnails_loaded):
                    # Ensure we have a model with rows and a valid viewport size
                    model = self.gallery_view.model() if self.gallery_view else None
                    viewport_rect = self.gallery_view.viewport().rect() if self.gallery_view else QRect()
                    if model and model.rowCount() > 0 and viewport_rect.width() > 0 and viewport_rect.height() > 0:
                        self._initial_thumbnails_loaded = self._load_visible_thumbnails()
                        if self._initial_thumbnails_loaded:
                            self.view_ready.emit()
        except Exception:
            pass
        return super().eventFilter(obj, event)

    def refresh_gallery(self):
        """Refresh the gallery display."""
        if self.gallery_view and self.gallery_view.model():
            model = self.gallery_view.model()
            self.gallery_view.viewport().update()
            self._update_count_label(model.rowCount())

    def clear_gallery(self):
        """Clear the gallery display."""
        if self.gallery_view:
            model = self.gallery_view.model()
            if model:
                model.set_aoi_items([])
            self._update_count_label(0)

    def get_visible_range(self):
        """
        Get the range of visible items in the gallery.

        Returns:
            Tuple of (first_visible_index, last_visible_index)
        """
        if not self.gallery_view:
            return (0, 0)

        try:
            return self._visible_row_range() or (0, 0)

        except Exception:
            return (0, 0)
