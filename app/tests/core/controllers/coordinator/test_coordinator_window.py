"""
Tests for CoordinatorWindow.load_project_file.

Covers opening a Search Coordinator project directly from a known path (the
path a batch run produces), without going through the file-picker dialog.
"""

import pytest
from unittest.mock import patch

from core.controllers.coordinator.CoordinatorWindow import CoordinatorWindow


_SEARCH_PROJECT_XML = (
    '<?xml version="1.0"?><search_project>'
    '<metadata><name>Batch Run</name><created_by>Tester</created_by></metadata>'
    '<batches/><consolidated_aois/></search_project>'
)

_SEARCH_PROJECT_WITH_BATCH_XML = (
    '<?xml version="1.0"?><search_project>'
    '<metadata><name>Batch Run</name><created_by>Tester</created_by></metadata>'
    '<batches><batch>'
    '<batch_id>batch_001</batch_id>'
    '<original_xml_path>C:/results/batch_001/ADIAT_Data.xml</original_xml_path>'
    '<algorithm>ColorRange</algorithm>'
    '<image_count>15</image_count>'
    '<reviews/>'
    '</batch></batches><consolidated_aois/></search_project>'
)


@pytest.fixture
def coordinator_window(qtbot):
    window = CoordinatorWindow('Light')
    qtbot.addWidget(window)
    return window


def test_load_project_file_success(coordinator_window, tmp_path):
    """A valid project path loads and enables project controls without dialogs."""
    project = tmp_path / 'ADIAT_Search_Batch.xml'
    project.write_text(_SEARCH_PROJECT_XML, encoding='utf-8')

    with patch('core.controllers.coordinator.CoordinatorWindow.QMessageBox') as mock_box:
        result = coordinator_window.load_project_file(str(project))

    assert result is True
    assert coordinator_window.project_path == str(project)
    assert coordinator_window.save_project_btn.isEnabled()
    assert coordinator_window.add_batch_btn.isEnabled()
    # Success is silent; no critical/information dialog should be raised here.
    mock_box.critical.assert_not_called()


def test_load_project_file_missing_path(coordinator_window, tmp_path):
    """A missing project path reports an error and does not enable controls."""
    missing = str(tmp_path / 'does_not_exist.xml')

    with patch('core.controllers.coordinator.CoordinatorWindow.QMessageBox') as mock_box:
        result = coordinator_window.load_project_file(missing)

    assert result is False
    assert coordinator_window.project_path is None
    assert not coordinator_window.save_project_btn.isEnabled()
    mock_box.critical.assert_called_once()


def test_review_button_disabled_until_project_loaded(coordinator_window, tmp_path):
    """The Review Selected Batch button is enabled only once a project loads."""
    assert not coordinator_window.review_batch_btn.isEnabled()

    project = tmp_path / 'ADIAT_Search_Batch.xml'
    project.write_text(_SEARCH_PROJECT_WITH_BATCH_XML, encoding='utf-8')
    with patch('core.controllers.coordinator.CoordinatorWindow.QMessageBox'):
        coordinator_window.load_project_file(str(project))

    assert coordinator_window.review_batch_btn.isEnabled()


def test_review_selected_batch_opens_viewer(coordinator_window, tmp_path):
    """Clicking Review with a row selected opens that batch in the Viewer."""
    project = tmp_path / 'ADIAT_Search_Batch.xml'
    project.write_text(_SEARCH_PROJECT_WITH_BATCH_XML, encoding='utf-8')
    with patch('core.controllers.coordinator.CoordinatorWindow.QMessageBox'):
        coordinator_window.load_project_file(str(project))

    assert coordinator_window.batch_table.rowCount() == 1
    coordinator_window.batch_table.selectRow(0)

    with patch.object(coordinator_window, '_open_batch_in_viewer') as open_viewer:
        coordinator_window._review_selected_batch()

    open_viewer.assert_called_once_with(0, 0)


def test_review_selected_batch_no_selection_warns(coordinator_window):
    """Clicking Review with no row selected warns and opens nothing."""
    with patch('core.controllers.coordinator.CoordinatorWindow.QMessageBox') as mock_box, \
            patch.object(coordinator_window, '_open_batch_in_viewer') as open_viewer:
        coordinator_window._review_selected_batch()

    mock_box.information.assert_called_once()
    open_viewer.assert_not_called()


# --- opening a batch in the results viewer ---------------------------------

_VIEWER = 'core.controllers.images.viewer.Viewer.Viewer'


def _batch_results(coordinator_window, tmp_path):
    """Point the coordinator's first batch at an existing results file."""
    results = tmp_path / 'ADIAT_Data.xml'
    results.write_text('<data><settings/><images/></data>')
    coordinator_window._batch_status = [{'xml_path': str(results)}]


def test_open_batch_shows_the_viewer(coordinator_window, tmp_path):
    from PySide6.QtWidgets import QApplication
    _batch_results(coordinator_window, tmp_path)

    with patch(_VIEWER) as viewer_cls:
        viewer_cls.return_value.load_cancelled = False
        coordinator_window._open_batch_in_viewer(0, 0)

    viewer_cls.return_value.show.assert_called_once()
    assert coordinator_window.batch_viewer is viewer_cls.return_value
    assert QApplication.overrideCursor() is None
    coordinator_window.batch_viewer = None


def test_open_batch_does_not_show_a_viewer_whose_load_was_cancelled(coordinator_window, tmp_path):
    """The user cancelled locating the batch's missing images: the viewer is
    half built and must not be shown or kept."""
    _batch_results(coordinator_window, tmp_path)

    with patch(_VIEWER) as viewer_cls:
        viewer_cls.return_value.load_cancelled = True
        coordinator_window._open_batch_in_viewer(0, 0)

    viewer_cls.return_value.show.assert_not_called()
    assert coordinator_window.batch_viewer is None


def test_open_batch_closes_the_previous_viewer_first(coordinator_window, tmp_path):
    """A replaced viewer is deleted without a closeEvent; left open, its
    running threads go down with it."""
    from unittest.mock import MagicMock
    _batch_results(coordinator_window, tmp_path)
    previous = MagicMock()
    previous.close.return_value = True
    coordinator_window.batch_viewer = previous

    with patch(_VIEWER) as viewer_cls:
        viewer_cls.return_value.load_cancelled = False
        coordinator_window._open_batch_in_viewer(0, 0)

    previous.close.assert_called_once()
    assert coordinator_window.batch_viewer is viewer_cls.return_value
    coordinator_window.batch_viewer = None


def test_open_batch_keeps_a_viewer_that_refuses_to_close(coordinator_window, tmp_path):
    from unittest.mock import MagicMock
    _batch_results(coordinator_window, tmp_path)
    previous = MagicMock()
    previous.close.return_value = False      # unsaved review changes, kept open by the user
    coordinator_window.batch_viewer = previous

    with patch(_VIEWER) as viewer_cls:
        coordinator_window._open_batch_in_viewer(0, 0)

    viewer_cls.assert_not_called()
    assert coordinator_window.batch_viewer is previous
    coordinator_window.batch_viewer = None
