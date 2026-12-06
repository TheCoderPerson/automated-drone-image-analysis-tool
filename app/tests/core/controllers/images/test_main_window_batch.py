"""
pytest-qt tests for batch mode in the image analysis main window.

Covers the checkbox (now defined in MainWindow.ui), the Start flow and its
prompts about earlier results, the wizard hand-off, restoring a batch run
from one folder's results, terrain for a batch, progress and completion
reporting, and one real batch run through the window.
"""

import os
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image as PILImage
from PySide6.QtWidgets import QMainWindow, QMessageBox

from core.services.BatchAnalyzeService import BatchAnalyzeService
from core.services.XmlService import XmlService

MAIN_WINDOW = 'core.controllers.images.MainWindow'
COLOR_OPTIONS = {'color_ranges': [{'selected_color': (255, 0, 0), 'range_values': (40, 40, 40),
                                   'color_range': [(215, 0, 0), (255, 40, 40)]}]}


# --- helpers ----------------------------------------------------------------

def _write_images(folder, count=2):
    """Write small grey images with a red square ColorRange can find."""
    os.makedirs(folder, exist_ok=True)
    for i in range(count):
        image = PILImage.new('RGB', (160, 120), (90, 90, 90))
        image.paste((255, 0, 0), (60, 40, 90, 70))
        image.save(os.path.join(folder, f'img_{i:02d}.png'))


def _log(main_window):
    return main_window.outputWindow.toPlainText()


def _use_color_range(main_window):
    """Select ColorRange with options that detect the generated red squares."""
    index = main_window.algorithmComboBox.findData('ColorRange')
    assert index >= 0
    main_window.algorithmComboBox.setCurrentIndex(index)
    main_window.algorithmWidget.validate = lambda: None
    main_window.algorithmWidget.get_options = lambda: dict(COLOR_OPTIONS)
    main_window.maxProcessesSpinBox.setValue(1)


def _batch_window(main_window, input_dir, output_dir):
    """Point the window at a batch run, as an operator would."""
    _use_color_range(main_window)
    main_window.inputFolderLine.setText(str(input_dir))
    main_window.outputFolderLine.setText(str(output_dir))
    main_window.batchModeCheckbox.setChecked(True)


def _answer(button_text, seen):
    """A QMessageBox.exec stand-in that records the dialog and clicks a button."""
    def fake_exec(box):
        seen.append({'title': box.windowTitle(), 'text': box.text(), 'icon': box.icon(),
                     'buttons': [b.text().replace('&', '') for b in box.buttons()]})
        for button in box.buttons():
            if button.text().replace('&', '') == button_text:
                button.click()
                return 0
        raise AssertionError(f"no '{button_text}' button in {seen[-1]['buttons']}")
    return fake_exec


def _survey(**counts):
    survey = {'total': 3, 'complete': 0, 'different': 0, 'incomplete': 0, 'none': 3}
    survey.update(counts)
    return survey


def _start_without_running(main_window):
    """Press Start, but keep the batch service from actually running."""
    with patch(f'{MAIN_WINDOW}.QThread'), \
            patch.object(BatchAnalyzeService, 'moveToThread'), \
            patch.object(main_window, '_start_terrain_acquisition') as terrain:
        main_window._startButton_clicked()
    return terrain


# --- the checkbox -----------------------------------------------------------

def test_batch_checkbox_is_defined_in_the_ui_file(app):
    """CLAUDE.md 2.6: the checkbox comes from MainWindow.ui, not from code."""
    from core.views.images.MainWindow_ui import Ui_MainWindow
    window = QMainWindow()
    ui = Ui_MainWindow()
    ui.setupUi(window)
    try:
        layout = ui.directoriesLayout
        assert layout.getItemPosition(layout.indexOf(ui.batchModeCheckbox)) == (2, 0, 1, 3)
        assert ui.batchModeCheckbox.text().startswith('Batch mode')
        assert ui.batchModeCheckbox.toolTip()
    finally:
        window.deleteLater()


def test_main_window_uses_the_ui_checkbox(main_window):
    layout = main_window.directoriesLayout
    assert layout.getItemPosition(layout.indexOf(main_window.batchModeCheckbox)) == (2, 0, 1, 3)
    assert main_window.batchModeCheckbox.font().pointSize() == 10


def test_toggling_batch_mode_is_saved(main_window):
    main_window.batchModeCheckbox.setChecked(False)
    with patch.object(main_window.settings_service, 'set_setting') as set_setting:
        main_window.batchModeCheckbox.setChecked(True)
    set_setting.assert_called_once_with('BatchMode', True)


# --- Start: nothing to do, and the prompts about earlier results ------------

def test_declining_the_prompt_keeps_the_previous_results_button(main_window, tmp_path):
    """Regression: declining the resume prompt had already reset the results
    button, so the previous run's Search Coordinator link was lost."""
    _write_images(str(tmp_path / 'input' / 'gridA'))
    _batch_window(main_window, tmp_path / 'input', tmp_path / 'output')
    main_window._set_view_results_mode('coordinator', str(tmp_path / 'ADIAT_Search_previous.xml'))
    main_window._set_ViewResultsButton(True)
    log_before = _log(main_window)

    seen = []
    with patch.object(BatchAnalyzeService, 'survey_existing_results', return_value=_survey(complete=1, none=2)), \
            patch.object(QMessageBox, 'exec', _answer('Cancel', seen)):
        terrain = _start_without_running(main_window)

    assert seen and seen[0]['title'] == 'Resume Batch?'
    assert main_window._view_results_mode == 'coordinator'
    assert main_window._search_project_path == str(tmp_path / 'ADIAT_Search_previous.xml')
    assert main_window.viewResultsButton.isEnabled()
    assert main_window.startButton.isEnabled()
    assert not main_window._batch_running and main_window.batchService is None
    assert '--- Starting' not in _log(main_window)[len(log_before):]
    assert 'Batch start cancelled' in _log(main_window)
    terrain.assert_not_called()


def test_resume_prompt_warns_what_restart_deletes(main_window, tmp_path):
    _write_images(str(tmp_path / 'input' / 'gridA'))
    _batch_window(main_window, tmp_path / 'input', tmp_path / 'output')

    seen = []
    with patch.object(BatchAnalyzeService, 'survey_existing_results',
                      return_value=_survey(complete=1, different=1, none=1)), \
            patch.object(QMessageBox, 'exec', _answer('Resume', seen)):
        _start_without_running(main_window)

    assert {'Resume', 'Restart', 'Cancel'} <= set(seen[0]['buttons'])
    assert '1 of 3 folder(s)' in seen[0]['text']
    assert 'review flags' in seen[0]['text']
    assert 'replaced either way' in seen[0]['text']  # the folder made with other settings
    assert main_window.batchService.resume is True
    assert main_window._batch_running


def test_restart_runs_every_folder(main_window, tmp_path):
    _write_images(str(tmp_path / 'input' / 'gridA'))
    _batch_window(main_window, tmp_path / 'input', tmp_path / 'output')

    with patch.object(BatchAnalyzeService, 'survey_existing_results', return_value=_survey(complete=2, none=1)), \
            patch.object(QMessageBox, 'exec', _answer('Restart', [])):
        _start_without_running(main_window)

    assert main_window.batchService.resume is False
    assert main_window._batch_running


@pytest.mark.parametrize('survey, title', [
    (_survey(complete=3, none=0), 'Batch Already Complete'),
    (_survey(different=2, none=1), 'Replace Existing Results?'),
])
def test_replacing_finished_results_needs_an_explicit_yes(main_window, tmp_path, survey, title):
    """Regression: re-running deleted earlier results, review flags and
    comments included, without saying so. No is the default."""
    _write_images(str(tmp_path / 'input' / 'gridA'))
    _batch_window(main_window, tmp_path / 'input', tmp_path / 'output')

    seen = []
    with patch.object(BatchAnalyzeService, 'survey_existing_results', return_value=survey), \
            patch.object(QMessageBox, 'exec', _answer('No', seen)):
        _start_without_running(main_window)
    assert seen[0]['title'] == title
    assert seen[0]['icon'] == QMessageBox.Warning
    assert 'review flags and comments' in seen[0]['text']
    assert main_window.batchService is None and main_window.startButton.isEnabled()

    with patch.object(BatchAnalyzeService, 'survey_existing_results', return_value=survey), \
            patch.object(QMessageBox, 'exec', _answer('Yes', [])):
        _start_without_running(main_window)
    assert main_window._batch_running
    assert main_window.batchService.resume is False


def test_nothing_finished_starts_without_a_prompt(main_window, tmp_path):
    _write_images(str(tmp_path / 'input' / 'gridA'))
    _batch_window(main_window, tmp_path / 'input', tmp_path / 'output')

    with patch.object(BatchAnalyzeService, 'survey_existing_results', return_value=_survey(incomplete=1, none=2)), \
            patch.object(QMessageBox, 'exec', side_effect=AssertionError('no prompt expected')):
        _start_without_running(main_window)

    assert main_window._batch_running
    assert '--- Starting batch processing ---' in _log(main_window)


def test_input_without_image_folders_is_refused_before_anything_changes(main_window, tmp_path):
    os.makedirs(str(tmp_path / 'input' / 'empty'))
    _batch_window(main_window, tmp_path / 'input', tmp_path / 'output')
    main_window._set_view_results_mode('coordinator', 'previous.xml')
    main_window._set_ViewResultsButton(True)

    with patch.object(main_window, '_show_error') as show_error:
        _start_without_running(main_window)

    show_error.assert_called_once()
    assert 'No folders containing images' in show_error.call_args.args[0]
    assert main_window.viewResultsButton.isEnabled()
    assert main_window.startButton.isEnabled()
    assert not main_window._batch_running


def test_batch_terrain_covers_every_subfolder(main_window, tmp_path):
    """Regression: the terrain pre-download was never started for a batch;
    its images live in subfolders a scan of the parent does not see."""
    _write_images(str(tmp_path / 'input' / 'gridA'), count=2)
    _write_images(str(tmp_path / 'input' / 'region' / 'gridB'), count=1)
    _batch_window(main_window, tmp_path / 'input', tmp_path / 'output')

    terrain = _start_without_running(main_window)

    terrain.assert_called_once()
    images = terrain.call_args.kwargs['images']
    assert sorted(os.path.relpath(i['path'], str(tmp_path / 'input')) for i in images) == sorted([
        os.path.join('gridA', 'img_00.png'), os.path.join('gridA', 'img_01.png'),
        os.path.join('region', 'gridB', 'img_00.png')])


# --- the wizard sets up one folder -------------------------------------------

def test_wizard_turns_batch_mode_off(main_window, tmp_path):
    """Regression: a wizard auto-start inherited the batch checkbox and ran
    the guide's single folder as a parent of batches."""
    _write_images(str(tmp_path / 'flight'))
    main_window.batchModeCheckbox.setChecked(True)

    main_window.populate_from_wizard_data({
        'input_directory': str(tmp_path / 'flight'), 'output_directory': str(tmp_path / 'out'),
        'auto_start': True})

    assert not main_window.batchModeCheckbox.isChecked()
    assert 'Batch mode was turned off' in _log(main_window)

    main_window._auto_start_requested = False
    _use_color_range(main_window)
    with patch(f'{MAIN_WINDOW}.AnalyzeService') as analyze, \
            patch(f'{MAIN_WINDOW}.BatchAnalyzeService') as batch, \
            patch(f'{MAIN_WINDOW}.QThread'), \
            patch.object(main_window, '_start_terrain_acquisition'):
        main_window._startButton_clicked()
    analyze.assert_called_once()
    batch.assert_not_called()


def test_wizard_leaves_batch_mode_off_quietly(main_window):
    main_window.batchModeCheckbox.setChecked(False)
    main_window.populate_from_wizard_data({'auto_start': False})
    assert 'Batch mode was turned off' not in _log(main_window)


# --- loading one folder's results -------------------------------------------

def _results_file(tmp_path, run_status=True, **extra):
    xml = XmlService()
    xml.add_settings_to_xml(
        input_dir=str(tmp_path / 'mission' / 'gridA'), output_dir=str(tmp_path / 'results' / 'gridA'),
        identifier_color=(0, 255, 0), aoi_radius=15, algorithm='ColorRange', thermal=False,
        num_processes=1, min_area=10, max_area=0, hist_ref_path=None, kmeans_clusters=None,
        options={}, **extra)
    if run_status:
        xml.set_run_status(False, 2, 0)
    os.makedirs(str(tmp_path / 'results' / 'gridA' / 'ADIAT_Results'), exist_ok=True)
    path = str(tmp_path / 'results' / 'gridA' / 'ADIAT_Results' / 'ADIAT_Data.xml')
    xml.save_xml_file(path)
    return path


def test_loading_one_batch_folder_restores_the_whole_run(main_window, tmp_path):
    """Regression: loading one folder's results set the input and output to
    that subfolder, so Start with batch mode on nested the output a level
    deeper. The whole run is restored instead."""
    path = _results_file(tmp_path, batch_input_dir=str(tmp_path / 'mission'),
                         batch_output_dir=str(tmp_path / 'results'))
    main_window.batchModeCheckbox.setChecked(False)

    main_window._get_settings_from_xml(path)

    assert main_window.inputFolderLine.text() == str(tmp_path / 'mission')
    assert main_window.outputFolderLine.text() == str(tmp_path / 'results')
    assert main_window.batchModeCheckbox.isChecked()
    assert main_window.results_path == path  # View Results still opens this folder
    assert 'belong to a batch run' in _log(main_window)


@pytest.mark.parametrize('checked', [True, False])
def test_results_from_an_older_build_leave_batch_mode_alone(main_window, tmp_path, checked):
    """Backward compatibility: older results do not say whether they came
    from a batch, so the folders load as recorded and the checkbox stays."""
    path = _results_file(tmp_path, run_status=False)
    main_window.batchModeCheckbox.setChecked(checked)

    main_window._get_settings_from_xml(path)

    assert main_window.inputFolderLine.text() == str(tmp_path / 'mission' / 'gridA')
    assert main_window.outputFolderLine.text() == str(tmp_path / 'results' / 'gridA')
    assert main_window.batchModeCheckbox.isChecked() is checked


def test_single_run_results_turn_batch_mode_off(main_window, tmp_path):
    """Current results that name no batch run come from a single-folder run."""
    path = _results_file(tmp_path)
    main_window.batchModeCheckbox.setChecked(True)

    main_window._get_settings_from_xml(path)

    assert not main_window.batchModeCheckbox.isChecked()
    assert main_window.inputFolderLine.text() == str(tmp_path / 'mission' / 'gridA')


# --- progress and completion -------------------------------------------------

def test_folder_progress_goes_to_the_status_bar_not_the_log(main_window):
    """Regression: each folder's start was logged twice."""
    log_before = _log(main_window)

    main_window._on_batch_progress(2, 5, 'gridB')

    assert _log(main_window) == log_before
    assert 'gridB' in main_window.statusBar().currentMessage()
    assert '2' in main_window.statusBar().currentMessage()


def _outcome(**changes):
    outcome = {
        'total': 3, 'succeeded': 3, 'failed': 0, 'cancelled_folders': 0, 'not_started': 0, 'skipped': 0,
        'cancelled': False, 'images_failed': 0, 'folders_with_image_errors': 0,
        'search_project_path': '', 'summary_path': '', 'error': '',
    }
    outcome.update(changes)
    return outcome


def _finish(main_window, outcome, project=''):
    """Deliver sig_done for a run with this outcome; return the dialog mock."""
    main_window.batchService = MagicMock()
    main_window.batchService.get_outcome.return_value = outcome
    main_window._batch_running = True
    with patch(f'{MAIN_WINDOW}.QMessageBox') as box_class, patch.object(main_window, '_open_coordinator'):
        main_window._on_batch_done(outcome['succeeded'], outcome['failed'], project)
    return box_class


def test_cancelled_run_is_reported_as_cancelled(main_window):
    """Regression: a cancelled run was announced as a normal finish."""
    box_class = _finish(main_window, _outcome(succeeded=1, cancelled=True, cancelled_folders=1, not_started=1))
    box = box_class.return_value

    box.setWindowTitle.assert_called_once_with('Batch Processing Cancelled')
    box.setIcon.assert_called_once_with(box_class.Warning)
    text = box.setText.call_args.args[0]
    assert 'cancelled' in text and '1 not started' in text and 'Resume' in text
    assert '--- Batch Processing Cancelled ---' in _log(main_window)
    assert not main_window._batch_running
    assert main_window.startButton.isEnabled()


def test_images_that_could_not_be_analyzed_are_reported(main_window, tmp_path):
    """Regression: a run whose images failed reported plain success."""
    project = str(tmp_path / 'ADIAT_Search_run.xml')
    box_class = _finish(main_window, _outcome(images_failed=4, folders_with_image_errors=2), project)
    box = box_class.return_value

    box.setIcon.assert_called_once_with(box_class.Warning)
    text = box.setText.call_args.args[0]
    assert '4 image(s) in 2 folder(s) could not be analyzed' in text
    box.setWindowTitle.assert_called_once_with('Batch Processing Complete')
    assert main_window._view_results_mode == 'coordinator'


def test_clean_run_and_kept_folders(main_window, tmp_path):
    project = str(tmp_path / 'ADIAT_Search_run.xml')
    box_class = _finish(main_window, _outcome(skipped=2), project)
    box = box_class.return_value

    box.setIcon.assert_called_once_with(box_class.Information)
    text = box.setText.call_args.args[0]
    assert '3 folder(s) succeeded, 0 folder(s) failed' in text
    assert '2 finished folder(s) were kept' in text
    assert '--- Batch Processing Completed ---' in _log(main_window)


def test_run_error_is_reported(main_window):
    box_class = _finish(main_window, _outcome(succeeded=0, error='disk full'))
    assert 'disk full' in box_class.return_value.setText.call_args.args[0]
    box_class.return_value.setIcon.assert_called_once_with(box_class.Warning)


# --- one real batch run through the window ----------------------------------

def test_real_batch_run_then_declined_rerun(main_window, qtbot, tmp_path):
    """End to end: a batch run on a worker thread finishes with the results
    button on the Search Coordinator; pressing Start again offers to re-run,
    and declining leaves that button as it was."""
    _write_images(str(tmp_path / 'input' / 'gridA'))
    _write_images(str(tmp_path / 'input' / 'gridB'))
    _batch_window(main_window, tmp_path / 'input', tmp_path / 'output')

    with patch(f'{MAIN_WINDOW}.QMessageBox'), patch.object(main_window, '_start_terrain_acquisition'):
        main_window._startButton_clicked()
        assert main_window._batch_running
        qtbot.waitUntil(lambda: not main_window._batch_running, timeout=60000)

    outcome = main_window.batchService.get_outcome()
    assert (outcome['succeeded'], outcome['failed'], outcome['cancelled']) == (2, 0, False)
    assert main_window._view_results_mode == 'coordinator'
    assert os.path.isfile(main_window._search_project_path)
    project = main_window._search_project_path
    log = _log(main_window)
    assert log.count('--- Batch 1/2: gridA ---') == 1  # logged once, not twice

    seen = []
    with patch.object(QMessageBox, 'exec', _answer('No', seen)), \
            patch.object(main_window, '_start_terrain_acquisition'):
        main_window._startButton_clicked()

    assert seen[0]['title'] == 'Batch Already Complete'
    assert main_window._view_results_mode == 'coordinator'
    assert main_window._search_project_path == project
    assert main_window.viewResultsButton.isEnabled()
