"""
WheelEventBlocker - Event filter that stops the mouse wheel from changing a widget's value.
"""

from PySide6.QtCore import QEvent, QObject


class WheelEventBlocker(QObject):
    """Swallow wheel events for the widgets this filter is installed on.

    Qt combo boxes step to the next entry when the wheel turns over them, even
    without focus. For a control that sits beside a scrollable list and whose
    entries trigger work (re-sorting, opening a dialog), that turns ordinary
    scrolling into unintended changes. Installing this filter leaves the
    widget fully usable by click and keyboard while ignoring the wheel.
    """

    def eventFilter(self, watched, event):
        """Consume wheel events; let everything else through.

        Args:
            watched: The object the event was sent to.
            event: The event being delivered.

        Returns:
            bool: True when the event was a wheel event (and is consumed).
        """
        if event.type() == QEvent.Wheel:
            event.ignore()
            return True
        return super().eventFilter(watched, event)
