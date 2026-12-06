"""Unit tests for AOIOverlayController — selected-AOI overlay lifecycle."""

import pytest
from unittest.mock import patch, MagicMock


@pytest.fixture
def overlay_controller():
    """An AOIOverlayController with the graphics item patched to a mock."""
    with patch(
        "core.controllers.images.viewer.AOIOverlayController.AOISelectionOverlay"
    ):
        from core.controllers.images.viewer.AOIOverlayController import AOIOverlayController
        parent = MagicMock()
        parent.main_image._is_destroyed = False
        parent.current_image_service.get_average_gsd.return_value = 2.5
        parent.altitude_controller.get_effective_altitude_for_current_image.return_value = None
        parent.showAOIsButton.isChecked.return_value = True
        parent.showRulerButton.isChecked.return_value = True
        parent.settings_service.get_setting.return_value = 'Feet'
        # Yield inside the patch context so the lazily-created overlay item
        # (built in _ensure_item during the test) is the mocked class.
        controller = AOIOverlayController(parent)
        yield controller
        # The controller is a QObject and the MagicMock parent records the
        # calls it receives (installEventFilter(self), connect(...)), forming
        # a reference cycle. Break it on teardown so the QObject is freed by
        # refcounting while QApplication is alive -- a late cycle collection
        # during interpreter shutdown would segfault.
        parent.reset_mock()
        controller.parent = None


def _aoi(**extra):
    aoi = {'center': (100, 120), 'radius': 60, 'number': 9}
    aoi.update(extra)
    return aoi


def test_show_for_aoi_configures_and_shows(overlay_controller):
    overlay_controller.show_for_aoi(_aoi())
    item = overlay_controller._overlay_item
    assert item is not None
    item.configure.assert_called_once()
    item.show.assert_called_once()


def test_show_for_aoi_passes_ruler_model_when_gsd_available(overlay_controller):
    overlay_controller.show_for_aoi(_aoi())
    # configure(center, radius, number, ruler_model)
    args = overlay_controller._overlay_item.configure.call_args.args
    assert args[0] == (100, 120)
    assert args[2] == 9
    assert args[3] is not None  # ruler model built from the 2.50 cm/px GSD


def test_ruler_omitted_when_gsd_missing(overlay_controller):
    overlay_controller.parent.current_image_service = None
    overlay_controller.show_for_aoi(_aoi())
    args = overlay_controller._overlay_item.configure.call_args.args
    assert args[3] is None  # no GSD -> no ruler, but the badge still shows


def test_ruler_omitted_when_ruler_toggle_off(overlay_controller):
    """Turning the ruler off drops the ruler but keeps the circle + number badge."""
    overlay_controller.parent.showRulerButton.isChecked.return_value = False
    overlay_controller.show_for_aoi(_aoi())

    item = overlay_controller._overlay_item
    args = item.configure.call_args.args
    assert args[2] == 9       # number badge still configured
    assert args[3] is None    # ruler model omitted
    item.show.assert_called()  # overlay still shown (circles are on)
    item.hide.assert_not_called()


def test_ruler_shown_when_ruler_toggle_on(overlay_controller):
    """With the ruler toggle on and a GSD available, the ruler model is built."""
    overlay_controller.parent.showRulerButton.isChecked.return_value = True
    overlay_controller.show_for_aoi(_aoi())

    args = overlay_controller._overlay_item.configure.call_args.args
    assert args[3] is not None


def test_ruler_visible_defaults_true_when_button_absent(overlay_controller):
    """Missing the button (older layout) defaults to showing the ruler."""
    del overlay_controller.parent.showRulerButton
    assert overlay_controller._ruler_visible() is True


def test_refresh_hides_when_circles_off(overlay_controller):
    overlay_controller.show_for_aoi(_aoi())
    item = overlay_controller._overlay_item
    overlay_controller.parent.showAOIsButton.isChecked.return_value = False

    overlay_controller.refresh()
    item.hide.assert_called()


def test_clear_hides_and_forgets_aoi(overlay_controller):
    overlay_controller.show_for_aoi(_aoi())
    item = overlay_controller._overlay_item

    overlay_controller.clear()
    assert overlay_controller._current_aoi is None
    item.hide.assert_called()


def test_show_for_aoi_ignores_non_dict(overlay_controller):
    overlay_controller.show_for_aoi("not an aoi")
    assert overlay_controller._current_aoi is None


def test_show_for_aoi_resets_ruler_angle(overlay_controller):
    """Selecting an AOI starts its ruler horizontal (rotation is not kept)."""
    overlay_controller.show_for_aoi(_aoi())
    overlay_controller._overlay_item.reset_ruler_angle.assert_called_once()


def test_current_gsd_cm_uses_average_gsd_with_altitude(overlay_controller):
    """The ruler GSD matches the Measure tool: average GSD + corrected altitude."""
    overlay_controller.parent.altitude_controller.get_effective_altitude_for_current_image.return_value = 180.0
    overlay_controller.parent.current_image_service.get_average_gsd.return_value = 2.5

    assert overlay_controller._current_gsd_cm() == 2.5
    # The user-corrected altitude is forwarded, exactly as the Measure tool
    # does. Cache-only: the ruler is drawn on the UI thread during a load.
    overlay_controller.parent.current_image_service.get_average_gsd.assert_called_with(
        custom_altitude_ft=180.0, use_terrain=True, offline_only=True
    )


def test_current_gsd_cm_follows_the_terrain_preference(overlay_controller):
    """With terrain off the ruler is scaled at the reported altitude, like
    the GSD readout and the Measure tool beside it."""
    overlay_controller.parent.use_terrain_elevation = False

    overlay_controller._current_gsd_cm()

    kwargs = overlay_controller.parent.current_image_service.get_average_gsd.call_args.kwargs
    assert kwargs['use_terrain'] is False


def test_current_gsd_cm_none_without_service(overlay_controller):
    overlay_controller.parent.current_image_service = None
    assert overlay_controller._current_gsd_cm() is None


# ---------------------------------------------------------------------------
# The ruler measures the detection without the analysis padding
# ---------------------------------------------------------------------------

def _ruler_radius(overlay_controller, aoi):
    """Radius handed to build_ruler_model for this AOI."""
    with patch(
        "core.controllers.images.viewer.AOIOverlayController.build_ruler_model"
    ) as build:
        overlay_controller.show_for_aoi(aoi)
    return build.call_args.args[0]


def test_ruler_excludes_the_analysis_padding(overlay_controller):
    overlay_controller.parent.settings = {'aoi_radius': 15}
    aoi = _aoi(radius=18, contour=[[100, 120], [106, 120], [106, 126]])

    assert _ruler_radius(overlay_controller, aoi) == pytest.approx(3.0)
    # The circle and number badge still use the stored radius.
    assert overlay_controller._overlay_item.configure.call_args.args[1] == 18


def test_ruler_keeps_the_full_circle_for_a_reviewer_drawn_aoi(overlay_controller):
    overlay_controller.parent.settings = {'aoi_radius': 15}
    aoi = _aoi(radius=40, contour=[[100, 120], [106, 120]], user_created=True)

    assert _ruler_radius(overlay_controller, aoi) == 40.0


def test_ruler_keeps_the_full_circle_without_run_settings(overlay_controller):
    overlay_controller.parent.settings = None
    aoi = _aoi(radius=18, contour=[[100, 120], [106, 120]])

    assert _ruler_radius(overlay_controller, aoi) == 18.0


# ---------------------------------------------------------------------------
# The ruler reads in the same unit as the rest of the viewer
# ---------------------------------------------------------------------------

def test_ruler_uses_the_viewers_distance_unit(overlay_controller):
    """The ruler used to read the stored preference directly, so changing it
    switched the ruler to metres while the scale bar and status bar - which
    use the viewer's unit - stayed in feet."""
    overlay_controller.parent.distance_unit = 'm'
    overlay_controller.parent.settings_service.get_setting.return_value = 'Feet'

    assert overlay_controller._distance_unit() == 'm'


def test_ruler_falls_back_to_the_stored_unit_without_a_viewer_unit(overlay_controller):
    overlay_controller.parent.distance_unit = None
    overlay_controller.parent.settings_service.get_setting.return_value = 'Meters'

    assert overlay_controller._distance_unit() == 'Meters'


def test_ruler_defaults_to_feet_when_nothing_answers(overlay_controller):
    overlay_controller.parent.distance_unit = None
    overlay_controller.parent.settings_service.get_setting.side_effect = RuntimeError("boom")

    assert overlay_controller._distance_unit() == 'Feet'
