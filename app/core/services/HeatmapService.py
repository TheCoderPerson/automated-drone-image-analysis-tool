# HeatmapService.py
# Computes and caches a 2D density heatmap of AOI positions across all images.
# Used for spatial filtering of AOIs based on detection density patterns.

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter


class HeatmapService:
    """Service for computing and querying AOI detection density heatmaps.

    Builds a normalized 2D density grid from AOI center positions across all images.
    The grid is cached and used for spatial filtering (hot zone detection) and
    visualization in the heatmap viewer dialog.

    Hot zones are ranked against the AOIs themselves, not against grid cells:
    the threshold percentile is taken over the density found at each AOI's own
    position. Most grid cells are empty and every AOI sits on a density peak,
    so a percentile over cells classed nearly every AOI as "hot" on any dataset
    short of several thousand detections. An AOI with no other detection
    nearby is never hot, whatever the threshold.
    """

    # Grid resolution presets
    GRID_LOW = 100
    GRID_MEDIUM = 200
    GRID_HIGH = 400

    # Relative margin above the single-detection density an AOI must exceed
    # to count as having a neighbour (guards the comparison against float noise).
    _ISOLATED_MARGIN = 1e-9

    def __init__(self):
        self._grid = None
        self._gridSize = 200
        self._totalAois = 0
        self._totalImages = 0
        self._skippedAois = 0
        self._lastImages = None
        # Density at each counted AOI's own position (basis of the threshold).
        self._aoiDensities = None
        # Density one detection on its own produces at its position.
        self._isolatedDensity = 0.0
        # {percentile: density threshold}; cleared whenever the grid changes.
        self._thresholdCache = {}

    def compute_heatmap(self, images, gridSize=None):
        """Compute the heatmap grid from all AOIs across all images.

        Normalizes AOI center positions to [0, 1] using each image's width/height,
        builds a 2D histogram, and applies Gaussian smoothing.

        Args:
                images: List of image dicts from the viewer (must have 'width', 'height',
                        and 'areas_of_interest' keys).
                gridSize: Number of bins per dimension. None keeps the current
                        resolution (200 until one is chosen), so a resolution
                        picked in the heatmap viewer survives later recomputes.
        """
        if gridSize is None:
            gridSize = self._gridSize
        self._gridSize = gridSize
        self._lastImages = images
        self._totalImages = 0
        self._totalAois = 0
        self._skippedAois = 0
        self._aoiDensities = None
        self._isolatedDensity = 0.0
        self._thresholdCache = {}

        normalizedPoints = []

        for image in images:
            width = image.get('width')
            height = image.get('height')
            aois = image.get('areas_of_interest', [])

            if not aois:
                continue

            self._totalImages += 1
            self._totalAois += len(aois)

            if width is None or height is None or width <= 0 or height <= 0:
                self._skippedAois += len(aois)
                continue

            for aoi in aois:
                center = aoi.get('center')
                if center is None:
                    self._skippedAois += 1
                    continue

                cx, cy = center
                normX = max(0.0, min(1.0, cx / width))
                normY = max(0.0, min(1.0, cy / height))
                normalizedPoints.append([normX, normY])

        if not normalizedPoints:
            self._grid = np.zeros((gridSize, gridSize), dtype=np.float64)
            return

        coords = np.array(normalizedPoints)
        sigma = gridSize / 60.0

        histogram, _, _ = np.histogram2d(
            coords[:, 0],
            coords[:, 1],
            bins=gridSize,
            range=[[0, 1], [0, 1]]
        )

        # Transpose: histogram2d returns (x, y) but image convention is (row, col) = (y, x)
        histogram = histogram.T

        # Zero padding (mode='constant'), not the default reflection: reflecting
        # mirrors a detection near the frame edge back onto itself, which made
        # a lone edge AOI look like it had a neighbour.
        self._grid = gaussian_filter(histogram, sigma=sigma, mode='constant', cval=0.0)

        # Density at each AOI's own cell (same binning as get_density_at).
        cols = np.minimum((coords[:, 0] * gridSize).astype(int), gridSize - 1)
        rows = np.minimum((coords[:, 1] * gridSize).astype(int), gridSize - 1)
        self._aoiDensities = self._grid[rows, cols]
        self._isolatedDensity = self._single_detection_density(sigma)

    @staticmethod
    def _single_detection_density(sigma):
        """Density a single detection, alone, produces at its own position.

        Args:
                sigma: Gaussian sigma (in grid cells) used for smoothing.

        Returns:
                Peak of the smoothing kernel for a unit impulse.
        """
        radius = int(4.0 * sigma + 0.5)
        size = 2 * radius + 1
        impulse = np.zeros((size, size), dtype=np.float64)
        impulse[radius, radius] = 1.0
        return float(gaussian_filter(impulse, sigma=sigma, mode='constant', cval=0.0)[radius, radius])

    def is_valid(self):
        """Check whether a heatmap grid has been computed.

        Returns:
                True if a valid grid exists.
        """
        return self._grid is not None

    def has_data(self):
        """Check whether the heatmap has meaningful density data.

        Returns True only if the grid was computed and at least some AOIs
        had valid dimensions and positions. Returns False if never computed
        or if all AOIs were skipped due to missing dimensions/centers.
        """
        if self._grid is None:
            return False
        if self._totalAois == 0:
            return False
        return self._skippedAois < self._totalAois

    def invalidate(self):
        """Clear the cached heatmap grid (the chosen grid resolution is kept)."""
        self._grid = None
        self._lastImages = None
        self._totalAois = 0
        self._totalImages = 0
        self._skippedAois = 0
        self._aoiDensities = None
        self._isolatedDensity = 0.0
        self._thresholdCache = {}

    def get_grid_size(self):
        """Return the grid resolution (bins per dimension) currently in use."""
        return self._gridSize

    def set_grid_size(self, gridSize):
        """Change the grid resolution, recomputing the current heatmap at it.

        Args:
                gridSize: Number of bins per dimension.
        """
        if gridSize == self._gridSize:
            return
        if self._grid is not None and self._lastImages is not None:
            self.compute_heatmap(self._lastImages, gridSize=gridSize)
        else:
            self._gridSize = gridSize

    def get_hot_zone_density(self, percentile):
        """Density a position must reach to be in a hot zone.

        Combines the percentile threshold with the lone-detection floor, so it
        is the one number the filter and the heatmap picture both act on.

        Args:
                percentile: Threshold percentile (0-100).

        Returns:
                The density value, or 0 if no grid exists.
        """
        if self._grid is None:
            return 0.0
        return max(self.get_percentile_threshold(percentile), self._neighbour_floor())

    def get_percentile_threshold(self, percentile):
        """Compute the density value at the given percentile of AOI densities.

        The percentile is taken over the density at each AOI's own position,
        so "75" means the density reached by the densest quarter of AOIs. The
        value is cached per percentile until the grid is recomputed.

        Args:
                percentile: Percentile value (0-100).

        Returns:
                The density value at the given percentile, or 0 if no grid or
                no positioned AOIs exist.
        """
        if self._grid is None or self._aoiDensities is None or len(self._aoiDensities) == 0:
            return 0.0
        key = float(max(0.0, min(100.0, percentile)))
        threshold = self._thresholdCache.get(key)
        if threshold is None:
            threshold = float(np.percentile(self._aoiDensities, key))
            self._thresholdCache[key] = threshold
        return threshold

    def _neighbour_floor(self):
        """Density an AOI must exceed to have any other detection nearby."""
        return self._isolatedDensity * (1.0 + self._ISOLATED_MARGIN)

    def get_density_at(self, center, imageWidth, imageHeight):
        """Look up the smoothed density value at a normalized AOI position.

        Args:
                center: (x, y) pixel coordinates of the AOI center.
                imageWidth: Width of the source image in pixels.
                imageHeight: Height of the source image in pixels.

        Returns:
                Density value at the position, or 0 if grid is not computed.
        """
        if self._grid is None or imageWidth <= 0 or imageHeight <= 0:
            return 0.0

        cx, cy = center
        normX = max(0.0, min(1.0, cx / imageWidth))
        normY = max(0.0, min(1.0, cy / imageHeight))

        gridSize = self._grid.shape[0]
        col = min(int(normX * gridSize), gridSize - 1)
        row = min(int(normY * gridSize), gridSize - 1)

        return float(self._grid[row, col])

    def is_in_hot_zone(self, center, imageWidth, imageHeight, percentile):
        """Check whether an AOI falls in a high-density zone.

        Args:
                center: (x, y) pixel coordinates of the AOI center.
                imageWidth: Width of the source image in pixels.
                imageHeight: Height of the source image in pixels.
                percentile: Threshold percentile (0-100).

        Returns:
                True if the density at the AOI position is at or above the
                percentile threshold and other detections lie nearby. A lone
                detection is never in a hot zone.
        """
        if self._grid is None:
            return False

        threshold = self.get_percentile_threshold(percentile)
        density = self.get_density_at(center, imageWidth, imageHeight)
        return density >= threshold and density > self._neighbour_floor()

    def generate_heatmap_image(self, gridSize=None, thresholdPercentile=None):
        """Generate a BGR heatmap image with optional threshold mask overlay.

        Args:
                gridSize: Grid resolution to use. If different from cached, recomputes.
                        Pass None to use current cached grid.
                thresholdPercentile: If provided, dims areas below the threshold.
                        Value 0-100.

        Returns:
                Tuple of (BGR image as numpy array, stats dict).
                Stats dict has 'totalImages', 'totalAois', 'skippedAois', 'gridSize'
                and 'thresholdFraction': where the hot-zone density sits between
                the lowest (0.0) and highest (1.0) density shown, or None when no
                threshold was applied.
        """
        if self._grid is None:
            # Return a blank image
            size = gridSize or 200
            blank = np.zeros((size, size, 3), dtype=np.uint8)
            stats = {
                'totalImages': 0,
                'totalAois': 0,
                'skippedAois': 0,
                'gridSize': size,
                'thresholdFraction': None
            }
            return blank, stats

        # Normalize to 0-255
        normalized = np.zeros_like(self._grid, dtype=np.uint8)
        if self._grid.max() > 0:
            cv2.normalize(self._grid, normalized, 0, 255, cv2.NORM_MINMAX, dtype=cv2.CV_8U)

        colorMapped = cv2.applyColorMap(normalized, cv2.COLORMAP_JET)

        # Apply threshold mask if specified (same rule as is_in_hot_zone, so the
        # picture shows exactly the zones the filter acts on)
        thresholdFraction = None
        if thresholdPercentile is not None:
            threshold = self.get_percentile_threshold(thresholdPercentile)
            mask = (self._grid < threshold) | (self._grid <= self._neighbour_floor())
            # Dim below-threshold areas: blend with dark gray
            dimColor = np.array([40, 40, 40], dtype=np.uint8)
            colorMapped[mask] = dimColor

            # Position of the cut-off on the colour scale, which runs from the
            # grid's lowest to its highest density.
            low = float(self._grid.min())
            span = float(self._grid.max()) - low
            if span > 0:
                fraction = (self.get_hot_zone_density(thresholdPercentile) - low) / span
                thresholdFraction = max(0.0, min(1.0, fraction))

        stats = {
            'totalImages': self._totalImages,
            'totalAois': self._totalAois,
            'skippedAois': self._skippedAois,
            'gridSize': self._gridSize,
            'thresholdFraction': thresholdFraction
        }

        return colorMapped, stats

    def get_stats(self):
        """Get statistics about the current heatmap.

        Returns:
                Dict with 'totalImages', 'totalAois', 'skippedAois', 'gridSize'.
        """
        return {
            'totalImages': self._totalImages,
            'totalAois': self._totalAois,
            'skippedAois': self._skippedAois,
            'gridSize': self._gridSize
        }
