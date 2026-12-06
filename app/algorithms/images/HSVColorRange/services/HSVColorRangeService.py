import math

import numpy as np
import cv2
from ast import literal_eval

from helpers.ColorUtils import ColorUtils
from algorithms.AlgorithmService import AlgorithmService, AnalysisResult
from algorithms import DetectionExpansion
from core.services.LoggerService import LoggerService


# Largest value _calculate_hsv_distances can produce: a hue half the circle
# away (0.5, weighted x2) with saturation and value at opposite extremes.
# Confidence is measured against this fixed scale so that a score means the
# same thing in every image.
MAX_HSV_DISTANCE = math.sqrt(2.0 * 0.5 ** 2 + 1.0 + 1.0)


def _percent_to_u8(value):
    """Clamp a 0-100 percentage to the OpenCV 0-255 uint8 range."""
    try:
        pct = float(value or 0)
    except (TypeError, ValueError):
        return 0
    pct = max(0.0, min(100.0, pct))
    return int(round(pct / 100.0 * 255.0))


class HSVColorRangeService(AlgorithmService):
    """Service that executes the HSV Color Range algorithm.

    Detects areas within one or more HSV color ranges. Supports both single
    and multiple HSV range configurations with hue wraparound handling.

    Attributes:
        target_color_hsv: Target HSV color for backward compatibility.
    """

    def __init__(self, identifier, min_area, max_area, aoi_radius, combine_aois, options):
        """Initialize the HSVColorRangeService.

        Args:
            identifier: RGB values for the color to highlight areas of interest.
            min_area: Minimum area in pixels for an object to qualify as an area of interest.
            max_area: Maximum area in pixels for an object to qualify as an area of interest.
            aoi_radius: Radius added to the minimum enclosing circle around an area of interest.
            combine_aois: If True, overlapping areas of interest will be combined.
            options: Additional algorithm-specific options including HSV range configurations.
        """
        self.logger = LoggerService()
        super().__init__('HSVColorRange', identifier, min_area, max_area, aoi_radius, combine_aois, options)

        # Optional hue expansion; default 0 (off) preserves legacy behavior.
        self.hue_expansion = int(options.get('hue_expansion', 0) or 0)
        self.hue_expansion_sat_floor = _percent_to_u8(options.get('hue_expansion_sat_floor', 0))
        self.hue_expansion_val_floor = _percent_to_u8(options.get('hue_expansion_val_floor', 0))

        # Colour the first configured range is built around. Kept as an
        # attribute for backward compatibility; scoring uses every configured
        # colour (see _build_mask).
        self.target_color_hsv = self._rgb_to_hsv(self.options.get('selected_color'))
        if self.target_color_hsv is None:
            hsv_configs = self._literal(self.options.get('hsv_configs'))
            if hsv_configs and isinstance(hsv_configs[0], dict):
                self.target_color_hsv = self._rgb_to_hsv(hsv_configs[0].get('selected_color'))

    @staticmethod
    def _literal(value):
        """Return value, parsing it first when it was stored as a string.

        Options reloaded from ADIAT_Data.xml arrive as strings.
        """
        if isinstance(value, str):
            return literal_eval(value)
        return value

    @classmethod
    def _rgb_to_hsv(cls, rgb):
        """Convert an (r, g, b) colour to OpenCV HSV, or None when there is no usable colour."""
        try:
            rgb = cls._literal(rgb)
            if rgb is None or len(rgb) < 3:
                return None
            pixel = np.uint8([[[int(rgb[0]), int(rgb[1]), int(rgb[2])]]])
        except (TypeError, ValueError, SyntaxError, OverflowError):
            return None
        return cv2.cvtColor(pixel, cv2.COLOR_RGB2HSV)[0][0]

    @staticmethod
    def _to_bgr8(img):
        """Return img as the 8-bit, 3-channel BGR image that HSV conversion needs.

        Images are decoded unchanged, so 16-bit, greyscale and alpha-channel
        files all reach this algorithm.

        Raises:
            ValueError: If the pixel format cannot be converted.
        """
        if img is None or not hasattr(img, 'dtype'):
            raise ValueError("image data is missing")

        if img.dtype == np.uint16:
            img = cv2.convertScaleAbs(img, alpha=255.0 / 65535.0)
        elif np.issubdtype(img.dtype, np.floating):
            # Floating-point images hold 0-1 values.
            img = np.clip(np.nan_to_num(img) * 255.0 + 0.5, 0, 255).astype(np.uint8)
        elif img.dtype != np.uint8:
            raise ValueError(f"unsupported image depth: {img.dtype}")

        if img.ndim == 2:
            return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        if img.ndim == 3 and img.shape[2] == 1:
            return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        if img.ndim == 3 and img.shape[2] == 4:
            return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
        if img.ndim == 3 and img.shape[2] == 3:
            return img
        raise ValueError(f"unsupported image shape: {img.shape}")

    def _create_mask_from_hsv_ranges(self, hsv_image, hsv_ranges):
        """Create a mask from HSV range data.

        Args:
            hsv_image: Image in OpenCV HSV color space (H: 0-179, S/V: 0-255).
            hsv_ranges: Dictionary with the centre colour h, s, v and the range
                widths h_minus, h_plus, s_minus, s_plus, v_minus, v_plus, all
                as 0-1 fractions (see ColorUtils for the hue convention).

        Returns:
            Binary mask as numpy array (0 or 255).
        """
        return ColorUtils.hsv_mask_from_fraction_ranges(hsv_image, hsv_ranges)

    def _target_for(self, selected_color, hsv_ranges):
        """Return the OpenCV HSV colour a range is scored against.

        The picked colour when there is one, otherwise the centre of the
        range, so saved settings that carry ranges only can still be scored.
        """
        target = self._rgb_to_hsv(selected_color)
        if target is None:
            target = np.array(ColorUtils.hsv_fraction_ranges_to_cv_window(hsv_ranges)['center'], dtype=np.uint8)
        return target

    @staticmethod
    def _hsv_window_bounds(hsv_window):
        """Convert the oldest saved format (hue in degrees, S/V in percent) to OpenCV values.

        Returns:
            tuple: (hue segments, (s_low, s_high), (v_low, v_high), target HSV).
        """
        h_min = min(179, int(hsv_window['h_min'] / 2))
        h_max = min(179, int(hsv_window['h_max'] / 2))
        s_low, s_high = int(hsv_window['s_min'] * 255 / 100), int(hsv_window['s_max'] * 255 / 100)
        v_low, v_high = int(hsv_window['v_min'] * 255 / 100), int(hsv_window['v_max'] * 255 / 100)

        if hsv_window['h_min'] > hsv_window['h_max']:
            # Hue wraps around (e.g., 350 deg to 10 deg)
            segments = [(h_min, 179), (0, h_max)]
            h_mid = ((h_min + h_max + ColorUtils.HUE_UNITS) // 2) % ColorUtils.HUE_UNITS
        else:
            segments = [(h_min, h_max)]
            h_mid = (h_min + h_max) // 2

        target = np.array([h_mid, (s_low + s_high) // 2, (v_low + v_high) // 2], dtype=np.uint8)
        return segments, (s_low, s_high), (v_low, v_high), target

    def _build_mask(self, hsv_image):
        """Build the detection mask for whichever settings format is present.

        Returns:
            tuple: (mask, targets, error_message). mask is None when the
                settings hold nothing usable, and error_message says why.
                targets holds one OpenCV HSV colour per configured range.
        """
        # Current format: a list of colours, combined with OR logic.
        hsv_configs = self._literal(self.options.get('hsv_configs'))
        if hsv_configs:
            mask = None
            targets = []
            for hsv_config in hsv_configs:
                if not isinstance(hsv_config, dict):
                    continue
                hsv_ranges = self._literal(hsv_config.get('hsv_ranges'))
                if not hsv_ranges:
                    continue
                this_mask = self._create_mask_from_hsv_ranges(hsv_image, hsv_ranges)
                mask = this_mask if mask is None else cv2.bitwise_or(mask, this_mask)
                targets.append(self._target_for(hsv_config.get('selected_color'), hsv_ranges))

            if mask is None:
                return None, [], "No valid HSV ranges configured"
            return mask, targets, None

        # Legacy format: a single set of ranges.
        hsv_ranges = self._literal(self.options.get('hsv_ranges'))
        if hsv_ranges:
            mask = self._create_mask_from_hsv_ranges(hsv_image, hsv_ranges)
            return mask, [self._target_for(self.options.get('selected_color'), hsv_ranges)], None

        # Oldest dialog format: absolute window.
        hsv_window = self._literal(self.options.get('hsv_window'))
        if hsv_window:
            segments, (s_low, s_high), (v_low, v_high), window_target = self._hsv_window_bounds(hsv_window)
            mask = None
            for h_low, h_high in segments:
                part = cv2.inRange(hsv_image,
                                   np.array([h_low, s_low, v_low], dtype=np.uint8),
                                   np.array([h_high, s_high, v_high], dtype=np.uint8))
                mask = part if mask is None else cv2.bitwise_or(mask, part)
            target = self.target_color_hsv if self.target_color_hsv is not None else window_target
            return mask, [target], None

        # Fallback: a colour plus symmetric thresholds.
        if self.target_color_hsv is None:
            return None, [], "No color selected for HSV Filter"

        bounds = ColorUtils.get_hsv_color_range(
            self.target_color_hsv,
            self.options.get('hue_threshold', 10),
            self.options.get('saturation_threshold', 30),
            self.options.get('value_threshold', 30),
        )
        mask = None
        for lower_bound, upper_bound in bounds:
            part = cv2.inRange(hsv_image, lower_bound, upper_bound)
            mask = part if mask is None else cv2.bitwise_or(mask, part)
        if mask is None:
            return None, [], "No valid HSV configuration found"
        return mask, [self.target_color_hsv], None

    def process_image(self, img, full_path, input_dir, output_dir):
        """Process a single image to identify areas within one or more HSV color ranges.

        Supports both single and multiple HSV range configurations. Handles hue
        wraparound and combines multiple ranges with OR logic.

        Args:
            img: The image to be processed as numpy array (BGR format).
            full_path: The path to the image being analyzed.
            input_dir: The base input folder.
            output_dir: The base output folder.

        Returns:
            AnalysisResult containing the processed image path, list of areas
            of interest, base contour count, and error message if any.
        """
        try:
            img = self._to_bgr8(img)

            # Convert the image from BGR to HSV color space
            hsv_image = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

            mask, targets, error_message = self._build_mask(hsv_image)
            if mask is None:
                return AnalysisResult(full_path, error_message=error_message)

            # Distance from each detected pixel to the nearest configured colour
            hsv_distances = self._calculate_hsv_distances(hsv_image, targets, mask)

            # Identify contours in the masked image
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)

            areas_of_interest, base_contour_count = self.identify_areas_of_interest(img, contours)

            # Add confidence scores to AOIs based on HSV distance
            if areas_of_interest:
                areas_of_interest = self._add_confidence_scores(areas_of_interest, hsv_distances, mask)

            # Optional hue expansion. Runs after confidence so scores reflect
            # the original detection, not the expanded footprint.
            if areas_of_interest and self.hue_expansion > 0:
                areas_of_interest, mask = self._apply_hue_expansion_aois(
                    areas_of_interest, img.shape, hsv_image
                )

            output_path = self._construct_output_path(full_path, input_dir, output_dir)

            # Store mask instead of duplicating image
            mask_path = None
            if areas_of_interest:
                mask_path = self.store_mask(full_path, output_path, mask)

            # Return the mask path instead of output image path
            return AnalysisResult(full_path, mask_path, output_dir, areas_of_interest, base_contour_count)

        except Exception as e:
            self.logger.error(f"Error processing image {full_path} with HSVColorRange: {e}")
            return AnalysisResult(full_path, error_message=str(e))

    def _apply_hue_expansion_aois(self, areas_of_interest, img_shape, hsv_image):
        """Apply iterative hue expansion to each AOI.

        Reference hue per AOI is the circular mean of the AOI's original
        detected pixels (same basis as the AOI thumbnail color). Neighbors
        within +/- hue_expansion (circular distance) that are 8-connected
        through other hue-matching pixels get added. Safety-capped per AOI.
        Area is replaced with convex-hull area of the expanded pixel set.

        Expansion can change what an AOI is, so the result is kept consistent:
        - AOIs whose expanded pixels overlap are the same object and are
          merged into one, instead of being reported once per seed.
        - An expansion that would push an AOI past the maximum area is not
          applied; the AOI keeps its original pixels (as on a safety-cap hit).
        - An AOI that grew gets a centre, radius and outline that enclose its
          new pixels.

        Args:
            areas_of_interest: List of AOIs (dicts are modified in place).
            img_shape: (H, W[, C]) of processing image.
            hsv_image: HxWx3 HSV image.

        Returns:
            (areas_of_interest, combined_mask). combined_mask is uint8 with
            255 on every expanded pixel across all AOIs. The list can be
            shorter than the input when AOIs were merged.
        """
        h, w = int(img_shape[0]), int(img_shape[1])
        combined_mask = np.zeros((h, w), dtype=np.uint8)

        # One entry per surviving AOI, in input order. region is the AOI's
        # pixels as (x0, y0, bool mask cropped to their bounding box), or None
        # for an AOI that has no pixels to expand.
        entries = []

        for aoi in areas_of_interest:
            original_pixels = aoi.get('detected_pixels') or []
            if not original_pixels:
                entries.append({'aoi': aoi, 'region': None, 'seeds': 0, 'changed': False})
                continue

            coords = np.asarray(original_pixels, dtype=np.int32)
            # Clip coords to image bounds for safety (AOIs are at processing resolution).
            coords[:, 0] = np.clip(coords[:, 0], 0, w - 1)
            coords[:, 1] = np.clip(coords[:, 1], 0, h - 1)

            seed_hues = hsv_image[coords[:, 1], coords[:, 0], 0]
            mean_hue = DetectionExpansion.circular_mean_hue(seed_hues)

            seed_region = self._region_from_coords(coords)
            region = seed_region
            if mean_hue is not None:
                expanded_roi, origin = self._expand_aoi_windowed(aoi, coords, mean_hue, hsv_image, h, w)
                expanded_region = self._crop_region(expanded_roi, origin)
                if expanded_region is not None:
                    region = expanded_region

            seed_count = int(np.count_nonzero(seed_region[2]))
            grew = int(np.count_nonzero(region[2])) > seed_count
            if grew and self.max_area and DetectionExpansion.convex_hull_area_from_mask(region[2]) > self.max_area:
                self.logger.warning(
                    f"HSV hue expansion would exceed the maximum area for AOI at {aoi.get('center')}; "
                    "keeping original selection."
                )
                region, grew = seed_region, False

            # Pixels already claimed mean this AOI has grown into an earlier
            # one: fold them together rather than report the object twice.
            owners = self._overlapping_entries(entries, combined_mask, region)
            if owners:
                target = owners[0]
                for other in owners[1:]:
                    self._merge_entries(target, other)
                    entries.remove(other)
                self._merge_entries(target, {'aoi': aoi, 'region': region, 'seeds': seed_count})
                region = target['region']
            else:
                entries.append({'aoi': aoi, 'region': region, 'seeds': seed_count, 'changed': grew})

            x0, y0, roi = region
            combined_mask[y0:y0 + roi.shape[0], x0:x0 + roi.shape[1]][roi] = 255

        for entry in entries:
            if entry['region'] is None:
                continue
            aoi = entry['aoi']
            x0, y0, roi = entry['region']
            ys, xs = np.nonzero(roi)
            aoi['detected_pixels'] = np.stack([xs + x0, ys + y0], axis=1).tolist()
            # Hull area is translation-invariant, so the ROI mask suffices
            aoi['area'] = int(round(DetectionExpansion.convex_hull_area_from_mask(roi)))
            if entry['changed']:
                self._update_expanded_geometry(aoi, roi, x0, y0)

        expanded_aois = [entry['aoi'] for entry in entries]
        # Centres can move, so restore the base class's top-to-bottom ordering.
        expanded_aois.sort(key=lambda item: (item['center'][1], item['center'][0]))
        return expanded_aois, combined_mask

    @staticmethod
    def _region_from_coords(coords):
        """Build a region (x0, y0, bool mask) holding exactly the given (x, y) pixels."""
        x0, y0 = int(coords[:, 0].min()), int(coords[:, 1].min())
        x1, y1 = int(coords[:, 0].max()), int(coords[:, 1].max())
        roi = np.zeros((y1 - y0 + 1, x1 - x0 + 1), dtype=bool)
        roi[coords[:, 1] - y0, coords[:, 0] - x0] = True
        return x0, y0, roi

    @staticmethod
    def _crop_region(roi, origin):
        """Crop a bool window to the bounding box of its True pixels.

        Returns:
            (x0, y0, bool mask), or None when the window holds no pixels.
        """
        ys, xs = np.nonzero(roi)
        if len(xs) == 0:
            return None
        x_min, x_max, y_min, y_max = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
        cropped = roi[y_min:y_max + 1, x_min:x_max + 1].copy()
        return origin[0] + x_min, origin[1] + y_min, cropped

    @staticmethod
    def _regions_overlap(a, b):
        """Return True when two regions share at least one pixel."""
        ax0, ay0, a_roi = a
        bx0, by0, b_roi = b
        x0, y0 = max(ax0, bx0), max(ay0, by0)
        x1 = min(ax0 + a_roi.shape[1], bx0 + b_roi.shape[1])
        y1 = min(ay0 + a_roi.shape[0], by0 + b_roi.shape[0])
        if x1 <= x0 or y1 <= y0:
            return False
        return bool(np.any(
            a_roi[y0 - ay0:y1 - ay0, x0 - ax0:x1 - ax0] & b_roi[y0 - by0:y1 - by0, x0 - bx0:x1 - bx0]
        ))

    def _overlapping_entries(self, entries, combined_mask, region):
        """Return the earlier entries whose pixels the given region overlaps."""
        x0, y0, roi = region
        claimed = combined_mask[y0:y0 + roi.shape[0], x0:x0 + roi.shape[1]]
        # Cheap test first: nearly every AOI overlaps nothing.
        if not np.any(claimed[roi]):
            return []
        return [entry for entry in entries
                if entry['region'] is not None and self._regions_overlap(entry['region'], region)]

    def _merge_entries(self, target, other):
        """Fold another AOI's pixels and score into target."""
        ax0, ay0, a_roi = target['region']
        bx0, by0, b_roi = other['region']
        x0, y0 = min(ax0, bx0), min(ay0, by0)
        x1 = max(ax0 + a_roi.shape[1], bx0 + b_roi.shape[1])
        y1 = max(ay0 + a_roi.shape[0], by0 + b_roi.shape[0])
        merged = np.zeros((y1 - y0, x1 - x0), dtype=bool)
        merged[ay0 - y0:ay0 - y0 + a_roi.shape[0], ax0 - x0:ax0 - x0 + a_roi.shape[1]] |= a_roi
        merged[by0 - y0:by0 - y0 + b_roi.shape[0], bx0 - x0:bx0 - x0 + b_roi.shape[1]] |= b_roi

        # The merged score is the mean colour distance over both sets of
        # original pixels, which is what one AOI covering both would have had.
        a_aoi, b_aoi = target['aoi'], other['aoi']
        total = target['seeds'] + other['seeds']
        if total > 0 and 'raw_score' in a_aoi and 'raw_score' in b_aoi:
            mean_distance = (a_aoi['raw_score'] * target['seeds'] + b_aoi['raw_score'] * other['seeds']) / total
            a_aoi['raw_score'] = round(float(mean_distance), 3)
            a_aoi['confidence'] = self._confidence_from_distance(mean_distance)

        target['region'] = (x0, y0, merged)
        target['seeds'] = total
        target['changed'] = True

    def _update_expanded_geometry(self, aoi, roi, x0, y0):
        """Give an AOI a centre, radius and outline that enclose its expanded pixels."""
        contours, _ = cv2.findContours(roi.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return
        outline = np.vstack([cnt.reshape(-1, 2) for cnt in contours]).astype(np.int32) + (x0, y0)
        hull = cv2.convexHull(outline.astype(np.int32))
        (cx, cy), radius = cv2.minEnclosingCircle(hull)
        aoi['center'] = (int(cx), int(cy))
        aoi['radius'] = int(radius) + self.aoi_radius
        aoi['contour'] = hull.reshape(-1, 2).tolist()

    def _expand_aoi_windowed(self, aoi, coords, mean_hue, hsv_image, h, w):
        """Run one AOI's hue flood inside a bounded, growable window.

        Same windowing discipline as MRMapService._expand_single_aoi: running
        the full-frame hue mask and flood per AOI made expansion cost scale
        with (AOIs x image area). A flood that does not touch a window border
        with image beyond it equals the global flood exactly; if it does, the
        window grows 4x and re-runs, degrading to the old full-frame behavior
        in the worst case. A safety-cap overflow inside the window implies
        overflow globally, so cap decisions are exact.

        Args:
            aoi (dict): The AOI being expanded (used for logging only).
            coords (np.ndarray): (N, 2) clipped detected pixels as (x, y).
            mean_hue (float): Circular mean hue of the original pixels.
            hsv_image: Full-frame HSV image.
            h, w (int): Full-frame dimensions.

        Returns:
            tuple: (expanded bool ROI mask, (x0, y0) window origin).
        """
        xmin, ymin = int(coords[:, 0].min()), int(coords[:, 1].min())
        xmax, ymax = int(coords[:, 0].max()), int(coords[:, 1].max())
        safety_cap = DetectionExpansion.compute_safety_cap([xmin, ymin, xmax, ymax])

        margin = max(128, xmax - xmin + 1, ymax - ymin + 1)
        while True:
            x0, y0 = max(0, xmin - margin), max(0, ymin - margin)
            x1, y1 = min(w, xmax + 1 + margin), min(h, ymax + 1 + margin)

            seed_roi = np.zeros((y1 - y0, x1 - x0), dtype=bool)
            seed_roi[coords[:, 1] - y0, coords[:, 0] - x0] = True

            hue_ok = DetectionExpansion.hue_distance_mask(
                hsv_image[y0:y1, x0:x1], mean_hue, self.hue_expansion,
                sat_floor=self.hue_expansion_sat_floor,
                val_floor=self.hue_expansion_val_floor,
            )
            expanded, cap_hit = DetectionExpansion.expand_hue_flood(seed_roi, hue_ok, safety_cap)
            if cap_hit:
                self.logger.warning(
                    f"HSV hue expansion cap hit for AOI at {aoi.get('center')}; keeping original selection."
                )
                # Seeds never touch an open border (the window wraps their
                # bounding rect with margin), so this result is final
                return seed_roi, (x0, y0)

            touches_open_border = (
                (y0 > 0 and expanded[0, :].any())
                or (y1 < h and expanded[-1, :].any())
                or (x0 > 0 and expanded[:, 0].any())
                or (x1 < w and expanded[:, -1].any())
            )
            if not touches_open_border:
                return expanded, (x0, y0)
            if x0 == 0 and y0 == 0 and x1 == w and y1 == h:
                return expanded, (x0, y0)
            margin *= 4

    def _calculate_hsv_distances(self, hsv_image, target_hsv, mask):
        """
        Calculate HSV distance from each detected pixel to the nearest target color.
        Only calculates for detected pixels (where mask > 0).

        Args:
            hsv_image (numpy.ndarray): Image in HSV color space
            target_hsv: One target HSV color [H, S, V], or a list of them (one
                per configured color). A pixel is scored against whichever
                target it is closest to, so a match for the second configured
                color is not penalised for being far from the first.
            mask (numpy.ndarray): Binary detection mask

        Returns:
            numpy.ndarray: Distance values for each pixel (same shape as mask),
                0 where the pixel was not detected.
        """
        distances = np.zeros(hsv_image.shape[:2], dtype=np.float32)

        targets = np.asarray(target_hsv, dtype=np.float32)
        if targets.size == 0:
            return distances
        targets = targets.reshape(-1, 3)

        detected = mask > 0
        pixels = hsv_image[detected].astype(np.float32)
        if pixels.size == 0:
            return distances

        hue_units = float(ColorUtils.HUE_UNITS)
        nearest = None
        for target_h, target_s, target_v in targets:
            # Hue is circular (0-179 in OpenCV, wrapping at 180)
            h_diff = np.abs(pixels[:, 0] - target_h)
            h_dist = np.minimum(h_diff, hue_units - h_diff) / hue_units

            # Saturation and value are linear (0-255)
            s_dist = np.abs(pixels[:, 1] - target_s) / 255.0
            v_dist = np.abs(pixels[:, 2] - target_v) / 255.0

            # Combined Euclidean distance in HSV space
            # Weight hue more heavily as it's the primary discriminator
            distance = np.sqrt(2.0 * h_dist ** 2 + s_dist ** 2 + v_dist ** 2)
            nearest = distance if nearest is None else np.minimum(nearest, distance)

        distances[detected] = nearest
        return distances

    @staticmethod
    def _confidence_from_distance(mean_distance):
        """Convert a mean color distance to a 0-100 confidence.

        The scale is fixed: 100 is an exact match for a configured color and 0
        is the farthest any color can be from it. A score therefore means the
        same thing in every image and for any number of AOIs.
        """
        score = (1.0 - float(mean_distance) / MAX_HSV_DISTANCE) * 100.0
        return round(max(0.0, min(100.0, score)), 1)

    def _add_confidence_scores(self, areas_of_interest, hsv_distances, mask):
        """
        Adds confidence scores to AOIs based on HSV color distances.
        Lower distance = better color match = higher confidence.

        Args:
            areas_of_interest (list): List of AOI dictionaries, with pixel
                coordinates at processing resolution (the same resolution as
                hsv_distances). AnalyzeService converts them to original
                resolution only after process_image returns.
            hsv_distances (numpy.ndarray): HSV distance values for each pixel
            mask (numpy.ndarray): Binary detection mask

        Returns:
            list: AOIs with added confidence scores
        """
        if not np.any(mask):
            return areas_of_interest

        height, width = hsv_distances.shape[:2]

        for aoi in areas_of_interest:
            aoi_distances = np.empty(0, dtype=np.float32)
            detected_pixels = aoi.get('detected_pixels', [])
            if len(detected_pixels) > 0:
                points = np.asarray(detected_pixels, dtype=np.int64).reshape(-1, 2)
                xs, ys = points[:, 0], points[:, 1]
                inside = (xs >= 0) & (xs < width) & (ys >= 0) & (ys < height)
                aoi_distances = hsv_distances[ys[inside], xs[inside]]

            if aoi_distances.size > 0:
                mean_distance = float(np.mean(aoi_distances))
                aoi['confidence'] = self._confidence_from_distance(mean_distance)
                aoi['raw_score'] = round(mean_distance, 3)
            else:
                # No usable pixels, set low confidence
                aoi['confidence'] = 0.0
                aoi['raw_score'] = 0.0
            aoi['score_type'] = 'color_distance'
            aoi['score_method'] = 'mean'

        return areas_of_interest
