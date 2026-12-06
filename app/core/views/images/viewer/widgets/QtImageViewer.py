"""
QtImageViewer.py ‑ QGraphicsView‑based image viewer with zoom / pan / ROI.

This version (2.1.0 custom) guarantees that the signal

    zoomChanged(float current_zoom)

is emitted exactly once whenever the effective zoom factor changes – whether
through the mouse wheel, rubber‑band zoom, double‑click reset, programmatic
calls to setZoom/zoomToArea, widget resize, etc.
"""

import os.path
import importlib
import weakref
from PySide6.QtCore import (
    Qt, QRectF, QPoint, QPointF, Signal, QEvent, QSize
)
from PySide6.QtGui import (
    QImage, QPixmap, QPainterPath, QMouseEvent, QPainter, QPen, QCursor, QColor,
    QInputDevice
)
from PySide6.QtWidgets import (
    QGraphicsView, QGraphicsScene, QFileDialog, QSizePolicy,
    QGraphicsItem, QGraphicsEllipseItem, QGraphicsRectItem,
    QGraphicsLineItem, QGraphicsPolygonItem, QApplication
)
from core.views.images.viewer.dialogs.AOICreationDialog import AOICreationDialog
from helpers.TranslationMixin import TranslationMixin

# Optional deps
np = None
qimage2ndarray = None
try:
    np = importlib.import_module("numpy")
except ImportError:
    pass
try:
    qimage2ndarray = importlib.import_module("qimage2ndarray")
except ImportError:
    pass

__author__ = "Marcel Goldschen-Ohm <marcel.goldschen@gmail.com>"
__version__ = "2.1.1 (fixed-lockup)"

# Constants for zoom limits
MIN_ZOOM_RECT_SIZE = 10.0  # Minimum size in pixels to prevent degenerate rectangles
MAX_ZOOM_STACK_DEPTH = 50  # Maximum zoom stack depth to prevent memory issues
MIN_ZOOM_FACTOR = 0.01  # Minimum zoom factor (1% of original)
MAX_ZOOM_FACTOR = 100.0  # Maximum zoom factor (100x original)
# QGraphicsView.fitInView() keeps this many viewport pixels clear on every
# side. Rects derived from the viewport must allow for it, or re-fitting them
# zooms out a fraction on every step.
FIT_MARGIN_PX = 2


# --------------------------------------------------------------------------- #
#  QtImageViewer                                                              #
# --------------------------------------------------------------------------- #
class QtImageViewer(TranslationMixin, QGraphicsView):
    # -------------------------- public signals --------------------------- #
    leftMouseButtonPressed = Signal(float, float, object)
    leftMouseButtonReleased = Signal(float, float)
    middleMouseButtonPressed = Signal(float, float)
    middleMouseButtonReleased = Signal(float, float)
    rightMouseButtonPressed = Signal(float, float)
    rightMouseButtonReleased = Signal(float, float)
    leftMouseButtonDoubleClicked = Signal(float, float)
    rightMouseButtonDoubleClicked = Signal(float, float)

    viewChanged = Signal()          # any pan / zoom
    zoomChanged = Signal(float)     # **every** zoom change
    mousePositionOnImageChanged = Signal(QPoint)
    roiSelected = Signal(int)
    # Right-click without drag (both schemes): scene pos, global pos.
    contextMenuRequested = Signal(QPointF, QPoint)
    # The mouse control scheme changed ('classic' / 'standard'), so hosts
    # that describe the controls on screen can keep that text current.
    controlSchemeChanged = Signal(str)

    # ------------------------------ init --------------------------------- #
    def __init__(self, window, parent=None, center=None, thumbnail=False):
        super().__init__(parent)

        # ---- external reference (lets parent window hijack keyPressEvents)
        self.window = window

        # ---- scene / image
        self.scene = QGraphicsScene(self)
        self.setScene(self.scene)
        self._image = None               # QGraphicsPixmapItem
        self._zoom = 1.0                # current view‑to‑scene scale
        self._recursion_guard = False   # Prevent infinite recursion
        self._is_destroyed = False      # Flag to prevent operations after destruction

        # ---- interaction state
        self.zoomStack = []          # list[QRectF] – manual zoom rectangles
        self._isZooming = False
        self._isPanning = False
        self._pixelPosition = QPoint()
        self._scenePosition = QPointF()
        self._panLastPixel = QPoint()   # last cursor pos during a drag-pan
        self._space_held = False        # spacebar held -> left-drag pans

        # ---- config
        self.aspectRatioMode = Qt.KeepAspectRatio
        # Scrollbars OFF. fitInView + as-needed scrollbars is a Qt feedback
        # trap: fitting a zoomed sub-rect overflows the scene -> an as-needed
        # scrollbar appears -> the viewport shrinks -> resizeEvent -> fitInView
        # -> the bar can flip back off, oscillating forever inside Qt's layout
        # (the GUI hard-locks at the one-click zoom threshold). With the bars
        # off they never toggle, so the viewport size is constant and fitInView
        # converges in a single pass. Panning does NOT use the scrollbars (see
        # mouseMoveEvent) -- it translates the zoom rect by the raw mouse delta
        # -- so turning them off costs no functionality and leaves the full
        # widget for the image (no scrollbar gutter).
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.regionZoomButton = Qt.LeftButton
        self.zoomOutButton = None
        self.panButton = Qt.RightButton
        self.wheelZoomFactor = 1.25

        # Control scheme: 'classic' (left-drag = box zoom, right-drag = pan)
        # or 'standard' (left-drag = pan, Shift+left-drag = box zoom, plain
        # right-click = context menu). See set_control_scheme().
        self._control_scheme = 'classic'
        self._zoomStartButton = None    # button that began the active region zoom
        self._panStartPixel = QPoint()  # where the active pan press landed
        self._rmbPressPixel = None      # standard scheme: pending right press

        self.canZoom = True
        self.canPan = True

        # Point-capture mode: while active, a plain left click emits
        # leftMouseButtonPressed instead of starting a region zoom (which
        # normally consumes the press before the signal is reached). See
        # begin_point_capture(). Capture is held per owner so that one tool
        # letting go cannot switch it off underneath another that still
        # needs it; the anonymous flag serves callers that name no owner.
        self._point_capture_anonymous = False
        self._point_capture_owners = weakref.WeakSet()
        # The holds in the order they were taken, for click_is_for: the
        # tool that took capture last has the clicks until it lets go.
        # Entries are (weakref to the owner, or None for the anonymous
        # hold; whether presses on movable items are its clicks too).
        self._point_capture_order = []
        # Set when capture consumed a press, so the matching release is
        # consumed too even if capture ended in between.
        self._capture_press_consumed = False
        self._reprojecting = False          # resizeEvent re-entrancy guard
        # The held zoom rect when the current pan press began, so a press
        # that turns out to be a click can put back the shake it picked up.
        self._panStartRect = None

        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        # ---- misc
        self.center = center
        self.thumbnail = thumbnail

    def __del__(self):
        """Destructor to mark object as destroyed."""
        self._is_destroyed = True

    def closeEvent(self, event):
        """Handle close event to prevent operations after destruction."""
        self._is_destroyed = True
        super().closeEvent(event)

    def keyPressEvent(self, ev):
        plus_keys = {Qt.Key_Plus, Qt.Key_Equal}
        minus_keys = {Qt.Key_Minus, Qt.Key_Underscore}

        # ---------------- zoom‑IN ----------------
        if ev.key() in plus_keys and not self.thumbnail:
            vp_pos = self.mapFromGlobal(QCursor.pos())
            scene_pos = (self.mapToScene(vp_pos)
                         if self.viewport().rect().contains(vp_pos)
                         else self.sceneRect().center())
            self._zoomInAtPos(scene_pos)
            ev.accept()
            return

        # ---------------- zoom‑OUT ---------------
        if ev.key() in minus_keys and not self.thumbnail:
            vp_pos = self.mapFromGlobal(QCursor.pos())
            scene_pos = (self.mapToScene(vp_pos)
                         if self.viewport().rect().contains(vp_pos)
                         else self.sceneRect().center())
            self._zoomOutAtPos(scene_pos)
            ev.accept()
            return

        # ---------------- spacebar pan (hold Space + left-drag) ----------
        # Familiar Photoshop/Figma fallback: works with any pointing device
        # (single-button mouse, trackpad tap-drag) since it does not need a
        # right button or a scroll gesture.
        #
        # The host window gets first refusal: the image holds keyboard focus
        # after every load, so a mode that binds Space itself (Grid Review:
        # Space = next cell, Shift+Space = previous) would otherwise never
        # see the key.
        if (ev.key() == Qt.Key_Space and not self.thumbnail and self.canPan
                and not self._host_claims_key(ev)):
            if not ev.isAutoRepeat():
                self._space_held = True
                if not self._isPanning:
                    self.viewport().setCursor(Qt.OpenHandCursor)
            ev.accept()
            return

        # --------- fall back to original handling
        if self.window is not None:
            self.window.keyPressEvent(ev)
        else:
            super().keyPressEvent(ev)

    def _host_claims_key(self, ev):
        """True when the host window wants this key press for itself.

        The host opts in by exposing ``claims_image_key(event, image_viewer)
        -> bool``; it is passed this widget because one host can back
        several image viewers (the north-oriented popup shares the results
        viewer as its host) and a mode bound to one of them has no claim on
        the others. The host is asked at the moment of the press rather than
        told to push state here, so there is nothing to keep in sync. Only a
        literal ``True`` counts: hosts without the hook (and mock windows,
        whose attributes are all truthy) keep the viewer's own handling.
        """
        claims = getattr(self.window, 'claims_image_key', None)
        return callable(claims) and claims(ev, self) is True

    def keyReleaseEvent(self, ev):
        if not self._is_destroyed and ev.key() == Qt.Key_Space and not ev.isAutoRepeat():
            self._space_held = False
            # If a drag is still in progress the release handler restores the
            # cursor; otherwise go back to the normal crosshair immediately.
            if not self._isPanning and not self.thumbnail:
                self.viewport().setCursor(Qt.CrossCursor)
            ev.accept()
            return
        super().keyReleaseEvent(ev)

    def focusOutEvent(self, ev):
        # Losing focus (Alt-Tab, dialog) means we may never see the Space
        # release, which would strand the viewer in pan mode. Reset defensively.
        self._space_held = False
        if not self._is_destroyed and not self._isPanning and not self.thumbnail:
            try:
                self.viewport().setCursor(Qt.CrossCursor)
            except RuntimeError:
                pass
        super().focusOutEvent(ev)
    # ===================================================================== #
    #  Helpers                                                               #
    # ===================================================================== #

    def _emit_zoom_if_changed(self):
        """
        Re‑calculate effective zoom from the view’s transform matrix and
        emit zoomChanged(float) only if the value really changed.
        """
        if self._is_destroyed:
            return
        try:
            new_zoom = self.transform().m11()        # isotropic, so x==y
        except RuntimeError:
            self._is_destroyed = True
            return
        if abs(new_zoom - self._zoom) > 1e-6:
            self._zoom = new_zoom
            if not self._is_destroyed:
                self.zoomChanged.emit(self._zoom)

    def getZoom(self) -> float:
        """Current view scale in screen pixels per image pixel.

        1.0 means one image pixel covers one screen pixel; a large image fit
        to the window reports well under 1.0. This is NOT the unit setZoom()
        and zoomToArea() take - use getZoomRelativeToImage() for that.
        """
        if self._is_destroyed:
            return 1.0
        return self._zoom

    def getZoomRelativeToImage(self) -> float:
        """Magnification relative to the whole image fit to the view.

        1.0 means un-zoomed; 4.0 means the view shows the image four times
        larger than the full fit. This is the unit setZoom() and zoomToArea()
        take, so ``zoomToArea(point, getZoomRelativeToImage())`` re-centres
        on *point* without changing the on-screen scale.
        """
        if self._is_destroyed or not self.zoomStack:
            return 1.0
        scene_rect = self._safe_scene_rect()
        held = self.zoomStack[-1]
        if not scene_rect or held.width() <= 0 or held.height() <= 0:
            return 1.0
        held_fit = self._fit_scale(held.width(), held.height())
        full_fit = self._fit_scale(scene_rect.width(), scene_rect.height())
        if held_fit and full_fit:
            relative = held_fit / full_fit
        else:
            # No usable viewport yet (never laid out): fall back to the
            # shape-only ratio, exact whenever the rect has the image's shape.
            relative = min(scene_rect.width() / held.width(),
                           scene_rect.height() / held.height())
        return max(1.0, relative)

    def _fit_scale(self, width, height):
        """Scale at which a *width* x *height* scene rect fits the viewport.

        Returns None when the viewport or the rect has no area. Used to
        compare zoom levels; it ignores fitInView's fixed 2px margin, which
        cancels in every comparison made with it.
        """
        try:
            viewport = self.viewport().rect()
        except RuntimeError:
            self._is_destroyed = True
            return None
        if viewport.width() <= 0 or viewport.height() <= 0 or width <= 0 or height <= 0:
            return None
        return min(viewport.width() / width, viewport.height() / height)

    def _as_shown(self, rect, scene_rect):
        """The rect for exactly what the view shows while *rect* is held.

        fitInView(rect, KeepAspectRatio) shows more than *rect* along one axis
        whenever the two differ in shape, and Qt will not scroll past the
        image edge, so near an edge the view's centre is not the rect's
        either. Interactive steps work from this rect, not the held one:

        * Its centre is the view's centre. A pan or a wheel notch measured
          from a rect pinned against an edge spent the offset first - a dead
          zone of hundreds of pixels, and an anchor that lurched.
        * Zoom steps (wheel, + / -) store it. It contains everything on
          screen, so what the operator was looking at survives a later
          resize; a narrower rect centred on the view dropped a target near
          the edge out of the refit.
        * Zoom-out grows it, i.e. what is on screen. Growing a full-width
          strip only lengthened it inside an area already visible, so
          several zoom-out notches changed nothing.

        Re-fitting it reproduces the current scale exactly (it allows for
        fitInView's margin), and it is computed rather than read back from
        the view, so whole-pixel scroll rounding cannot accumulate into
        creep. Pans keep the held rect's size (the zoom level), and
        programmatic zooms (zoomToArea, zoomToRect, a box zoom) keep their
        own rect: it is the caller's intent until the operator moves.
        """
        try:
            viewport = self.viewport().rect()
        except RuntimeError:
            self._is_destroyed = True
            return QRectF(rect)
        usable_w = viewport.width() - 2 * FIT_MARGIN_PX
        usable_h = viewport.height() - 2 * FIT_MARGIN_PX
        if usable_w <= 0 or usable_h <= 0 or rect.width() <= 0 or rect.height() <= 0:
            return QRectF(rect)  # never laid out: nothing is shown yet
        scale = min(usable_w / rect.width(), usable_h / rect.height())
        shown = QRectF(0, 0, min(usable_w / scale, scene_rect.width()),
                       min(usable_h / scale, scene_rect.height()))
        shown.moveCenter(QPointF(
            self._view_axis_center(rect.center().x(), viewport.width() / scale,
                                   scene_rect.left(), scene_rect.width()),
            self._view_axis_center(rect.center().y(), viewport.height() / scale,
                                   scene_rect.top(), scene_rect.height())))
        return shown

    @staticmethod
    def _view_axis_center(center, visible, start, length):
        """Where Qt puts the view's centre on one axis when asked for *center*.

        It will not scroll past the image edge, and it centres an image that
        is narrower than the view.
        """
        if visible >= length:
            return start + length / 2
        half = visible / 2
        return min(max(center, start + half), start + length - half)

    @staticmethod
    def _pan_axis_origin(held, shown, delta):
        """Where a pan of *delta* along one axis starts: the held rect's centre or the view's.

        They differ only where the view is pinned against an image edge and
        shows more than the rect. Moving away from that edge must start from
        the view's centre, or the image stays put until the rect has caught
        up (the dead zone _as_shown describes). Moving toward it - or not
        moving on this axis - keeps the rect where it is: the view cannot go
        that way, and the rect is still framed on whatever was zoomed to
        there, which a later resize re-fits.
        """
        if delta > 0:
            return max(held, shown)
        if delta < 0:
            return min(held, shown)
        return held

    def _safe_scene_rect(self):
        """Safely get scene rect, returning None if destroyed."""
        if self._is_destroyed:
            return None
        try:
            return self.sceneRect()
        except RuntimeError:
            self._is_destroyed = True
            return None

    def fitInView(self, rect, mode):
        """Override fitInView to emit viewChanged after the transformation completes."""
        if self._is_destroyed:
            return

        # Additional safety check before calling super()
        try:
            super().fitInView(rect, mode)
        except RuntimeError:
            # Widget was destroyed during the call
            self._is_destroyed = True
            return

        # Check again after super() call
        if self._is_destroyed:
            return

        # Now emit viewChanged after the view has been updated
        self._safe_emit_view_changed()

    def _safe_emit_view_changed(self):
        """Safely emit the viewChanged signal with proper error handling."""
        if not self._is_destroyed and hasattr(self, 'viewChanged') and self.viewChanged is not None:
            try:
                self.viewChanged.emit()
            except RuntimeError:
                # Widget was deleted during signal emission, ignore
                pass

    def _validate_zoom_rect(self, rect):
        """Validate and sanitize a zoom rectangle."""
        if self._is_destroyed or not rect or not rect.isValid():
            return None

        # Ensure minimum size
        if rect.width() < MIN_ZOOM_RECT_SIZE or rect.height() < MIN_ZOOM_RECT_SIZE:
            return None

        # Ensure it's within scene bounds
        scene_rect = self._safe_scene_rect()
        if not scene_rect or not scene_rect.isValid():
            return None

        # Intersect with scene
        rect = rect.intersected(scene_rect)

        # Check if intersection is still valid
        if not rect.isValid() or rect.width() < MIN_ZOOM_RECT_SIZE or rect.height() < MIN_ZOOM_RECT_SIZE:
            return None

        return rect

    def _cleanup_zoom_stack(self):
        """Clean up zoom stack by removing invalid entries."""
        if not self.zoomStack or self._is_destroyed:
            return

        # Remove invalid rectangles
        self.zoomStack = [r for r in self.zoomStack if self._validate_zoom_rect(r)]

        # Limit stack depth
        if len(self.zoomStack) > MAX_ZOOM_STACK_DEPTH:
            # Keep only the most recent entries
            self.zoomStack = self.zoomStack[-MAX_ZOOM_STACK_DEPTH:]

    def _clamp_rect_to_scene(self, rect, scene_rect):
        """Shift *rect* to lie within *scene_rect* without changing its size.

        Drag-panning translates the current zoom rectangle; clamping by
        shifting (rather than intersecting) keeps the zoom level constant when
        the pan reaches an image edge instead of shrinking the rect.
        """
        r = QRectF(rect)
        if r.width() <= scene_rect.width():
            if r.left() < scene_rect.left():
                r.moveLeft(scene_rect.left())
            elif r.right() > scene_rect.right():
                r.moveRight(scene_rect.right())
        else:
            r.moveCenter(QPointF(scene_rect.center().x(), r.center().y()))
        if r.height() <= scene_rect.height():
            if r.top() < scene_rect.top():
                r.moveTop(scene_rect.top())
            elif r.bottom() > scene_rect.bottom():
                r.moveBottom(scene_rect.bottom())
        else:
            r.moveCenter(QPointF(r.center().x(), scene_rect.center().y()))
        return r

    # ===================================================================== #
    #  Image handling                                                        #
    # ===================================================================== #
    def hasImage(self):
        if self._is_destroyed:
            return False
        return self._image is not None

    def clearImage(self):
        if self._is_destroyed:
            return
        if self._image:
            self.scene.removeItem(self._image)
            self._image = None

    def pixmap(self):
        if self._is_destroyed:
            return None
        return self._image.pixmap() if self._image else None

    def image(self):
        if self._is_destroyed:
            return None
        return self._image.pixmap().toImage() if self._image else None

    def setImage(self, image):
        """Accept QPixmap, QImage or 2‑D numpy array."""
        if self._is_destroyed:
            return
        if isinstance(image, QPixmap):
            pixmap = image
        elif isinstance(image, QImage):
            pixmap = QPixmap.fromImage(image)
        elif (np is not None) and isinstance(image, np.ndarray):
            if qimage2ndarray is not None:
                qimg = qimage2ndarray.array2qimage(image, True)
            else:                           # manual 8‑bit grayscale fallback
                im = image.astype(np.float32)
                im -= im.min()
                im /= im.max() if im.max() else 1
                im *= 255
                im = im.clip(0, 255).astype(np.uint8)
                h, w = im.shape
                qimg = QImage(im.tobytes(), w, h, QImage.Format_Grayscale8)
            pixmap = QPixmap.fromImage(qimg)
        else:
            raise TypeError("setImage expects QPixmap / QImage / ndarray.")

        if self._image:
            self._image.setPixmap(pixmap)
        else:
            self._image = self.scene.addPixmap(pixmap)

        self.setSceneRect(QRectF(pixmap.rect()))
        if not self._is_destroyed:
            self.updateViewer()

    def open(self, path=None):
        if self._is_destroyed:
            return
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, self.tr("Open image"))
        if path and os.path.isfile(path):
            self.setImage(QImage(path))

    # ===================================================================== #
    #  Core viewer logic                                                     #
    # ===================================================================== #
    def updateViewer(self):
        """Apply current zoom stack or fit whole image, then emit zoom."""
        if not self.hasImage() or self._recursion_guard or self._is_destroyed:
            return

        try:
            self._recursion_guard = True

            # Clean up zoom stack first
            self._cleanup_zoom_stack()

            # Check if still valid after cleanup
            if self._is_destroyed:
                return

            if self.zoomStack:
                last_rect = self.zoomStack[-1]
                if self._validate_zoom_rect(last_rect):
                    self.fitInView(last_rect, self.aspectRatioMode)
                else:
                    # Invalid rect, reset zoom
                    self.zoomStack.clear()
                    scene_rect = self._safe_scene_rect()
                    if scene_rect and not self._is_destroyed:
                        self.fitInView(scene_rect, self.aspectRatioMode)
            else:
                if self.thumbnail:
                    scene_rect = self._safe_scene_rect()
                    if scene_rect and not self._is_destroyed:
                        self.fitInView(scene_rect, self.aspectRatioMode)

            # Final check before emitting
            if not self._is_destroyed:
                self._emit_zoom_if_changed()

        finally:
            self._recursion_guard = False

    # --------------------- programmatic zoom helpers --------------------- #
    def setZoom(self, scale: float):
        """Zoom around the image centre to *scale*."""
        if scale <= 0 or not self.hasImage() or self._recursion_guard or self._is_destroyed:
            return

        # Clamp scale to reasonable limits
        scale = max(MIN_ZOOM_FACTOR, min(MAX_ZOOM_FACTOR, scale))

        self.clearZoom()
        scene_rect = self._safe_scene_rect()
        if not scene_rect:
            return
        self.zoomStack.append(scene_rect)
        zr = QRectF(self.zoomStack[-1])
        c = zr.center()
        new_width = zr.width() / scale
        new_height = zr.height() / scale

        # Check minimum size
        if new_width < MIN_ZOOM_RECT_SIZE or new_height < MIN_ZOOM_RECT_SIZE:
            self.zoomStack.clear()
            return

        zr.setWidth(new_width)
        zr.setHeight(new_height)
        zr.moveCenter(c)

        validated_rect = self._validate_zoom_rect(zr)
        if validated_rect:
            self.zoomStack[-1] = validated_rect
            self.updateViewer()
        else:
            self.zoomStack.clear()

    def zoomToArea(self, center_xy, scale):
        if not self.hasImage() or self._recursion_guard or self._is_destroyed:
            return

        # Clamp scale
        scale = max(MIN_ZOOM_FACTOR, min(MAX_ZOOM_FACTOR, scale))

        self.clearZoom()
        scene_rect = self._safe_scene_rect()
        if not scene_rect:
            return
        self.zoomStack.append(scene_rect)
        zr = QRectF(self.zoomStack[-1])
        new_width = zr.width() / scale
        new_height = zr.height() / scale

        # Check minimum size
        if new_width < MIN_ZOOM_RECT_SIZE or new_height < MIN_ZOOM_RECT_SIZE:
            self.zoomStack.clear()
            return

        zr.setWidth(new_width)
        zr.setHeight(new_height)
        zr.moveCenter(QPointF(*center_xy))
        # Shift into the image rather than crop to it. Cropping a rect
        # centred near an edge shrinks it, and a smaller rect is a deeper
        # zoom: a corner target came out at twice the requested scale.
        zr = self._clamp_rect_to_scene(zr, scene_rect)

        validated_rect = self._validate_zoom_rect(zr)
        if validated_rect:
            self.zoomStack[-1] = validated_rect
            self.updateViewer()
        else:
            self.zoomStack.clear()

    def zoomToRect(self, rect):
        """Zoom/pan so *rect* (scene coordinates) fills the view.

        Used by grid review mode to frame one grid cell. The rect replaces
        the whole zoom stack, so a subsequent resetZoom/zoom-out returns to
        the full image rather than stepping back through prior cells.
        """
        if not self.hasImage() or self._recursion_guard or self._is_destroyed:
            return

        validated_rect = self._validate_zoom_rect(QRectF(rect))
        if validated_rect is None:
            return

        self.zoomStack = [validated_rect]
        self.updateViewer()

    def zoomToCircle(self, center_xy, radius, diameter_factor=1.5):
        """Frame a circle so the view spans *diameter_factor* x its diameter.

        A fixed zoom factor frames a small circle loosely and crops a large
        one down to its interior; sizing the view from the circle keeps the
        whole of it, plus a margin of context, on screen at any size. The
        square window is fitted with the view's aspect-ratio mode, so the
        stated span holds along the view's shorter side.

        Near an image edge the window is shifted back inside the image rather
        than cut down, which keeps the zoom level the same for a circle
        wherever it sits.

        Args:
            center_xy: (x, y) centre of the circle in scene coordinates.
            radius (float): Circle radius in scene units.
            diameter_factor (float): View span as a multiple of the diameter.
        """
        if not self.hasImage() or self._recursion_guard or self._is_destroyed:
            return
        scene_rect = self._safe_scene_rect()
        if not scene_rect:
            return

        side = max(2.0 * float(radius) * float(diameter_factor), MIN_ZOOM_RECT_SIZE)
        rect = QRectF(0.0, 0.0, side, side)
        rect.moveCenter(QPointF(*center_xy))
        self.zoomToRect(self._clamp_rect_to_scene(rect, scene_rect))

    def _zoomInAtPos(self, scene_pos, factor=None):
        """Zoom in so that *scene_pos* stays centred on screen."""
        if not self.canZoom or self.thumbnail or not self.hasImage() or self._is_destroyed:
            return
        factor = factor or self.wheelZoomFactor or 1.25

        scene_rect = self._safe_scene_rect()
        if not scene_rect:
            return

        # Work on a copy and touch the stack only once the step is known to
        # be valid: bailing out with a freshly pushed full-image rect left
        # the stack claiming a zoom the view was not showing.
        base = self.zoomStack[-1] if self.zoomStack else scene_rect
        new_width = base.width() / factor
        new_height = base.height() / factor

        # Check minimum size
        if new_width < MIN_ZOOM_RECT_SIZE or new_height < MIN_ZOOM_RECT_SIZE:
            return

        zr = QRectF(0, 0, new_width, new_height)
        zr.moveCenter(scene_pos)        # centre on the cursor position
        # Shift into the image instead of cropping: near an edge a crop
        # shrank the rect further, so one step zoomed far more than *factor*.
        validated_rect = self._validate_zoom_rect(self._clamp_rect_to_scene(zr, scene_rect))
        if not validated_rect:
            return

        self.zoomStack[:] = [self._as_shown(validated_rect, scene_rect)]
        self.updateViewer()
        if not self._is_destroyed:
            self._safe_emit_view_changed()

    # ------------------------------------------------------------- #
    #  zoom helper: zoom‑out while keeping scene_pos centred         #
    # ------------------------------------------------------------- #
    def _zoomOutAtPos(self, scene_pos, factor=None):
        """Zoom out so *scene_pos* stays centred on screen."""
        if not self.canZoom or self.thumbnail or not self.hasImage() or self._is_destroyed:
            return
        factor = factor or self.wheelZoomFactor or 1.25

        # Get scene_rect once at the start
        scene_rect = self._safe_scene_rect()
        if not scene_rect:
            return

        if not self.zoomStack:
            self.resetZoom()
            # Already at full‑view → nothing more to zoom out
            return

        shown = self._as_shown(self.zoomStack[-1], scene_rect)
        new_width = shown.width() * factor
        new_height = shown.height() * factor

        if self._reaches_full_view(new_width, new_height, scene_rect):
            # Back to the whole image. resetZoom (not a bare stack clear)
            # so the view is actually refit: clearing alone left the last
            # zoomed view on screen with an empty stack behind it.
            self.resetZoom()
            return

        # A rect may not outgrow the image; grow it in place and shift it
        # back inside. Cropping it to the image instead made a "zoom out"
        # near a corner SMALLER than the rect it started from - a zoom in.
        zr = QRectF(0, 0, min(new_width, scene_rect.width()),
                    min(new_height, scene_rect.height()))
        zr.moveCenter(scene_pos)
        validated_rect = self._validate_zoom_rect(self._clamp_rect_to_scene(zr, scene_rect))
        if not validated_rect:
            self.resetZoom()
            return

        self.zoomStack[:] = [self._as_shown(validated_rect, scene_rect)]
        self.updateViewer()
        if not self._is_destroyed:
            self._safe_emit_view_changed()

    def _reaches_full_view(self, width, height, scene_rect):
        """True when a *width* x *height* zoom rect shows the whole image.

        Covers both ways of getting there: the rect spans the image, or it
        is still smaller along one axis but already fits the viewport at the
        full-image scale (a wide strip in a tall window). Treating the second
        as zoomed left zoom-out steps that changed nothing on screen.
        """
        if width >= scene_rect.width() and height >= scene_rect.height():
            return True
        rect_fit = self._fit_scale(min(width, scene_rect.width()),
                                   min(height, scene_rect.height()))
        full_fit = self._fit_scale(scene_rect.width(), scene_rect.height())
        if not rect_fit or not full_fit:
            return False
        return rect_fit <= full_fit * (1.0 + 1e-9)

    def resetZoom(self):
        if self._is_destroyed:
            return
        self.clearZoom()
        # clearZoom's viewChanged emission can prompt a listener to apply a
        # new zoom immediately (the gallery's zoom-to-AOI handler does this
        # while an image loads). Fitting the full image afterwards would
        # stomp that view while the zoom stack still holds the listener's
        # rect - view and stack would disagree, and stack-based checks
        # would believe the view is zoomed when it shows the fit. Honour
        # the listener's zoom instead.
        if self.zoomStack:
            return
        if self.hasImage():
            # Ensure widget has a valid size before fitting
            if self.width() <= 0 or self.height() <= 0:
                return
            scene_rect = self._safe_scene_rect()
            if scene_rect:
                self.fitInView(scene_rect, self.aspectRatioMode)
                self._emit_zoom_if_changed()

    def clearZoom(self):
        if self._is_destroyed:
            return
        if self.zoomStack:
            self.zoomStack.clear()
            self.updateViewer()
            if not self._is_destroyed:
                self._safe_emit_view_changed()

    def reprojectView(self):
        """Re-project the current view state onto the (changed) viewport.

        The single home of the geometry-event policy: a held zoom
        (zoomStack non-empty - a gallery AOI click, a grid cell, a user
        zoom) is re-applied to the new viewport; only an un-zoomed view is
        fit to it. Geometry and visibility handlers (resize, splitter
        drags, hide/show cycles) call this so such events never change
        what the user is looking at - they have no authority to discard a
        held zoom, only navigation or an explicit zoom-out does.
        """
        if self._is_destroyed:
            return
        if self.zoomStack:
            self.updateViewer()
        else:
            self.resetZoom()

    # ===================================================================== #
    #  Qt events that might change zoom                                      #
    # ===================================================================== #
    def resizeEvent(self, ev):
        try:
            super().resizeEvent(ev)
        except RuntimeError:
            self._is_destroyed = True
            return
        if self._is_destroyed or self._reprojecting:
            # A resize provoked by the refit below is absorbed here rather
            # than refitting again (resize<->fit oscillation).
            return
        # Re-project synchronously, through the one geometry policy
        # (reprojectView): a held zoom is re-applied, an un-zoomed view is
        # refit. updateViewer() alone only covered the first half, so every
        # viewer without a host window re-fitting on its behalf (Upscale
        # dialog, north-oriented popup, range viewers) kept its old fit when
        # resized and cropped or letterboxed the image.
        #
        # Deferring this to a timer would let a fit-provoked resize restart
        # it across event-loop turns (visible zoom jitter); the flag keeps
        # the whole exchange inside this call instead.
        self._reprojecting = True
        try:
            self.reprojectView()
        finally:
            self._reprojecting = False

    def showEvent(self, ev):
        try:
            super().showEvent(ev)
        except RuntimeError:
            self._is_destroyed = True
            return
        if not self._is_destroyed:
            # Being (re-)shown is a visibility event, not a navigation:
            # resetting here used to wipe the gallery's AOI zoom whenever a
            # hide/show cycle (splitter churn, window state changes, macOS
            # occlusion) landed after the click.
            self.reprojectView()

    # ------------------- wheel / trackpad / pinch nav ------------------- #
    def wheelEvent(self, ev):
        if self.thumbnail or self.wheelZoomFactor in (None, 1) or not self.hasImage() or self._is_destroyed:
            return super().wheelEvent(ev)

        # Scrolling ZOOMS on every pointing device, and panning has its own
        # explicit gestures: Shift+scroll, Space+left-drag, or right-drag.
        #
        # Telling "mouse wheel" apart from "trackpad" is not achievable in
        # practice on macOS, and guessing wrong costs the user their primary
        # interaction:
        #   * A Magic Mouse has no wheel at all -- its whole shell is a touch
        #     surface, so Qt reports it as a TouchPad.
        #   * An ordinary wheel arrives through the generic "core pointer"
        #     (DeviceType.Mouse) with pixelDelta populated, because macOS fills
        #     in precise deltas for any precision-scrolling device.
        # So neither the device type nor the presence of pixelDelta identifies
        # the hardware, and both heuristics routed real zoom gestures to the pan
        # path -- where they did nothing at all at full fit. Zoom is this
        # viewer's primary interaction, so it is what scrolling always does.
        #
        # _pan_by_pixels reports whether it could actually act; when there is
        # nothing to pan we fall through to zoom rather than swallow the event.
        if ev.modifiers() & Qt.ShiftModifier:
            if self._pan_by_pixels(self._scroll_pixels(ev)):
                ev.accept()
                return

        # Zoom toward the cursor.
        delta = ev.angleDelta().y() or ev.pixelDelta().y()
        if delta == 0:
            ev.accept()
            return
        # One 120-unit wheel notch == one full wheelZoomFactor step; small
        # trackpad deltas accumulate smoothly via the fractional exponent.
        factor = self.wheelZoomFactor ** (delta / 120.0)
        self._zoom_toward(ev.position().toPoint(), factor)
        ev.accept()

    def _scroll_pixels(self, ev):
        """Pixel-space scroll delta for *ev*, synthesized when Qt omits it.

        Trackpads and Magic Mice report high-resolution pixelDelta; a classic
        notched wheel reports only angleDelta. Converting the latter lets
        Shift+scroll pan with any device rather than only the precise ones.
        """
        pixels = ev.pixelDelta()
        if not pixels.isNull():
            return pixels
        angle = ev.angleDelta()
        # 120 angle units is one wheel notch; ~50 px a notch matches the feel
        # of Qt's default wheelScrollLines for a text view.
        return QPoint(int(angle.x() / 120.0 * 50), int(angle.y() / 120.0 * 50))

    def _pan_by_pixels(self, pixel_delta):
        """Pan by a trackpad scroll delta (translate the current zoom rect).

        Returns:
            bool: True if the view actually panned. False when panning is not
            possible -- destroyed, panning disabled, a zero delta, or already
            at full fit with nothing to scroll -- so the caller can fall back
            to zooming rather than swallowing the event as a no-op.
        """
        if self._is_destroyed or not self.canPan or self.thumbnail:
            return False
        if not self.zoomStack:
            return False  # nothing to pan at full-fit
        if pixel_delta.isNull():
            return False  # e.g. a trackpad ScrollEnd carries no delta
        # pixelDelta already reflects the OS scroll direction; move the visible
        # window with the scroll, the way a scroll area does.
        return self._translate_view(-pixel_delta.x(), -pixel_delta.y())

    def _translate_view(self, dx_pixels, dy_pixels):
        """Move the visible window by a viewport-pixel delta.

        The one implementation behind drag-pan and Shift+scroll. Returns
        False only when there is nothing to translate.
        """
        if self._is_destroyed or not self.zoomStack:
            return False
        if not dx_pixels and not dy_pixels:
            return False  # a mouse move that did not move must not touch the zoom
        scene_rect = self._safe_scene_rect()
        if not scene_rect:
            return False
        try:
            scale = self.transform().m11() or 1.0
        except RuntimeError:
            self._is_destroyed = True
            return False
        dx, dy = dx_pixels / scale, dy_pixels / scale
        # The rect keeps its size - that is the zoom level - and moves from
        # the right place: see _pan_axis_origin.
        held = self.zoomStack[-1]
        view_center = self._as_shown(held, scene_rect).center()
        zr = QRectF(held)
        zr.moveCenter(QPointF(
            self._pan_axis_origin(held.center().x(), view_center.x(), dx) + dx,
            self._pan_axis_origin(held.center().y(), view_center.y(), dy) + dy))
        self.zoomStack[-1] = self._clamp_rect_to_scene(zr, scene_rect)
        self.updateViewer()
        if not self._is_destroyed:
            self._safe_emit_view_changed()
        return True

    def _zoom_toward(self, viewport_pos, factor):
        """Zoom by *factor* (>1 in, <1 out) keeping *viewport_pos* fixed."""
        if not self.canZoom or self.thumbnail or not self.hasImage() or self._is_destroyed:
            return
        if factor <= 0:
            return
        scene_rect = self._safe_scene_rect()
        if not scene_rect:
            return

        current_zr = self.zoomStack[-1] if self.zoomStack else scene_rect
        if current_zr.width() <= 0 or current_zr.height() <= 0:
            return

        if factor > 1:
            # Stop at the minimum rect size without distorting the shape.
            factor = min(factor, current_zr.width() / MIN_ZOOM_RECT_SIZE,
                         current_zr.height() / MIN_ZOOM_RECT_SIZE)
            if factor <= 1.0 + 1e-9:
                return  # already as deep as the viewer goes
            new_width = current_zr.width() / factor
            new_height = current_zr.height() / factor
        else:
            # Grow what is on screen, not the rect (see _as_shown).
            shown = self._as_shown(current_zr, scene_rect)
            new_width = shown.width() / factor
            new_height = shown.height() / factor

        # Zooming out until the whole scene is visible resets to full view.
        if factor < 1 and self._reaches_full_view(new_width, new_height, scene_rect):
            self.resetZoom()
            return

        # Keep the scene point under the cursor where it is on screen. The
        # anchor is measured against what the view really shows (the cursor
        # mapped through the view, and the centre of _as_shown) and NOT
        # against the held rect: the view shows more than the rect whenever
        # their shapes differ, so rect-relative ratios put the anchor
        # somewhere else and the image lurched on the first notch after a
        # zoom near an edge.
        cursor_scene_pos = self.mapToScene(viewport_pos)
        view_center = self._as_shown(current_zr, scene_rect).center()
        new_center = QPointF(
            cursor_scene_pos.x() + (view_center.x() - cursor_scene_pos.x()) / factor,
            cursor_scene_pos.y() + (view_center.y() - cursor_scene_pos.y()) / factor)

        new_zr = QRectF(0, 0, min(new_width, scene_rect.width()),
                        min(new_height, scene_rect.height()))
        new_zr.moveCenter(new_center)
        new_zr = self._validate_zoom_rect(self._clamp_rect_to_scene(new_zr, scene_rect))
        if not new_zr:
            self.resetZoom()
            return

        new_zr = self._as_shown(new_zr, scene_rect)
        if self.zoomStack:
            self.zoomStack[-1] = new_zr
        else:
            self.zoomStack.append(new_zr)
        self.updateViewer()
        if not self._is_destroyed:
            self._safe_emit_view_changed()

    def event(self, ev):
        """Route macOS / precision-touchpad pinch gestures to zoom."""
        try:
            if ev.type() == QEvent.Type.NativeGesture and self._handle_native_gesture(ev):
                return True
        except Exception:
            pass
        return super().event(ev)

    def _handle_native_gesture(self, ev):
        """Handle a pinch-zoom native gesture; return True if consumed.

        Best-effort: enum paths differ across bindings/platforms and many
        touchpads never emit this, so any failure is swallowed and the
        Ctrl/Cmd+scroll zoom path remains the reliable fallback.
        """
        if self._is_destroyed or self.thumbnail or not self.hasImage():
            return False
        try:
            if ev.gestureType() != Qt.NativeGestureType.ZoomNativeGesture:
                return False
            # value() is the incremental scale delta (e.g. 0.03 => +3%).
            factor = 1.0 + float(ev.value())
            self._zoom_toward(ev.position().toPoint(), factor)
            ev.accept()
            return True
        except Exception:
            return False

    # -------------------------------------------------------------------- #
    #  Everything below (mousePressEvent, ROIs, etc.) is identical to the  #
    #  original file, only whitespace touched so it fits here.             #
    # -------------------------------------------------------------------- #
    # ------------------------- mousePressEvent -------------------------- #
    @property
    def _point_capture_active(self):
        """True while at least one tool is collecting clicks."""
        return self._point_capture_anonymous or len(self._point_capture_owners) > 0

    def begin_point_capture(self, owner=None, over_items=True):
        """Route plain left clicks to leftMouseButtonPressed.

        Used by tools that need the user to click points on the image (the
        Measure tool, the Person Reference shadow trace). In the classic
        scheme the left button starts a region zoom, which consumes the press
        before the click signal is reached - while capture is active the
        press is emitted and consumed instead. Navigation keeps working so
        the user can still reach the target: wheel zoom, the zoom keys,
        right-drag pan and Space + left-drag pan. In the standard scheme the
        left button is the pan button and already reports a stationary click
        as leftMouseButtonPressed on release, so capture leaves it alone: a
        drag pans, a click places a point.

        A double click places the next point instead of resetting the zoom.

        Clicks still go out on leftMouseButtonPressed, to every listener;
        a tool collecting them checks :meth:`click_is_for` so that, with two
        tools capturing at once, each click is acted on by one of them.

        Args:
            owner: The tool asking for clicks. Each owner holds capture
                independently, so two tools open together do not release
                each other's; it is held weakly, so a tool that is destroyed
                without calling end_point_capture cannot strand the viewer
                in capture mode. None shares one anonymous hold.
            over_items: Whether a press on a movable scene item (a person
                tool handle) is this owner's click too. True for the shadow
                trace, which starts at the person's feet where the anchor
                handle sits; False for Measure, which must not take a press
                the operator meant to grab a handle with.
        """
        if owner is None:
            self._point_capture_anonymous = True
        else:
            self._point_capture_owners.add(owner)
        self._forget_capture_hold(owner)
        key = None if owner is None else weakref.ref(owner)
        self._point_capture_order.append((key, bool(over_items)))

    def end_point_capture(self, owner=None):
        """Release ``owner``'s hold; normal left-click behaviour returns once
        no tool holds capture any more. Releasing a hold that was never
        taken is harmless."""
        if owner is None:
            self._point_capture_anonymous = False
        else:
            self._point_capture_owners.discard(owner)
        self._forget_capture_hold(owner)

    def _forget_capture_hold(self, owner):
        """Drop ``owner``'s entry (and any whose owner has been destroyed)
        from the capture order."""
        kept = []
        for key, over_items in self._point_capture_order:
            if key is None:
                if owner is not None:
                    kept.append((key, over_items))
                continue
            held = key()
            if held is not None and held is not owner:
                kept.append((key, over_items))
        self._point_capture_order = kept

    def _capture_foreground(self):
        """``(owner, over_items)`` of the hold taken last that is still held,
        or None when no tool holds capture. ``owner`` is None for the
        anonymous hold."""
        for key, over_items in reversed(self._point_capture_order):
            if key is None:
                if self._point_capture_anonymous:
                    return None, over_items
                continue
            owner = key()
            if owner is not None and owner in self._point_capture_owners:
                return owner, over_items
        return None

    def click_is_for(self, owner):
        """Whether a click reported now on leftMouseButtonPressed is ``owner``'s.

        With the Measure tool open while the person tool traced a shadow,
        both were capturing and both acted on every click: each trace click
        also planted a measurement point. The tool that took capture last
        has the clicks until it lets go; the other ignores them. With no
        capture held, or only the anonymous hold, every listener's.

        Args:
            owner: The tool asking - the object it passed to
                begin_point_capture.
        """
        foreground = self._capture_foreground()
        return foreground is None or foreground[0] is None or foreground[0] is owner

    def _capture_claims_items(self):
        """Whether the tool holding capture takes presses on movable scene
        items as its clicks. False when no tool holds capture."""
        if not self._point_capture_active:
            return False
        foreground = self._capture_foreground()
        return True if foreground is None else foreground[1]

    def _capture_takes_press(self, ev):
        """Whether point capture should consume this press as a click.

        An armed AOI creation (the C key) outranks capture: the operator
        asked for the next press to draw an AOI, and taking it as a point
        instead left creation armed to ambush a later, unrelated click.
        """
        if not self._point_capture_active or ev.button() != Qt.LeftButton:
            return False
        if self._space_held and self.canPan:
            return False  # Space + drag pans in either scheme
        if self._control_scheme == 'standard' and self.panButton == Qt.LeftButton:
            return False  # drag pans; a stationary click is emitted on release
        if self._host_creating_aoi():
            return False  # the press draws the AOI the operator armed
        if not self._capture_claims_items() and self._press_is_on_movable_item(ev):
            return False  # the press grabs the handle (see _press_grabs_item)
        return True

    def _press_grabs_item(self, ev):
        """Whether a left press under point capture should drag a scene item.

        True when the tool holding capture leaves presses on movable items to
        the item (Measure) and the press is on one: the operator is grabbing
        a person tool handle, which must move rather than become a point.
        """
        return (ev.button() == Qt.LeftButton and self._point_capture_active
                and not (self._space_held and self.canPan)
                and not self._capture_claims_items()
                and self._press_is_on_movable_item(ev))

    def _host_creating_aoi(self):
        """True while the host window has AOI creation armed.

        A literal True only, like _host_claims_key: a mock host's attributes
        are all truthy.
        """
        return getattr(self.window, 'aoi_creation_mode', False) is True

    def set_control_scheme(self, scheme):
        """Apply the 'classic' or 'standard' mouse control scheme.

        classic  - left-drag = box zoom, right-drag = pan (ADIAT default)
        standard - left-drag = pan, Shift+left-drag = box zoom, plain
                   right-click = context menu (conventional image viewers)

        Thumbnail viewers keep their fixed click behaviour regardless.
        """
        if self.thumbnail:
            return
        previous = self._control_scheme
        if scheme == 'standard':
            self._control_scheme = 'standard'
            self.regionZoomButton = None
            self.panButton = Qt.LeftButton
        else:
            self._control_scheme = 'classic'
            self.regionZoomButton = Qt.LeftButton
            self.panButton = Qt.RightButton
        if self._control_scheme != previous and not self._is_destroyed:
            self.controlSchemeChanged.emit(self._control_scheme)

    def control_scheme(self):
        """The active mouse control scheme: 'classic' or 'standard'."""
        return self._control_scheme

    def _begin_region_zoom(self, ev):
        """Start a rubber-band zoom from this press."""
        self._pixelPosition = ev.position().toPoint()
        self.setDragMode(QGraphicsView.RubberBandDrag)
        super().mousePressEvent(ev)
        self._isZooming = True
        self._zoomStartButton = ev.button()
        ev.accept()

    def _finish_region_zoom(self, ev):
        """Complete the rubber-band zoom on release; tiny drags are clicks."""
        super().mouseReleaseEvent(ev)
        self._isZooming = False
        self._zoomStartButton = None
        scene_rect = self._safe_scene_rect()
        if not scene_rect:
            return
        zoomRect = self.scene.selectionArea().boundingRect().intersected(scene_rect)
        self.scene.setSelectionArea(QPainterPath())
        self.setDragMode(QGraphicsView.NoDrag)

        # tiny rubber‑band → treat as click
        if max(abs(ev.position().x() - self._pixelPosition.x()),
               abs(ev.position().y() - self._pixelPosition.y())) <= 3:
            pass
        else:
            validated_rect = self._validate_zoom_rect(zoomRect)
            if validated_rect and validated_rect != scene_rect:
                self.zoomStack.append(validated_rect)
                self._cleanup_zoom_stack()
                self.updateViewer()
                if not self._is_destroyed:
                    self._safe_emit_view_changed()
        ev.accept()

    def mousePressEvent(self, ev):
        if self._is_destroyed:
            return

        # ------------- point capture (takes precedence over every other
        # left-click behaviour while a tool is collecting clicks)
        if self._capture_takes_press(ev):
            self._capture_press_consumed = True
            scenePos = self.mapToScene(ev.position().toPoint())
            self.leftMouseButtonPressed.emit(scenePos.x(), scenePos.y(), self)
            ev.accept()
            return

        # ------------- a handle grabbed while a tool that leaves handles
        # alone is capturing: drag it, in either scheme, before the region
        # zoom or pan the left button would otherwise start.
        if self._press_grabs_item(ev):
            super().mousePressEvent(ev)
            return

        # Check if we're in AOI creation mode (via parent window)
        if (hasattr(self.window, 'aoi_creation_mode') and
            self.window.aoi_creation_mode and
                ev.button() == Qt.LeftButton):
            # Start AOI creation
            scene_pos = self.mapToScene(ev.position().toPoint())
            self.window.aoi_creation_start = scene_pos
            self.window.aoi_creation_current = scene_pos

            # Create preview circle
            pen = QPen(QColor(*self.window.settings.get('identifier_color', [255, 0, 255])))
            pen.setWidth(2)
            pen.setCosmetic(True)

            self.window.aoi_creation_preview_item = QGraphicsEllipseItem()
            self.window.aoi_creation_preview_item.setPen(pen)
            self.scene.addItem(self.window.aoi_creation_preview_item)

            ev.accept()
            return

        # ------------- standard-scheme box zoom (Shift + left-drag)
        # Must precede the modifier early-out below, which consumes every
        # modifier press.
        if (self._control_scheme == 'standard' and ev.button() == Qt.LeftButton
                and ev.modifiers() == Qt.ShiftModifier and self.canZoom
                and not self.thumbnail):
            self._begin_region_zoom(ev)
            return

        dummyMods = Qt.ShiftModifier | Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier
        if ev.modifiers() & dummyMods:
            super().mousePressEvent(ev)
            ev.accept()
            return

        # ------------- spacebar pan start (Space held + left-drag)
        # Takes precedence over region-zoom so hold-Space turns the left button
        # into a pan, then release Space to resume region-zoom.
        if (self._space_held and ev.button() == Qt.LeftButton and self.canPan):
            self._panStartPixel = ev.position().toPoint()
            self._panLastPixel = ev.position().toPoint()
            self._panStartRect = QRectF(self.zoomStack[-1]) if self.zoomStack else None
            self.setDragMode(QGraphicsView.NoDrag)
            if not self.thumbnail:
                self.viewport().setCursor(Qt.ClosedHandCursor)
            self._isPanning = True
            ev.accept()
            return

        # ------------- region zoom start
        if (self.regionZoomButton and ev.button() == self.regionZoomButton and self.canZoom):
            self._begin_region_zoom(ev)
            return

        # ------------- zoom‑out click
        if (self.zoomOutButton and ev.button() == self.zoomOutButton and self.canZoom):
            if self.zoomStack:
                self.zoomStack.pop()
                self.updateViewer()
                if not self._is_destroyed:
                    self._safe_emit_view_changed()
            ev.accept()
            return

        # ------------- pan start
        # Drag-pan by translating the zoom rect from the raw mouse delta. We do
        # NOT use ScrollHandDrag: it pans by moving the scrollbars, which are
        # disabled (see __init__) to avoid the fitInView/scrollbar lock-up.
        if (self.panButton and ev.button() == self.panButton and self.canPan):
            # Standard scheme pans with the LEFT button, which is also how
            # movable scene items (person-tool handles) are dragged. A press
            # on such an item belongs to the item, not to the pan - unless
            # the tool collecting clicks claims those presses too (the shadow
            # trace, which starts on the anchor handle). A tool that leaves
            # them to the item (Measure) was already handled above.
            if (self._control_scheme == 'standard' and not self._capture_claims_items()
                    and self._press_is_on_movable_item(ev)):
                super().mousePressEvent(ev)
                return
            self._panStartPixel = ev.position().toPoint()
            self._panLastPixel = ev.position().toPoint()
            self._panStartRect = QRectF(self.zoomStack[-1]) if self.zoomStack else None
            self.setDragMode(QGraphicsView.NoDrag)
            if not self.thumbnail:
                self.viewport().setCursor(Qt.ClosedHandCursor)
            self._isPanning = True
            ev.accept()
            return

        # ------------- standard-scheme right press: menu on no-drag release
        if (self._control_scheme == 'standard' and ev.button() == Qt.RightButton
                and not self.thumbnail):
            self._rmbPressPixel = ev.position().toPoint()
            scenePos = self.mapToScene(ev.position().toPoint())
            if not self._is_destroyed:
                self.rightMouseButtonPressed.emit(scenePos.x(), scenePos.y())
            ev.accept()
            return

        scenePos = self.mapToScene(ev.position().toPoint())
        if ev.button() == Qt.LeftButton:
            # A press on a movable scene item starts a drag of that item; it
            # is not a click on the image. Reached when a tool has switched
            # zoom and pan off (Measure), where reporting it as a click made
            # grabbing a person-tool handle also start a measurement.
            if not self._is_destroyed and not self._press_is_on_movable_item(ev):
                self.leftMouseButtonPressed.emit(scenePos.x(), scenePos.y(), self)
        elif ev.button() == Qt.MiddleButton:
            if not self._is_destroyed:
                self.middleMouseButtonPressed.emit(scenePos.x(), scenePos.y())
        elif ev.button() == Qt.RightButton:
            if not self._is_destroyed:
                self.rightMouseButtonPressed.emit(scenePos.x(), scenePos.y())

        super().mousePressEvent(ev)

    def _press_is_on_movable_item(self, ev):
        """Whether a mouse press landed on a draggable scene item.

        Such a press belongs to the item (the person-tool handles): it must
        neither start a pan nor be reported to click consumers.
        """
        item = self.itemAt(ev.position().toPoint())
        return item is not None and bool(item.flags() & QGraphicsItem.ItemIsMovable)

    # ----------------------- mouseReleaseEvent -------------------------- #
    def mouseReleaseEvent(self, ev):
        if self._is_destroyed:
            return

        # ---- point capture: the press never started a region zoom, so the
        # release must not run the zoom-finish logic against stale state.
        # Keyed on the press that was captured, not on capture still being
        # active: the click itself may have ended the capture (last point of
        # a trace), and its release still belongs to it.
        if self._capture_press_consumed and ev.button() == Qt.LeftButton:
            self._capture_press_consumed = False
            scenePos = self.mapToScene(ev.position().toPoint())
            self.leftMouseButtonReleased.emit(scenePos.x(), scenePos.y())
            ev.accept()
            return

        # Handle AOI creation completion
        if (hasattr(self.window, 'aoi_creation_mode') and
            self.window.aoi_creation_mode and
            self.window.aoi_creation_start is not None and
                ev.button() == Qt.LeftButton):

            scene_pos = self.mapToScene(ev.position().toPoint())

            # Calculate radius
            dx = scene_pos.x() - self.window.aoi_creation_start.x()
            dy = scene_pos.y() - self.window.aoi_creation_start.y()
            radius = (dx**2 + dy**2)**0.5

            # Only create AOI if radius is reasonable (at least 5 pixels)
            if radius >= 5:
                # Show confirmation dialog
                dialog = AOICreationDialog(self.window)

                if dialog.exec():
                    # User clicked Yes - create the AOI
                    center_x = int(self.window.aoi_creation_start.x())
                    center_y = int(self.window.aoi_creation_start.y())
                    self.window.aoi_controller.create_aoi_from_circle(center_x, center_y, int(radius))

            # Exit creation mode
            self.window._exit_aoi_creation_mode()

            ev.accept()
            return

        # ---- finish panning (pan-button drag OR spacebar + left-drag)
        # Runs before the region-zoom finish (a spacebar pan releases the LEFT
        # button, which would otherwise be mistaken for a region-zoom end) and
        # before the modifier early-out (a modifier pressed mid-drag must not
        # leave the pan state stale). The view was translated incrementally in
        # mouseMoveEvent, so there is nothing to reconcile.
        if self._isPanning:
            # A press-release that never really moved is a click, not a pan.
            moved = max(abs(ev.position().x() - self._panStartPixel.x()),
                        abs(ev.position().y() - self._panStartPixel.y()))
            is_click = moved <= 3 and not self._space_held and not self._is_destroyed
            if is_click:
                self._undo_click_shake()
            self._panStartRect = None

            self.setDragMode(QGraphicsView.NoDrag)
            if self.thumbnail:
                self.viewport().setCursor(Qt.ArrowCursor)
            elif self._space_held:
                self.viewport().setCursor(Qt.OpenHandCursor)
            else:
                self.viewport().setCursor(Qt.CrossCursor)
            self._cleanup_zoom_stack()
            if not self._is_destroyed:
                self._safe_emit_view_changed()
            self._isPanning = False

            if is_click:
                scenePos = self.mapToScene(ev.position().toPoint())
                if ev.button() == Qt.RightButton:
                    # Classic scheme: right button pans, so a stationary
                    # right click asks for the context menu instead.
                    self.contextMenuRequested.emit(
                        scenePos, ev.globalPosition().toPoint())
                elif (ev.button() == Qt.LeftButton
                        and self._control_scheme == 'standard'):
                    # Keep click-driven consumers working now that the left
                    # button doubles as the pan button.
                    self.leftMouseButtonPressed.emit(scenePos.x(), scenePos.y(), self)
                    self.leftMouseButtonReleased.emit(scenePos.x(), scenePos.y())
            ev.accept()
            return

        # ---- finish region zoom. Keyed on the recorded start button (not
        # regionZoomButton) so the standard scheme's Shift+left zoom finishes,
        # and checked before the modifier early-out so it still finishes while
        # Shift is held.
        if self._isZooming and ev.button() == self._zoomStartButton and self.canZoom:
            self._finish_region_zoom(ev)
            return

        # ---- standard-scheme right release: no-drag = context menu
        if (self._control_scheme == 'standard' and ev.button() == Qt.RightButton
                and self._rmbPressPixel is not None):
            press_pixel = self._rmbPressPixel
            self._rmbPressPixel = None
            scenePos = self.mapToScene(ev.position().toPoint())
            if not self._is_destroyed:
                moved = max(abs(ev.position().x() - press_pixel.x()),
                            abs(ev.position().y() - press_pixel.y()))
                if moved <= 3:
                    self.contextMenuRequested.emit(
                        scenePos, ev.globalPosition().toPoint())
                self.rightMouseButtonReleased.emit(scenePos.x(), scenePos.y())
            ev.accept()
            return

        dummyMods = Qt.ShiftModifier | Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier
        if ev.modifiers() & dummyMods:
            super().mouseReleaseEvent(ev)
            ev.accept()
            return

        scenePos = self.mapToScene(ev.position().toPoint())
        if ev.button() == Qt.LeftButton:
            if not self._is_destroyed:
                self.leftMouseButtonReleased.emit(scenePos.x(), scenePos.y())
        elif ev.button() == Qt.MiddleButton:
            if not self._is_destroyed:
                self.middleMouseButtonReleased.emit(scenePos.x(), scenePos.y())
        elif ev.button() == Qt.RightButton:
            if not self._is_destroyed:
                self.rightMouseButtonReleased.emit(scenePos.x(), scenePos.y())

        super().mouseReleaseEvent(ev)

    def _undo_click_shake(self):
        """Put back the held zoom a click's few pixels of hand shake moved.

        In the standard scheme a left click and in the classic scheme a right
        click (the context menu) go through the pan path, so the shake pans
        the view as it happens. Left there, it shifted a zoom framed on a
        target - an AOI near the edge, a Grid Review cell - and a later
        resize could take the target off screen. Only a pure translation is
        undone: a wheel zoom made while the button was down stays.
        """
        start = self._panStartRect
        if start is None or not self.zoomStack:
            return
        held = self.zoomStack[-1]
        if held == start or held.size() != start.size():
            return
        self.zoomStack[-1] = QRectF(start)
        self.updateViewer()

    # ----------------------- contextMenuEvent --------------------------- #
    def contextMenuEvent(self, ev):
        # The context menu is driven exclusively by the no-drag release logic
        # above (contextMenuRequested). Windows synthesizes a context-menu
        # event after every right release - including after a right-drag pan -
        # which would double-fire or fire after a pan. Swallow it.
        ev.accept()

    # ----------------------- mouseDoubleClickEvent ---------------------- #
    def mouseDoubleClickEvent(self, ev):
        if self._is_destroyed:
            return
        if (self.zoomOutButton and ev.button() == self.zoomOutButton and self.canZoom):
            self.resetZoom()
            ev.accept()
            return

        # ---- point capture: Qt delivers the second press of a fast pair as
        # a double click. To a tool collecting points that is simply the
        # next point - not a zoom reset that also swallows the click.
        if self._point_capture_active and ev.button() == Qt.LeftButton:
            self.mousePressEvent(ev)
            return

        scenePos = self.mapToScene(ev.position().toPoint())
        if ev.button() == Qt.LeftButton:
            # Reset is a zoom action: honour canZoom like every other one.
            if self.canZoom:
                self.resetZoom()
            if not self._is_destroyed:
                self.leftMouseButtonDoubleClicked.emit(scenePos.x(), scenePos.y())
        elif ev.button() == Qt.RightButton:
            if not self._is_destroyed:
                self.rightMouseButtonDoubleClicked.emit(scenePos.x(), scenePos.y())

        super().mouseDoubleClickEvent(ev)

    # ------------------------- mouseMoveEvent --------------------------- #
    def mouseMoveEvent(self, ev):
        if self._is_destroyed:
            return

        # Update AOI creation preview circle
        if (hasattr(self.window, 'aoi_creation_mode') and
            self.window.aoi_creation_mode and
            self.window.aoi_creation_start is not None and
                self.window.aoi_creation_preview_item is not None):

            scene_pos = self.mapToScene(ev.position().toPoint())
            self.window.aoi_creation_current = scene_pos

            # Calculate radius from start to current position
            dx = scene_pos.x() - self.window.aoi_creation_start.x()
            dy = scene_pos.y() - self.window.aoi_creation_start.y()
            radius = (dx**2 + dy**2)**0.5

            # Update preview circle
            center_x = self.window.aoi_creation_start.x()
            center_y = self.window.aoi_creation_start.y()
            self.window.aoi_creation_preview_item.setRect(
                center_x - radius,
                center_y - radius,
                radius * 2,
                radius * 2
            )

            ev.accept()
            return

        if self._isPanning and self.zoomStack:
            cur = ev.position().toPoint()
            dx = cur.x() - self._panLastPixel.x()
            dy = cur.y() - self._panLastPixel.y()
            self._panLastPixel = cur
            # Grab-drag: the content follows the cursor, so the view window
            # (zoom rect) moves opposite to the mouse.
            self._translate_view(-dx, -dy)

        scenePos = self.mapToScene(ev.position().toPoint())
        scene_rect = self._safe_scene_rect()
        if scene_rect and scene_rect.contains(scenePos):
            x = int(round(scenePos.x() - 0.5))
            y = int(round(scenePos.y() - 0.5))
            if not self._is_destroyed:
                self.mousePositionOnImageChanged.emit(QPoint(x, y))
        else:
            if not self._is_destroyed:
                self.mousePositionOnImageChanged.emit(QPoint(-1, -1))

        super().mouseMoveEvent(ev)

    # ------------------------- cursor helpers --------------------------- #
    def enterEvent(self, ev):
        if self._is_destroyed:
            return
        if not self.thumbnail:
            self.setCursor(Qt.CrossCursor)

    def leaveEvent(self, ev):
        if self._is_destroyed:
            return
        self.setCursor(Qt.ArrowCursor)

    # ===================================================================== #
    #  ROI helpers                                                           #
    # ===================================================================== #
    def addROIs(self, rois):
        if self._is_destroyed:
            return
        for roi in rois:
            self.scene.addItem(roi)
            self.ROIs.append(roi)

    def deleteROIs(self, rois):
        if self._is_destroyed:
            return
        for roi in rois:
            self.scene.removeItem(roi)
            self.ROIs.remove(roi)
            del roi

    def clearROIs(self):
        if self._is_destroyed:
            return
        for roi in self.ROIs:
            self.scene.removeItem(roi)
        self.ROIs.clear()

    def roiClicked(self, roi):
        if self._is_destroyed:
            return
        try:
            idx = self.ROIs.index(roi)
            if not self._is_destroyed:
                self.roiSelected.emit(idx)
        except ValueError:
            pass

    def setROIsAreMovable(self, movable: bool):
        if self._is_destroyed:
            return
        flag = QGraphicsItem.ItemIsMovable
        for roi in self.ROIs:
            roi.setFlag(flag, movable)

    def addSpots(self, xy_iterable, radius):
        if self._is_destroyed:
            return
        for x, y in xy_iterable:
            spot = EllipseROI(self)
            spot.setRect(x - radius, y - radius, 2 * radius, 2 * radius)
            self.scene.addItem(spot)
            self.ROIs.append(spot)

    # -------------------------------------------------------------------- #
    #  ROI item classes (unchanged)                                         #
    # -------------------------------------------------------------------- #


class _BaseROIItem:
    def __init__(self, pen_color, viewer):
        super().__init__()
        self._viewer = viewer
        pen = QPen(pen_color)
        pen.setCosmetic(True)
        self.setPen(pen)
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)

    def mousePressEvent(self, ev):
        super().mousePressEvent(ev)
        if ev.button() == Qt.LeftButton and not getattr(self._viewer, '_is_destroyed', True):
            self._viewer.roiClicked(self)


class EllipseROI(QGraphicsEllipseItem, _BaseROIItem):
    def __init__(self, viewer):
        QGraphicsEllipseItem.__init__(self)
        _BaseROIItem.__init__(self, Qt.yellow, viewer)


class RectROI(QGraphicsRectItem, _BaseROIItem):
    def __init__(self, viewer):
        QGraphicsRectItem.__init__(self)
        _BaseROIItem.__init__(self, Qt.yellow, viewer)


class LineROI(QGraphicsLineItem, _BaseROIItem):
    def __init__(self, viewer):
        QGraphicsLineItem.__init__(self)
        _BaseROIItem.__init__(self, Qt.yellow, viewer)


class PolygonROI(QGraphicsPolygonItem, _BaseROIItem):
    def __init__(self, viewer):
        QGraphicsPolygonItem.__init__(self)
        _BaseROIItem.__init__(self, Qt.yellow, viewer)
