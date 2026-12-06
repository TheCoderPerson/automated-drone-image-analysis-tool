import numpy as np
import cv2

from helpers.AOIPixelHelper import in_bounds_coordinates
from helpers.ColorUtils import ColorUtils
from algorithms.AlgorithmService import AlgorithmService, AnalysisResult
from algorithms import DetectionExpansion
from algorithms.images.HSVColorRange.services.HSVColorRangeOptions import HSVOptionsError, parse_hsv_configs
from core.services.LoggerService import LoggerService

# Weight of hue against saturation and value (1 each) in the confidence
# score: hue is what tells one colour from another.
HUE_WEIGHT = 2.0


def _percent_to_u8(value):
    """Clamp a 0-100 percentage to the OpenCV 0-255 uint8 range."""
    try:
        pct = float(value or 0)
    except (TypeError, ValueError):
        return 0
    pct = max(0.0, min(100.0, pct))
    return int(round(pct / 100.0 * 255.0))


def _side_distance(diff, minus, plus):
    """|diff| as a fraction of the range offset on its side of the centre.

    Clipped to 1: bounds are whole OpenCV units, so a pixel can sit up to
    half a unit past an offset and still be inside the range. A zero offset
    is treated as half a unit for the same reason.
    """
    window = np.where(diff < 0, minus, plus)
    return np.clip(np.abs(diff) / np.maximum(window, 0.5), 0.0, 1.0)


class HSVColorRangeService(AlgorithmService):
    """Service that executes the HSV Color Range algorithm.

    Detects areas within one or more HSV color ranges, combined with OR logic,
    with hue wraparound handling. Options in every saved format are read by
    HSVColorRangeOptions.parse_hsv_configs.

    Attributes:
        target_color_hsv: First colour's centre in OpenCV units, kept for
            callers of the single-colour era.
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

        # Optional hue expansion; default 0 (off). It only adds pixels to the
        # highlight the viewer draws - see _apply_hue_expansion_aois.
        self.hue_expansion = int(options.get('hue_expansion', 0) or 0)
        self.hue_expansion_sat_floor = _percent_to_u8(options.get('hue_expansion_sat_floor', 0))
        self.hue_expansion_val_floor = _percent_to_u8(options.get('hue_expansion_val_floor', 0))

        self.target_color_hsv = None
        self._config_error = None
        try:
            configs = parse_hsv_configs(self.options)
        except HSVOptionsError as exc:
            configs = []
            self._config_error = str(exc)
        self._specs = [self._build_spec(config) for config in configs]

        if configs:
            first = configs[0]['hsv_ranges']
            self.target_color_hsv = np.array([int(round(first['h'] * 180)) % 180,
                                              ColorUtils.fraction_to_u8(first['s']),
                                              ColorUtils.fraction_to_u8(first['v'])], dtype=np.uint8)

    @staticmethod
    def _build_spec(config):
        """One configured colour in the form detection and scoring use.

        Args:
            config (dict): An entry from parse_hsv_configs.

        Returns:
            dict: 'bounds' (cv2.inRange pairs), 'centre' and the six offsets
                in OpenCV units, and 'use_hue' - False when every hue is
                accepted (a full hue window, or a white, grey or black target),
                so hue plays no part in its confidence either.
        """
        r = config['hsv_ranges']
        bounds = config.get('bounds') or ColorUtils.hsv_ranges_to_bounds(r, ignore_hue_when_achromatic=True)
        every_hue = any(int(lo[0]) == 0 and int(hi[0]) == 179 for lo, hi in bounds)
        return {
            'bounds': bounds,
            'centre': ((r['h'] * 180.0) % 180.0, r['s'] * 255.0, r['v'] * 255.0),
            'h_minus': r['h_minus'] * 180.0, 'h_plus': r['h_plus'] * 180.0,
            's_minus': r['s_minus'] * 255.0, 's_plus': r['s_plus'] * 255.0,
            'v_minus': r['v_minus'] * 255.0, 'v_plus': r['v_plus'] * 255.0,
            'use_hue': not every_hue,
        }

    def _create_mask_from_hsv_ranges(self, hsv_image, hsv_ranges):
        """Create a mask from one fractional HSV range.

        Handles hue wraparound for OpenCV HSV format (H: 0-179, S/V: 0-255),
        and accepts every hue for a white, grey or black centre.

        Args:
            hsv_image: Image in HSV color space as numpy array.
            hsv_ranges: Dictionary with h, s, v, h_minus, h_plus, s_minus,
                s_plus, v_minus, v_plus keys.

        Returns:
            Binary mask as numpy array (0 or 255).
        """
        return self._mask_from_bounds(
            hsv_image, ColorUtils.hsv_ranges_to_bounds(hsv_ranges, ignore_hue_when_achromatic=True))

    @staticmethod
    def _mask_from_bounds(hsv_image, bounds):
        """OR of cv2.inRange over every (lower, upper) pair."""
        mask = None
        for lower, upper in bounds:
            span = cv2.inRange(hsv_image, lower, upper)
            mask = span if mask is None else cv2.bitwise_or(mask, span)
        return mask

    def process_image(self, img, full_path, input_dir, output_dir):
        """Process a single image to identify areas within one or more HSV color ranges.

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
            if self._config_error:
                return AnalysisResult(full_path, error_message=f"Unreadable HSV Color Range options: {self._config_error}")
            if not self._specs:
                if self.options.get('hsv_configs'):
                    return AnalysisResult(full_path, error_message="No valid HSV ranges configured")
                return AnalysisResult(full_path, error_message="No color selected for HSV Filter")

            hsv_image = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
            mask = None
            for spec in self._specs:
                this_mask = self._mask_from_bounds(hsv_image, spec['bounds'])
                mask = this_mask if mask is None else cv2.bitwise_or(mask, this_mask)

            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            areas_of_interest, base_contour_count = self.identify_areas_of_interest(img, contours)

            if areas_of_interest:
                self._add_confidence_scores(areas_of_interest, hsv_image)

                # Hue expansion is for display: it adds pixels to the stored
                # mask, which the viewer highlights, and leaves every AOI's
                # pixels, area, position and confidence as detected.
                if self.hue_expansion > 0:
                    mask = cv2.bitwise_or(mask, self._apply_hue_expansion_aois(areas_of_interest, img.shape, hsv_image))

            output_path = self._construct_output_path(full_path, input_dir, output_dir)

            # Store mask instead of duplicating image
            mask_path = None
            if areas_of_interest:
                mask_path = self.store_mask(full_path, output_path, mask)

            # Return the mask path instead of output image path
            return AnalysisResult(full_path, mask_path, output_dir, areas_of_interest, base_contour_count)

        except Exception as e:
            self.logger.error(f"HSV Color Range failed on image {full_path}: {e}")
            return AnalysisResult(full_path, error_message=str(e))

    def _apply_hue_expansion_aois(self, areas_of_interest, img_shape, hsv_image):
        """Pixels hue expansion adds around each AOI, for display only.

        Reference hue per AOI is the circular mean of the AOI's detected
        pixels (same basis as the AOI thumbnail color). Neighbors within
        +/- hue_expansion (circular distance) that are 8-connected through
        other hue-matching pixels are added. Safety-capped per AOI.

        The AOIs are not modified: expansion shows the operator how far a
        colour runs, and must not change what was detected - an AOI's size,
        position and confidence stay those of its detected pixels.

        Args:
            areas_of_interest: List of AOIs, at processing resolution.
            img_shape: (H, W[, C]) of processing image.
            hsv_image: HxWx3 HSV image.

        Returns:
            np.ndarray: uint8 mask, 255 on every pixel an expansion reached
                (detected pixels included).
        """
        h, w = int(img_shape[0]), int(img_shape[1])
        expansion_mask = np.zeros((h, w), dtype=np.uint8)

        for aoi in areas_of_interest:
            xs, ys = in_bounds_coordinates(aoi.get('detected_pixels'), (h, w))
            if xs is None:
                continue
            coords = np.stack([xs, ys], axis=1).astype(np.int32)

            mean_hue = DetectionExpansion.circular_mean_hue(hsv_image[ys, xs, 0])
            if mean_hue is None:
                continue

            expanded_roi, (x0, y0) = self._expand_aoi_windowed(aoi, coords, mean_hue, hsv_image, h, w)
            roi_view = expansion_mask[y0:y0 + expanded_roi.shape[0], x0:x0 + expanded_roi.shape[1]]
            roi_view[expanded_roi] = 255

        return expansion_mask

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
            coords (np.ndarray): (N, 2) in-bounds detected pixels as (x, y).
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
                    f"HSV hue expansion cap hit for AOI at {aoi.get('center')}; showing it unexpanded."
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

    def _pixel_distances(self, hsv_pixels):
        """How far each pixel sits from the centre of the range that detected it.

        Each channel's offset from the centre is divided by the range offset on
        that side, so 0 is the configured colour exactly and 1 is the edge of
        the range the operator set. Hue difference is measured round the
        circle. A pixel inside several colours' ranges takes its best match;
        it is never scored against a colour whose range it is outside.

        Args:
            hsv_pixels (np.ndarray): (N, 3) uint8 HSV values.

        Returns:
            np.ndarray: (N,) distances in 0-1; NaN for a pixel inside no range.
        """
        px = hsv_pixels.astype(np.float64)
        best = np.full(len(px), np.inf)
        for spec in self._specs:
            inside = np.zeros(len(px), dtype=bool)
            for lower, upper in spec['bounds']:
                inside |= np.all((hsv_pixels >= lower) & (hsv_pixels <= upper), axis=1)
            if not inside.any():
                continue

            h_c, s_c, v_c = spec['centre']
            ns = _side_distance(px[:, 1] - s_c, spec['s_minus'], spec['s_plus'])
            nv = _side_distance(px[:, 2] - v_c, spec['v_minus'], spec['v_plus'])
            if spec['use_hue']:
                dh = (px[:, 0] - h_c + 90.0) % 180.0 - 90.0
                nh = _side_distance(dh, spec['h_minus'], spec['h_plus'])
                distance = np.sqrt((HUE_WEIGHT * nh ** 2 + ns ** 2 + nv ** 2) / (HUE_WEIGHT + 2.0))
            else:
                distance = np.sqrt((ns ** 2 + nv ** 2) / 2.0)
            best = np.where(inside, np.minimum(best, distance), best)

        best[np.isinf(best)] = np.nan
        return best

    def _add_confidence_scores(self, areas_of_interest, hsv_image):
        """Score each AOI by how closely its pixels match the configured colours.

        Confidence is 100 * (1 - mean pixel distance) - see _pixel_distances.
        It is absolute: it does not depend on the other detections in the
        image, so scores compare across images, and a single exact match
        scores 100. Only pixels that matched a colour are scored: an AOI's
        detected_pixels fill its outline, holes included - a dark logo on a
        jacket - and a hole says nothing about how well the jacket matched.

        Must run before transform_aois_to_original_resolution: detected_pixels
        and hsv_image are both at processing resolution here.

        Args:
            areas_of_interest (list): AOI dicts; updated in place.
            hsv_image (np.ndarray): Processing-resolution HSV image.

        Returns:
            list: The same AOIs.
        """
        for aoi in areas_of_interest:
            xs, ys = in_bounds_coordinates(aoi.get('detected_pixels'), hsv_image.shape)
            distances = self._pixel_distances(hsv_image[ys, xs]) if xs is not None else np.empty(0)
            distances = distances[~np.isnan(distances)]
            mean_distance = float(distances.mean()) if distances.size else 1.0
            aoi['confidence'] = round((1.0 - mean_distance) * 100.0, 1)
            aoi['score_type'] = 'color_distance'
            aoi['raw_score'] = round(mean_distance, 3)
            aoi['score_method'] = 'mean'
        return areas_of_interest
