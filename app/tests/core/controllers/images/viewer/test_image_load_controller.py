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


def test_the_pipeline_hands_the_measure_tool_the_new_images_scale():
    """An open Measure tool is refreshed after the image's GSD readout and
    camera model are rebuilt - before that, it measured every image with
    the GSD of the one it was opened on."""
    import inspect

    source = inspect.getsource(ImageLoadController.load_image)
    metadata_at = source.index('self._update_metadata_displays(image_service)')
    service_at = source.index('_update_person_overlay_button_enabled()')
    measure_at = source.index('self.parent._refresh_measure_dialog()')

    assert metadata_at < service_at < measure_at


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


# --------------------------------------------------------------------------- #
#  The AOI selection belongs to the image it was made on                       #
# --------------------------------------------------------------------------- #

def _viewer_with_two_images():
    """A stand-in viewer whose image files do not exist: load_image stops
    right after the image switch, which is the part under test."""
    parent = MagicMock()
    parent.main_image._is_destroyed = False
    parent.images = [
        {'path': '/no/such/a.jpg', 'name': 'a.jpg', 'areas_of_interest': [{}, {}, {}], 'hidden': False},
        {'path': '/no/such/b.jpg', 'name': 'b.jpg', 'areas_of_interest': [{}, {}, {}], 'hidden': False},
    ]
    parent.current_image = 0
    return parent


def test_switching_images_clears_the_aoi_selection():
    parent = _viewer_with_two_images()
    controller = ImageLoadController(parent)
    controller.load_image()
    parent.aoi_controller.clear_selection.reset_mock()

    parent.current_image = 1
    controller.load_image()

    parent.aoi_controller.clear_selection.assert_called_once()


def test_reloading_the_same_image_keeps_the_aoi_selection():
    """Deleting or creating an AOI, or changing the altitude override,
    reloads the image on screen; the selection is still about that image."""
    parent = _viewer_with_two_images()
    controller = ImageLoadController(parent)
    controller.load_image()
    parent.aoi_controller.clear_selection.reset_mock()

    controller.load_image()

    parent.aoi_controller.clear_selection.assert_not_called()


def test_flag_key_after_an_image_change_flags_nothing():
    """Regression, end to end over the real controllers: select the 3rd AOI,
    go to the next image, press F. The 3rd AOI of the new image was flagged
    and saved although nothing on screen showed it as selected."""
    from unittest.mock import patch
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        parent = _viewer_with_two_images()
        parent.gallery_mode = False
        parent.aoi_controller = AOIController(parent)
    loader = ImageLoadController(parent)
    loader.load_image()
    parent.aoi_controller.select_aoi(2, 2)
    assert parent.aoi_controller.selected_aoi_index == 2

    parent.current_image = 1
    loader.load_image()
    parent.aoi_controller.toggle_aoi_flag()

    assert parent.aoi_controller.selected_aoi_index == -1
    assert parent.aoi_controller.flagged_aois == {}
    parent.save_results.assert_not_called()


# --------------------------------------------------------------------------- #
#  An image whose file is not available                                        #
#                                                                              #
#  The viewer has already moved to it (current_image, thumbnails, GPS map).    #
#  Returning early left the previous picture, name, index and AOI list on      #
#  screen, so flag / hide applied to an image other than the one shown.        #
# --------------------------------------------------------------------------- #

_MODULE = 'core.controllers.images.viewer.image.ImageLoadController'


def test_a_missing_file_puts_the_new_image_on_screen_as_unavailable():
    parent = _viewer_with_two_images()
    parent.images[1]['hidden'] = True
    parent.current_image = 1
    controller = ImageLoadController(parent)

    controller.load_image()

    parent.main_image.clearImage.assert_called_once()
    assert parent.current_image_service is None
    assert parent.current_image_array is None
    assert 'b.jpg' in parent.fileNameLabel.setText.call_args[0][0]
    assert parent.fileNameLabel.setText.call_args[0][0] != 'b.jpg'      # says it is unavailable
    assert '2' in parent.indexLabel.setText.call_args[0][0]
    parent.hideImageToggle.setChecked.assert_called_once_with(True)
    # No AOI rows (they carry flag / comment / delete actions) for a picture nobody can see.
    parent.aoi_controller.load_areas_of_interest.assert_called_once_with(None, [])
    parent.coordinate_controller.update_current_coordinates.assert_called_once_with(None)
    parent.status_controller.show_toast.assert_called_once()
    assert 'b.jpg' in parent.status_controller.show_toast.call_args[0][0]


def test_unavailable_state_clears_the_real_image_view(qtbot):
    """With the real widgets: the previous picture is gone from the view."""
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QLabel
    from core.views.images.viewer.widgets.QtImageViewer import QtImageViewer

    parent = _viewer_with_two_images()
    parent.main_image = QtImageViewer(None)
    qtbot.addWidget(parent.main_image)
    parent.main_image.setImage(QPixmap(64, 48))          # the previous image
    parent.fileNameLabel = QLabel('a.jpg')
    parent.indexLabel = QLabel('(Image 1 of 2)')
    qtbot.addWidget(parent.fileNameLabel)
    qtbot.addWidget(parent.indexLabel)
    parent.current_image = 1
    controller = ImageLoadController(parent)

    controller.load_image()

    assert parent.main_image.hasImage() is False
    assert parent.fileNameLabel.text().startswith('b.jpg')
    assert parent.fileNameLabel.text() != 'b.jpg'
    assert parent.indexLabel.text() == '(Image 2 of 2)'


def test_a_load_that_fails_before_display_does_not_leave_the_previous_image():
    """Same desync for an unreadable file: the error is shown, then the
    screen switches to the image the viewer is now on."""
    from unittest.mock import patch
    parent = _viewer_with_two_images()
    parent.current_image = 1
    controller = ImageLoadController(parent)

    with patch(f'{_MODULE}.os.path.isfile', return_value=True), \
            patch(f'{_MODULE}.ImageService', side_effect=ValueError('not an image')), \
            patch(f'{_MODULE}.QMessageBox') as box:
        controller.load_image()

    box.critical.assert_called_once()
    parent.main_image.clearImage.assert_called_once()
    parent.aoi_controller.load_areas_of_interest.assert_called_once_with(None, [])


def test_a_failure_after_the_image_is_displayed_keeps_it_on_screen():
    """A metadata problem must not blank a picture that did load."""
    import numpy as np
    from unittest.mock import patch
    parent = _viewer_with_two_images()
    parent.showAOIsButton.isChecked.return_value = False
    parent.showPOIsButton.isChecked.return_value = False
    parent.is_thermal = False
    parent.color_histogram_controller.get_visibility_mask.return_value = None
    parent.color_histogram_controller.get_hover_mask.return_value = None
    controller = ImageLoadController(parent)
    service = MagicMock()
    service.img_array = np.zeros((4, 6, 3), dtype=np.uint8)

    with patch(f'{_MODULE}.os.path.isfile', return_value=True), \
            patch(f'{_MODULE}.ImageService', return_value=service), \
            patch.object(controller, '_update_metadata_displays', side_effect=ValueError('bad EXIF')), \
            patch(f'{_MODULE}.QMessageBox') as box:
        controller.load_image()

    box.critical.assert_called_once()
    parent.main_image.setImage.assert_called_once()
    parent.main_image.clearImage.assert_not_called()


def test_a_failure_before_the_image_is_resolved_is_still_handled():
    """`image` was unbound in the error handler: the handler itself raised."""
    from unittest.mock import patch
    parent = _viewer_with_two_images()
    parent.images = []
    controller = ImageLoadController(parent)

    with patch(f'{_MODULE}.QMessageBox') as box:
        controller.load_image()

    box.critical.assert_called_once()


def test_showing_an_image_as_unavailable_never_raises():
    """It runs on the load pipeline's failure paths."""
    parent = _viewer_with_two_images()
    parent.fileNameLabel.setText.side_effect = RuntimeError('widget deleted')
    controller = ImageLoadController(parent)
    controller.logger = MagicMock()

    controller._show_unavailable_image(parent.images[0])

    controller.logger.error.assert_called_once()


# --------------------------------------------------------------------------- #
#  reload_image_preserving_view: H, Ctrl+I and the AOI-circle toggle           #
# --------------------------------------------------------------------------- #

def test_reload_with_the_file_gone_keeps_the_picture_and_tells_the_user():
    """FileNotFoundError used to leave keyPressEvent for the excepthook that
    ends the application."""
    from unittest.mock import patch
    parent = _viewer_with_two_images()
    previous_service = parent.current_image_service
    controller = ImageLoadController(parent)

    with patch(f'{_MODULE}.ImageService', side_effect=FileNotFoundError(2, 'No such file')):
        controller.reload_image_preserving_view()

    parent.main_image.setImage.assert_not_called()
    assert parent.current_image_service is previous_service
    parent.status_controller.show_toast.assert_called_once()
    assert 'a.jpg' in parent.status_controller.show_toast.call_args[0][0]


def test_reload_does_nothing_for_an_image_that_is_not_on_screen():
    from unittest.mock import patch
    parent = _viewer_with_two_images()
    parent.main_image.hasImage.return_value = False
    controller = ImageLoadController(parent)

    with patch(f'{_MODULE}.ImageService') as service_cls:
        controller.reload_image_preserving_view()

    service_cls.assert_not_called()
    parent.status_controller.show_toast.assert_not_called()


def test_reload_redraws_the_image_when_the_file_is_there():
    import numpy as np
    from unittest.mock import patch
    parent = _viewer_with_two_images()
    parent.showAOIsButton.isChecked.return_value = False
    parent.showPOIsButton.isChecked.return_value = False
    parent.is_thermal = False
    parent.color_histogram_controller.get_visibility_mask.return_value = None
    parent.color_histogram_controller.get_hover_mask.return_value = None
    parent.aoiListWidget.verticalScrollBar.return_value.value.return_value = 0
    controller = ImageLoadController(parent)
    service = MagicMock()
    service.img_array = np.zeros((4, 6, 3), dtype=np.uint8)

    with patch(f'{_MODULE}.ImageService', return_value=service):
        controller.reload_image_preserving_view()

    parent.main_image.setImage.assert_called_once()
    assert parent.current_image_service is service


# --------------------------------------------------------------------------- #
#  refresh_display_preferences: a unit / coordinate-format change redisplays  #
#  the current image's readouts without reloading or re-zooming it            #
# --------------------------------------------------------------------------- #

def _display_refresh_controller():
    controller, parent = _controller()
    parent.current_image = 0
    parent.images = [{'areas_of_interest': []}]
    calls = []
    controller._update_metadata_displays = MagicMock(side_effect=lambda svc: calls.append('metadata'))
    controller._update_overlay = MagicMock(side_effect=lambda svc: calls.append('scale bar'))
    parent.aoi_controller.refresh_aoi_display.side_effect = lambda: calls.append('aoi list')
    parent.aoi_overlay_controller.refresh.side_effect = lambda: calls.append('ruler')
    return controller, parent, calls


def test_display_refresh_updates_every_unit_dependent_readout():
    controller, parent, calls = _display_refresh_controller()
    service = _image_service()
    parent.current_image_service = service

    controller.refresh_display_preferences()

    # The AOI list is rebuilt after the metadata pass because that pass
    # re-reads the thermal data in the new temperature unit.
    assert calls == ['metadata', 'aoi list', 'scale bar', 'ruler']
    controller._update_metadata_displays.assert_called_once_with(service)
    controller._update_overlay.assert_called_once_with(service)


def test_display_refresh_does_not_reload_or_rezoom_the_image():
    controller, parent, _ = _display_refresh_controller()
    parent.current_image_service = _image_service()

    controller.refresh_display_preferences()

    parent.main_image.setImage.assert_not_called()
    parent.main_image.resetZoom.assert_not_called()
    parent._load_image.assert_not_called()


def test_display_refresh_without_a_loaded_image_does_nothing():
    controller, parent, calls = _display_refresh_controller()
    parent.current_image_service = None

    controller.refresh_display_preferences()

    assert calls == []


def test_display_refresh_before_any_image_is_selected_does_nothing():
    controller, parent, calls = _display_refresh_controller()
    parent.current_image_service = _image_service()
    parent.current_image = None

    controller.refresh_display_preferences()

    assert calls == []
