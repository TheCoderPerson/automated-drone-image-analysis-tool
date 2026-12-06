"""Tests for helpers.WidgetHelper."""

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (QApplication, QComboBox, QLabel, QLineEdit, QPushButton, QVBoxLayout,
                               QWidget)

from helpers.WidgetHelper import guard_combo_input, hand_off_focus, retire_widget


@pytest.fixture(scope='session')
def app():
    return QApplication.instance() or QApplication([])


def test_retire_hides_immediately_and_leaves_layout(app, qtbot):
    """The point of the helper: hidden NOW, destroyed later.

    deleteLater alone leaves the widget visible until the event loop runs its
    deferred-delete pass, so a swap followed by long synchronous work paints
    the retired panel under its replacement.
    """
    host = QWidget()
    qtbot.addWidget(host)
    layout = QVBoxLayout(host)
    outgoing = QLabel("outgoing", host)
    layout.addWidget(outgoing)
    host.show()
    qtbot.waitExposed(host)
    assert not outgoing.isHidden()

    retire_widget(outgoing, layout)

    # No event-loop turn has happened yet - exactly the field condition.
    assert outgoing.isHidden()
    assert layout.indexOf(outgoing) == -1


def test_retire_without_layout_still_hides(app, qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    widget = QLabel("floating", host)
    host.show()
    qtbot.waitExposed(host)

    retire_widget(widget)

    assert widget.isHidden()


def test_retire_none_is_a_noop(app):
    retire_widget(None)          # no guard needed at call sites
    retire_widget(None, None)


def _button_row(qtbot):
    """Host with three buttons: the one clicked, its successor, an unrelated one."""
    host = QWidget()
    qtbot.addWidget(host)
    layout = QVBoxLayout(host)
    clicked = QPushButton("Connect", host)
    successor = QPushButton("Disconnect", host)
    unrelated = QPushButton("Start Recording", host)
    for button in (clicked, successor, unrelated):
        layout.addWidget(button)
    host.show()
    qtbot.waitExposed(host)
    return host, clicked, successor, unrelated


def test_hand_off_focus_names_the_successor(app, qtbot):
    """Without this, Qt picks the successor: the next widget created."""
    host, clicked, successor, unrelated = _button_row(qtbot)
    clicked.setFocus(Qt.OtherFocusReason)

    hand_off_focus(successor, clicked)
    clicked.setEnabled(False)

    assert host.focusWidget() is successor
    assert host.focusWidget() is not unrelated


def test_hand_off_focus_leaves_focus_elsewhere_alone(app, qtbot):
    """Only a widget that actually holds focus triggers the handoff."""
    host, clicked, successor, unrelated = _button_row(qtbot)
    unrelated.setFocus(Qt.OtherFocusReason)

    hand_off_focus(successor, clicked)

    assert host.focusWidget() is unrelated


def test_hand_off_focus_clears_focus_when_the_target_refuses_it(app, qtbot):
    """A disabled target cannot take focus, so clear it rather than leave the chain walk armed."""
    host, clicked, successor, _unrelated = _button_row(qtbot)
    successor.setEnabled(False)
    clicked.setFocus(Qt.OtherFocusReason)

    hand_off_focus(successor, clicked)

    assert host.focusWidget() is None


def test_hand_off_focus_skips_none_entries(app, qtbot):
    """Call sites list optional controls without guarding each one."""
    host, clicked, successor, _unrelated = _button_row(qtbot)
    clicked.setFocus(Qt.OtherFocusReason)

    hand_off_focus(successor, None, clicked, None)

    assert host.focusWidget() is successor


# ---------------------------------------------------------------------------
# guard_combo_input
# ---------------------------------------------------------------------------

def _combo_host(qtbot, guarded=True):
    """Shown host with a line edit, then a three-item combo parked on item 1."""
    host = QWidget()
    qtbot.addWidget(host)
    layout = QVBoxLayout(host)
    line_edit = QLineEdit(host)
    combo = QComboBox(host)
    combo.addItems(["first", "second", "third"])
    combo.setCurrentIndex(1)
    layout.addWidget(line_edit)
    layout.addWidget(combo)
    if guarded:
        guard_combo_input(combo)
    host.show()
    qtbot.waitExposed(host)
    return host, line_edit, combo


def _wheel(combo, steps=-1):
    centre = QPointF(combo.rect().center())
    event = QWheelEvent(centre, QPointF(combo.mapToGlobal(centre.toPoint())), QPoint(0, 0),
                        QPoint(0, 120 * steps), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(combo, event)


def test_unguarded_combo_changes_on_wheel(app, qtbot):
    """Control: the wheel event used below does change a plain combo."""
    _host, _line_edit, combo = _combo_host(qtbot, guarded=False)
    _wheel(combo)
    assert combo.currentIndex() != 1


def test_guarded_combo_ignores_wheel_while_closed(app, qtbot):
    _host, _line_edit, combo = _combo_host(qtbot)
    changes = []
    combo.currentIndexChanged.connect(changes.append)

    _wheel(combo, -1)
    _wheel(combo, 1)

    assert combo.currentIndex() == 1
    assert changes == []


def test_guarded_combo_does_not_take_focus_on_click(app, qtbot):
    _host, line_edit, combo = _combo_host(qtbot)
    line_edit.setFocus()
    qtbot.waitUntil(line_edit.hasFocus)

    qtbot.mouseClick(combo, Qt.LeftButton)   # opens the popup
    combo.hidePopup()

    assert not combo.hasFocus()
    assert combo.focusPolicy() == Qt.TabFocus


def test_guarded_combo_is_still_reachable_with_tab(app, qtbot):
    host, line_edit, combo = _combo_host(qtbot)
    host.activateWindow()
    line_edit.setFocus()
    qtbot.waitUntil(line_edit.hasFocus)

    qtbot.keyClick(line_edit, Qt.Key_Tab)

    assert combo.hasFocus()


def test_guard_is_installed_once(app, qtbot):
    _host, _line_edit, combo = _combo_host(qtbot)
    guard_combo_input(combo)
    guard_combo_input(combo)
    guards = [child for child in combo.children() if child.objectName() == "closedComboWheelGuard"]
    assert len(guards) == 1


def test_guard_none_is_a_noop(app):
    guard_combo_input(None)
