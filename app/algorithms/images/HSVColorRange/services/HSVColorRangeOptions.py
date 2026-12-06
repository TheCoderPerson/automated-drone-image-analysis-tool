"""Reads HSV Color Range options in every format ADIAT has saved them in.

The service, the advanced controller and the wizard controller all need the
same answer to "which colours, with which ranges?", and each used to work it
out separately: the controllers read the oldest format in different units than
the service ran it in, and choked on the strings ``ADIAT_Data.xml`` hands back.
This module is the one reading of those formats (CLAUDE.md 2.5).

Formats, newest first; the first one present wins, as it always has in the
service:

``hsv_configs``
    List of ``{'selected_color': (r, g, b), 'hsv_ranges': {...}}``. Ranges are
    fractions: hue as a fraction of 360 degrees, saturation and value as a
    fraction of full scale.
``hsv_ranges``
    One such ranges dict, with ``selected_color`` beside it.
``hsv_window``
    Absolute bounds: ``h_min``/``h_max`` in degrees, ``s_min``/``s_max`` and
    ``v_min``/``v_max`` in percent.
``selected_color`` with ``hue_threshold``, ``saturation_threshold``,
``value_threshold``
    Symmetric offsets in OpenCV units (hue 0-179, saturation and value 0-255)
    around the selected colour.

Every value may arrive as the string ``XmlService`` stored it, where a falsy
value (``0``, ``None``) was written as ``""``.
"""

from ast import literal_eval

import cv2
import numpy as np

# What the service fell back to when a threshold was missing entirely.
LEGACY_THRESHOLD_DEFAULTS = {'hue_threshold': 10, 'saturation_threshold': 30, 'value_threshold': 30}

RANGE_KEYS = ('h', 's', 'v', 'h_minus', 'h_plus', 's_minus', 's_plus', 'v_minus', 'v_plus')


class HSVOptionsError(ValueError):
    """Raised when stored HSV options cannot be read."""


def _literal(value):
    """A stored value as Python data: strings are parsed, '' means absent."""
    if isinstance(value, str):
        value = value.strip()
        if not value or value == 'None':
            return None
        try:
            return literal_eval(value)
        except (ValueError, SyntaxError) as exc:
            raise HSVOptionsError(f"Unreadable HSV option value {value!r}") from exc
    return value


def _rgb(value):
    """A stored colour as an (r, g, b) tuple of ints, or None."""
    value = _literal(value)
    if value is None:
        return None
    try:
        r, g, b = (int(round(float(c))) for c in list(value)[:3])
    except (TypeError, ValueError) as exc:
        raise HSVOptionsError(f"Unreadable HSV colour {value!r}") from exc
    return (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)))


def rgb_to_hsv_fractions(rgb):
    """An RGB colour's HSV centre as fractions, converted the way OpenCV does.

    OpenCV is what the service used to turn ``selected_color`` into a target,
    so legacy formats reproduce exactly the bounds they ran with.

    Args:
        rgb (tuple): (r, g, b), 0-255.

    Returns:
        tuple[float, float, float]: (h, s, v); h as a fraction of 360 degrees.
    """
    h, s, v = cv2.cvtColor(np.uint8([[rgb]]), cv2.COLOR_RGB2HSV)[0][0]
    return int(h) / 180.0, int(s) / 255.0, int(v) / 255.0


def hsv_fractions_to_rgb(h, s, v):
    """The RGB colour of an HSV centre given as fractions."""
    hsv = np.uint8([[[int(round(max(0.0, h) * 180)) % 180,
                      int(round(min(1.0, max(0.0, s)) * 255)),
                      int(round(min(1.0, max(0.0, v)) * 255))]]])
    r, g, b = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)[0][0]
    return int(r), int(g), int(b)


def _threshold(options, key):
    """A legacy threshold in OpenCV units.

    Missing means the service's own default; '' is what XmlService wrote for
    a stored 0.
    """
    if key not in options or options[key] is None:
        return float(LEGACY_THRESHOLD_DEFAULTS[key])
    value = options[key]
    if isinstance(value, str) and not value.strip():
        return 0.0
    try:
        return float(_literal(value) if isinstance(value, str) else value)
    except (TypeError, ValueError) as exc:
        raise HSVOptionsError(f"Unreadable {key} {value!r}") from exc


def normalize_hsv_ranges(hsv_ranges, selected_color=None):
    """A ranges dict with every key present, as floats, centre hue >= 0.

    A centre missing from the dict is taken from ``selected_color``; QColor's
    "no hue" (-1) for white, grey and black becomes 0.

    Args:
        hsv_ranges (dict | str): Fractional ranges, possibly as a string.
        selected_color (tuple, optional): Fallback for a missing centre.

    Returns:
        dict or None: The nine range keys, or None if there are no ranges.
    """
    hsv_ranges = _literal(hsv_ranges)
    if not hsv_ranges or not isinstance(hsv_ranges, dict):
        return None
    out = {}
    try:
        if not all(k in hsv_ranges and hsv_ranges[k] is not None for k in ('h', 's', 'v')):
            if selected_color is None:
                raise HSVOptionsError("HSV ranges carry no centre colour")
            out['h'], out['s'], out['v'] = rgb_to_hsv_fractions(selected_color)
        else:
            out['h'], out['s'], out['v'] = (float(hsv_ranges[k]) for k in ('h', 's', 'v'))
        for key in RANGE_KEYS[3:]:
            out[key] = max(0.0, float(hsv_ranges.get(key, 0.0) or 0.0))
    except (TypeError, ValueError) as exc:
        raise HSVOptionsError(f"Unreadable HSV ranges {hsv_ranges!r}") from exc
    out['h'] = max(0.0, out['h']) % 1.0
    return out


def _window_config(window, selected_color):
    """An ``hsv_window`` as a centre-and-offsets config plus its exact bounds.

    The bounds are kept as the service computed them (truncating), so an old
    window runs exactly as it did; the centre and offsets serve the settings
    UI and confidence scoring.
    """
    window = _literal(window)
    try:
        h_min, h_max = float(window['h_min']), float(window['h_max'])
        s_min, s_max = float(window['s_min']), float(window['s_max'])
        v_min, v_max = float(window['v_min']), float(window['v_max'])
    except (KeyError, TypeError, ValueError) as exc:
        raise HSVOptionsError(f"Unreadable hsv_window {window!r}") from exc

    span = (h_max - h_min) % 360.0
    centre = (h_min + span / 2.0) % 360.0
    hsv_ranges = {
        'h': centre / 360.0, 'h_minus': span / 720.0, 'h_plus': span / 720.0,
        's': (s_min + s_max) / 200.0, 's_minus': (s_max - s_min) / 200.0, 's_plus': (s_max - s_min) / 200.0,
        'v': (v_min + v_max) / 200.0, 'v_minus': (v_max - v_min) / 200.0, 'v_plus': (v_max - v_min) / 200.0,
    }

    def u8(*values):
        return np.array([int(x) for x in values], dtype=np.uint8)

    # Same arithmetic as the service used (x 255 / 100, not x 2.55: 100 x 2.55
    # is 254.99..., which truncates to 254)
    s_lo, s_hi, v_lo, v_hi = s_min * 255 / 100, s_max * 255 / 100, v_min * 255 / 100, v_max * 255 / 100
    if h_min > h_max:
        bounds = [(u8(h_min / 2, s_lo, v_lo), u8(179, s_hi, v_hi)),
                  (u8(0, s_lo, v_lo), u8(h_max / 2, s_hi, v_hi))]
    else:
        bounds = [(u8(h_min / 2, s_lo, v_lo), u8(h_max / 2, s_hi, v_hi))]

    if selected_color is None:
        selected_color = hsv_fractions_to_rgb(hsv_ranges['h'], hsv_ranges['s'], hsv_ranges['v'])
    return {'selected_color': selected_color, 'hsv_ranges': hsv_ranges, 'bounds': bounds}


def parse_hsv_configs(options):
    """Every colour configured in ``options``, whatever format they were saved in.

    Args:
        options (dict): Algorithm options, as get_options() built them or as
            XmlService read them back (string values).

    Returns:
        list[dict]: One ``{'selected_color': (r, g, b), 'hsv_ranges': {...}}``
            per colour, ranges normalised (see normalize_hsv_ranges). An entry
            read from ``hsv_window`` also carries ``'bounds'``, the exact
            cv2.inRange pairs it ran with. Empty when nothing is configured,
            or when ``hsv_configs`` is present but holds no usable ranges.

    Raises:
        HSVOptionsError: If a value is present but cannot be read.
    """
    if not isinstance(options, dict):
        return []

    hsv_configs = _literal(options.get('hsv_configs'))
    if hsv_configs:
        configs = []
        for entry in hsv_configs:
            entry = _literal(entry)
            if not isinstance(entry, dict):
                continue
            rgb = _rgb(entry.get('selected_color'))
            hsv_ranges = normalize_hsv_ranges(entry.get('hsv_ranges'), rgb)
            if hsv_ranges is None:
                continue
            if rgb is None:
                rgb = hsv_fractions_to_rgb(hsv_ranges['h'], hsv_ranges['s'], hsv_ranges['v'])
            configs.append({'selected_color': rgb, 'hsv_ranges': hsv_ranges})
        return configs

    rgb = _rgb(options.get('selected_color'))

    hsv_ranges = normalize_hsv_ranges(options.get('hsv_ranges'), rgb)
    if hsv_ranges is not None:
        if rgb is None:
            rgb = hsv_fractions_to_rgb(hsv_ranges['h'], hsv_ranges['s'], hsv_ranges['v'])
        return [{'selected_color': rgb, 'hsv_ranges': hsv_ranges}]

    if _literal(options.get('hsv_window')):
        return [_window_config(options['hsv_window'], rgb)]

    if rgb is not None:
        h, s, v = rgb_to_hsv_fractions(rgb)
        h_thr = _threshold(options, 'hue_threshold')
        s_thr = _threshold(options, 'saturation_threshold')
        v_thr = _threshold(options, 'value_threshold')
        return [{'selected_color': rgb, 'hsv_ranges': {
            'h': h, 's': s, 'v': v,
            'h_minus': h_thr / 180.0, 'h_plus': h_thr / 180.0,
            's_minus': s_thr / 255.0, 's_plus': s_thr / 255.0,
            'v_minus': v_thr / 255.0, 'v_plus': v_thr / 255.0,
        }}]

    return []
