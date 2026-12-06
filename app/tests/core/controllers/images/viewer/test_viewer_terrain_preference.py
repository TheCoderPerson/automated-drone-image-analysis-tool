"""The live-apply hooks the Preferences dialog pushes to an open viewer
for its terrain settings.

* ``apply_terrain_elevation_preference``: "Use terrain elevation" toggled.
  The viewer's terrain switch is ``use_terrain_elevation``, consulted by
  every viewer tool as it computes. It used to be read only when the viewer
  opened, and Preferences toggled ``enabled`` on a terrain service of its
  own instead, so the change reached nothing on screen.
* ``apply_terrain_source_preference``: the elevation source changed. The
  shared terrain service rebuilds for it, but what the viewer had already
  derived from the old DEM - flight anchors, Wingtra AGL, the open image's
  cached projection, an open GPS map's footprints - stayed until reload.

These tests drive the hooks against a stub, as
test_viewer_aoi_circle_thickness does for its sibling hook.
"""

from types import MethodType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.controllers.images.viewer.Viewer import Viewer

SOURCE = {'TerrainProviderId': 'terrarium',
          'Terrain3DEPManifestPath': '', 'Terrain3DEPTilesDir': ''}


def _stub(stored, current=True, visible=True, image_service=True, dialog=None,
          source=None, recorded_source=None):
    service = MagicMock() if image_service else None
    source = dict(SOURCE if source is None else source)
    settings = MagicMock()
    settings.get_bool_setting.side_effect = (
        lambda key, default=False: stored if key == 'UseTerrainElevation' else default)
    settings.get_setting.side_effect = lambda key, default=None: source.get(key, default)
    stub = SimpleNamespace(
        settings_service=settings,
        use_terrain_elevation=current,
        isVisible=MagicMock(return_value=visible),
        current_image_service=service,
        image_load_controller=MagicMock(),
        gps_map_controller=MagicMock(),
        wingtra_controller=MagicMock(),
        images=[{'path': 'a.jpg'}],
        person_reference_dialog=dialog,
        measure_dialog=None,
        _build_measure_context=MagicMock(return_value='context'),
        _current_person_reference_inputs=lambda: (service, 'a.jpg'),
        _person_reference_agl_override=lambda: 45.0,
        source=source,
    )
    for name in ('_refresh_terrain_dependents', '_read_terrain_source',
                 '_refresh_measure_dialog'):
        setattr(stub, name, MethodType(getattr(Viewer, name), stub))
    stub._terrain_source = (stub._read_terrain_source() if recorded_source is None
                            else recorded_source)
    return stub


def _open_dialog(visible=True):
    dialog = MagicMock()
    dialog.isVisible.return_value = visible
    return dialog


def test_turning_terrain_off_reaches_the_open_viewer():
    stub = _stub(stored=False, current=True)

    Viewer.apply_terrain_elevation_preference(stub)

    assert stub.use_terrain_elevation is False
    stub.image_load_controller.refresh_altitude_readouts.assert_called_once_with()


def test_turning_terrain_on_reaches_the_open_viewer():
    stub = _stub(stored=True, current=False)

    Viewer.apply_terrain_elevation_preference(stub)

    assert stub.use_terrain_elevation is True
    stub.image_load_controller.refresh_altitude_readouts.assert_called_once_with()


def test_an_unchanged_preference_recomputes_nothing():
    stub = _stub(stored=True, current=True)

    Viewer.apply_terrain_elevation_preference(stub)

    stub.image_load_controller.refresh_altitude_readouts.assert_not_called()


def test_a_closed_viewer_takes_the_flag_only():
    """Closing only hides the viewer (MainWindow keeps it)."""
    stub = _stub(stored=False, current=True, visible=False)

    Viewer.apply_terrain_elevation_preference(stub)

    assert stub.use_terrain_elevation is False
    stub.image_load_controller.refresh_altitude_readouts.assert_not_called()


def test_a_viewer_without_an_image_takes_the_flag_only():
    stub = _stub(stored=False, current=True, image_service=False)

    Viewer.apply_terrain_elevation_preference(stub)

    assert stub.use_terrain_elevation is False
    stub.image_load_controller.refresh_altitude_readouts.assert_not_called()


def test_the_open_person_reference_is_rebuilt_in_place():
    dialog = _open_dialog()
    stub = _stub(stored=False, current=True, dialog=dialog)

    Viewer.apply_terrain_elevation_preference(stub)

    dialog.apply_terrain_preference.assert_called_once_with(
        stub.current_image_service, agl_override_m=45.0)
    # Not update_for_image: that re-anchors the person and drops a trace.
    dialog.update_for_image.assert_not_called()


def test_a_hidden_person_reference_is_left_alone():
    dialog = _open_dialog(visible=False)
    stub = _stub(stored=False, current=True, dialog=dialog)

    Viewer.apply_terrain_elevation_preference(stub)

    dialog.apply_terrain_preference.assert_not_called()


def test_the_preference_redraws_an_open_gps_map():
    """The map's footprint is projected through the terrain like everything
    else; it used to keep the old setting's until the image changed."""
    stub = _stub(stored=False, current=True)

    Viewer.apply_terrain_elevation_preference(stub)

    stub.gps_map_controller.refresh_terrain_projection.assert_called_once_with(
        source_changed=False)


def test_a_map_is_redrawn_even_with_no_image_loaded():
    stub = _stub(stored=False, current=True, image_service=False)

    Viewer.apply_terrain_elevation_preference(stub)

    stub.gps_map_controller.refresh_terrain_projection.assert_called_once()


# ---------------------------------------------------------------------------
# The elevation source
# ---------------------------------------------------------------------------

@pytest.fixture
def mission(monkeypatch):
    """Record set_mission_images calls (it is the registry's reset)."""
    calls = []
    monkeypatch.setattr(
        'core.services.image.AltitudeAnchorService.set_mission_images',
        lambda images, custom_altitude_ft=None: calls.append(images))
    return calls


@pytest.mark.parametrize('key, value', [
    ('TerrainProviderId', 'usgs_3dep_local'),
    ('Terrain3DEPManifestPath', '/data/3dep/manifest.csv'),
    ('Terrain3DEPTilesDir', '/data/3dep/tiles'),
])
def test_a_new_source_recomputes_what_came_from_the_old_dem(mission, key, value):
    stub = _stub(stored=True, current=True)
    stub.source[key] = value

    Viewer.apply_terrain_source_preference(stub)

    assert mission == [stub.images]           # flight anchors re-resolve
    stub.wingtra_controller.recompute_agl.assert_called_once_with()
    stub.current_image_service.invalidate_terrain_results.assert_called_once_with()
    stub.image_load_controller.refresh_altitude_readouts.assert_called_once_with()
    stub.gps_map_controller.refresh_terrain_projection.assert_called_once_with(
        source_changed=True)
    assert stub._terrain_source == stub._read_terrain_source()


def test_the_cached_projection_is_dropped_before_the_readouts_recompute(mission):
    order = []
    stub = _stub(stored=True, current=True)
    stub.current_image_service.invalidate_terrain_results.side_effect = (
        lambda: order.append('invalidate'))
    stub.image_load_controller.refresh_altitude_readouts.side_effect = (
        lambda: order.append('readouts'))
    stub.wingtra_controller.recompute_agl.side_effect = lambda: order.append('wingtra')
    stub.source['TerrainProviderId'] = 'usgs_3dep_local'

    Viewer.apply_terrain_source_preference(stub)

    # The Wingtra recompute's download is started first; the readouts are
    # refreshed again when it lands (on_wingtra_agl_recomputed).
    assert order == ['wingtra', 'invalidate', 'readouts']


def test_an_unchanged_source_recomputes_nothing(mission):
    """editingFinished fires on focus loss whether or not the text changed."""
    stub = _stub(stored=True, current=True)

    Viewer.apply_terrain_source_preference(stub)

    assert mission == []
    stub.wingtra_controller.recompute_agl.assert_not_called()
    stub.image_load_controller.refresh_altitude_readouts.assert_not_called()
    stub.gps_map_controller.refresh_terrain_projection.assert_not_called()


def test_a_closed_viewer_records_the_source_only(mission):
    stub = _stub(stored=True, current=True, visible=False)
    stub.source['TerrainProviderId'] = 'usgs_3dep_local'

    Viewer.apply_terrain_source_preference(stub)

    assert stub._terrain_source == stub._read_terrain_source()
    assert mission == []
    stub.wingtra_controller.recompute_agl.assert_not_called()


def test_the_person_reference_follows_a_new_source(mission):
    dialog = _open_dialog()
    stub = _stub(stored=True, current=True, dialog=dialog)
    stub.source['Terrain3DEPTilesDir'] = '/data/3dep/tiles'

    Viewer.apply_terrain_source_preference(stub)

    dialog.apply_terrain_preference.assert_called_once_with(
        stub.current_image_service, agl_override_m=45.0)


# ---------------------------------------------------------------------------
# Elevation data arriving after the readouts read the cache
# ---------------------------------------------------------------------------
#
# The load-time readouts read the DEM cache-only on the UI thread; the data
# they missed is downloaded off it, and its arrival is the event the viewer
# recomputes on (TerrainPrefetchController per image, TerrainAcquisition-
# Controller per area).

def _arrival_stub(visible=True, image_service=True):
    stub = _stub(stored=True, current=True, visible=visible, image_service=image_service)
    stub.aoi_overlay_controller = MagicMock()
    if image_service:
        stub.current_image_service.path = 'a.jpg'
    stub.on_terrain_data_arrived = MethodType(Viewer.on_terrain_data_arrived, stub)
    return stub


def test_data_for_the_open_image_recomputes_what_read_the_cache():
    stub = _arrival_stub()

    Viewer.on_terrain_data_arrived(stub, 'a.jpg')

    stub.current_image_service.invalidate_terrain_results.assert_called_once_with()
    stub.image_load_controller.refresh_altitude_readouts.assert_called_once_with()
    stub.aoi_overlay_controller.refresh.assert_called_once_with()
    stub.gps_map_controller.refresh_terrain_projection.assert_called_once_with(
        source_changed=False)


def test_the_cached_misses_are_dropped_before_the_readouts_recompute():
    order = []
    stub = _arrival_stub()
    stub.current_image_service.invalidate_terrain_results.side_effect = (
        lambda: order.append('invalidate'))
    stub.image_load_controller.refresh_altitude_readouts.side_effect = (
        lambda: order.append('readouts'))

    Viewer.on_terrain_data_arrived(stub, 'a.jpg')

    assert order == ['invalidate', 'readouts']


def test_data_for_an_image_already_left_behind_is_ignored():
    """Navigation outran the download: the image on screen is not the one
    the data was fetched for, and its own request is queued."""
    stub = _arrival_stub()

    Viewer.on_terrain_data_arrived(stub, 'previous.jpg')

    stub.current_image_service.invalidate_terrain_results.assert_not_called()
    stub.image_load_controller.refresh_altitude_readouts.assert_not_called()
    stub.gps_map_controller.refresh_terrain_projection.assert_not_called()


def test_an_area_download_refreshes_whatever_image_is_open():
    stub = _arrival_stub()

    Viewer.on_terrain_data_arrived(stub)

    stub.current_image_service.invalidate_terrain_results.assert_called_once_with()
    stub.image_load_controller.refresh_altitude_readouts.assert_called_once_with()


@pytest.mark.parametrize('visible, image_service', [(False, True), (True, False)])
def test_arrival_with_nothing_on_screen_does_nothing(visible, image_service):
    stub = _arrival_stub(visible=visible, image_service=image_service)

    Viewer.on_terrain_data_arrived(stub, 'a.jpg')

    stub.image_load_controller.refresh_altitude_readouts.assert_not_called()
    stub.gps_map_controller.refresh_terrain_projection.assert_not_called()


def test_the_person_reference_follows_arriving_data():
    dialog = _open_dialog()
    stub = _arrival_stub()
    stub.person_reference_dialog = dialog

    Viewer.on_terrain_data_arrived(stub, 'a.jpg')

    dialog.apply_terrain_preference.assert_called_once_with(
        stub.current_image_service, agl_override_m=45.0)


def test_an_area_download_re_resolves_the_flight_anchors_first(mission):
    """Anchors resolved cache-only before the area landed stay unresolved
    for cache-only callers until the mission is re-registered."""
    order = []
    stub = _arrival_stub()
    stub.image_load_controller.refresh_altitude_readouts.side_effect = (
        lambda: order.append(('readouts', len(mission))))

    Viewer._on_terrain_acquired(stub)

    assert mission == [stub.images]
    assert order == [('readouts', 1)]


def test_an_area_download_for_a_closed_viewer_does_nothing(mission):
    stub = _arrival_stub(visible=False)

    Viewer._on_terrain_acquired(stub)

    assert mission == []
    stub.image_load_controller.refresh_altitude_readouts.assert_not_called()


def test_the_terrain_preference_redraws_the_aoi_ruler():
    """The ruler's GSD reads the terrain too."""
    stub = _stub(stored=False, current=True)
    stub.aoi_overlay_controller = MagicMock()

    Viewer.apply_terrain_elevation_preference(stub)

    stub.aoi_overlay_controller.refresh.assert_called_once_with()


def test_an_open_measure_tool_is_given_the_new_scale():
    """Its context carries the terrain switch and the GSD just recomputed;
    it used to keep measuring at the old setting until the image changed."""
    order = []
    stub = _stub(stored=False, current=True)
    stub.measure_dialog = _open_dialog()
    stub.image_load_controller.refresh_altitude_readouts.side_effect = (
        lambda: order.append('readouts'))
    stub.measure_dialog.set_context.side_effect = lambda context: order.append(context)

    Viewer.apply_terrain_elevation_preference(stub)

    assert order == ['readouts', 'context']


def test_a_hidden_measure_tool_is_left_alone():
    stub = _stub(stored=False, current=True)
    stub.measure_dialog = _open_dialog(visible=False)

    Viewer.apply_terrain_elevation_preference(stub)

    stub.measure_dialog.set_context.assert_not_called()


# ---------------------------------------------------------------------------
# The Wingtra AGL recompute landing (its download ran off the UI thread)
# ---------------------------------------------------------------------------

def test_new_wingtra_agl_redraws_what_depends_on_it(mission):
    stub = _stub(stored=True, current=True)

    Viewer.on_wingtra_agl_recomputed(stub)

    # An image that gained or lost its AGL changes which frames may anchor.
    assert mission == [stub.images]
    stub.current_image_service.invalidate_terrain_results.assert_called_once_with()
    stub.image_load_controller.refresh_altitude_readouts.assert_called_once_with()
    stub.gps_map_controller.refresh_terrain_projection.assert_called_once_with(
        source_changed=False)


def test_new_wingtra_agl_for_a_closed_viewer_redraws_nothing(mission):
    stub = _stub(stored=True, current=True, visible=False)

    Viewer.on_wingtra_agl_recomputed(stub)

    assert mission == []
    stub.image_load_controller.refresh_altitude_readouts.assert_not_called()


def test_new_wingtra_agl_with_no_image_open_still_redraws_the_map(mission):
    stub = _stub(stored=True, current=True, image_service=False)

    Viewer.on_wingtra_agl_recomputed(stub)

    stub.gps_map_controller.refresh_terrain_projection.assert_called_once_with(
        source_changed=False)
    stub.image_load_controller.refresh_altitude_readouts.assert_not_called()


def test_closing_waits_for_the_background_terrain_work():
    """Qt aborts the process if a running thread is destroyed with the window."""
    from unittest.mock import patch

    stub = MagicMock()
    stub._threads = []
    stub.results_save_controller.confirm_close.return_value = True

    with patch("core.controllers.images.TerrainAcquisitionController.TerrainAcquisitionController"):
        Viewer.closeEvent(stub, MagicMock())

    stub.terrain_prefetch.stop.assert_called_once_with()
    stub.wingtra_controller.stop.assert_called_once_with()
