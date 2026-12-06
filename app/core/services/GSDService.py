import numpy as np


class GSDService:
    """Service to calculate Ground Sampling Distance (GSD) and related geometry from drone imagery.

    Provides methods for computing GSD at specific pixels, average GSD,
    and ground distances accounting for camera tilt and altitude.

    Camera model: flat ground, a pinhole camera pitched ``tilt_angle`` from
    nadir, image-up pointing away from the aircraft - so on a tilted frame the
    top rows are the far edge, where a pixel covers the most ground. This is
    the convention of ``PhotogrammetryHelper.build_camera_to_ned``, which AOI
    geolocation ray-casts with. The camera frame used below has x right, y
    up and the view along -z; image rows grow downward, so a row's camera y
    is ``(cy - row)``. Taking ``(row - cy)`` mirrors the frame top to bottom.

    "GSD" here is the side of a square covering the same ground area as one
    pixel. At nadir a pixel covers the same ground in both image directions;
    on a tilted frame the step along the view (down the image) differs from
    the step across it (along a row) - 1 / cos(tilt) times longer at the
    centre, more toward the far edge, and slightly shorter near the near
    edge. The equal-area side accounts for both. compute_gsd_components
    gives the two directions separately.

    Attributes:
        pel_size: Pixel size in meters.
        focal_length: Focal length in meters.
        image: Image size as (width, height) in pixels.
        altitude: Altitude in meters.
        title_angle: Tilt angle in degrees (0 is nadir).
        principalPoint: Principal point in pixels as (x, y).
    """

    def __init__(self, focal_length, image_size, altitude, tilt_angle, sensor, principalPoint=None):
        """Initialize the GSDService with camera and flight parameters.

        Args:
            focal_length: Focal length of the camera in millimeters.
            image_size: Size of the image in pixels as (width, height).
            altitude: Altitude of the drone in meters.
            tilt_angle: Tilt angle of the camera in degrees (0 is nadir).
            sensor: Sensor size in millimeters as (width_mm, height_mm).
            principalPoint: Principal point in millimeters as (x_mm, y_mm).
                If None, defaults to image center.
        """
        sensor_mm = sensor
        self.pel_size = (sensor_mm[0] / image_size[0]) * 1e-3  # pixel size in meters
        self.focal_length = focal_length * 1e-3  # focal length in meters
        self.image = image_size
        self.altitude = altitude
        self.title_angle = tilt_angle
        if principalPoint:
            self.principalPoint = (
                (principalPoint[0] * 1e-3) / self.pel_size,
                (principalPoint[1] * 1e-3) / self.pel_size
            )
        else:
            self.principalPoint = (self.image[0] / 2, self.image[1] / 2)

    def pixel_to_ground(self, row, col, altitude_override=None):
        """Project an image point onto the level ground below the camera.

        Args:
            row: Row coordinate of the point (may be fractional).
            col: Column coordinate of the point (may be fractional).
            altitude_override (float, optional): Effective AGL altitude in
                meters to use instead of the service's default.

        Returns:
            Tuple ``(right_m, forward_m)``: the ground point's offset in
            meters from the spot directly beneath the camera, to the right
            of and ahead of it (ahead = the direction the top of the frame
            looks). None when the ray never reaches the ground - the point
            is at or above the horizon, or the altitude is negative.
        """
        tilt = np.radians(self.title_angle)
        x = (col - self.principalPoint[0]) * self.pel_size
        y = (self.principalPoint[1] - row) * self.pel_size  # camera y is up; rows grow down

        # How steeply the ray through this point descends. Rows above the
        # principal point (y > 0) look closer to the horizon on a tilted
        # frame, so they descend less and land farther away.
        down = self.focal_length * np.cos(tilt) - y * np.sin(tilt)
        if down < 1e-12:
            return None

        altitude = self.altitude if altitude_override is None else altitude_override
        scale = altitude / down
        if scale < 0:
            return None

        forward = (self.focal_length * np.sin(tilt) + y * np.cos(tilt)) * scale
        return (x * scale, forward)

    def _pixel_steps(self, row, col, altitude_override=None):
        """Ground vectors, in meters, of a one-pixel step along the row and down the column.

        Returns:
            tuple | None: (across, along) vectors, or None when the pixel does
            not see the ground.
        """
        origin = self.pixel_to_ground(row, col, altitude_override)
        across = self.pixel_to_ground(row, col + 1, altitude_override)
        along = self.pixel_to_ground(row + 1, col, altitude_override)
        if origin is None or across is None or along is None:
            return None
        origin = np.asarray(origin)
        return np.asarray(across) - origin, np.asarray(along) - origin

    def compute_gsd_components(self, row, col, altitude_override=None):
        """Ground length of a one-pixel step in each image direction at a pixel.

        Args:
            row: The row index of the pixel.
            col: The column index of the pixel.
            altitude_override (float, optional): Effective AGL altitude in meters
                to use instead of the service's default.

        Returns:
            tuple | None: (across_cm, along_cm) - a step along the image row,
            and a step down the image column - or None when the pixel does not
            see the ground. Equal at nadir (see the class docstring for a
            tilted frame).
        """
        steps = self._pixel_steps(row, col, altitude_override)
        if steps is None:
            return None
        across, along = steps
        return float(np.hypot(*across)) * 100, float(np.hypot(*along)) * 100

    def compute_gsd(self, row, col, altitude_override=None):
        """Compute the Ground Sampling Distance (GSD) at a specific image pixel.

        The side of a square covering the same ground area as the pixel (see
        the class docstring), as compute_gsd_for_all_pixels and
        compute_average_gsd define it. At nadir this is the usual GSD.

        Args:
            row: The row index of the pixel.
            col: The column index of the pixel.
            altitude_override (float, optional): Effective AGL altitude in meters
                to use instead of the service's default. Used by terrain-aware
                callers to plug in a per-pixel AGL derived from DEM data.

        Returns:
            GSD at the specified pixel in centimeters, or None when the pixel
            does not see the ground.
        """
        steps = self._pixel_steps(row, col, altitude_override)
        if steps is None:
            return None
        across, along = steps
        # Area of the parallelogram the pixel covers. Away from the centre
        # column the two steps are not square to each other on the ground.
        area = abs(across[0] * along[1] - across[1] * along[0])
        return float(np.sqrt(area)) * 100  # convert to centimeters

    def compute_ground_length(self, row1, col1, row2, col2, altitude_override=None):
        """Straight-line ground distance between two image points.

        Both points are projected onto the ground and the distance is taken
        there, so the answer is right anywhere in a tilted frame. Scaling a
        pixel count by one GSD is only right at nadir: on an oblique frame
        the same pixel count spans several times more ground near the top
        than near the bottom.

        Args:
            row1: Row coordinate of the first point (may be fractional).
            col1: Column coordinate of the first point (may be fractional).
            row2: Row coordinate of the second point (may be fractional).
            col2: Column coordinate of the second point (may be fractional).
            altitude_override (float, optional): Effective AGL altitude in
                meters to use instead of the service's default.

        Returns:
            Distance in meters, or None when either point does not see the
            ground (at or above the horizon).
        """
        g1 = self.pixel_to_ground(row1, col1, altitude_override)
        g2 = self.pixel_to_ground(row2, col2, altitude_override)
        if g1 is None or g2 is None:
            return None
        return float(np.hypot(g2[0] - g1[0], g2[1] - g1[1]))

    def compute_gsd_for_all_pixels(self):
        """Compute the GSD for all pixels in the image.

        For tilted cameras, pixel resolution differs between horizontal and
        vertical directions. Returns the geometric mean of both per row for
        an accurate average ground resolution at each pixel.

        Returns:
            2D numpy array of shape (height, width) with GSD values in centimeters.
        """
        tilt_rad = np.radians(self.title_angle)
        cos_t = np.cos(tilt_rad)
        sin_t = np.sin(tilt_rad)

        width = int(self.image[0])
        height = int(self.image[1])
        cy = self.principalPoint[1]

        rows = np.arange(height)
        y = (cy - rows) * self.pel_size  # camera y is up; rows grow down (see class docstring)

        denom = self.focal_length * cos_t - y * sin_t
        valid = denom > 1e-12
        scale = np.where(valid, self.altitude / denom, 0.0)

        # Horizontal GSD: uniform across columns for a given row
        h_gsd = self.pel_size * scale * 100  # cm

        # Vertical GSD: ground distance between adjacent rows
        ground_y = (y * cos_t + self.focal_length * sin_t) * scale
        v_gsd = np.abs(np.diff(ground_y)) * 100  # cm
        v_gsd = np.append(v_gsd, v_gsd[-1] if len(v_gsd) > 0 else h_gsd[-1])

        # Geometric mean gives the side of a square with the same area as
        # the actual rectangular ground coverage of one pixel.
        gsd_row = np.sqrt(np.abs(h_gsd) * v_gsd)

        gsd_full = np.tile(gsd_row[:, np.newaxis], (1, width))
        return gsd_full

    def compute_average_gsd(self):
        """Compute the average GSD across the entire image.

        For tilted cameras, accounts for both horizontal and vertical GSD
        variation using the geometric mean per row.

        Returns:
            The average GSD in centimeters.
        """
        tilt_rad = np.radians(self.title_angle)
        cos_t = np.cos(tilt_rad)
        sin_t = np.sin(tilt_rad)

        height = int(self.image[1])
        cy = self.principalPoint[1]

        rows = np.arange(height)
        y = (cy - rows) * self.pel_size  # camera y is up; rows grow down (see class docstring)

        denom = self.focal_length * cos_t - y * sin_t
        valid = denom > 1e-12
        if not np.any(valid):
            return None
        scale = np.where(valid, self.altitude / denom, 0.0)

        # Horizontal GSD per row
        h_gsd = self.pel_size * scale * 100  # cm

        # Vertical GSD: ground distance between adjacent rows
        ground_y = (y * cos_t + self.focal_length * sin_t) * scale
        v_gsd = np.abs(np.diff(ground_y)) * 100  # cm
        v_gsd = np.append(v_gsd, v_gsd[-1] if len(v_gsd) > 0 else h_gsd[-1])

        combined = np.sqrt(np.abs(h_gsd) * v_gsd)
        avg_gsd = np.mean(combined[valid])
        return avg_gsd

    def compute_average_gsd_between_points(self, row1, col1, row2, col2):
        """Compute the average GSD between two image points.

        Uses trapezoidal approximation: average of GSD at both endpoints.
        This is more accurate than using GSD at just one point when GSD varies
        across the image (e.g., oblique shots).

        Args:
            row1: Row coordinate of first point.
            col1: Column coordinate of first point.
            row2: Row coordinate of second point.
            col2: Column coordinate of second point.

        Returns:
            Average GSD between the two points in centimeters.
        """
        gsd1 = self.compute_gsd(row1, col1)
        gsd2 = self.compute_gsd(row2, col2)
        if gsd1 is None or gsd2 is None:
            return None
        return (gsd1 + gsd2) / 2.0

    def compute_ground_distance(self, row1, col1, row2, col2):
        """Compute the ground offset between two image points, per image axis.

        Both points are projected onto the ground (pixel_to_ground), so the
        offset is right anywhere in a tilted frame. Scaling the pixel offsets
        by a GSD is not: on a tilted frame a step down the image covers
        different ground than a step across it, and both change with the row.
        At nadir the two agree exactly.

        Args:
            row1: Row coordinate of first point (typically image center).
            col1: Column coordinate of first point (typically image center).
            row2: Row coordinate of second point (e.g., AOI center).
            col2: Column coordinate of second point (e.g., AOI center).

        Returns:
            Tuple of (ground_distance_x, ground_distance_y) in meters: the
            second point's offset to the right of the first, and toward the
            bottom of the frame (toward the aircraft), signed as the pixel
            offsets are. Its length is compute_ground_length. None when either
            point does not see the ground.
        """
        first = self.pixel_to_ground(row1, col1)
        second = self.pixel_to_ground(row2, col2)
        if first is None or second is None:
            return None
        ground_distance_x = second[0] - first[0]
        # Down the image is back toward the aircraft: the opposite of "forward".
        ground_distance_y = first[1] - second[1]

        return (ground_distance_x, ground_distance_y)
