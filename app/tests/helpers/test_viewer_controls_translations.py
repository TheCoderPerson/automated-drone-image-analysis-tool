"""The viewer-control strings are translated, not merely extracted.

The control-scheme feature shipped with its strings present in the Spanish,
Italian and Dutch catalogs but empty, so the Preferences option, its tooltip
and the image context menu showed English in every locale. Extraction alone
cannot catch that - an empty ``<translation type="unfinished">`` is a valid
catalog entry - so this reads the ``.ts`` sources directly: no Qt, no display,
no compiled ``.qm`` needed.
"""

import os
import re
import xml.etree.ElementTree as ET

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
TRANSLATIONS_DIR = os.path.join(REPO_ROOT, 'translations')
LANGUAGES = ('es', 'it', 'nl')

_TOOLTIP = (
    "ADIAT classic: left-drag draws a zoom box, right-drag pans.\n"
    "Standard: left-drag pans, Shift+left-drag draws a zoom box, right-click opens a menu.\n"
    "The mouse wheel zooms and middle-click toggles the magnifier in both schemes."
)

# (context, source) for every string of the viewer-controls feature.
STRINGS = [
    # Preferences: the option, its group text and tooltip
    ('Preferences', 'Image Viewer Controls:'),
    ('Preferences', 'Mouse controls for the results-viewer image display.'),
    ('Preferences', _TOOLTIP),
    ('Preferences', 'ADIAT classic (drag = box zoom, right-drag = pan)'),
    ('Preferences', 'Standard (drag = pan, Shift+drag = box zoom)'),
    # Right-click menu on the main image
    ('ImageContextMenuController', 'Copy GPS coordinates'),
    ('ImageContextMenuController', 'Show GPS coordinates...'),
    ('ImageContextMenuController', 'Open location in Google Maps'),
    ('ImageContextMenuController', 'Zoom to fit'),
    ('ImageContextMenuController', 'Zoom in'),
    ('ImageContextMenuController', 'Zoom out'),
    ('ImageContextMenuController', 'Coordinates unavailable'),
    ('CoordinateController', 'Elevation source: {source}'),
    # Upscale dialog hint line
    ('UpscaleDialog',
     'Resolution: {width} × {height} pixels | Original: {orig_w} × {orig_h} pixels | Upscale: {level}x'),
    ('UpscaleDialog', 'Scroll to zoom, drag to pan'),
    ('UpscaleDialog', 'Scroll to zoom, right-drag to pan'),
    # Help: Main Image Area
    ('HelpDialog', 'ADIAT classic controls'),
    ('HelpDialog', 'Standard controls'),
    ('HelpDialog', 'Both control schemes'),
    ('HelpDialog', '(in use)'),
    ('HelpDialog', 'Left Click + Drag'),
    ('HelpDialog', 'Right Click + Drag'),
    ('HelpDialog', 'Shift + Left Click + Drag'),
    ('HelpDialog', 'Pan the image'),
    ('HelpDialog', 'Draw a rectangle to zoom to that section'),
    ('HelpDialog', 'Scroll Wheel'),
    ('HelpDialog', 'Zoom in/out toward the cursor'),
    ('HelpDialog', '+ / - keys'),
    ('HelpDialog', 'Zoom in/out, centered on the cursor'),
    ('HelpDialog', 'Double Click'),
    ('HelpDialog', 'Reset the zoom to show the whole image'),
    ('HelpDialog', 'Shift + Scroll Wheel'),
    ('HelpDialog', 'Pan the zoomed image'),
    ('HelpDialog', 'Space + Left Click + Drag'),
    ('HelpDialog', 'Pan the image. In Grid Review mode Space moves to the next cell instead'),
    ('HelpDialog', 'Right Click'),
    ('HelpDialog', 'Middle Click'),
    ('HelpDialog', 'Open or close the magnifier'),
    ('HelpDialog', 'While measuring'),
]

_PLACEHOLDER = re.compile(r'\{[^{}]*\}')


def _load(language):
    """{(context, source): (translation text, is_finished)} for one catalog."""
    root = ET.parse(os.path.join(TRANSLATIONS_DIR, f'app_{language}.ts')).getroot()
    entries = {}
    for context in root.findall('context'):
        name = context.findtext('name')
        for message in context.findall('message'):
            translation = message.find('translation')
            if translation is None:
                continue
            entries[(name, message.findtext('source'))] = (
                translation.text or '', translation.get('type') != 'unfinished')
    return entries


@pytest.fixture(scope='module')
def catalogs():
    return {language: _load(language) for language in LANGUAGES}


@pytest.mark.parametrize('language', LANGUAGES)
@pytest.mark.parametrize('context, source', STRINGS)
def test_string_is_translated(catalogs, language, context, source):
    entry = catalogs[language].get((context, source))
    assert entry is not None, (
        f"{source!r} is missing from the {context} context of app_{language}.ts - "
        "re-run scripts/extract_translations.py and translate it")
    text, finished = entry
    assert finished and text.strip(), f"{source!r} has no {language} translation"


@pytest.mark.parametrize('language', LANGUAGES)
@pytest.mark.parametrize('context, source', STRINGS)
def test_translation_keeps_placeholders_and_line_structure(catalogs, language, context, source):
    """A dropped ``{level}`` raises at format() time; a dropped line break
    runs a three-line tooltip together."""
    text, _finished = catalogs[language].get((context, source), ('', False))
    assert sorted(_PLACEHOLDER.findall(text)) == sorted(_PLACEHOLDER.findall(source))
    assert text.count('\n') == source.count('\n')


@pytest.mark.parametrize('language', LANGUAGES)
def test_scheme_names_are_distinguishable(catalogs, language):
    """The two combo entries must not collapse into the same label."""
    classic = catalogs[language][('Preferences', 'ADIAT classic (drag = box zoom, right-drag = pan)')][0]
    standard = catalogs[language][('Preferences', 'Standard (drag = pan, Shift+drag = box zoom)')][0]
    assert classic != standard
    assert 'ADIAT' in classic
