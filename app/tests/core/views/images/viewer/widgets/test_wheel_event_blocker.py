"""Tests for WheelEventBlocker."""

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox

from core.views.images.viewer.widgets.WheelEventBlocker import WheelEventBlocker


def _combo(qtbot):
    combo = QComboBox()
    combo.addItems(["one", "two", "three"])
    qtbot.addWidget(combo)
    combo.show()
    return combo


def _wheel(widget, delta=-120):
    center = widget.rect().center()
    event = QWheelEvent(QPointF(center), QPointF(widget.mapToGlobal(center)),
                        QPoint(0, 0), QPoint(0, delta), Qt.NoButton, Qt.NoModifier,
                        Qt.NoScrollPhase, False)
    QApplication.sendEvent(widget, event)
    return event


def test_unguarded_combo_steps_on_wheel(qtbot):
    """Control: the behaviour the blocker exists to stop (and proof the
    synthetic wheel event reaches the combo box at all)."""
    combo = _combo(qtbot)

    _wheel(combo)

    assert combo.currentIndex() == 1


def test_wheel_does_not_change_a_guarded_combo(qtbot):
    combo = _combo(qtbot)
    blocker = WheelEventBlocker(combo)
    combo.installEventFilter(blocker)
    changes = []
    combo.currentIndexChanged.connect(changes.append)
    combo.activated.connect(changes.append)

    for delta in (-120, -120, 120, -240):
        _wheel(combo, delta)

    assert combo.currentIndex() == 0
    assert changes == []


def test_blocked_wheel_event_is_left_unaccepted(qtbot):
    """Ignored, so an enclosing scroll area may still use it."""
    combo = _combo(qtbot)
    blocker = WheelEventBlocker(combo)
    combo.installEventFilter(blocker)

    event = _wheel(combo)

    assert not event.isAccepted()


def test_other_input_still_reaches_a_guarded_combo(qtbot):
    combo = _combo(qtbot)
    blocker = WheelEventBlocker(combo)
    combo.installEventFilter(blocker)

    QTest.keyClick(combo, Qt.Key_Down)

    assert combo.currentIndex() == 1
