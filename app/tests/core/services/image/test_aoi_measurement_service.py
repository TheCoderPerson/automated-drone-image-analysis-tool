"""Measurements stored on AOIs so the filters see the values the AOI list shows."""

import numpy as np
import pytest

from core.services.image.AOIMeasurementService import (
    average_temperature, backfill_temperatures, color_info_from_result, to_celsius)


def test_color_info_keeps_the_measured_average():
    info = color_info_from_result({'rgb': [255, 0, 0], 'hex': '#ff0000', 'hue_degrees': 0,
                                   'avg_rgb': np.array([200, 199, 198])})
    assert info == {'rgb': (255, 0, 0), 'hex': '#ff0000', 'hue_degrees': 0, 'avg_rgb': (200, 199, 198)}
    assert all(isinstance(c, int) for c in info['avg_rgb'])


def test_color_info_without_an_average_omits_it():
    info = color_info_from_result({'rgb': (0, 255, 0), 'hex': '#00ff00', 'hue_degrees': 120})
    assert 'avg_rgb' not in info


def test_no_colour_result_is_no_colour_info():
    assert color_info_from_result(None) is None
    assert color_info_from_result({}) is None


def test_to_celsius():
    assert to_celsius(212.0, 'F') == pytest.approx(100.0)
    assert to_celsius(21.5, 'C') == 21.5


def test_average_temperature_samples_the_detected_pixels():
    data = np.zeros((10, 10), dtype=np.float32)
    data[2, 3] = 30.0
    data[2, 4] = 40.0
    aoi = {'center': (5, 5), 'radius': 4, 'detected_pixels': [(3, 2), (4, 2)]}
    assert average_temperature(data, aoi) == pytest.approx(35.0)


def test_average_temperature_falls_back_to_the_circle_and_ignores_nan():
    data = np.full((10, 10), 20.0)
    data[5, 5] = np.nan
    assert average_temperature(data, {'center': (5, 5), 'radius': 2}) == pytest.approx(20.0)


def test_average_temperature_off_the_image_is_none():
    data = np.full((10, 10), 20.0)
    assert average_temperature(data, {'center': (500, 500), 'radius': 2}) is None
    assert average_temperature(None, {'center': (5, 5), 'radius': 2}) is None
    assert average_temperature(np.full((4, 4), np.nan), {'center': (1, 1), 'radius': 1}) is None


def test_backfill_fills_only_missing_temperatures_in_celsius():
    data = np.full((10, 10), 212.0)  # Fahrenheit array
    stored = {'center': (5, 5), 'radius': 2, 'temperature': 12.0}
    drawn = {'center': (5, 5), 'radius': 2}
    off_image = {'center': (500, 500), 'radius': 2}

    filled = backfill_temperatures([stored, drawn, off_image], data, 'F')

    assert filled == 1
    assert stored['temperature'] == 12.0           # analysis value is authoritative
    assert drawn['temperature'] == pytest.approx(100.0)
    assert 'temperature' not in off_image


def test_backfill_without_data_does_nothing():
    aoi = {'center': (5, 5), 'radius': 2}
    assert backfill_temperatures([aoi], None, 'C') == 0
    assert 'temperature' not in aoi
