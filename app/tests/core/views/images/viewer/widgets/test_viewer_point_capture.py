"""Point capture on QtImageViewer: collecting clicks without freezing navigation.

Tools that need clicks on the image (Measure, the Person Reference shadow
trace) used to get them by switching the viewer's zoom and pan off. Point
capture delivers the clicks and leaves navigation alone, in both control
schemes, and treats a double click as two points rather than a zoom reset.
"""

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPixmap, QWheelEvent
from PySide6.QtWidgets import QApplication

from core.views.images.viewer.widgets.QtImageViewer import QtImageViewer


@pytest.fixture(scope='session')
def app():
    return QApplication.instance() or QApplication([])


class _Host:
    aoi_creation_mode = False

    def keyPressEvent(self, ev):
        pass


class _Tool:
    """A capture owner. The viewer holds owners weakly, so a plain object()
    (which cannot be weakly referenced) will not do."""


def _viewer(qtbot, scheme='classic'):
    viewer = QtImageViewer(_Host())
    qtbot.addWidget(viewer)
    pixmap = QPixmap(4000, 3000)
    pixmap.fill(Qt.darkGray)
    viewer.setImage(pixmap)
    viewer.resize(800, 600)
    viewer.show()
    qtbot.waitExposed(viewer)
    viewer.set_control_scheme(scheme)
    return viewer


def _mouse(kind, pos, button, buttons, modifiers=Qt.NoModifier):
    point = QPointF(*pos)
    return QMouseEvent(kind, point, point, button, buttons, modifiers)


def _press(viewer, pos, button=Qt.LeftButton):
    viewer.mousePressEvent(_mouse(QEvent.MouseButtonPress, pos, button, button))


def _move(viewer, pos, button=Qt.LeftButton):
    viewer.mouseMoveEvent(_mouse(QEvent.MouseMove, pos, Qt.NoButton, button))


def _release(viewer, pos, button=Qt.LeftButton):
    viewer.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, pos, button, Qt.NoButton))


def _double_click(viewer, pos, button=Qt.LeftButton):
    """Qt's real sequence for a double click: press, release, dblclick, release."""
    _press(viewer, pos, button)
    _release(viewer, pos, button)
    viewer.mouseDoubleClickEvent(_mouse(QEvent.MouseButtonDblClick, pos, button, button))
    _release(viewer, pos, button)


def _clicks(viewer):
    points = []
    viewer.leftMouseButtonPressed.connect(lambda x, y, v: points.append((x, y)))
    return points


# --------------------------------------------------------------------------- #
#  Owners                                                                      #
# --------------------------------------------------------------------------- #

def test_capture_stays_active_until_every_owner_releases(app, qtbot):
    viewer = _viewer(qtbot)
    measure, trace = _Tool(), _Tool()

    viewer.begin_point_capture(measure)
    viewer.begin_point_capture(trace)
    viewer.end_point_capture(trace)
    assert viewer._point_capture_active, "one tool ending must not end the other's capture"

    viewer.end_point_capture(measure)
    assert not viewer._point_capture_active


def test_anonymous_capture_still_works(app, qtbot):
    """Callers that pass no owner (the shadow trace) share one anonymous owner."""
    viewer = _viewer(qtbot)
    viewer.begin_point_capture()
    viewer.begin_point_capture()
    assert viewer._point_capture_active
    viewer.end_point_capture()
    assert not viewer._point_capture_active


def test_ending_a_capture_that_was_never_begun_is_harmless(app, qtbot):
    viewer = _viewer(qtbot)
    viewer.end_point_capture(_Tool())
    assert not viewer._point_capture_active


# --------------------------------------------------------------------------- #
#  Double click                                                                #
# --------------------------------------------------------------------------- #

def test_double_click_while_capturing_places_two_points_and_keeps_the_zoom(app, qtbot):
    """It used to reset the zoom and drop the second point."""
    viewer = _viewer(qtbot)
    viewer.zoomToArea((2000, 1500), 6)
    held = QRectF(viewer.zoomStack[-1])
    points = _clicks(viewer)
    viewer.begin_point_capture()

    _double_click(viewer, (400, 300))

    assert len(points) == 2
    assert viewer.zoomStack == [held]


def test_double_click_while_capturing_in_standard_scheme(app, qtbot):
    viewer = _viewer(qtbot, 'standard')
    viewer.zoomToArea((2000, 1500), 6)
    held = QRectF(viewer.zoomStack[-1])
    points = _clicks(viewer)
    viewer.begin_point_capture()

    _double_click(viewer, (400, 300))

    assert len(points) == 2
    assert viewer.zoomStack == [held]
    assert not viewer._isPanning


def test_double_click_without_capture_still_resets_the_zoom(app, qtbot):
    viewer = _viewer(qtbot)
    viewer.zoomToArea((2000, 1500), 6)

    _double_click(viewer, (400, 300))

    assert viewer.zoomStack == []


def test_double_click_does_not_reset_when_zoom_is_disabled(app, qtbot):
    """Reset is a zoom action; canZoom=False must cover it like the others."""
    viewer = _viewer(qtbot)
    viewer.zoomToArea((2000, 1500), 6)
    held = QRectF(viewer.zoomStack[-1])
    viewer.canZoom = False
    doubles = []
    viewer.leftMouseButtonDoubleClicked.connect(lambda x, y: doubles.append((x, y)))

    viewer.mouseDoubleClickEvent(
        _mouse(QEvent.MouseButtonDblClick, (400, 300), Qt.LeftButton, Qt.LeftButton))

    assert viewer.zoomStack == [held]
    assert len(doubles) == 1, "the double-click signal is still delivered"


# --------------------------------------------------------------------------- #
#  Navigation keeps working while capturing                                    #
# --------------------------------------------------------------------------- #

def test_classic_capture_click_is_a_point_not_a_box_zoom(app, qtbot):
    viewer = _viewer(qtbot)
    points = _clicks(viewer)
    viewer.begin_point_capture()

    _press(viewer, (300, 200))
    _release(viewer, (300, 200))

    assert len(points) == 1
    assert not viewer._isZooming
    assert viewer.zoomStack == []


def test_classic_capture_right_drag_still_pans(app, qtbot):
    viewer = _viewer(qtbot)
    viewer.zoomToArea((2000, 1500), 6)
    before = QRectF(viewer.zoomStack[-1])
    points = _clicks(viewer)
    viewer.begin_point_capture()

    _press(viewer, (400, 300), Qt.RightButton)
    _move(viewer, (300, 300), Qt.RightButton)
    _release(viewer, (300, 300), Qt.RightButton)

    assert viewer.zoomStack[-1].left() > before.left()
    assert viewer.zoomStack[-1].size() == before.size()
    assert points == []


def test_capture_wheel_still_zooms(app, qtbot):
    viewer = _viewer(qtbot)
    viewer.begin_point_capture()
    point = QPointF(400, 300)

    viewer.wheelEvent(QWheelEvent(point, point, QPoint(0, 0), QPoint(0, 120),
                                  Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))

    assert viewer.zoomStack, "wheel zoom must stay available while capturing"


def test_classic_capture_space_drag_pans_instead_of_placing_a_point(app, qtbot):
    viewer = _viewer(qtbot)
    viewer.zoomToArea((2000, 1500), 6)
    before = QRectF(viewer.zoomStack[-1])
    points = _clicks(viewer)
    viewer.begin_point_capture()
    viewer.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Space, Qt.NoModifier))

    _press(viewer, (400, 300))
    assert viewer._isPanning
    _move(viewer, (300, 300))
    _release(viewer, (300, 300))

    assert viewer.zoomStack[-1].left() > before.left()
    assert points == []


def test_standard_capture_click_places_a_point(app, qtbot):
    viewer = _viewer(qtbot, 'standard')
    points = _clicks(viewer)
    viewer.begin_point_capture()

    _press(viewer, (300, 200))
    _release(viewer, (300, 200))

    assert len(points) == 1


def test_standard_capture_left_drag_pans_without_placing_a_point(app, qtbot):
    """Standard users pan with the left button; capture must not take it away."""
    viewer = _viewer(qtbot, 'standard')
    viewer.zoomToArea((2000, 1500), 6)
    before = QRectF(viewer.zoomStack[-1])
    points = _clicks(viewer)
    viewer.begin_point_capture()

    _press(viewer, (400, 300))
    _move(viewer, (300, 300))
    _release(viewer, (300, 300))

    assert viewer.zoomStack[-1].left() > before.left()
    assert points == []


# --------------------------------------------------------------------------- #
#  The release belongs to the press that was captured                          #
# --------------------------------------------------------------------------- #

def test_release_after_the_click_ended_capture_is_still_consumed(app, qtbot):
    """The last point of a trace ends capture inside the click handler."""
    viewer = _viewer(qtbot)
    viewer.begin_point_capture()
    viewer.leftMouseButtonPressed.connect(lambda *a: viewer.end_point_capture())
    released = []
    viewer.leftMouseButtonReleased.connect(lambda x, y: released.append((x, y)))

    _press(viewer, (300, 200))
    assert not viewer._point_capture_active
    _release(viewer, (300, 200))

    assert len(released) == 1
    assert not viewer._capture_press_consumed
    assert not viewer._isZooming
    assert viewer.zoomStack == []


def test_release_without_a_captured_press_is_not_swallowed(app, qtbot):
    """Capture beginning mid-drag must not hijack a box zoom's release."""
    viewer = _viewer(qtbot)
    _press(viewer, (200, 150))
    assert viewer._isZooming
    viewer.begin_point_capture()

    _move(viewer, (500, 400))
    _release(viewer, (500, 400))

    assert not viewer._isZooming, "the box zoom must be allowed to finish"
    assert viewer.zoomStack, "and it must actually zoom"


def test_standard_capture_click_on_a_draggable_item_is_still_a_point(app, qtbot):
    """Capture outranks every other use of the left button, handles included."""
    from PySide6.QtWidgets import QGraphicsEllipseItem, QGraphicsItem

    viewer = _viewer(qtbot, 'standard')
    handle = QGraphicsEllipseItem(-200, -200, 400, 400)
    handle.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
    handle.setZValue(100)
    viewer.scene.addItem(handle)
    handle.setPos(viewer.mapToScene(300, 200))
    start = handle.pos()
    points = _clicks(viewer)
    viewer.begin_point_capture()

    _press(viewer, (300, 200))
    _release(viewer, (300, 200))

    assert len(points) == 1
    assert handle.pos() == start


class _AoiHost(_Host):
    """A host with AOI creation armed, as the C key leaves the results viewer."""

    def __init__(self):
        self.aoi_creation_mode = True
        self.aoi_creation_start = None
        self.aoi_creation_current = None
        self.aoi_creation_preview_item = None
        self.settings = {}
        self.exited = 0

    def _exit_aoi_creation_mode(self):
        self.exited += 1
        self.aoi_creation_mode = False
        self.aoi_creation_start = None


@pytest.mark.parametrize('scheme', ['classic', 'standard'])
def test_armed_aoi_creation_outranks_point_capture(app, qtbot, scheme):
    """With Measure open, C then a press drew nothing in the classic scheme:
    the press became a measurement point and creation stayed armed."""
    host = _AoiHost()
    viewer = QtImageViewer(host)
    qtbot.addWidget(viewer)
    pixmap = QPixmap(4000, 3000)
    pixmap.fill(Qt.darkGray)
    viewer.setImage(pixmap)
    viewer.resize(800, 600)
    viewer.show()
    qtbot.waitExposed(viewer)
    viewer.set_control_scheme(scheme)
    points = _clicks(viewer)
    viewer.begin_point_capture()

    _press(viewer, (300, 200))
    assert host.aoi_creation_start is not None, "the press starts the AOI"
    _release(viewer, (300, 200))                 # too small to keep: no dialog

    assert points == []
    assert host.exited == 1, "creation is not left armed for a later click"
    assert viewer._point_capture_active, "the tool's capture is untouched"

    _press(viewer, (300, 200))
    _release(viewer, (300, 200))
    assert len(points) == 1, "once creation is done, clicks are points again"


def test_standard_click_on_a_draggable_item_without_capture_goes_to_the_item(app, qtbot):
    from PySide6.QtWidgets import QGraphicsEllipseItem, QGraphicsItem

    viewer = _viewer(qtbot, 'standard')
    handle = QGraphicsEllipseItem(-200, -200, 400, 400)
    handle.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
    handle.setZValue(100)
    viewer.scene.addItem(handle)
    handle.setPos(viewer.mapToScene(300, 200))

    _press(viewer, (300, 200))

    assert not viewer._isPanning, "the press belongs to the handle"
    _release(viewer, (300, 200))


# --------------------------------------------------------------------------- #
#  Which tool a click is for                                                   #
#                                                                              #
#  Captured clicks go out on leftMouseButtonPressed to every listener. With   #
#  Measure open while the person tool traced a shadow, both acted on every    #
#  click: each trace click also planted a measurement point.                  #
# --------------------------------------------------------------------------- #

def test_the_tool_that_took_capture_last_has_the_clicks(app, qtbot):
    viewer = _viewer(qtbot)
    measure, trace = _Tool(), _Tool()

    viewer.begin_point_capture(measure)
    assert viewer.click_is_for(measure)

    viewer.begin_point_capture(trace)          # a shadow trace starts
    assert viewer.click_is_for(trace)
    assert not viewer.click_is_for(measure)

    viewer.end_point_capture(trace)            # ...and ends
    assert viewer.click_is_for(measure)


def test_taking_capture_again_brings_a_tool_forward(app, qtbot):
    viewer = _viewer(qtbot)
    measure, trace = _Tool(), _Tool()
    viewer.begin_point_capture(measure)
    viewer.begin_point_capture(trace)

    viewer.begin_point_capture(measure)

    assert viewer.click_is_for(measure)
    assert not viewer.click_is_for(trace)


def test_without_capture_every_listener_has_the_clicks(app, qtbot):
    viewer = _viewer(qtbot)
    assert viewer.click_is_for(_Tool())


def test_an_anonymous_hold_cannot_be_told_apart_so_everyone_has_them(app, qtbot):
    viewer = _viewer(qtbot)
    measure = _Tool()
    viewer.begin_point_capture(measure)
    viewer.begin_point_capture()

    assert viewer.click_is_for(measure)
    assert viewer.click_is_for(_Tool())


def test_a_destroyed_tool_hands_the_clicks_back(app, qtbot):
    """Holds are weak: a tool deleted without end_point_capture must not keep
    the clicks from the one beneath it."""
    import gc
    viewer = _viewer(qtbot)
    measure, trace = _Tool(), _Tool()
    viewer.begin_point_capture(measure)
    viewer.begin_point_capture(trace)

    del trace
    gc.collect()

    assert viewer.click_is_for(measure)


# --------------------------------------------------------------------------- #
#  Presses on a draggable item (the person tool's handles)                     #
# --------------------------------------------------------------------------- #

def _handle(viewer, scene_pos=(2000, 1500)):
    from PySide6.QtWidgets import QGraphicsEllipseItem, QGraphicsItem
    handle = QGraphicsEllipseItem(-30, -30, 60, 60)
    handle.setFlag(QGraphicsItem.ItemIsMovable, True)
    handle.setPos(*scene_pos)
    viewer.scene.addItem(handle)
    on_screen = viewer.mapFromScene(handle.pos())
    return handle, (on_screen.x(), on_screen.y())


@pytest.mark.parametrize('scheme', ['classic', 'standard'])
def test_a_tool_that_leaves_handles_alone_lets_them_be_dragged(app, qtbot, scheme):
    """Measure: grabbing a person handle to move it used to plant a
    measurement point instead, and the handle stayed put."""
    viewer = _viewer(qtbot, scheme)
    handle, at = _handle(viewer)
    points = _clicks(viewer)
    measure = _Tool()        # held weakly by the viewer: keep it alive
    viewer.begin_point_capture(measure, over_items=False)
    before = QPointF(handle.pos())

    _press(viewer, at)
    _move(viewer, (at[0] + 40, at[1] + 30))
    _release(viewer, (at[0] + 40, at[1] + 30))

    assert points == []
    assert handle.pos() != before, "the handle moves with the drag"
    assert not viewer._isPanning and not getattr(viewer, '_isZooming', False)


@pytest.mark.parametrize('scheme', ['classic', 'standard'])
def test_a_tool_that_claims_handles_gets_the_click(app, qtbot, scheme):
    """The shadow trace starts at the person's feet, where the anchor handle
    sits: that click must land as a point."""
    viewer = _viewer(qtbot, scheme)
    handle, at = _handle(viewer)
    points = _clicks(viewer)
    trace = _Tool()          # held weakly by the viewer: keep it alive
    viewer.begin_point_capture(trace)
    before = QPointF(handle.pos())

    _press(viewer, at)
    _release(viewer, at)

    assert len(points) == 1
    assert handle.pos() == before


def test_off_a_handle_a_tool_that_leaves_handles_alone_still_gets_points(app, qtbot):
    viewer = _viewer(qtbot)
    _handle(viewer)
    points = _clicks(viewer)
    measure = _Tool()
    viewer.begin_point_capture(measure, over_items=False)

    _press(viewer, (100, 100))
    _release(viewer, (100, 100))

    assert len(points) == 1


def test_the_handle_rule_follows_the_tool_in_front(app, qtbot):
    """Measure (leaves handles) under a trace (claims them): while the trace
    runs a press on the anchor is a trace point; once it ends, a handle press
    drags again."""
    viewer = _viewer(qtbot)
    handle, at = _handle(viewer)
    points = _clicks(viewer)
    measure, trace = _Tool(), _Tool()
    viewer.begin_point_capture(measure, over_items=False)
    viewer.begin_point_capture(trace)

    _press(viewer, at)
    _release(viewer, at)
    assert len(points) == 1

    viewer.end_point_capture(trace)
    _press(viewer, at)
    _release(viewer, at)
    assert len(points) == 1
