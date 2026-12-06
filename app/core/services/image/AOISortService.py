"""
AOISortService - Sort keys shared by the AOI list and the AOI gallery.

Both views order the same AOIs by the same criteria. Keeping the keys here
means an AOI with a missing or unusable value lands in the same place in
each view, whichever direction the sort runs.
"""

import math


def value_sort_key(value, descending=False):
    """
    Sort key ordering numbers ascending or descending, with missing values last.

    ``None``, NaN and non-numeric values always sort after every number, in
    either direction. A NaN compared directly is neither smaller nor larger
    than anything, so a single one left in the keys scrambles the order of
    the numbers around it instead of just its own position.

    Use it with a plain sort, not ``reverse=True``: reversing would move the
    missing values to the front.

    Args:
        value: The AOI's value for the sort criterion (confidence,
            temperature, ...), or ``None`` when the AOI has none.
        descending (bool): Largest numbers first.

    Returns:
        tuple: ``(0, number)`` for usable values, ``(1, 0.0)`` otherwise.
    """
    if isinstance(value, bool):
        return (1, 0.0)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return (1, 0.0)
    if math.isnan(number):
        return (1, 0.0)
    return (0, -number if descending else number)
