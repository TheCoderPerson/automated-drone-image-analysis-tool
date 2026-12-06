"""Viewer.apply_terrain_elevation_preference: the live-apply hook the
Preferences dialog pushes when "Use terrain elevation" is toggled.

The viewer's terrain switch is ``use_terrain_elevation``, consulted by every
viewer tool as it computes. It used to be read only when the viewer opened,
and Preferences toggled ``enabled`` on a terrain service of its own instead,
so the change reached nothing on screen. These tests drive the hook against
a stub, as test_viewer_aoi_circle_thickness does for its sibling hook.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

from core.controllers.images.viewer.Viewer import Viewer


def _stub(stored, current=True, visible=True, image_service=True, dialog=None):
    service = MagicMock() if image_service else None
    settings = MagicMock()
    settings.get_bool_setting.side_effect = (
        lambda key, default=False: stored if key == 'UseTerrainElevation' else default)
    return SimpleNamespace(
        settings_service=settings,
        use_terrain_elevation=current,
        isVisible=MagicMock(return_value=visible),
        current_image_service=service,
        image_load_controller=MagicMock(),
        person_reference_dialog=dialog,
        _current_person_reference_inputs=lambda: (service, 'a.jpg'),
        _person_reference_agl_override=lambda: 45.0,
    )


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
