"""Tests for the option normalisation shared by the Rectilinear Shape service and controllers."""

import pytest

from algorithms.images.RectilinearShape.services.RectilinearPresets import (
    DEFAULT_OPTIONS,
    PRESET_CUSTOM,
    PRESET_SIZES_CM,
    SENSITIVITY_HIGH,
    SENSITIVITY_LOW,
    SENSITIVITY_MEDIUM,
    SENSITIVITY_TO_CONFIDENCE,
    normalize_options,
    sensitivity_for_confidence,
)

SIZE_KEYS = ('long_side_cm_min', 'long_side_cm_max', 'short_side_cm_min', 'short_side_cm_max')


def _sizes(options):
    return tuple(options[key] for key in SIZE_KEYS)


@pytest.mark.parametrize('preset', list(PRESET_SIZES_CM))
def test_a_preset_without_sizes_takes_the_table(preset):
    options = normalize_options({'target_preset': preset})
    assert options['target_preset'] == preset
    assert _sizes(options) == PRESET_SIZES_CM[preset]


@pytest.mark.parametrize('preset', list(PRESET_SIZES_CM))
def test_a_preset_with_its_own_sizes_keeps_its_name(preset):
    stored = dict(zip(SIZE_KEYS, (str(v) for v in PRESET_SIZES_CM[preset])), target_preset=preset)
    options = normalize_options(stored)
    assert options['target_preset'] == preset
    assert _sizes(options) == PRESET_SIZES_CM[preset]


def test_a_preset_with_other_sizes_becomes_custom_with_the_stored_sizes():
    """Regression: the label said Small tent while the run searched 250-300 x 150-200 cm."""
    stored = {'target_preset': 'tent_small', 'long_side_cm_min': '250', 'long_side_cm_max': '300',
              'short_side_cm_min': '150', 'short_side_cm_max': '200'}
    options = normalize_options(stored)
    assert options['target_preset'] == PRESET_CUSTOM
    assert _sizes(options) == (250.0, 300.0, 150.0, 200.0)


def test_a_partial_set_of_sizes_is_completed_from_the_preset_before_comparing():
    table = PRESET_SIZES_CM['cooler_box']
    same = normalize_options({'target_preset': 'cooler_box', 'long_side_cm_max': table[1]})
    assert same['target_preset'] == 'cooler_box'
    changed = normalize_options({'target_preset': 'cooler_box', 'long_side_cm_max': 120.0})
    assert changed['target_preset'] == PRESET_CUSTOM
    assert _sizes(changed) == (table[0], 120.0, table[2], table[3])


def test_inch_rounding_does_not_turn_a_preset_custom():
    table = PRESET_SIZES_CM['suitcase_any']
    nudged = {key: value + 0.013 for key, value in zip(SIZE_KEYS, table)}
    options = normalize_options(dict(nudged, target_preset='suitcase_any'))
    assert options['target_preset'] == 'suitcase_any'
    assert _sizes(options) == table


def test_custom_sizes_are_left_alone():
    options = normalize_options({'target_preset': 'custom', 'long_side_cm_min': 10.0})
    assert options['target_preset'] == PRESET_CUSTOM
    assert options['long_side_cm_min'] == 10.0


def test_the_service_and_the_panel_agree_on_a_reconciled_dict():
    """Normalising twice changes nothing, so whatever the panel shows is what the service runs."""
    stored = {'target_preset': 'tent_small', 'long_side_cm_max': 300.0}
    once = normalize_options(stored)
    assert normalize_options(once) == once


@pytest.mark.parametrize('stored, expected', [(None, True), (True, True), ('True', True), ('', False), (False, False)])
def test_color_edges_option_is_coerced(stored, expected):
    source = {} if stored is None else {'use_color_edges': stored}
    assert normalize_options(source)['use_color_edges'] is expected


def test_the_default_threshold_is_medium():
    assert DEFAULT_OPTIONS['min_confidence'] == SENSITIVITY_TO_CONFIDENCE[SENSITIVITY_MEDIUM]


def test_the_levels_are_ordered():
    assert (SENSITIVITY_TO_CONFIDENCE[SENSITIVITY_LOW] > SENSITIVITY_TO_CONFIDENCE[SENSITIVITY_MEDIUM]
            > SENSITIVITY_TO_CONFIDENCE[SENSITIVITY_HIGH])


@pytest.mark.parametrize('threshold, sensitivity', [
    (70.0, SENSITIVITY_LOW), (65.0, SENSITIVITY_LOW), (60.0, SENSITIVITY_MEDIUM),
    (50.0, SENSITIVITY_HIGH), (35.0, SENSITIVITY_HIGH),
])
def test_a_stored_threshold_restores_the_nearest_level(threshold, sensitivity):
    assert sensitivity_for_confidence(threshold) == sensitivity
