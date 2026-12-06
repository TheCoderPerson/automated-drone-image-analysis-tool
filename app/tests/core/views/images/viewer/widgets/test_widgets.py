"""
Comprehensive tests for viewer widgets.

Tests QtImageViewer, OverlayWidget, ScaleBarWidget, GPSMapView, etc.
"""

import pytest
import numpy as np
from unittest.mock import patch, MagicMock
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPointF, QRectF, QEvent, QObject, Qt
from PySide6.QtGui import QPixmap

from core.views.images.viewer.widgets.QtImageViewer import QtImageViewer
from core.views.images.viewer.widgets.OverlayWidget import OverlayWidget
from core.views.images.viewer.widgets.ScaleBarWidget import ScaleBarWidget
from core.views.images.viewer.widgets.GPSMapView import GPSMapView
from core.views.images.viewer.widgets.MapTileLoader import MapTileLoader
from core.views.images.viewer.widgets.ThermalHistogramChart import ThermalHistogramChart
from core.views.images.viewer.widgets.ThermalRangeSlider import ThermalRangeSlider


@pytest.fixture(scope='session')
def app():
    """Create QApplication for widget tests."""
    return QApplication.instance() or QApplication([])


def test_qt_image_viewer_initialization(app):
    """Test QtImageViewer initialization."""
    # QtImageViewer requires window parameter
    mock_window = MagicMock()
    viewer = QtImageViewer(mock_window)
    assert viewer is not None


def test_overlay_widget_initialization(app):
    """Test OverlayWidget initialization."""
    # OverlayWidget requires main_image_widget, scale_bar_widget, and theme
    mock_window = MagicMock()
    main_image_widget = QtImageViewer(mock_window)
    scale_bar_widget = ScaleBarWidget()
    widget = OverlayWidget(main_image_widget, scale_bar_widget, 'Dark')
    assert widget is not None


def test_scale_bar_widget_initialization(app):
    """Test ScaleBarWidget initialization."""
    widget = ScaleBarWidget()
    assert widget is not None


def test_scale_bar_widget_update(app):
    """Test ScaleBarWidget update functionality."""
    widget = ScaleBarWidget()

    # ScaleBarWidget uses setLabel() method, not update_scale_bar
    widget.setLabel("5.0 m")
    assert widget is not None


def test_gps_map_view_initialization(app):
    """Test GPSMapView initialization."""
    view = GPSMapView()
    assert view is not None


def test_map_tile_loader_initialization(app):
    """Test MapTileLoader initialization."""
    loader = MapTileLoader()
    assert loader is not None


def test_thermal_histogram_chart_initialization(app):
    """Test ThermalHistogramChart initialization."""
    chart = ThermalHistogramChart()
    assert chart is not None


def test_thermal_histogram_chart_view_range_updates(app):
    """Histogram chart should support independent x-axis zoom ranges."""
    chart = ThermalHistogramChart()
    chart.set_histogram_data(
        {
            'bin_edges': np.array([10.0, 11.0, 12.0, 13.0], dtype=np.float32),
            'bin_centers': np.array([10.5, 11.5, 12.5], dtype=np.float32),
            'counts': np.array([2, 4, 1], dtype=np.int32),
            'anomaly_counts': np.array([0, 2, 1], dtype=np.int32),
            'min_temperature': 10.0,
            'max_temperature': 13.0,
            'total_pixels': 7,
            'anomaly_pixels': 3,
        }
    )

    chart.set_view_range(11.0, 12.5)
    assert chart.view_range() == (11.0, 12.5)

    chart.reset_view_range()
    assert chart.view_range() == (10.0, 13.0)


def test_thermal_histogram_chart_zoom_around_temperature(app):
    """Wheel-zoom helper should zoom around the requested temperature anchor."""
    chart = ThermalHistogramChart()
    chart.set_histogram_data(
        {
            'bin_edges': np.array([10.0, 11.0, 12.0, 13.0], dtype=np.float32),
            'bin_centers': np.array([10.5, 11.5, 12.5], dtype=np.float32),
            'counts': np.array([2, 4, 1], dtype=np.int32),
            'anomaly_counts': np.array([0, 2, 1], dtype=np.int32),
            'min_temperature': 10.0,
            'max_temperature': 13.0,
            'total_pixels': 7,
            'anomaly_pixels': 3,
        }
    )

    chart.zoom_around_temperature(11.5, zoom_in=True)
    zoomed_min, zoomed_max = chart.view_range()
    assert zoomed_min > 10.0
    assert zoomed_max < 13.0
    assert zoomed_min <= 11.5 <= zoomed_max

    chart.zoom_around_temperature(11.5, zoom_in=False)
    reset_min, reset_max = chart.view_range()
    assert reset_min <= zoomed_min
    assert reset_max >= zoomed_max


def test_thermal_histogram_chart_overlay_count_modes(app):
    """Overlay height should be configurable between full-bin and anomaly-count modes."""
    counts = np.array([10, 20, 30], dtype=np.int32)
    anomaly_counts = np.array([1, 4, 2], dtype=np.int32)

    assert ThermalHistogramChart._overlay_count_for_index(1, counts, anomaly_counts, 'full_bin') == 20.0
    assert ThermalHistogramChart._overlay_count_for_index(1, counts, anomaly_counts, 'anomaly_count') == 4.0


def test_thermal_histogram_chart_sparse_aoi_bar_stays_visible(app):
    """AOI overlay bars in sparse bins should clamp to a minimum height, not vanish."""
    chart = ThermalHistogramChart()
    chart.resize(600, 300)
    chart.set_histogram_data(
        {
            'bin_edges': np.array([10.0, 11.0, 12.0, 13.0], dtype=np.float32),
            'bin_centers': np.array([10.5, 11.5, 12.5], dtype=np.float32),
            'counts': np.array([1, 100000, 3], dtype=np.int32),
            'anomaly_counts': np.array([1, 0, 0], dtype=np.int32),
            'min_temperature': 10.0,
            'max_temperature': 13.0,
            'total_pixels': 100004,
            'anomaly_pixels': 1,
        }
    )
    plot_rect = chart._plot_rect()
    max_count = chart._max_visible_count()

    # Without clamping, a 1-in-100k bin is sub-pixel and disappears.
    unclamped = chart._bar_rect_for_index(0, 1.0, max_count, plot_rect, width_ratio=0.55)
    assert unclamped.isEmpty()

    clamped = chart._bar_rect_for_index(
        0, 1.0, max_count, plot_rect,
        width_ratio=0.55,
        min_height=ThermalHistogramChart.MIN_AOI_BAR_HEIGHT
    )
    assert not clamped.isEmpty()
    assert clamped.height() >= ThermalHistogramChart.MIN_AOI_BAR_HEIGHT

    # Bins outside the zoomed view range must still be culled.
    chart.set_view_range(11.0, 13.0)
    off_screen = chart._bar_rect_for_index(
        0, 1.0, max_count, plot_rect,
        width_ratio=0.55,
        min_height=ThermalHistogramChart.MIN_AOI_BAR_HEIGHT
    )
    assert off_screen.isEmpty()


# --------------------------------------------------------------------------- #
#  Wheel-zoom freeze regression: the per-tick overlay/refit paths must not    #
#  feed the resize -> fitInView -> emit -> re-layout -> resize livelock.      #
# --------------------------------------------------------------------------- #

class _EventCounter(QObject):
    """Counts deliveries of a single event type to the filtered object."""

    def __init__(self, event_type):
        super().__init__()
        self.event_type = event_type
        self.count = 0

    def eventFilter(self, obj, event):
        if event.type() == self.event_type:
            self.count += 1
        return False


def _viewer_with_image(qtbot, width=400, height=300):
    viewer = QtImageViewer(MagicMock())
    qtbot.addWidget(viewer)
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.darkGray)
    viewer.setImage(pixmap)
    return viewer


GSD_MESSAGES = {"Estimated Average GSD": "3.2cm/px"}


def test_zoom_tick_path_posts_no_layout_request(app, qtbot):
    """Regression: zoom/pan emissions must not invalidate viewport layout.

    _place_overlay used to call adjustSize()+updateGeometry() on every
    viewChanged/zoomChanged emission; updateGeometry() posts a LayoutRequest
    to the viewport, which re-runs QAbstractScrollArea layout and can resize
    the view, refit, and re-emit — an event-loop livelock that froze the app
    during wheel zoom.
    """
    viewer = _viewer_with_image(qtbot)
    scale_bar = ScaleBarWidget()
    overlay = OverlayWidget(viewer, scale_bar, 'Dark')
    viewer.show()
    qtbot.waitExposed(viewer)

    # Drive the one-time content transitions (scale bar appears) first.
    overlay.update_scale_bar(2.0, GSD_MESSAGES, 'm')
    QApplication.processEvents()

    counter = _EventCounter(QEvent.LayoutRequest)
    viewer.viewport().installEventFilter(counter)
    try:
        for _ in range(25):
            viewer.viewChanged.emit()
            viewer.zoomChanged.emit(2.0)
            overlay.update_scale_bar(2.0, GSD_MESSAGES, 'm')
        QApplication.processEvents()
    finally:
        viewer.viewport().removeEventFilter(counter)

    assert counter.count == 0


def test_resize_refits_synchronously(app, qtbot):
    """Regression (zoom jitter): resizeEvent must refit synchronously.

    Deferring the refit to a timer lets a resize that the fit itself provokes
    restart the timer and drive a resize<->fit oscillation across event-loop
    turns — visible as the view jittering in and out at the one-click zoom
    threshold. The refit runs inside resizeEvent, through reprojectView (the
    one geometry policy), for a held zoom and an un-zoomed view alike.
    """
    from PySide6.QtGui import QResizeEvent
    from PySide6.QtCore import QSize

    viewer = _viewer_with_image(qtbot)
    viewer.show()
    qtbot.waitExposed(viewer)
    qtbot.wait(30)

    calls = []
    viewer.reprojectView = lambda *a, **k: calls.append(1)

    ev = QResizeEvent(QSize(viewer.width() + 40, viewer.height() + 20), viewer.size())
    viewer.resizeEvent(ev)

    assert calls == [1], "resizeEvent must refit synchronously (no deferred timer)"


def test_resize_refits_a_held_zoom_synchronously(app, qtbot):
    """The held-zoom half of the same guarantee, observed on the view itself."""
    from PySide6.QtGui import QResizeEvent
    from PySide6.QtCore import QSize

    viewer = _viewer_with_image(qtbot)
    viewer.show()
    qtbot.waitExposed(viewer)
    viewer.zoomToArea((200, 150), 4)
    held_rect = QRectF(viewer.zoomStack[-1])

    fits = []
    real_fit = viewer.fitInView
    viewer.fitInView = lambda rect, mode: (fits.append(QRectF(rect)), real_fit(rect, mode))

    ev = QResizeEvent(QSize(viewer.width() + 40, viewer.height() + 20), viewer.size())
    viewer.resizeEvent(ev)

    assert fits == [held_rect], "the held zoom must be re-applied inside resizeEvent"


def test_show_event_preserves_held_zoom(app, qtbot):
    """Regression (field: gallery AOI zoom wiped): show is not a navigation.

    A hide/show cycle (splitter churn, window state changes, macOS occlusion)
    used to resetZoom unconditionally, discarding a zoom the gallery click
    had just applied — at whatever late moment the cycle landed. A held zoom
    must be re-projected on show, not discarded; only an un-zoomed view is
    fit to the viewport.
    """
    viewer = _viewer_with_image(qtbot)
    viewer.show()
    qtbot.waitExposed(viewer)

    viewer.zoomToArea((200, 150), 6)
    assert len(viewer.zoomStack) == 1
    held_rect = viewer.zoomStack[-1]

    viewer.hide()
    viewer.show()

    assert viewer.zoomStack, "show wiped the held zoom"
    assert viewer.zoomStack[-1] == held_rect


def test_show_event_still_fits_unzoomed_view(app, qtbot):
    """The fit-on-show behavior is unchanged when no zoom is held."""
    viewer = _viewer_with_image(qtbot)
    viewer.show()
    qtbot.waitExposed(viewer)
    assert viewer.zoomStack == []

    viewer.hide()
    viewer.show()

    assert viewer.zoomStack == []  # still un-zoomed, fit path ran without error


def test_reproject_view_preserves_held_zoom(app, qtbot):
    """reprojectView owns the geometry-event policy: a held zoom is
    re-applied to the viewport, never discarded. Every geometry/visibility
    handler (showEvent, Viewer.resizeEvent, the splitter path) delegates
    here, so this is the single pin for all of them."""
    viewer = _viewer_with_image(qtbot)
    viewer.show()
    qtbot.waitExposed(viewer)

    viewer.zoomToArea((200, 150), 6)
    held_rect = viewer.zoomStack[-1]

    viewer.resize(viewer.width() + 60, viewer.height() + 40)
    viewer.reprojectView()

    assert viewer.zoomStack == [held_rect]


def test_reproject_view_fits_unzoomed_view(app, qtbot):
    """Without a held zoom, reprojectView fits the image (resetZoom path)."""
    viewer = _viewer_with_image(qtbot)
    viewer.show()
    qtbot.waitExposed(viewer)
    assert viewer.zoomStack == []

    viewer.reprojectView()

    assert viewer.zoomStack == []  # fit ran, no zoom invented


def test_scrollbars_disabled(app, qtbot):
    """Regression (hard lock): the main viewer must disable both scrollbars.

    With ScrollBarAsNeeded, fitInView on a zoomed sub-rect makes the scene
    overflow -> a scrollbar appears -> the viewport shrinks -> resizeEvent ->
    updateViewer -> fitInView flips it back, oscillating forever inside Qt's
    C++ layout (GUI hard-lock at the one-click zoom threshold). Turning the
    bars off removes the toggle entirely; panning does not need them (drag-pan
    translates the zoom rect from the raw mouse delta).
    """
    viewer = _viewer_with_image(qtbot)
    assert viewer.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff
    assert viewer.verticalScrollBarPolicy() == Qt.ScrollBarAlwaysOff


def test_drag_pan_translates_zoom_rect_without_scrollbars(app, qtbot):
    """Right-button drag pans by translating the zoom rect (no scrollbars).

    Since the fix disables scrollbars, panning must not rely on ScrollHandDrag.
    Dragging right reveals content to the left, so the zoom rect moves left,
    and its size (zoom level) stays constant.
    """
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtCore import QEvent

    win = MagicMock()
    win.aoi_creation_mode = False
    viewer = QtImageViewer(win)
    qtbot.addWidget(viewer)
    pm = QPixmap(4000, 3000)
    pm.fill(Qt.darkGray)
    viewer.setImage(pm)
    viewer.resize(600, 400)
    viewer.show()
    qtbot.waitExposed(viewer)
    qtbot.wait(20)

    viewer.zoomToArea((2000, 1500), 4)
    assert viewer.zoomStack, "zoomToArea should push a zoom rect"
    before = QRectF(viewer.zoomStack[-1])

    def _ev(kind, x, y, button, buttons):
        return QMouseEvent(kind, QPointF(x, y), QPointF(x, y),
                           button, buttons, Qt.NoModifier)

    viewer.mousePressEvent(_ev(QEvent.MouseButtonPress, 300, 200,
                               Qt.RightButton, Qt.RightButton))
    assert viewer._isPanning
    viewer.mouseMoveEvent(_ev(QEvent.MouseMove, 360, 200,
                              Qt.NoButton, Qt.RightButton))   # drag right
    viewer.mouseReleaseEvent(_ev(QEvent.MouseButtonRelease, 360, 200,
                                 Qt.RightButton, Qt.NoButton))
    assert not viewer._isPanning

    after = viewer.zoomStack[-1]
    assert after.left() < before.left(), "drag-right must move the zoom rect left"
    assert abs(after.width() - before.width()) < 1e-6, "pan must not change zoom"
    assert abs(after.height() - before.height()) < 1e-6


# --------------------------------------------------------------------------- #
#  Scroll routing: scrolling ZOOMS on every device; Shift+scroll pans.         #
#                                                                             #
#  Device sniffing cannot work here. A Magic Mouse has no wheel — its shell is #
#  a touch surface, so Qt reports it as a TouchPad — while an ordinary wheel   #
#  arrives on the generic "core pointer" (DeviceType.Mouse) with pixelDelta    #
#  populated, because macOS fills precise deltas for any precision-scrolling   #
#  device. Neither the device type nor the presence of pixelDelta identifies   #
#  the hardware, and both heuristics sent real zoom gestures to the pan path,  #
#  where they did nothing at all at full fit.                                 #
# --------------------------------------------------------------------------- #

def _wheel_event(pos, pixel_delta, angle_delta, modifier=Qt.NoModifier,
                 device=None, phase=Qt.NoScrollPhase):
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtCore import QPoint
    p = QPointF(*pos)
    if device is None:
        return QWheelEvent(p, p, QPoint(*pixel_delta), QPoint(*angle_delta),
                           Qt.NoButton, modifier, phase, False)
    return QWheelEvent(p, p, QPoint(*pixel_delta), QPoint(*angle_delta),
                       Qt.NoButton, modifier, phase, False,
                       Qt.MouseEventNotSynthesized, device)


#: Strong reference to the synthetic trackpad device, cached for the module's
#: lifetime. QWheelEvent stores only a raw `const QPointingDevice *`, so a
#: device created per-call would be garbage-collected while the event still
#: points at it and ev.device().type() would read freed memory (a hard
#: segfault, not a catchable exception). Qt owns the real devices for the
#: process lifetime, so this only bites synthetic test events.
_TOUCHPAD_DEVICE = None


def _touchpad_device():
    """A device Qt reports as a real trackpad (what Windows/Linux deliver)."""
    global _TOUCHPAD_DEVICE
    if _TOUCHPAD_DEVICE is None:
        from PySide6.QtGui import QPointingDevice, QInputDevice
        _TOUCHPAD_DEVICE = QPointingDevice(
            "test trackpad", 4242,
            QInputDevice.DeviceType.TouchPad,
            QPointingDevice.PointerType.Finger,
            QInputDevice.Capability.Position | QInputDevice.Capability.Scroll,
            5, 0,
        )
    return _TOUCHPAD_DEVICE


def _zoomed_viewer(qtbot):
    viewer = _viewer_with_image(qtbot, 4000, 3000)
    viewer.resize(600, 400)
    viewer.show()
    qtbot.waitExposed(viewer)
    qtbot.wait(20)
    return viewer


def test_mouse_wheel_zooms(app, qtbot):
    viewer = _zoomed_viewer(qtbot)
    assert not viewer.zoomStack
    # Mouse wheel: angleDelta only, no pixelDelta -> zoom in.
    viewer.wheelEvent(_wheel_event((300, 200), (0, 0), (0, 120)))
    assert viewer.zoomStack, "mouse wheel up should zoom in"
    assert viewer.zoomStack[-1].width() < viewer.sceneRect().width()


def test_magic_mouse_scroll_zooms_while_already_zoomed(app, qtbot):
    """Regression: a Magic Mouse is reported as a TouchPad, and must still zoom.

    It has no wheel — the whole shell is a touch surface — so a device-type
    check classified it as a trackpad and panned instead of zooming. At full
    fit that was a dead gesture; once zoomed it scrolled the image around.
    """
    viewer = _zoomed_viewer(qtbot)
    viewer.zoomToArea((2000, 1500), 4)
    before_w = viewer.zoomStack[-1].width()
    viewer.wheelEvent(_wheel_event((300, 200), (0, 40), (0, 120),
                                   device=_touchpad_device(),
                                   phase=Qt.ScrollUpdate))
    assert viewer.zoomStack[-1].width() < before_w, \
        "scrolling up on a Magic Mouse / trackpad must zoom in, not pan"


def test_ctrl_scroll_zooms(app, qtbot):
    viewer = _zoomed_viewer(qtbot)
    viewer.zoomToArea((2000, 1500), 4)
    before_w = viewer.zoomStack[-1].width()
    viewer.wheelEvent(_wheel_event((300, 200), (0, 40), (0, 120), Qt.ControlModifier,
                                   device=_touchpad_device(),
                                   phase=Qt.ScrollUpdate))
    assert viewer.zoomStack[-1].width() < before_w, "Ctrl+scroll should zoom in"


def test_macos_precision_wheel_zooms_not_pans(app, qtbot):
    """Regression: macOS wheel events carry pixelDelta AND report as a Mouse.

    Qt's Cocoa backend delivers scroll events through the generic "core
    pointer" (DeviceType.Mouse) and populates pixelDelta for any precision-
    scrolling device, so treating a non-null pixelDelta as "trackpad" routed
    every macOS wheel notch to a pan that is a no-op at full fit.
    """
    viewer = _zoomed_viewer(qtbot)
    assert not viewer.zoomStack
    ev = _wheel_event((300, 200), (0, 40), (0, 120))
    from PySide6.QtGui import QInputDevice
    assert ev.device().type() != QInputDevice.DeviceType.TouchPad, \
        "macOS wheel events are not reported as a TouchPad — half of the bug"
    viewer.wheelEvent(ev)
    assert viewer.zoomStack, "a macOS mouse wheel must zoom, not pan"
    assert viewer.zoomStack[-1].width() < viewer.sceneRect().width()


def test_shift_scroll_pans(app, qtbot):
    """Panning is an explicit gesture now: Shift+scroll."""
    viewer = _zoomed_viewer(qtbot)
    viewer.zoomToArea((2000, 1500), 4)
    before = QRectF(viewer.zoomStack[-1])
    viewer.wheelEvent(_wheel_event((300, 200), (40, 0), (0, 0), Qt.ShiftModifier,
                                   device=_touchpad_device(),
                                   phase=Qt.ScrollUpdate))
    after = viewer.zoomStack[-1]
    assert after.left() < before.left(), "Shift+scroll should pan"
    assert abs(after.width() - before.width()) < 1e-6, "pan must not change zoom"


def test_shift_wheel_pans_with_angle_delta_only(app, qtbot):
    """A notched wheel reports no pixelDelta; Shift+wheel must still pan."""
    viewer = _zoomed_viewer(qtbot)
    viewer.zoomToArea((2000, 1500), 4)
    before = QRectF(viewer.zoomStack[-1])
    viewer.wheelEvent(_wheel_event((300, 200), (0, 0), (0, 120), Qt.ShiftModifier))
    after = viewer.zoomStack[-1]
    assert after.top() < before.top(), "Shift+wheel up should pan up"
    assert abs(after.height() - before.height()) < 1e-6, "pan must not change zoom"


def test_shift_scroll_at_full_fit_falls_through_to_zoom(app, qtbot):
    """A pan that cannot happen must not be swallowed as a no-op.

    At full fit there is no zoom rect to translate, so panning is impossible.
    """
    viewer = _zoomed_viewer(qtbot)
    assert not viewer.zoomStack, "viewer starts at full fit"
    viewer.wheelEvent(_wheel_event((300, 200), (0, 40), (0, 120), Qt.ShiftModifier,
                                   device=_touchpad_device(),
                                   phase=Qt.ScrollUpdate))
    assert viewer.zoomStack, "scroll at full fit should zoom rather than do nothing"


def test_scroll_end_with_zero_delta_is_harmless(app, qtbot):
    """A ScrollEnd carries no delta; it must neither pan nor zoom."""
    viewer = _zoomed_viewer(qtbot)
    viewer.zoomToArea((2000, 1500), 4)
    before = QRectF(viewer.zoomStack[-1])
    for modifier in (Qt.NoModifier, Qt.ShiftModifier):
        viewer.wheelEvent(_wheel_event((300, 200), (0, 0), (0, 0), modifier,
                                       device=_touchpad_device(),
                                       phase=Qt.ScrollEnd))
    after = viewer.zoomStack[-1]
    assert abs(after.width() - before.width()) < 1e-6
    assert abs(after.left() - before.left()) < 1e-6


# --------------------------------------------------------------------------- #
#  Spacebar pan (Photoshop/Figma fallback): hold Space + left-drag pans;       #
#  without Space the left button still does region-zoom. Works on any device.  #
# --------------------------------------------------------------------------- #

def _mouse_event(kind, x, y, button, buttons):
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtCore import QEvent
    p = QPointF(x, y)
    return QMouseEvent(kind, p, p, button, buttons, Qt.NoModifier)


def test_spacebar_left_drag_pans(app, qtbot):
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtCore import QEvent

    win = MagicMock()
    win.aoi_creation_mode = False
    viewer = QtImageViewer(win)
    qtbot.addWidget(viewer)
    pm = QPixmap(4000, 3000)
    pm.fill(Qt.darkGray)
    viewer.setImage(pm)
    viewer.resize(600, 400)
    viewer.show()
    qtbot.waitExposed(viewer)
    qtbot.wait(20)
    viewer.zoomToArea((2000, 1500), 4)
    before = QRectF(viewer.zoomStack[-1])

    viewer.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Space, Qt.NoModifier))
    assert viewer._space_held

    viewer.mousePressEvent(_mouse_event(QEvent.MouseButtonPress, 300, 200,
                                        Qt.LeftButton, Qt.LeftButton))
    assert viewer._isPanning, "Space + left press should pan, not region-zoom"
    viewer.mouseMoveEvent(_mouse_event(QEvent.MouseMove, 360, 200,
                                       Qt.NoButton, Qt.LeftButton))
    viewer.mouseReleaseEvent(_mouse_event(QEvent.MouseButtonRelease, 360, 200,
                                          Qt.LeftButton, Qt.NoButton))
    assert not viewer._isPanning

    after = viewer.zoomStack[-1]
    assert after.left() < before.left(), "Space+drag-right must pan left"
    assert abs(after.width() - before.width()) < 1e-6, "pan must not change zoom"

    viewer.keyReleaseEvent(QKeyEvent(QEvent.KeyRelease, Qt.Key_Space, Qt.NoModifier))
    assert not viewer._space_held


def test_left_drag_without_space_does_not_pan(app, qtbot):
    from PySide6.QtCore import QEvent

    win = MagicMock()
    win.aoi_creation_mode = False
    viewer = QtImageViewer(win)
    qtbot.addWidget(viewer)
    pm = QPixmap(4000, 3000)
    pm.fill(Qt.darkGray)
    viewer.setImage(pm)
    viewer.resize(600, 400)
    viewer.show()
    qtbot.waitExposed(viewer)
    qtbot.wait(20)
    viewer.zoomToArea((2000, 1500), 4)

    viewer.mousePressEvent(_mouse_event(QEvent.MouseButtonPress, 300, 200,
                                        Qt.LeftButton, Qt.LeftButton))
    assert not viewer._isPanning, "left-drag without Space must not pan (region-zoom)"
    viewer.mouseReleaseEvent(_mouse_event(QEvent.MouseButtonRelease, 300, 200,
                                          Qt.LeftButton, Qt.NoButton))


def test_focus_out_resets_space_state(app, qtbot):
    from PySide6.QtGui import QKeyEvent, QFocusEvent
    from PySide6.QtCore import QEvent

    viewer = _viewer_with_image(qtbot)
    viewer.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Space, Qt.NoModifier))
    assert viewer._space_held
    viewer.focusOutEvent(QFocusEvent(QEvent.FocusOut))
    assert not viewer._space_held, "losing focus must not strand the viewer in pan mode"


def test_recursion_guard_blocks_reentrant_refit(app, qtbot):
    """The guard must absorb a fit-provoked resize so it cannot oscillate.

    While _recursion_guard is set (updateViewer already running), a re-entrant
    updateViewer — e.g. from a scrollbar-toggle resizeEvent fired inside
    fitInView — must be a no-op and never reach fitInView again.
    """
    viewer = _viewer_with_image(qtbot)
    viewer.show()
    qtbot.waitExposed(viewer)
    qtbot.wait(30)

    fit_calls = []
    viewer.fitInView = lambda rect, mode: fit_calls.append(1)

    viewer._recursion_guard = True
    viewer.updateViewer()

    assert fit_calls == [], "updateViewer must no-op while the recursion guard is set"


def test_place_overlay_only_moves_and_raises(app, qtbot):
    """_place_overlay must not resize the overlay on the per-tick path."""
    viewer = _viewer_with_image(qtbot)
    scale_bar = ScaleBarWidget()
    overlay = OverlayWidget(viewer, scale_bar, 'Dark')
    viewer.show()
    qtbot.waitExposed(viewer)
    overlay.update_scale_bar(2.0, GSD_MESSAGES, 'm')
    QApplication.processEvents()

    size_before = overlay.size()
    for _ in range(10):
        overlay._place_overlay()
    assert overlay.size() == size_before


def test_scale_bar_visibility_flip_resizes_overlay(app, qtbot):
    """Overlay size must track scale-bar visibility flips (and only flips)."""
    viewer = _viewer_with_image(qtbot)
    scale_bar = ScaleBarWidget()
    overlay = OverlayWidget(viewer, scale_bar, 'Dark')

    overlay.adjustSize()
    width_without_bar = overlay.width()

    overlay._set_scale_bar_visible(True)
    width_with_bar = overlay.width()
    assert width_with_bar > width_without_bar

    # Same-state call must be a no-op.
    overlay._set_scale_bar_visible(True)
    assert overlay.width() == width_with_bar

    overlay._set_scale_bar_visible(False)
    assert overlay.width() < width_with_bar


def test_scale_bar_flip_detected_while_overlay_hidden(app, qtbot):
    """Flip detection must use the explicit flag, not effective visibility.

    While the overlay is auto-hidden, isVisible() is False for the scale bar
    regardless of its own state; a naive check would miss the hide flip and
    leave a stale scale bar armed for the next show.
    """
    viewer = _viewer_with_image(qtbot)
    scale_bar = ScaleBarWidget()
    overlay = OverlayWidget(viewer, scale_bar, 'Dark')
    overlay.hide()

    overlay._set_scale_bar_visible(True)
    assert not scale_bar.isHidden()

    overlay._set_scale_bar_visible(False)
    assert scale_bar.isHidden()


# --------------------------------------------------------------------------- #
#  Freeze regression: the GPS zoom-FOV redraw runs on the GUI thread for every #
#  viewChanged (pan/zoom). Its per-edge terrain refinement must use cached     #
#  tiles only, so a cache miss falls back to flat instantly instead of         #
#  blocking on a network download.                                            #
# --------------------------------------------------------------------------- #

def test_zoom_fov_terrain_lookup_is_offline_only(app, monkeypatch):
    import core.views.images.viewer.widgets.GPSMapView as gpsmod
    from core.services.image.FootprintService import FootprintCamera, FootprintPlan
    from core.services.terrain.TerrainService import ElevationResult

    view = GPSMapView()
    camera = FootprintCamera(lat=38.0, lon=-121.0, width=4000, height=3000, focal_mm=8.8,
                             sensor_w_mm=13.2, sensor_h_mm=8.8, pitch_deg=-90.0, yaw_deg=90.0)
    view._fov_cache = {
        'mode': 'raycast',
        'gsd_m': 0.05,
        'width': 4000,
        'height': 3000,
        'bearing': 90.0,
        'image_lat': 38.0,
        'image_lon': -121.0,
        'has_raycast': True,
        'terrain_res_m': 38.0,
        'plan': FootprintPlan(image_path='a.jpg', camera=camera, reported_agl_m=100.0,
                              absolute_alt_m=200.0, geoid_corrected_alt_m=200.0),
    }

    calls = []

    class _RecordingTerrain:
        enabled = True

        def get_elevation(self, lat, lon, offline_only=False):
            calls.append(offline_only)
            return ElevationResult(
                elevation_m=50.0, source='terrain', geoid_undulation_m=None,
                provider='test', zoom_level=12, resolution_m=38, from_cache=True,
            )

    monkeypatch.setattr(gpsmod, '_get_terrain_service', lambda: _RecordingTerrain())
    monkeypatch.setattr(gpsmod.AOIService, '_calculate_ground_position',
                        staticmethod(lambda *a, **k: (38.0, -121.0)))
    monkeypatch.setattr(view, '_use_terrain_enabled', lambda: True)
    monkeypatch.setattr(gpsmod.FootprintService, 'edge_pixels', lambda *a, **k: [(0, 0)])
    monkeypatch.setattr(view, 'lat_lon_to_scene', lambda lat, lon: QPointF(0.0, 0.0))
    monkeypatch.setattr(view, '_add_zoom_fov_polygon', lambda *a, **k: None)

    view.update_zoom_fov_box(QRectF(100.0, 100.0, 500.0, 500.0))

    assert calls, "terrain refinement did not run"
    assert all(flag is True for flag in calls)


def test_terrain_refresh_redraws_the_current_footprint_and_zoom_box(app, monkeypatch):
    """A terrain setting changed under the open map: both boxes are
    recomputed now, not when the image or the view next changes."""
    view = GPSMapView()
    view.gps_data = [{'latitude': 38.0, 'longitude': -121.0, 'image_path': 'a.jpg'}]
    view.current_image_index = 0
    view._last_visible_rect = QRectF(10.0, 10.0, 100.0, 100.0)
    drawn = []
    monkeypatch.setattr(view, 'update_fov_box', lambda index: drawn.append(('fov', index)))
    monkeypatch.setattr(view, 'update_zoom_fov_box', lambda rect: drawn.append(('zoom', rect)))

    view.refresh_terrain_projection()

    # The footprint first: the zoom box is drawn from the footprint's cache.
    assert drawn == [('fov', 0), ('zoom', QRectF(10.0, 10.0, 100.0, 100.0))]


def test_terrain_refresh_with_nothing_drawn_draws_nothing(app, monkeypatch):
    view = GPSMapView()
    view.current_image_index = -1
    view._last_visible_rect = None
    drawn = []
    monkeypatch.setattr(view, 'update_fov_box', lambda index: drawn.append(index))
    monkeypatch.setattr(view, 'update_zoom_fov_box', lambda rect: drawn.append(rect))

    view.refresh_terrain_projection()

    assert drawn == []


def test_thermal_histogram_chart_can_show_aoi_only(app):
    """Chart should track AOI-only display state."""
    chart = ThermalHistogramChart()
    assert not chart.show_aoi_only()

    chart.set_show_aoi_only(True)
    assert chart.show_aoi_only()


def test_thermal_range_slider_initialization(app):
    """Test ThermalRangeSlider initialization."""
    slider = ThermalRangeSlider()
    assert slider is not None


def test_thermal_range_slider_track_visual_updates(app):
    """Slider should support alternate track visuals for hue ranges."""
    slider = ThermalRangeSlider()
    assert slider.track_visual() == 'neutral'

    slider.set_track_visual('hue_wheel')
    assert slider.track_visual() == 'hue_wheel'


def test_thermal_range_slider_wrap_updates(app):
    """Slider should track wrap-mode state for hue selections."""
    slider = ThermalRangeSlider()
    assert not slider.selection_wrap()

    slider.set_selection_wrap(True)
    assert slider.selection_wrap()


# ---------------------------------------------------------------------------
# resetZoom vs. listeners that re-zoom on viewChanged (gallery zoom-to-AOI):
# a zoom applied in response to the clear must not be stomped by the fit
# ---------------------------------------------------------------------------

def test_reset_zoom_honors_listener_rezoom(app, qtbot):
    """Field bug: the second cross-image gallery click landed un-zoomed.
    With a prior zoom in the stack, clearZoom emits viewChanged, the
    gallery handler zooms to the AOI, and resetZoom's final fitInView then
    stomped that view while the stack kept the zoom rect - view and stack
    disagreed, defeating every stack-based re-check."""
    viewer = _viewer_with_image(qtbot)
    viewer.resize(400, 300)

    # Simulate a previous image's zoom (the state before the second click).
    viewer.zoomToArea((100, 100), 4)
    assert viewer.zoomStack

    # Simulate the gallery's transient handler: on the clear's emission,
    # re-zoom to the newly clicked AOI once.
    fired = []

    def rezoom_once():
        if not fired and not viewer.zoomStack:
            fired.append(True)
            viewer.zoomToArea((300, 200), 4)

    viewer.viewChanged.connect(rezoom_once)
    try:
        viewer.resetZoom()
    finally:
        viewer.viewChanged.disconnect(rezoom_once)

    assert fired  # the handler did run inside the reset
    assert viewer.zoomStack  # the re-zoom is in the stack...
    # ...and the VIEW shows it too (not the full-image fit).
    visible = viewer.mapToScene(viewer.viewport().rect()).boundingRect()
    scene = viewer.sceneRect()
    assert visible.width() < scene.width() * 0.8, \
        "resetZoom stomped a listener's re-zoom back to full fit"


def test_reset_zoom_without_listener_still_fits(app, qtbot):
    """Plain resetZoom (no listener interference) still fits the image."""
    viewer = _viewer_with_image(qtbot)
    viewer.resize(400, 300)
    viewer.zoomToArea((100, 100), 4)
    assert viewer.zoomStack

    viewer.resetZoom()

    assert viewer.zoomStack == []
    visible = viewer.mapToScene(viewer.viewport().rect()).boundingRect()
    assert visible.width() >= viewer.sceneRect().width() * 0.95


# ---------------------------------------------------------------------------
# Map tile zoom limits (satellite detail; field report: sat imagery stopped
# sharpening at z18 while the Align Image view reached z20)
# ---------------------------------------------------------------------------

def test_tile_loader_max_zoom_per_source(app):
    loader = MapTileLoader()
    assert loader.max_zoom() == loader.MAX_ZOOM_MAP  # default source is 'map'
    loader.set_tile_source('satellite')
    assert loader.max_zoom() == loader.MAX_ZOOM_SATELLITE
    assert loader.MAX_ZOOM_SATELLITE == 20  # matches AlignImageView
    assert loader.MAX_ZOOM_MAP == 19


def test_zoom_for_bounds_caps_at_source_max(app):
    loader = MapTileLoader()
    # Tiny bounds on a big viewport -> huge computed zoom, must clamp.
    args = (37.0440, 37.0441, -117.6320, -117.6319, 2000, 2000)
    loader.set_tile_source('satellite')
    assert loader.calculate_zoom_for_bounds(*args) == loader.MAX_ZOOM_SATELLITE
    loader.set_tile_source('map')
    assert loader.calculate_zoom_for_bounds(*args) == loader.MAX_ZOOM_MAP


def test_view_zoom_step_honors_source_max(app):
    view = GPSMapView()
    view.tile_loader.set_tile_source('satellite')
    view.zoom_scale = 2.0  # over the 1.5 step-in threshold
    view.current_zoom = 19
    view._check_tile_zoom_level()
    assert view.current_zoom == 20
    view.zoom_scale = 2.0  # _change_tile_zoom_level rescales the view
    view._check_tile_zoom_level()
    assert view.current_zoom == 20  # capped


def test_switching_to_street_map_steps_down_from_z20(app):
    view = GPSMapView()
    view.tile_loader.set_tile_source('satellite')
    view.current_zoom = 20
    view.set_tile_source('map')
    assert view.current_zoom == view.tile_loader.MAX_ZOOM_MAP


# ---------------------------------------------------------------------------
# Map tile ancestor fallback (missing / "no imagery" tiles keep showing the
# last good zoom level's imagery instead of gray or placeholder tiles)
# ---------------------------------------------------------------------------

def _uniform_tile(color):
    """A 256x256 single-color tile pixmap."""
    pixmap = QPixmap(256, 256)
    pixmap.fill(color)
    return pixmap


def _checker_tile(colors=None):
    """A 256x256 tile with a 32px checkerboard - clearly real imagery."""
    from PySide6.QtGui import QPainter, QColor
    colors = colors or [QColor(30, 90, 30), QColor(200, 180, 120),
                        QColor(60, 60, 160), QColor(240, 240, 240)]
    pixmap = QPixmap(256, 256)
    painter = QPainter(pixmap)
    for row in range(8):
        for col in range(8):
            painter.fillRect(col * 32, row * 32, 32, 32,
                             colors[(row + col) % len(colors)])
    painter.end()
    return pixmap


def _quadrant_tile():
    """A 256x256 tile with four distinct solid quadrants (TL/TR/BL/BR)."""
    from PySide6.QtGui import QPainter, QColor
    pixmap = QPixmap(256, 256)
    painter = QPainter(pixmap)
    painter.fillRect(0, 0, 128, 128, QColor(255, 0, 0))       # TL
    painter.fillRect(128, 0, 128, 128, QColor(0, 255, 0))     # TR
    painter.fillRect(0, 128, 128, 128, QColor(0, 0, 255))     # BL
    painter.fillRect(128, 128, 128, 128, QColor(255, 255, 0))  # BR
    painter.end()
    return pixmap


@pytest.fixture
def fallback_loader(app, tmp_path):
    """A MapTileLoader with an isolated cache dir and captured emissions."""
    loader = MapTileLoader()
    loader.cache_dir = tmp_path
    loader.set_tile_source('satellite')
    emitted = []
    loader.tile_loaded.connect(lambda x, y, z, pm: emitted.append((x, y, z, pm)))
    return loader, emitted, tmp_path


def _cache(loader_dir, source, zoom, x, y, pixmap):
    pixmap.save(str(loader_dir / f"{source}_{zoom}_{x}_{y}.png"))


def test_placeholder_detection(app):
    from PySide6.QtGui import QColor, QPainter
    loader = MapTileLoader()
    assert loader._looks_unavailable(_uniform_tile(QColor(230, 230, 230)))
    # A placeholder with a little text is still near-uniform.
    texty = _uniform_tile(QColor(255, 255, 255))
    painter = QPainter(texty)
    painter.setPen(QColor(140, 140, 140))
    painter.drawText(60, 128, "Map data not yet available")
    painter.end()
    assert loader._looks_unavailable(texty)
    # Real imagery is not.
    assert not loader._looks_unavailable(_checker_tile())


def test_crop_from_ancestor_picks_the_right_quadrant(app):
    from PySide6.QtGui import qGray
    loader = MapTileLoader()
    parent = _quadrant_tile()
    # Child tile at odd x, even y sits in the parent's top-right quadrant.
    crop = loader._crop_from_ancestor(parent, 5, 4, 1)
    assert crop.width() == 256 and crop.height() == 256
    image = crop.toImage()
    for px, py in ((10, 10), (128, 128), (245, 245)):
        pixel = image.pixelColor(px, py)
        assert pixel.green() > 200 and pixel.red() < 60, \
            f"expected TR-quadrant green at {px},{py}, got {pixel.name()}"


def test_cached_placeholder_replaced_by_parent_crop(fallback_loader):
    from PySide6.QtGui import QColor
    loader, emitted, cache = fallback_loader
    _cache(cache, 'satellite', 20, 10, 10, _uniform_tile(QColor(235, 235, 235)))
    _cache(cache, 'satellite', 19, 5, 5, _checker_tile())
    loader.load_tile(10, 10, 20)
    assert len(emitted) == 1
    x, y, z, pixmap = emitted[0]
    assert (x, y, z) == (10, 10, 20)
    # The emitted tile is the upscaled checkerboard, not the placeholder.
    assert not loader._looks_unavailable(pixmap)


def test_offline_missing_tile_uses_cached_ancestor(fallback_loader):
    loader, emitted, cache = fallback_loader
    loader.set_offline_only(True)
    # Grandparent (dz=2) is the nearest cached ancestor.
    _cache(cache, 'satellite', 18, 2, 2, _checker_tile())
    loader.load_tile(10, 10, 20)
    assert len(emitted) == 1
    assert not loader._looks_unavailable(emitted[0][3])


def test_offline_with_no_ancestor_emits_gray(fallback_loader):
    loader, emitted, cache = fallback_loader
    stand_ins = []
    loader.tile_placeholder.connect(lambda x, y, z, pm: stand_ins.append((x, y, z, pm)))
    loader.set_offline_only(True)
    loader.load_tile(10, 10, 20)
    # Gray is a failed fetch: placeholder channel, never the imagery channel.
    assert emitted == []
    assert len(stand_ins) == 1
    pixel = stand_ins[0][3].toImage().pixelColor(5, 5)
    assert (pixel.red(), pixel.green(), pixel.blue()) == (200, 200, 200)


def test_waiters_resolve_from_freshly_cached_ancestor(fallback_loader):
    """A queued descendant is served once its ancestor download lands."""
    loader, emitted, cache = fallback_loader
    loader.fallback_waiters[(5, 5, 19, 'satellite')] = [(10, 10, 20)]
    _cache(cache, 'satellite', 19, 5, 5, _checker_tile())
    loader._serve_fallback_waiters(5, 5, 19)
    assert len(emitted) == 1
    assert emitted[0][:3] == (10, 10, 20)
    assert not loader._looks_unavailable(emitted[0][3])
    assert loader.fallback_waiters == {}


def test_waiters_climb_past_placeholder_ancestor(fallback_loader):
    """When the awaited parent is itself a placeholder, the walk continues
    to the grandparent instead of surfacing the placeholder."""
    from PySide6.QtGui import QColor
    loader, emitted, cache = fallback_loader
    loader.set_offline_only(True)  # keep the walk from scheduling downloads
    loader.fallback_waiters[(5, 5, 19, 'satellite')] = [(10, 10, 20)]
    _cache(cache, 'satellite', 19, 5, 5, _uniform_tile(QColor(240, 240, 240)))
    _cache(cache, 'satellite', 18, 2, 2, _checker_tile())
    loader._serve_fallback_waiters(5, 5, 19)
    assert len(emitted) == 1
    assert not loader._looks_unavailable(emitted[0][3])


# ---------------------------------------------------------------------------
# Draggable AOI marker (drag to correct the AOI's GPS position)
# ---------------------------------------------------------------------------

def _view_with_marker(app):
    view = GPSMapView()
    view.current_zoom = 15
    aoi_data = {'latitude': 37.0, 'longitude': -117.0, 'image_name': 'x.jpg',
                'center_pixels': (10, 10), 'pixel_area': 100.0,
                'aoi_index': 0, 'image_index': 0}
    view.set_aoi_marker(aoi_data, [255, 255, 0])
    return view


def test_aoi_marker_drag_emits_moved_signal(app):
    view = _view_with_marker(app)
    moved = []
    view.aoi_marker_moved.connect(lambda lat, lon: moved.append((lat, lon)))

    press_pos = view.mapFromScene(view.aoi_marker.pos())
    target_pos = press_pos + type(press_pos)(60, -40)

    view.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress, press_pos.x(), press_pos.y(),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
    view.mouseMoveEvent(_mouse_event(
        QEvent.Type.MouseMove, target_pos.x(), target_pos.y(),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
    view.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease, target_pos.x(), target_pos.y(),
        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton))

    assert len(moved) == 1
    expected_scene = view.mapToScene(target_pos)
    expected = view.scene_to_lat_lon(expected_scene.x(), expected_scene.y())
    assert moved[0][0] == pytest.approx(expected[0], abs=1e-9)
    assert moved[0][1] == pytest.approx(expected[1], abs=1e-9)

    # Declining the move puts the marker back at the stored GPS position.
    view.reset_aoi_marker_position()
    restored = view.aoi_marker.pos()
    original = view.lat_lon_to_scene(37.0, -117.0)
    assert restored.x() == pytest.approx(original.x(), abs=1e-6)
    assert restored.y() == pytest.approx(original.y(), abs=1e-6)


def test_aoi_marker_stationary_press_opens_popup(app):
    view = _view_with_marker(app)
    view.show_aoi_popup = MagicMock()
    moved = []
    view.aoi_marker_moved.connect(lambda lat, lon: moved.append((lat, lon)))

    press_pos = view.mapFromScene(view.aoi_marker.pos())
    view.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress, press_pos.x(), press_pos.y(),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
    view.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease, press_pos.x(), press_pos.y(),
        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton))

    view.show_aoi_popup.assert_called_once()
    assert moved == []


# ---------------------------------------------------------------------------
# Point capture (shadow trace): plain left clicks must reach the click signal
# on the MAIN image, where the left button normally starts a region zoom
# ---------------------------------------------------------------------------

def test_left_click_signal_blocked_by_region_zoom_without_capture(app, qtbot):
    """Documents the default: region zoom consumes the press, no signal."""
    viewer = _viewer_with_image(qtbot)
    viewer.window.aoi_creation_mode = False  # MagicMock attrs default truthy
    clicks = []
    viewer.leftMouseButtonPressed.connect(lambda x, y, v: clicks.append((x, y)))

    viewer.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress, 50, 40, Qt.LeftButton, Qt.LeftButton))
    viewer.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease, 50, 40, Qt.LeftButton, Qt.NoButton))

    assert clicks == []


def test_point_capture_routes_left_clicks_to_signal(app, qtbot):
    viewer = _viewer_with_image(qtbot)
    viewer.window.aoi_creation_mode = False
    clicks = []
    viewer.leftMouseButtonPressed.connect(lambda x, y, v: clicks.append((x, y)))

    viewer.begin_point_capture()
    viewer.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress, 50, 40, Qt.LeftButton, Qt.LeftButton))
    viewer.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease, 50, 40, Qt.LeftButton, Qt.NoButton))

    assert len(clicks) == 1
    assert getattr(viewer, '_isZooming', False) is False
    assert viewer.zoomStack == []  # the swallowed release must not zoom

    # Ending capture hands the left button back to region zoom.
    viewer.end_point_capture()
    viewer.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress, 60, 50, Qt.LeftButton, Qt.LeftButton))
    assert len(clicks) == 1
    assert getattr(viewer, '_isZooming', False) is True
    viewer.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease, 60, 50, Qt.LeftButton, Qt.NoButton))


def test_press_on_a_movable_item_is_not_reported_as_a_click(app, qtbot):
    """With zoom and pan switched off (the Measure tool does this) a left
    press reaches the plain click path. On a draggable scene item it starts
    a drag of that item and must not also be reported as an image click."""
    from PySide6.QtWidgets import QGraphicsEllipseItem, QGraphicsItem

    viewer = _viewer_with_image(qtbot)
    viewer.window.aoi_creation_mode = False
    viewer.canZoom = False
    viewer.canPan = False
    viewer.regionZoomButton = None
    handle = QGraphicsEllipseItem(-12, -12, 24, 24)
    handle.setFlag(QGraphicsItem.ItemIsMovable, True)
    handle.setPos(200, 150)
    viewer.scene.addItem(handle)
    presses = []
    viewer.leftMouseButtonPressed.connect(lambda x, y, v: presses.append((x, y)))

    on_handle = viewer.mapFromScene(handle.pos())
    viewer.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress, on_handle.x(), on_handle.y(),
        Qt.LeftButton, Qt.LeftButton))
    viewer.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease, on_handle.x(), on_handle.y(),
        Qt.LeftButton, Qt.NoButton))
    assert presses == []

    # A fixed (non-movable) item is part of the picture: still a click.
    handle.setFlag(QGraphicsItem.ItemIsMovable, False)
    viewer.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress, on_handle.x(), on_handle.y(),
        Qt.LeftButton, Qt.LeftButton))
    viewer.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease, on_handle.x(), on_handle.y(),
        Qt.LeftButton, Qt.NoButton))
    assert len(presses) == 1


# ---------------------------------------------------------------------------
# zoomToCircle: frame a circle at a multiple of its diameter
# ---------------------------------------------------------------------------

def _visible_scene_rect(viewer):
    return viewer.mapToScene(viewer.viewport().rect()).boundingRect()


def _shown_viewer(qtbot, image_size, view_size):
    viewer = _viewer_with_image(qtbot, *image_size)
    viewer.resize(*view_size)
    viewer.show()
    qtbot.waitExposed(viewer)
    return viewer


def test_zoom_to_circle_frames_one_and_a_half_diameters(app, qtbot):
    """A 400 px radius AOI gets a 1200 px view (1.5 x its 800 px diameter),
    centred on the AOI."""
    viewer = _shown_viewer(qtbot, (4000, 3000), (800, 600))

    viewer.zoomToCircle((2000, 1500), 400, 1.5)

    assert viewer.zoomStack, "zoomToCircle should hold a zoom rect"
    rect = viewer.zoomStack[-1]
    assert rect.width() == pytest.approx(1200.0)
    assert rect.height() == pytest.approx(1200.0)
    assert rect.center().x() == pytest.approx(2000.0)
    assert rect.center().y() == pytest.approx(1500.0)
    # The shorter side of the view shows exactly the requested span.
    visible = _visible_scene_rect(viewer)
    assert min(visible.width(), visible.height()) == pytest.approx(1200.0, rel=0.02)


def test_zoom_to_circle_scales_with_the_circle(app, qtbot):
    """Unlike the fixed 6x zoom, a small AOI is framed tighter than a large
    one: both arrive whole, each filling the same share of the view."""
    viewer = _shown_viewer(qtbot, (4000, 3000), (800, 600))

    viewer.zoomToCircle((2000, 1500), 20, 1.5)
    small = viewer.zoomStack[-1].width()
    viewer.zoomToCircle((2000, 1500), 400, 1.5)
    large = viewer.zoomStack[-1].width()

    assert small == pytest.approx(60.0)
    assert large == pytest.approx(1200.0)


def test_zoom_to_circle_near_an_edge_shifts_instead_of_shrinking(app, qtbot):
    """An AOI in the image corner keeps the same zoom level as one in the
    middle; the window slides back inside the image."""
    viewer = _shown_viewer(qtbot, (4000, 3000), (800, 600))

    viewer.zoomToCircle((50, 40), 100, 1.5)

    rect = viewer.zoomStack[-1]
    assert rect.width() == pytest.approx(300.0)
    assert rect.height() == pytest.approx(300.0)
    assert rect.left() == pytest.approx(0.0)
    assert rect.top() == pytest.approx(0.0)


def test_zoom_to_circle_replaces_an_earlier_zoom(app, qtbot):
    viewer = _shown_viewer(qtbot, (4000, 3000), (800, 600))
    viewer.zoomToArea((500, 500), 6)

    viewer.zoomToCircle((2000, 1500), 100, 1.5)

    assert len(viewer.zoomStack) == 1
    assert viewer.zoomStack[-1].width() == pytest.approx(300.0)


def test_zoom_to_circle_has_a_floor_for_a_tiny_circle(app, qtbot):
    viewer = _shown_viewer(qtbot, (4000, 3000), (800, 600))

    viewer.zoomToCircle((2000, 1500), 0.5, 1.5)

    assert viewer.zoomStack[-1].width() >= 10.0


def test_zoom_to_circle_without_an_image_is_a_no_op(app, qtbot):
    viewer = QtImageViewer(MagicMock())
    qtbot.addWidget(viewer)

    viewer.zoomToCircle((10, 10), 5, 1.5)

    assert not viewer.zoomStack
