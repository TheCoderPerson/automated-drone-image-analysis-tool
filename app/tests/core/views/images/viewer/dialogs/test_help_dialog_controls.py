"""Help: the Main Image Area section describes the controls that exist.

It listed only the classic scheme, said "Right Click - Pan the image" (true
of neither scheme: classic pans on right-DRAG, and a right click opens the
menu in both), and left out Space-drag, Shift+scroll, + / -, double-click
reset and the context menu.
"""

import re

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from core.views.images.viewer.dialogs.HelpDialog import HelpDialog


@pytest.fixture(scope='session')
def app():
    return QApplication.instance() or QApplication([])


class _Image:
    def __init__(self, scheme):
        self.scheme = scheme

    def control_scheme(self):
        return self.scheme


class _ViewerParent(QWidget):
    def __init__(self, scheme):
        super().__init__()
        self.main_image = _Image(scheme)


def _dialog(qtbot, scheme=None):
    parent = None
    if scheme is not None:
        parent = _ViewerParent(scheme)
        qtbot.addWidget(parent)
    dialog = HelpDialog(parent)
    if parent is None:
        qtbot.addWidget(dialog)
    return dialog


def _main_image_section(dialog):
    """The Main Image Area part of the generated HTML."""
    html = dialog.get_help_content()
    start = html.index("<h3>Main Image Area</h3>")
    end = html.index("<h3>AOI Thumbnail Panel</h3>")
    return html[start:end]


def _rows(section):
    """{control: action} for every table row in *section*."""
    return dict(re.findall(r"<tr><td>(.*?)</td><td>(.*?)</td></tr>", section, flags=re.S))


def _table_after(section, heading_text):
    """The rows of the table that follows the heading containing *heading_text*."""
    start = section.index(heading_text)
    table_start = section.index("<table>", start)
    table_end = section.index("</table>", table_start)
    return _rows(section[table_start:table_end])


def test_right_click_is_no_longer_described_as_pan(app, qtbot):
    rows = _rows(_main_image_section(_dialog(qtbot)))
    assert "menu" in rows["Right Click"]
    assert "Pan" not in rows["Right Click"]
    assert "GPS" in rows["Right Click"]


def test_both_schemes_are_described_with_their_own_bindings(app, qtbot):
    section = _main_image_section(_dialog(qtbot))

    classic = _table_after(section, "ADIAT classic controls")
    assert "zoom" in classic["Left Click + Drag"]
    assert classic["Right Click + Drag"] == "Pan the image"

    standard = _table_after(section, "Standard controls")
    assert standard["Left Click + Drag"] == "Pan the image"
    assert "zoom" in standard["Shift + Left Click + Drag"]


def test_previously_missing_controls_are_listed(app, qtbot):
    rows = _table_after(_main_image_section(_dialog(qtbot)), "Both control schemes")
    assert "Pan" in rows["Space + Left Click + Drag"]
    assert "Grid Review" in rows["Space + Left Click + Drag"]
    assert "Pan" in rows["Shift + Scroll Wheel"]
    assert "Zoom" in rows["+ / - keys"]
    assert "whole image" in rows["Double Click"]
    assert "cursor" in rows["Scroll Wheel"]
    assert "magnifier" in rows["Middle Click"]
    assert "point" in rows["While measuring"]


def test_section_points_at_the_preference(app, qtbot):
    section = _main_image_section(_dialog(qtbot))
    assert "Image Viewer Controls" in section
    assert "Preferences" in section


@pytest.mark.parametrize("scheme, in_use, not_in_use", [
    ('classic', "ADIAT classic controls (in use)", "Standard controls (in use)"),
    ('standard', "Standard controls (in use)", "ADIAT classic controls (in use)"),
])
def test_the_active_scheme_is_marked(app, qtbot, scheme, in_use, not_in_use):
    section = _main_image_section(_dialog(qtbot, scheme))
    assert in_use in section
    assert not_in_use not in section


def test_no_scheme_is_marked_without_a_viewer(app, qtbot):
    assert "(in use)" not in _main_image_section(_dialog(qtbot))


def test_reshowing_picks_up_a_scheme_changed_in_between(app, qtbot):
    """The viewer keeps one Help dialog and re-shows it."""
    dialog = _dialog(qtbot, 'classic')
    dialog.show()
    assert "ADIAT classic controls (in use)" in dialog.text_edit.toPlainText()
    dialog.hide()

    dialog.parent_viewer.main_image.scheme = 'standard'
    dialog.show()

    assert "Standard controls (in use)" in dialog.text_edit.toPlainText()
    assert "ADIAT classic controls (in use)" not in dialog.text_edit.toPlainText()


def test_refresh_keeps_the_scroll_position(app, qtbot):
    dialog = _dialog(qtbot, 'classic')
    dialog.show()
    qtbot.waitExposed(dialog)
    scroll_bar = dialog.text_edit.verticalScrollBar()
    assert scroll_bar.maximum() > 200, "the help text should be long enough to scroll"
    scroll_bar.setValue(200)

    dialog.refresh_content()

    assert scroll_bar.value() == 200


def test_translated_text_cannot_break_the_markup(app, qtbot, monkeypatch):
    """Translations are data; a stray '<' must be shown, not parsed."""
    dialog = _dialog(qtbot)
    monkeypatch.setattr(dialog, 'tr', lambda text: "a < b & c" if text == "Pan the image" else text)

    section = _main_image_section(dialog)

    assert "a &lt; b &amp; c" in section
    assert "a < b & c" not in section


def test_the_rest_of_the_help_is_untouched(app, qtbot):
    html = _dialog(qtbot).get_help_content()
    assert "Keyboard Shortcuts" in html
    assert "<h3>AOI Thumbnail Panel</h3>" in html
    assert "Copy AOI Data" in html
