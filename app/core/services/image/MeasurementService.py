"""Ground-distance measurement between two points on a drone image.

The Measure tool's arithmetic, kept out of the dialog so it can be tested
without a window and so the dialog only orchestrates.

Three sources of scale, best first:

* an operator-entered GSD, applied uniformly - the operator has said what
  one pixel is, so it is honoured as given;
* the image's own camera model (``GSDService``), which projects both points
  to the ground. On a tilted frame the scale changes across the image - the
  top rows look farther away - so one frame-average GSD over- or
  under-states a length depending on where and in which direction it is
  drawn; projecting the end points does not;
* the frame-average GSD, for imagery with an average but no model.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Optional, Tuple

# A GSD the operator types: digits with at most one decimal separator,
# either '.' or ','. Deliberately narrower than float(): float() also
# accepts 'inf', 'nan', '1e3' and '1_0', none of which an operator means.
_GSD_PATTERN = re.compile(r'^(?:\d+(?:[.,]\d*)?|[.,]\d+)$')
_GSD_SUFFIX = re.compile(r'\s*cm\s*/\s*px\s*$', re.IGNORECASE)


@dataclass(frozen=True)
class GsdInput:
    """The parsed GSD field.

    ``state`` is 'empty' (use the image's own scale), 'valid' (``value`` is
    a positive cm/px) or 'invalid' (the text is not a usable GSD).
    """

    state: str
    value: Optional[float] = None

    EMPTY = 'empty'
    VALID = 'valid'
    INVALID = 'invalid'


@dataclass(frozen=True)
class MeasureContext:
    """What the Measure tool knows about the image on screen.

    Rebuilt by the viewer for every image load, so a measurement always
    uses the scale of the image it is drawn on.

    Attributes:
        image: The image's metadata dict (needs 'path' for shadow mode).
        average_gsd_cm: Frame-average GSD in cm/px, as the status bar shows.
        gsd_service: The image's ``GSDService``, or None without a model.
        agl_override_m: Altitude the operator or a Wingtra geotags CSV
            supplied, in metres above the ground; None to use the image's
            own metadata.
        use_terrain: Honour the DEM when projecting clicks (shadow mode).
    """

    image: Optional[dict] = None
    average_gsd_cm: Optional[float] = None
    gsd_service: Optional[object] = None
    agl_override_m: Optional[float] = None
    use_terrain: bool = True

    @property
    def tilt_deg(self) -> Optional[float]:
        """Camera tilt from nadir in degrees, when a camera model exists."""
        if self.gsd_service is None:
            return None
        tilt = getattr(self.gsd_service, 'title_angle', None)
        return float(tilt) if tilt is not None else None

    @property
    def has_scale(self) -> bool:
        """Whether a distance can be measured without an operator GSD."""
        return self.gsd_service is not None or bool(self.average_gsd_cm)


@dataclass(frozen=True)
class GroundLength:
    """Result of a ground-length request.

    ``outcome`` is 'ok', 'no_gsd' (nothing to scale with) or
    'above_horizon' (a point's ray never reaches the ground). ``method`` is
    'manual', 'camera_model' or 'average' on success.
    """

    outcome: str
    length_cm: Optional[float] = None
    method: Optional[str] = None
    pixels: float = 0.0

    OK = 'ok'
    NO_GSD = 'no_gsd'
    ABOVE_HORIZON = 'above_horizon'

    METHOD_MANUAL = 'manual'
    METHOD_CAMERA_MODEL = 'camera_model'
    METHOD_AVERAGE = 'average'


class MeasurementService:
    """Stateless measurement helpers for the Measure tool."""

    @staticmethod
    def parse_gsd(text) -> GsdInput:
        """Parse the operator's GSD field.

        Accepts a positive decimal with '.' or ',' as the separator and an
        optional trailing 'cm/px' (so the status-bar figure can be pasted).

        Returns:
            GsdInput: empty for blank text, valid with the value in cm/px,
            or invalid for anything else - including zero and negatives.
        """
        if text is None:
            return GsdInput(GsdInput.EMPTY)
        stripped = _GSD_SUFFIX.sub('', str(text)).strip()
        if not stripped:
            return GsdInput(GsdInput.EMPTY if not str(text).strip() else GsdInput.INVALID)
        if not _GSD_PATTERN.match(stripped):
            return GsdInput(GsdInput.INVALID)
        value = float(stripped.replace(',', '.'))
        if not math.isfinite(value) or value <= 0:
            return GsdInput(GsdInput.INVALID)
        return GsdInput(GsdInput.VALID, value)

    @staticmethod
    def format_gsd(value_cm) -> str:
        """The GSD field's text for an automatic value, e.g. '2.31'."""
        return f"{float(value_cm):.2f}"

    @staticmethod
    def ground_length(first: Tuple[float, float], second: Tuple[float, float],
                      context: Optional[MeasureContext],
                      manual_gsd_cm: Optional[float] = None) -> GroundLength:
        """Ground distance between two image points.

        Args:
            first: (x, y) of the first point in image pixels (x = column).
            second: (x, y) of the second point.
            context: The image's scale; None behaves like an empty context.
            manual_gsd_cm: An operator GSD in cm/px. When given it wins.

        Returns:
            GroundLength
        """
        dx = second[0] - first[0]
        dy = second[1] - first[1]
        pixels = math.hypot(dx, dy)

        if manual_gsd_cm is not None and manual_gsd_cm > 0:
            return GroundLength(GroundLength.OK, pixels * manual_gsd_cm,
                                GroundLength.METHOD_MANUAL, pixels)

        context = context or MeasureContext()
        service = context.gsd_service
        if service is not None:
            length_m = service.compute_ground_length(first[1], first[0], second[1], second[0])
            if length_m is None or not math.isfinite(length_m):
                return GroundLength(GroundLength.ABOVE_HORIZON, pixels=pixels)
            return GroundLength(GroundLength.OK, length_m * 100.0,
                                GroundLength.METHOD_CAMERA_MODEL, pixels)

        if context.average_gsd_cm:
            return GroundLength(GroundLength.OK, pixels * context.average_gsd_cm,
                                GroundLength.METHOD_AVERAGE, pixels)

        return GroundLength(GroundLength.NO_GSD, pixels=pixels)
