"""The saved identifier colour is shared by the main window and the wizard.

They wrote it in different forms - the main window a tuple, the wizard
"r,g,b" - and the wizard read only its own. A colour picked in the main
window was silently dropped the next time the wizard opened, which showed its
built-in default instead. Both now read every form and write the same one.
"""

import inspect
from unittest.mock import MagicMock

import pytest
from PySide6.QtGui import QColor

from core.controllers.images.MainWindow import MainWindow
from core.controllers.images.guidePages.GeneralSettingsPage import GeneralSettingsPage

WIZARD_DEFAULT = QColor(0, 255, 0)


def _page(stored_settings):
    """A GeneralSettingsPage over stub widgets, with *stored_settings* saved."""
    settings_service = MagicMock()
    settings_service.get_setting.side_effect = (
        lambda name, default=None: stored_settings.get(name, default))
    wizard_data = {'identifier_color': QColor(WIZARD_DEFAULT)}
    page = GeneralSettingsPage(wizard_data, settings_service, MagicMock())
    page.maxProcessesSlider = MagicMock()
    page.processingResolutionSlider = MagicMock()
    return page, wizard_data


@pytest.mark.parametrize('stored', [
    (0, 85, 255),            # saved by the main window before this change
    [0, 85, 255],
    ['0', '85', '255'],
    '0,85,255',              # saved by the wizard, and by the main window now
    '(0, 85, 255)',
])
def test_wizard_shows_the_saved_colour_whichever_screen_saved_it(stored):
    page, wizard_data = _page({'IdentifierColor': stored})

    page.load_data()

    assert wizard_data['identifier_color'] == QColor(0, 85, 255)
    style = page.dialog.labelColorPreview.setStyleSheet.call_args.args[0]
    assert 'rgb(0, 85, 255)' in style


@pytest.mark.parametrize('unreadable', ['not a colour', (1, 2), '300,0,0'])
def test_wizard_keeps_its_default_when_the_saved_colour_is_unreadable(unreadable):
    page, wizard_data = _page({'IdentifierColor': unreadable})

    page.load_data()

    assert wizard_data['identifier_color'] == WIZARD_DEFAULT


@pytest.mark.parametrize('value, expected', [
    ((0, 85, 255), (0, 85, 255)),
    ('0,85,255', (0, 85, 255)),
    ('(0, 85, 255)', (0, 85, 255)),
    (['0', '85', '255'], (0, 85, 255)),
    (QColor(0, 85, 255), (0, 85, 255)),
    ('nonsense', (0, 255, 0)),
    (None, (0, 255, 0)),
])
def test_main_window_reads_every_stored_form(value, expected):
    assert MainWindow._normalize_color(None, value) == expected


def test_main_window_saves_the_colour_in_the_form_the_wizard_reads():
    """Read out of the source, as the start handler needs a full window to
    run: the colour must be stored through rgb_to_setting, never as the raw
    tuple an older wizard build cannot parse."""
    source = inspect.getsource(MainWindow._startButton_clicked)
    start = source.index("'IdentifierColor'")
    statement = source[source.rindex('set_setting(', 0, start):source.index('\n', start) + 1]

    assert 'ColorUtils.rgb_to_setting(' in statement
