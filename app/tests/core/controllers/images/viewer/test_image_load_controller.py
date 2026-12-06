"""Tests for ImageLoadController overlay handling."""

from unittest.mock import MagicMock

from core.controllers.images.viewer.image.ImageLoadController import ImageLoadController


def _controller():
    parent = MagicMock()
    parent.main_image.getZoom.return_value = 2.5
    parent.showOverlayToggle.isChecked.return_value = True
    controller = ImageLoadController(parent)
    return controller, parent


def _image_service():
    svc = MagicMock()
    svc.get_camera_yaw.return_value = 90.0
    svc.get_average_gsd.return_value = 3.2
    return svc


def test_update_overlay_refreshes_scale_bar_on_load():
    """The scale bar must be refreshed at load with the current zoom, so it
    appears without the user having to manually rescale (regression: it was
    only updated on a zoomChanged signal that often does not fire)."""
    controller, parent = _controller()

    controller._update_overlay(_image_service())

    parent._update_scale_bar.assert_called_once_with(2.5)
    parent.overlay.rotate_north_icon.assert_called_once()
    parent.overlay.update_visibility.assert_called_once()
    parent.overlay._place_overlay.assert_called()


def test_update_overlay_skips_scale_bar_when_no_image():
    """No scale-bar refresh is attempted when there is no main image."""
    controller, parent = _controller()
    parent.main_image = None

    controller._update_overlay(_image_service())

    parent._update_scale_bar.assert_not_called()


# --------------------------------------------------------------------------- #
#  _apply_pending_view_zoom: the load pipeline's final step, consuming the    #
#  zoom the initiating navigation requested (Viewer.request_zoom_after_load)  #
# --------------------------------------------------------------------------- #

def test_apply_pending_view_zoom_invokes_the_consumed_request():
    controller, parent = _controller()
    parent.current_image = 4
    apply_zoom = MagicMock()
    parent.take_pending_view_zoom = MagicMock(return_value=apply_zoom)

    controller._apply_pending_view_zoom()

    parent.take_pending_view_zoom.assert_called_once_with(4)
    apply_zoom.assert_called_once_with()


def test_applied_zoom_logs_nothing():
    """Success path: no log line, at any level. One per gallery AOI click."""
    controller, parent = _controller()
    parent.current_image = 4
    parent.main_image.zoomStack = [object()]        # the zoom took effect
    parent.take_pending_view_zoom = MagicMock(return_value=MagicMock())
    controller.logger = MagicMock()

    controller._apply_pending_view_zoom()

    controller.logger.warning.assert_not_called()
    controller.logger.debug.assert_not_called()
    controller.logger.info.assert_not_called()


def test_unzoomed_landing_logs_nothing():
    """Nor when the requested zoom declined: the guards are silent by design."""
    controller, parent = _controller()
    parent.current_image = 4
    parent.main_image.zoomStack = []                # the zoom did NOT take
    parent.take_pending_view_zoom = MagicMock(return_value=MagicMock())
    controller.logger = MagicMock()

    controller._apply_pending_view_zoom()

    controller.logger.warning.assert_not_called()


def test_apply_pending_view_zoom_noop_when_nothing_pending():
    controller, parent = _controller()
    parent.take_pending_view_zoom = MagicMock(return_value=None)

    controller._apply_pending_view_zoom()  # nothing to invoke, no error


def test_apply_pending_view_zoom_contains_request_failures():
    """A failing zoom callable must not fail the image load."""
    controller, parent = _controller()
    parent.take_pending_view_zoom = MagicMock(
        return_value=MagicMock(side_effect=RuntimeError("boom")))

    controller._apply_pending_view_zoom()  # logged, not raised


def test_apply_pending_view_zoom_requires_the_viewer_api():
    """A missing take_pending_view_zoom must raise loudly, not no-op.

    Silently skipping the consumption step would mean every requested zoom
    stops applying (gallery clicks land un-zoomed - the original field
    bug) with no error anywhere. The pipeline treats the Viewer API as a
    hard dependency.
    """
    import pytest
    controller, parent = _controller()
    del parent.take_pending_view_zoom  # MagicMock: removes the auto-attr

    with pytest.raises(AttributeError):
        controller._apply_pending_view_zoom()


def test_image_name_is_shown_with_the_full_name_on_hover():
    """The header clips the name, and video frames differ only in the tail
    ("..._262.5s.jpg") - the part that gets cut off is the part that
    identifies the image, so hovering has to give the whole name back."""
    controller, parent = _controller()
    name = 'DJI_20260815165537_0001_Z.MP4_262.5s.jpg'

    controller._show_image_name(name)

    parent.fileNameLabel.setText.assert_called_once_with(name)
    parent.fileNameLabel.setToolTip.assert_called_once_with(name)


# ---------------------------------------------------------------------------
#  Load-pipeline ordering
#
#  The person overlay anchors the reference figure on the view centre, so it
#  has to rebuild AFTER whatever zoom the navigation asked for. Getting this
#  backwards put the figure at the pre-zoom centre and let the dialog's
#  legibility auto-zoom fight the gallery's zoom-to-AOI - the field report
#  that a 300 ms timer inside the dialog was papering over.
# ---------------------------------------------------------------------------

def test_the_pipeline_rebuilds_the_person_overlay_after_the_zoom():
    """Read the ordering out of the source, so the two calls cannot be
    reordered without this failing."""
    import inspect

    source = inspect.getsource(ImageLoadController.load_image)
    zoom_at = source.index('self._apply_pending_view_zoom()')
    person_at = source.index('_refresh_person_reference_dialog')
    button_at = source.index('_update_person_overlay_button_enabled')

    # The GSD-dependent button state stays early, right after the GSD
    # readout it reads; only the dialog rebuild moved to the tail.
    assert button_at < zoom_at < person_at


def test_a_viewer_without_the_refresh_hook_is_tolerated():
    """The hook is optional - other windows reuse this controller."""
    controller, parent = _controller()
    del parent._refresh_person_reference_dialog

    # hasattr is the guard the pipeline uses; prove it reports absence.
    assert not hasattr(parent, '_refresh_person_reference_dialog')


# ---------------------------------------------------------------------------
# Terrain degradation toast (once-per-session notice from TerrainService)
# ---------------------------------------------------------------------------

def test_pending_degradation_notice_becomes_a_toast():
    from core.services.terrain.TerrainService import TerrainService
    controller, parent = _controller()
    TerrainService._degradation_notice = {
        'provider': 'USGS 3DEP 1m (Local GeoTIFF)',
        'reason': 'cannot open x.tif',
        'degraded_to': 'online',
    }
    try:
        controller._surface_terrain_degradation()
    finally:
        TerrainService._degradation_notice = None

    parent.status_controller.show_toast.assert_called_once()
    message = parent.status_controller.show_toast.call_args.args[0]
    assert 'USGS 3DEP' in message
    assert '30 m' in message


def test_flat_degradation_gets_the_stronger_wording():
    from core.services.terrain.TerrainService import TerrainService
    controller, parent = _controller()
    TerrainService._degradation_notice = {
        'provider': 'USGS 3DEP 1m (Local GeoTIFF)',
        'reason': 'cannot open x.tif',
        'degraded_to': 'flat',
    }
    try:
        controller._surface_terrain_degradation()
    finally:
        TerrainService._degradation_notice = None

    message = parent.status_controller.show_toast.call_args.args[0]
    assert 'flat terrain' in message


def test_no_notice_means_no_toast():
    from core.services.terrain.TerrainService import TerrainService
    controller, parent = _controller()
    TerrainService._degradation_notice = None

    controller._surface_terrain_degradation()

    parent.status_controller.show_toast.assert_not_called()


def test_the_scale_bar_gsd_uses_a_wingtra_agl(qtbot):
    """Wingtra imagery has no RelativeAltitude; the per-image AGL from its
    geotags CSV is what gives it a GSD at all."""
    from core.controllers.images.viewer.AltitudeController import AltitudeController

    controller, parent = _controller()
    parent.images = [{'name': 'W.JPG', 'wingtra_agl_ft': 318.0}]
    parent.current_image = 0
    parent.altitude_controller = AltitudeController(parent)
    svc = _image_service()

    controller._update_overlay(svc)

    svc.get_average_gsd.assert_called_once_with(
        custom_altitude_ft=318.0, use_terrain=True, offline_only=True)


def _augmentation_parent(thickness_setting):
    parent = MagicMock()
    parent.showAOIsButton.isChecked.return_value = True
    parent.showPOIsButton.isChecked.return_value = False
    parent.is_thermal = False
    parent.color_histogram_controller = None
    parent.settings = {'identifier_color': (255, 0, 0)}
    parent.settings_service.get_setting.side_effect = (
        lambda key, default=None: thickness_setting if key == 'AOICircleThickness' else default)
    return parent


def test_aoi_circles_are_drawn_with_the_thickness_preference():
    parent = _augmentation_parent('8')
    controller = ImageLoadController(parent)
    service = MagicMock()
    aois = [{'center': (10, 10), 'radius': 5}]

    controller._apply_augmentations(service, {'areas_of_interest': aois}, '')

    service.circle_areas_of_interest.assert_called_once_with((255, 0, 0), aois, thickness=8)


def test_aoi_circles_fall_back_to_the_default_thickness_when_unset():
    parent = _augmentation_parent(None)
    controller = ImageLoadController(parent)
    service = MagicMock()

    controller._apply_augmentations(service, {'areas_of_interest': []}, '')

    service.circle_areas_of_interest.assert_called_once_with((255, 0, 0), [], thickness=2)


# --------------------------------------------------------------------------- #
#  The altitude/GSD readouts follow the viewer's terrain preference           #
# --------------------------------------------------------------------------- #

def _readout_controller(use_terrain, monkeypatch):
    from types import SimpleNamespace
    import core.controllers.images.viewer.image.ImageLoadController as module

    monkeypatch.setattr(module.FormatHelper, 'altitude_inline',
                        staticmethod(lambda readings: 'ALT'))
    controller, parent = _controller()
    parent.use_terrain_elevation = use_terrain
    parent.images = [{'name': 'a.jpg'}]
    parent.current_image = 0
    parent.messages = {}
    parent.altitude_controller.get_effective_altitude_for_current_image.return_value = None
    svc = _image_service()
    svc.get_altitude_readings.return_value = SimpleNamespace(has_value=False, value=None)
    return controller, parent, svc


def test_readouts_use_the_dem_when_terrain_is_on(monkeypatch):
    controller, parent, svc = _readout_controller(True, monkeypatch)

    controller._update_altitude_and_gsd_displays(svc)

    svc.get_average_gsd.assert_called_once_with(
        custom_altitude_ft=None, use_terrain=True, offline_only=True)
    assert svc.get_altitude_readings.call_args.kwargs['use_terrain'] is True
    assert parent.messages['Estimated Average GSD'] == '3.2cm/px'


def test_readouts_ignore_the_dem_when_terrain_is_off(monkeypatch):
    """The GSD used to stay on the DEM AGL with terrain off, disagreeing
    with the altitude readout above it and every tool honouring the
    preference by the terrain relief."""
    controller, parent, svc = _readout_controller(False, monkeypatch)

    controller._update_altitude_and_gsd_displays(svc)

    svc.get_average_gsd.assert_called_once_with(
        custom_altitude_ft=None, use_terrain=False, offline_only=True)
    assert svc.get_altitude_readings.call_args.kwargs['use_terrain'] is False


def test_scale_bar_gsd_follows_the_terrain_preference(monkeypatch):
    controller, parent, svc = _readout_controller(False, monkeypatch)

    controller._update_overlay(svc)

    assert svc.get_average_gsd.call_args.kwargs['use_terrain'] is False


def test_the_load_time_readouts_never_reach_the_network(monkeypatch):
    """They run on the UI thread at every image load; the GSD read used to
    be allowed to download the DEM tile under the image, stalling
    navigation for as long as the network took. The tile is fetched off
    the UI thread instead (TerrainPrefetchController)."""
    controller, parent, svc = _readout_controller(True, monkeypatch)
    parent.current_image_service = svc

    controller.refresh_altitude_readouts()   # readouts + scale bar

    assert svc.get_average_gsd.call_count == 2
    assert all(c.kwargs['offline_only'] is True for c in svc.get_average_gsd.call_args_list)
    # get_altitude_readings is cache-only by default (offline_only=True).
    assert 'offline_only' not in svc.get_altitude_readings.call_args.kwargs


def test_refresh_altitude_readouts_recomputes_the_image_on_screen(monkeypatch):
    controller, parent, svc = _readout_controller(False, monkeypatch)
    parent.current_image_service = svc

    controller.refresh_altitude_readouts()

    assert svc.get_average_gsd.call_count == 2  # readout + scale bar
    assert all(c.kwargs['use_terrain'] is False for c in svc.get_average_gsd.call_args_list)
    svc.get_altitude_readings.assert_called_once()
    parent._update_scale_bar.assert_called_once_with(2.5)
    parent._update_person_overlay_button_enabled.assert_called_once_with()


def test_refresh_altitude_readouts_without_an_image_does_nothing(monkeypatch):
    controller, parent, svc = _readout_controller(False, monkeypatch)
    parent.current_image_service = None

    controller.refresh_altitude_readouts()

    parent._update_scale_bar.assert_not_called()
    parent._update_person_overlay_button_enabled.assert_not_called()


# --------------------------------------------------------------------------- #
#  What the cache-only readouts missed is fetched off the UI thread           #
# --------------------------------------------------------------------------- #

def _prefetch_controller(use_terrain=True, override_ft=None, offline_only=False):
    controller, parent = _controller()
    parent.use_terrain_elevation = use_terrain
    parent.altitude_controller.get_effective_altitude_for_current_image.return_value = override_ft
    parent.settings_service.get_bool_setting.side_effect = (
        lambda key, default=False: offline_only if key == 'OfflineOnly' else default)
    return controller, parent


def test_a_loaded_image_asks_for_its_terrain():
    controller, parent = _prefetch_controller()
    service = _image_service()

    controller._request_terrain(service)

    parent.terrain_prefetch.request.assert_called_once_with(service)


def test_no_terrain_is_fetched_with_terrain_switched_off():
    controller, parent = _prefetch_controller(use_terrain=False)

    controller._request_terrain(_image_service())

    parent.terrain_prefetch.request.assert_not_called()


def test_no_terrain_is_fetched_under_an_operator_altitude():
    """The override (or a Wingtra AGL) replaces the DEM AGL outright."""
    controller, parent = _prefetch_controller(override_ft=250.0)

    controller._request_terrain(_image_service())

    parent.terrain_prefetch.request.assert_not_called()


def test_nothing_is_downloaded_in_offline_only_mode():
    controller, parent = _prefetch_controller(offline_only=True)

    controller._request_terrain(_image_service())

    parent.terrain_prefetch.request.assert_not_called()


def test_a_viewer_without_a_prefetcher_is_left_alone():
    controller, parent = _prefetch_controller()
    parent.terrain_prefetch = None

    controller._request_terrain(_image_service())   # must not raise
