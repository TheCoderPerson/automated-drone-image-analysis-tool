import logging
import numpy as np
import cv2
import math

from algorithms.AlgorithmService import AlgorithmService, AnalysisResult
from algorithms import DetectionExpansion
from core.services.LoggerService import LoggerService

MAX_SHADES = 256
NUMBER_OF_QUANTIZED_HISTOGRAM_BINS = 26

# Bin counts are normalized to this many pixels, so one threshold value means
# the same share of the image at every image size and processing resolution.
REFERENCE_PIXEL_COUNT = 8000 * 6000

# HSV quantization. Chroma is max(R,G,B) - min(R,G,B) = S * V / 255. Below a
# few levels of chroma the hue is set by sensor noise, and in dark pixels the
# saturation is too (S = 255 * chroma / V divides noise by a small number).
# Those pixels would otherwise scatter over hundreds of hue/saturation bins
# and every one of them would look like a rare color.
HSV_MIN_CHROMA_FOR_HUE = 16
HSV_MIN_VALUE_FOR_SATURATION = 51  # 20% of full brightness

# (threshold, normalization factor) pairs already reported as below the
# detectable floor. The service is created once per image inside long-lived
# worker processes, so without this a batch would log one line per image.
_floor_warnings_logged = set()


def _percent_to_u8(value):
    """Clamp a 0-100 percentage to the OpenCV 0-255 uint8 range."""
    try:
        pct = float(value or 0)
    except (TypeError, ValueError):
        return 0
    pct = max(0.0, min(100.0, pct))
    return int(round(pct / 100.0 * 255.0))


class MRMapService(AlgorithmService):
    """Service that executes the MRMap algorithm for detecting anomalies in spectral images.

    Uses Multi-Resolution Map (MRMap) algorithm to detect rare color combinations
    based on histogram analysis and bin count thresholds.

    Attributes:
        segments: Number of image segments; each gets its own color histogram,
            so a color only has to be rare inside its own segment.
        threshold: Bin count threshold for anomaly detection. A pixel is
            flagged when fewer pixels than this share its color bin (counted
            on the REFERENCE_PIXEL_COUNT scale), so higher flags more.
        window_size: Flagged pixels within this many pixels of each other
            (in x and in y) are grouped into one cluster.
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
        """
        self.logger = LoggerService()
        super().__init__('MRMap', identifier, min_area, max_area, aoi_radius, combine_aois, options)
        try:
            self.segments = max(1, int(options.get('segments', 1) or 1))
        except (TypeError, ValueError):
            self.segments = 1
        self.threshold = options['threshold']
        self.window_size = options['window']
        self.colorspace = options.get('colorspace', 'LAB')  # Default to LAB to match UI default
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
            img = self._as_bgr8(img)
            height, width = img.shape[:2]

            # Convert to selected colorspace
            if self.colorspace == 'HSV':
                img_converted = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
            elif self.colorspace == 'LAB':
                img_converted = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
            else:  # RGB (default)
                img_converted = img

            # One pixel of the processed image stands for this many reference
            # pixels; it is also the smallest normalized count that can exist.
            scale = REFERENCE_PIXEL_COUNT / (width * height)
            bin_counts = self._normalized_bin_counts(img_converted, scale)
            threshold = self._effective_threshold(scale)

            # Identify anomalous pixels
            pixel_anom = (0 < bin_counts) & (bin_counts < threshold)

            mask, clusters = self._getMRMapsContours(pixel_anom)

            areas_of_interest, base_contour_count = self._build_aois_from_clusters(clusters, img.shape)

            # Confidence scores run on the *original* detection so rarity reflects
            # the anomaly itself, not pixels added by expansion.
            if areas_of_interest:
                areas_of_interest = self._add_confidence_scores(areas_of_interest, bin_counts, threshold, scale)

            # Optional anomaly / hue expansion. Rewrites detected_pixels, area
            # and geometry on each AOI it grows, and `mask` to match.
            if areas_of_interest and (self.threshold_expansion > 0 or self.hue_expansion > 0):
                expanded_bin_mask = None
                if self.threshold_expansion > 0:
                    expanded_threshold = threshold + self.threshold_expansion
                    expanded_bin_mask = (0 < bin_counts) & (bin_counts < expanded_threshold)

                hsv_img = None
                if self.hue_expansion > 0:
                    hsv_img = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

                areas_of_interest, mask = self._apply_expansion(
                    areas_of_interest, img.shape, expanded_bin_mask, hsv_img
                )

            output_path = self._construct_output_path(full_path, input_dir, output_dir)

            # Store mask instead of duplicating image
            mask_path = None
            if areas_of_interest:
                mask_path = self.store_mask(full_path, output_path, mask)

            return AnalysisResult(full_path, mask_path, output_dir, areas_of_interest, base_contour_count)

        except Exception as e:
            # LoggerService.error appends the active traceback itself
            self.logger.error(f"MRMap failed on {full_path}: {e}")
            return AnalysisResult(full_path, error_message=str(e))

    @staticmethod
    def _as_bgr8(img):
        """Return the image as 8-bit, 3-channel BGR, or say why it cannot be.

        Images are decoded unchanged upstream, so grayscale and BGRA arrive
        here as they are stored. Both convert to BGR without loss. Other bit
        depths are refused rather than rescaled: there is no telling whether
        a 16-bit file fills its range, and guessing would shift every color.

        Args:
            img: Image array as decoded from the file.

        Returns:
            numpy.ndarray: (H, W, 3) uint8 BGR image.

        Raises:
            ValueError: If the image is missing, not 8-bit, or has a channel
                layout MRMap cannot interpret.
        """
        if img is None or not hasattr(img, 'ndim'):
            raise ValueError("MRMap received no image data")
        if img.dtype != np.uint8:
            raise ValueError(f"MRMap needs an 8-bit image, but this one is {img.dtype}")
        if img.ndim == 2:
            return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        if img.ndim == 3 and img.shape[2] == 1:
            return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        if img.ndim == 3 and img.shape[2] == 3:
            return img
        if img.ndim == 3 and img.shape[2] == 4:
            return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
        raise ValueError(f"MRMap cannot read an image of shape {img.shape}")

    def _normalized_bin_counts(self, img_converted, scale):
        """Count, for every pixel, how many pixels share its color bin.

        With one segment the count is over the whole image. With more, the
        image is cut into the grid AlgorithmService.split_image uses and each
        segment gets its own histogram, so a pixel is compared only with its
        own segment. The whole-image `scale` is applied either way: the
        threshold then keeps meaning "fewer than this many pixels", asked of
        the neighbourhood instead of the frame. Scaling by segment size
        instead would raise the smallest possible count by the segment count
        and push ordinary thresholds below it.

        Args:
            img_converted: (H, W, 3) image in the selected color space.
            scale: REFERENCE_PIXEL_COUNT / pixels in the image.

        Returns:
            numpy.ndarray: (H, W) float64 normalized bin counts.
        """
        pieces = self.split_image(img_converted, self.segments) if self.segments > 1 else None
        if pieces is None or any(piece.size == 0 for row in pieces for piece in row):
            # One segment, or an image too small for the grid (empty pieces)
            counts = Histogram(img_converted, self.colorspace).bin_count_for_image()
        else:
            counts = self.glue_image([
                [Histogram(piece, self.colorspace).bin_count_for_image() for piece in row]
                for row in pieces
            ])
        return counts * scale

    def _effective_threshold(self, scale):
        """Return the threshold to compare normalized bin counts against.

        A color that occurs once has a normalized count of `scale`, and no
        count is lower. A threshold at or below `scale` therefore flags
        nothing at all, whatever is in the image - which is where low
        thresholds land on small images and at reduced processing resolution
        (1080p: 23, a 12MP image at 25%: 64). Rather than silently return no
        detections, such a threshold is raised to the lowest value that can
        flag anything: colors that occur exactly once.

        Args:
            scale: REFERENCE_PIXEL_COUNT / pixels in the image.

        Returns:
            float: The threshold to use, never at or below `scale`.
        """
        if self.threshold > scale:
            return self.threshold

        key = (self.threshold, round(scale, 3))
        if key not in _floor_warnings_logged:
            _floor_warnings_logged.add(key)
            self.logger.warning(
                f"MRMap threshold {self.threshold} cannot flag any pixel at this image size "
                f"(the rarest possible color already counts as {scale:.1f}); "
                "flagging colors that occur exactly once instead."
            )
        return float(np.nextafter(scale, np.inf))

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

        Flagged pixels within `window_size` of each other are grouped into
        clusters, and clusters smaller than `min_area` are dropped. Clusters
        whose bounding rectangles overlap are then merged, repeatedly, until
        no two rectangles overlap. A merged cluster larger than `max_area`
        is dropped as a whole. The returned mask contains only the actual
        flagged pixels of the clusters that remain - not filled bounding
        rectangles, and nothing from a dropped cluster.

        Args:
            pixel_anom: Boolean array indicating anomalous pixels.

        Returns:
            Tuple of (mask, clusters) where mask is a uint8 mask (255 on
            actual flagged pixels of valid clusters) and clusters is a list
            of dicts: {'rect': [xmin, ymin, xmax, ymax], 'pixels': (N, 2)
            int32 array of (x, y)}.
        """
        mask = np.zeros(pixel_anom.shape, dtype=np.uint8)

        clusters = self._merge_overlapping_clusters(self._window_clusters(pixel_anom))
        if self.max_area > 0:
            clusters = [c for c in clusters if len(c['pixels']) <= self.max_area]

        # Mark only the actual flagged pixels in the mask (not rectangles)
        for cluster in clusters:
            coords = cluster['pixels']
            mask[coords[:, 1], coords[:, 0]] = 255

        return mask, clusters

    def _window_clusters(self, pixel_anom):
        """Group flagged pixels that lie within `window_size` of each other.

        Two flagged pixels are linked when they are at most `window_size`
        apart in both x and y, and a cluster is everything reachable through
        such links. That is computed as a connected-component labelling:
        each flagged pixel is grown into a window_size x window_size square
        anchored at one corner, and two such squares overlap or touch
        (8-connectivity) exactly when their pixels are linked. One pass over
        the image replaces a per-pixel Python search that took seconds per
        hundred thousand flagged pixels.

        Args:
            pixel_anom: Boolean array indicating anomalous pixels.

        Returns:
            list: Clusters of at least `min_area` pixels, as dicts with
            'rect' ([xmin, ymin, xmax, ymax]) and 'pixels' ((N, 2) int32
            array of (x, y), in raster order).
        """
        ys, xs = np.nonzero(pixel_anom)
        if len(xs) == 0:
            return []

        window = int(self.window_size)
        if window < 1:
            # No linking at all: every flagged pixel stands alone
            labels = np.arange(len(xs))
        else:
            linked = pixel_anom.astype(np.uint8)
            if window > 1:
                linked = cv2.dilate(linked, np.ones((window, window), dtype=np.uint8), anchor=(0, 0))
            _, label_image = cv2.connectedComponents(linked, connectivity=8, ltype=cv2.CV_32S)
            labels = label_image[ys, xs]

        # Group the flagged pixels by label. The sort is stable, so pixels
        # keep their raster order inside each cluster.
        order = np.argsort(labels, kind='stable')
        labels, xs, ys = labels[order], xs[order], ys[order]
        starts = np.flatnonzero(np.r_[True, labels[1:] != labels[:-1]])
        counts = np.diff(np.r_[starts, len(labels)])
        xmin, xmax = np.minimum.reduceat(xs, starts), np.maximum.reduceat(xs, starts)
        ymin, ymax = np.minimum.reduceat(ys, starts), np.maximum.reduceat(ys, starts)

        clusters = []
        for i in np.flatnonzero(counts >= self.min_area):
            begin, end = starts[i], starts[i] + counts[i]
            clusters.append({
                'rect': [int(xmin[i]), int(ymin[i]), int(xmax[i]), int(ymax[i])],
                'pixels': np.stack([xs[begin:end], ys[begin:end]], axis=1).astype(np.int32),
            })
        return clusters

    @staticmethod
    def _merge_overlapping_clusters(clusters):
        """Merge clusters until no two bounding rectangles overlap.

        Rectangles sharing at least one pixel count as overlapping. Merging
        two clusters grows the rectangle, which can bring it over a third
        cluster that neither touched before, so each cluster is re-checked
        against all the others every time it grows. The result does not
        depend on the order the clusters arrive in.

        Args:
            clusters: List of {'rect', 'pixels'} dicts from _window_clusters.

        Returns:
            list: Merged clusters in the same format, with pairwise disjoint
            rectangles.
        """
        if len(clusters) < 2:
            return clusters

        rects = np.array([c['rect'] for c in clusters], dtype=np.int64)
        parts = [[c['pixels']] for c in clusters]
        alive = np.ones(len(clusters), dtype=bool)

        for i in range(len(clusters)):
            if not alive[i]:
                continue
            while True:
                overlapping = (
                    alive
                    & (rects[:, 0] <= rects[i, 2]) & (rects[:, 2] >= rects[i, 0])
                    & (rects[:, 1] <= rects[i, 3]) & (rects[:, 3] >= rects[i, 1])
                )
                overlapping[i] = False
                others = np.flatnonzero(overlapping)
                if len(others) == 0:
                    break
                # Clusters before i were already clear of everything else, so
                # absorbing them here cannot leave an overlap behind.
                group = np.r_[i, others]
                rects[i, :2] = rects[group, :2].min(axis=0)
                rects[i, 2:] = rects[group, 2:].max(axis=0)
                for j in others:
                    parts[i].extend(parts[j])
                    parts[j] = None
                alive[others] = False

        return [
            {
                'rect': [int(v) for v in rects[i]],
                'pixels': parts[i][0] if len(parts[i]) == 1 else np.concatenate(parts[i], axis=0),
            }
            for i in np.flatnonzero(alive)
        ]

    def _build_aois_from_clusters(self, clusters, img_shape):
        """Build AOI dictionaries directly from BFS clusters.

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
            if area < self.min_area:
                continue
            if self.max_area > 0 and area > self.max_area:
                continue

            coords = np.asarray(pixels).reshape(-1, 2)  # columns are (x, y)
            original_pixels_mask[coords[:, 1], coords[:, 0]] = 255

            # minEnclosingCircle expects a contour-like (N, 1, 2) array
            contour_pts = coords.reshape(-1, 1, 2).astype(np.int32)
            (cx, cy), radius = cv2.minEnclosingCircle(contour_pts)
            center = (int(cx), int(cy))
            radius = int(radius) + self.aoi_radius

            # Plain ints: the contour is persisted with str() and read back
            # with literal_eval, which cannot parse numpy scalars.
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
            cv2.circle(temp_mask, center, radius, 255, -1)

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
                cv2.circle(temp_mask, (int(mx), int(my)), int(mradius), 255, -1)
            next_contours, _ = cv2.findContours(temp_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            if len(next_contours) == len(combined_contours):
                combined_contours = next_contours
                break
            combined_contours = next_contours

        combined_aois = []
        for cnt in combined_contours:
            region_mask = np.zeros((height, width), dtype=np.uint8)
            cv2.drawContours(region_mask, [cnt], -1, 255, thickness=-1)

            # Intersect the combined region with the actual flagged pixels
            # so detected_pixels and area reflect true anomalies only.
            aoi_pixels_mask = cv2.bitwise_and(original_pixels_mask, region_mask)
            ys, xs = np.where(aoi_pixels_mask > 0)
            if len(xs) == 0:
                continue
            aoi_pixels = np.stack([xs, ys], axis=1)

            (cx, cy), radius = cv2.minEnclosingCircle(cnt)
            center = (int(cx), int(cy))
            radius = int(radius)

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
        """Apply threshold and/or hue expansion to each AOI.

        Threshold expansion (MRMap-specific): per AOI, expand to all pixels
        inside the cluster rectangle that pass bin_counts < threshold+expansion,
        then flood to connected pixels meeting that criterion outside the rect.

        Hue expansion: circular mean hue of the original detected pixels is
        the reference. Any pixel within +/- hue_expansion of that mean
        (circular distance) reachable by 8-connected flood from the current
        selection is added. Safety-capped per AOI.

        An AOI that grows gets the expanded pixels, their convex-hull area,
        and a circle and rectangle refitted around them, so the outline drawn
        for the AOI still encloses what is highlighted. An AOI that expansion
        adds nothing to is left exactly as it was. An AOI that would grow
        past `max_area` also keeps its original pixels: the detection itself
        passed the size filter, so it is reported un-expanded rather than
        dropped or let through oversized.

        Args:
            areas_of_interest: List of AOIs (modified in place; also returned).
            img_shape: (H, W[, C]) of processing image.
            expanded_bin_mask: Global bool mask for threshold expansion, or None.
            hsv_img: HxWx3 HSV image for hue expansion, or None.

        Returns:
            (areas_of_interest, combined_mask). combined_mask is uint8 with
            255 on every detected pixel across all AOIs, expanded or not.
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

            # The selection always contains the seeds, so it has grown only
            # if it holds more pixels than there were seeds.
            grown = (
                selected_roi is not None
                and int(np.count_nonzero(selected_roi)) > len(np.unique(coords, axis=0))
            )
            if grown:
                # Hull area is translation-invariant, so the ROI mask suffices
                area = int(round(DetectionExpansion.convex_hull_area_from_mask(selected_roi)))
                if self.max_area > 0 and area > self.max_area:
                    self.logger.debug(
                        f"MRMap expansion of AOI at {aoi.get('center')} would cover {area} px, "
                        f"over the maximum area of {self.max_area}; keeping the original detection."
                    )
                    grown = False

            if not grown:
                combined_mask[coords[:, 1], coords[:, 0]] = 255
                continue

            # Commit expanded selection back to AOI (ROI coords -> image coords).
            x0, y0 = origin
            ys2, xs2 = np.nonzero(selected_roi)
            pixels = np.stack([xs2 + x0, ys2 + y0], axis=1)
            aoi['detected_pixels'] = pixels.tolist()
            aoi['area'] = area
            self._refit_aoi_geometry(aoi, pixels)

            roi_view = combined_mask[y0:y0 + selected_roi.shape[0], x0:x0 + selected_roi.shape[1]]
            roi_view[selected_roi] = 255

        return areas_of_interest, combined_mask

    def _refit_aoi_geometry(self, aoi, pixels):
        """Re-derive an AOI's circle and rectangle from its current pixels.

        Follows the same conventions as _build_aois_from_clusters: the circle
        is the minimum enclosing circle padded by `aoi_radius`, and the
        contour is the axis-aligned bounding rectangle as four corners.

        Args:
            aoi (dict): The AOI to update in place.
            pixels (np.ndarray): (N, 2) array of (x, y) detected pixels.
        """
        points = pixels.reshape(-1, 1, 2).astype(np.int32)
        (cx, cy), radius = cv2.minEnclosingCircle(cv2.convexHull(points))
        aoi['center'] = (int(cx), int(cy))
        aoi['radius'] = int(radius) + self.aoi_radius

        xmin, ymin = (int(v) for v in pixels.min(axis=0))
        xmax, ymax = (int(v) for v in pixels.max(axis=0))
        aoi['contour'] = [[xmin, ymin], [xmax, ymin], [xmax, ymax], [xmin, ymax]]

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
        decisions are exact too.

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
                threshold_selected = DetectionExpansion.expand_threshold_mrmap(
                    expanded_bin_mask[y0:y1, x0:x1], rect_roi, roi_shape
                )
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

    def _add_confidence_scores(self, areas_of_interest, bin_counts, threshold, floor):
        """Add confidence scores to AOIs based on histogram bin counts (rarity scores).

        Lower bin count = rarer color = higher confidence. The score places
        the AOI's mean bin count between the two fixed ends of what a
        detection can be: 100 when every pixel is a color that occurs once
        (`floor`), 0 when the pixels sit right at the detection threshold.
        It depends only on the AOI itself, so a lone detection is scored the
        same as it would be among others, and scores can be compared across
        images analysed with the same settings.

        Args:
            areas_of_interest: List of AOI dictionaries.
            bin_counts: Normalized bin counts for each pixel as numpy array.
            threshold: The threshold the bin counts were compared against.
            floor: The lowest normalized bin count that can occur.

        Returns:
            List of AOIs with added confidence scores.
        """
        span = threshold - floor
        height, width = bin_counts.shape[:2]

        for aoi in areas_of_interest:
            aoi['score_type'] = 'rarity'
            aoi['score_method'] = 'mean'

            # NOTE: detected_pixels are in PROCESSING resolution (same as bin_counts)
            coords = np.asarray(aoi.get('detected_pixels') or [], dtype=np.int64).reshape(-1, 2)
            inside = (
                (coords[:, 0] >= 0) & (coords[:, 0] < width)
                & (coords[:, 1] >= 0) & (coords[:, 1] < height)
            )
            coords = coords[inside]
            if len(coords) == 0:
                # No valid pixels, set low confidence
                aoi['confidence'] = 0.0
                aoi['raw_score'] = 0.0
                continue

            mean_bin_count = float(np.mean(bin_counts[coords[:, 1], coords[:, 0]]))
            if span <= floor * 1e-9:
                # The threshold sits on the floor: only once-only colors can
                # be detected at all, and those are as rare as colors get.
                score = 100.0
            else:
                score = (threshold - mean_bin_count) / span * 100.0

            aoi['confidence'] = round(float(min(100.0, max(0.0, score))), 1)
            aoi['raw_score'] = round(mean_bin_count, 3)

        return areas_of_interest


class Histogram:
    """Histogram class for quantized color analysis.

    Creates a quantized 3D histogram of color values for efficient
    bin counting and rarity analysis. Supports RGB, HSV, and LAB color spaces
    with color-space-aware quantization. In HSV the bin of a pixel depends on
    its three channels together (see _drop_unreliable_hsv); use quantize()
    rather than the per-channel mapping tables to get a pixel's bin.

    Attributes:
        image_array: Original image array.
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
            # Hue is a circle, and it wraps at pure red (179 -> 0). Shift the
            # bins by half a bin so red sits in the middle of one, like every
            # other hue, instead of being cut in two at the seam - which
            # halved the count of any red object and made red look rarer
            # than the same amount of any other color.
            shifted_hue = (np.arange(MAX_SHADES) + h_bin_size / 2) % h_max
            mapping_h = np.clip((shifted_hue / h_bin_size).astype(np.uint8),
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
        if self.colorspace == 'HSV':
            ch0, ch1 = self._drop_unreliable_hsv(ch0, ch1, ch2)
        fused = self._fused_ch0[ch0]
        fused += self._fused_ch1[ch1]
        fused += self._fused_ch2[ch2]
        return fused

    @staticmethod
    def _drop_unreliable_hsv(hue, saturation, value):
        """Zero the hue and saturation of pixels where they carry no information.

        Without color (low chroma) the hue is undefined, and in the dark the
        saturation is too; both are then decided by noise. A patch of shadow
        would spread over hundreds of hue/saturation bins and each of its
        pixels would be flagged as a rare color. Such pixels are binned by
        what they do have: grays by saturation and value, dark grays by
        value alone. Dark pixels that still have color keep both channels.

        Args:
            hue, saturation, value: OpenCV HSV channel arrays (uint8).

        Returns:
            tuple: (hue, saturation) with the unreliable entries set to 0.
        """
        chroma = (saturation.astype(np.uint16) * value) // 255
        colorless = chroma < HSV_MIN_CHROMA_FOR_HUE
        hue = np.where(colorless, np.uint8(0), hue)
        saturation = np.where(colorless & (value < HSV_MIN_VALUE_FOR_SATURATION), np.uint8(0), saturation)
        return hue, saturation

    def quantize(self, ch0, ch1, ch2):
        """Return the histogram bin of each pixel along each of the three axes.

        Args:
            ch0, ch1, ch2: Channel value arrays (0-255 / 0-179 raw values).

        Returns:
            tuple: Three uint8 arrays of bin indices (0-25), one per channel.
        """
        if self.colorspace == 'HSV':
            ch0, ch1 = self._drop_unreliable_hsv(ch0, ch1, ch2)
        return self.mapping_ch0[ch0], self.mapping_ch1[ch1], self.mapping_ch2[ch2]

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
        counts = np.bincount(self._own_fused.ravel(), minlength=bins ** 3)
        # float64 to match np.histogramdd's output dtype for downstream math
        self.q_histogram = counts.reshape(bins, bins, bins).astype(np.float64)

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
