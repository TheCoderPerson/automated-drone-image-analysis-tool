"""Pan/zoom behaviour of QtImageViewer where the view and its zoom rect differ.

fitInView(rect, KeepAspectRatio) shows MORE than the rect along one axis
whenever the rect and the viewport differ in shape, and Qt will not scroll
past the image edge. Every case below is one where code that treated the held
zoom rect as "what is on screen" went wrong:

* a drag after a zoom near an image edge moved nothing for hundreds of pixels
* the first wheel notch after such a zoom made the image lurch
* "zoom out" near a corner zoomed in; the last zoom-out step left a stale view
* a zoom target near a corner came out at twice the requested magnification
* viewers with no host window re-fitting for them ignored resizes
"""

from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPixmap, QResizeEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from core.views.images.viewer.widgets.QtImageViewer import MIN_ZOOM_RECT_SIZE, QtImageViewer

IMAGE_W, IMAGE_H = 4000, 3000
VIEW_W, VIEW_H = 1100, 620   # wider than the image: zoom rects never match it


@pytest.fixture(scope='session')
def app():
    return QApplication.instance() or QApplication([])


class _Host:
    """Stand-in host window. A MagicMock would fake aoi_creation_mode truthy."""

    aoi_creation_mode = False

    def __init__(self):
        self.keys = []

    def keyPressEvent(self, ev):
        self.keys.append((ev.key(), ev.modifiers()))


def _viewer(qtbot, host=None, image=(IMAGE_W, IMAGE_H), size=(VIEW_W, VIEW_H)):
    viewer = QtImageViewer(host if host is not None else _Host())
    qtbot.addWidget(viewer)
    pixmap = QPixmap(*image)
    pixmap.fill(Qt.darkGray)
    viewer.setImage(pixmap)
    viewer.resize(*size)
    viewer.show()
    qtbot.waitExposed(viewer)
    return viewer


def _visible(viewer):
    return viewer.mapToScene(viewer.viewport().rect()).boundingRect()


def _scale(viewer):
    return viewer.transform().m11()


def _mouse(kind, pos, button, buttons, modifiers=Qt.NoModifier):
    point = QPointF(*pos)
    return QMouseEvent(kind, point, point, button, buttons, modifiers)


def _drag(viewer, start, end, button=Qt.RightButton):
    viewer.mousePressEvent(_mouse(QEvent.MouseButtonPress, start, button, button))
    viewer.mouseMoveEvent(_mouse(QEvent.MouseMove, end, Qt.NoButton, button))
    viewer.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, end, button, Qt.NoButton))


def _wheel(viewer, pos, notches=1):
    point = QPointF(*pos)
    viewer.wheelEvent(QWheelEvent(point, point, QPoint(0, 0), QPoint(0, 120 * notches),
                                  Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))


def _zoom_near_left_edge(viewer):
    """The field case: a 6x zoom on a target close to the image's left edge."""
    viewer.zoomToArea((150, IMAGE_H / 2), 6)
    # Precondition for these tests: the view really does show more than the
    # held rect, so its centre sits well right of the rect's centre.
    offset_px = (_visible(viewer).center().x() - viewer.zoomStack[-1].center().x()) * _scale(viewer)
    assert offset_px > 50, "test setup no longer reproduces the view/rect offset"


# --------------------------------------------------------------------------- #
#  Pan: no dead zone, and the stack tells the truth afterwards                #
# --------------------------------------------------------------------------- #

def test_drag_after_edge_zoom_moves_the_image_immediately(app, qtbot):
    """The drag used to burn ~140px catching the rect up with the view."""
    viewer = _viewer(qtbot)
    _zoom_near_left_edge(viewer)
    before = _visible(viewer)

    _drag(viewer, (700, 300), (600, 300))   # drag left 100px -> reveal the right

    moved_px = (_visible(viewer).left() - before.left()) * _scale(viewer)
    assert moved_px == pytest.approx(100, abs=2), \
        "the image must follow the cursor from the first pixel of the drag"


def test_shift_scroll_after_edge_zoom_moves_the_image_immediately(app, qtbot):
    viewer = _viewer(qtbot)
    _zoom_near_left_edge(viewer)
    before = _visible(viewer)

    assert viewer._pan_by_pixels(QPoint(-80, 0)) is True

    moved_px = (_visible(viewer).left() - before.left()) * _scale(viewer)
    assert moved_px == pytest.approx(80, abs=2)


def test_pan_keeps_zoom_level_and_stops_at_the_image_edge(app, qtbot):
    viewer = _viewer(qtbot)
    viewer.zoomToArea((IMAGE_W / 2, IMAGE_H / 2), 6)
    size_before = viewer.zoomStack[-1].size()
    scale_before = _scale(viewer)

    for _ in range(40):                      # far more than enough to hit the edge
        _drag(viewer, (300, 300), (800, 300))

    assert viewer.zoomStack[-1].size() == size_before
    assert _scale(viewer) == pytest.approx(scale_before)
    assert _visible(viewer).left() == pytest.approx(0, abs=2 / _scale(viewer))


def test_stack_matches_the_view_after_a_pan_into_the_edge(app, qtbot):
    """Readers of zoomStack (image reloads, resize) must get what is shown."""
    viewer = _viewer(qtbot)
    viewer.zoomToArea((IMAGE_W / 2, IMAGE_H / 2), 6)

    for _ in range(40):
        _drag(viewer, (300, 300), (800, 300))

    held = viewer.zoomStack[-1].center()
    shown = _visible(viewer).center()
    tolerance = 2 / _scale(viewer)
    assert held.x() == pytest.approx(shown.x(), abs=tolerance)
    assert held.y() == pytest.approx(shown.y(), abs=tolerance)
    assert viewer.sceneRect().contains(viewer.zoomStack[-1])


def test_reversing_at_the_edge_moves_the_image_immediately(app, qtbot):
    """No dead zone on the way back either: the rect never overshoots."""
    viewer = _viewer(qtbot)
    viewer.zoomToArea((IMAGE_W / 2, IMAGE_H / 2), 6)
    for _ in range(40):
        _drag(viewer, (300, 300), (800, 300))
    before = _visible(viewer)

    _drag(viewer, (700, 300), (640, 300))

    moved_px = (_visible(viewer).left() - before.left()) * _scale(viewer)
    assert moved_px == pytest.approx(60, abs=2)


def test_steady_panning_does_not_creep(app, qtbot):
    """Ten 1px steps right then ten left return to the start (no rounding drift)."""
    viewer = _viewer(qtbot)
    viewer.zoomToArea((IMAGE_W / 2, IMAGE_H / 2), 6)
    start = QRectF(viewer.zoomStack[-1])

    for dx in [1] * 10 + [-1] * 10:
        viewer._translate_view(dx, 0)

    assert viewer.zoomStack[-1].left() == pytest.approx(start.left(), abs=1e-6)
    assert viewer.zoomStack[-1].top() == pytest.approx(start.top(), abs=1e-6)


# --------------------------------------------------------------------------- #
#  Wheel zoom: the point under the cursor stays under the cursor              #
# --------------------------------------------------------------------------- #

def test_wheel_zoom_in_after_edge_zoom_keeps_the_cursor_point(app, qtbot):
    viewer = _viewer(qtbot)
    _zoom_near_left_edge(viewer)
    cursor = QPoint(900, 200)
    anchor = viewer.mapToScene(cursor)

    _wheel(viewer, (cursor.x(), cursor.y()))

    after = viewer.mapToScene(cursor)
    tolerance = 2 / _scale(viewer)
    assert after.x() == pytest.approx(anchor.x(), abs=tolerance)
    assert after.y() == pytest.approx(anchor.y(), abs=tolerance)


def test_wheel_zoom_out_keeps_the_cursor_point(app, qtbot):
    viewer = _viewer(qtbot)
    viewer.zoomToArea((IMAGE_W / 2, IMAGE_H / 2), 8)
    cursor = QPoint(820, 180)
    anchor = viewer.mapToScene(cursor)

    _wheel(viewer, (cursor.x(), cursor.y()), notches=-1)

    after = viewer.mapToScene(cursor)
    tolerance = 2 / _scale(viewer)
    assert after.x() == pytest.approx(anchor.x(), abs=tolerance)
    assert after.y() == pytest.approx(anchor.y(), abs=tolerance)


def test_wheel_zoom_steps_by_exactly_the_wheel_factor_at_a_corner(app, qtbot):
    viewer = _viewer(qtbot)
    fit_scale = _scale(viewer)

    _wheel(viewer, (VIEW_W - 5, VIEW_H - 5))   # cursor in the bottom-right corner

    assert _scale(viewer) / fit_scale == pytest.approx(viewer.wheelZoomFactor, rel=1e-6)
    assert viewer.sceneRect().contains(viewer.zoomStack[-1])


def test_wheel_zoom_out_to_full_view_refits(app, qtbot):
    viewer = _viewer(qtbot)
    fit_scale = _scale(viewer)
    _wheel(viewer, (300, 300))
    assert viewer.zoomStack

    _wheel(viewer, (300, 300), notches=-2)

    assert viewer.zoomStack == []
    assert _scale(viewer) == pytest.approx(fit_scale)


def test_wheel_zoom_stops_at_the_minimum_without_changing_shape(app, qtbot):
    viewer = _viewer(qtbot, image=(400, 300), size=(400, 300))
    for _ in range(60):
        _wheel(viewer, (200, 150))

    held = viewer.zoomStack[-1]
    assert min(held.width(), held.height()) == pytest.approx(MIN_ZOOM_RECT_SIZE)
    assert held.width() / held.height() == pytest.approx(400 / 300)


# --------------------------------------------------------------------------- #
#  + / - keys and the context menu's Zoom in / Zoom out                       #
# --------------------------------------------------------------------------- #

def test_zoom_out_near_a_corner_zooms_out(app, qtbot):
    """Cropping the grown rect to the image made it SMALLER: a zoom in."""
    viewer = _viewer(qtbot)
    viewer.zoomToArea((IMAGE_W / 2, IMAGE_H / 2), 6)
    held_before = QRectF(viewer.zoomStack[-1])
    scale_before = _scale(viewer)

    viewer._zoomOutAtPos(QPointF(10, 10))

    held = viewer.zoomStack[-1]
    assert held.width() == pytest.approx(held_before.width() * viewer.wheelZoomFactor)
    assert held.height() == pytest.approx(held_before.height() * viewer.wheelZoomFactor)
    assert _scale(viewer) == pytest.approx(scale_before / viewer.wheelZoomFactor, rel=1e-6)
    assert viewer.sceneRect().contains(held)


def test_zoom_in_at_a_corner_steps_by_exactly_the_factor(app, qtbot):
    """The same crop made one corner step 2.35x instead of 1.25x."""
    viewer = _viewer(qtbot)
    fit_scale = _scale(viewer)

    viewer._zoomInAtPos(QPointF(0, 0))

    held = viewer.zoomStack[-1]
    assert held.width() == pytest.approx(IMAGE_W / viewer.wheelZoomFactor)
    assert held.height() == pytest.approx(IMAGE_H / viewer.wheelZoomFactor)
    assert viewer.sceneRect().contains(held)
    assert _visible(viewer).contains(QPointF(1, 1)), "the corner must still be in view"
    assert _scale(viewer) / fit_scale == pytest.approx(viewer.wheelZoomFactor, rel=1e-6)


def test_last_zoom_out_step_refits_the_whole_image(app, qtbot):
    """It used to empty the stack and leave the zoomed view on screen."""
    viewer = _viewer(qtbot)
    fit_scale = _scale(viewer)
    viewer.zoomToArea((IMAGE_W / 2, IMAGE_H / 2), 1.1)
    assert _scale(viewer) > fit_scale

    viewer._zoomOutAtPos(QPointF(IMAGE_W / 2, IMAGE_H / 2))

    assert viewer.zoomStack == []
    assert _scale(viewer) == pytest.approx(fit_scale)
    assert _visible(viewer).contains(viewer.sceneRect())


def test_zoom_out_emits_view_changed(app, qtbot):
    viewer = _viewer(qtbot)
    viewer.zoomToArea((IMAGE_W / 2, IMAGE_H / 2), 6)
    with qtbot.waitSignal(viewer.viewChanged, timeout=500):
        viewer._zoomOutAtPos(QPointF(10, 10))


def test_zoom_in_that_cannot_happen_leaves_no_phantom_zoom(app, qtbot):
    """At the size limit the stack must stay empty, not claim a full-image zoom."""
    viewer = _viewer(qtbot, image=(12, 12), size=(300, 300))
    assert viewer.zoomStack == []

    viewer._zoomInAtPos(QPointF(6, 6))      # 12 / 1.25 is under the minimum

    assert viewer.zoomStack == []


def test_plus_and_minus_keys_zoom_in_and_back_out(app, qtbot):
    viewer = _viewer(qtbot)
    fit_scale = _scale(viewer)

    viewer.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Plus, Qt.NoModifier))
    assert _scale(viewer) / fit_scale == pytest.approx(viewer.wheelZoomFactor, rel=1e-6)

    viewer.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Minus, Qt.NoModifier))
    assert viewer.zoomStack == []
    assert _scale(viewer) == pytest.approx(fit_scale)


# --------------------------------------------------------------------------- #
#  zoomToArea and the relative-zoom unit it takes                              #
# --------------------------------------------------------------------------- #

def test_zoom_to_area_near_a_corner_keeps_the_requested_magnification(app, qtbot):
    """A corner target was cropped to a quarter-size rect: 12x for a 6x request."""
    viewer = _viewer(qtbot)

    viewer.zoomToArea((0, 0), 6)

    held = viewer.zoomStack[-1]
    assert held.width() == pytest.approx(IMAGE_W / 6)
    assert held.height() == pytest.approx(IMAGE_H / 6)
    assert viewer.sceneRect().contains(held)
    assert held.contains(QPointF(1, 1)), "the target must still be in view"


def test_zoom_to_area_scale_is_the_same_everywhere(app, qtbot):
    viewer = _viewer(qtbot)
    viewer.zoomToArea((IMAGE_W / 2, IMAGE_H / 2), 6)
    centre_scale = _scale(viewer)

    viewer.zoomToArea((IMAGE_W - 1, IMAGE_H - 1), 6)

    assert _scale(viewer) == pytest.approx(centre_scale)


def test_relative_zoom_is_one_when_unzoomed(app, qtbot):
    viewer = _viewer(qtbot)
    assert viewer.getZoomRelativeToImage() == 1.0
    # getZoom() is a different unit: screen px per image px, far below 1 here.
    assert viewer.getZoom() < 0.5


def test_relative_zoom_reports_the_unit_zoom_to_area_takes(app, qtbot):
    viewer = _viewer(qtbot)
    viewer.zoomToArea((IMAGE_W / 2, IMAGE_H / 2), 6)
    assert viewer.getZoomRelativeToImage() == pytest.approx(6)


def test_relative_zoom_round_trips_through_zoom_to_area(app, qtbot):
    """Re-centring with the reported zoom must not change the on-screen scale,
    including for a box-zoomed rect whose shape differs from the image."""
    viewer = _viewer(qtbot)
    viewer.zoomToRect(QRectF(1000, 1000, 1000, 200))
    scale_before = _scale(viewer)

    viewer.zoomToArea((2500, 800), viewer.getZoomRelativeToImage())

    assert _scale(viewer) == pytest.approx(scale_before, rel=0.01)


def test_relative_zoom_without_a_laid_out_viewport(app):
    """Never shown: falls back to the rect/image ratio instead of dividing by 0."""
    viewer = QtImageViewer(_Host())
    pixmap = QPixmap(800, 600)
    viewer.setImage(pixmap)
    viewer.zoomStack = [QRectF(0, 0, 200, 150)]
    assert viewer.getZoomRelativeToImage() == pytest.approx(4)


# --------------------------------------------------------------------------- #
#  Resize: every viewer re-projects itself, with or without a host to help    #
# --------------------------------------------------------------------------- #

def _fills_viewport(viewer):
    """Whole image visible, and touching the viewport along at least one axis."""
    visible, scene = _visible(viewer), viewer.sceneRect()
    slack = min(visible.width() / scene.width(), visible.height() / scene.height())
    return visible.contains(scene) and slack < 1.02


def test_unzoomed_viewer_refits_when_enlarged(app, qtbot):
    """Upscale dialog / north popup case: nothing else refits for them."""
    viewer = _viewer(qtbot, size=(500, 400))
    assert _fills_viewport(viewer)

    viewer.resize(900, 700)
    QApplication.processEvents()

    assert viewer.zoomStack == []
    assert _fills_viewport(viewer), "the image must grow with the window"


def test_unzoomed_viewer_refits_when_shrunk(app, qtbot):
    """Shrinking used to crop the image instead of refitting it."""
    viewer = _viewer(qtbot, size=(900, 700))

    viewer.resize(420, 300)
    QApplication.processEvents()

    assert _fills_viewport(viewer), "the whole image must stay visible"


def test_held_zoom_survives_a_resize(app, qtbot):
    viewer = _viewer(qtbot, size=(900, 700))
    viewer.zoomToArea((1000, 1000), 6)
    held = QRectF(viewer.zoomStack[-1])

    viewer.resize(600, 500)
    QApplication.processEvents()

    assert viewer.zoomStack == [held]
    assert _visible(viewer).contains(held), "the held area must stay on screen"


def test_resize_reprojects_once_even_if_the_refit_resizes_again(app, qtbot):
    """A fit-provoked resize is absorbed, not answered with another refit."""
    viewer = _viewer(qtbot)
    event = QResizeEvent(QSize(viewer.width() + 40, viewer.height() + 20), viewer.size())
    calls = []

    def reproject_and_provoke_resize():
        calls.append(1)
        viewer.resizeEvent(event)            # what a scrollbar flip would do

    viewer.reprojectView = reproject_and_provoke_resize
    viewer.resizeEvent(event)

    assert calls == [1]
    assert viewer._reprojecting is False, "the guard must be released afterwards"


# --------------------------------------------------------------------------- #
#  Space: the host window may claim it                                         #
# --------------------------------------------------------------------------- #

class _ClaimingHost(_Host):
    def __init__(self, claims):
        super().__init__()
        self.claims = claims
        self.asked = []

    def claims_image_key(self, ev, image_viewer):
        self.asked.append(image_viewer)
        return self.claims


def _space(modifiers=Qt.NoModifier):
    return QKeyEvent(QEvent.KeyPress, Qt.Key_Space, modifiers)


def test_space_goes_to_a_host_that_claims_it(app, qtbot):
    host = _ClaimingHost(True)
    viewer = _viewer(qtbot, host=host)

    viewer.keyPressEvent(_space())

    assert host.keys == [(Qt.Key_Space, Qt.NoModifier)]
    assert host.asked == [viewer], "the host is told which image got the key"
    assert viewer._space_held is False, "a claimed Space must not arm hold-to-pan"


def test_shift_space_goes_to_a_host_that_claims_it(app, qtbot):
    host = _ClaimingHost(True)
    viewer = _viewer(qtbot, host=host)

    viewer.keyPressEvent(_space(Qt.ShiftModifier))

    assert host.keys == [(Qt.Key_Space, Qt.ShiftModifier)]
    assert viewer._space_held is False


def test_space_arms_pan_when_the_host_declines(app, qtbot):
    host = _ClaimingHost(False)
    viewer = _viewer(qtbot, host=host)

    viewer.keyPressEvent(_space())

    assert host.keys == []
    assert viewer._space_held is True


def test_space_arms_pan_when_the_host_has_no_hook(app, qtbot):
    viewer = _viewer(qtbot)                  # _Host has no claims_image_key
    viewer.keyPressEvent(_space())
    assert viewer._space_held is True


def test_a_mock_host_does_not_claim_space_by_accident(app, qtbot):
    """MagicMock attributes are callable and truthy; only a real True claims."""
    host = MagicMock()
    host.aoi_creation_mode = False
    viewer = _viewer(qtbot, host=host)

    viewer.keyPressEvent(_space())

    assert viewer._space_held is True
    host.keyPressEvent.assert_not_called()


# --------------------------------------------------------------------------- #
#  Control scheme notification                                                 #
# --------------------------------------------------------------------------- #

def test_control_scheme_change_is_announced_once(app, qtbot):
    viewer = _viewer(qtbot)
    seen = []
    viewer.controlSchemeChanged.connect(seen.append)

    viewer.set_control_scheme('standard')
    viewer.set_control_scheme('standard')    # no change, no signal
    viewer.set_control_scheme('classic')

    assert seen == ['standard', 'classic']
    assert viewer.control_scheme() == 'classic'
