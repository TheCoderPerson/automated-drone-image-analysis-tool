"""PersonReferenceDialog and MeasureDialog are built from their .ui forms.

CLAUDE.md 2.6: production dialogs are backed by a ``.ui`` under
``resources/views``, compiled to a committed ``*_ui.py``. These tests pin
the three things that conversion has to keep true:

* the widgets the dialog code drives are the form's (uic names every widget
  it creates; a widget built in Python has no object name), so the layout
  cannot quietly drift back into code;
* the committed ``*_ui.py`` is what ``pyside6-uic`` makes of the ``.ui``
  today, so an edit to one is not shipped without the other;
* every string in the form is translated, in the context the form compiles
  to - which must be the dialog's own class name, because that is the
  context its ``self.tr`` strings and the existing catalog entries use.
"""

import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6 import QtCore
from PySide6.QtCore import Qt

from core.services.SettingsService import SettingsService
from core.views.images.viewer.dialogs.MeasureDialog import MeasureDialog
from core.views.images.viewer.dialogs.PersonReferenceDialog import (
    PersonReferenceDialog,
    SETTING_SHOW_SITTING,
)
from core.views.images.viewer.ui.MeasureDialog_ui import Ui_MeasureDialog
from core.views.images.viewer.ui.PersonReferenceDialog_ui import Ui_PersonReferenceDialog

APP_ROOT = str(Path(__file__).resolve().parents[6])   # .../app
REPO_ROOT = os.path.dirname(APP_ROOT)
UI_DIR = os.path.join(REPO_ROOT, 'resources', 'views', 'images', 'viewer')
GENERATED_DIR = os.path.join(APP_ROOT, 'core', 'views', 'images', 'viewer', 'ui')
TRANSLATIONS_DIR = os.path.join(REPO_ROOT, 'translations')
LANGUAGES = ('en', 'es', 'it', 'nl')

FORMS = ('PersonReferenceDialog', 'MeasureDialog')

PERSON_WIDGETS = (
    'params_group', 'size_combo', 'standing_check', 'recumbent_check',
    'sitting_check', 'rotation_spin', 'shadow_check', 'terrain_check',
    'color_button', 'status_label', 'trace_swap_button', 'sun_label',
    'instructions_label', 'recenter_button', 'trace_shadow_button',
    'adjust_clock_button', 'flight_log_button', 'close_button',
)
MEASURE_WIDGETS = (
    'shadow_mode_checkbox', 'gsd_group', 'gsd_input', 'distance_group',
    'distance_display', 'shadow_group', 'shadow_height_display',
    'shadow_details', 'shadow_warnings', 'shadow_override_button',
    'instructions', 'clear_button', 'close_button',
)


@pytest.fixture
def isolated_settings(tmp_path, monkeypatch):
    """Redirect every SettingsService in this test to a temp INI file."""
    ini = str(tmp_path / "settings.ini")
    real_qsettings = QtCore.QSettings

    def factory(*args, **kwargs):
        return real_qsettings(ini, real_qsettings.IniFormat)

    monkeypatch.setattr('core.services.SettingsService.QtCore.QSettings', factory)
    return SettingsService()


def _person_dialog(qtbot, distance_unit='ft'):
    image_service = MagicMock()
    image_service.get_camera_intrinsics.return_value = None  # no camera
    dialog = PersonReferenceDialog(
        None, MagicMock(), image_service, 'does-not-exist.jpg', distance_unit)
    qtbot.addWidget(dialog)
    return dialog


def _measure_dialog(qtbot, gsd=5.0):
    dialog = MeasureDialog(None, MagicMock(), gsd, 'm')
    qtbot.addWidget(dialog)
    return dialog


# ---------------------------------------------------------------------------
# The dialogs are built from the forms
# ---------------------------------------------------------------------------

def test_person_reference_dialog_is_built_from_its_form(app, qtbot, isolated_settings):
    dialog = _person_dialog(qtbot)

    assert isinstance(dialog, Ui_PersonReferenceDialog)
    for name in PERSON_WIDGETS:
        assert getattr(dialog, name).objectName() == name, name


def test_measure_dialog_is_built_from_its_form(app, qtbot):
    """MeasureDialog's own builder was called ``setupUi``: kept, it would
    shadow the generated method and the form would never be loaded."""
    dialog = _measure_dialog(qtbot)

    assert isinstance(dialog, Ui_MeasureDialog)
    for name in MEASURE_WIDGETS:
        assert getattr(dialog, name).objectName() == name, name


def test_person_reference_runtime_state_survives_the_conversion(
        app, qtbot, isolated_settings):
    """What the .ui cannot say is still applied in code."""
    isolated_settings.set_setting(SETTING_SHOW_SITTING, True)
    dialog = _person_dialog(qtbot, distance_unit='m')

    assert dialog.windowFlags() & Qt.WindowStaysOnTopHint
    assert not dialog.isModal()
    assert dialog.minimumWidth() == 340
    # Size list: six classes, labelled in the operator's unit, keyed stably.
    assert dialog.size_combo.count() == 6
    assert dialog.size_combo.itemData(0) == 'large_adult'
    assert 'cm' in dialog.size_combo.itemText(0)
    assert dialog.size_combo.currentData() == 'average_adult'
    # Saved toggles are restored onto the form's checkboxes.
    assert dialog.sitting_check.isChecked()
    # Conditional controls start hidden; the rotation wraps through north.
    for name in ('trace_swap_button', 'adjust_clock_button', 'flight_log_button'):
        assert getattr(dialog, name).isHidden(), name
    assert dialog.rotation_spin.wrapping()
    assert (dialog.rotation_spin.minimum(), dialog.rotation_spin.maximum()) == (0, 359)
    assert dialog.rotation_spin.suffix() == '°'
    assert dialog.color_button.minimumWidth() == dialog.color_button.maximumWidth() == 60


def test_measure_runtime_state_and_wiring_survive_the_conversion(app, qtbot, monkeypatch):
    overrides = []
    monkeypatch.setattr(MeasureDialog, '_on_shadow_override_clicked',
                        lambda self: overrides.append(True))
    dialog = _measure_dialog(qtbot, gsd=3.25)

    assert dialog.windowFlags() & Qt.WindowStaysOnTopHint
    assert dialog.minimumWidth() == 320
    assert dialog.gsd_input.text() == '3.25'
    assert dialog.shadow_group.isHidden()
    assert dialog.shadow_override_button.isHidden()
    assert dialog.instructions.text().startswith('Click on the image')

    dialog.shadow_override_button.click()
    assert overrides == [True]

    dialog.first_point = object()
    dialog.clear_button.click()
    assert dialog.first_point is None

    dialog.show()
    dialog.close_button.click()
    assert not dialog.isVisible()


# ---------------------------------------------------------------------------
# The committed module is what uic makes of the form
# ---------------------------------------------------------------------------

def _uic_version(text):
    match = re.search(r'Qt User Interface Compiler version (\S+)', text)
    return match.group(1) if match else None


@pytest.mark.parametrize('form', FORMS)
def test_generated_module_is_current(form, tmp_path):
    uic = shutil.which('pyside6-uic')
    if uic is None:
        pytest.skip('pyside6-uic is not installed')
    committed_path = os.path.join(GENERATED_DIR, f'{form}_ui.py')
    with open(committed_path, encoding='utf-8') as handle:
        committed = handle.read().replace('\r\n', '\n')
    installed = subprocess.run([uic, '--version'], capture_output=True, text=True).stdout
    installed_version = installed.split()[-1] if installed.split() else None
    if installed_version != _uic_version(committed):
        pytest.skip(f'uic {installed_version} differs from the {_uic_version(committed)} '
                    'the module was generated with')

    fresh_path = tmp_path / f'{form}_ui.py'
    subprocess.run([uic, '--from-imports', os.path.join(UI_DIR, f'{form}.ui'),
                    '-o', str(fresh_path)], check=True)
    fresh = fresh_path.read_text(encoding='utf-8').replace('\r\n', '\n')

    assert fresh == committed, (
        f'{form}_ui.py is out of date with {form}.ui: run python setup.py build_res')


# ---------------------------------------------------------------------------
# Every form string is translated, in the dialog's own context
# ---------------------------------------------------------------------------

def _form_strings(form):
    """(form class, translatable source strings) of a .ui file."""
    root = ET.parse(os.path.join(UI_DIR, f'{form}.ui')).getroot()
    strings = {node.text for node in root.iter('string')
               if node.text and node.get('notr') != 'true'}
    return root.findtext('class'), strings


def _context_messages(language, context):
    """source -> (translation, finished) for one context of a catalog."""
    root = ET.parse(os.path.join(TRANSLATIONS_DIR, f'app_{language}.ts')).getroot()
    for ctx in root.iter('context'):
        if ctx.findtext('name') != context:
            continue
        messages = {}
        for message in ctx.iter('message'):
            translation = message.find('translation')
            finished = translation is not None and translation.get('type') not in (
                'unfinished', 'obsolete', 'vanished')
            messages[message.findtext('source')] = (
                translation.text if translation is not None else None, finished)
        return messages
    return {}


@pytest.mark.parametrize('form', FORMS)
def test_form_class_is_the_dialogs_translation_context(form):
    form_class, _strings = _form_strings(form)
    assert form_class == form


@pytest.mark.parametrize('language', LANGUAGES)
@pytest.mark.parametrize('form', FORMS)
def test_every_form_string_is_translated(form, language):
    form_class, strings = _form_strings(form)
    messages = _context_messages(language, form_class)

    missing = sorted(s for s in strings if s not in messages)
    unfinished = sorted(s for s in strings
                        if s in messages and not (messages[s][1] and messages[s][0]))
    assert not missing, f'{language}: not extracted: {missing}'
    assert not unfinished, f'{language}: untranslated: {unfinished}'
