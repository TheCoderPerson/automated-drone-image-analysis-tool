import math

import numpy as np
import cv2


class ColorUtils:
    """Provides functions to aid in the manipulation of colors.

    Hue convention used across the HSV colour tools: a hue, or the width of a
    hue range, is stored as a fraction of the full hue circle (0-1). OpenCV's
    8-bit hue is 2 degrees per unit and wraps at 180, so a fraction converts to
    OpenCV units by multiplying by HUE_UNITS and rounding to the nearest unit.
    Every screen and service must convert through the helpers below so that
    what a screen shows is what a service detects.
    """

    # OpenCV 8-bit hue takes the values 0-179 and wraps at 180.
    HUE_UNITS = 180

    @staticmethod
    def _round_half_up(value):
        """Round to the nearest integer, halves upward (unlike round())."""
        return int(math.floor(float(value) + 0.5))

    @staticmethod
    def _as_float(value):
        """Return value as a finite float, or 0.0 when it is not a number."""
        try:
            number = float(value)
        except (TypeError, ValueError):
            return 0.0
        return number if math.isfinite(number) else 0.0

    @staticmethod
    def hue_fraction_to_cv(hue):
        """Convert a hue given as a fraction of the circle to OpenCV units.

        Args:
            hue: Hue as a fraction of the full circle. Qt reports -1 for
                colours that have no hue (white, grey, black); any negative or
                non-numeric value is treated as hue 0, which is the hue OpenCV
                itself assigns to such pixels.

        Returns:
            int: Hue in OpenCV units, 0-179.
        """
        number = ColorUtils._as_float(hue)
        if number < 0:
            return 0
        return ColorUtils._round_half_up(number * ColorUtils.HUE_UNITS) % ColorUtils.HUE_UNITS

    @staticmethod
    def hue_width_fraction_to_cv(width):
        """Convert the width of a hue range (fraction of the circle) to OpenCV units.

        Args:
            width: Width as a fraction of the full circle.

        Returns:
            int: Width in OpenCV units, never negative.
        """
        return max(0, ColorUtils._round_half_up(ColorUtils._as_float(width) * ColorUtils.HUE_UNITS))

    @staticmethod
    def cv_hue_to_fraction(units):
        """Convert a hue or hue width in OpenCV units to a fraction of the circle."""
        return ColorUtils._as_float(units) / ColorUtils.HUE_UNITS

    @staticmethod
    def unit_fraction_to_u8(value):
        """Convert a 0-1 saturation or value fraction to the OpenCV 0-255 scale."""
        return max(0, min(255, ColorUtils._round_half_up(ColorUtils._as_float(value) * 255)))

    @staticmethod
    def hsv_fraction_ranges_to_cv_window(hsv_ranges):
        """Convert a fractional HSV range description to integer OpenCV values.

        Args:
            hsv_ranges (dict): Centre colour 'h', 's', 'v' and the range widths
                'h_minus', 'h_plus', 's_minus', 's_plus', 'v_minus', 'v_plus',
                all as 0-1 fractions. Missing widths count as zero.

        Returns:
            dict: 'center' (h, s, v) in OpenCV units, 'h_minus' and 'h_plus' in
                hue units, and the clamped bounds 's_low', 's_high', 'v_low',
                'v_high'.

        Raises:
            ValueError: If the centre colour is missing.
        """
        missing = [key for key in ('h', 's', 'v') if key not in hsv_ranges]
        if missing:
            raise ValueError(f"HSV range is missing its centre colour ({', '.join(missing)})")

        h_center = ColorUtils.hue_fraction_to_cv(hsv_ranges['h'])
        s_center = ColorUtils.unit_fraction_to_u8(hsv_ranges['s'])
        v_center = ColorUtils.unit_fraction_to_u8(hsv_ranges['v'])

        return {
            'center': (h_center, s_center, v_center),
            'h_minus': ColorUtils.hue_width_fraction_to_cv(hsv_ranges.get('h_minus', 0)),
            'h_plus': ColorUtils.hue_width_fraction_to_cv(hsv_ranges.get('h_plus', 0)),
            's_low': max(0, s_center - ColorUtils.unit_fraction_to_u8(hsv_ranges.get('s_minus', 0))),
            's_high': min(255, s_center + ColorUtils.unit_fraction_to_u8(hsv_ranges.get('s_plus', 0))),
            'v_low': max(0, v_center - ColorUtils.unit_fraction_to_u8(hsv_ranges.get('v_minus', 0))),
            'v_high': min(255, v_center + ColorUtils.unit_fraction_to_u8(hsv_ranges.get('v_plus', 0))),
        }

    @staticmethod
    def hue_span_to_cv_segments(h_center, h_minus, h_plus):
        """Split a hue range into the contiguous OpenCV segments it covers.

        Args:
            h_center (int): Centre hue in OpenCV units.
            h_minus (int): Width below the centre in OpenCV units.
            h_plus (int): Width above the centre in OpenCV units.

        Returns:
            list[tuple[int, int]]: One (low, high) pair when the range does not
                cross the 179/0 boundary or covers the whole circle, otherwise
                two pairs: the part up to 179 first, then the part from 0.
        """
        units = ColorUtils.HUE_UNITS
        h_center = int(h_center) % units
        h_minus = max(0, int(h_minus))
        h_plus = max(0, int(h_plus))

        # The range holds h_minus + h_plus + 1 hue values; 180 is every hue.
        if h_minus + h_plus + 1 >= units:
            return [(0, units - 1)]

        low = (h_center - h_minus) % units
        high = (h_center + h_plus) % units
        if low <= high:
            return [(low, high)]
        return [(low, units - 1), (0, high)]

    @staticmethod
    def hsv_fraction_ranges_to_cv_bounds(hsv_ranges):
        """Build the cv2.inRange bounds for a fractional HSV range description.

        Handles hue wraparound and ranges that cover the whole hue circle, and
        never produces an out-of-range bound, whatever the input.

        Args:
            hsv_ranges (dict): See hsv_fraction_ranges_to_cv_window.

        Returns:
            list[tuple[np.ndarray, np.ndarray]]: One or two (lower, upper)
                uint8 pairs; a pixel is in range if it is inside any pair.
        """
        window = ColorUtils.hsv_fraction_ranges_to_cv_window(hsv_ranges)
        segments = ColorUtils.hue_span_to_cv_segments(window['center'][0], window['h_minus'], window['h_plus'])
        return [
            (np.array([low, window['s_low'], window['v_low']], dtype=np.uint8),
             np.array([high, window['s_high'], window['v_high']], dtype=np.uint8))
            for low, high in segments
        ]

    @staticmethod
    def hsv_mask_from_fraction_ranges(hsv_image, hsv_ranges):
        """Return the 0/255 mask of pixels inside a fractional HSV range.

        Args:
            hsv_image (np.ndarray): Image in OpenCV HSV space.
            hsv_ranges (dict): See hsv_fraction_ranges_to_cv_window.

        Returns:
            np.ndarray: uint8 mask, 255 where the pixel is in range.
        """
        mask = None
        for lower, upper in ColorUtils.hsv_fraction_ranges_to_cv_bounds(hsv_ranges):
            part = cv2.inRange(hsv_image, lower, upper)
            mask = part if mask is None else cv2.bitwise_or(mask, part)
        return mask

    @staticmethod
    def circular_hue_stats(hues):
        """Summarise OpenCV hue samples without breaking at the 179/0 boundary.

        Red straddles that boundary, so a plain average of hues such as 2 and
        178 lands on the opposite side of the circle. This uses the circular
        mean and measures each sample's distance around the circle from it.

        Args:
            hues: Hue samples in OpenCV units (0-179).

        Returns:
            tuple[float, float, float] | None: (mean, minus, plus) in OpenCV
                units, where minus and plus are how far the samples reach below
                and above the mean. None when there are no samples.
        """
        samples = np.asarray(hues, dtype=np.float64).ravel()
        if samples.size == 0:
            return None

        units = ColorUtils.HUE_UNITS
        angles = samples * (2.0 * np.pi / units)
        mean_sin, mean_cos = np.sin(angles).mean(), np.cos(angles).mean()
        if math.hypot(mean_sin, mean_cos) < 1e-9:
            # Samples spread evenly around the circle have no circular mean.
            mean = float(samples.mean())
        else:
            mean = float(np.arctan2(mean_sin, mean_cos) * (units / (2.0 * np.pi))) % units

        offsets = ((samples - mean + units / 2.0) % units) - units / 2.0
        return mean, max(0.0, float(-offsets.min())), max(0.0, float(offsets.max()))

    @staticmethod
    def hue_samples_to_cv_segments(hues, tolerance=0):
        """Return the hue segments that cover a set of OpenCV hue samples.

        The samples' spread is measured around their circular mean, so samples
        either side of the 179/0 boundary give a narrow range that wraps
        instead of one spanning almost the whole scale.

        Args:
            hues: Hue samples in OpenCV units (0-179).
            tolerance (int): Extra units added to each end of the range.

        Returns:
            list[tuple[int, int]]: One (low, high) pair, or two when the range
                wraps. Empty when there are no samples.
        """
        stats = ColorUtils.circular_hue_stats(hues)
        if stats is None:
            return []
        mean, minus, plus = stats
        center = ColorUtils._round_half_up(mean)
        low = ColorUtils._round_half_up(mean - minus) - max(0, int(tolerance))
        high = ColorUtils._round_half_up(mean + plus) + max(0, int(tolerance))
        return ColorUtils.hue_span_to_cv_segments(center % ColorUtils.HUE_UNITS, center - low, high - center)

    @staticmethod
    def get_rgb_color_range(
        rgb, r_range, g_range, b_range
    ):
        """
        Calculate a color range based on a base RGB color and specified ranges for each color channel.

        Args:
            rgb (tuple[int, int, int]): The RGB values representing the base color.
            r_range (int): The range for the red channel.
            g_range (int): The range for the green channel.
            b_range (int): The range for the blue channel.

        Returns:
            tuple[tuple[int, int, int], tuple[int, int, int]]: The RGB values
                representing the minimum and maximum colors for the specified range.
        """
        upper_r = min(rgb[0] + r_range, 255)
        upper_g = min(rgb[1] + g_range, 255)
        upper_b = min(rgb[2] + b_range, 255)

        lower_r = max(rgb[0] - r_range, 0)
        lower_g = max(rgb[1] - g_range, 0)
        lower_b = max(rgb[2] - b_range, 0)

        return (lower_r, lower_g, lower_b), (upper_r, upper_g, upper_b)

    @staticmethod
    def get_hsv_color_range(hsv, h_range, s_range, v_range):
        """
        Calculate HSV color ranges based on a base HSV color and specified thresholds.
        Handles hue wraparound for OpenCV (H: 0-179, S: 0-255, V: 0-255).

        Args:
            hsv (tuple[int, int, int]): The base HSV color (OpenCV range: H=0-179, S/V=0-255).
            h_range (int): Allowed hue deviation (distance from target H).
            s_range (int): Allowed saturation deviation.
            v_range (int): Allowed value (brightness) deviation.

        Returns:
            list[tuple[np.ndarray, np.ndarray]]:
                A list of (lower, upper) pairs for use with cv2.inRange.
                One pair if no wraparound, two pairs if wraparound occurs.
        """
        target_h, target_s, target_v = [int(x) for x in hsv]

        # Saturation and value (no wraparound needed)
        lower_s = max(0, target_s - s_range)
        upper_s = min(255, target_s + s_range)
        lower_v = max(0, target_v - v_range)
        upper_v = min(255, target_v + v_range)

        # Hue wraparound logic (OpenCV H is 0-179)
        lower_h = target_h - h_range
        upper_h = target_h + h_range

        if h_range >= 90:
            # Select all hues
            lower_bound = np.array([0, lower_s, lower_v])
            upper_bound = np.array([179, upper_s, upper_v])
            return [(lower_bound, upper_bound)]

        elif lower_h < 0:
            # Wraps around, e.g., H=5, h_range=10 => H in [175,179] and [0,15]
            lower_bound1 = np.array([180 + lower_h, lower_s, lower_v])
            upper_bound1 = np.array([179, upper_s, upper_v])
            lower_bound2 = np.array([0, lower_s, lower_v])
            upper_bound2 = np.array([upper_h, upper_s, upper_v])
            return [
                (lower_bound1, upper_bound1),
                (lower_bound2, upper_bound2)
            ]
        elif upper_h > 179:
            # Wraps around, e.g., H=175, h_range=10 => H in [165,179] and [0,5]
            lower_bound1 = np.array([lower_h, lower_s, lower_v])
            upper_bound1 = np.array([179, upper_s, upper_v])
            lower_bound2 = np.array([0, lower_s, lower_v])
            upper_bound2 = np.array([upper_h - 180, upper_s, upper_v])
            return [
                (lower_bound1, upper_bound1),
                (lower_bound2, upper_bound2)
            ]
        else:
            # Normal case, no wraparound
            lower_bound = np.array([lower_h, lower_s, lower_v])
            upper_bound = np.array([upper_h, upper_s, upper_v])
            return [(lower_bound, upper_bound)]

    @staticmethod
    def parse_rgb_string(value):
        """Parse RGB values from string like '(0, 85, 255)' or similar formats.

        Args:
            value (str): String containing RGB values.

        Returns:
            tuple: RGB values as (r,g,b) tuple, or None if parsing fails.
        """
        if isinstance(value, str):
            # Remove parentheses, brackets, etc.
            clean_str = value.strip('()[]{}')
            try:
                # Split on commas and convert to integers
                parts = [int(x.strip()) for x in clean_str.split(',')]
                if len(parts) == 3:
                    return tuple(parts)
            except Exception:
                return None
        return None
