"""Viewer.apply_display_preferences: the live-apply hook the Preferences
dialog calls when the coordinate format or a unit changes.

The viewer copies these preferences when it opens, so an open viewer used to
keep the old ones until it was closed and reopened.
"""

from unittest.mock import MagicMock

import pytest

from core.controllers.images.viewer.Viewer import Viewer


def _stub(visible=True):
    stub = MagicMock()
    stub.isVisible.return_value = visible
    stub.current_image = 0
    stub.position_format = 'Lat/Long - Decimal Degrees'
    stub.temperature_unit = 'F'
    stub.distance_unit = 'ft'
    stub.measure_dialog = None
    # The real unit readers, so the stub converts the way the viewer does.
    stub._viewer_distance_unit = Viewer._viewer_distance_unit
    stub._viewer_temperature_unit = Viewer._viewer_temperature_unit
    return stub


def test_distance_unit_change_is_adopted_and_redisplayed():
    stub = _stub()

    assert Viewer.apply_display_preferences(stub, distance_unit='Meters') is True

    assert stub.distance_unit == 'm'
    stub._apply_distance_unit_to_measure_dialog.assert_called_once_with()
    stub.image_load_controller.refresh_display_preferences.assert_called_once_with()


def test_temperature_unit_change_is_adopted_and_redisplayed():
    stub = _stub()

    assert Viewer.apply_display_preferences(stub, temperature_unit='Celsius') is True

    assert stub.temperature_unit == 'C'
    stub.image_load_controller.refresh_display_preferences.assert_called_once_with()


def test_position_format_change_is_adopted_and_redisplayed():
    stub = _stub()

    assert Viewer.apply_display_preferences(stub, position_format='UTM') is True

    assert stub.position_format == 'UTM'
    stub.image_load_controller.refresh_display_preferences.assert_called_once_with()


@pytest.mark.parametrize('stored, unit', [('Pies', 'ft'), ('Piedi', 'ft'), ('Voet', 'ft'), ('Metros', 'm')])
def test_a_translated_distance_label_reads_as_its_unit(stored, unit):
    """Preferences now pushes keys, but a label an older build stored must not
    turn feet into metres (the old check was == 'Feet', else metres)."""
    stub = _stub()
    stub.distance_unit = 'm' if unit == 'ft' else 'ft'

    assert Viewer.apply_display_preferences(stub, distance_unit=stored) is True

    assert stub.distance_unit == unit


def test_a_translated_position_format_label_reads_as_its_key():
    stub = _stub()

    assert Viewer.apply_display_preferences(stub, position_format='Lat/Lon - Grados, minutos, segundos') is True

    assert stub.position_format == 'Lat/Long - Degrees, Minutes, Seconds'


def test_an_unknown_position_format_is_ignored():
    stub = _stub()

    assert Viewer.apply_display_preferences(stub, position_format='MGRS') is False

    assert stub.position_format == 'Lat/Long - Decimal Degrees'
    stub.image_load_controller.refresh_display_preferences.assert_not_called()


def test_only_the_named_preference_changes():
    stub = _stub()

    Viewer.apply_display_preferences(stub, distance_unit='Meters')

    assert stub.position_format == 'Lat/Long - Decimal Degrees'
    assert stub.temperature_unit == 'F'


def test_an_unchanged_value_does_not_redraw():
    """Preferences fires its change handlers while it loads the stored values
    into its combo boxes; that must not redraw the viewer."""
    stub = _stub()

    result = Viewer.apply_display_preferences(
        stub, position_format='Lat/Long - Decimal Degrees', temperature_unit='Fahrenheit', distance_unit='Feet')

    assert result is False
    stub.image_load_controller.refresh_display_preferences.assert_not_called()
    stub._apply_distance_unit_to_measure_dialog.assert_not_called()


def test_a_hidden_viewer_takes_the_value_without_redrawing():
    """MainWindow keeps a closed viewer hidden: it should hold the new unit
    but there is nothing on screen to redraw."""
    stub = _stub(visible=False)

    assert Viewer.apply_display_preferences(stub, distance_unit='Meters') is True

    assert stub.distance_unit == 'm'
    stub.image_load_controller.refresh_display_preferences.assert_not_called()


def test_no_redraw_before_an_image_is_loaded():
    stub = _stub()
    stub.current_image = None

    assert Viewer.apply_display_preferences(stub, distance_unit='Meters') is True

    stub.image_load_controller.refresh_display_preferences.assert_not_called()


# ---------------------------------------------------------------------------
# An open Measure dialog keeps a unit of its own
# ---------------------------------------------------------------------------

def test_open_measure_dialog_follows_the_distance_unit():
    stub = _stub()
    stub.distance_unit = 'm'
    stub.measure_dialog = MagicMock()

    Viewer._apply_distance_unit_to_measure_dialog(stub)

    stub.measure_dialog.set_distance_unit.assert_called_once_with('m')


def test_no_measure_dialog_is_fine():
    stub = _stub()

    Viewer._apply_distance_unit_to_measure_dialog(stub)  # must not raise


def test_measure_dialog_failure_is_logged_not_raised():
    stub = _stub()
    stub.measure_dialog = MagicMock()
    stub.measure_dialog.set_distance_unit.side_effect = RuntimeError("boom")

    Viewer._apply_distance_unit_to_measure_dialog(stub)

    stub.logger.error.assert_called_once()
