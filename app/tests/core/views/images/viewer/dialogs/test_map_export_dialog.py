"""
Comprehensive tests for MapExportDialog.

Tests dialog for configuring map export options.
"""

import pytest
from PySide6.QtWidgets import QApplication
from core.views.images.viewer.dialogs.MapExportDialog import MapExportDialog


@pytest.fixture(scope='session')
def app():
    """Create QApplication for widget tests."""
    return QApplication.instance() or QApplication([])


def test_map_export_dialog_initialization(app):
    """Test MapExportDialog initialization."""
    dialog = MapExportDialog()
    assert dialog is not None
    assert dialog.windowTitle() == "Map Export Options"


def test_get_export_type_kml_default(app):
    """Test that KML is selected by default."""
    dialog = MapExportDialog()
    export_type = dialog.get_export_type()
    assert export_type == 'kml'


def test_get_export_type_caltopo(app):
    """Test selecting CalTopo export type."""
    dialog = MapExportDialog()
    dialog.caltopo_radio.setChecked(True)
    export_type = dialog.get_export_type()
    assert export_type == 'caltopo'


def test_should_include_locations_default(app):
    """Test that locations are included by default."""
    dialog = MapExportDialog()
    assert dialog.should_include_locations() is True


def test_should_include_flagged_aois_default(app):
    """Test that flagged AOIs are included by default."""
    dialog = MapExportDialog()
    assert dialog.should_include_flagged_aois() is True


def test_should_include_coverage_default(app):
    """Test that coverage is included by default."""
    dialog = MapExportDialog()
    assert dialog.should_include_coverage() is True


def test_should_include_images_disabled_for_kml(app):
    """Test that images option is disabled for KML."""
    dialog = MapExportDialog()
    dialog.kml_radio.setChecked(True)
    assert dialog.include_images.isEnabled() is False


def test_should_include_images_enabled_for_caltopo(app):
    """Test that images option is enabled for CalTopo."""
    dialog = MapExportDialog()
    dialog.caltopo_radio.setChecked(True)
    assert dialog.include_images.isEnabled() is True


def test_should_include_images_default(app):
    """Test that images are included by default."""
    dialog = MapExportDialog()
    dialog.caltopo_radio.setChecked(True)  # Enable the option
    assert dialog.should_include_images() is True


def test_should_include_pod_default_off(app):
    """POD is heavy compute, so it is opt-in (off by default)."""
    dialog = MapExportDialog()
    assert dialog.should_include_pod() is False


def test_show_pod_on_map_gated_on_include(app):
    """Show-on-map is enabled only when POD is enabled; default on."""
    dialog = MapExportDialog()
    assert dialog.show_pod_on_map.isEnabled() is False
    assert dialog.should_show_pod_on_map() is False
    dialog.include_pod.setChecked(True)
    assert dialog.show_pod_on_map.isEnabled() is True
    assert dialog.show_pod_on_map.isChecked() is True
    assert dialog.should_show_pod_on_map() is True


def test_show_pod_on_map_requires_include(app):
    """show_pod_on_map returns False when POD itself is disabled."""
    dialog = MapExportDialog()
    dialog.show_pod_on_map.setChecked(True)
    dialog.include_pod.setChecked(False)
    assert dialog.should_show_pod_on_map() is False


def test_include_images_without_flagged_aois_defaults_off(app):
    """Off, as in the PDF and ZIP exports; it used to default on here only."""
    dialog = MapExportDialog()
    assert dialog.should_include_images_without_flagged_aois() is False


def test_options_round_trip_through_the_dialog(app):
    from core.services.export.ExportOptionsService import MAP_EXPORT_DEFAULTS
    chosen = dict(MAP_EXPORT_DEFAULTS, export_type='caltopo', include_locations=False,
                  include_images_without_flagged_aois=True, include_pod=True,
                  show_pod_on_map=False, include_images=False, aoi_photo_mode='thumbnail')
    dialog = MapExportDialog()

    dialog.set_options(chosen)

    assert dialog.get_options() == chosen
    # Dependent enable states follow the restored choices
    assert dialog.caltopo_options_group.isEnabled() is True
    assert dialog.include_images_without_flagged_aois.isEnabled() is False
    assert dialog.show_pod_on_map.isEnabled() is True
    assert dialog.aoi_photo_mode.isEnabled() is False


def test_defaults_are_the_services_defaults(app):
    from core.services.export.ExportOptionsService import MAP_EXPORT_DEFAULTS
    assert MapExportDialog().get_options() == MAP_EXPORT_DEFAULTS


def test_set_options_ignores_garbage(app):
    dialog = MapExportDialog()
    before = dialog.get_options()
    dialog.set_options(None)
    dialog.set_options({'export_type': 'shapefile', 'include_coverage': 'yes', 'aoi_photo_mode': 'huge'})
    assert dialog.get_options() == before


# ---------------------------------------------------------------------------
# Naming: the coverage product is EAC (Estimated Area Coverage)
# ---------------------------------------------------------------------------

def test_coverage_option_is_labelled_eac(app):
    dialog = MapExportDialog()
    assert dialog.pod_group.title() == "Estimated Area Coverage (EAC)"
    assert dialog.include_pod.text() == "EAC heatmap (terrain-aware)"
    tooltip = dialog.include_pod.toolTip()
    assert "Estimated Area Coverage (EAC)" in tooltip
    assert "coverage_eac.tif" in tooltip


def test_no_export_dialog_text_says_pod(app):
    dialog = MapExportDialog()
    from PySide6.QtWidgets import QAbstractButton, QGroupBox, QLabel, QWidget
    strings = [dialog.windowTitle()]
    for child in dialog.findChildren(QWidget):
        strings.append(child.toolTip())
        if isinstance(child, (QAbstractButton, QLabel)):
            strings.append(child.text())
        if isinstance(child, QGroupBox):
            strings.append(child.title())
    offenders = [s for s in strings if s and ("POD" in s or "probability" in s.lower())]
    assert offenders == []
