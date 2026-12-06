"""MeasureDialog against a real image viewer: clicks in, navigation untouched.

The dialog used to switch the viewer's zoom, pan and box-zoom button off and
restore saved copies on close. That froze navigation while measuring, let a
double click reset the zoom, left the viewer locked if the dialog was
dismissed with Esc, and - if the control scheme changed while it was open -
put the old scheme's button binding back afterwards.
"""

import pytest
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QMouseEvent, QPixmap
from PySide6.QtWidgets import QApplication, QDialog

from core.views.images.viewer.dialogs.MeasureDialog import MeasureDialog
from core.views.images.viewer.widgets.QtImageViewer import QtImageViewer


@pytest.fixture(scope='session')
def app():
    return QApplication.instance() or QApplication([])


class _Host:
    aoi_creation_mode = False

    def keyPressEvent(self, ev):
        pass


@pytest.fixture
def viewer(app, qtbot):
    image_viewer = QtImageViewer(_Host())
    qtbot.addWidget(image_viewer)
    pixmap = QPixmap(4000, 3000)
    pixmap.fill(Qt.darkGray)
    image_viewer.setImage(pixmap)
    image_viewer.resize(800, 600)
    image_viewer.show()
    qtbot.waitExposed(image_viewer)
    return image_viewer


def _dialog(qtbot, viewer):
    # Callers keep the returned dialog: the viewer holds capture owners
    # weakly, so a dialog nothing references would release its capture.
    dialog = MeasureDialog(None, viewer, 5.0, 'm')
    qtbot.addWidget(dialog)
    return dialog


def _mouse(kind, pos, button=Qt.LeftButton, buttons=None):
    point = QPointF(*pos)
    return QMouseEvent(kind, point, point, button,
                       button if buttons is None else buttons, Qt.NoModifier)


def _click(viewer, pos):
    viewer.mousePressEvent(_mouse(QEvent.MouseButtonPress, pos))
    viewer.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, pos, buttons=Qt.NoButton))


def _wheel_zoom(viewer, notches=1):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QWheelEvent
    point = QPointF(400, 300)
    viewer.wheelEvent(QWheelEvent(point, point, QPoint(0, 0), QPoint(0, 120 * notches),
                                  Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))


def _style(item):
    """(brush colour or None for hollow, pen colour) of a marker or line."""
    brush = None
    if hasattr(item, 'brush') and item.brush().style() != Qt.NoBrush:
        brush = item.brush().color().name()
    return brush, item.pen().color().name()


def test_opening_measure_leaves_pan_and_zoom_enabled(viewer, qtbot):
    dialog = _dialog(qtbot, viewer)

    assert viewer.canZoom is True
    assert viewer.canPan is True
    assert viewer.regionZoomButton == Qt.LeftButton, "the scheme's bindings are not touched"
    assert viewer._point_capture_active
    assert dialog.image_viewer is viewer


def test_clicks_become_measurement_points(viewer, qtbot):
    dialog = _dialog(qtbot, viewer)

    _click(viewer, (300, 200))
    assert dialog.first_point is not None
    assert dialog.measuring is True

    _click(viewer, (500, 400))
    assert dialog.second_point is not None
    assert dialog.measuring is False
    assert viewer.zoomStack == [], "a measurement click must not box-zoom"


def test_view_can_be_panned_between_the_two_points(viewer, qtbot):
    """The reason to keep navigation: the second point is often off screen."""
    dialog = _dialog(qtbot, viewer)
    viewer.zoomToArea((2000, 1500), 6)
    _click(viewer, (300, 200))
    first = QPointF(dialog.first_point)
    before = QRectF(viewer.zoomStack[-1])

    viewer.mousePressEvent(_mouse(QEvent.MouseButtonPress, (400, 300), Qt.RightButton))
    viewer.mouseMoveEvent(_mouse(QEvent.MouseMove, (250, 300), Qt.NoButton, Qt.RightButton))
    viewer.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, (250, 300), Qt.RightButton, Qt.NoButton))

    assert viewer.zoomStack[-1].left() > before.left(), "right-drag must pan while measuring"
    assert dialog.first_point == first, "panning must not disturb the measurement"
    assert dialog.measuring is True


def test_double_click_places_both_points_without_resetting_zoom(viewer, qtbot):
    dialog = _dialog(qtbot, viewer)
    viewer.zoomToArea((2000, 1500), 6)
    held = QRectF(viewer.zoomStack[-1])

    _click(viewer, (300, 200))
    viewer.mouseDoubleClickEvent(_mouse(QEvent.MouseButtonDblClick, (300, 200)))
    viewer.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, (300, 200), buttons=Qt.NoButton))

    assert dialog.second_point is not None
    assert viewer.zoomStack == [held]


def test_closing_hands_the_viewer_back(viewer, qtbot):
    dialog = _dialog(qtbot, viewer)
    dialog.show()

    dialog.close()

    assert not viewer._point_capture_active
    assert viewer.canZoom is True and viewer.canPan is True
    # The left button box-zooms again.
    viewer.mousePressEvent(_mouse(QEvent.MouseButtonPress, (200, 150)))
    assert viewer._isZooming
    viewer.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, (200, 150), buttons=Qt.NoButton))


def test_escape_hands_the_viewer_back_too(viewer, qtbot):
    """Esc calls reject(), which never raises a closeEvent."""
    dialog = _dialog(qtbot, viewer)
    dialog.show()
    finished = []
    dialog.finished.connect(finished.append)

    dialog.reject()

    assert finished == [QDialog.Rejected]
    assert not viewer._point_capture_active


def test_closing_removes_the_measurement_overlay(viewer, qtbot):
    dialog = _dialog(qtbot, viewer)
    dialog.show()
    _click(viewer, (300, 200))
    _click(viewer, (500, 400))
    items_while_measuring = len(viewer.scene.items())

    dialog.close()

    assert len(viewer.scene.items()) < items_while_measuring
    assert len(viewer.scene.items()) == 1, "only the image itself remains"


def test_clicks_after_close_do_not_reach_the_dialog(viewer, qtbot):
    dialog = _dialog(qtbot, viewer)
    dialog.show()
    dialog.close()
    viewer.begin_point_capture()            # some other tool is collecting now

    _click(viewer, (300, 200))

    assert dialog.first_point is None


def test_scheme_change_while_open_survives_closing(viewer, qtbot):
    """Closing used to restore the box-zoom button saved at open time, so a
    switch to 'standard' made meanwhile came back as left-drag = box zoom."""
    dialog = _dialog(qtbot, viewer)
    dialog.show()

    viewer.set_control_scheme('standard')
    dialog.close()

    assert viewer.regionZoomButton is None
    assert viewer.panButton == Qt.LeftButton
    viewer.zoomToArea((2000, 1500), 6)
    viewer.mousePressEvent(_mouse(QEvent.MouseButtonPress, (300, 200)))
    assert viewer._isPanning, "left-drag must pan in the standard scheme"
    assert not viewer._isZooming
    viewer.mouseReleaseEvent(_mouse(QEvent.MouseButtonRelease, (300, 200), buttons=Qt.NoButton))


def test_measure_does_not_end_another_tools_capture(viewer, qtbot):
    viewer.begin_point_capture()            # e.g. a shadow trace in progress
    dialog = _dialog(qtbot, viewer)
    dialog.show()

    dialog.close()

    assert viewer._point_capture_active


def test_shadow_markers_keep_their_colours_when_zooming(viewer, qtbot):
    """Zooming rebuilt the markers in the distance palette: the gold base disc
    and hollow tip ring became red discs and the gold line green."""
    dialog = _dialog(qtbot, viewer)
    dialog.shadow_mode_checkbox.setChecked(True)

    _click(viewer, (300, 200))
    base_style = _style(dialog.point1_item)
    _wheel_zoom(viewer)
    assert _style(dialog.point1_item) == base_style

    _click(viewer, (500, 350))
    tip_style, line_style = _style(dialog.point2_item), _style(dialog.line_item)
    assert tip_style[0] is None, "the tip is a hollow ring"
    _wheel_zoom(viewer, notches=2)

    assert _style(dialog.point1_item) == base_style
    assert _style(dialog.point2_item) == tip_style
    assert _style(dialog.line_item) == line_style


@pytest.mark.parametrize('shadow', [False, True])
def test_markers_stay_the_same_size_on_screen_when_zooming(viewer, qtbot, shadow):
    dialog = _dialog(qtbot, viewer)
    dialog.shadow_mode_checkbox.setChecked(shadow)
    _click(viewer, (300, 200))
    _click(viewer, (500, 350))

    def screen_width(item):
        """The item's width in viewport pixels, however it is drawn."""
        transform = item.deviceTransform(viewer.viewportTransform())
        return transform.mapRect(item.boundingRect()).width()

    def screen_pen(item):
        pen = item.pen()
        return pen.widthF() if pen.isCosmetic() else pen.widthF() * viewer.getZoom()

    def on_screen():
        return (screen_width(dialog.point1_item),
                screen_pen(dialog.point2_item),
                screen_pen(dialog.line_item))

    before = on_screen()
    _wheel_zoom(viewer, notches=3)

    assert on_screen() == pytest.approx(before)
    assert dialog.point1_item.scene() is viewer.scene, "still drawn after the zoom"


def test_releasing_twice_is_harmless(viewer, qtbot):
    dialog = _dialog(qtbot, viewer)
    dialog.show()
    dialog.close()
    dialog.done(QDialog.Rejected)
    assert not viewer._point_capture_active
