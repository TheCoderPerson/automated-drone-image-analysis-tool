# HeatmapService.py
# Computes and caches a 2D density heatmap of AOI positions across all images.
# Used for spatial filtering of AOIs based on detection density patterns.

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter


class HeatmapService:
    """Service for computing and querying AOI detection density heatmaps.

    Builds a 2D density grid from AOI centre positions (as fractions of their
    image's width and height) across all images. A "hot zone" is a frame
    position where detections repeat from image to image - lens dirt, a
    prop or skid in view, a sun glint - which the operator may want hidden
    (or shown alone).

    The grid is measured in **detections**: a lone detection peaks at 1.0,
    two at the same position at 2.0. The threshold is a percentage of the
    grid's peak, and never less than ``MIN_HOT_DENSITY``, so a position seen
    only once is never a hot zone however the slider is set. (The threshold
    used to be a percentile over every grid cell; most cells are empty, so
    any percentile below the empty fraction was 0 and every detection was
    "hot", and any above it hid almost nothing - all or nothing.)
    """

    # Grid resolution presets
    GRID_LOW = 100
    GRID_MEDIUM = 200
    GRID_HIGH = 400

    # Fewest stacked detections a hot zone can have: above one detection
    # (1.0) with room for two detections a little apart (~1.9 at two cells).
    MIN_HOT_DENSITY = 1.5

    def __init__(self):
        self._grid = None
        self._gridSize = self.GRID_MEDIUM
        self._totalAois = 0
        self._totalImages = 0
        self._skippedAois = 0
        self._lastImages = None
        self._dimensionsOf = None
        # {threshold: cutoff} for the current grid
        self._cutoffs = {}

    @staticmethod
    def _stored_dimensions(image):
        width = image.get('width')
        height = image.get('height')
        if width is None or height is None or width <= 0 or height <= 0:
            return None
        return width, height

    def compute_heatmap(self, images, gridSize=None, dimensions_of=None):
        """Compute the heatmap grid from all AOIs across all images.

        Normalizes AOI center positions to [0, 1] using each image's width/height,
        builds a 2D histogram, and applies Gaussian smoothing.

        Args:
                images: List of image dicts from the viewer (must have
                        'areas_of_interest'; 'width'/'height' unless
                        ``dimensions_of`` supplies them).
                gridSize: Number of bins per dimension. None keeps the current
                        resolution, so a resolution the operator picked in the
                        heatmap viewer survives the gallery's next rebuild.
                dimensions_of: Optional callable(image) -> (width, height) or
                        None, for images whose results never stored them.
        """
        if gridSize is not None:
            self._gridSize = int(gridSize)
        gridSize = self._gridSize
        self._lastImages = images
        self._dimensionsOf = dimensions_of
        self._cutoffs = {}
        self._totalImages = 0
        self._totalAois = 0
        self._skippedAois = 0

        normalizedPoints = []

        for image in images or []:
            aois = image.get('areas_of_interest', [])

            if not aois:
                continue

            self._totalImages += 1
            self._totalAois += len(aois)

            dims = dimensions_of(image) if dimensions_of is not None else self._stored_dimensions(image)
            if not dims:
                self._skippedAois += len(aois)
                continue
            width, height = dims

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

        # 'constant' rather than the default 'reflect': reflection folds a
        # detection near the frame edge back onto itself and would make a
        # lone detection in a corner read as up to four.
        smoothed = gaussian_filter(histogram, sigma=sigma, mode='constant')
        self._grid = smoothed / self._single_detection_peak(gridSize, sigma)

    @staticmethod
    def _single_detection_peak(gridSize, sigma):
        """Smoothed value at the cell of one isolated detection."""
        impulse = np.zeros((gridSize, gridSize), dtype=np.float64)
        impulse[gridSize // 2, gridSize // 2] = 1.0
        return float(gaussian_filter(impulse, sigma=sigma, mode='constant').max())

    def recompute(self, gridSize):
        """Rebuild the grid at a new resolution from the images last used."""
        if self._lastImages is None:
            self._gridSize = int(gridSize)
            return
        self.compute_heatmap(self._lastImages, gridSize=gridSize, dimensions_of=self._dimensionsOf)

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
        """Clear the cached heatmap grid (the chosen resolution is kept)."""
        self._grid = None
        self._lastImages = None
        self._dimensionsOf = None
        self._cutoffs = {}
        self._totalAois = 0
        self._totalImages = 0
        self._skippedAois = 0

    def get_peak_density(self):
        """Highest density on the grid, in detections (0 when there is no grid)."""
        if self._grid is None or self._grid.size == 0:
            return 0.0
        return float(self._grid.max())

    def get_threshold_cutoff(self, threshold):
        """Density a cell must reach to be a hot zone at this threshold.

        Args:
                threshold: Percentage (0-100) of the peak density.

        Returns:
                The cutoff in detections - never below ``MIN_HOT_DENSITY`` - or
                None when no grid exists. Cached per threshold: the filter asks
                once per AOI.
        """
        if self._grid is None:
            return None
        threshold = max(0.0, min(100.0, float(threshold)))
        cutoff = self._cutoffs.get(threshold)
        if cutoff is None:
            cutoff = max(self.get_peak_density() * threshold / 100.0, self.MIN_HOT_DENSITY)
            self._cutoffs[threshold] = cutoff
        return cutoff

    def has_hot_zones(self, threshold):
        """True when any grid cell reaches the cutoff for this threshold."""
        cutoff = self.get_threshold_cutoff(threshold)
        return cutoff is not None and self.get_peak_density() >= cutoff

    def get_density_at(self, center, imageWidth, imageHeight):
        """Look up the smoothed density value at a normalized AOI position.

        Args:
                center: (x, y) pixel coordinates of the AOI center.
                imageWidth: Width of the source image in pixels.
                imageHeight: Height of the source image in pixels.

        Returns:
                Density in detections at the position, or 0 if grid is not computed.
        """
        if self._grid is None or not imageWidth or not imageHeight or imageWidth <= 0 or imageHeight <= 0:
            return 0.0

        cx, cy = center
        normX = max(0.0, min(1.0, cx / imageWidth))
        normY = max(0.0, min(1.0, cy / imageHeight))

        gridSize = self._grid.shape[0]
        col = min(int(normX * gridSize), gridSize - 1)
        row = min(int(normY * gridSize), gridSize - 1)

        return float(self._grid[row, col])

    def is_in_hot_zone(self, center, imageWidth, imageHeight, threshold):
        """Check whether an AOI falls in a high-density zone.

        Args:
                center: (x, y) pixel coordinates of the AOI center.
                imageWidth: Width of the source image in pixels.
                imageHeight: Height of the source image in pixels.
                threshold: Percentage (0-100) of the peak density.

        Returns:
                True if the density at the AOI position reaches the cutoff.
        """
        cutoff = self.get_threshold_cutoff(threshold)
        if cutoff is None:
            return False
        return self.get_density_at(center, imageWidth, imageHeight) >= cutoff

    def generate_heatmap_image(self, gridSize=None, threshold=None):
        """Generate a BGR heatmap image with optional threshold mask overlay.

        Args:
                gridSize: Resolution of the blank image returned when no grid
                        exists. The computed grid is never changed here; use
                        ``recompute`` for that.
                threshold: If provided, dims areas below the hot-zone cutoff
                        for this percentage of peak density (0-100).

        Returns:
                Tuple of (BGR image as numpy array, stats dict). See ``get_stats``.
        """
        if self._grid is None:
            # Return a blank image
            size = gridSize or self._gridSize
            blank = np.zeros((size, size, 3), dtype=np.uint8)
            stats = self.get_stats()
            stats['gridSize'] = size
            return blank, stats

        # Normalize to 0-255
        normalized = np.zeros_like(self._grid, dtype=np.uint8)
        if self._grid.max() > 0:
            cv2.normalize(self._grid, normalized, 0, 255, cv2.NORM_MINMAX, dtype=cv2.CV_8U)

        colorMapped = cv2.applyColorMap(normalized, cv2.COLORMAP_JET)

        # Apply threshold mask if specified
        if threshold is not None:
            mask = self._grid < self.get_threshold_cutoff(threshold)
            # Dim below-threshold areas: blend with dark gray
            dimColor = np.array([40, 40, 40], dtype=np.uint8)
            colorMapped[mask] = dimColor

        return colorMapped, self.get_stats()

    def get_cutoff_fraction(self, threshold):
        """Where the cutoff sits on the 0-peak colour scale (0-1, clamped)."""
        peak = self.get_peak_density()
        cutoff = self.get_threshold_cutoff(threshold)
        if cutoff is None or peak <= 0:
            return 1.0
        return max(0.0, min(1.0, cutoff / peak))

    def get_stats(self):
        """Get statistics about the current heatmap.

        Returns:
                Dict with 'totalImages', 'totalAois', 'skippedAois', 'gridSize'
                and 'peakDensity' (detections at the densest position).
        """
        return {
            'totalImages': self._totalImages,
            'totalAois': self._totalAois,
            'skippedAois': self._skippedAois,
            'gridSize': self._gridSize,
            'peakDensity': self.get_peak_density(),
        }
