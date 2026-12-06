"""
AOISortService - Ordering rules for Areas of Interest in the results viewer.

The single-image AOI list and the gallery both sort AOIs by the same criteria.
Keeping the rules here means the two views cannot drift apart: each caller only
describes how to reach an AOI (and, where it has its own caches, its hue or
temperature) inside whatever tuple shape it works with.
"""


class AOISortService:
    """Stateless helpers that order AOI items by a named sort method."""

    AREA_ASC = 'area_asc'
    AREA_DESC = 'area_desc'
    CONFIDENCE_ASC = 'confidence_asc'
    CONFIDENCE_DESC = 'confidence_desc'
    TEMPERATURE_ASC = 'temperature_asc'
    TEMPERATURE_DESC = 'temperature_desc'
    COLOR = 'color'
    X = 'x'
    Y = 'y'

    METHODS = (
        AREA_ASC, AREA_DESC,
        CONFIDENCE_ASC, CONFIDENCE_DESC,
        TEMPERATURE_ASC, TEMPERATURE_DESC,
        COLOR, X, Y,
    )

    _DESCENDING = frozenset({AREA_DESC, CONFIDENCE_DESC, TEMPERATURE_DESC})

    @staticmethod
    def hue_distance(hue1, hue2):
        """Return the shortest distance between two hues around the color wheel.

        Args:
            hue1: First hue in degrees (0-360).
            hue2: Second hue in degrees (0-360).

        Returns:
            float: Distance in degrees (0-180).
        """
        diff = abs(hue1 - hue2) % 360
        return min(diff, 360 - diff)

    @classmethod
    def sort(cls, items, method, get_aoi, target_hue=None, get_hue=None, get_temperature=None):
        """Order ``items`` by ``method`` without modifying the input.

        Items that have no value for the chosen criterion (no confidence score,
        no temperature, no usable hue, ...) always go last, in their original
        relative order, whichever direction the sort runs. Ties keep their
        original relative order as well.

        Args:
            items: Sequence of caller-defined items (for example
                ``(aoi_index, aoi)`` or ``(image_index, aoi_index, aoi)``).
            method: One of :attr:`METHODS`, or None for the original order.
            get_aoi: Callable returning the AOI dict for an item.
            target_hue: Hue in degrees to rank against for :attr:`COLOR`. When
                None a color sort leaves the order unchanged.
            get_hue: Callable returning an item's hue in degrees, or None when
                it has no usable hue. Required for :attr:`COLOR`.
            get_temperature: Optional callable returning an item's temperature.
                Defaults to the AOI dict's ``temperature`` value.

        Returns:
            list: A new list holding the same items in sorted order.

        Raises:
            ValueError: If ``method`` is not a known sort method, or a color
                sort is requested without ``get_hue``.
        """
        ordered = list(items)
        if method is None:
            return ordered

        if method not in cls.METHODS:
            raise ValueError(f"Unknown AOI sort method: {method!r}")

        if method == cls.COLOR:
            if target_hue is None:
                return ordered
            if get_hue is None:
                raise ValueError("AOI color sort requires a get_hue callable")

            def key(item):
                hue = get_hue(item)
                return None if hue is None else cls.hue_distance(hue, target_hue)
        elif method in (cls.AREA_ASC, cls.AREA_DESC):
            def key(item):
                return get_aoi(item).get('area', 0)
        elif method in (cls.CONFIDENCE_ASC, cls.CONFIDENCE_DESC):
            def key(item):
                return get_aoi(item).get('confidence')
        elif method in (cls.TEMPERATURE_ASC, cls.TEMPERATURE_DESC):
            def key(item):
                if get_temperature is not None:
                    return get_temperature(item)
                return get_aoi(item).get('temperature')
        else:
            axis = 0 if method == cls.X else 1

            def key(item):
                center = get_aoi(item).get('center')
                return None if center is None else center[axis]

        keyed = [(key(item), item) for item in ordered]
        present = [pair for pair in keyed if pair[0] is not None]
        missing = [pair[1] for pair in keyed if pair[0] is None]
        # sorted() is stable, and stays stable with reverse=True, so ties keep
        # their original order in both directions.
        present.sort(key=lambda pair: pair[0], reverse=method in cls._DESCENDING)
        return [pair[1] for pair in present] + missing
