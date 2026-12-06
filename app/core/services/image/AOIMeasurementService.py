"""Measurements an AOI carries: its representative colour and its temperature.

Analysis stores both on every AOI it detects. AOIs that analysis did not
produce - drawn by the operator, or loaded from results files that predate a
field - lack them, and the viewer's filters then treated those AOIs as having
no colour or temperature even while the AOI list showed one computed live.
These helpers produce the stored form from the same samples the list uses,
so the value shown and the value filtered on are one value.
"""

from typing import Iterable, Optional

import numpy as np

from helpers.AOIPixelHelper import sample_aoi_pixels


def color_info_from_result(color_result: Optional[dict]) -> Optional[dict]:
    """The ``color_info`` dict stored on an AOI, from a representative-colour result.

    Keeps ``avg_rgb`` - the measured average before the hue is boosted to a
    full-saturation marker colour - because it is the only record of whether
    the AOI had a hue at all (a white or grey AOI reports hue 0, which is red).

    Args:
        color_result: Output of ``AOIService.get_aoi_representative_color`` or
            ``AlgorithmService._calculate_aoi_representative_color``.
    """
    if not color_result:
        return None
    info = {
        'rgb': tuple(color_result['rgb']),
        'hex': color_result['hex'],
        'hue_degrees': color_result['hue_degrees'],
    }
    if color_result.get('avg_rgb') is not None:
        info['avg_rgb'] = tuple(int(c) for c in color_result['avg_rgb'])
    return info


def to_celsius(value: float, unit: str) -> float:
    """A temperature in ``unit`` ('C' or 'F') as Celsius."""
    return (value - 32.0) / 1.8 if unit == 'F' else value


def average_temperature(temperature_data, aoi: dict) -> Optional[float]:
    """Mean of the finite temperatures an AOI covers, in the array's own unit.

    Samples the detected pixels when the AOI has them, else its circle - the
    same sampling as the representative colour.
    """
    if temperature_data is None or aoi is None:
        return None
    values = sample_aoi_pixels(np.asarray(temperature_data), aoi)
    if values is None:
        return None
    values = np.asarray(values, dtype=np.float64).ravel()
    values = values[np.isfinite(values)]
    if values.size == 0:
        return None
    return float(values.mean())


def backfill_temperatures(aois: Iterable[dict], temperature_data, data_unit: str) -> int:
    """Give each AOI without a stored temperature one measured from ``temperature_data``.

    Stored in Celsius, like analysis-time temperatures. AOIs that already
    carry one are left alone: the analysis value is authoritative.

    Args:
        aois: The image's AOI dicts.
        temperature_data: The image's temperature array, in ``data_unit``.
        data_unit: 'C' or 'F'.

    Returns:
        How many AOIs received a temperature.
    """
    if temperature_data is None:
        return 0
    filled = 0
    for aoi in aois or []:
        if aoi.get('temperature') is not None:
            continue
        value = average_temperature(temperature_data, aoi)
        if value is None:
            continue
        aoi['temperature'] = to_celsius(value, data_unit)
        filled += 1
    return filled
