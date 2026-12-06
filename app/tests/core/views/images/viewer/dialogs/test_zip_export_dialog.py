"""Tests for ZipExportDialog option defaults and round-tripping."""

import pytest
from PySide6.QtWidgets import QApplication

from core.services.export.ExportOptionsService import ZIP_EXPORT_DEFAULTS
from core.views.images.viewer.dialogs.ZipExportDialog import ZipExportDialog


@pytest.fixture(scope='session')
def app():
    return QApplication.instance() or QApplication([])


def test_defaults_are_the_services_defaults(app):
    dialog = ZipExportDialog(None)
    assert dialog.get_options() == ZIP_EXPORT_DEFAULTS
    assert dialog.should_include_images_without_flagged_aois() is False


@pytest.mark.parametrize('mode', ['native', 'augmented', 'results_only'])
def test_options_round_trip(app, mode):
    dialog = ZipExportDialog(None)
    chosen = {'export_mode': mode, 'include_images_without_flagged_aois': True}

    dialog.set_options(chosen)

    assert dialog.get_options() == chosen
    # Results-only always carries the complete results file
    assert dialog.include_no_flagged_checkbox.isEnabled() is (mode != 'results_only')


def test_set_options_ignores_garbage(app):
    dialog = ZipExportDialog(None)
    dialog.set_options({'export_mode': 'tarball', 'include_images_without_flagged_aois': 'yes'})
    dialog.set_options(None)
    assert dialog.get_options() == ZIP_EXPORT_DEFAULTS
