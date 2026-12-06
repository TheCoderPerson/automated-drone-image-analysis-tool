"""The one decision both result views share: does this AOI pass the filters?

The AOI list and the gallery used to carry their own copies of the filter loop
and disagreed about the same AOI. These tests pin the shared rules down so a
view cannot drift again without a failing test.
"""

from unittest.mock import MagicMock

import cv2
import numpy as np
import pytest
from PIL import Image

from core.services.HeatmapService import HeatmapService
from core.services.image.AOIFilterService import (
    AOIFilterCriteria, AOIFilterService, color_hue, compile_comment_pattern,
    display_temperature, hue_distance, is_achromatic)
from core.services.image.MaskFilterService import MaskFilterService


def _aoi(number=None, center=(10, 10), area=100, comment=None, duplicate_of=None, temperature=None):
    aoi = {'center': center, 'radius': 5, 'area': area}
    if number is not None:
        aoi['number'] = number
    if comment is not None:
        aoi['user_comment'] = comment
    if duplicate_of is not None:
        aoi['duplicate_of'] = duplicate_of
    if temperature is not None:
        aoi['temperature'] = temperature
    return aoi


def _items(images):
    return [(i, j, aoi) for i, image in enumerate(images) for j, aoi in enumerate(image['areas_of_interest'])]


def _run(service, images, criteria, flagged=(), colors=None, is_thermal=False, unit='C'):
    colors = colors or {}
    return service.filter_items(
        _items(images), images, criteria,
        is_flagged=lambda i, j, aoi: (i, j) in flagged,
        color_of=lambda i, j, aoi: colors.get((i, j)),
        temperature_of=lambda i, j, aoi: aoi.get('temperature'),
        is_thermal=is_thermal, temperature_unit=unit)


def _kept(result):
    return [(i, j) for i, j, _ in result]


@pytest.fixture
def service():
    return AOIFilterService(MaskFilterService(logger=MagicMock()), HeatmapService(), logger=MagicMock())


# ----------------------------------------------------------------------
# Criteria
# ----------------------------------------------------------------------

def test_criteria_round_trip_through_the_dialog_dict():
    filters = {
        'flagged_only': True, 'hide_duplicates': True, 'comment_filter': 'red*car',
        'color_hue': 120, 'color_range': 15, 'color_filter_mode': 'exclude',
        'area_min': 10, 'area_max': None, 'temperature_min': None, 'temperature_max': 40.0,
        'heatmap_mode': 'display', 'heatmap_threshold': 60,
        'mask_filter_path': '/m.png', 'mask_filter_mode': 'exclude',
    }
    assert AOIFilterCriteria.from_filters(filters).to_filters() == filters


def test_criteria_from_an_empty_dict_is_all_off():
    criteria = AOIFilterCriteria.from_filters({})
    assert not criteria.is_active()
    assert criteria.heatmap_threshold == 75


def test_criteria_normalise_unknown_modes_and_blank_patterns():
    criteria = AOIFilterCriteria.from_filters({
        'color_filter_mode': 'bogus', 'mask_filter_mode': None, 'heatmap_mode': 'x',
        'heatmap_threshold': None, 'comment_filter': '   ', 'mask_filter_path': ''})
    assert criteria.color_mode == 'include'
    assert criteria.mask_mode == 'include'
    assert criteria.heatmap_mode == 'off'
    assert criteria.heatmap_threshold == 75
    assert criteria.comment_pattern is None
    assert criteria.mask_path is None


def test_criteria_round_trip_through_controller_attributes():
    controller = type('C', (), {})()
    criteria = AOIFilterCriteria(flagged_only=True, area_max=50.0, mask_path='/m.png')
    criteria.apply_to(controller)
    assert controller.filter_flagged_only is True
    assert controller.filter_area_max == 50.0
    assert AOIFilterCriteria.from_controller(controller) == criteria


def test_a_one_sided_range_is_active():
    assert AOIFilterCriteria(area_min=5).area_active
    assert AOIFilterCriteria(area_max=5).area_active
    assert AOIFilterCriteria(temperature_min=5).temperature_active
    assert AOIFilterCriteria(temperature_max=5).temperature_active
    assert not AOIFilterCriteria().area_active


def test_a_colour_filter_does_not_count_as_active_on_thermal_data():
    criteria = AOIFilterCriteria(color_hue=0, color_range=10)
    assert criteria.active_filters(is_thermal=False) == ['color']
    assert criteria.active_filters(is_thermal=True) == []


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------

@pytest.mark.parametrize('a, b, expected', [(10, 350, 20), (0, 180, 180), (90, 90, 0), (-10, 10, 20)])
def test_hue_distance_wraps_round_the_wheel(a, b, expected):
    assert hue_distance(a, b) == pytest.approx(expected)


def test_grey_white_and_black_are_achromatic():
    assert is_achromatic((128, 128, 128))
    assert is_achromatic((255, 250, 245))
    assert is_achromatic((0, 0, 0))
    assert not is_achromatic((200, 40, 40))
    assert not is_achromatic(None)


def test_an_achromatic_aoi_has_no_hue():
    assert color_hue({'hue_degrees': 0, 'avg_rgb': (200, 200, 200)}) is None
    assert color_hue({'hue_degrees': 0, 'avg_rgb': (220, 30, 30)}) == 0.0


def test_colour_info_from_older_builds_keeps_its_hue():
    # No avg_rgb recorded: the hue is used exactly as it was before.
    assert color_hue({'hue_degrees': 0}) == 0.0
    assert color_hue(None) is None
    assert color_hue({'hue_degrees': None}) is None


@pytest.mark.parametrize('pattern, comment, matches', [
    ('blue', 'blueface', True),
    ('BLUE', 'a blue tarp', True),
    ('red*car', 'red sports car', True),
    ('red*car', 'car red', False),
    ('a*b', 'a123b', True),
    ('crack*', 'crack in rock', True),
    ('*blue*', 'navy blue', True),
    ('a.b', 'axb', False),
])
def test_comment_wildcards_match_any_run_of_characters(pattern, comment, matches):
    assert bool(compile_comment_pattern(pattern).search(comment)) is matches


def test_a_star_only_pattern_has_nothing_to_match():
    assert compile_comment_pattern('*') is None
    assert compile_comment_pattern(None) is None


def test_display_temperature_rounds_like_the_aoi_list():
    assert display_temperature(37.7778, 'F') == 100.0
    assert display_temperature(21.04, 'C') == 21.0


# ----------------------------------------------------------------------
# Filtering
# ----------------------------------------------------------------------

def test_no_criteria_keeps_everything_in_order(service):
    images = [{'areas_of_interest': [_aoi(), _aoi()]}, {'areas_of_interest': [_aoi()]}]
    assert _kept(_run(service, images, AOIFilterCriteria())) == [(0, 0), (0, 1), (1, 0)]


def test_flagged_only_shows_a_duplicate_only_when_its_primary_is_flagged(service):
    images = [
        {'areas_of_interest': [_aoi(number=1), _aoi(number=2)]},
        {'areas_of_interest': [_aoi(number=3, duplicate_of=1), _aoi(number=4, duplicate_of=2)]},
    ]
    result = _run(service, images, AOIFilterCriteria(flagged_only=True), flagged={(0, 0)})
    # AOI 4 repeats the unflagged AOI 2, so it must not appear.
    assert _kept(result) == [(0, 0), (1, 0)]


def test_hide_duplicates_keeps_primaries(service):
    images = [{'areas_of_interest': [_aoi(number=1), _aoi(number=2, duplicate_of=1), _aoi(number=3, duplicate_of=99)]}]
    # A link to a missing number is not a duplicate.
    assert _kept(_run(service, images, AOIFilterCriteria(hide_duplicates=True))) == [(0, 0), (0, 2)]


def test_open_ended_area_bounds(service):
    images = [{'areas_of_interest': [_aoi(area=5), _aoi(area=50), _aoi(area=500)]}]
    assert _kept(_run(service, images, AOIFilterCriteria(area_min=50))) == [(0, 1), (0, 2)]
    assert _kept(_run(service, images, AOIFilterCriteria(area_max=50))) == [(0, 0), (0, 1)]


def test_comment_filter_hides_uncommented_aois(service):
    images = [{'areas_of_interest': [_aoi(comment='red sports car'), _aoi(comment='blue'), _aoi()]}]
    assert _kept(_run(service, images, AOIFilterCriteria(comment_pattern='red*car'))) == [(0, 0)]


def test_temperature_compares_at_display_precision(service):
    # 37.7778 °C shows as 100.0 °F; a 100.0 °F maximum must keep it.
    images = [{'areas_of_interest': [_aoi(temperature=37.7778), _aoi(temperature=38.0)]}]
    criteria = AOIFilterCriteria(temperature_max=(100.0 - 32.0) / 1.8)
    assert _kept(_run(service, images, criteria, unit='F')) == [(0, 0)]


def test_temperature_filter_hides_aois_without_a_temperature(service):
    images = [{'areas_of_interest': [_aoi(temperature=20.0), _aoi()]}]
    assert _kept(_run(service, images, AOIFilterCriteria(temperature_min=10.0))) == [(0, 0)]


def test_colour_include_and_exclude(service):
    images = [{'areas_of_interest': [_aoi(), _aoi(), _aoi()]}]
    colors = {
        (0, 0): {'hue_degrees': 5, 'avg_rgb': (200, 30, 20)},     # red
        (0, 1): {'hue_degrees': 120, 'avg_rgb': (30, 200, 30)},   # green
        (0, 2): {'hue_degrees': 0, 'avg_rgb': (240, 240, 240)},   # white: no hue
    }
    include = AOIFilterCriteria(color_hue=0, color_range=20, color_mode='include')
    exclude = AOIFilterCriteria(color_hue=0, color_range=20, color_mode='exclude')
    assert _kept(_run(service, images, include, colors=colors)) == [(0, 0)]
    assert _kept(_run(service, images, exclude, colors=colors)) == [(0, 1), (0, 2)]


def test_colour_filter_is_not_applied_to_thermal_data(service):
    images = [{'areas_of_interest': [_aoi()]}]
    color_of = MagicMock(return_value={'hue_degrees': 200})
    result = service.filter_items(
        _items(images), images, AOIFilterCriteria(color_hue=0, color_range=10),
        is_flagged=lambda *a: False, color_of=color_of, temperature_of=lambda *a: None, is_thermal=True)
    assert _kept(result) == [(0, 0)]
    color_of.assert_not_called()


# ----------------------------------------------------------------------
# Spatial filters and image dimensions
# ----------------------------------------------------------------------

@pytest.fixture
def mask_file(tmp_path):
    """Left half white (inside), right half black."""
    mask = np.zeros((100, 200), dtype=np.uint8)
    mask[:, :100] = 255
    path = tmp_path / 'mask.png'
    cv2.imwrite(str(path), mask)
    return str(path)


def test_mask_filter_uses_stored_dimensions(service, mask_file):
    images = [{'width': 200, 'height': 100, 'areas_of_interest': [_aoi(center=(10, 50)), _aoi(center=(190, 50))]}]
    assert _kept(_run(service, images, AOIFilterCriteria(mask_path=mask_file))) == [(0, 0)]
    assert _kept(_run(service, images, AOIFilterCriteria(mask_path=mask_file, mask_mode='exclude'))) == [(0, 1)]


def test_mask_filter_reads_dimensions_from_the_file_when_none_are_stored(service, mask_file, tmp_path):
    image_path = tmp_path / 'frame.jpg'
    Image.new('RGB', (400, 200)).save(image_path)
    images = [{'path': str(image_path), 'areas_of_interest': [_aoi(center=(20, 100)), _aoi(center=(380, 100))]}]
    assert _kept(_run(service, images, AOIFilterCriteria(mask_path=mask_file))) == [(0, 0)]


def test_file_dimensions_are_read_once_per_image(service, tmp_path):
    image_path = tmp_path / 'frame.jpg'
    Image.new('RGB', (40, 20)).save(image_path)
    image = {'path': str(image_path)}
    service._read_dimensions = MagicMock(wraps=service._read_dimensions)
    assert service.image_dimensions(image) == (40, 20)
    assert service.image_dimensions(image) == (40, 20)
    assert service._read_dimensions.call_count == 1


def test_an_unreadable_image_has_no_dimensions_and_is_left_unfiltered(service, mask_file, tmp_path):
    images = [{'path': str(tmp_path / 'missing.jpg'), 'areas_of_interest': [_aoi(center=(190, 50))]}]
    assert service.image_dimensions(images[0]) is None
    assert _kept(_run(service, images, AOIFilterCriteria(mask_path=mask_file))) == [(0, 0)]


def test_an_unreadable_mask_is_reported_and_not_applied(service, tmp_path):
    images = [{'width': 200, 'height': 100, 'areas_of_interest': [_aoi(center=(190, 50))]}]
    missing = str(tmp_path / 'no-mask.png')
    assert _kept(_run(service, images, AOIFilterCriteria(mask_path=missing))) == [(0, 0)]
    assert service.mask_problem() is not None


def test_mask_problem_is_none_when_the_mask_is_off_or_readable(service, mask_file):
    assert service.mask_problem() is None
    service.mask_service.set_mask_path(mask_file)
    assert service.mask_problem() is None


def test_heatmap_filter_hides_only_repeated_positions(service):
    # Three images with a detection at the same spot, plus a lone detection elsewhere.
    images = [{'width': 1000, 'height': 1000,
               'areas_of_interest': [_aoi(center=(100, 100))] + ([_aoi(center=(800, 800))] if i == 0 else [])}
              for i in range(3)]
    hidden = _run(service, images, AOIFilterCriteria(heatmap_mode='filter', heatmap_threshold=50))
    shown = _run(service, images, AOIFilterCriteria(heatmap_mode='display', heatmap_threshold=50))
    assert _kept(hidden) == [(0, 1)]
    assert _kept(shown) == [(0, 0), (1, 0), (2, 0)]


def test_heatmap_builds_with_file_dimensions(service, tmp_path):
    image_path = tmp_path / 'frame.jpg'
    Image.new('RGB', (100, 100)).save(image_path)
    images = [{'path': str(image_path), 'areas_of_interest': [_aoi(center=(50, 50))]} for _ in range(2)]
    assert service.ensure_heatmap(images)
    assert _kept(_run(service, images, AOIFilterCriteria(heatmap_mode='display'))) == [(0, 0), (1, 0)]


def test_invalidate_heatmap_forces_a_rebuild(service):
    images = [{'width': 10, 'height': 10, 'areas_of_interest': [_aoi(center=(5, 5))]}]
    assert service.ensure_heatmap(images)
    service.invalidate_heatmap()
    assert not service.heatmap_service.is_valid()
    assert service.ensure_heatmap(images)
