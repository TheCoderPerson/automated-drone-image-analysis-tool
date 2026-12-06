"""Tests for GPSMapDialog overlay-control gating."""

import pytest
from PySide6.QtWidgets import QApplication

from core.views.images.viewer.dialogs.GPSMapDialog import GPSMapDialog


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def dialog(app):
    dlg = GPSMapDialog(None, [], None, offline_only=True)
    yield dlg
    dlg.close()
    dlg.deleteLater()


def _mode_keys(dlg):
    return [dlg.pod_mode_combo.itemData(i) for i in range(dlg.pod_mode_combo.count())]


def test_mode_combo_offers_canopy(dialog):
    assert _mode_keys(dialog) == ["pod", "looks", "canopy"]


def test_canopy_only_enables_toggle_and_hops_selection(dialog):
    model = dialog.pod_mode_combo.model()
    keys = _mode_keys(dialog)

    dialog.set_overlay_availability(False, True)
    assert dialog.pod_toggle_btn.isEnabled()
    assert model.item(keys.index("canopy")).isEnabled()
    assert not model.item(keys.index("pod")).isEnabled()
    assert not model.item(keys.index("looks")).isEnabled()
    # The unavailable default ('pod') hops to the only enabled mode.
    assert dialog.pod_mode_combo.currentData() == "canopy"


def test_pod_only_disables_canopy_and_hops_back(dialog):
    model = dialog.pod_mode_combo.model()
    keys = _mode_keys(dialog)

    dialog.set_overlay_availability(False, True)   # selection lands on canopy
    dialog.set_overlay_availability(True, False)
    assert model.item(keys.index("pod")).isEnabled()
    assert not model.item(keys.index("canopy")).isEnabled()
    assert dialog.pod_mode_combo.currentData() == "pod"


def test_nothing_available_disables_and_unchecks(dialog):
    dialog.set_overlay_availability(True, True)
    dialog.pod_toggle_btn.setChecked(True)
    dialog.set_overlay_availability(False, False)
    assert not dialog.pod_toggle_btn.isEnabled()
    assert not dialog.pod_toggle_btn.isChecked()


def test_set_pod_available_keeps_canopy_state(dialog):
    dialog.set_overlay_availability(False, True)
    dialog.set_pod_available(True)  # legacy entry point must not drop canopy
    model = dialog.pod_mode_combo.model()
    keys = _mode_keys(dialog)
    assert model.item(keys.index("pod")).isEnabled()
    assert model.item(keys.index("canopy")).isEnabled()


# ---------------------------------------------------------------------------
# activate_pod_overlay: post-Calculate-POD control state (regression)
# ---------------------------------------------------------------------------


def test_activate_pod_overlay_checks_button_and_enables_dropdown(dialog, qtbot):
    """After Calculate POD, activating the overlay must leave the button
    checked and the dropdown/slider enabled — not just paint the map.

    Regression: the overlay appeared while the POD Overlay button stayed
    unchecked and the mode dropdown stayed disabled (grayed)."""
    with qtbot.waitSignal(dialog.pod_display_changed, timeout=1000) as blocker:
        dialog.activate_pod_overlay('pod')

    assert dialog.pod_toggle_btn.isChecked() is True
    assert dialog.pod_toggle_btn.isEnabled() is True
    assert dialog.pod_mode_combo.isEnabled() is True
    assert dialog.pod_opacity_slider.isEnabled() is True
    assert dialog.pod_mode_combo.currentData() == "pod"
    # The single emission carries the active mode so the controller paints it.
    enabled, mode_key, _opacity = blocker.args
    assert enabled is True and mode_key == "pod"


def test_activate_pod_overlay_selects_requested_mode(dialog, qtbot):
    with qtbot.waitSignal(dialog.pod_display_changed, timeout=1000) as blocker:
        dialog.activate_pod_overlay('looks')
    assert dialog.pod_mode_combo.currentData() == "looks"
    assert blocker.args[1] == "looks"


def test_activate_pod_overlay_emits_once(dialog, qtbot):
    """Selecting the mode then checking the toggle must paint exactly once
    (no mid-way emit from the combo change)."""
    emissions = []
    dialog.pod_display_changed.connect(lambda *a: emissions.append(a))
    dialog.activate_pod_overlay('looks')
    assert len(emissions) == 1


def test_activate_pod_overlay_when_already_on_repaints(dialog, qtbot):
    """Re-activating an already-on overlay (e.g. a second Calculate POD) still
    emits so the map repaints, even though the toggle doesn't change state."""
    dialog.activate_pod_overlay('pod')
    emissions = []
    dialog.pod_display_changed.connect(lambda *a: emissions.append(a))
    dialog.activate_pod_overlay('looks')
    assert emissions and emissions[-1][1] == "looks"
    assert dialog.pod_toggle_btn.isChecked() is True


# ---------------------------------------------------------------------------
# pod_display_changed(enabled, mode_key, opacity) signal emission (P2)
# ---------------------------------------------------------------------------


def test_pod_toggle_emits_pod_display_changed(dialog, qtbot):
    """Checking the POD button emits pod_display_changed with the current
    combo mode key and slider opacity value."""
    dialog.set_overlay_availability(True, True)  # all modes available, toggle enabled
    # Pick a known, non-default mode + opacity so we can assert they drive the payload.
    dialog.pod_mode_combo.setCurrentIndex(_mode_keys(dialog).index("looks"))
    dialog.pod_opacity_slider.setValue(42)

    with qtbot.waitSignal(dialog.pod_display_changed, timeout=1000) as blocker:
        dialog.pod_toggle_btn.setChecked(True)

    enabled, mode_key, opacity = blocker.args
    assert enabled is True
    assert mode_key == "looks"
    assert opacity == 42


def test_pod_untoggle_emits_disabled(dialog, qtbot):
    """Unchecking the POD button emits with enabled=False."""
    dialog.set_overlay_availability(True, True)
    dialog.pod_toggle_btn.setChecked(True)  # turn on first

    with qtbot.waitSignal(dialog.pod_display_changed, timeout=1000) as blocker:
        dialog.pod_toggle_btn.setChecked(False)

    enabled, _mode_key, _opacity = blocker.args
    assert enabled is False


def test_mode_combo_change_drives_emitted_mode(dialog, qtbot):
    """Changing the combo selection re-emits pod_display_changed with the new
    stable mode key (itemData), not the localized label."""
    dialog.set_overlay_availability(True, True)
    dialog.pod_toggle_btn.setChecked(True)
    keys = _mode_keys(dialog)

    with qtbot.waitSignal(dialog.pod_display_changed, timeout=1000) as blocker:
        dialog.pod_mode_combo.setCurrentIndex(keys.index("canopy"))

    enabled, mode_key, _opacity = blocker.args
    assert enabled is True
    assert mode_key == "canopy"


def test_slider_value_drives_emitted_opacity(dialog, qtbot):
    """The opacity slider value is folded into the payload of the next
    enable/mode emission."""
    dialog.set_overlay_availability(True, True)
    dialog.pod_opacity_slider.setValue(15)

    with qtbot.waitSignal(dialog.pod_display_changed, timeout=1000) as blocker:
        dialog.pod_toggle_btn.setChecked(True)

    _enabled, _mode_key, opacity = blocker.args
    assert opacity == 15


def test_slider_move_does_not_emit_pod_display_changed(dialog):
    """Opacity is pure view state: moving the slider updates the map view
    directly and MUST NOT emit pod_display_changed (avoids recompute churn)."""
    dialog.set_overlay_availability(True, True)
    dialog.pod_toggle_btn.setChecked(True)

    received = []
    dialog.pod_display_changed.connect(lambda *args: received.append(args))
    dialog.pod_opacity_slider.setValue(dialog.pod_opacity_slider.value() + 5)

    assert received == []


def test_toggle_gates_combo_and_slider_enabled_state(dialog):
    """The POD toggle gates the mode combo and opacity slider: they are only
    interactive while the overlay is enabled."""
    dialog.set_overlay_availability(True, True)
    assert not dialog.pod_mode_combo.isEnabled()
    assert not dialog.pod_opacity_slider.isEnabled()

    dialog.pod_toggle_btn.setChecked(True)
    assert dialog.pod_mode_combo.isEnabled()
    assert dialog.pod_opacity_slider.isEnabled()

    dialog.pod_toggle_btn.setChecked(False)
    assert not dialog.pod_mode_combo.isEnabled()
    assert not dialog.pod_opacity_slider.isEnabled()


# ---------------------------------------------------------------------------
# Canopy tile-download button (Offline Only gating + request signal)
# ---------------------------------------------------------------------------


def test_canopy_fetch_button_disabled_in_offline_mode(dialog):
    """The `dialog` fixture is offline_only=True, so downloading is disabled."""
    assert not dialog.canopy_fetch_btn.isEnabled()


def test_canopy_fetch_button_enabled_when_online(app):
    dlg = GPSMapDialog(None, [], None, offline_only=False)
    try:
        assert dlg.canopy_fetch_btn.isEnabled()
    finally:
        dlg.close()
        dlg.deleteLater()


def test_set_offline_mode_toggles_canopy_fetch_button(app):
    """Flipping Offline Only must enable/disable the download button live."""
    dlg = GPSMapDialog(None, [], None, offline_only=False)
    try:
        assert dlg.canopy_fetch_btn.isEnabled()
        dlg.set_offline_mode(True)
        assert not dlg.canopy_fetch_btn.isEnabled()
        dlg.set_offline_mode(False)
        assert dlg.canopy_fetch_btn.isEnabled()
    finally:
        dlg.close()
        dlg.deleteLater()


def test_canopy_fetch_button_emits_request_signal(app, qtbot):
    """Clicking the button emits canopy_download_requested (controller wires it)."""
    dlg = GPSMapDialog(None, [], None, offline_only=False)
    try:
        with qtbot.waitSignal(dlg.canopy_download_requested, timeout=1000):
            dlg.canopy_fetch_btn.click()
    finally:
        dlg.close()
        dlg.deleteLater()


def test_pod_calculate_button_emits_request_signal(app, qtbot):
    """The Calculate POD button lets the user compute coverage without leaving
    the map; clicking emits pod_calculate_requested (controller wires it)."""
    dlg = GPSMapDialog(None, [], None, offline_only=False)
    try:
        assert dlg.pod_calc_btn.isEnabled()
        with qtbot.waitSignal(dlg.pod_calculate_requested, timeout=1000):
            dlg.pod_calc_btn.click()
    finally:
        dlg.close()
        dlg.deleteLater()


def test_pod_calculate_button_enabled_even_offline(dialog):
    """POD computes from local data (images + registered tiles), so the button
    stays enabled in Offline Only mode (the `dialog` fixture is offline)."""
    assert dialog.pod_calc_btn.isEnabled()


# ---------------------------------------------------------------------------
# Layers menu: base selection + overlay toggles, persisted via 'MapLayers'
# ---------------------------------------------------------------------------

import json
from unittest.mock import MagicMock

import core.views.images.viewer.dialogs.GPSMapDialog as dialog_module


class _FakeSettings:
    def __init__(self):
        self.store = {}

    def get_setting(self, name, default=None):
        return self.store.get(name, default)

    def set_setting(self, name, value):
        self.store[name] = value


def _layers_dialog(monkeypatch, saved=None):
    fake = _FakeSettings()
    if saved is not None:
        fake.store['MapLayers'] = saved
    monkeypatch.setattr(dialog_module, 'SettingsService', lambda: fake)
    dlg = GPSMapDialog(None, [], None, offline_only=True)
    dlg._fake_settings = fake
    return dlg


def test_layers_menu_uses_stable_keys(app, monkeypatch):
    dlg = _layers_dialog(monkeypatch)
    assert list(dlg.base_actions) == ['map', 'satellite', 'topo']
    assert list(dlg.overlay_actions) == ['roads', 'mvum', 'trails', 'usfs_trails']
    assert dlg.base_actions['map'].isChecked()
    assert not any(a.isChecked() for a in dlg.overlay_actions.values())
    dlg.close()


def test_selecting_base_layer_switches_source_and_persists(app, monkeypatch):
    dlg = _layers_dialog(monkeypatch)
    dlg.map_view.set_tile_source = MagicMock()

    dlg.base_actions['topo'].trigger()

    dlg.map_view.set_tile_source.assert_called_once_with('topo')
    prefs = json.loads(dlg._fake_settings.store['MapLayers'])
    assert prefs['base'] == 'topo'
    dlg.close()


def test_toggling_overlays_updates_map_and_persists(app, monkeypatch):
    dlg = _layers_dialog(monkeypatch)
    dlg.map_view.set_overlays = MagicMock()

    dlg.overlay_actions['mvum'].setChecked(True)
    dlg.overlay_actions['trails'].setChecked(True)
    dlg.overlay_actions['trails'].setChecked(False)

    assert dlg.map_view.set_overlays.call_args.args[0] == ['mvum']
    prefs = json.loads(dlg._fake_settings.store['MapLayers'])
    assert prefs['overlays'] == ['mvum']
    dlg.close()


def test_saved_layers_restore_on_open(app, monkeypatch):
    saved = json.dumps({'base': 'satellite', 'overlays': ['trails']})
    dlg = _layers_dialog(monkeypatch, saved=saved)

    assert dlg.base_actions['satellite'].isChecked()
    assert dlg.overlay_actions['trails'].isChecked()
    assert dlg.map_view.tile_loader.tile_source == 'satellite'
    assert dlg.map_view.active_overlays == ['trails']
    dlg.close()


def test_junk_layer_prefs_fall_back_to_defaults(app, monkeypatch):
    dlg = _layers_dialog(monkeypatch, saved='{not json')

    assert dlg.base_actions['map'].isChecked()
    assert dlg.map_view.active_overlays == []
    dlg.close()


def test_unknown_saved_names_are_ignored(app, monkeypatch):
    saved = json.dumps({'base': 'mars', 'overlays': ['trails', 'unicorns']})
    dlg = _layers_dialog(monkeypatch, saved=saved)

    assert dlg.base_actions['map'].isChecked()
    assert dlg.map_view.active_overlays == ['trails']
    dlg.close()


# ---------------------------------------------------------------------------
# Opening, re-showing, keyboard
# ---------------------------------------------------------------------------

def _flight(n=30, span_m=600.0):
    import math
    lat0, lon0 = 39.5, -120.2
    rows, per = 5, n // 5
    dlat = span_m / 111320.0
    dlon = span_m / (111320.0 * math.cos(math.radians(lat0)))
    data = []
    for i in range(n):
        r, c = divmod(i, per)
        data.append({
            'index': i, 'name': f'IMG_{i:04d}.JPG',
            'latitude': lat0 + dlat * r / (rows - 1),
            'longitude': lon0 + dlon * c / (per - 1),
            'timestamp': None, 'aoi_count': 1, 'has_flagged': False,
            'hidden': False, 'is_source_only': False, 'bearing': 0.0, 'image_path': None,
        })
    return data


@pytest.fixture
def shown_dialog(app, qtbot, tmp_path):
    dlg = GPSMapDialog(None, _flight(), 0, offline_only=True)
    dlg.map_view.tile_loader.cache_dir = tmp_path
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.waitExposed(dlg)
    return dlg


def _visible_width(view):
    rect = view.mapToScene(view.viewport().rect()).boundingRect()
    return rect.width() / (256 * 2 ** view.current_zoom)      # as a fraction of the world


def test_map_opens_on_tiles_near_their_native_size(shown_dialog):
    """It used to open on tiles 3-5x upscaled, several levels too coarse."""
    assert 0.67 <= shown_dialog.map_view.zoom_scale <= 1.5


def test_map_has_the_keyboard_when_it_opens(shown_dialog, qtbot):
    qtbot.waitUntil(lambda: shown_dialog.focusWidget() is shown_dialog.map_view, timeout=2000)


def test_arrow_keys_reach_a_focused_slider_instead_of_panning(shown_dialog, qtbot):
    """Dialog-wide arrow shortcuts took the keys from whichever control had focus."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    shown_dialog.set_overlay_availability(True, True)
    shown_dialog.pod_toggle_btn.setChecked(True)
    slider = shown_dialog.pod_opacity_slider
    slider.setFocus()
    value = slider.value()
    scroll = shown_dialog.map_view.horizontalScrollBar().value()

    QTest.keyClick(slider, Qt.Key.Key_Right)

    assert slider.value() > value
    assert shown_dialog.map_view.horizontalScrollBar().value() == scroll


def test_update_gps_data_keeps_the_users_zoom(shown_dialog):
    """What a flag toggle sends: the map used to snap back out to the whole flight."""
    view = shown_dialog.map_view
    for _ in range(8):
        view.zoom_in()
    width = _visible_width(view)

    refreshed = [dict(entry) for entry in shown_dialog.gps_data]
    refreshed[3]['has_flagged'] = True
    shown_dialog.update_gps_data(refreshed, 0)

    assert _visible_width(view) == pytest.approx(width, rel=1e-6)
    assert shown_dialog.info_label.text() == "Showing 30 GPS locations"


def test_reshow_by_the_window_system_keeps_the_users_zoom(shown_dialog):
    """Restoring the minimized viewer re-shows the map; that is not a fresh open."""
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QShowEvent
    view = shown_dialog.map_view
    for _ in range(8):
        view.zoom_in()
    width = _visible_width(view)

    class _SpontaneousShow(QShowEvent):
        def spontaneous(self):
            return True

    shown_dialog.showEvent(_SpontaneousShow())
    assert _visible_width(view) == pytest.approx(width, rel=1e-6)

    shown_dialog.hide()
    shown_dialog.show()                         # reopened by the app: framed afresh
    assert _visible_width(view) > width * 2


def test_left_arrow_on_the_map_moves_the_view_west(shown_dialog, qtbot):
    """As a dialog shortcut, Left moved the view east (and Right west)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    view = shown_dialog.map_view
    for _ in range(6):
        view.zoom_in()

    def center_lon():
        center = view.mapToScene(view.viewport().rect().center())
        return view.scene_to_lat_lon(center.x(), center.y())[1]

    before = center_lon()
    QTest.keyClick(view, Qt.Key.Key_Left)
    west = center_lon()
    assert west < before
    QTest.keyClick(view, Qt.Key.Key_Right)
    assert center_lon() == pytest.approx(before, abs=1e-9)


# ---------------------------------------------------------------------------
# Naming: the coverage product is EAC (Estimated Area Coverage)
# ---------------------------------------------------------------------------

def _visible_strings(widget):
    """Every label, tooltip and list entry a user can read in a widget tree."""
    from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel, QWidget
    strings = [widget.windowTitle()]
    for child in widget.findChildren(QWidget):
        strings.append(child.toolTip())
        if isinstance(child, (QAbstractButton, QLabel)):
            strings.append(child.text())
        if isinstance(child, QComboBox):
            strings.extend(child.itemText(i) for i in range(child.count()))
    return [s for s in strings if s]


def test_overlay_controls_are_labelled_eac(dialog):
    assert dialog.pod_toggle_btn.text() == "EAC Overlay"
    assert dialog.pod_calc_btn.text() == "Calculate EAC"
    assert dialog.pod_mode_combo.itemText(0) == "EAC (beta)"
    assert "Estimated Area Coverage (EAC)" in dialog.pod_calc_btn.toolTip()
    # The stored/emitted mode keys are unchanged, so nothing persisted breaks
    assert _mode_keys(dialog) == ["pod", "looks", "canopy"]


def test_no_map_dialog_text_says_pod(dialog):
    offenders = [s for s in _visible_strings(dialog)
                 if "POD" in s or "probability" in s.lower()]
    assert offenders == []


def test_status_timer_dies_with_the_dialog(app):
    """A tile error starts a 10 s auto-hide timer; closing the dialog inside
    that window must not leave the timer to fire into the deleted label."""
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent

    dlg = GPSMapDialog(None, [], None, offline_only=True)
    dlg.on_tile_error("network down")
    timer = dlg.status_timer
    assert timer.isActive()

    dlg.close()
    dlg.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    assert not shiboken6.isValid(timer)


def test_the_maps_footprint_terrain_request_is_relayed(dialog):
    """The view asks; the dialog is what its controller connects to."""
    relayed = []
    dialog.footprint_terrain_wanted.connect(relayed.append)
    plan = object()

    dialog.map_view.footprint_terrain_wanted.emit(plan)

    assert relayed == [plan]


def test_the_dialog_repeats_the_views_unmet_request(dialog):
    relayed = []
    dialog.footprint_terrain_wanted.connect(relayed.append)
    plan = object()
    dialog.map_view._unmet_footprint_plan = plan

    dialog.request_missing_terrain()

    assert relayed == [plan]
