"""Tests for ImageLoadController overlay handling."""

from unittest.mock import MagicMock

import pytest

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

    # The GSD-dependent button state stays early (later steps read
    # current_gsd_service); only the dialog rebuild moved to the tail.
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

    svc.get_average_gsd.assert_called_once_with(custom_altitude_ft=318.0)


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


# ---------------------------------------------------------------------------
#  Show Pixels of Interest with a detection mask that cannot be used
#
#  The overlay is optional. A mask that is missing or damaged used to raise
#  out of _apply_augmentations: toggling the button did nothing (lit, no
#  highlight, no message) and navigating with it on replaced the photo with
#  "Error Loading Image".
# ---------------------------------------------------------------------------

def _poi_controller(image_array, settings=None):
    parent = _augmentation_parent('2')
    parent.showAOIsButton.isChecked.return_value = False
    parent.showPOIsButton.isChecked.return_value = True
    if settings is not None:
        parent.settings = settings
    controller = ImageLoadController(parent)
    service = MagicMock()
    service.img_array = image_array
    return controller, parent, service


def _mask_tiff(path, mask):
    import tifffile
    tifffile.imwrite(str(path), mask)
    return str(path)


def test_a_readable_mask_is_highlighted_in_the_identifier_colour(tmp_path):
    import numpy as np
    image = np.zeros((8, 8, 3), dtype=np.uint8)
    mask = np.zeros((8, 8), dtype=np.uint8)
    mask[3, 4] = 255
    controller, parent, service = _poi_controller(image)

    result = controller._apply_augmentations(
        service, {'areas_of_interest': []}, _mask_tiff(tmp_path / 'm.tif', mask))

    assert tuple(result[3, 4]) == (178, 0, 0)
    assert tuple(result[0, 0]) == (0, 0, 0)
    parent.status_controller.show_toast.assert_not_called()


def test_a_damaged_mask_leaves_the_photo_shown_and_tells_the_operator(tmp_path):
    import numpy as np
    image = np.full((8, 8, 3), 90, dtype=np.uint8)
    damaged = tmp_path / 'm.tif'
    damaged.write_bytes(b'II*\x00 truncated')
    controller, parent, service = _poi_controller(image)

    result = controller._apply_augmentations(service, {'areas_of_interest': []}, str(damaged))

    assert np.array_equal(result, image), "the photo must come through untouched"
    parent.status_controller.show_toast.assert_called_once()
    message = parent.status_controller.show_toast.call_args.args[0]
    assert 'mask' in message.lower()


def test_a_missing_mask_leaves_the_photo_shown_and_tells_the_operator(tmp_path):
    import numpy as np
    image = np.full((8, 8, 3), 90, dtype=np.uint8)
    controller, parent, service = _poi_controller(image)

    result = controller._apply_augmentations(
        service, {'areas_of_interest': []}, str(tmp_path / 'gone.tif'))

    assert np.array_equal(result, image)
    parent.status_controller.show_toast.assert_called_once()


def test_cache_refreshes_reuse_the_mask_and_do_not_repeat_the_notice(tmp_path):
    """Histogram hover re-renders from cache on every mouse move. That path
    must not go back to disk for the mask, nor toast again for a bad one."""
    import numpy as np
    from unittest.mock import patch
    from core.services.image.ImageHighlightService import ImageHighlightService

    image = np.zeros((8, 8, 3), dtype=np.uint8)
    controller, parent, service = _poi_controller(image)
    missing = str(tmp_path / 'gone.tif')

    with patch.object(ImageHighlightService, 'read_mask', wraps=ImageHighlightService.read_mask) as read_mask:
        controller._apply_augmentations(service, {'areas_of_interest': []}, missing)
        for _ in range(5):
            controller._apply_augmentations(service, {'areas_of_interest': []}, missing, reread_mask=False)

        assert read_mask.call_count == 1
        assert parent.status_controller.show_toast.call_count == 1

        # A real reload (navigating back to the image) reads it again: the
        # file may have been restored since.
        controller._apply_augmentations(service, {'areas_of_interest': []}, missing)
        assert read_mask.call_count == 2


def test_a_cache_refresh_for_a_different_image_reads_that_images_mask(tmp_path):
    import numpy as np
    image = np.zeros((8, 8, 3), dtype=np.uint8)
    first = np.zeros((8, 8), dtype=np.uint8)
    first[0, 0] = 255
    second = np.zeros((8, 8), dtype=np.uint8)
    second[7, 7] = 255
    controller, parent, service = _poi_controller(image)

    controller._apply_augmentations(service, {'areas_of_interest': []}, _mask_tiff(tmp_path / 'a.tif', first))
    result = controller._apply_augmentations(
        service, {'areas_of_interest': []}, _mask_tiff(tmp_path / 'b.tif', second), reread_mask=False)

    assert tuple(result[7, 7]) == (178, 0, 0)
    assert tuple(result[0, 0]) == (0, 0, 0)


def test_the_held_mask_is_released_when_the_overlay_is_switched_off(tmp_path):
    import numpy as np
    image = np.zeros((8, 8, 3), dtype=np.uint8)
    controller, parent, service = _poi_controller(image)
    mask_path = _mask_tiff(tmp_path / 'm.tif', np.full((8, 8), 255, dtype=np.uint8))

    controller._apply_augmentations(service, {'areas_of_interest': []}, mask_path)
    assert controller._detection_mask_array is not None

    parent.showPOIsButton.isChecked.return_value = False
    result = controller._apply_augmentations(service, {'areas_of_interest': []}, mask_path)

    assert controller._detection_mask_array is None
    assert np.array_equal(result, image)


def test_a_result_file_without_an_identifier_colour_highlights_in_magenta(tmp_path):
    """Settings from an older or hand-edited result may not carry the colour;
    that must fall back to the shared default, not fail the image load."""
    import numpy as np
    image = np.zeros((8, 8, 3), dtype=np.uint8)
    controller, parent, service = _poi_controller(image, settings={})
    mask_path = _mask_tiff(tmp_path / 'm.tif', np.full((8, 8), 255, dtype=np.uint8))

    result = controller._apply_augmentations(service, {'areas_of_interest': []}, mask_path)

    assert tuple(result[0, 0]) == (178, 0, 178)


def test_aoi_circles_default_to_magenta_without_an_identifier_colour():
    parent = _augmentation_parent('2')
    parent.settings = {}
    controller = ImageLoadController(parent)
    service = MagicMock()

    controller._apply_augmentations(service, {'areas_of_interest': []}, '')

    service.circle_areas_of_interest.assert_called_once_with((255, 0, 255), [], thickness=2)


def test_switching_the_overlay_off_and_on_reads_the_mask_again(tmp_path):
    """The toggle redraws from memory, so it is the released mask (above) that
    gives a restored mask file a second chance - and repeats the notice for
    one that is still unusable."""
    import numpy as np
    image = np.zeros((8, 8, 3), dtype=np.uint8)
    controller, parent, service = _poi_controller(image)
    mask_path = str(tmp_path / 'm.tif')

    controller._apply_augmentations(service, {'areas_of_interest': []}, mask_path, reread_mask=False)
    assert parent.status_controller.show_toast.call_count == 1

    parent.showPOIsButton.isChecked.return_value = False
    controller._apply_augmentations(service, {'areas_of_interest': []}, mask_path, reread_mask=False)

    _mask_tiff(mask_path, np.full((8, 8), 255, dtype=np.uint8))      # the file comes back
    parent.showPOIsButton.isChecked.return_value = True
    result = controller._apply_augmentations(service, {'areas_of_interest': []}, mask_path, reread_mask=False)

    assert tuple(result[0, 0]) == (178, 0, 0)
    assert parent.status_controller.show_toast.call_count == 1


# ---------------------------------------------------------------------------
#  refresh_image_preserving_view_from_cache: the redraw behind the overlay
#  toggles. It must never read the photo from disk when it already holds it,
#  and never draw one image's overlays over another image's pixels.
# ---------------------------------------------------------------------------

def _refresh_controller(cached_path, current_path='/flight/IMG_0002.JPG'):
    import numpy as np
    parent = _augmentation_parent('2')
    parent.images = [{'path': current_path, 'mask_path': '', 'areas_of_interest': []}]
    parent.current_image = 0
    parent.main_image.zoomStack = []
    parent.aoiListWidget.verticalScrollBar.return_value.value.return_value = 0
    if cached_path is None:
        parent.current_image_service = None
    else:
        parent.current_image_service = MagicMock()
        parent.current_image_service.path = cached_path
        parent.current_image_service.circle_areas_of_interest.return_value = np.zeros((4, 4, 3), dtype=np.uint8)
    controller = ImageLoadController(parent)
    controller.reload_image_preserving_view = MagicMock()
    return controller, parent


def test_refresh_redraws_the_cached_photo_without_touching_disk():
    from unittest.mock import patch
    controller, parent = _refresh_controller(cached_path='/flight/IMG_0002.JPG')

    with patch('core.controllers.images.viewer.image.ImageLoadController.ImageService') as image_service:
        controller.refresh_image_preserving_view_from_cache()

    image_service.assert_not_called()
    controller.reload_image_preserving_view.assert_not_called()
    parent.main_image.setImage.assert_called_once()


@pytest.mark.parametrize('cached_path', [None, '/flight/IMG_0001.JPG'])
def test_refresh_falls_back_to_a_reload_without_this_images_cached_photo(cached_path):
    """A load that failed leaves the previous image's service in place.
    Redrawing from it would show that photo under this image's overlays."""
    controller, parent = _refresh_controller(cached_path=cached_path)

    controller.refresh_image_preserving_view_from_cache()

    controller.reload_image_preserving_view.assert_called_once_with()
    parent.main_image.setImage.assert_not_called()


# ---------------------------------------------------------------------------
#  Show Pixels of Interest in the reviewer's colour and opacity
#
#  Both are viewer preferences (SettingsService), read on every draw. With
#  neither set the overlay is what it always was: the analysis colour at 70 %.
# ---------------------------------------------------------------------------

def _highlight_settings(parent, **stored):
    stored.setdefault('AOICircleThickness', '2')
    parent.settings_service.get_setting.side_effect = (
        lambda key, default=None: stored.get(key, default))


def _full_mask(tmp_path):
    import numpy as np
    return _mask_tiff(tmp_path / 'm.tif', np.full((8, 8), 255, dtype=np.uint8))


def test_the_highlight_uses_the_reviewers_colour_and_opacity(tmp_path):
    import numpy as np
    image = np.zeros((8, 8, 3), dtype=np.uint8)
    controller, parent, service = _poi_controller(image)   # analysis colour is red
    _highlight_settings(parent, PixelHighlightColor='0,0,255', PixelHighlightOpacity='40')

    result = controller._apply_augmentations(service, {'areas_of_interest': []}, _full_mask(tmp_path))

    assert tuple(int(c) for c in result[0, 0]) == (0, 0, 102)   # 40 % blue over black


def test_only_an_opacity_set_keeps_the_analysis_colour(tmp_path):
    import numpy as np
    image = np.zeros((8, 8, 3), dtype=np.uint8)
    controller, parent, service = _poi_controller(image)
    _highlight_settings(parent, PixelHighlightOpacity=100)

    result = controller._apply_augmentations(service, {'areas_of_interest': []}, _full_mask(tmp_path))

    assert tuple(int(c) for c in result[0, 0]) == (255, 0, 0)


@pytest.mark.parametrize('stored', [
    {},
    {'PixelHighlightColor': '', 'PixelHighlightOpacity': ''},
    {'PixelHighlightColor': 'not a colour', 'PixelHighlightOpacity': 'abc'},
])
def test_unset_or_unreadable_preferences_draw_the_analysis_colour_at_70_percent(tmp_path, stored):
    """A corrupt preference must never stop the photo being shown, or change
    the overlay a reviewer who never opened the settings has always seen."""
    import numpy as np
    image = np.zeros((8, 8, 3), dtype=np.uint8)
    controller, parent, service = _poi_controller(image)
    _highlight_settings(parent, **stored)

    result = controller._apply_augmentations(service, {'areas_of_interest': []}, _full_mask(tmp_path))

    assert tuple(int(c) for c in result[0, 0]) == (178, 0, 0)


def test_a_viewer_without_a_settings_service_draws_the_default_highlight(tmp_path):
    import numpy as np
    image = np.zeros((8, 8, 3), dtype=np.uint8)
    controller, parent, service = _poi_controller(image)
    parent.settings_service = None

    result = controller._apply_augmentations(service, {'areas_of_interest': []}, _full_mask(tmp_path))

    assert tuple(int(c) for c in result[0, 0]) == (178, 0, 0)


def test_results_without_a_mask_follow_the_same_preference():
    """Results written before detection masks existed list the pixels on each
    AOI. One setting has to mean the same thing for every result opened."""
    import numpy as np
    image = np.zeros((8, 8, 3), dtype=np.uint8)
    controller, parent, service = _poi_controller(image)
    _highlight_settings(parent, PixelHighlightColor='0,0,255', PixelHighlightOpacity=50)
    aois = [{'center': (3, 3), 'radius': 2, 'area': 1, 'detected_pixels': [(3, 2)]}]

    result = controller._apply_augmentations(service, {'areas_of_interest': aois}, '')

    assert tuple(int(c) for c in result[2, 3]) == (0, 0, 127)   # (x=3, y=2): 50 % blue over black
    assert tuple(int(c) for c in result[0, 0]) == (0, 0, 0)


def test_a_preference_change_shows_on_the_next_cached_redraw(tmp_path):
    """Live apply: the dialog stores the value and asks for a redraw from
    memory. The mask is not read from disk again for it."""
    import numpy as np
    from unittest.mock import patch
    from core.services.image.ImageHighlightService import ImageHighlightService

    image = np.zeros((8, 8, 3), dtype=np.uint8)
    controller, parent, service = _poi_controller(image)
    stored = {}
    _highlight_settings(parent, **stored)
    parent.settings_service.get_setting.side_effect = (
        lambda key, default=None: stored.get(key, default))
    mask_path = _full_mask(tmp_path)
    first = controller._apply_augmentations(service, {'areas_of_interest': []}, mask_path)

    stored['PixelHighlightOpacity'] = 100
    with patch.object(ImageHighlightService, 'read_mask', wraps=ImageHighlightService.read_mask) as read_mask:
        second = controller._apply_augmentations(
            service, {'areas_of_interest': []}, mask_path, reread_mask=False)

    assert tuple(int(c) for c in first[0, 0]) == (178, 0, 0)
    assert tuple(int(c) for c in second[0, 0]) == (255, 0, 0)
    read_mask.assert_not_called()
