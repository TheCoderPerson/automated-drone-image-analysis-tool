"""Deciding which AOIs pass the viewer's filters.

The results viewer shows the same AOIs two ways - the single-image AOI list
and the all-images gallery - and both answer the same question: does this AOI
pass the operator's filters? Each view used to carry its own copy of the
filter loop, and the copies drifted (the colour filter treated thermal
imagery differently in each, so the list and the gallery disagreed about the
same AOI). This module is the one copy (CLAUDE.md 2.1): the views supply the
few facts only they hold - flag state, cached colour, cached temperature -
and the decision is made here.

The filter state itself is still carried by the two controllers as
``filter_*`` attributes (tests and other controllers read them by name);
:class:`AOIFilterCriteria` converts between those attributes, the dict the
filter dialog returns, and the values the filter loop needs.
"""

import re
from dataclasses import dataclass, fields
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from core.services import AOIDuplicateService
from core.services.LoggerService import LoggerService

# (image_idx, aoi_idx, aoi_dict)
AOIItem = Tuple[int, int, dict]

# Colour samples whose channels differ by less than this (0-255 scale) are
# grey, white or black: their hue is an artefact of rounding noise (a grey
# AOI reports hue 0, which is red). They match no target hue.
ACHROMATIC_MAX_CHROMA = 15

COLOR_MODES = ('include', 'exclude')
MASK_MODES = ('include', 'exclude')
HEATMAP_MODES = ('off', 'filter', 'display')

# Criteria field -> key in the dict AOIFilterDialog.get_filters() returns.
# The dict keys are the established names; only the field names are new.
_DIALOG_KEYS = {
    'flagged_only': 'flagged_only',
    'hide_duplicates': 'hide_duplicates',
    'comment_pattern': 'comment_filter',
    'color_hue': 'color_hue',
    'color_range': 'color_range',
    'color_mode': 'color_filter_mode',
    'area_min': 'area_min',
    'area_max': 'area_max',
    'temperature_min': 'temperature_min',
    'temperature_max': 'temperature_max',
    'heatmap_mode': 'heatmap_mode',
    'heatmap_threshold': 'heatmap_threshold',
    'mask_path': 'mask_filter_path',
    'mask_mode': 'mask_filter_mode',
}


@dataclass
class AOIFilterCriteria:
    """The operator's filter settings, independent of which view applies them.

    Temperatures are Celsius (the stored unit); ``heatmap_threshold`` is a
    percentage of the peak detection density (see ``HeatmapService``).
    """

    flagged_only: bool = False
    hide_duplicates: bool = False
    comment_pattern: Optional[str] = None
    color_hue: Optional[float] = None
    color_range: Optional[float] = None
    color_mode: str = 'include'
    area_min: Optional[float] = None
    area_max: Optional[float] = None
    temperature_min: Optional[float] = None
    temperature_max: Optional[float] = None
    heatmap_mode: str = 'off'
    heatmap_threshold: float = 75
    mask_path: Optional[str] = None
    mask_mode: str = 'include'

    @classmethod
    def from_filters(cls, filters: Optional[dict]) -> 'AOIFilterCriteria':
        """Build from the filter dialog's dict; absent keys take their defaults."""
        filters = filters or {}
        defaults = cls()
        values = {}
        for field in fields(cls):
            values[field.name] = filters.get(_DIALOG_KEYS[field.name], getattr(defaults, field.name))
        criteria = cls(**values)
        criteria._normalize()
        return criteria

    def to_filters(self) -> dict:
        """The filter dialog's dict form of these settings."""
        return {_DIALOG_KEYS[field.name]: getattr(self, field.name) for field in fields(self)}

    @classmethod
    def from_controller(cls, controller) -> 'AOIFilterCriteria':
        """Read a controller's ``filter_<field>`` attributes."""
        defaults = cls()
        values = {field.name: getattr(controller, 'filter_' + field.name, getattr(defaults, field.name))
                  for field in fields(cls)}
        criteria = cls(**values)
        criteria._normalize()
        return criteria

    def apply_to(self, controller) -> None:
        """Write these settings onto a controller's ``filter_<field>`` attributes."""
        for field in fields(self):
            setattr(controller, 'filter_' + field.name, getattr(self, field.name))

    def _normalize(self) -> None:
        """Fall back to defaults for out-of-vocabulary modes and blank patterns."""
        if self.color_mode not in COLOR_MODES:
            self.color_mode = 'include'
        if self.mask_mode not in MASK_MODES:
            self.mask_mode = 'include'
        if self.heatmap_mode not in HEATMAP_MODES:
            self.heatmap_mode = 'off'
        if self.heatmap_threshold is None:
            self.heatmap_threshold = 75
        if isinstance(self.comment_pattern, str) and not self.comment_pattern.strip():
            self.comment_pattern = None
        if self.mask_path == '':
            self.mask_path = None

    # ------------------------------------------------------------------
    # Which filters are on
    # ------------------------------------------------------------------

    @property
    def color_active(self) -> bool:
        return self.color_hue is not None and self.color_range is not None

    @property
    def area_active(self) -> bool:
        return self.area_min is not None or self.area_max is not None

    @property
    def temperature_active(self) -> bool:
        return self.temperature_min is not None or self.temperature_max is not None

    def active_filters(self, is_thermal: bool = False) -> List[str]:
        """Stable ids of the filters that can change what is shown.

        A colour filter on thermal imagery is not counted: there is no
        detection colour to compare, so it is not applied (see
        ``AOIFilterService.filter_items``).
        """
        active = []
        if self.flagged_only:
            active.append('flagged')
        if self.hide_duplicates:
            active.append('duplicates')
        if self.comment_pattern:
            active.append('comment')
        if self.color_active and not is_thermal:
            active.append('color')
        if self.area_active:
            active.append('area')
        if self.temperature_active:
            active.append('temperature')
        if self.heatmap_mode != 'off':
            active.append('heatmap')
        if self.mask_path:
            active.append('mask')
        return active

    def is_active(self, is_thermal: bool = False) -> bool:
        return bool(self.active_filters(is_thermal))


def hue_distance(hue1: float, hue2: float) -> float:
    """Shortest distance between two hues on the colour wheel (0-180)."""
    direct = abs(float(hue1) - float(hue2)) % 360.0
    return min(direct, 360.0 - direct)


def is_achromatic(avg_rgb) -> bool:
    """True when an average colour is grey, white or black (hue meaningless)."""
    try:
        r, g, b = (int(c) for c in avg_rgb[:3])
    except (TypeError, ValueError):
        return False
    return max(r, g, b) - min(r, g, b) < ACHROMATIC_MAX_CHROMA


def color_hue(color_info: Optional[dict]) -> Optional[float]:
    """The hue a colour filter or colour sort should compare, or None.

    None when there is no colour, and when the AOI's measured average colour
    is achromatic - a white tarp or grey rock has no hue, and the 0 degrees
    its rounding produces must not match red. Colour info from builds that
    did not record the average colour carries no ``avg_rgb``; its hue is
    used as before.
    """
    if not color_info:
        return None
    hue = color_info.get('hue_degrees')
    if hue is None:
        return None
    avg_rgb = color_info.get('avg_rgb')
    if avg_rgb is not None and is_achromatic(avg_rgb):
        return None
    try:
        return float(hue)
    except (TypeError, ValueError):
        return None


def compile_comment_pattern(pattern: Optional[str]):
    """Compile an operator comment pattern into a case-insensitive search.

    The pattern matches anywhere in the comment ("blue" matches "blueface"),
    and ``*`` stands for any run of characters ("red*car" matches "red
    sports car"). Every other character is literal. Earlier builds stripped
    the ``*`` instead, which made "a*b" match "cab" but not "a123b";
    patterns such as "*blue*" and "crack*" mean the same under both.

    Returns:
        A compiled regex, or None when the pattern has nothing to match
        (empty, or only ``*``) - which accepts every non-empty comment.
    """
    if pattern is None:
        return None
    pieces = [re.escape(piece) for piece in pattern.strip().lower().split('*')]
    if not any(pieces):
        return None
    return re.compile('.*'.join(pieces), re.IGNORECASE | re.DOTALL)


def display_temperature(celsius: float, unit: str) -> float:
    """A Celsius value as the viewer prints it: in ``unit``, to one decimal."""
    value = celsius * 1.8 + 32.0 if unit == 'F' else celsius
    return float(f"{value:.1f}")


class AOIFilterService:
    """Applies :class:`AOIFilterCriteria` to AOIs from any view.

    Holds the two spatial helpers (mask and heatmap) so both views share one
    loaded mask and one density grid, plus a cache of image dimensions read
    from files for datasets whose results file never recorded them.
    """

    def __init__(self, mask_service, heatmap_service, logger=None):
        """
        Args:
            mask_service: ``MaskFilterService`` shared by both views.
            heatmap_service: ``HeatmapService`` shared by both views.
            logger: Optional LoggerService.
        """
        self.logger = logger or LoggerService()
        self.mask_service = mask_service
        self.heatmap_service = heatmap_service
        # {image path: (width, height) or None} for images without stored dimensions
        self._file_dimensions: Dict[str, Optional[Tuple[int, int]]] = {}

    # ------------------------------------------------------------------
    # Image dimensions
    # ------------------------------------------------------------------

    def image_dimensions(self, image: Optional[dict]) -> Optional[Tuple[int, int]]:
        """An image's (width, height): stored, else read once from the file header.

        Results files from older builds have no width/height, and the viewer
        only offers to backfill them. Without dimensions an AOI's position
        cannot be related to a mask or to the density grid, so the mask
        filter silently did nothing for those images. The header read is
        cached per path (failures too), so it costs one read per image.
        """
        if not image:
            return None
        width, height = image.get('width'), image.get('height')
        if width and height and width > 0 and height > 0:
            return int(width), int(height)
        path = image.get('path')
        if not path:
            return None
        if path not in self._file_dimensions:
            self._file_dimensions[path] = self._read_dimensions(path)
        return self._file_dimensions[path]

    def _read_dimensions(self, path: str) -> Optional[Tuple[int, int]]:
        try:
            from PIL import Image
            with Image.open(path) as img:
                width, height = img.size
            if width > 0 and height > 0:
                return int(width), int(height)
        except Exception as e:
            self.logger.warning(f"Could not read image dimensions for filtering from {path}: {e}")
        return None

    def ensure_heatmap(self, images: Sequence[dict]) -> bool:
        """Compute the density grid if it is missing; True when it has data."""
        if self.heatmap_service is None:
            return False
        if not self.heatmap_service.is_valid() and images:
            self.heatmap_service.compute_heatmap(images, dimensions_of=self.image_dimensions)
        return self.heatmap_service.has_data()

    def invalidate_heatmap(self) -> None:
        """Mark the density grid stale; it is rebuilt the next time it is needed."""
        if self.heatmap_service is not None:
            self.heatmap_service.invalidate()

    def mask_problem(self) -> Optional[str]:
        """Why the mask filter cannot be applied, or None when it can (or is off)."""
        if self.mask_service is None or self.mask_service.path is None:
            return None
        return self.mask_service.load_error()

    # ------------------------------------------------------------------
    # Filtering
    # ------------------------------------------------------------------

    def filter_items(self, items: Iterable[AOIItem], images: Sequence[dict], criteria: AOIFilterCriteria, *,
                     is_flagged: Callable[[int, int, dict], bool],
                     color_of: Callable[[int, int, dict], Optional[dict]],
                     temperature_of: Callable[[int, int, dict], Optional[float]],
                     is_thermal: bool = False,
                     temperature_unit: str = 'C') -> List[AOIItem]:
        """Return the items that pass every active filter, in their given order.

        Args:
            items: ``(image_idx, aoi_idx, aoi)`` tuples.
            images: The viewer's image list (duplicate links, dimensions).
            criteria: The filter settings.
            is_flagged: Flag state of an AOI, from the calling view.
            color_of: Colour info dict of an AOI (``hue_degrees``, optional
                ``avg_rgb``), or None. Not called for thermal imagery.
            temperature_of: AOI temperature in Celsius, or None.
            is_thermal: The dataset is thermal - colour filtering does not
                apply (the "colour" of a thermal AOI is its palette entry).
            temperature_unit: Unit the viewer displays ('C' or 'F'); bounds
                compare at display precision so a value shown as 100.0 °F
                passes a 100.0 °F maximum.
        """
        images = images or []
        uses_duplicates = criteria.flagged_only or criteria.hide_duplicates
        numbers = AOIDuplicateService.index_by_number(images) if uses_duplicates else {}
        comment_regex = compile_comment_pattern(criteria.comment_pattern)
        apply_color = criteria.color_active and not is_thermal
        apply_heatmap = criteria.heatmap_mode != 'off' and self.ensure_heatmap(images)
        apply_mask = criteria.mask_path is not None and self.mask_service is not None
        if apply_mask:
            self.mask_service.set_mask_path(criteria.mask_path)
            apply_mask = self.mask_service.load_error() is None
        low = None if criteria.temperature_min is None else display_temperature(criteria.temperature_min, temperature_unit)
        high = None if criteria.temperature_max is None else display_temperature(criteria.temperature_max, temperature_unit)

        kept = []
        for item in items:
            img_idx, aoi_idx, aoi = item

            primary = AOIDuplicateService.resolve_primary(images, aoi, numbers) if uses_duplicates else None

            if criteria.flagged_only and not is_flagged(img_idx, aoi_idx, aoi):
                # A duplicate stands in for its primary's flag (it is drawn in
                # the duplicate colour), so it is shown when - and only when -
                # the AOI it repeats is flagged.
                if primary is None or not self._primary_flagged(images, primary, is_flagged):
                    continue

            if criteria.hide_duplicates and primary is not None:
                continue

            if criteria.area_active:
                area = aoi.get('area', 0) or 0
                if criteria.area_min is not None and area < criteria.area_min:
                    continue
                if criteria.area_max is not None and area > criteria.area_max:
                    continue

            if criteria.comment_pattern is not None:
                comment = (aoi.get('user_comment') or '').strip()
                if not comment:
                    continue
                if comment_regex is not None and not comment_regex.search(comment):
                    continue

            if criteria.temperature_active:
                temperature = temperature_of(img_idx, aoi_idx, aoi)
                if temperature is None:
                    continue
                shown = display_temperature(temperature, temperature_unit)
                if low is not None and shown < low:
                    continue
                if high is not None and shown > high:
                    continue

            if apply_color and not self._color_passes(color_of(img_idx, aoi_idx, aoi), criteria):
                continue

            if apply_heatmap or apply_mask:
                dims = self.image_dimensions(images[img_idx] if 0 <= img_idx < len(images) else None)
                if dims is not None:
                    center = aoi.get('center', (0, 0))
                    if apply_heatmap:
                        hot = self.heatmap_service.is_in_hot_zone(center, dims[0], dims[1], criteria.heatmap_threshold)
                        if criteria.heatmap_mode == 'filter' and hot:
                            continue
                        if criteria.heatmap_mode == 'display' and not hot:
                            continue
                    if apply_mask:
                        inside = self.mask_service.contains(center, dims[0], dims[1])
                        if inside is not None:
                            if criteria.mask_mode == 'include' and not inside:
                                continue
                            if criteria.mask_mode == 'exclude' and inside:
                                continue

            kept.append(item)
        return kept

    @staticmethod
    def _primary_flagged(images, primary, is_flagged) -> bool:
        image_idx, aoi_idx = primary
        try:
            primary_aoi = images[image_idx]['areas_of_interest'][aoi_idx]
        except (IndexError, KeyError, TypeError):
            return False
        return bool(is_flagged(image_idx, aoi_idx, primary_aoi))

    @staticmethod
    def _color_passes(color_info: Optional[dict], criteria: AOIFilterCriteria) -> bool:
        hue = color_hue(color_info)
        if hue is None:
            # No hue (unknown, or grey/white/black): it is not the target
            # colour, so "show only" drops it and "exclude" keeps it.
            return criteria.color_mode == 'exclude'
        matches = hue_distance(hue, criteria.color_hue) <= criteria.color_range
        return matches if criteria.color_mode == 'include' else not matches
