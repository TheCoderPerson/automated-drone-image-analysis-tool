"""Shared builders for the AOI sort tests (single-image list and gallery)."""

import colorsys


def make_aoi(center=(50, 50), radius=10, area=100.0, number=None, hue=None, **extra):
    """Build an AOI dict shaped like XmlService.get_images() output.

    ``hue`` attaches the ``color_info`` cache entry a backfilled result file
    carries, so no image has to be decoded to learn the AOI's color.
    """
    aoi = {"center": center, "radius": radius, "area": float(area),
           "flagged": False, "user_comment": "", "user_created": False}
    if number is not None:
        aoi["number"] = number
    if hue is not None:
        r, g, b = (int(channel * 255) for channel in colorsys.hsv_to_rgb(hue / 360.0, 1, 1))
        aoi["color_info"] = {"rgb": (r, g, b), "hex": "#%02x%02x%02x" % (r, g, b),
                             "hue_degrees": float(hue)}
    aoi.update(extra)
    return aoi
