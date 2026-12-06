"""
Tests for the BatchCLI command-line interface.

Covers value parsing, algorithm lookup, settings resolution from flags and
from a --config template, validation of every setting before a run starts,
the policy for results already in the output folder, and the exit code.
The end-to-end tests run the real analysis pass on small generated images.
"""

import os

import pytest
from unittest.mock import patch

from PIL import Image as PILImage

from core.services.XmlService import XmlService
from core.services.cli.BatchCLI import (
    _build_parser, _build_analysis_config, _resolve_algorithm, _check_algorithm_accepts_options,
    _parse_value, _parse_template_value, _parse_color, _exit_code, run_batch_cli, RESOLUTION_PRESETS
)


def _args(*extra):
    """Parse a command line with the required --input/--output already given."""
    return _build_parser().parse_args(['--input', 'in', '--output', 'out', *extra])


def _template(tmp_path, name='ADIAT_Data.xml', **overrides):
    """Write a results file as the current build does, for use with --config."""
    settings = dict(
        input_dir='/mission/gridA', output_dir='/results/gridA', identifier_color=(1, 2, 3), aoi_radius=7,
        algorithm='ThermalRange', thermal=True, num_processes=6, min_area=9, max_area=0,
        hist_ref_path=None, kmeans_clusters=None, options={'minTemp': 0, 'maxTemp': 40},
        processing_resolution=0.5, max_aois=250,
    )
    settings.update(overrides)
    xml = XmlService()
    xml.add_settings_to_xml(**settings)
    path = tmp_path / name
    xml.save_xml_file(str(path))
    return str(path)


def _write_images(folder, count=2, red_square=True):
    """Write small grey images; with red_square, ColorRange finds one AOI in each."""
    os.makedirs(folder, exist_ok=True)
    for i in range(count):
        image = PILImage.new('RGB', (160, 120), (90, 90, 90))
        if red_square:
            image.paste((255, 0, 0), (60, 40, 90, 70))
        image.save(os.path.join(folder, f'img_{i:02d}.png'))


COLOR_RANGE = ['--algorithm', 'ColorRange', '--processes', '1',
               '--option', "color_ranges=[{'color_range': [(215, 0, 0), (255, 40, 40)]}]"]


def _cli(tmp_path, *extra, input_dir=None, output_dir=None):
    """Run the command on tmp_path/input -> tmp_path/output with ColorRange."""
    return run_batch_cli([
        '--input', str(input_dir or tmp_path / 'input'),
        '--output', str(output_dir or tmp_path / 'output'),
        *COLOR_RANGE, *extra,
    ])


# --- value parsing ----------------------------------------------------------

def test_parse_value_literals():
    """_parse_value restores numbers, tuples and lists from strings."""
    assert _parse_value('20.5') == 20.5
    assert _parse_value('30') == 30
    assert _parse_value('(1, 2, 3)') == (1, 2, 3)
    assert _parse_value('[1, 2]') == [1, 2]


def test_parse_value_plain_string():
    """_parse_value leaves non-literal strings unchanged."""
    assert _parse_value('C:\\images\\ref.jpg') == 'C:\\images\\ref.jpg'
    assert _parse_value('') == ''


def test_parse_template_value():
    """An empty stored value is 0 in files from older builds, None in current ones."""
    assert _parse_template_value('', legacy=True) == 0
    assert _parse_template_value('', legacy=False) is None
    assert _parse_template_value('0', legacy=False) == 0
    assert _parse_template_value('False', legacy=False) is False
    assert _parse_template_value('White Hot', legacy=True) == 'White Hot'
    assert _parse_template_value(None, legacy=True) == 0


def test_parse_color_valid():
    """_parse_color converts 'R,G,B' to an integer tuple."""
    assert _parse_color('0,255,0') == (0, 255, 0)
    assert _parse_color(' 10, 20 ,30 ') == (10, 20, 30)


@pytest.mark.parametrize('text', ['255,0', 'red,green,blue', '256,0,0', '0,-1,0', '0,0,0,0'])
def test_parse_color_invalid(text):
    """_parse_color rejects malformed or out-of-range color strings."""
    with pytest.raises(ValueError):
        _parse_color(text)


# --- algorithm lookup -------------------------------------------------------

def test_resolve_algorithm_by_name():
    """_resolve_algorithm finds an algorithm from algorithms.conf by name."""
    algorithm = _resolve_algorithm('ColorRange')
    assert algorithm['name'] == 'ColorRange'
    assert algorithm['service'] == 'ColorRangeService'


def test_resolve_algorithm_case_insensitive():
    """Algorithm lookup is case-insensitive and accepts the label."""
    assert _resolve_algorithm('colorrange')['name'] == 'ColorRange'
    assert _resolve_algorithm('Color Range (RGB)')['name'] == 'ColorRange'


def test_resolve_algorithm_legacy_misspelling():
    """Results from older builds can name the AI detector with a typo."""
    assert _resolve_algorithm('AIPersonDetetor')['name'] == 'AIPersonDetector'


def test_resolve_algorithm_unknown():
    """An unknown algorithm name raises ValueError."""
    with pytest.raises(ValueError):
        _resolve_algorithm('NotAnAlgorithm')


# --- configuration from flags -----------------------------------------------

def test_build_config_from_flags():
    """Command-line flags populate the analysis configuration."""
    config = _build_analysis_config(_args(
        '--algorithm', 'ColorRange', '--min-area', '50', '--max-area', '2000', '--processes', '8',
        '--identifier-color', '0,255,0', '--resolution', '50%', '--max-aois', '30', '--aoi-radius', '0'))
    assert config['algorithm']['name'] == 'ColorRange'
    assert config['min_area'] == 50
    assert config['max_area'] == 2000
    assert config['num_processes'] == 8
    assert config['identifier_color'] == (0, 255, 0)
    assert config['processing_resolution'] == RESOLUTION_PRESETS['50%']
    assert config['max_aois'] == 30
    assert config['aoi_radius'] == 0


def test_build_config_options_parsed():
    """--option entries are parsed into typed algorithm options."""
    config = _build_analysis_config(_args(
        '--algorithm', 'ThermalRange', '--option', 'minTemp=20.5', '--option', 'maxTemp=30'))
    assert config['options']['minTemp'] == 20.5
    assert config['options']['maxTemp'] == 30


def test_build_config_requires_algorithm():
    """Building the config fails when no algorithm can be resolved."""
    with pytest.raises(ValueError):
        _build_analysis_config(_args())


@pytest.mark.parametrize('entry', ['noequalshere', '=5', ' =5'])
def test_build_config_bad_option(entry):
    """An --option that is not NAME=VALUE raises a clear error."""
    with pytest.raises(ValueError, match='NAME=VALUE'):
        _build_analysis_config(_args('--algorithm', 'ColorRange', '--option', entry))


def test_misspelled_option_name_is_refused():
    """Regression: a misspelled option was accepted and ignored, and the run
    went ahead on the value the user meant to change."""
    with pytest.raises(ValueError) as error:
        _build_analysis_config(_args('--algorithm', 'ThermalRange', '--option', 'min_temp=20'))
    assert 'min_temp' in str(error.value)
    assert 'minTemp' in str(error.value)  # the valid names are listed


@pytest.mark.parametrize('flags, message', [
    (['--processes', '0'], '--processes'),
    (['--processes', '-2'], '--processes'),
    (['--min-area', '-1'], '--min-area'),
    (['--max-area', '-5'], '--max-area'),
    (['--min-area', '500', '--max-area', '100'], 'smaller than --max-area'),
    (['--min-area', '100', '--max-area', '100'], 'smaller than --max-area'),
    (['--aoi-radius', '-3'], '--aoi-radius'),
    (['--identifier-color', '0,300,0'], '0 and 255'),
    (['--histogram-ref', 'no_such_reference.jpg'], 'Histogram reference'),
])
def test_unusable_settings_are_refused(flags, message):
    """Regression: these values were accepted, and every folder then failed
    (or, with zero workers, quietly analyzed nothing)."""
    with pytest.raises(ValueError, match=message):
        _build_analysis_config(_args('--algorithm', 'ColorRange', *flags))


def test_no_maximum_area_allows_any_minimum():
    """--max-area 0 means no maximum, whatever the minimum."""
    config = _build_analysis_config(_args('--algorithm', 'ColorRange', '--min-area', '5000', '--max-area', '0'))
    assert (config['min_area'], config['max_area']) == (5000, 0)


def test_existing_histogram_reference_is_accepted(tmp_path):
    reference = tmp_path / 'reference.jpg'
    PILImage.new('RGB', (8, 8)).save(str(reference))
    config = _build_analysis_config(_args('--algorithm', 'ColorRange', '--histogram-ref', str(reference)))
    assert config['hist_ref_path'] == str(reference)


# --- configuration from a --config template ---------------------------------

def test_build_config_from_xml_template(tmp_path):
    """--config reproduces the template's run, including the processing
    resolution, the AOI limit and options equal to 0."""
    config = _build_analysis_config(_args('--config', _template(tmp_path)))

    assert config['algorithm']['name'] == 'ThermalRange'
    assert config['min_area'] == 9
    assert config['max_area'] == 0
    assert config['num_processes'] == 6
    assert config['identifier_color'] == (1, 2, 3)
    assert config['aoi_radius'] == 7
    assert config['processing_resolution'] == 0.5
    assert config['max_aois'] == 250
    assert config['hist_ref_path'] is None
    # Stored option strings are restored to real Python values.
    assert config['options'] == {'minTemp': 0, 'maxTemp': 40}


def test_template_from_an_older_build_restores_zero_options(tmp_path):
    """Regression: older builds stored 0 as "", which --config passed on as an
    empty string, so a 0 C to 40 C temperature range failed on every image."""
    legacy = tmp_path / 'legacy.xml'
    legacy.write_text(
        '<data><settings input_dir="/in" output_dir="/out" identifier_color="(0, 255, 0)" aoi_radius="" '
        'algorithm="ThermalRange" thermal="True" num_processes="4" min_area="10" max_area="" hist_ref_path="" '
        'kmeans_clusters=""><options><option name="minTemp" value=""/><option name="maxTemp" value="40"/>'
        '</options></settings><images/></data>')

    config = _build_analysis_config(_args('--config', str(legacy)))

    assert config['options'] == {'minTemp': 0, 'maxTemp': 40}
    assert config['aoi_radius'] == 0
    assert config['max_area'] == 0
    # Not recorded by older builds: the defaults apply.
    assert config['processing_resolution'] == 1.0
    assert config['max_aois'] == 100
    _check_algorithm_accepts_options(config)


def test_template_none_option_stays_none(tmp_path):
    """In current files an empty value is a recorded None, not 0."""
    path = _template(tmp_path, algorithm='RectilinearShape', thermal=False, options={'fallback_gsd_cm': None})
    config = _build_analysis_config(_args('--config', path))
    assert config['options'] == {'fallback_gsd_cm': None}


def test_template_settings_it_did_not_record_keep_their_defaults(tmp_path):
    path = tmp_path / 'sparse.xml'
    path.write_text('<data><settings algorithm="ColorRange"/><images/></data>')

    config = _build_analysis_config(_args('--config', str(path)))

    assert (config['min_area'], config['max_area'], config['aoi_radius']) == (10, 0, 15)
    assert config['identifier_color'] == (0, 255, 0)
    assert config['num_processes'] == 4


def test_flags_override_config_template(tmp_path):
    """Command-line flags and options take precedence over the --config template."""
    config = _build_analysis_config(_args(
        '--config', _template(tmp_path), '--min-area', '5', '--resolution', '100%',
        '--option', 'maxTemp=55'))
    assert config['min_area'] == 5
    assert config['processing_resolution'] == 1.0
    assert config['options'] == {'minTemp': 0, 'maxTemp': 55}


def test_other_algorithm_does_not_inherit_template_options(tmp_path):
    """The template's options configure its own algorithm; another one would
    otherwise receive them (and be refused for not knowing them)."""
    notes = []
    config = _build_analysis_config(_args('--config', _template(tmp_path), '--algorithm', 'ColorRange'), notes)

    assert config['algorithm']['name'] == 'ColorRange'
    assert config['options'] == {}
    assert config['min_area'] == 9  # the general settings still come from the template
    assert notes and 'ThermalRange' in notes[0]


def test_same_algorithm_by_label_keeps_template_options(tmp_path):
    notes = []
    config = _build_analysis_config(
        _args('--config', _template(tmp_path), '--algorithm', 'Temperature Range'), notes)
    assert config['options'] == {'minTemp': 0, 'maxTemp': 40}
    assert notes == []


def test_missing_config_file_raises():
    """A --config path that does not exist raises a clear error."""
    with pytest.raises(ValueError, match='not found'):
        _build_analysis_config(_args('--config', 'no_such_file.xml'))


@pytest.mark.parametrize('content', ['', 'not xml', '<data><settings', '<data><images/></data>'])
def test_unusable_config_file_is_a_clear_error(tmp_path, content):
    """Regression: an unreadable --config file ended the command with a traceback."""
    path = tmp_path / 'bad.xml'
    path.write_text(content)
    with pytest.raises(ValueError, match='ADIAT_Data.xml'):
        _build_analysis_config(_args('--config', str(path)))


def test_template_histogram_reference_must_still_exist(tmp_path):
    path = _template(tmp_path, algorithm='ColorRange', thermal=False, options={},
                     hist_ref_path=str(tmp_path / 'moved.jpg'))
    with pytest.raises(ValueError, match='--config'):
        _build_analysis_config(_args('--config', path))


# --- the algorithm is set up once before the run ----------------------------

def test_missing_required_option_is_caught_before_the_run():
    """Regression: RXAnomaly without its options failed on every image of
    every folder instead of once, up front."""
    config = _build_analysis_config(_args('--algorithm', 'RXAnomaly'))
    with pytest.raises(ValueError) as error:
        _check_algorithm_accepts_options(config)
    assert 'sensitivity' in str(error.value)
    assert '--option' in str(error.value)


def test_unusable_option_value_is_caught_before_the_run():
    config = _build_analysis_config(_args(
        '--algorithm', 'RXAnomaly', '--option', 'sensitivity=high', '--option', 'segments=1'))
    with pytest.raises(ValueError, match='RXAnomaly'):
        _check_algorithm_accepts_options(config)


def test_complete_options_pass_the_check():
    config = _build_analysis_config(_args(
        '--algorithm', 'RXAnomaly', '--option', 'sensitivity=5', '--option', 'segments=1'))
    _check_algorithm_accepts_options(config)


# --- exit code --------------------------------------------------------------

def _outcome(**changes):
    outcome = {
        'total': 2, 'succeeded': 2, 'failed': 0, 'cancelled_folders': 0, 'not_started': 0, 'skipped': 0,
        'cancelled': False, 'images_failed': 0, 'folders_with_image_errors': 0,
        'search_project_path': '', 'summary_path': '', 'error': '',
    }
    outcome.update(changes)
    return outcome


@pytest.mark.parametrize('changes, code', [
    ({}, 0),
    ({'skipped': 2}, 0),
    ({'failed': 1, 'succeeded': 1}, 1),
    ({'images_failed': 3, 'folders_with_image_errors': 1}, 1),
    ({'cancelled': True, 'not_started': 1, 'succeeded': 1}, 1),
    ({'error': 'disk full'}, 1),
    ({'total': 0, 'succeeded': 0}, 1),
])
def test_exit_code(changes, code):
    """Regression: the command exited 0 when every image of a folder had
    failed, so a script could not tell a useless run from a good one."""
    assert _exit_code(_outcome(**changes)) == code


# --- run_batch_cli ----------------------------------------------------------

def test_run_batch_cli_missing_input(tmp_path):
    """run_batch_cli returns exit code 1 when the input folder is missing."""
    code = run_batch_cli([
        '--input', str(tmp_path / 'does_not_exist'),
        '--output', str(tmp_path / 'out'),
        '--algorithm', 'ColorRange'
    ])
    assert code == 1


def test_run_batch_cli_reports_bad_settings_without_a_traceback(tmp_path, capsys):
    _write_images(str(tmp_path / 'input' / 'gridA'))
    code = _cli(tmp_path, '--processes', '0')
    assert code == 1
    assert 'Error: --processes must be at least 1' in capsys.readouterr().err
    assert not (tmp_path / 'output').exists()


def test_run_batch_cli_output_path_is_a_file(tmp_path, capsys):
    _write_images(str(tmp_path / 'input' / 'gridA'))
    (tmp_path / 'output').write_text('')
    assert _cli(tmp_path) == 1
    assert 'is a file' in capsys.readouterr().err


def test_run_batch_cli_with_nothing_to_analyze_fails(tmp_path, capsys):
    """Regression: a folder with no images exited 0, as if it had worked."""
    os.makedirs(str(tmp_path / 'input' / 'empty'))
    assert _cli(tmp_path) == 1
    assert 'No folders containing images' in capsys.readouterr().err


def test_run_batch_cli_end_to_end(tmp_path, capsys):
    """A clean run analyzes every folder, links them in a project and exits 0."""
    _write_images(str(tmp_path / 'input' / 'gridA'))
    _write_images(str(tmp_path / 'input' / 'gridB'))

    code = _cli(tmp_path)

    out = capsys.readouterr().out
    assert code == 0, out
    assert 'Done: 2 succeeded, 0 failed.' in out
    assert 'Search project:' in out
    assert 'Summary:' in out
    for name in ('gridA', 'gridB'):
        assert (tmp_path / 'output' / name / 'ADIAT_Results' / 'ADIAT_Data.xml').is_file()


def test_run_batch_cli_folder_with_no_readable_images_exits_1(tmp_path, capsys):
    """Regression: a folder whose images could not be analyzed was counted a
    success and the command exited 0."""
    _write_images(str(tmp_path / 'input' / 'gridA'))
    os.makedirs(str(tmp_path / 'input' / 'gridB'))
    (tmp_path / 'input' / 'gridB' / 'broken.jpg').write_bytes(b'not an image')

    code = _cli(tmp_path)

    out = capsys.readouterr().out
    assert code == 1
    assert 'Done: 1 succeeded, 1 failed.' in out


def test_rerun_refuses_to_replace_finished_results(tmp_path, capsys):
    """Regression: running the same command twice deleted the first run's
    results, review flags and comments included, without a word."""
    _write_images(str(tmp_path / 'input' / 'gridA'))
    assert _cli(tmp_path) == 0
    capsys.readouterr()
    xml_path = tmp_path / 'output' / 'gridA' / 'ADIAT_Results' / 'ADIAT_Data.xml'
    xml_path.write_text(xml_path.read_text().replace('<images>', '<images><!-- reviewed -->'))

    code = _cli(tmp_path)

    err = capsys.readouterr().err
    assert code == 1
    assert '--resume' in err and '--overwrite' in err
    assert 'Review flags and comments' in err
    assert '<!-- reviewed -->' in xml_path.read_text()  # untouched


def test_resume_keeps_finished_results(tmp_path, capsys):
    _write_images(str(tmp_path / 'input' / 'gridA'))
    assert _cli(tmp_path) == 0
    _write_images(str(tmp_path / 'input' / 'gridB'))
    capsys.readouterr()

    code = _cli(tmp_path, '--resume')

    out = capsys.readouterr().out
    assert code == 0, out
    assert 'already complete, skipping' in out
    assert 'Warning' not in out
    assert 'Done: 2 succeeded, 0 failed.' in out


def test_overwrite_replaces_finished_results_with_a_warning(tmp_path, capsys):
    _write_images(str(tmp_path / 'input' / 'gridA'))
    assert _cli(tmp_path) == 0
    capsys.readouterr()

    code = _cli(tmp_path, '--overwrite')

    out = capsys.readouterr().out
    assert code == 0, out
    assert 'Warning: replacing finished results in 1 of 1 folder(s)' in out
    assert 'already complete' not in out


def test_resume_with_different_settings_needs_overwrite(tmp_path, capsys):
    """Results made with other settings cannot be resumed; replacing them is
    still destructive and must be asked for."""
    _write_images(str(tmp_path / 'input' / 'gridA'))
    assert _cli(tmp_path) == 0
    capsys.readouterr()

    assert _cli(tmp_path, '--resume', '--min-area', '20') == 1
    assert 'different settings' in capsys.readouterr().err

    code = _cli(tmp_path, '--resume', '--overwrite', '--min-area', '20')
    out = capsys.readouterr().out
    assert code == 0, out
    assert 'Warning: replacing finished results in 1 of 1 folder(s)' in out


def test_resume_redoes_unfinished_results_without_asking(tmp_path, capsys):
    """Partial results are not worth protecting: --resume redoes them."""
    _write_images(str(tmp_path / 'input' / 'gridA'))
    results = tmp_path / 'output' / 'gridA' / 'ADIAT_Results'
    os.makedirs(str(results))
    (results / 'ADIAT_Data.xml').write_text('')

    code = _cli(tmp_path, '--resume')

    out = capsys.readouterr().out
    assert code == 0, out
    assert 'Warning' not in out


def test_config_template_reproduces_the_run(tmp_path, capsys):
    """A results file from one run seeds an identical run elsewhere, which a
    resume then recognises as the same settings."""
    _write_images(str(tmp_path / 'input' / 'gridA'))
    assert _cli(tmp_path, '--resolution', '50%', '--min-area', '0', '--aoi-radius', '0') == 0
    template = str(tmp_path / 'output' / 'gridA' / 'ADIAT_Results' / 'ADIAT_Data.xml')
    capsys.readouterr()

    code = run_batch_cli(['--input', str(tmp_path / 'input'), '--output', str(tmp_path / 'output'),
                          '--config', template, '--resume'])

    out = capsys.readouterr().out
    assert code == 0, out
    assert 'already complete, skipping' in out


# --- WALDO pre-pass -----------------------------------------------------------

def _cli_recording_pre_pass(tmp_path, *extra):
    """Run the command with the WALDO pre-pass replaced by a recorder.

    Returns (exit code, the pre-pass calls as (input_dir, exclude_roots)).
    """
    calls = []

    def record(input_dir, exclude_roots=(), message_cb=None):
        calls.append((input_dir, tuple(exclude_roots)))

    with patch('core.services.waldo.WaldoHeadlessPrePass.run_headless_pre_pass', side_effect=record):
        code = _cli(tmp_path, *extra)
    return code, calls


def test_run_batch_cli_stamps_waldo_images_first(tmp_path, capsys):
    """#15: a headless batch synthesises WALDO metadata before analysing, and
    never inside its own output folder."""
    _write_images(str(tmp_path / 'input' / 'gridA'))
    code, calls = _cli_recording_pre_pass(tmp_path)
    assert code == 0, capsys.readouterr().out
    assert calls == [(str(tmp_path / 'input'), (str(tmp_path / 'output'),))]


def test_run_batch_cli_skip_waldo_prepass(tmp_path, capsys):
    _write_images(str(tmp_path / 'input' / 'gridA'))
    code, calls = _cli_recording_pre_pass(tmp_path, '--skip-waldo-prepass')
    assert code == 0, capsys.readouterr().out
    assert calls == []


def test_a_refused_run_does_not_stamp_the_input(tmp_path, capsys):
    """Stamping rewrites the image files, so a run refused for finished
    results (no --resume / --overwrite) must not reach the pre-pass."""
    _write_images(str(tmp_path / 'input' / 'gridA'))
    assert _cli(tmp_path, '--skip-waldo-prepass') == 0
    capsys.readouterr()

    code, calls = _cli_recording_pre_pass(tmp_path)
    assert code == 1
    assert '--overwrite' in capsys.readouterr().err
    assert calls == []
