import logging
import numpy as np
import cv2
import math
import traceback

from algorithms.AlgorithmService import AlgorithmService, AnalysisResult
from algorithms import DetectionExpansion
from core.services.LoggerService import LoggerService

MAX_SHADES = 256
NUMBER_OF_QUANTIZED_HISTOGRAM_BINS = 26

# Bin counts are normalised to an image of this many pixels (8000 x 6000), so
# one threshold value means the same rarity whatever the image size.
REFERENCE_PIXEL_COUNT = 8000 * 6000

# Pixels counted per np.bincount call. bincount copies its input to int64
# first, so one call over a 48MP frame of uint16 bin indices held ~370MB -
# four times the indices themselves, and the peak of the whole MRMap pass.
# A block of this many pixels bounds the copy to 8MB.
COUNT_BLOCK_PIXELS = 1 << 20

SUPPORTED_COLORSPACES = ('LAB', 'RGB', 'HSV')

# Defaults for options a caller leaves out. They match the defaults the
# MRMap widget shows, so a headless run (batch CLI, a hand-written options
# dict) that names only what it wants to change behaves like the GUI.
DEFAULT_THRESHOLD = 100
DEFAULT_SEGMENTS = 1
DEFAULT_WINDOW = 5
DEFAULT_COLORSPACE = 'LAB'


def _percent_to_u8(value):
    """Clamp a 0-100 percentage to the OpenCV 0-255 uint8 range."""
    try:
        pct = float(value or 0)
    except (TypeError, ValueError):
        return 0
    pct = max(0.0, min(100.0, pct))
    return int(round(pct / 100.0 * 255.0))


def _numeric_option(options, name, default, minimum=None, integer=False):
    """Read a numeric MRMap option, tolerating the forms it is stored in.

    Options reach the service as real numbers from the GUI, but as strings
    from a results XML and from ``--option NAME=VALUE`` on the batch CLI.

    Args:
        options (dict): The algorithm options.
        name (str): Option key.
        default: Value used when the option is absent or blank.
        minimum: Smallest acceptable value, or None for no lower bound.
        integer (bool): Truncate the value to an int.

    Returns:
        int or float: The option value.

    Raises:
        ValueError: If the value is not a finite number or is below ``minimum``.
    """
    value = options.get(name)
    if value is None or value == '':
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"MRMap option '{name}' must be a number, got {value!r}") from None
    if not math.isfinite(number):
        raise ValueError(f"MRMap option '{name}' must be a finite number, got {value!r}")
    if integer or number.is_integer():
        number = int(number)
    if minimum is not None and number < minimum:
        raise ValueError(f"MRMap option '{name}' must be at least {minimum}, got {value!r}")
    return number


def _colorspace_option(options):
    """Read the MRMap colorspace option, case-insensitively.

    Raises:
        ValueError: If the value names no supported colorspace. It used to
            fall through to RGB without a word, so ``colorspace=lab`` on the
            batch CLI analyzed every image in the wrong colorspace.
    """
    value = options.get('colorspace')
    if value is None or value == '':
        return DEFAULT_COLORSPACE
    colorspace = str(value).strip().upper()
    if colorspace not in SUPPORTED_COLORSPACES:
        raise ValueError(
            f"MRMap option 'colorspace' must be one of {', '.join(SUPPORTED_COLORSPACES)}, got {value!r}"
        )
    return colorspace


class MRMapService(AlgorithmService):
    """Service that executes the MRMap algorithm for detecting rare colors in images.

    Every pixel's color is quantized into a 26x26x26 histogram. A pixel is
    flagged when its histogram bin holds fewer pixels than the threshold, and
    flagged pixels that lie within the window distance of each other are
    grouped into one detection.

    Attributes:
        segments: Number of image segments. Color rarity is judged within each
            segment, so a color only has to be rare locally to be flagged.
        threshold: Bin count below which a color is rare, expressed per
            REFERENCE_PIXEL_COUNT pixels of image.
        window_size: Largest gap, in pixels, between two flagged pixels that
            still belong to the same detection.
        colorspace: Colorspace the histogram is built in ('LAB', 'RGB' or 'HSV').
    """

    def __init__(self, identifier, min_area, max_area, aoi_radius, combine_aois, options):
        """Initialize the MRMapService with specific parameters for anomaly detection.

        Args:
            identifier (tuple[int, int, int]): RGB values for the color to highlight areas of interest.
            min_area (int): Minimum area in pixels for an object to qualify as an area of interest.
            max_area (int): Maximum area in pixels for an object to qualify as an area of interest.
            aoi_radius (int): Radius added to the minimum enclosing circle around an area of interest.
            combine_aois (bool): If True, overlapping areas of interest will be combined.
            options (dict): Additional algorithm-specific options, including 'threshold', 'segments', 'window', and 'colorspace'.
                Any of them may be omitted; the widget defaults apply.

        Raises:
            ValueError: If an option holds a value the algorithm cannot run with.
        """
        self.logger = LoggerService()
        options = options or {}
        super().__init__('MRMap', identifier, min_area, max_area, aoi_radius, combine_aois, options)
        self.segments = _numeric_option(options, 'segments', DEFAULT_SEGMENTS, minimum=1, integer=True)
        self.threshold = _numeric_option(options, 'threshold', DEFAULT_THRESHOLD)
        self.window_size = _numeric_option(options, 'window', DEFAULT_WINDOW, integer=True)
        self.colorspace = _colorspace_option(options)
        # Optional AOI expansion. All default to 0 (off) — preserves legacy behavior.
        self.threshold_expansion = int(options.get('threshold_expansion', 0) or 0)
        self.hue_expansion = int(options.get('hue_expansion', 0) or 0)
        # Floors are user-facing percentages (0-100); convert to OpenCV S/V (0-255).
        self.hue_expansion_sat_floor = _percent_to_u8(options.get('hue_expansion_sat_floor', 0))
        self.hue_expansion_val_floor = _percent_to_u8(options.get('hue_expansion_val_floor', 0))

    def process_image(self, img, full_path, input_dir, output_dir):
        """Process a single image using the MR Map algorithm.

        Analyzes image using histogram-based bin counting to identify rare
        color combinations. Adds confidence scores based on bin count rarity.

        Args:
            img: The image to be processed as numpy array.
            full_path: The path to the image being analyzed.
            input_dir: The base input folder.
            output_dir: The base output folder.

        Returns:
            AnalysisResult containing the processed image path, list of areas
            of interest, base contour count, and error message if any.
        """
        try:
            height, width = img.shape[:2]

            # Convert to selected colorspace
            if self.colorspace == 'HSV':
                img_converted = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
            elif self.colorspace == 'LAB':
                img_converted = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
            else:  # RGB
                img_converted = img

            hist = Histogram(img_converted, self.colorspace)
            # Every later stage reads the fused bin index, not the pixels, so
            # the converted copy (a full extra frame for LAB/HSV) can go now
            # rather than sit in memory through clustering.
            hist.release_image()
            del img_converted

            # Adjust counts based on image size
            scale = REFERENCE_PIXEL_COUNT / (width * height)
            bin_counts = BinCountTable.build(hist, *self._segment_grid(height, width), scale)
            anomaly_limit = self._anomaly_limit(scale)

            # Identify anomalous pixels
            pixel_anom = bin_counts.mask_below(anomaly_limit)

            mask, clusters = self._getMRMapsContours(pixel_anom)
            del pixel_anom

            areas_of_interest, base_contour_count = self._build_aois_from_clusters(clusters, img.shape)

            # Confidence scores run on the *original* detection so rarity reflects
            # the anomaly itself, not pixels added by expansion.
            if areas_of_interest:
                areas_of_interest = self._add_confidence_scores(areas_of_interest, bin_counts, anomaly_limit)

            # Optional threshold / hue expansion is display only: it grows each
            # detection towards the whole object (a shirt rather than the few
            # pixels on it that were rare enough to detect) in the saved mask,
            # which is what the viewer highlights. The AOIs - count, pixels,
            # area, position, confidence - stay exactly as detected, so the
            # area filters and everything downstream see the detection.
            if areas_of_interest and (self.threshold_expansion > 0 or self.hue_expansion > 0):
                expanded_bin_mask = None
                if self.threshold_expansion > 0:
                    # Never below the detection limit itself, so the expanded
                    # set always contains the pixels it grows from.
                    expanded_limit = max(self.threshold + self.threshold_expansion, anomaly_limit)
                    expanded_bin_mask = bin_counts.mask_below(expanded_limit)

                hsv_img = None
                if self.hue_expansion > 0:
                    hsv_img = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

                mask = cv2.bitwise_or(mask, self._apply_expansion(
                    areas_of_interest, img.shape, expanded_bin_mask, hsv_img
                ))

            output_path = self._construct_output_path(full_path, input_dir, output_dir)

            # Store mask instead of duplicating image
            mask_path = None
            if areas_of_interest:
                mask_path = self.store_mask(full_path, output_path, mask)

            return AnalysisResult(full_path, mask_path, output_dir, areas_of_interest, base_contour_count)

        except Exception as e:
            # LoggerService.error appends sys.exc_info()'s traceback itself
            # when called from inside an except block, so naming the
            # algorithm and the file here is the whole of CLAUDE.md 2.4:
            # a bare str(e) in the results XML says a frame failed but not
            # which frame or which algorithm.
            self.logger.error(f"MRMap failed for {full_path}: {e}")
            return AnalysisResult(full_path, error_message=str(e))

    def _segment_grid(self, height, width):
        """Rows and columns of the segment grid for an image of this size.

        Uses the same grid as AlgorithmService.split_image, capped so no
        segment is narrower than one pixel.

        Returns:
            tuple[int, int]: (rows, cols).
        """
        rows, cols = self._get_rows_cols_from_segments(self.segments)
        return max(1, min(rows, height)), max(1, min(cols, width))

    def _anomaly_limit(self, scale):
        """Normalised bin count below which a pixel is anomalous.

        This is the threshold, floored at two pixels' worth of normalised
        count. A bin never holds fewer than one pixel and one pixel counts
        as ``scale``, so on an image small enough that ``scale`` reaches the
        threshold nothing could ever be flagged: MRMap reported "no areas of
        interest" for every image, at every low threshold, with no
        indication why (12MP processed at 25% needed a threshold above 64).
        With the floor, a color found in exactly one pixel is always
        flagged. Thresholds that already detected something are unaffected:
        the floor only applies where the threshold would admit at most that
        same single-pixel bin.

        Args:
            scale (float): REFERENCE_PIXEL_COUNT divided by the image's pixel count.

        Returns:
            float: The limit, in the same normalised units as the threshold.
        """
        return max(self.threshold, 2.0 * scale)

    def _getADIATContours(self, pixel_anom):
        """Get contours from pixel anomaly mask using standard method.

        Args:
            pixel_anom: Boolean array indicating anomalous pixels.

        Returns:
            List of contours from cv2.findContours.
        """
        mask = pixel_anom.astype(np.uint8) * 255
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        return contours

    def _getMRMapsContours(self, pixel_anom):
        """Build detection mask and cluster list from a pixel anomaly mask.

        Anomalous pixels within the window distance of each other are grouped
        into components (see _label_window_components). Components smaller
        than min_area (original-image pixels) are dropped. Each remaining
        component, taken in the order a row-by-row scan first meets it, is
        merged into the first existing cluster whose bounding rectangle it
        overlaps, or starts a new cluster. The returned mask contains only the actual flagged
        pixels of valid clusters - not filled bounding rectangles.

        Args:
            pixel_anom: Boolean array indicating anomalous pixels.

        Returns:
            Tuple of (mask, clusters) where mask is a uint8 mask (255 on
            actual flagged pixels of valid clusters) and clusters is a list
            of dicts: {'rect': [xmin, ymin, xmax, ymax], 'pixels': (N, 2)
            int array of (x, y)}.
        """
        ys, xs = np.nonzero(pixel_anom)  # row-major: sorted by y, then x
        if xs.size == 0:
            return np.zeros(pixel_anom.shape, dtype=np.uint8), []

        labels = self._label_window_components(pixel_anom, ys, xs)
        # Allocated only now: labelling holds a full-frame label image, the
        # largest buffer of the pass, and this frame need not coexist with it
        mask = np.zeros(pixel_anom.shape, dtype=np.uint8)

        # component[i] indexes pixel i's component; first_seen is where a
        # row-major scan first meets each component.
        _, first_seen, component, counts = np.unique(
            labels, return_index=True, return_inverse=True, return_counts=True)

        # Pixels grouped by component (row-major order kept within each), so
        # every component is one contiguous run and its bounds are reductions.
        by_component = np.argsort(component, kind='stable')
        xs_grouped = xs[by_component]
        ys_grouped = ys[by_component]
        starts = np.concatenate(([0], np.cumsum(counts)[:-1]))
        x_min = np.minimum.reduceat(xs_grouped, starts)
        x_max = np.maximum.reduceat(xs_grouped, starts)
        y_min = ys_grouped[starts]
        y_max = ys_grouped[starts + counts - 1]

        scan_order = np.argsort(first_seen)
        # Min Area is in original-image pixels at every Processing Resolution
        valid = scan_order[self.area_at_original_resolution(counts[scan_order]) >= self.min_area]

        # Merge by bounding rectangle, in scan order. `rects` holds the
        # clusters built so far; `members` the components each one absorbed.
        rects = np.empty((len(valid), 4), dtype=np.int64)
        members = []
        for comp in valid:
            rect = (x_min[comp], y_min[comp], x_max[comp], y_max[comp])
            target = self._first_overlapping(rects[:len(members)], rect)
            if target is None:
                rects[len(members)] = rect
                members.append([comp])
            else:
                existing = rects[target]
                rects[target] = (min(existing[0], rect[0]), min(existing[1], rect[1]),
                                 max(existing[2], rect[2]), max(existing[3], rect[3]))
                members[target].append(comp)

        clusters = []
        for rect, comps in zip(rects, members):
            runs = [slice(starts[comp], starts[comp] + counts[comp]) for comp in comps]
            pixels = np.stack([
                np.concatenate([xs_grouped[run] for run in runs]),
                np.concatenate([ys_grouped[run] for run in runs]),
            ], axis=1)
            # Mark only the actual flagged pixels in the mask (not rectangles)
            mask[pixels[:, 1], pixels[:, 0]] = 255
            clusters.append({'rect': [int(v) for v in rect], 'pixels': pixels})

        return mask, clusters

    def _label_window_components(self, pixel_anom, ys, xs):
        """Label each anomalous pixel with its window-connected component.

        Two anomalous pixels are linked when they are at most window_size
        apart on both axes, and a component is everything reachable through
        such links.

        Growing every pixel into a window_size x window_size block makes two
        blocks touch or overlap exactly when their pixels are linked, so the
        components fall out of one dilation and one 8-connected labelling.
        This replaced a per-pixel breadth-first search in pure Python that
        dominated MRMap's run time on images with many flagged pixels.

        Args:
            pixel_anom: Boolean array indicating anomalous pixels.
            ys, xs: Coordinates of the anomalous pixels.

        Returns:
            numpy.ndarray: One component label per (ys, xs) pixel.
        """
        window = int(self.window_size)
        if window < 1:
            # No linking distance: every pixel is its own component
            return np.arange(xs.size)

        flagged = np.ascontiguousarray(pixel_anom, dtype=bool).view(np.uint8)
        # anchor (0, 0): each block extends up and left from its pixel. The
        # block clipped by the frame edge still contains the pixel itself,
        # so linking is unaffected at the borders.
        blocks = cv2.dilate(flagged, np.ones((window, window), np.uint8), anchor=(0, 0))
        _, labels = cv2.connectedComponents(blocks, connectivity=8)
        return labels[ys, xs]

    @staticmethod
    def _first_overlapping(rects, rect):
        """Index of the first rectangle that overlaps ``rect``.

        Rectangles are inclusive [min_x, min_y, max_x, max_y], so two that
        merely share an edge pixel overlap.

        Args:
            rects: (N, 4) array of rectangles.
            rect: Rectangle to test against them.

        Returns:
            int or None: Index into ``rects``, or None when none overlaps.
        """
        if len(rects) == 0:
            return None
        overlaps = (
            (rects[:, 2] >= rect[0]) &  # their right reaches our left
            (rects[:, 0] <= rect[2]) &  # their left reaches our right
            (rects[:, 3] >= rect[1]) &  # their bottom reaches our top
            (rects[:, 1] <= rect[3])    # their top reaches our bottom
        )
        if not overlaps.any():
            return None
        return int(overlaps.argmax())

    def _build_aois_from_clusters(self, clusters, img_shape):
        """Build AOI dictionaries directly from pixel clusters.

        Replaces the generic contour-based identify_areas_of_interest for
        MRMap so that AOI geometry and detected_pixels are driven by the
        actual flagged pixels rather than filled bounding rectangles. Each
        cluster becomes exactly one AOI (before optional circle-based
        combining).

        Args:
            clusters: List of cluster dicts from _getMRMapsContours.
                Each has 'rect' and 'pixels' keys.
            img_shape: Shape of the processing-resolution image (H, W[, C]).

        Returns:
            Tuple of (areas_of_interest, base_contour_count). Returns
            (None, None) when no clusters pass filtering, mirroring
            AlgorithmService.identify_areas_of_interest behavior.
        """
        if not clusters:
            return None, None

        height, width = int(img_shape[0]), int(img_shape[1])

        # Build a mask of all actual-flagged pixels — used later for
        # bitwise_and intersection when combine_aois merges AOIs.
        original_pixels_mask = np.zeros((height, width), dtype=np.uint8)

        base_aois = []
        temp_mask = np.zeros((height, width), dtype=np.uint8)

        for cluster in clusters:
            pixels = cluster['pixels']
            area = len(pixels)
            if not self.area_within_limits(area):
                continue

            coords = np.asarray(pixels)  # shape (N, 2), columns are (x, y)
            original_pixels_mask[coords[:, 1], coords[:, 0]] = 255

            # minEnclosingCircle expects a contour-like (N, 1, 2) array
            contour_pts = coords.reshape(-1, 1, 2).astype(np.int32)
            (cx, cy), radius = cv2.minEnclosingCircle(contour_pts)
            center = (int(cx), int(cy))
            radius = self.padded_circle_radius(radius)

            xmin, ymin, xmax, ymax = (int(v) for v in cluster['rect'])
            contour_rect = [[xmin, ymin], [xmax, ymin], [xmax, ymax], [xmin, ymax]]

            base_aois.append({
                'center': center,
                'radius': radius,
                'area': area,
                'contour': contour_rect,
                'detected_pixels': coords.tolist(),
            })

            # Stamp the expanded circle onto temp_mask for the optional
            # combine_aois pass below.
            cv2.circle(temp_mask, center, self.drawable_radius(radius), 255, -1)

        if not base_aois:
            return None, None

        base_contour_count = len(base_aois)

        if not self.combine_aois:
            base_aois.sort(key=lambda item: (item['center'][1], item['center'][0]))
            return base_aois, base_contour_count

        # combine_aois: iteratively stamp circles onto temp_mask until the
        # number of external contours stabilizes, then build merged AOIs.
        combined_contours, _ = cv2.findContours(temp_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        while True:
            for cnt in combined_contours:
                (mx, my), mradius = cv2.minEnclosingCircle(cnt)
                cv2.circle(temp_mask, (int(mx), int(my)), self.drawable_radius(self.circle_radius(mradius)), 255, -1)
            next_contours, _ = cv2.findContours(temp_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            if len(next_contours) == len(combined_contours):
                combined_contours = next_contours
                break
            combined_contours = next_contours

        combined_aois = []
        for cnt in combined_contours:
            # Rasterize each region into a mask of just its bounding rect. A
            # full-frame mask, intersection and scan per region made this
            # pass O(regions x image area): ~0.1s per AOI on 48MP imagery,
            # enough to run a busy image into the per-image timeout.
            bx, by, bw, bh = cv2.boundingRect(cnt)
            region_mask = np.zeros((bh, bw), dtype=np.uint8)
            cv2.drawContours(region_mask, [cnt], -1, 255, thickness=-1, offset=(-bx, -by))

            # Intersect the combined region with the actual flagged pixels
            # so detected_pixels and area reflect true anomalies only.
            aoi_pixels_mask = cv2.bitwise_and(
                original_pixels_mask[by:by + bh, bx:bx + bw], region_mask
            )
            ys, xs = np.nonzero(aoi_pixels_mask)
            if len(xs) == 0:
                continue
            xs = xs + bx
            ys = ys + by
            aoi_pixels = np.stack([xs, ys], axis=1)

            (cx, cy), radius = cv2.minEnclosingCircle(cnt)
            center = (int(cx), int(cy))
            radius = self.merged_circle_radius(
                cnt, center, radius, [(aoi['center'], aoi['radius']) for aoi in base_aois])

            xmin, ymin = int(xs.min()), int(ys.min())
            xmax, ymax = int(xs.max()), int(ys.max())
            contour_rect = [[xmin, ymin], [xmax, ymin], [xmax, ymax], [xmin, ymax]]

            combined_aois.append({
                'center': center,
                'radius': radius,
                'area': int(len(aoi_pixels)),
                'contour': contour_rect,
                'detected_pixels': aoi_pixels.tolist(),
            })

        combined_aois.sort(key=lambda item: (item['center'][1], item['center'][0]))
        return combined_aois, base_contour_count

    def _apply_expansion(self, areas_of_interest, img_shape, expanded_bin_mask, hsv_img):
        """Compute the display-only threshold and/or hue expansion of each AOI.

        Threshold expansion (MRMap-specific): per AOI, expand to all pixels
        inside the cluster rectangle that pass bin_counts < threshold+expansion,
        then flood to connected pixels meeting that criterion outside the rect.
        Safety-capped per AOI: a flood past the cap keeps the in-rectangle
        pixels only.

        Hue expansion: circular mean hue of the original detected pixels is
        the reference. Any pixel within +/- hue_expansion of that mean
        (circular distance) reachable by 8-connected flood from the current
        selection is added. Safety-capped per AOI.

        The AOIs are not modified: the expansion is for display only.

        Args:
            areas_of_interest: List of AOIs to expand from (read only).
            img_shape: (H, W[, C]) of processing image.
            expanded_bin_mask: Global bool mask for threshold expansion, or None.
            hsv_img: HxWx3 HSV image for hue expansion, or None.

        Returns:
            numpy.ndarray: uint8 mask, 255 on every expanded pixel across all AOIs.
        """
        h, w = int(img_shape[0]), int(img_shape[1])
        combined_mask = np.zeros((h, w), dtype=np.uint8)

        for aoi in areas_of_interest:
            original_pixels = aoi.get('detected_pixels') or []
            if not original_pixels:
                continue

            coords = np.asarray(original_pixels, dtype=np.int32)

            # Derive cluster rect from the stored contour corners. MRMap stores
            # the axis-aligned cluster rectangle as 4 corner points.
            contour = aoi.get('contour') or []
            if contour:
                xs = [int(p[0]) for p in contour]
                ys = [int(p[1]) for p in contour]
                cluster_rect = [min(xs), min(ys), max(xs), max(ys)]
            else:
                cluster_rect = [
                    int(coords[:, 0].min()), int(coords[:, 1].min()),
                    int(coords[:, 0].max()), int(coords[:, 1].max()),
                ]

            selected_roi, origin = self._expand_single_aoi(
                aoi, coords, cluster_rect, expanded_bin_mask, hsv_img, h, w
            )
            if selected_roi is None:
                continue
            x0, y0 = origin

            roi_view = combined_mask[y0:y0 + selected_roi.shape[0], x0:x0 + selected_roi.shape[1]]
            roi_view[selected_roi] = 255

        return combined_mask

    def _expand_single_aoi(self, aoi, coords, cluster_rect, expanded_bin_mask, hsv_img, h, w):
        """Run both expansion stages for one AOI inside a bounded window.

        Every stage used to run on full-frame arrays per AOI (a full-frame hue
        mask, two full-frame connected-component floods, full-frame commits),
        which made expansion cost ~1.4s per AOI on 48MP imagery - the dominant
        cost of an MRMap batch with many small detections.

        The flood is computed inside a window around the cluster rect instead.
        A flood confined to the window (not touching a border that has more
        image beyond it) is exactly the global flood, because any pixel
        connected from the seed must be reached through the border. If the
        result does touch such a border, the window grows and the stages
        re-run; the pathological worst case degrades to the old full-frame
        behavior. A safety-cap overflow inside the window implies overflow
        globally (the window flood is a subset of the global flood), so cap
        decisions are exact too - for the threshold flood and the hue flood
        alike.

        Args:
            aoi (dict): The AOI being expanded (used for logging only).
            coords (np.ndarray): (N, 2) original detected pixels as (x, y).
            cluster_rect (list): [xmin, ymin, xmax, ymax] cluster rectangle.
            expanded_bin_mask: Full-frame bool mask for threshold expansion, or None.
            hsv_img: Full-frame HSV image for hue expansion, or None.
            h, w (int): Full-frame dimensions.

        Returns:
            tuple: (selected_roi bool mask, (x0, y0) window origin), or
            (None, None) when there is nothing to expand.
        """
        xmin, ymin, xmax, ymax = (int(v) for v in cluster_rect)
        safety_cap = DetectionExpansion.compute_safety_cap(cluster_rect)

        # Precompute the hue reference once; it depends only on the seeds.
        mean_hue = None
        if hsv_img is not None and self.hue_expansion > 0:
            seed_hues = hsv_img[coords[:, 1], coords[:, 0], 0]
            mean_hue = DetectionExpansion.circular_mean_hue(seed_hues)

        # Window sized so the safety cap usually resolves without regrowth
        margin = max(128, xmax - xmin + 1, ymax - ymin + 1)
        # The cap can be hit again each time the window regrows; say it once
        threshold_cap_logged = False
        while True:
            x0, y0 = max(0, xmin - margin), max(0, ymin - margin)
            x1, y1 = min(w, xmax + 1 + margin), min(h, ymax + 1 + margin)
            roi_shape = (y1 - y0, x1 - x0)

            seed_roi = np.zeros(roi_shape, dtype=bool)
            seed_roi[coords[:, 1] - y0, coords[:, 0] - x0] = True

            # Stage 1: threshold expansion (MRMap only).
            selected = seed_roi
            if expanded_bin_mask is not None:
                rect_roi = [xmin - x0, ymin - y0, xmax - x0, ymax - y0]
                threshold_selected, threshold_cap_hit = DetectionExpansion.expand_threshold_mrmap(
                    expanded_bin_mask[y0:y1, x0:x1], rect_roi, roi_shape, safety_cap
                )
                if threshold_cap_hit and not threshold_cap_logged:
                    # Past the cap the flood is following a whole surface
                    # (a roof, a road, water), not the object; what comes
                    # back is the in-rectangle selection alone.
                    self.logger.warning(
                        f"MRMap threshold expansion cap hit for AOI at {aoi.get('center')}; "
                        "keeping the in-rectangle selection only."
                    )
                    threshold_cap_logged = True
                selected = seed_roi | threshold_selected

            # Stage 2: hue expansion. Reference = circular mean of *original*
            # detected pixel hues.
            if mean_hue is not None:
                hue_ok = DetectionExpansion.hue_distance_mask(
                    hsv_img[y0:y1, x0:x1], mean_hue, self.hue_expansion,
                    sat_floor=self.hue_expansion_sat_floor,
                    val_floor=self.hue_expansion_val_floor,
                )
                flooded, cap_hit = DetectionExpansion.expand_hue_flood(selected, hue_ok, safety_cap)
                if cap_hit:
                    # Exceeding the cap inside the window means the global
                    # flood exceeds it too; keep the pre-hue selection, but it
                    # must still be window-exact before we accept it
                    self.logger.warning(
                        f"MRMap hue expansion cap hit for AOI at {aoi.get('center')}; keeping pre-hue selection."
                    )
                else:
                    selected = flooded

            # The result is exact unless it touches a window border with more
            # image beyond it - then connectivity may continue outside
            touches_open_border = (
                (y0 > 0 and selected[0, :].any())
                or (y1 < h and selected[-1, :].any())
                or (x0 > 0 and selected[:, 0].any())
                or (x1 < w and selected[:, -1].any())
            )
            if not touches_open_border:
                return selected, (x0, y0)
            if x0 == 0 and y0 == 0 and x1 == w and y1 == h:
                # Full frame: nothing beyond the border, result is final
                return selected, (x0, y0)
            margin *= 4

    def _add_confidence_scores(self, areas_of_interest, bin_counts, anomaly_limit):
        """Add confidence scores to AOIs based on histogram bin counts (rarity scores).

        Lower bin count = rarer color = higher confidence. The score places
        the AOI's mean bin count between the two ends of what a detection
        can be: a color found in a single pixel (the rarest there is) scores
        100, a color that only just falls below the anomaly limit scores 0.

        Both ends are fixed by the settings, not by the other detections in
        the image, so scores are comparable between images of one run. They
        used to be min-max normalised over each image's own detected pixels,
        which ranked AOIs within an image and nothing more: the only
        detection in an image scored 0 however rare it was, and sorting a
        gallery by confidence compared numbers from unrelated scales.

        Args:
            areas_of_interest: List of AOI dictionaries.
            bin_counts (BinCountTable): Normalised bin counts for the image.
            anomaly_limit (float): Bin count below which a pixel is anomalous.

        Returns:
            List of AOIs with added confidence scores.
        """
        # The lowest count a pixel can have: its own bin holding it alone.
        # The anomaly limit is never less than twice that (see _anomaly_limit).
        rarest = bin_counts.scale
        span = anomaly_limit - rarest

        for aoi in areas_of_interest:
            detected_pixels = aoi.get('detected_pixels', [])
            # NOTE: detected_pixels are in PROCESSING resolution (same as bin_counts)
            # No transformation needed - coordinates are already at processing resolution
            xs, ys = self._extract_valid_coordinates(detected_pixels, bin_counts.shape)

            if xs is not None:
                # Calculate mean bin count for this AOI
                mean_bin_count = float(np.mean(bin_counts.counts_at(xs, ys)))

                # 0-100 scale (INVERTED: lower bin count = rarer = higher confidence)
                score = (anomaly_limit - mean_bin_count) / span * 100.0

                # Add confidence fields to AOI
                aoi['confidence'] = round(min(100.0, max(0.0, score)), 1)
                aoi['score_type'] = 'rarity'
                aoi['raw_score'] = round(mean_bin_count, 3)
                aoi['score_method'] = 'mean'
            else:
                # No detected pixels, or none fell within bounds: set low confidence
                aoi['confidence'] = 0.0
                aoi['score_type'] = 'rarity'
                aoi['raw_score'] = 0.0
                aoi['score_method'] = 'mean'

        return areas_of_interest


class BinCountTable:
    """Size-normalised histogram bin counts, looked up per pixel on demand.

    The image is divided into a grid of segments and each segment has its
    own table of bin counts, so how rare a color is depends on the segment a
    pixel lies in. A single segment covers the whole image.

    Holding one small table per segment plus the image's fused bin index
    replaces a full-frame float64 array of per-pixel counts (and a second
    one for the normalised copy): ~770MB of the ~970MB an MRMap pass over a
    48MP image added to the process, per worker.

    Attributes:
        shape: (height, width) of the image the counts describe.
        scale: Normalisation applied to raw pixel counts - which makes it
            the count of a color found in exactly one pixel, the lowest any
            pixel can have.
    """

    def __init__(self, fused, tables, row_height, col_width, cols, scale):
        """
        Args:
            fused: (H, W) fused bin index of every pixel (see Histogram).
            tables: (segments, bins) normalised bin counts, one row per
                segment, segments numbered row by row.
            row_height: Height of a segment in pixels.
            col_width: Width of a segment in pixels.
            cols: Number of segment columns.
            scale: Normalisation that was applied to the raw pixel counts.
        """
        self._fused = fused
        self._tables = np.asarray(tables, dtype=np.float64)
        self._row_height = int(row_height)
        self._col_width = int(col_width)
        self._cols = int(cols)
        self.shape = fused.shape[:2]
        self.scale = float(scale)

    @classmethod
    def build(cls, hist, rows, cols, scale):
        """Count the bins of each segment of a histogram's image.

        Counts are multiplied by ``scale`` - the whole image's, in every
        segment - so the threshold keeps one meaning however the image is
        divided: a color is rare when fewer than that many (normalised)
        pixels of it lie in the pixel's segment. A segment never holds more
        of a color than the whole image does, so dividing the image can only
        add flagged pixels to what the undivided image flags, never remove
        any.

        Args:
            hist (Histogram): Histogram of the image.
            rows, cols (int): Segment grid.
            scale (float): Normalisation applied to raw pixel counts.

        Returns:
            BinCountTable
        """
        fused = hist.fused_index
        height, width = fused.shape[:2]
        row_height = math.ceil(height / rows)
        col_width = math.ceil(width / cols)

        if rows == 1 and cols == 1:
            # The histogram already counted the whole image
            tables = hist.q_histogram.reshape(1, -1) * scale
        else:
            tables = np.empty((rows * cols, hist.q_histogram.size), dtype=np.float64)
            for row in range(rows):
                for col in range(cols):
                    region = fused[row * row_height:(row + 1) * row_height,
                                   col * col_width:(col + 1) * col_width]
                    tables[row * cols + col] = hist.count_bins(region) * scale

        return cls(fused, tables, row_height, col_width, cols, scale)

    def mask_below(self, limit):
        """Pixels whose bin count, within their segment, is below ``limit``.

        Args:
            limit (float): Normalised bin count.

        Returns:
            numpy.ndarray: (H, W) bool mask.
        """
        # A pixel's own bin holds at least that pixel, so no count looked up
        # here is ever zero and "below limit" is the whole test.
        rare = self._tables < limit
        if len(rare) == 1:
            return rare[0][self._fused]

        mask = np.empty(self.shape, dtype=bool)
        for index, rare_bins in enumerate(rare):
            row, col = divmod(index, self._cols)
            ys = slice(row * self._row_height, (row + 1) * self._row_height)
            xs = slice(col * self._col_width, (col + 1) * self._col_width)
            mask[ys, xs] = rare_bins[self._fused[ys, xs]]
        return mask

    def counts_at(self, xs, ys):
        """Normalised bin count of each given pixel within its segment.

        Args:
            xs, ys: Integer arrays of pixel coordinates.

        Returns:
            numpy.ndarray: float64 counts, one per pixel.
        """
        segment = (ys // self._row_height) * self._cols + (xs // self._col_width)
        return self._tables[segment, self._fused[ys, xs]]


class Histogram:
    """Histogram class for quantized color analysis.

    Creates a quantized 3D histogram of color values for efficient
    bin counting and rarity analysis. Supports RGB, HSV, and LAB color spaces
    with color-space-aware quantization.

    Attributes:
        image_array: Original image array, or None once released.
        colorspace: Color space of the image ('RGB', 'HSV', or 'LAB').
        mapping: Quantization mapping from 256 shades to bins (per channel).
        q_histogram: Quantized 3D histogram array.
    """

    def __init__(self, image, colorspace='RGB'):
        """Initialize histogram with image data.

        Args:
            image: Image array to analyze.
            colorspace: Color space of the image ('RGB', 'HSV', or 'LAB').
        """
        self.image_array = image
        self.colorspace = colorspace

        # Create color-space-aware quantization mappings
        self.mapping_ch0, self.mapping_ch1, self.mapping_ch2 = self._create_mappings()

        # Premultiplied lookup tables: value -> its term of the fused flat bin
        # index. B^3 = 17576 fits in uint16, so the whole fused index is three
        # table lookups and two uint16 adds per pixel - no wide temporaries.
        bins = NUMBER_OF_QUANTIZED_HISTOGRAM_BINS
        self._fused_ch0 = self.mapping_ch0.astype(np.uint16) * (bins * bins)
        self._fused_ch1 = self.mapping_ch1.astype(np.uint16) * bins
        self._fused_ch2 = self.mapping_ch2.astype(np.uint16)

        # Fused index of this image's own pixels, kept for bin_count_for_image
        self._own_fused = None

        self.q_histogram = None
        self.create_histogram()

    def _create_mappings(self):
        """Create color-space-aware quantization mappings for each channel.

        Returns:
            Tuple of (mapping_ch0, mapping_ch1, mapping_ch2) where each mapping
            is a numpy array that maps 0-255 values to bin indices 0-25.
        """
        if self.colorspace == 'HSV':
            # HSV: H (0-179), S (0-255), V (0-255)
            # H channel: Map 0-179 to 26 bins more effectively
            # Use full range of H values (0-179) instead of wasting bins on 180-255
            h_max = 180  # OpenCV HSV H channel max value
            h_bin_size = h_max / NUMBER_OF_QUANTIZED_HISTOGRAM_BINS
            mapping_h = np.clip((np.arange(MAX_SHADES) / h_bin_size).astype(np.uint8),
                                0, NUMBER_OF_QUANTIZED_HISTOGRAM_BINS - 1)

            # S and V channels: Standard mapping (0-255)
            bin_size = math.ceil(MAX_SHADES / NUMBER_OF_QUANTIZED_HISTOGRAM_BINS)
            mapping_sv = (np.arange(MAX_SHADES) / bin_size).astype(np.uint8)
            mapping_sv = np.clip(mapping_sv, 0, NUMBER_OF_QUANTIZED_HISTOGRAM_BINS - 1)

            return mapping_h, mapping_sv, mapping_sv

        elif self.colorspace == 'LAB':
            # LAB: L (0-255), A (0-255, centered ~128), B (0-255, centered ~128)
            # L channel: Standard mapping (0-255) - lightness uses full range
            bin_size = math.ceil(MAX_SHADES / NUMBER_OF_QUANTIZED_HISTOGRAM_BINS)
            mapping_l = (np.arange(MAX_SHADES) / bin_size).astype(np.uint8)
            mapping_l = np.clip(mapping_l, 0, NUMBER_OF_QUANTIZED_HISTOGRAM_BINS - 1)

            # A and B channels: Use non-uniform quantization to better capture
            # the typical distribution centered around 128 (neutral gray)
            # This provides finer resolution in the common range (64-192) while
            # still covering the full range (0-255)
            # Strategy: Use more bins in the center range, fewer at extremes
            mapping_ab = np.zeros(MAX_SHADES, dtype=np.uint8)

            # Create a non-uniform binning that emphasizes the center
            # Split into 3 regions: low (0-64), center (65-192), high (193-255)
            # Center gets more bins since that's where most values cluster
            center_bins = NUMBER_OF_QUANTIZED_HISTOGRAM_BINS // 2  # 13 bins for center
            low_bins = (NUMBER_OF_QUANTIZED_HISTOGRAM_BINS - center_bins) // 2  # 6 bins for low
            high_bins = NUMBER_OF_QUANTIZED_HISTOGRAM_BINS - center_bins - low_bins  # 7 bins for high

            # Low range: 0-64 (inclusive, 65 values) -> bins 0 to low_bins-1
            low_range = np.arange(0, 65)
            mapping_ab[low_range] = np.clip(
                (low_range * low_bins / 65).astype(np.uint8),
                0, low_bins - 1
            )

            # Center range: 65-192 (inclusive, 128 values) -> bins low_bins to low_bins+center_bins-1
            center_range = np.arange(65, 193)
            mapping_ab[center_range] = np.clip(
                (low_bins + ((center_range - 65) * center_bins / 128).astype(np.uint8)),
                low_bins, low_bins + center_bins - 1
            )

            # High range: 193-255 (inclusive, 63 values) -> bins low_bins+center_bins to NUMBER_OF_QUANTIZED_HISTOGRAM_BINS-1
            high_range = np.arange(193, 256)
            mapping_ab[high_range] = np.clip(
                (low_bins + center_bins + ((high_range - 193) * high_bins / 63).astype(np.uint8)),
                low_bins + center_bins, NUMBER_OF_QUANTIZED_HISTOGRAM_BINS - 1
            )

            return mapping_l, mapping_ab, mapping_ab

        else:  # RGB/BGR
            # RGB: All channels use standard mapping (0-255)
            bin_size = math.ceil(MAX_SHADES / NUMBER_OF_QUANTIZED_HISTOGRAM_BINS)
            mapping = (np.arange(MAX_SHADES) / bin_size).astype(np.uint8)
            mapping = np.clip(mapping, 0, NUMBER_OF_QUANTIZED_HISTOGRAM_BINS - 1)
            return mapping, mapping, mapping

    def _fused_bin_index(self, ch0, ch1, ch2):
        """Map channel values to a single flat index into the 3D histogram.

        Args:
            ch0, ch1, ch2: Channel value arrays (0-255 / 0-179 raw values).

        Returns:
            numpy.ndarray: uint16 flat indices into the B*B*B histogram.
        """
        fused = self._fused_ch0[ch0]
        fused += self._fused_ch1[ch1]
        fused += self._fused_ch2[ch2]
        return fused

    def create_histogram(self):
        """Create quantized 3D histogram from image.

        The channels are quantized to integer bin indices by the mapping
        tables, so the counts come from np.bincount on a fused index.
        np.histogramdd computed the identical result here, but through
        generic float bin-edge searches (searchsorted) over every pixel -
        the single largest cost of an MRMap pass on 48MP imagery.
        """
        bins = NUMBER_OF_QUANTIZED_HISTOGRAM_BINS
        self._own_fused = self._fused_bin_index(
            self.image_array[:, :, 0],
            self.image_array[:, :, 1],
            self.image_array[:, :, 2]
        )
        self.q_histogram = self.count_bins(self._own_fused).reshape(bins, bins, bins)

    def release_image(self):
        """Drop the reference to the image the histogram was built from.

        The histogram and the fused index are all that bin counting needs
        once they exist; holding the image as well keeps a full frame alive
        for as long as the histogram is.
        """
        self.image_array = None

    @property
    def fused_index(self):
        """Flat histogram bin index of every pixel of the image.

        Returns:
            numpy.ndarray: uint16 indices, shaped like the image's first two dims.
        """
        return self._own_fused

    @staticmethod
    def count_bins(fused):
        """Count how many pixels of a fused-index array fall in each bin.

        Args:
            fused: Fused bin indices - the whole image's, or any region of it.

        Returns:
            numpy.ndarray: Flat float64 counts, one per histogram bin
            (float64 to match np.histogramdd's output dtype for downstream math).
        """
        bins = NUMBER_OF_QUANTIZED_HISTOGRAM_BINS
        fused = np.asarray(fused)
        counts = np.zeros(bins ** 3, dtype=np.int64)
        if fused.size == 0:
            return counts.astype(np.float64)

        # A block of rows at a time: see COUNT_BLOCK_PIXELS. Slicing rows of a
        # segment region (a strided view) copies only the block, not the region.
        rows = fused.reshape(fused.shape[0], -1) if fused.ndim > 1 else fused.reshape(-1, 1)
        step = max(1, COUNT_BLOCK_PIXELS // rows.shape[1])
        for start in range(0, rows.shape[0], step):
            counts += np.bincount(rows[start:start + step].ravel(), minlength=bins ** 3)
        return counts.astype(np.float64)

    def bin_count_for_image(self):
        """Bin counts for every pixel of the image this histogram was built on.

        Reuses the fused index computed while building the histogram, so the
        per-pixel quantization is not paid a second time.

        Returns:
            numpy.ndarray: Bin counts, shaped like the image's first two dims.
        """
        return self.q_histogram.ravel()[self._own_fused]

    def bin_count(self, ch0, ch1, ch2):
        """
        Get the histogram bin count for each pixel.

        Args:
            ch0, ch1, ch2: Channel values for each pixel (can be RGB, HSV, LAB, etc.)

        Returns:
            numpy.ndarray: Bin counts for each pixel
        """
        # Single flat gather instead of broadcast 3-array fancy indexing
        return self.q_histogram.ravel()[self._fused_bin_index(ch0, ch1, ch2)]
