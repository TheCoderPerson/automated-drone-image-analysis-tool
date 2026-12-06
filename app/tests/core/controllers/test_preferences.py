"""Tests for the Preferences dialog terrain-card arrangement."""

from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QWidget

from core.controllers.Preferences import Preferences


def _make_parent():
    parent = MagicMock()

    def get_setting(key, default=None):
        values = {
            'Language': 'en',
            'MaxAOIs': 200,
            'Theme': 'Dark',
            'AOIRadius': 15,
            'PositionFormat': 'Lat/Long - Decimal Degrees',
            'TemperatureUnit': 'Fahrenheit',
            'DistanceUnit': 'Feet',
            'TerrainProviderId': 'terrarium',
        }
        return values.get(key, default if default is not None else '')

    parent.settings_service.get_setting.side_effect = get_setting
    parent.settings_service.get_bool_setting.side_effect = lambda k, d=False: {
        'OfflineOnly': False,
        'UseTerrainElevation': True,
    }.get(k, d)
    return parent


@pytest.fixture
def preferences(qtbot):
    dialog = Preferences(_make_parent())
    qtbot.addWidget(dialog)
    return dialog


def _card_children(card):
    layout = card.layout()
    return [layout.itemAt(i).widget() for i in range(layout.count())]


# ---------------------------------------------------------------------------
# Terrain cache display
# ---------------------------------------------------------------------------

def test_terrain_cache_local_provider_shows_na_not_error(preferences):
    """A local-only provider (USGS 3DEP GeoTIFFs) has no download cache, so
    get_service_info() reports cache=None. That must read 'N/A (local tiles)',
    NOT 'Error' (regression: info.get('cache', {}) returned None and
    None.get(...) blew up into the swallowed 'Error')."""
    service = MagicMock()
    service.get_service_info.return_value = {
        'provider': 'USGS 3DEP 1m (Local GeoTIFF)', 'cache': None}
    preferences._get_terrain_service = MagicMock(return_value=service)

    preferences._update_terrain_cache_display()

    assert preferences.terrainCacheSizeLabel.text() == "N/A (local tiles)"


def test_terrain_cache_online_provider_shows_tiles_and_size(preferences):
    """A caching provider (Terrain Tiles) reports tile count and size."""
    service = MagicMock()
    service.get_service_info.return_value = {
        'provider': 'AWS Terrain Tiles', 'cache': {'total_tiles': 12, 'total_size_mb': 3.5}}
    preferences._get_terrain_service = MagicMock(return_value=service)

    preferences._update_terrain_cache_display()

    assert preferences.terrainCacheSizeLabel.text() == "12 tiles (3.5 MB)"


def test_terrain_cache_no_service_shows_not_available(preferences):
    preferences._get_terrain_service = MagicMock(return_value=None)
    preferences._update_terrain_cache_display()
    assert preferences.terrainCacheSizeLabel.text() == "Not available"


def test_terrain_card_groups_all_three_controls(preferences):
    """The three related terrain controls live inside one Terrain card, in
    order: Use Terrain Elevation, Elevation Source, Terrain Cache."""
    assert hasattr(preferences, 'terrainCard')
    children = _card_children(preferences.terrainCard)

    assert children == [
        preferences.terrainWidget,
        preferences.terrainProviderGroup,
        preferences.terrainCacheWidget,
    ]


def test_canopy_group_is_at_the_bottom_below_terrain(preferences):
    """The Canopy Data Source group is the last item, directly below the
    Terrain card."""
    layout = preferences.verticalLayout_2
    last = layout.itemAt(layout.count() - 1).widget()
    second_last = layout.itemAt(layout.count() - 2).widget()
    assert last is preferences.canopySourceGroup
    assert second_last is preferences.terrainCard


def test_preferences_use_scroll_area(preferences):
    """All settings live inside a scroll area so the dialog can stay compact."""
    assert hasattr(preferences, 'scrollArea')
    assert preferences.scrollArea.widgetResizable()
    assert preferences.scrollArea.widget() is preferences.mainWidget


def test_terrain_controls_not_left_in_top_level_layout(preferences):
    """The card's controls were moved out of the main layout (no duplicates)."""
    layout = preferences.verticalLayout_2
    top_level = {layout.itemAt(i).widget() for i in range(layout.count())}

    assert preferences.terrainWidget not in top_level
    assert preferences.terrainCacheWidget not in top_level
    assert preferences.terrainProviderGroup not in top_level
    # Only the card itself represents them at the top level.
    assert preferences.terrainCard in top_level


# ---------------------------------------------------------------------------
# 3DEP inactive-until-configured warning + baseline note
# ---------------------------------------------------------------------------

def test_baseline_note_present(preferences):
    """The card states the overlay semantics: AWS baseline always available,
    3DEP adds local detail."""
    assert "baseline" in preferences.terrainBaselineLabel.text()
    assert not preferences.terrainBaselineLabel.isHidden()


def test_3dep_warning_hidden_for_online_provider(preferences):
    # Fixture provider is terrarium -> fields and warning hidden.
    assert preferences.terrain3DEPPathsWarningLabel.isHidden()


def test_3dep_warning_shown_when_local_selected_without_paths(preferences):
    idx = preferences.terrainProviderComboBox.findData('usgs_3dep_local')
    preferences.terrainProviderComboBox.setCurrentIndex(idx)
    assert not preferences.terrain3DEPPathsWarningLabel.isHidden()
    assert "inactive" in preferences.terrain3DEPPathsWarningLabel.text()


def test_3dep_warning_clears_once_both_paths_set(preferences, tmp_path):
    manifest = tmp_path / "dem_manifest.csv"
    manifest.write_text("filename,minX,minY,maxX,maxY\n")
    idx = preferences.terrainProviderComboBox.findData('usgs_3dep_local')
    preferences.terrainProviderComboBox.setCurrentIndex(idx)
    preferences.terrain3DEPManifestEdit.setText(str(manifest))
    preferences._update_terrain_3dep_manifest()
    assert not preferences.terrain3DEPPathsWarningLabel.isHidden()  # tiles still missing
    preferences.terrain3DEPTilesEdit.setText(str(tmp_path))
    preferences._update_terrain_3dep_tiles()
    assert preferences.terrain3DEPPathsWarningLabel.isHidden()


def test_3dep_warning_flags_missing_files(preferences, tmp_path):
    """Paths set but gone from disk (moved/deleted results folder) show the
    dangling-registration message, not the paths-unset one."""
    idx = preferences.terrainProviderComboBox.findData('usgs_3dep_local')
    preferences.terrainProviderComboBox.setCurrentIndex(idx)
    preferences.terrain3DEPManifestEdit.setText(str(tmp_path / "gone" / "m.csv"))
    preferences.terrain3DEPTilesEdit.setText(str(tmp_path / "gone"))
    preferences._refresh_terrain_provider_visibility()
    assert not preferences.terrain3DEPPathsWarningLabel.isHidden()
    assert "no longer exist" in preferences.terrain3DEPPathsWarningLabel.text()


def test_3dep_warning_hidden_when_files_exist(preferences, tmp_path):
    manifest = tmp_path / "dem_manifest.csv"
    manifest.write_text("filename,minX,minY,maxX,maxY\n")
    idx = preferences.terrainProviderComboBox.findData('usgs_3dep_local')
    preferences.terrainProviderComboBox.setCurrentIndex(idx)
    preferences.terrain3DEPManifestEdit.setText(str(manifest))
    preferences.terrain3DEPTilesEdit.setText(str(tmp_path))
    preferences._refresh_terrain_provider_visibility()
    assert preferences.terrain3DEPPathsWarningLabel.isHidden()


def test_canopy_warning_flags_missing_files(preferences, tmp_path):
    cidx = preferences.canopyKindComboBox.findData('meta')
    preferences.canopyKindComboBox.setCurrentIndex(cidx)
    preferences.canopyManifestEdit.setText(str(tmp_path / "gone" / "chm_manifest.csv"))
    preferences.canopyTilesEdit.setText(str(tmp_path / "gone"))
    preferences._refresh_canopy_visibility()
    assert not preferences.canopyPathsWarningLabel.isHidden()
    assert "no longer exist" in preferences.canopyPathsWarningLabel.text()


# ---------------------------------------------------------------------------
# Image viewer control scheme
# ---------------------------------------------------------------------------

def test_control_scheme_combo_uses_stable_ids(preferences):
    combo = preferences.controlSchemeComboBox
    assert [combo.itemData(i) for i in range(combo.count())] == ['classic', 'standard']
    assert combo.currentData() == 'classic'


def test_control_scheme_change_persists_and_pushes_live(preferences):
    combo = preferences.controlSchemeComboBox
    combo.setCurrentIndex(combo.findData('standard'))

    preferences.parent.settings_service.set_setting.assert_any_call(
        'ViewerControlScheme', 'standard')
    preferences.parent.viewer.apply_control_scheme.assert_called()


# ---------------------------------------------------------------------------
# AOI circle thickness
# ---------------------------------------------------------------------------

def test_circle_thickness_defaults_to_the_legacy_weight(preferences):
    """With nothing stored, the circles keep the 2 px weight they always had."""
    assert preferences.AOICircleThicknessSpinBox.value() == 2


def test_circle_thickness_loads_the_stored_value(qtbot):
    parent = _make_parent()
    base_get_setting = parent.settings_service.get_setting.side_effect
    parent.settings_service.get_setting.side_effect = (
        lambda key, default=None: '7' if key == 'AOICircleThickness' else base_get_setting(key, default))

    dialog = Preferences(parent)
    qtbot.addWidget(dialog)

    assert dialog.AOICircleThicknessSpinBox.value() == 7


def test_changing_circle_thickness_persists_it_and_pushes_it_to_the_viewer(preferences):
    preferences.parent.settings_service.set_setting.reset_mock()

    preferences.AOICircleThicknessSpinBox.setValue(9)

    preferences.parent.settings_service.set_setting.assert_called_once_with('AOICircleThickness', 9)
    preferences.parent.viewer.apply_aoi_circle_thickness.assert_called_once_with()


def test_changing_circle_thickness_without_a_viewer_still_persists(preferences):
    preferences.parent.viewer = None

    preferences.AOICircleThicknessSpinBox.setValue(9)

    preferences.parent.settings_service.set_setting.assert_any_call('AOICircleThickness', 9)


def test_changing_circle_thickness_tolerates_a_viewer_without_the_hook(preferences):
    """The streaming window also opens Preferences; anything without the
    hook just keeps the setting for the next results viewer."""
    preferences.parent.viewer = MagicMock(spec=[])

    preferences.AOICircleThicknessSpinBox.setValue(9)

    preferences.parent.settings_service.set_setting.assert_any_call('AOICircleThickness', 9)


# ---------------------------------------------------------------------------
# Offline Only
# ---------------------------------------------------------------------------

def test_toggling_offline_only_persists_it_and_pushes_it_to_the_viewer(preferences):
    """An open GPS map used to learn about the change only when it was reopened."""
    preferences.parent.settings_service.set_setting.reset_mock()

    preferences.offlineOnlyCheckBox.setChecked(True)

    preferences.parent.settings_service.set_setting.assert_called_once_with('OfflineOnly', True)
    preferences.parent.viewer.apply_offline_only.assert_called_once_with()


def test_toggling_offline_only_without_a_viewer_still_persists(preferences):
    preferences.parent.viewer = None

    preferences.offlineOnlyCheckBox.setChecked(True)

    preferences.parent.settings_service.set_setting.assert_any_call('OfflineOnly', True)


def test_toggling_offline_only_tolerates_a_viewer_without_the_hook(preferences):
    preferences.parent.viewer = MagicMock(spec=[])

    preferences.offlineOnlyCheckBox.setChecked(True)

    preferences.parent.settings_service.set_setting.assert_any_call('OfflineOnly', True)


# ---------------------------------------------------------------------------
# Live apply reaches every open results viewer
# ---------------------------------------------------------------------------

class _FakeViewer(QWidget):
    """A top-level window with the viewer's live-apply hooks."""

    def __init__(self):
        super().__init__()
        self.thickness_calls = 0
        self.scheme_calls = 0
        self.display_calls = []

    def apply_aoi_circle_thickness(self):
        self.thickness_calls += 1

    def apply_control_scheme(self):
        self.scheme_calls += 1

    def apply_display_preferences(self, **kwargs):
        self.display_calls.append(kwargs)


@pytest.fixture
def coordinator_viewer(qtbot):
    """A viewer the window that opened Preferences has no reference to -
    the Search Coordinator's batch viewer."""
    viewer = _FakeViewer()
    qtbot.addWidget(viewer)
    return viewer


def test_circle_thickness_reaches_a_viewer_the_parent_does_not_hold(preferences, coordinator_viewer):
    """Only ``parent.viewer`` used to be told, so a viewer opened from the
    Search Coordinator kept the old thickness until it was reopened."""
    preferences.AOICircleThicknessSpinBox.setValue(9)

    assert coordinator_viewer.thickness_calls == 1
    preferences.parent.viewer.apply_aoi_circle_thickness.assert_called_once_with()


def test_control_scheme_reaches_a_viewer_the_parent_does_not_hold(preferences, coordinator_viewer):
    combo = preferences.controlSchemeComboBox
    combo.setCurrentIndex(combo.findData('standard'))

    assert coordinator_viewer.scheme_calls == 1


def test_a_viewer_is_told_once_even_when_it_is_also_the_parents_viewer(preferences, coordinator_viewer):
    preferences.parent.viewer = coordinator_viewer

    preferences.AOICircleThicknessSpinBox.setValue(9)

    assert coordinator_viewer.thickness_calls == 1


def test_one_viewer_failing_does_not_stop_the_others(preferences, coordinator_viewer):
    preferences.parent.viewer.apply_aoi_circle_thickness.side_effect = RuntimeError("boom")

    preferences.AOICircleThicknessSpinBox.setValue(9)

    assert coordinator_viewer.thickness_calls == 1


def test_windows_without_the_hook_are_left_alone(preferences, qtbot):
    other = QWidget()
    qtbot.addWidget(other)

    preferences.AOICircleThicknessSpinBox.setValue(9)  # must not raise

    assert other not in preferences._open_results_viewers('apply_aoi_circle_thickness')


# ---------------------------------------------------------------------------
# Units and coordinate format are pushed to open viewers
# ---------------------------------------------------------------------------

def _other_item(combo):
    """Text of an item other than the current one."""
    index = (combo.currentIndex() + 1) % combo.count()
    return index, combo.itemText(index)


def test_distance_unit_change_persists_and_pushes_live(preferences, coordinator_viewer):
    """Unit changes were only saved. An open viewer kept the old unit, while
    the AOI ruler - which read the saved value - switched on its own."""
    index, text = _other_item(preferences.distanceComboBox)

    preferences.distanceComboBox.setCurrentIndex(index)

    preferences.parent.settings_service.set_setting.assert_any_call('DistanceUnit', text)
    preferences.parent.viewer.apply_display_preferences.assert_called_once_with(distance_unit=text)
    assert coordinator_viewer.display_calls == [{'distance_unit': text}]


def test_temperature_unit_change_persists_and_pushes_live(preferences, coordinator_viewer):
    index, text = _other_item(preferences.temperatureComboBox)

    preferences.temperatureComboBox.setCurrentIndex(index)

    preferences.parent.settings_service.set_setting.assert_any_call('TemperatureUnit', text)
    preferences.parent.viewer.apply_display_preferences.assert_called_once_with(temperature_unit=text)
    assert coordinator_viewer.display_calls == [{'temperature_unit': text}]


def test_position_format_change_persists_and_pushes_live(preferences, coordinator_viewer):
    index, text = _other_item(preferences.positionFormatComboBox)

    preferences.positionFormatComboBox.setCurrentIndex(index)

    preferences.parent.settings_service.set_setting.assert_any_call('PositionFormat', text)
    preferences.parent.viewer.apply_display_preferences.assert_called_once_with(position_format=text)
    assert coordinator_viewer.display_calls == [{'position_format': text}]


def test_unit_change_without_any_viewer_still_persists(preferences):
    preferences.parent.viewer = None
    index, text = _other_item(preferences.distanceComboBox)

    preferences.distanceComboBox.setCurrentIndex(index)

    preferences.parent.settings_service.set_setting.assert_any_call('DistanceUnit', text)
