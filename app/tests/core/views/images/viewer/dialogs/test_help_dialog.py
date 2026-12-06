"""HelpDialog: its frame comes from HelpDialog.ui and every visible phrase is translated.

The help text is HTML assembled at runtime from self.tr() pieces, so the tests
here check the three things that make that translation real rather than
nominal: nothing visible bypasses tr(), every string tr() is asked for has a
finished entry in each catalog, and a translator serving those entries
actually changes what the operator reads. The translator is built from the
.ts files (compiled .qm files are not committed), going through the same
QCoreApplication.translate path the shipped .qm takes.
"""

import os
import re
import xml.etree.ElementTree as ET

import pytest
from PySide6.QtCore import QCoreApplication, Qt, QTranslator
from PySide6.QtWidgets import QPushButton, QTextEdit

from core.views.images.viewer.dialogs.HelpDialog import HelpDialog

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), *['..'] * 7))
_LANGS = ('es', 'it', 'nl')
# Key names shown as-is in every language (the single-letter shortcuts), and
# the placeholder shown when a toolbar icon is unavailable.
_UNTRANSLATED = re.compile(r'[FRHMACGEZDS?]*')
# Markup a translation must carry over: tags, entities that draw a symbol
# (&amp; is just "&", which a translation may spell as a word), placeholders.
_MARKUP = re.compile(r'</?[a-z]+[^>]*>|&(?!amp;)[a-z]+;|\{[a-z_]+\}')


def _catalog(lang):
    """{source: translation} for the HelpDialog context's finished entries."""
    path = os.path.join(_ROOT, 'translations', f'app_{lang}.ts')
    for context in ET.parse(path).getroot().iter('context'):
        if context.findtext('name') == 'HelpDialog':
            return {
                message.findtext('source'): message.find('translation').text
                for message in context.iter('message')
                if message.find('translation').get('type') is None and message.find('translation').text
            }
    return {}


class _CatalogTranslator(QTranslator):
    """Serves one context's entries the way an installed .qm would."""

    def __init__(self, context, entries):
        super().__init__()
        self._context = context
        self._entries = entries

    def translate(self, context, source, disambiguation=None, n=-1):
        if context == self._context:
            return self._entries.get(source)
        return None


@pytest.fixture
def translated(qapp):
    """Install a catalog-backed translator for the test, removing it afterwards."""
    installed = []

    def install(lang):
        translator = _CatalogTranslator('HelpDialog', _catalog(lang))
        QCoreApplication.installTranslator(translator)
        installed.append(translator)

    yield install
    for translator in installed:
        QCoreApplication.removeTranslator(translator)


def _requested_strings(monkeypatch, qtbot):
    """Every string the dialog passes to tr() while building its content."""
    requested = []

    def record(self, text):
        requested.append(text)
        return text

    monkeypatch.setattr(HelpDialog, 'tr', record)
    dialog = HelpDialog(None)
    qtbot.addWidget(dialog)
    return requested


def _plain(dialog):
    return dialog.help_text.toPlainText()


# ---------------------------------------------------------------------------
# Frame
# ---------------------------------------------------------------------------

def test_frame_comes_from_the_ui(qtbot):
    dialog = HelpDialog(None)
    qtbot.addWidget(dialog)

    assert isinstance(dialog.help_text, QTextEdit)
    assert dialog.help_text.isReadOnly()
    assert isinstance(dialog.close_button, QPushButton)
    assert dialog.windowTitle() == 'Viewer Help'
    assert dialog.close_button.text() == 'Close'
    assert not dialog.isModal()


def test_close_button_closes_the_dialog(qtbot):
    dialog = HelpDialog(None)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)

    qtbot.mouseClick(dialog.close_button, Qt.LeftButton)

    assert not dialog.isVisible()


def test_english_content_is_unchanged_without_a_translator(qtbot):
    dialog = HelpDialog(None)
    qtbot.addWidget(dialog)
    text = _plain(dialog)

    assert 'ADIAT Image Viewer Help' in text
    assert 'Open the measurement tool for distance measurements.' in text
    assert 'Similar & Nearby (Groups)' in text      # &amp; renders as "&"
    assert '“#46 → #12”' in text                  # &rarr; renders as an arrow


# ---------------------------------------------------------------------------
# Nothing visible bypasses tr()
# ---------------------------------------------------------------------------

def test_every_visible_phrase_goes_through_tr(monkeypatch, qtbot):
    """With tr() blanking everything, only the single-letter key names are left."""
    monkeypatch.setattr(HelpDialog, 'tr', lambda self, text: '')
    dialog = HelpDialog(None)
    qtbot.addWidget(dialog)

    leftover = re.sub(r'\s+', '', _plain(dialog))

    assert _UNTRANSLATED.fullmatch(leftover), leftover


def test_tr_is_only_asked_for_literal_text(monkeypatch, qtbot):
    """pyside6-lupdate extracts literals only; a string built at runtime would
    reach tr() with no catalog entry to find."""
    requested = _requested_strings(monkeypatch, qtbot)

    assert requested
    assert all('{' not in text for text in requested)


# ---------------------------------------------------------------------------
# Catalogs
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('lang', _LANGS)
def test_every_requested_string_has_a_finished_translation(lang, monkeypatch, qtbot):
    requested = set(_requested_strings(monkeypatch, qtbot))

    missing = requested - set(_catalog(lang))

    assert not missing, f'app_{lang}.ts HelpDialog lacks: {sorted(missing)}'


@pytest.mark.parametrize('lang', _LANGS)
def test_translations_keep_the_markup(lang):
    """A dropped </b> or entity would bold the rest of the help page or print raw markup."""
    for source, translation in _catalog(lang).items():
        assert sorted(_MARKUP.findall(translation)) == sorted(_MARKUP.findall(source)), (lang, source)
        assert not re.search(r'&(?![a-z]+;)', translation), (lang, source)


@pytest.mark.parametrize('lang', _LANGS)
def test_dialog_reads_in_the_catalog_language(lang, translated, qtbot):
    catalog = _catalog(lang)
    translated(lang)

    dialog = HelpDialog(None)
    qtbot.addWidget(dialog)
    text = _plain(dialog)

    assert dialog.windowTitle() == catalog['Viewer Help']
    assert dialog.close_button.text() == catalog['Close']
    for source in ('ADIAT Image Viewer Help', 'Open the measurement tool for distance measurements.',
                   'Click on GPS coordinates in status bar to:'):
        assert catalog[source] != source
        assert catalog[source] in text
        assert source not in text
