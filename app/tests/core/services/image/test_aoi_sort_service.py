"""Tests for AOISortService.value_sort_key, shared by the AOI list and the gallery."""

import pytest

from core.services.image.AOISortService import value_sort_key

MISSING = [None, float('nan'), 'n/a', '', True, [1]]


def _sorted(values, descending=False):
    return sorted(values, key=lambda v: value_sort_key(v, descending=descending))


def test_numbers_ascending():
    assert _sorted([3, 1.5, 2]) == [1.5, 2, 3]


def test_numbers_descending():
    assert _sorted([3, 1.5, 2], descending=True) == [3, 2, 1.5]


@pytest.mark.parametrize("descending", [False, True])
@pytest.mark.parametrize("missing", MISSING, ids=repr)
def test_missing_values_sort_last_in_both_directions(missing, descending):
    ordered = _sorted([missing, 5, 1], descending=descending)
    assert ordered[:2] == ([5, 1] if descending else [1, 5])
    assert ordered[2] is missing


@pytest.mark.parametrize("descending", [False, True])
def test_nan_does_not_scramble_the_numbers_around_it(descending):
    # A raw NaN key compares false both ways, so sorted() left the numbers
    # on either side of it in input order.
    values = [30.0, float('nan'), 10.0, 20.0]
    ordered = _sorted(values, descending=descending)
    numbers = [v for v in ordered if v == v]
    assert numbers == sorted(numbers, reverse=descending)
    assert ordered[-1] != ordered[-1]  # the NaN, last


def test_numeric_strings_sort_as_numbers():
    assert _sorted(['10', '9', 8.5]) == [8.5, '9', '10']


def test_zero_is_a_value_not_missing():
    assert _sorted([None, 0, -1]) == [-1, 0, None]


def test_sort_is_stable_among_missing_values():
    first, second = {'id': 1}, {'id': 2}
    items = [(None, first), (5, None), (float('nan'), second)]
    ordered = sorted(items, key=lambda item: value_sort_key(item[0]))
    assert [item[1] for item in ordered[1:]] == [first, second]
