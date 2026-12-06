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


class _OpenViewerWindow(QWidget):
    """A top-level window that follows the control scheme, like Viewer."""

    def __init__(self):
        super().__init__()
        self.applied = 0

    def apply_control_scheme(self):
        self.applied += 1


def test_control_scheme_change_reaches_viewers_the_opener_does_not_own(preferences, qtbot):
    """A batch viewer opened from the Review Coordinator is not
    ``parent.viewer``; it used to keep the old scheme until reopened."""
    batch_viewer = _OpenViewerWindow()
    qtbot.addWidget(batch_viewer)
    bystander = QWidget()                    # a window with no such method
    qtbot.addWidget(bystander)

    index = preferences.controlSchemeComboBox.findData('standard')
    preferences.controlSchemeComboBox.setCurrentIndex(index)   # fires the handler

    assert batch_viewer.applied == 1
    preferences.parent.viewer.apply_control_scheme.assert_called_once_with()


def test_control_scheme_change_applies_each_viewer_once(preferences, qtbot):
    """The opener's own viewer is also a top-level window: no double apply."""
    own_viewer = _OpenViewerWindow()
    qtbot.addWidget(own_viewer)
    preferences.parent.viewer = own_viewer

    preferences._update_viewer_control_scheme()

    assert own_viewer.applied == 1


def test_control_scheme_change_without_any_open_viewer(preferences):
    """Opened from a window with no viewer (streaming): persists, pushes nothing."""
    preferences.parent.viewer = None

    index = preferences.controlSchemeComboBox.findData('standard')
    preferences.controlSchemeComboBox.setCurrentIndex(index)   # fires the handler

    preferences.parent.settings_service.set_setting.assert_any_call(
        'ViewerControlScheme', 'standard')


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


def test_control_scheme_change_survives_a_viewer_being_torn_down(preferences, qtbot):
    """One window Qt has already deleted must not stop the others updating."""
    class _DyingViewer(_OpenViewerWindow):
        def apply_control_scheme(self):
            raise RuntimeError("Internal C++ object already deleted")

    dying = _DyingViewer()
    qtbot.addWidget(dying)
    healthy = _OpenViewerWindow()
    qtbot.addWidget(healthy)

    preferences._update_viewer_control_scheme()

    assert healthy.applied == 1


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
# Distance unit
#
# The combo used to be read and written by its displayed text. Under a
# translated UI that stored "Pies"/"Metri"/"Voet": the viewer read anything
# but 'Feet' as metres, and the next start reset anything but 'Feet' or
# 'Meters' to 'Feet' - whichever unit the operator had picked.
# ---------------------------------------------------------------------------

def _preferences_with_unit(qtbot, stored):
    parent = _make_parent()
    base_get_setting = parent.settings_service.get_setting.side_effect
    parent.settings_service.get_setting.side_effect = (
        lambda key, default=None: stored if key == 'DistanceUnit' else base_get_setting(key, default))
    dialog = Preferences(parent)
    qtbot.addWidget(dialog)
    return dialog


def test_distance_combo_uses_stable_ids(preferences):
    combo = preferences.distanceComboBox
    assert [combo.itemData(i) for i in range(combo.count())] == ['Meters', 'Feet']
    assert combo.currentData() == 'Feet'


def test_distance_unit_is_stored_by_id_not_by_label(preferences):
    combo = preferences.distanceComboBox
    # What a Spanish UI shows.
    combo.setItemText(combo.findData('Meters'), 'Metros')
    combo.setItemText(combo.findData('Feet'), 'Pies')
    preferences.parent.settings_service.set_setting.reset_mock()

    combo.setCurrentIndex(combo.findData('Meters'))
    preferences.parent.settings_service.set_setting.assert_called_once_with('DistanceUnit', 'Meters')

    combo.setCurrentIndex(combo.findData('Feet'))
    preferences.parent.settings_service.set_setting.assert_called_with('DistanceUnit', 'Feet')


def test_distance_unit_change_reaches_an_open_viewer(preferences):
    combo = preferences.distanceComboBox
    combo.setCurrentIndex(combo.findData('Meters'))
    preferences.parent.viewer.apply_display_preferences.assert_called_once_with(distance_unit='Meters')


def test_distance_unit_change_tolerates_a_viewer_without_the_hook(preferences):
    preferences.parent.viewer = MagicMock(spec=[])
    combo = preferences.distanceComboBox
    combo.setCurrentIndex(combo.findData('Meters'))
    preferences.parent.settings_service.set_setting.assert_any_call('DistanceUnit', 'Meters')


@pytest.mark.parametrize('stored, key', [
    ('Feet', 'Feet'), ('Meters', 'Meters'),
    ('ft', 'Feet'), ('m', 'Meters'),
    ('Pies', 'Feet'), ('Piedi', 'Feet'), ('Voet', 'Feet'),
    ('Metros', 'Meters'), ('Metri', 'Meters'), ('Meter', 'Meters'),
])
def test_stored_distance_units_load_and_migrate(qtbot, stored, key):
    dialog = _preferences_with_unit(qtbot, stored)

    assert dialog.distanceComboBox.currentData() == key
    set_setting = dialog.parent.settings_service.set_setting
    if stored == key:
        assert ('DistanceUnit', key) not in [c.args for c in set_setting.call_args_list]
    else:
        set_setting.assert_any_call('DistanceUnit', key)


# ---------------------------------------------------------------------------
# Theme, position format and temperature unit
#
# Same defect as the distance unit: the combos were selected and saved by
# their displayed text, so a Spanish UI stored "Oscuro" and
# "Lat/Lon - Grados decimales", and choosing "Claro" applied the dark theme
# because MainWindow.update_theme only recognises 'Light'.
# ---------------------------------------------------------------------------

_SPANISH_LABELS = {
    'themeComboBox': {'Light': 'Claro', 'Dark': 'Oscuro'},
    'positionFormatComboBox': {
        'Lat/Long - Decimal Degrees': 'Lat/Lon - Grados decimales',
        'Lat/Long - Degrees, Minutes, Seconds': 'Lat/Lon - Grados, minutos, segundos',
        'UTM': 'UTM',
    },
    'temperatureComboBox': {'Fahrenheit': 'Fahrenheit', 'Celsius': 'Celsius'},
}

_COMBO_SETTINGS = [
    ('themeComboBox', 'Theme', ['Light', 'Dark']),
    ('positionFormatComboBox', 'PositionFormat',
     ['Lat/Long - Decimal Degrees', 'Lat/Long - Degrees, Minutes, Seconds', 'UTM']),
    ('temperatureComboBox', 'TemperatureUnit', ['Fahrenheit', 'Celsius']),
]


def _show_spanish(dialog, combo_name):
    combo = getattr(dialog, combo_name)
    for key, label in _SPANISH_LABELS[combo_name].items():
        combo.setItemText(combo.findData(key), label)
    return combo


def _preferences_with(qtbot, **stored):
    parent = _make_parent()
    base_get_setting = parent.settings_service.get_setting.side_effect
    parent.settings_service.get_setting.side_effect = (
        lambda key, default=None: stored[key] if key in stored else base_get_setting(key, default))
    dialog = Preferences(parent)
    qtbot.addWidget(dialog)
    return dialog


@pytest.mark.parametrize('combo_name, setting, keys', _COMBO_SETTINGS)
def test_combo_items_carry_stable_keys(preferences, combo_name, setting, keys):
    combo = getattr(preferences, combo_name)
    assert [combo.itemData(i) for i in range(combo.count())] == keys


@pytest.mark.parametrize('combo_name, setting, keys', _COMBO_SETTINGS)
def test_choice_is_stored_by_key_not_by_label(preferences, combo_name, setting, keys):
    combo = _show_spanish(preferences, combo_name)
    set_setting = preferences.parent.settings_service.set_setting

    for key in keys:
        if combo.currentData() == key:       # selecting the current item emits nothing
            combo.setCurrentIndex(combo.findData(next(k for k in keys if k != key)))
        set_setting.reset_mock()

        combo.setCurrentIndex(combo.findData(key))

        set_setting.assert_called_once_with(setting, key)


def test_choosing_light_under_a_translated_ui_applies_light(preferences):
    combo = _show_spanish(preferences, 'themeComboBox')

    combo.setCurrentIndex(combo.findData('Light'))

    preferences.parent.update_theme.assert_called_with('Light')
    preferences.parent.settings_service.set_setting.assert_any_call('Theme', 'Light')


@pytest.mark.parametrize('setting, stored, key', [
    ('Theme', 'Oscuro', 'Dark'), ('Theme', 'Claro', 'Light'),
    ('Theme', 'Chiaro', 'Light'), ('Theme', 'Donker', 'Dark'),
    ('PositionFormat', 'Lat/Lon - Grados, minutos, segundos', 'Lat/Long - Degrees, Minutes, Seconds'),
    ('PositionFormat', 'Lat/Long - Gradi Decimali', 'Lat/Long - Decimal Degrees'),
    ('PositionFormat', 'Lat/Long - graden, minuten, seconden', 'Lat/Long - Degrees, Minutes, Seconds'),
    ('TemperatureUnit', 'celsius', 'Celsius'),
])
def test_labels_saved_by_a_translated_ui_load_and_migrate(qtbot, setting, stored, key):
    dialog = _preferences_with(qtbot, **{setting: stored})
    combo_name = {name: s for name, s, _ in _COMBO_SETTINGS}
    combo = getattr(dialog, next(name for name, s in combo_name.items() if s == setting))

    assert combo.currentData() == key
    dialog.parent.settings_service.set_setting.assert_any_call(setting, key)


@pytest.mark.parametrize('combo_name, setting, keys', _COMBO_SETTINGS)
def test_stored_keys_load_without_rewriting(qtbot, combo_name, setting, keys):
    for key in keys:
        dialog = _preferences_with(qtbot, **{setting: key})
        assert getattr(dialog, combo_name).currentData() == key
        written = [c.args for c in dialog.parent.settings_service.set_setting.call_args_list]
        assert not [args for args in written if args[0] == setting]


@pytest.mark.parametrize('setting, default, combo_name', [
    ('Theme', 'Dark', 'themeComboBox'),
    ('PositionFormat', 'Lat/Long - Decimal Degrees', 'positionFormatComboBox'),
    ('TemperatureUnit', 'Fahrenheit', 'temperatureComboBox'),
])
def test_unrecognised_values_fall_back_to_the_default(qtbot, setting, default, combo_name):
    dialog = _preferences_with(qtbot, **{setting: 'gibberish'})

    assert getattr(dialog, combo_name).currentData() == default
    dialog.parent.settings_service.set_setting.assert_any_call(setting, default)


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
    """Index and stable key of an item other than the current one."""
    index = (combo.currentIndex() + 1) % combo.count()
    return index, combo.itemData(index)


def test_distance_unit_change_persists_and_pushes_live(preferences, coordinator_viewer):
    """Unit changes were only saved. An open viewer kept the old unit, while
    the AOI ruler - which read the saved value - switched on its own."""
    index, key = _other_item(preferences.distanceComboBox)

    preferences.distanceComboBox.setCurrentIndex(index)

    preferences.parent.settings_service.set_setting.assert_any_call('DistanceUnit', key)
    preferences.parent.viewer.apply_display_preferences.assert_called_once_with(distance_unit=key)
    assert coordinator_viewer.display_calls == [{'distance_unit': key}]


def test_temperature_unit_change_persists_and_pushes_live(preferences, coordinator_viewer):
    index, key = _other_item(preferences.temperatureComboBox)

    preferences.temperatureComboBox.setCurrentIndex(index)

    preferences.parent.settings_service.set_setting.assert_any_call('TemperatureUnit', key)
    preferences.parent.viewer.apply_display_preferences.assert_called_once_with(temperature_unit=key)
    assert coordinator_viewer.display_calls == [{'temperature_unit': key}]


def test_position_format_change_persists_and_pushes_live(preferences, coordinator_viewer):
    index, key = _other_item(preferences.positionFormatComboBox)

    preferences.positionFormatComboBox.setCurrentIndex(index)

    preferences.parent.settings_service.set_setting.assert_any_call('PositionFormat', key)
    preferences.parent.viewer.apply_display_preferences.assert_called_once_with(position_format=key)
    assert coordinator_viewer.display_calls == [{'position_format': key}]


def test_unit_change_without_any_viewer_still_persists(preferences):
    preferences.parent.viewer = None
    index, key = _other_item(preferences.distanceComboBox)

    preferences.distanceComboBox.setCurrentIndex(index)

    preferences.parent.settings_service.set_setting.assert_any_call('DistanceUnit', key)


@pytest.mark.parametrize('combo_name, setting, labels', [
    ('distanceComboBox', 'distance_unit', {'Meters': 'Metros', 'Feet': 'Pies'}),
    ('temperatureComboBox', 'temperature_unit', {'Fahrenheit': 'Fahrenheit', 'Celsius': 'Celsius'}),
    ('positionFormatComboBox', 'position_format', {
        'Lat/Long - Decimal Degrees': 'Lat/Lon - Grados decimales',
        'Lat/Long - Degrees, Minutes, Seconds': 'Lat/Lon - Grados, minutos, segundos',
        'UTM': 'UTM'}),
])
def test_open_viewers_are_sent_the_key_not_the_translated_label(preferences, coordinator_viewer,
                                                                combo_name, setting, labels):
    """The viewer maps what it is sent to a unit; sent "Pies", the old check
    (== 'Feet', else metres) switched every open viewer to metres."""
    combo = getattr(preferences, combo_name)
    for key, label in labels.items():
        combo.setItemText(combo.findData(key), label)
    index, key = _other_item(combo)

    combo.setCurrentIndex(index)

    assert coordinator_viewer.display_calls == [{setting: key}]


# ---------------------------------------------------------------------------
# Forget WALDO choices (#6: "Don't ask again" had no way back)
# ---------------------------------------------------------------------------

def test_forget_waldo_choices_clears_both_stores(qtbot, monkeypatch):
    import json
    from PySide6.QtWidgets import QMessageBox
    from core.services.waldo.WaldoClockDecisions import CLOCK_DECISIONS_SETTING
    from core.services.waldo.WaldoFlightLogDecisions import FLIGHTLOG_DECISIONS_SETTING

    store = {
        CLOCK_DECISIONS_SETTING: json.dumps({'/f|cam0': {'decision': 'declined'}}),
        FLIGHTLOG_DECISIONS_SETTING: json.dumps({'/f': {'decision': 'declined'},
                                                 '/g': {'decision': 'declined'}}),
    }
    parent = _make_parent()
    base_get = parent.settings_service.get_setting.side_effect
    parent.settings_service.get_setting.side_effect = (
        lambda key, default=None: store[key] if key in store else base_get(key, default))
    parent.settings_service.set_setting.side_effect = lambda key, value: store.__setitem__(key, value)

    dialog = Preferences(parent)
    qtbot.addWidget(dialog)
    assert dialog.waldoDecisionsCountLabel.text() == "3 remembered"
    assert dialog.forgetWaldoDecisionsButton.isEnabled()

    monkeypatch.setattr(QMessageBox, 'question', staticmethod(lambda *a, **k: QMessageBox.No))
    dialog.forgetWaldoDecisionsButton.click()
    assert json.loads(store[CLOCK_DECISIONS_SETTING]) != {}      # declined the confirmation

    monkeypatch.setattr(QMessageBox, 'question', staticmethod(lambda *a, **k: QMessageBox.Yes))
    dialog.forgetWaldoDecisionsButton.click()
    assert json.loads(store[CLOCK_DECISIONS_SETTING]) == {}
    assert json.loads(store[FLIGHTLOG_DECISIONS_SETTING]) == {}
    assert dialog.waldoDecisionsCountLabel.text() == "None remembered"
    assert not dialog.forgetWaldoDecisionsButton.isEnabled()


# ---------------------------------------------------------------------------
# "Use terrain elevation" reaches what the viewer actually uses
# ---------------------------------------------------------------------------

def test_terrain_toggle_is_saved_and_pushed_to_the_open_viewer(preferences):
    """The viewer's switch is its use_terrain_elevation flag; the toggle
    used to set ``enabled`` on a terrain service only the dialog held."""
    parent = preferences.parent
    parent.viewer = MagicMock()
    parent.settings_service.set_setting.reset_mock()

    preferences._update_terrain_elevation(False)

    parent.settings_service.set_setting.assert_any_call('UseTerrainElevation', False)
    parent.viewer.apply_terrain_elevation_preference.assert_called_once_with()


def test_terrain_toggle_from_a_window_without_a_viewer(preferences):
    """The streaming window opens Preferences too; it has no image viewer."""
    del preferences.parent.viewer

    preferences._update_terrain_elevation(True)

    preferences.parent.settings_service.set_setting.assert_any_call(
        'UseTerrainElevation', True)


def test_terrain_toggle_leaves_the_shared_terrain_service_alone(preferences, monkeypatch):
    """TerrainService.enabled is not the preference: disabling the shared
    instance would flatten consumers that gate on the flag themselves."""
    shared = MagicMock()
    shared.enabled = True
    monkeypatch.setattr(
        'core.services.image.AOIService._get_terrain_service', lambda: shared)
    preferences.parent.viewer = MagicMock()

    preferences._update_terrain_elevation(False)

    assert shared.enabled is True


def test_terrain_cache_controls_use_the_shared_service(preferences, monkeypatch):
    """Cache size and Clear act on the instance answering the viewer's
    lookups, for the source now selected - not on a private copy."""
    shared = MagicMock()
    shared.get_service_info.return_value = {
        'provider': 'AWS Terrain Tiles', 'cache': {'total_tiles': 3, 'total_size_mb': 1.0}}
    monkeypatch.setattr(
        'core.services.image.AOIService._get_terrain_service', lambda: shared)

    assert preferences._get_terrain_service() is shared
    preferences._update_terrain_cache_display()
    assert preferences.terrainCacheSizeLabel.text() == "3 tiles (1.0 MB)"


def test_terrain_cache_controls_survive_an_unavailable_service(preferences, monkeypatch):
    def broken():
        raise RuntimeError("no terrain stack")
    monkeypatch.setattr(
        'core.services.image.AOIService._get_terrain_service', broken)

    assert preferences._get_terrain_service() is None


# ---------------------------------------------------------------------------
# A new elevation source reaches an open viewer
# ---------------------------------------------------------------------------

def _source_edit(preferences, name):
    """Drive one of the three DEM-source controls the way the operator does."""
    if name == 'provider':
        combo = preferences.terrainProviderComboBox
        combo.setCurrentIndex((combo.currentIndex() + 1) % combo.count())
    elif name == 'manifest':
        preferences.terrain3DEPManifestEdit.setText('/data/3dep/manifest.csv')
        preferences.terrain3DEPManifestEdit.editingFinished.emit()
    else:
        preferences.terrain3DEPTilesEdit.setText('/data/3dep/tiles')
        preferences.terrain3DEPTilesEdit.editingFinished.emit()


@pytest.mark.parametrize('name', ['provider', 'manifest', 'tiles'])
def test_a_source_change_is_pushed_to_the_open_viewer(preferences, name):
    """Wingtra AGL, flight anchors, readouts and the map were computed from
    the old DEM and used to keep it until the results were reopened."""
    preferences.parent.viewer = MagicMock()

    _source_edit(preferences, name)

    preferences.parent.viewer.apply_terrain_source_preference.assert_called_once_with()


@pytest.mark.parametrize('name', ['provider', 'manifest', 'tiles'])
def test_a_source_change_without_a_viewer_is_only_saved(preferences, name):
    del preferences.parent.viewer
    preferences.parent.settings_service.set_setting.reset_mock()

    _source_edit(preferences, name)

    assert preferences.parent.settings_service.set_setting.called


def test_a_registered_download_is_pushed_to_the_open_viewer(preferences, monkeypatch):
    """The tile fetch writes the new 3DEP paths into settings and the fields
    by setText, which fires no editingFinished."""
    fetched = []

    class _Fetch:
        def __init__(self, *args, **kwargs):
            pass

        def run_fetch(self, **kwargs):
            fetched.append(kwargs)

    monkeypatch.setattr(
        'core.controllers.images.viewer.exports.TileFetchController.TileFetchController', _Fetch)
    preferences.parent.viewer = MagicMock()
    preferences.parent.viewer.source_images = None
    preferences.parent.viewer.images = []
    preferences.parent.viewer.xml_path = None

    preferences._open_tile_fetch_dialog()

    assert fetched
    preferences.parent.viewer.apply_terrain_source_preference.assert_called_once_with()


class _TerrainViewer(QWidget):
    """A top-level results viewer with only the terrain live-apply hooks."""

    def __init__(self):
        super().__init__()
        self.calls = []

    def apply_terrain_elevation_preference(self):
        self.calls.append('elevation')

    def apply_terrain_source_preference(self):
        self.calls.append('source')


def test_terrain_changes_reach_a_viewer_the_parent_does_not_hold(preferences, qtbot):
    """The Search Coordinator's batch viewer is no ``parent.viewer``; the
    terrain pushes used to reach only that one."""
    coordinator = _TerrainViewer()
    qtbot.addWidget(coordinator)

    preferences._update_terrain_elevation(False)
    _source_edit(preferences, 'tiles')

    assert coordinator.calls == ['elevation', 'source']


def test_a_viewer_failing_a_terrain_push_does_not_stop_the_others(preferences, qtbot):
    coordinator = _TerrainViewer()
    qtbot.addWidget(coordinator)
    preferences.parent.viewer = MagicMock()
    preferences.parent.viewer.apply_terrain_source_preference.side_effect = RuntimeError('boom')

    _source_edit(preferences, 'manifest')

    assert coordinator.calls == ['source']
