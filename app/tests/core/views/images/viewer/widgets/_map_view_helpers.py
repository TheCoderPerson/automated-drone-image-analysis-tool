"""Shared helpers for the GPS map view tests: a synthetic flight, an offline
view over it, and ways to drive and measure the view the way a user would."""

import math

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from core.views.images.viewer.widgets.GPSMapView import GPSMapView

LAT0, LON0 = 39.5000, -120.2000


def flight(n=30, span_m=600.0, image_path=None):
    """gps_data for a lawnmower pattern covering span_m x span_m."""
    rows = 5
    per = n // rows
    dlat = span_m / 111320.0
    dlon = span_m / (111320.0 * math.cos(math.radians(LAT0)))
    out = []
    for i in range(n):
        r, c = divmod(i, per)
        if r % 2:
            c = per - 1 - c
        out.append({
            'index': i, 'name': f'IMG_{i:04d}.JPG',
            'latitude': LAT0 + dlat * r / (rows - 1),
            'longitude': LON0 + dlon * c / (per - 1),
            'timestamp': None, 'aoi_count': 1, 'has_flagged': False,
            'hidden': False, 'is_source_only': False, 'bearing': 0.0,
            'image_path': image_path,
        })
    return out


def make_view(qtbot, tmp_path, size=(800, 600), data=None, current=0):
    """A shown, offline GPSMapView over a synthetic flight, framed and swept.

    Offline with an empty cache folder: no network, every base tile is a gray
    stand-in. That is enough to measure which tiles the view asks for.
    """
    view = GPSMapView(offline_only=True)
    view.tile_loader.cache_dir = tmp_path
    qtbot.addWidget(view)
    view.resize(*size)
    view.show()
    qtbot.waitExposed(view)
    view.set_gps_data(data if data is not None else flight(), current)
    view.fit_all_points()
    settle(view)
    return view


def settle(view):
    """Run the pending tile sweep(s) now instead of waiting for the debounce."""
    for _ in range(4):
        view.tile_timer.stop()
        view._load_visible_tiles_debounced()
        if not view.tile_timer.isActive():
            break
    view.tile_timer.stop()


def coverage(view, step=20):
    """Fraction of viewport sample points that sit on a base tile item."""
    vp = view.viewport().rect()
    hit = total = 0
    for px in range(0, vp.width(), step):
        for py in range(0, vp.height(), step):
            sp = view.mapToScene(QPoint(px, py))
            key = (int(sp.x() // 256), int(sp.y() // 256), view.current_zoom)
            total += 1
            hit += key in view.tile_items
    return hit / total


def visible_lon_span(view):
    """Width of the visible map in degrees of longitude."""
    rect = view.mapToScene(view.viewport().rect()).boundingRect()
    _, lon_left = view.scene_to_lat_lon(rect.left(), rect.center().y())
    _, lon_right = view.scene_to_lat_lon(rect.right(), rect.center().y())
    return lon_right - lon_left


def view_center_latlon(view):
    center = view.mapToScene(view.viewport().rect().center())
    return view.scene_to_lat_lon(center.x(), center.y())


def wheel(view, dx=0, dy=120, phase=Qt.ScrollPhase.NoScrollPhase):
    """Send one wheel event to the middle of the map."""
    pos = QPointF(view.viewport().rect().center())
    event = QWheelEvent(pos, QPointF(view.viewport().mapToGlobal(pos.toPoint())),
                        QPoint(0, 0), QPoint(dx, dy), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, phase, False)
    QApplication.sendEvent(view.viewport(), event)


def drag(view, start, delta, steps=20):
    """Hand-drag the map from ``start`` by ``delta`` (viewport pixels)."""
    viewport = view.viewport()

    def send(kind, pos, button, buttons):
        event = QMouseEvent(kind, QPointF(pos), QPointF(viewport.mapToGlobal(pos)),
                            button, buttons, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(viewport, event)

    send(QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    for i in range(1, steps + 1):
        pos = start + QPoint(int(delta.x() * i / steps), int(delta.y() * i / steps))
        send(QEvent.Type.MouseMove, pos, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
    send(QEvent.Type.MouseButtonRelease, start + delta, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
