"""
GroundScale.py - ground size of image-space lengths, by position and direction.

A nadir frame has one ground sample distance. A tilted one does not: the far
edge of the frame covers more ground per pixel than the near edge, and at any
one row a pixel covers more ground along the view direction than across it.
Using one figure for the whole frame makes a target's measured size depend on
where in the frame it lies, and the only way to still find it is to open the
size gate until it no longer gates anything.

This models the scale instead. Flat ground, a pinhole camera pitched ``tilt``
degrees from nadir, image-up pointing away from the aircraft - the convention
of ``PhotogrammetryHelper.build_camera_to_ned``, which the AOI geolocation
ray-cast is validated against. For a pixel at sensor offsets (x, y) from the
principal point, y positive toward the bottom of the image::

    D = f cos(tilt) + y sin(tilt)          depth along the optical axis, x f
    X = H x / D                            ground offset across the view
    Y = H (f sin(tilt) - y cos(tilt)) / D  ground offset along the view

so one pixel covers ``pel H / D`` across the view and ``pel H f / D^2`` along
it, and D shrinks toward the top of the frame, where the ground is farther
away. Roll is ignored, as it is by ``GSDService``.

Limit of the model: lengths are corrected, angles are not. A ground rectangle
that is neither aligned with nor square to the view direction images as a
parallelogram, off square by about 8 degrees at 30 degrees of tilt and 20 at
45. Beyond roughly 35 degrees that exceeds the default angle tolerance and
such targets are missed; finding them needs the frame rectified to the ground
plane before edges are detected, which this does not do.
"""

import math

import numpy as np


# Tilt from nadir above which rotated rectangles image too far off square
# for the default angle tolerance (see the module docstring).
SHAPE_DISTORTION_TILT_DEG = 35.0

# Below this tilt the frame is treated as nadir: the scale varies by under
# two percent across it.
_NADIR_TILT_DEG = 1.0


class GroundScale:
    """Centimetres per processed pixel, as a function of position and direction."""

    def __init__(self, uniform_gsd_cm=None, camera=None):
        """Use :meth:`uniform` or :meth:`from_camera`."""
        self._uniform = uniform_gsd_cm
        self._camera = camera

    @classmethod
    def uniform(cls, gsd_cm):
        """One ground sample distance for the whole frame (nadir, or an operator-entered GSD)."""
        return cls(uniform_gsd_cm=float(gsd_cm))

    @classmethod
    def from_camera(cls, focal_m, pel_m, altitude_m, tilt_deg, principal_px):
        """Perspective scale for a pitched camera over flat ground.

        Args:
            focal_m (float): Focal length in metres.
            pel_m (float): Size of one *processed* pixel on the sensor, metres.
            altitude_m (float): Height above the ground being photographed.
            tilt_deg (float): Camera pitch from nadir, degrees.
            principal_px (tuple): Principal point (x, y) in processed pixels.

        Returns:
            GroundScale: Perspective when the tilt is material, else uniform.
        """
        tilt = math.radians(float(tilt_deg))
        if abs(float(tilt_deg)) < _NADIR_TILT_DEG:
            return cls.uniform(100.0 * pel_m * altitude_m / (focal_m * math.cos(tilt)))
        return cls(camera={
            'focal': float(focal_m),
            'pel': float(pel_m),
            'altitude': float(altitude_m),
            'sin': math.sin(tilt),
            'cos': math.cos(tilt),
            'tilt_deg': float(tilt_deg),
            'cx': float(principal_px[0]),
            'cy': float(principal_px[1]),
        })

    @property
    def is_uniform(self):
        """True when one GSD applies to the whole frame."""
        return self._camera is None

    @property
    def tilt_deg(self):
        """Camera pitch from nadir, degrees; 0 for a uniform scale."""
        return 0.0 if self._camera is None else self._camera['tilt_deg']

    def row_gsd_cm(self, rows):
        """Across-view and along-view GSD at the centre column of ``rows``.

        Args:
            rows (array-like): Processed-pixel row coordinates.

        Returns:
            tuple: (across, along) float arrays in cm/px. Rows at or beyond
            the horizon are ``inf``.
        """
        rows = np.asarray(rows, dtype=np.float64)
        if self._camera is None:
            flat = np.full(rows.shape, self._uniform, dtype=np.float64)
            return flat, flat.copy()
        cam = self._camera
        y = (rows - cam['cy']) * cam['pel']
        depth = cam['focal'] * cam['cos'] + y * cam['sin']
        valid = depth > 1e-9
        safe = np.where(valid, depth, 1.0)
        across = np.where(valid, 100.0 * cam['pel'] * cam['altitude'] / safe, np.inf)
        along = np.where(valid, 100.0 * cam['pel'] * cam['altitude'] * cam['focal'] / (safe * safe), np.inf)
        return across, along

    def row_mean_gsd_cm(self, rows):
        """Geometric mean of the two directions at each row - the side of a
        square pixel covering the same ground - in cm/px."""
        across, along = self.row_gsd_cm(rows)
        with np.errstate(invalid='ignore'):
            return np.sqrt(across * along)

    def vector_cm(self, x_px, y_px, dx_px, dy_px):
        """Ground length of the image vector (dx, dy) placed at (x, y).

        Returns:
            float | None: Length in cm, or None when (x, y) is at or beyond
            the horizon.
        """
        if self._camera is None:
            return self._uniform * math.hypot(dx_px, dy_px)
        cam = self._camera
        x = (x_px - cam['cx']) * cam['pel']
        y = (y_px - cam['cy']) * cam['pel']
        depth = cam['focal'] * cam['cos'] + y * cam['sin']
        if depth <= 1e-9:
            return None
        # Jacobian of (X, Y) with respect to sensor (x, y), times the pixel
        # pitch. The off-diagonal term is the shear away from the centre
        # column: moving down the image also slides the ground point sideways.
        per_px = 100.0 * cam['pel'] * cam['altitude']
        across = per_px / depth
        shear = -per_px * x * cam['sin'] / (depth * depth)
        along = -per_px * cam['focal'] / (depth * depth)
        return math.hypot(across * dx_px + shear * dy_px, along * dy_px)

    def rect_size_cm(self, rect):
        """Ground size of a rotated rectangle, from the scale at its centre.

        Args:
            rect (RotRect): Rectangle in processed pixels.

        Returns:
            tuple | None: (long side, short side) of the *image* rectangle in
            cm, in that order - on a tilted frame the image's long side is
            not necessarily the longer one on the ground - or None when the
            centre is at or beyond the horizon.
        """
        if self._camera is None:
            return rect.length * self._uniform, rect.width * self._uniform
        theta = math.radians(rect.angle_deg)
        ux, uy = math.cos(theta), math.sin(theta)
        length = self.vector_cm(rect.cx, rect.cy, ux, uy)
        width = self.vector_cm(rect.cx, rect.cy, -uy, ux)
        if length is None or width is None:
            return None
        return rect.length * length, rect.width * width
