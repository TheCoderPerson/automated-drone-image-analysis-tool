"""
RectilinearGeometry.py - pure, stateless geometry for rectilinear shape detection.

Everything here works in processing-resolution pixels and knows nothing of
GSD, options dictionaries or AOIs: RectilinearShapeService turns physical
sizes into pixel ranges and hands them in. Keeping the geometry free of the
service lets it be unit-tested on synthetic frames and reused as a score term
by other algorithms (the boxiness map in particular).

Conventions:
    * ``ang`` is gradient orientation in radians. Every consumer here reads
      it modulo 180 degrees (an edge and its reverse are the same edge), so
      the single-channel arctan2(gy, gx) and the multi-channel structure
      tensor's axis are interchangeable.
    * ``mag`` is Sobel magnitude divided by four, so a sharp step of height h
      in the working channel peaks at roughly h - the same 0-255 scale the
      contrast thresholds are expressed in.
    * A rectangle is a ``RotRect``: centre, long side, short side, and the
      direction of the long side in degrees, normalised to [0, 180).
"""

import math
from collections import namedtuple

import cv2
import numpy as np
from scipy.spatial import cKDTree


# A rotated rectangle in pixel coordinates. ``angle_deg`` is the direction of
# the long side; ``length >= width`` always holds for rectangles built here.
RotRect = namedtuple('RotRect', ['cx', 'cy', 'length', 'width', 'angle_deg'])

# Offset (px) either side of a segment at which its cross-edge contrast is
# sampled. Two pixels clears the blurred edge itself on both sides.
_CONTRAST_OFFSET_PX = 2.0

# Samples taken along each segment when measuring its contrast.
_CONTRAST_SAMPLES = 16

# LSD parameters. OpenCV's defaults except the region-growing angle
# tolerance, widened from 22.5 degrees: on textured ground the default
# fragments a low-contrast edge into pieces too short to keep, and the
# pairing stage needs whole sides. Segment length and contrast gates
# remove the extra clutter this admits.
_LSD_SCALE = 0.8
_LSD_SIGMA_SCALE = 0.6
_LSD_QUANT = 2.0
_LSD_ANGLE_TOLERANCE_DEG = 30.0

# Re-centred fits per boxiness peak (see boxiness_hypotheses).
_BOXINESS_FIT_ITERATIONS = 3

# Half-width (px) of the band searched along a side's normal for its edge.
# Hypotheses are fitted from fragments, so the true edge can sit a pixel or
# two off the fitted line.
_EDGE_SEARCH_HALF_WIDTH = 2


def _make_rect(cx, cy, side_a, side_b, angle_a_deg):
    """Build a RotRect from two side lengths, the first along ``angle_a_deg``."""
    if side_a >= side_b:
        return RotRect(float(cx), float(cy), float(side_a), float(side_b), float(angle_a_deg % 180.0))
    return RotRect(float(cx), float(cy), float(side_b), float(side_a), float((angle_a_deg + 90.0) % 180.0))


def rect_corners(rect):
    """Return the four corners of ``rect`` as a float32 (4, 2) array."""
    return cv2.boxPoints(((rect.cx, rect.cy), (rect.length, rect.width), rect.angle_deg)).astype(np.float32)


def compute_gradients(gray):
    """Sobel gradients of the working channel.

    Args:
        gray (np.ndarray): Single-channel image (uint8 or float32).

    Returns:
        tuple: (mag, ang) float32 arrays - magnitude on the step-height scale
        described in the module header, and orientation in radians.
    """
    source = gray.astype(np.float32)
    gx = cv2.Sobel(source, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(source, cv2.CV_32F, 0, 1, ksize=3)
    mag = cv2.magnitude(gx, gy) * 0.25
    ang = np.arctan2(gy, gx).astype(np.float32)
    return mag, ang


# Rows processed per band by compute_colour_gradients, so the per-channel
# temporaries stay small on 48 MP frames.
_GRADIENT_BAND_ROWS = 512

# Factor that puts one CIE a*/b* unit on the same perceptual footing as one
# step of OpenCV's 8-bit L channel (which stores L* x 255 / 100).
CHROMA_TO_L_STEPS = 2.55


def scaled_chroma(channel):
    """An 8-bit Lab a or b channel rescaled to L-step units, as uint8.

    One unit of a*/b* is one Delta E, the same as 2.55 steps of the 8-bit L
    channel, so after this a colour edge and a lightness edge of equal
    visibility have equal height and one contrast threshold serves both.
    Values are clipped to 0-255, which only flattens steps between two
    colours that are both extremely saturated in the same direction.
    """
    scaled = (channel.astype(np.float32) - 128.0) * CHROMA_TO_L_STEPS + 128.0
    return np.clip(scaled, 0.0, 255.0).astype(np.uint8)


def compute_colour_gradients(channels):
    """Joint gradient of several channels (Di Zenzo structure tensor).

    Summing per-channel gradients lets opposite-signed steps cancel; the
    largest eigenvalue of the summed outer products does not, so an edge
    present in any channel survives. With a single channel the result is
    exactly :func:`compute_gradients` (orientation modulo 180 degrees).

    Args:
        channels (list[np.ndarray]): Same-shape single-channel images, each
            already on the 0-255 step-height scale.

    Returns:
        tuple: (mag, ang) float32 arrays as in :func:`compute_gradients`,
        with ``ang`` the axis of greatest change in radians, in (-pi/2, pi/2].
    """
    height, width = channels[0].shape[:2]
    mag = np.empty((height, width), dtype=np.float32)
    ang = np.empty((height, width), dtype=np.float32)
    for top in range(0, height, _GRADIENT_BAND_ROWS):
        bottom = min(height, top + _GRADIENT_BAND_ROWS)
        # One row of context either side keeps the 3x3 Sobel exact at band
        # joins; at the frame's own edges OpenCV's reflection applies as it
        # would for a whole-frame call.
        lo = max(0, top - 1)
        hi = min(height, bottom + 1)
        inner = slice(top - lo, top - lo + (bottom - top))
        gxx = gyy = gxy = None
        for channel in channels:
            source = channel[lo:hi].astype(np.float32)
            gx = cv2.Sobel(source, cv2.CV_32F, 1, 0, ksize=3)[inner]
            gy = cv2.Sobel(source, cv2.CV_32F, 0, 1, ksize=3)[inner]
            if gxx is None:
                gxx, gyy, gxy = gx * gx, gy * gy, gx * gy
            else:
                gxx += gx * gx
                gyy += gy * gy
                gxy += gx * gy
        difference = gxx - gyy
        root = np.sqrt(difference * difference + 4.0 * gxy * gxy)
        mag[top:bottom] = np.sqrt(np.maximum(0.5 * (gxx + gyy + root), 0.0)) * 0.25
        ang[top:bottom] = 0.5 * np.arctan2(2.0 * gxy, difference)
    return mag, ang


def boxiness_weights(mag, noise_multiple=2.0):
    """Gradient weights for the boxiness map, with the noise floor removed.

    Weighting by raw magnitude lets a frame's background texture - present
    at every pixel of the window - outweigh a target's edges, which occupy
    only its perimeter. Subtracting a multiple of the frame's median
    magnitude zeroes most texture while barely denting a real edge.

    Args:
        mag (np.ndarray): Gradient magnitude.
        noise_multiple (float): Multiple of the median subtracted.

    Returns:
        np.ndarray: float32 weights, >= 0.
    """
    floor = noise_multiple * float(np.median(mag))
    return np.maximum(mag - floor, 0.0).astype(np.float32)


def boxiness_map(mag, ang, window_px, energy_floor, decimation=1):
    """Orientation-coherence ("boxiness") map.

    For gradient weight m and orientation phi inside a window:
        C4 = |sum m e^{i4phi}| / sum m   - 1 when every edge is at 90 degree multiples
        C2 = |sum m e^{i2phi}| / sum m   - 1 for a single straight edge
        B  = C4 * (1 - C2)               - high only where two perpendicular
                                           edge families are both present

    The component maps are first area-averaged down by ``decimation`` (an
    area resize is itself a box average, so the result is the same smoothing)
    which keeps the five float maps small on 48 MP frames.

    Args:
        mag (np.ndarray): Gradient magnitude.
        ang (np.ndarray): Gradient orientation in radians.
        window_px (float): Window side in full-resolution pixels.
        energy_floor (float): Minimum mean magnitude inside a window. Windows
            below it are near-flat and get B = 0, so a handful of noisy
            gradients cannot score high by chance.
        decimation (int): Integer reduction factor for the output grid.

    Returns:
        tuple: (B, C4, C2, theta, energy) on the decimated grid. ``theta`` is
        the dominant gradient orientation modulo 90 degrees, in degrees
        [0, 90); ``energy`` is the window mean magnitude.
    """
    decimation = max(1, int(decimation))
    height, width = mag.shape[:2]
    size = (max(1, width // decimation), max(1, height // decimation))

    def _reduced(component):
        if decimation == 1:
            return component
        return cv2.resize(component, size, interpolation=cv2.INTER_AREA)

    # Built and reduced one at a time so only one extra full-resolution
    # float map is alive at once.
    components = [_reduced(mag)]
    for multiple, trig in ((4.0, np.cos), (4.0, np.sin), (2.0, np.cos), (2.0, np.sin)):
        components.append(_reduced(mag * trig(multiple * ang)))

    window = max(3, int(round(window_px / decimation)))
    if window % 2 == 0:
        window += 1
    smoothed = [cv2.boxFilter(c, -1, (window, window), normalize=True, borderType=cv2.BORDER_REFLECT) for c in components]
    energy, cos4, sin4, cos2, sin2 = smoothed

    safe_energy = np.maximum(energy, 1e-6)
    c4 = np.sqrt(cos4 * cos4 + sin4 * sin4) / safe_energy
    c2 = np.sqrt(cos2 * cos2 + sin2 * sin2) / safe_energy
    c4 = np.clip(c4, 0.0, 1.0)
    c2 = np.clip(c2, 0.0, 1.0)
    boxiness = c4 * (1.0 - c2)
    boxiness[energy < energy_floor] = 0.0

    theta = (np.degrees(np.arctan2(sin4, cos4)) / 4.0) % 90.0
    return (
        boxiness.astype(np.float32),
        c4.astype(np.float32),
        c2.astype(np.float32),
        theta.astype(np.float32),
        energy.astype(np.float32),
    )


def _sample_nearest(image, xs, ys):
    """Nearest-pixel lookup with coordinates clamped to the image."""
    height, width = image.shape[:2]
    cols = np.clip(np.rint(xs).astype(np.int64), 0, width - 1)
    rows = np.clip(np.rint(ys).astype(np.int64), 0, height - 1)
    return image[rows, cols]


def segment_contrast(gray, segments):
    """Mean absolute intensity step across each segment.

    Samples the working channel a couple of pixels either side of each
    segment and averages the difference - an edge's contrast in the same
    0-255 units the operator sets ``min_edge_contrast`` in.

    Args:
        gray (np.ndarray): Working channel.
        segments (np.ndarray): (N, 4) float array of x1, y1, x2, y2.

    Returns:
        np.ndarray: (N,) float32 contrast per segment.
    """
    if len(segments) == 0:
        return np.zeros(0, dtype=np.float32)
    x1, y1, x2, y2 = (segments[:, k:k + 1] for k in range(4))
    lengths = np.maximum(np.hypot(x2 - x1, y2 - y1), 1e-6)
    normal_x = -(y2 - y1) / lengths
    normal_y = (x2 - x1) / lengths
    # Interior samples only: endpoints are where LSD is least certain.
    t = np.linspace(0.1, 0.9, _CONTRAST_SAMPLES, dtype=np.float32)[None, :]
    px = x1 + (x2 - x1) * t
    py = y1 + (y2 - y1) * t
    side_a = _sample_nearest(gray, px + normal_x * _CONTRAST_OFFSET_PX, py + normal_y * _CONTRAST_OFFSET_PX)
    side_b = _sample_nearest(gray, px - normal_x * _CONTRAST_OFFSET_PX, py - normal_y * _CONTRAST_OFFSET_PX)
    diff = np.abs(side_a.astype(np.float32) - side_b.astype(np.float32))
    return diff.mean(axis=1).astype(np.float32)


def _lsd_segments(channel, min_len_px, max_len_px):
    """LSD segments of ``channel`` within the length range, as an (N, 4) float32 array."""
    detector = cv2.createLineSegmentDetector(
        cv2.LSD_REFINE_STD, _LSD_SCALE, _LSD_SIGMA_SCALE, _LSD_QUANT, _LSD_ANGLE_TOLERANCE_DEG
    )
    lines = detector.detect(channel)[0]
    if lines is None or len(lines) == 0:
        return np.zeros((0, 4), dtype=np.float32)
    segments = lines.reshape(-1, 4).astype(np.float32)
    lengths = np.hypot(segments[:, 2] - segments[:, 0], segments[:, 3] - segments[:, 1])
    return segments[(lengths >= min_len_px) & (lengths <= max_len_px)]


def detect_segments(gray, min_len_px, max_len_px, min_contrast, extra_channels=(), extra_reduction=1):
    """Line segments of plausible length and contrast.

    Uses OpenCV's LSD. The detector object is created per call so nothing
    unpicklable is ever held on a service instance (AnalyzeService runs
    services in a multiprocessing pool).

    LSD reads one channel, so an edge between two colours of equal lightness
    is invisible to a lightness-only pass. Each of ``extra_channels`` is
    searched as well, and a segment found there is kept only when no earlier
    channel shows the edge - otherwise an ordinary edge, which appears in
    several channels at once, would be returned several times over and every
    pairing built on it duplicated.

    Args:
        gray (np.ndarray): uint8 working channel.
        min_len_px (float): Shortest segment kept.
        max_len_px (float): Longest segment kept.
        min_contrast (float): Minimum mean cross-segment step (0-255 scale).
        extra_channels (sequence[np.ndarray]): Further uint8 channels on the
            same step-height scale (see :func:`scaled_chroma`).
        extra_reduction (int): Factor the extra channels are reduced by (area
            averaging) for their LSD pass. A JPEG stores chroma at half
            resolution, so searching it at half resolution loses nothing and
            costs a quarter as much. Contrast is still measured at full
            resolution, and the segments are returned in full-resolution pixels.

    Returns:
        np.ndarray: (N, 4) float32 array of x1, y1, x2, y2. Empty (0, 4) when
        LSD finds nothing.
    """
    found = []
    searched = []
    reduction = max(1, int(extra_reduction))
    for position, channel in enumerate((gray, *extra_channels)):
        if position == 0 or reduction == 1:
            segments = _lsd_segments(channel, min_len_px, max_len_px)
        else:
            height, width = channel.shape[:2]
            reduced = cv2.resize(
                channel, (max(1, width // reduction), max(1, height // reduction)), interpolation=cv2.INTER_AREA)
            segments = _lsd_segments(reduced, min_len_px / reduction, max_len_px / reduction)
            # Pixel i of the reduced copy is centred on (i + 0.5) * reduction - 0.5.
            segments = (segments + 0.5) * reduction - 0.5
        if len(segments):
            keep = segment_contrast(channel, segments) >= min_contrast
            for earlier in searched:
                keep &= segment_contrast(earlier, segments) < min_contrast
            if np.any(keep):
                found.append(segments[keep])
        searched.append(channel)
    if not found:
        return np.zeros((0, 4), dtype=np.float32)
    return np.concatenate(found)


# Candidate pairs are filtered in blocks of this many, bounding the memory of
# the per-pair intermediates on a frame with tens of thousands of segments.
_PAIR_BLOCK = 1 << 20


def _segment_arrays(segments):
    """Float64 copies of the per-segment quantities both pairings use.

    Returns:
        tuple: (segments (N, 4), undirected direction in degrees [0, 180),
        midpoints (N, 2)).
    """
    seg = np.asarray(segments, dtype=np.float64).reshape(-1, 4)
    directions = np.degrees(np.arctan2(seg[:, 3] - seg[:, 1], seg[:, 2] - seg[:, 0])) % 180.0
    midpoints = np.column_stack(((seg[:, 0] + seg[:, 2]) * 0.5, (seg[:, 1] + seg[:, 3]) * 0.5))
    return seg, directions, midpoints


def _neighbour_pairs(midpoints, radius_px):
    """Index pairs (i, j), i < j, whose midpoints lie within ``radius_px``.

    A superset for both pairings: every pair they accept has its midpoints
    closer than the radius each passes, and each test that follows is exact.

    Yields:
        tuple: (i, j) int arrays, in blocks of at most ``_PAIR_BLOCK`` pairs.
    """
    if len(midpoints) < 2:
        return
    pairs = cKDTree(midpoints).query_pairs(float(radius_px), output_type='ndarray')
    for start in range(0, len(pairs), _PAIR_BLOCK):
        block = pairs[start:start + _PAIR_BLOCK]
        yield block[:, 0], block[:, 1]


def _axial_difference_array(a_deg, b_deg):
    """Smallest difference between undirected line directions, in [0, 90], element-wise."""
    diff = np.abs(a_deg - b_deg) % 180.0
    return np.minimum(diff, 180.0 - diff)


def _mean_axis_array(a_deg, b_deg):
    """Mean of undirected directions that are already close (mod 180), element-wise."""
    delta = ((b_deg - a_deg + 90.0) % 180.0) - 90.0
    return (a_deg + delta * 0.5) % 180.0


def _rects_from_arrays(order, cx, cy, side_a, side_b, angle_a_deg):
    """RotRects as :func:`_make_rect` builds them, element-wise, emitted in ascending ``order``."""
    if not len(cx):
        return []
    sequence = np.argsort(order, kind='stable')
    swap = side_a < side_b
    length = np.where(swap, side_b, side_a)
    width = np.where(swap, side_a, side_b)
    angle = np.where(swap, angle_a_deg + 90.0, angle_a_deg) % 180.0
    columns = (cx, cy, length, width, angle)
    return [RotRect(*values) for values in zip(*(column[sequence].tolist() for column in columns))]


def corner_hypotheses(segments, angle_tol_deg, join_px, max_len_px):
    """Rectangles implied by two perpendicular segments meeting at a corner.

    The corner is the intersection of the two lines; the far endpoints give
    the two side lengths. The parallelogram is snapped to a rectangle using
    the mean orientation of the pair. Every pair is tested at once, as
    arrays; for a pair (i, j), i < j, the rectangle is built from i's side.

    Args:
        segments (np.ndarray): (N, 4) segments.
        angle_tol_deg (float): Allowed deviation from 90 degrees.
        join_px (float): Maximum gap between the two nearest endpoints.
        max_len_px (float): Longest segment present. Two segments whose
            nearest endpoints are ``join_px`` apart have midpoints at most
            this plus ``join_px`` apart, which bounds the neighbour search.

    Returns:
        list[RotRect]: In order of (i, j).
    """
    seg, directions, midpoints = _segment_arrays(segments)
    count = len(seg)
    orders, parts = [], []
    for i, j in _neighbour_pairs(midpoints, max_len_px + join_px):
        perpendicular = np.abs(_axial_difference_array(directions[i], directions[j]) - 90.0) <= angle_tol_deg
        i, j = i[perpendicular], j[perpendicular]
        ends_i = seg[i].reshape(-1, 2, 2)
        ends_j = seg[j].reshape(-1, 2, 2)
        # Endpoint gaps in the order (0, 0), (0, 1), (1, 0), (1, 1); argmin
        # takes the first of equal gaps, as a strict comparison in that
        # order would.
        offsets = ends_i[:, :, None, :] - ends_j[:, None, :, :]
        gaps = np.hypot(offsets[..., 0], offsets[..., 1]).reshape(-1, 4)
        best = np.argmin(gaps, axis=1)
        joined = gaps[np.arange(len(best)), best] <= join_px
        i, j, ends_i, ends_j, best = i[joined], j[joined], ends_i[joined], ends_j[joined], best[joined]
        rows = np.arange(len(best))
        near_i, near_j = best // 2, best % 2
        near_point_i = ends_i[rows, near_i]
        near_point_j = ends_j[rows, near_j]
        far_i = ends_i[rows, 1 - near_i]
        far_j = ends_j[rows, 1 - near_j]

        # Intersection of the two infinite lines.
        x1, y1, x2, y2 = seg[i].T
        x3, y3, x4, y4 = seg[j].T
        denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
        parallel = np.abs(denom) < 1e-9
        safe = np.where(parallel, 1.0, denom)
        det_a = x1 * y2 - y1 * x2
        det_b = x3 * y4 - y3 * x4
        corner_x = (det_a * (x3 - x4) - (x1 - x2) * det_b) / safe
        corner_y = (det_a * (y3 - y4) - (y1 - y2) * det_b) / safe
        # A near-parallel pair puts the intersection far away; the midpoint
        # of the two near endpoints is the corner instead.
        detached = parallel | (np.hypot(corner_x - near_point_i[:, 0], corner_y - near_point_i[:, 1]) > 2.0 * join_px)
        corner_x = np.where(detached, (near_point_i[:, 0] + near_point_j[:, 0]) * 0.5, corner_x)
        corner_y = np.where(detached, (near_point_i[:, 1] + near_point_j[:, 1]) * 0.5, corner_y)

        theta = _mean_axis_array(directions[i], (directions[j] - 90.0) % 180.0)
        ux, uy = np.cos(np.radians(theta)), np.sin(np.radians(theta))
        vx, vy = -uy, ux
        side_u = (far_i[:, 0] - corner_x) * ux + (far_i[:, 1] - corner_y) * uy
        side_v = (far_j[:, 0] - corner_x) * vx + (far_j[:, 1] - corner_y) * vy
        sized = (np.abs(side_u) >= 1.0) & (np.abs(side_v) >= 1.0)
        side_u, side_v, ux, uy, vx, vy = side_u[sized], side_v[sized], ux[sized], uy[sized], vx[sized], vy[sized]
        cx = corner_x[sized] + (side_u * ux + side_v * vx) * 0.5
        cy = corner_y[sized] + (side_u * uy + side_v * vy) * 0.5
        orders.append(i[sized].astype(np.int64) * count + j[sized])
        parts.append((cx, cy, np.abs(side_u), np.abs(side_v), theta[sized]))
    if not parts:
        return []
    return _rects_from_arrays(np.concatenate(orders), *(np.concatenate(column) for column in zip(*parts)))


def parallel_hypotheses(segments, angle_tol_deg, sep_range_px, max_len_px):
    """Rectangles implied by two parallel segments at a plausible separation.

    The ends are closed at the overlap of the two projections. When the union
    of the projections is noticeably longer (one side fragmented by LSD), a
    second hypothesis closed at the union is emitted too; scoring decides.
    Every pair is tested at once, as arrays; for a pair (i, j), i < j,
    positions are measured from i's first endpoint.

    Args:
        segments (np.ndarray): (N, 4) segments.
        angle_tol_deg (float): Allowed deviation from parallel.
        sep_range_px (tuple): (min, max) perpendicular separation.
        max_len_px (float): Longest segment present. Two segments whose
            projections overlap are at most this apart along the axis, and
            the separation bounds them across it, which bounds the
            neighbour search.

    Returns:
        list[RotRect]: In order of (i, j); a pair's union hypothesis follows
        its overlap hypothesis.
    """
    seg, directions, midpoints = _segment_arrays(segments)
    count = len(seg)
    sep_min, sep_max = sep_range_px
    orders, parts = [], []
    for i, j in _neighbour_pairs(midpoints, math.hypot(sep_max, max_len_px)):
        aligned = _axial_difference_array(directions[i], directions[j]) <= angle_tol_deg
        i, j = i[aligned], j[aligned]
        theta = _mean_axis_array(directions[i], directions[j])
        ux, uy = np.cos(np.radians(theta)), np.sin(np.radians(theta))
        vx, vy = -uy, ux
        # Positions of each segment's endpoints along the shared axis (t)
        # and across it (s), relative to segment i's first endpoint.
        seg_i, seg_j = seg[i], seg[j]
        ox, oy = seg_i[:, 0], seg_i[:, 1]
        t_i0 = (seg_i[:, 0] - ox) * ux + (seg_i[:, 1] - oy) * uy
        t_i1 = (seg_i[:, 2] - ox) * ux + (seg_i[:, 3] - oy) * uy
        t_j0 = (seg_j[:, 0] - ox) * ux + (seg_j[:, 1] - oy) * uy
        t_j1 = (seg_j[:, 2] - ox) * ux + (seg_j[:, 3] - oy) * uy
        lo_i, hi_i = np.minimum(t_i0, t_i1), np.maximum(t_i0, t_i1)
        lo_j, hi_j = np.minimum(t_j0, t_j1), np.maximum(t_j0, t_j1)
        s_i = ((seg_i[:, 0] + seg_i[:, 2]) * 0.5 - ox) * vx + ((seg_i[:, 1] + seg_i[:, 3]) * 0.5 - oy) * vy
        s_j = ((seg_j[:, 0] + seg_j[:, 2]) * 0.5 - ox) * vx + ((seg_j[:, 1] + seg_j[:, 3]) * 0.5 - oy) * vy
        separation = np.abs(s_j - s_i)
        overlap_lo = np.maximum(lo_i, lo_j)
        overlap_hi = np.minimum(hi_i, hi_j)
        overlap = overlap_hi - overlap_lo
        shorter = np.minimum(hi_i - lo_i, hi_j - lo_j)
        keep = ((separation >= sep_min) & (separation <= sep_max)
                & (shorter > 0) & (overlap >= 0.5 * shorter))
        union_lo = np.minimum(lo_i, lo_j)
        union_hi = np.maximum(hi_i, hi_j)
        s_mid = (s_i + s_j) * 0.5
        union = keep & ((union_hi - union_lo) > 1.15 * overlap)
        pair_order = i.astype(np.int64) * count + j
        for mask, lo, hi, kind in ((keep, overlap_lo, overlap_hi, 0), (union, union_lo, union_hi, 1)):
            t_mid = (lo[mask] + hi[mask]) * 0.5
            cx = ox[mask] + t_mid * ux[mask] + s_mid[mask] * vx[mask]
            cy = oy[mask] + t_mid * uy[mask] + s_mid[mask] * vy[mask]
            orders.append(pair_order[mask] * 2 + kind)
            parts.append((cx, cy, hi[mask] - lo[mask], separation[mask], theta[mask]))
    if not parts:
        return []
    return _rects_from_arrays(np.concatenate(orders), *(np.concatenate(column) for column in zip(*parts)))


def _point_in_rect(x, y, rect):
    """True when (x, y) lies inside ``rect``."""
    theta = math.radians(rect.angle_deg)
    dx = x - rect.cx
    dy = y - rect.cy
    along = dx * math.cos(theta) + dy * math.sin(theta)
    across = -dx * math.sin(theta) + dy * math.cos(theta)
    return abs(along) <= rect.length * 0.5 and abs(across) <= rect.width * 0.5


def boxiness_hypotheses(boxiness, theta_deg, mag, ang, min_boxiness, nms_radius_px, window_px,
                        decimation, angle_tol_deg, existing=None, max_peaks=200, side_range_px=None):
    """Rectangles fitted at boxiness peaks that no detection covers.

    Covers blur and low contrast, where LSD fragments the edges but the two
    perpendicular gradient families are still there. At each peak a
    rectangle at the window's dominant orientation is fitted to the two
    strongest edge lines of each family (see :func:`_fit_aligned_rectangle`).

    Args:
        boxiness (np.ndarray): B on the decimated grid.
        theta_deg (np.ndarray): Dominant orientation (mod 90) on the decimated grid.
        mag (np.ndarray): Full-resolution gradient magnitude.
        ang (np.ndarray): Full-resolution gradient orientation (radians).
        min_boxiness (float): Peak threshold.
        nms_radius_px (float): Peak suppression radius, full-resolution px.
        window_px (float): Side of the window ``boxiness`` was computed over,
            full-resolution px. The fit searches a window twice that side:
            B is a plateau over a target, and peaks on its rim, where the
            window holds a corner's two edge families in balance - up to
            half a window from the target's centre.
        decimation (int): Grid factor of ``boxiness``/``theta_deg``.
        angle_tol_deg (float): Orientation tolerance for contributing pixels.
        existing (list[RotRect], optional): Detections already made; peaks
            inside any of them are skipped. Pass rectangles that have been
            scored and kept - anything less selective (every raw pairing of
            two segments, say) covers most of a textured frame and vetoes
            the fallback wholesale.
        max_peaks (int): Cap on peaks examined, strongest first.
        side_range_px (tuple, optional): (shortest, longest) side a fitted
            rectangle may have. None allows any side the window holds.

    Returns:
        list[RotRect]
    """
    existing = existing or []
    radius = max(1, int(round(nms_radius_px / decimation)))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2 * radius + 1, 2 * radius + 1))
    dilated = cv2.dilate(boxiness, kernel)
    peaks = np.argwhere((boxiness >= min_boxiness) & (boxiness >= dilated))
    if len(peaks) == 0:
        return []
    order = np.argsort(-boxiness[peaks[:, 0], peaks[:, 1]])[:max_peaks]

    half = int(round(window_px))
    rects = []
    for row, col in peaks[order]:
        cx = (col + 0.5) * decimation
        cy = (row + 0.5) * decimation
        if any(_point_in_rect(cx, cy, r) for r in existing):
            continue
        theta = float(theta_deg[row, col])
        # The peak sits off the target's centre (see window_px). Each fit
        # moves the centre onto the target's; a re-centred fit settles it.
        fit = None
        for _ in range(_BOXINESS_FIT_ITERATIONS):
            fit = _fit_aligned_rectangle(mag, ang, cx, cy, half, theta, angle_tol_deg, side_range_px)
            if fit is None:
                break
            moved = math.hypot(fit[0] - cx, fit[1] - cy)
            cx, cy = fit[0], fit[1]
            if moved < 1.0:
                break
        if fit is None:
            continue
        fit_x, fit_y, side_a, side_c = fit
        # Re-centring can walk an off-target peak onto a target a line
        # hypothesis already covers.
        if any(_point_in_rect(fit_x, fit_y, r) for r in existing):
            continue
        # The window that peaked can straddle several shapes; the fitted
        # rectangle must be boxy where it actually sits, not just where the
        # search started.
        fit_row = min(boxiness.shape[0] - 1, max(0, int(fit_y // decimation)))
        fit_col = min(boxiness.shape[1] - 1, max(0, int(fit_x // decimation)))
        if boxiness[fit_row, fit_col] < min_boxiness:
            continue
        rects.append(_make_rect(fit_x, fit_y, side_a, side_c, theta))
    return rects


def _strongest_pair(profile, min_gap, max_gap, candidates=6):
    """The two peaks of a 1-D edge profile most likely to be opposite sides.

    Args:
        profile (np.ndarray): Edge weight per position.
        min_gap (float): Smallest separation allowed between the two.
        max_gap (float): Largest separation allowed.
        candidates (int): Strongest local maxima considered.

    Returns:
        tuple | None: (low position, high position), sub-bin, or None when
        no two peaks lie a plausible distance apart.
    """
    if len(profile) < 3:
        return None
    smooth = np.convolve(profile, (0.25, 0.5, 0.25), mode='same')
    interior = np.arange(1, len(smooth) - 1)
    is_peak = (smooth[interior] >= smooth[interior - 1]) & (smooth[interior] > smooth[interior + 1]) & (smooth[interior] > 0)
    peaks = interior[is_peak]
    if len(peaks) < 2:
        return None
    peaks = peaks[np.argsort(-smooth[peaks])[:candidates]]
    best = None
    for a in range(len(peaks)):
        for b in range(a + 1, len(peaks)):
            gap = abs(int(peaks[a]) - int(peaks[b]))
            if gap < min_gap or gap > max_gap:
                continue
            weight = smooth[peaks[a]] + smooth[peaks[b]]
            if best is None or weight > best[0]:
                best = (weight, min(peaks[a], peaks[b]), max(peaks[a], peaks[b]))
    if best is None:
        return None

    def _refined(index):
        # Centroid of the peak and its neighbours: an edge rarely sits on a bin centre.
        lo, hi = max(0, index - 1), min(len(smooth), index + 2)
        weights = smooth[lo:hi]
        return float(np.dot(np.arange(lo, hi), weights) / max(float(weights.sum()), 1e-9))

    return _refined(int(best[1])), _refined(int(best[2]))


def _fit_aligned_rectangle(mag, ang, cx, cy, half, theta, angle_tol_deg, side_range_px=None):
    """Fit a rectangle at orientation ``theta`` to the edges near (cx, cy).

    A rectangle at ``theta`` is two edge lines running along ``theta`` and
    two running across it. Pixels whose gradient points across ``theta``
    are summed by their position across it, giving a profile that peaks at
    the two long-side lines; pixels whose gradient points along ``theta``
    are summed by their position along it, peaking at the two end lines.
    The rectangle is bounded by the strongest plausible pair in each.

    An edge puts its whole length into one bin while noise and texture
    spread over all of them, which is what makes this usable on the frames
    the fallback exists for. Fitting to the *extent* of the strong pixels
    instead returns the window itself wherever a fifth of its pixels are
    noise that happens to be aligned.

    Returns:
        tuple | None: (centre x, centre y, side along theta, side across), or
        None when either family lacks two plausibly spaced edge lines.
    """
    height, width = mag.shape[:2]
    x0, x1 = max(0, int(cx) - half), min(width, int(cx) + half + 1)
    y0, y1 = max(0, int(cy) - half), min(height, int(cy) + half + 1)
    window_mag = mag[y0:y1, x0:x1]
    if window_mag.size == 0:
        return None
    # Noise floor of the window itself, so texture contributes nothing.
    weights = np.maximum(window_mag - 2.0 * float(np.median(window_mag)), 0.0)
    if not np.any(weights > 0):
        return None
    relative = (np.degrees(ang[y0:y1, x0:x1]) - theta) % 180.0
    gradient_along = np.minimum(relative, 180.0 - relative) <= angle_tol_deg
    gradient_across = np.abs(relative - 90.0) <= angle_tol_deg

    ux, uy = math.cos(math.radians(theta)), math.sin(math.radians(theta))
    ys, xs = np.mgrid[y0:y1, x0:x1]
    px = xs - cx
    py = ys - cy
    along = px * ux + py * uy
    across = -px * uy + py * ux
    reach = int(math.ceil(half * math.sqrt(2.0))) + 2
    bins = 2 * reach + 1

    def _profile(position, family):
        index = np.clip(np.rint(position[family]).astype(np.int64) + reach, 0, bins - 1)
        return np.bincount(index, weights=weights[family], minlength=bins)

    min_gap, max_gap = side_range_px if side_range_px is not None else (2.0, float(bins))
    ends = _strongest_pair(_profile(along, gradient_along), min_gap, max_gap)
    flanks = _strongest_pair(_profile(across, gradient_across), min_gap, max_gap)
    if ends is None or flanks is None:
        return None
    a_lo, a_hi = ends[0] - reach, ends[1] - reach
    c_lo, c_hi = flanks[0] - reach, flanks[1] - reach
    side_a = a_hi - a_lo
    side_c = c_hi - c_lo
    if side_a < 2.0 or side_c < 2.0:
        return None
    a_mid = (a_lo + a_hi) * 0.5
    c_mid = (c_lo + c_hi) * 0.5
    return cx + a_mid * ux - c_mid * uy, cy + a_mid * uy + c_mid * ux, side_a, side_c


def _aligned_edge_hits(points, normals, mag, ang, angle_tol_deg, contrast_floor):
    """Which sample points have an aligned edge within the search band.

    A point counts when, within a couple of pixels along its normal, some
    pixel has magnitude of at least ``contrast_floor`` and an orientation
    within ``angle_tol_deg`` of that normal (either polarity).

    Args:
        points (np.ndarray): (N, 2) sample positions.
        normals (np.ndarray): (N, 2) unit normals, one per point.

    Returns:
        np.ndarray: (N,) bool.
    """
    offsets = np.arange(-_EDGE_SEARCH_HALF_WIDTH, _EDGE_SEARCH_HALF_WIDTH + 1, dtype=np.float32)
    xs = points[:, 0:1] + normals[:, 0:1] * offsets[None, :]
    ys = points[:, 1:2] + normals[:, 1:2] * offsets[None, :]
    sample_mag = _sample_nearest(mag, xs, ys)
    sample_ang = np.degrees(_sample_nearest(ang, xs, ys))
    normal_deg = np.degrees(np.arctan2(normals[:, 1], normals[:, 0]))[:, None]
    diff = np.abs(((sample_ang - normal_deg + 90.0) % 180.0) - 90.0)
    return np.any((sample_mag >= contrast_floor) & (diff <= angle_tol_deg), axis=1)


def side_supports(rect, mag, ang, angle_tol_deg, contrast_floor, n_samples=64):
    """Edge support of the whole perimeter and of each side separately.

    Samples are spread over the four sides in proportion to their length;
    see :func:`_aligned_edge_hits` for what makes a sample count.

    The pooled figure alone cannot tell a rectangle from two parallel edges:
    a strip of the right width backs both long sides completely and neither
    end, and still pools to well over half. The per-side figures can.

    Returns:
        tuple: (pooled, sides) - the supported fraction of all samples, and a
        list of four per-side fractions in corner order (so sides 0 and 2
        are opposite each other, as are 1 and 3).
    """
    corners = rect_corners(rect)
    perimeter = 2.0 * (rect.length + rect.width)
    if perimeter <= 0:
        return 0.0, [0.0, 0.0, 0.0, 0.0]
    points = []
    normals = []
    counts = []
    for k in range(4):
        start = corners[k]
        end = corners[(k + 1) % 4]
        side = end - start
        side_len = float(np.hypot(side[0], side[1]))
        if side_len <= 0:
            counts.append(0)
            continue
        count = max(2, int(round(n_samples * side_len / perimeter)))
        counts.append(count)
        t = (np.arange(count, dtype=np.float32) + 0.5) / count
        points.append(start[None, :] + t[:, None] * side[None, :])
        normal = np.array([-side[1], side[0]], dtype=np.float32) / side_len
        normals.append(np.repeat(normal[None, :], count, axis=0))
    if not points:
        return 0.0, [0.0, 0.0, 0.0, 0.0]
    hit = _aligned_edge_hits(np.concatenate(points), np.concatenate(normals), mag, ang, angle_tol_deg, contrast_floor)
    sides = []
    start = 0
    for count in counts:
        sides.append(float(np.mean(hit[start:start + count])) if count else 0.0)
        start += count
    return float(np.mean(hit)), sides


def open_side_continues(rect, open_side, mag, ang, angle_tol_deg, contrast_floor, min_support=0.6):
    """True when both sides adjoining an unbacked side run on past it.

    Three backed sides and one open one is what an occluded target looks
    like - and what the *end* of anything longer looks like: a plank, a road
    marking, a box twice the size. The difference is past the open side. An
    occluded target's edges stop there; a longer object's carry straight on.

    Args:
        rect (RotRect): Hypothesis.
        open_side (int): Index (corner order, as in :func:`side_supports`)
            of the side without support.
        mag (np.ndarray): Gradient magnitude.
        ang (np.ndarray): Gradient orientation (radians).
        angle_tol_deg (float): Orientation tolerance.
        contrast_floor (float): Minimum magnitude for a sample to count.
        min_support (float): Fraction of each extension that must be backed.

    Returns:
        bool: False also when an extension leaves the frame: a target cut
        by the image edge is not evidence of anything running on.
    """
    height, width = mag.shape[:2]
    corners = rect_corners(rect)
    # (corner on the open side, the other end of the adjoining side)
    ends = (
        (corners[open_side], corners[(open_side - 1) % 4]),
        (corners[(open_side + 1) % 4], corners[(open_side + 2) % 4]),
    )
    for corner, origin in ends:
        along = corner - origin
        side_len = float(np.hypot(along[0], along[1]))
        if side_len <= 0:
            return False
        unit = along / side_len
        reach = max(3.0 * _EDGE_SEARCH_HALF_WIDTH, 0.3 * side_len)
        count = max(4, int(round(reach)))
        # Starts clear of the corner itself, where the two edges blur together.
        t = _EDGE_SEARCH_HALF_WIDTH + (np.arange(count, dtype=np.float32) + 0.5) / count * reach
        points = corner[None, :] + t[:, None] * unit[None, :]
        inside = ((points[:, 0] >= 0) & (points[:, 0] <= width - 1)
                  & (points[:, 1] >= 0) & (points[:, 1] <= height - 1))
        if not np.all(inside):
            # Clamped lookups past the border would read the frame's
            # outermost pixels, where a side cut by the edge always is.
            return False
        normal = np.array([-unit[1], unit[0]], dtype=np.float32)
        hit = _aligned_edge_hits(points, np.repeat(normal[None, :], count, axis=0), mag, ang, angle_tol_deg, contrast_floor)
        if float(np.mean(hit)) < min_support:
            return False
    return True


def edge_support(rect, mag, ang, angle_tol_deg, contrast_floor, n_samples=64):
    """Fraction of the perimeter backed by an aligned gradient, in [0, 1].

    The pooled figure of :func:`side_supports`.
    """
    return side_supports(rect, mag, ang, angle_tol_deg, contrast_floor, n_samples)[0]


def supported_side_count(sides, threshold):
    """How many of a rectangle's four sides have support of at least ``threshold``."""
    return sum(1 for value in sides if value >= threshold)


def ring_contrast_lab(lab, rect, ring_frac):
    """CIE76 colour difference between a rectangle's interior and a ring around it.

    Medians are used on both sides so a few edge or shadow pixels do not
    swing the result. Works in a local ROI so the cost is independent of
    frame size.

    Args:
        lab (np.ndarray): 8-bit OpenCV LAB image (L scaled to 0-255, a/b offset by 128).
        rect (RotRect): Rectangle to test.
        ring_frac (float): Ring width as a fraction of the short side.

    Returns:
        float: Delta E (CIE76), 0 when either region is empty.
    """
    ring_px = max(2.0, ring_frac * rect.width)
    gap_px = 1.5
    inner = RotRect(rect.cx, rect.cy, rect.length * 0.7, rect.width * 0.7, rect.angle_deg)
    gap = RotRect(rect.cx, rect.cy, rect.length + 2 * gap_px, rect.width + 2 * gap_px, rect.angle_deg)
    outer = RotRect(rect.cx, rect.cy, rect.length + 2 * (gap_px + ring_px), rect.width + 2 * (gap_px + ring_px), rect.angle_deg)
    outer_corners = rect_corners(outer)
    height, width = lab.shape[:2]
    x0 = max(0, int(math.floor(outer_corners[:, 0].min())))
    y0 = max(0, int(math.floor(outer_corners[:, 1].min())))
    x1 = min(width, int(math.ceil(outer_corners[:, 0].max())) + 1)
    y1 = min(height, int(math.ceil(outer_corners[:, 1].max())) + 1)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    roi = lab[y0:y1, x0:x1]
    offset = np.array([x0, y0], dtype=np.float32)
    shape = (y1 - y0, x1 - x0)

    def _poly_mask(r):
        mask = np.zeros(shape, dtype=np.uint8)
        cv2.fillPoly(mask, [np.rint(rect_corners(r) - offset).astype(np.int32)], 255)
        return mask

    inner_mask = _poly_mask(inner)
    ring_mask = cv2.subtract(_poly_mask(outer), _poly_mask(gap))
    inside = roi[inner_mask > 0]
    around = roi[ring_mask > 0]
    if len(inside) == 0 or len(around) == 0:
        return 0.0
    inside_median = np.median(inside.reshape(-1, 3).astype(np.float32), axis=0)
    around_median = np.median(around.reshape(-1, 3).astype(np.float32), axis=0)
    delta = inside_median - around_median
    # OpenCV stores L as L * 255 / 100; a and b are already in CIE units.
    delta[0] *= 100.0 / 255.0
    return float(np.sqrt(np.sum(delta * delta)))


def size_score(length_cm, width_cm, ranges, tolerance, slack_cm=0.0):
    """Physical-size score in [0, 1].

    1 inside the range on both sides. Outside, each side decays as a Gaussian
    in log-ratio distance to the nearest bound, with sigma log(1 + tolerance),
    so the fall-off is symmetric for too-large and too-small: a side exactly
    ``tolerance`` beyond a bound scores exp(-0.5), about 0.61.

    ``slack_cm`` is the measurement error of the fit, not operator
    tolerance. A rectangle fitted to blurred edges comes out a pixel or two
    off, so without it a target exactly at a bound measures as just outside,
    and at a tolerance of zero (where the Gaussian is a cliff) in-range
    targets are rejected.

    Args:
        length_cm (float): Long side.
        width_cm (float): Short side.
        ranges (tuple): (long_min, long_max, short_min, short_max) in cm.
        tolerance (float): Fractional slack (0.2 = 20 %).
        slack_cm (float | tuple): Measurement error added to both ends of
            each range, as one value or a (long side, short side) pair.

    Returns:
        float
    """
    long_min, long_max, short_min, short_max = ranges
    sigma = math.log(1.0 + max(tolerance, 1e-3))
    if isinstance(slack_cm, (tuple, list)):
        long_slack, short_slack = slack_cm
    else:
        long_slack = short_slack = slack_cm

    def _side(value, lo, hi, slack):
        if value <= 0:
            return 0.0
        lo = max(lo - slack, 1e-6)
        hi = hi + slack
        if lo <= value <= hi:
            return 1.0
        bound = lo if value < lo else hi
        distance = math.log(value / bound)
        return math.exp(-0.5 * (distance / sigma) ** 2)

    return _side(length_cm, long_min, long_max, long_slack) * _side(width_cm, short_min, short_max, short_slack)


def _rect_area_overlap(rect_a, rect_b):
    """Intersection area of two rotated rectangles."""
    status, points = cv2.rotatedRectangleIntersection(
        ((rect_a.cx, rect_a.cy), (rect_a.length, rect_a.width), rect_a.angle_deg),
        ((rect_b.cx, rect_b.cy), (rect_b.length, rect_b.width), rect_b.angle_deg),
    )
    if status == cv2.INTERSECT_NONE or points is None or len(points) < 3:
        return 0.0
    hull = cv2.convexHull(points)
    return float(cv2.contourArea(hull))


def rotated_nms(rects, scores, iou_thresh, containment_thresh=None, container_score_ratio=None):
    """Greedy non-maximum suppression over rotated rectangles.

    IoU alone leaves nested rectangles standing: a panel on a lid, or one
    half of a two-tone object, shares little of the *union* with the whole
    object however completely it lies inside it. ``containment_thresh``
    also drops a weaker rectangle when that fraction of the smaller of the
    two is covered by the other, so one object yields one detection.

    Which one is a second question. A crisp inner panel routinely outscores
    the object it sits on by a point or two; keeping the panel would drop
    the whole-object rectangle and then leave every *other* part of the
    object standing, since none of them overlaps the panel. With
    ``container_score_ratio`` set, a rectangle that contains a kept one and
    scores at least that fraction of it takes its place, so the detection
    is the object and its parts fall inside it.

    Args:
        rects (list[RotRect]): Candidates.
        scores (list[float]): One score per candidate.
        iou_thresh (float): Intersection-over-union at or above which the
            weaker rectangle is dropped.
        containment_thresh (float, optional): Intersection over the smaller
            rectangle's area at or above which the weaker is dropped. None
            disables the test.
        container_score_ratio (float, optional): Fraction of a kept
            rectangle's score at which a larger rectangle containing it
            replaces it. None always keeps the higher score.

    Returns:
        list[int]: Indices of kept rectangles, highest score first.
    """
    order = sorted(range(len(rects)), key=lambda k: -scores[k])
    kept = []
    for index in order:
        candidate = rects[index]
        candidate_area = candidate.length * candidate.width
        suppressed = False
        replaced = []
        for kept_index in kept:
            other = rects[kept_index]
            reach = (math.hypot(candidate.length, candidate.width) + math.hypot(other.length, other.width)) * 0.5
            if math.hypot(candidate.cx - other.cx, candidate.cy - other.cy) > reach:
                continue
            inter = _rect_area_overlap(candidate, other)
            other_area = other.length * other.width
            union = candidate_area + other_area - inter
            if union > 0 and inter / union >= iou_thresh:
                suppressed = True
                break
            smaller = min(candidate_area, other_area)
            if containment_thresh is not None and smaller > 0 and inter / smaller >= containment_thresh:
                if (container_score_ratio is not None and candidate_area > other_area
                        and scores[index] >= container_score_ratio * scores[kept_index]):
                    replaced.append(kept_index)
                    continue
                suppressed = True
                break
        if suppressed:
            continue
        if replaced:
            kept = [k for k in kept if k not in replaced]
        kept.append(index)
    kept.sort(key=lambda k: -scores[k])
    return kept
