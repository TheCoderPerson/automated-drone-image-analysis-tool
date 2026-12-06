import math

import numpy as np
import cv2


class ColorUtils:
    """Provides functions to aid in the manipulation of colors."""

    # A target whose centre saturation is below this fraction is white, grey
    # or black. Its hue is not defined - QColor reports -1, OpenCV reports 0 -
    # so a hue window built around it is arbitrary: it is centred on red, so it
    # keeps warm whites and drops the cool, shaded whites beside them.
    ACHROMATIC_SATURATION = 0.10

    # Tolerance a newly added HSV colour starts with, in OpenCV units
    # (hue +/- 15 = +/- 30 degrees; saturation and value +/- 75 of 255). This is
    # the wizard's default "Moderate" preset, so both UIs start a colour the
    # same way, and its 60 degree hue window is inside the 60 degree limit the
    # HSV picker flags as too wide.
    DEFAULT_HSV_TOLERANCE = (15, 75, 75)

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
    def hue_fraction_to_opencv(fraction):
        """A hue, or hue offset, stored as a fraction of 360 degrees, in OpenCV units.

        OpenCV hue runs 0-179 in 2-degree steps, so a full turn is 180 units.
        Scaling by 179 and truncating put each bound up to 2 degrees off the
        value typed. Rounding also reads back offsets stored as units / 179
        (presets, saved settings) unchanged for anything under 90 units.

        Args:
            fraction (float): Hue as a fraction of 360 degrees; may be negative
                or past 1 for a bound that wraps.

        Returns:
            int: Hue in OpenCV units, unwrapped.
        """
        return int(round(fraction * 180))

    @staticmethod
    def opencv_hue_spans(low, high):
        """Split an unclamped OpenCV hue range into the spans cv2.inRange needs.

        Hue is circular, so a range reaching below 0 or past 179 continues from
        the other end. Clamping the bounds before checking for a wrap - the
        mistake this replaces - makes a wrapping range look like it never wraps
        and silently drops the part across 0.

        Args:
            low (int): Lower hue bound in OpenCV units, unclamped.
            high (int): Upper hue bound in OpenCV units, unclamped.

        Returns:
            list[tuple[int, int]]: One (low, high) span, or two when it wraps.
        """
        if high - low >= 179:
            return [(0, 179)]
        shift = (low // 180) * 180  # bring low into 0..179; high moves with it
        low, high = low - shift, high - shift
        if high > 179:
            return [(low, 179), (0, high - 180)]
        return [(low, high)]

    @staticmethod
    def fraction_to_u8(fraction):
        """A saturation or value bound stored as a fraction, in OpenCV units.

        Rounds to the nearest unit and clamps to 0-255. Truncating the centre
        and the offset separately - the mistake this replaces - lost up to two
        units, so an upper bound typed as 100% usually landed on 253 or 254 and
        dropped fully saturated or fully bright pixels.

        Args:
            fraction (float): Bound as a fraction of full scale; may fall
                outside 0-1 when an offset reaches past either end.

        Returns:
            int: The bound in 0-255.
        """
        return int(min(255, max(0, math.floor(float(fraction) * 255 + 0.5))))

    @staticmethod
    def default_hsv_offsets():
        """The default tolerance as the fractional offsets HSV ranges store.

        Returns:
            dict: 'h_minus', 'h_plus', 's_minus', 's_plus', 'v_minus' and
                'v_plus' for DEFAULT_HSV_TOLERANCE. Hue offsets are fractions
                of 360 degrees, so an OpenCV unit is 1/180 of one.
        """
        h, s, v = ColorUtils.DEFAULT_HSV_TOLERANCE
        return {'h_minus': h / 180.0, 'h_plus': h / 180.0,
                's_minus': s / 255.0, 's_plus': s / 255.0,
                'v_minus': v / 255.0, 'v_plus': v / 255.0}

    @staticmethod
    def is_achromatic(saturation):
        """Whether a target with this centre saturation has no usable hue.

        Args:
            saturation (float): Centre saturation as a fraction of full scale.

        Returns:
            bool: True for white, grey and black targets.
        """
        try:
            return float(saturation) < ColorUtils.ACHROMATIC_SATURATION
        except (TypeError, ValueError):
            return False

    @staticmethod
    def hsv_ranges_to_bounds(hsv_ranges, ignore_hue_when_achromatic=False):
        """cv2.inRange (lower, upper) pairs for an HSV range stored as fractions.

        Args:
            hsv_ranges (dict): Centre 'h', 's', 'v' and offsets 'h_minus',
                'h_plus', 's_minus', 's_plus', 'v_minus', 'v_plus'. Hue values
                are fractions of 360 degrees; S/V are fractions of full scale.
                A centre hue below 0 (QColor's "no hue") is read as 0.
            ignore_hue_when_achromatic (bool): When True and the centre is
                white, grey or black (see ACHROMATIC_SATURATION), accept every
                hue, so the range is defined by saturation and value alone.
                Opt-in: the streaming Color Detection algorithm shares this
                function and keeps its hue window.

        Returns:
            list[tuple[np.ndarray, np.ndarray]]: One pair, or two when the hue
                range wraps past 0.
        """
        h, s, v = max(0.0, float(hsv_ranges['h'])), float(hsv_ranges['s']), float(hsv_ranges['v'])
        to_u8 = ColorUtils.fraction_to_u8
        s_low, s_high = to_u8(s - hsv_ranges['s_minus']), to_u8(s + hsv_ranges['s_plus'])
        v_low, v_high = to_u8(v - hsv_ranges['v_minus']), to_u8(v + hsv_ranges['v_plus'])
        if ignore_hue_when_achromatic and ColorUtils.is_achromatic(s):
            spans = [(0, 179)]
        else:
            h_low = ColorUtils.hue_fraction_to_opencv(h - hsv_ranges['h_minus'])
            h_high = ColorUtils.hue_fraction_to_opencv(h + hsv_ranges['h_plus'])
            spans = ColorUtils.opencv_hue_spans(h_low, h_high)
        return [(np.array([lo, s_low, v_low], dtype=np.uint8), np.array([hi, s_high, v_high], dtype=np.uint8))
                for lo, hi in spans]

    @staticmethod
    def opencv_hue_arc(hues):
        """The shortest arc of the OpenCV hue circle holding every hue given.

        Hue is circular, so a red object's hues (174-179 and 0-5) span 11
        units, not 179. Taking a plain min and max - the mistake this replaces
        - turns that object into a full-circle range.

        Args:
            hues: Iterable of OpenCV hues (0-179).

        Returns:
            tuple[int, int] or None: (start, length): every hue lies in
                start .. start + length, read modulo 180. None when empty.
        """
        arr = np.asarray(hues).astype(np.int64).ravel() % 180
        if arr.size == 0:
            return None
        present = np.flatnonzero(np.bincount(arr, minlength=180))
        if present.size == 1:
            return int(present[0]), 0
        # The gap after each present hue, the last one wrapping to the first
        gaps = np.diff(np.append(present, present[0] + 180))
        widest = int(np.argmax(gaps))
        start = int(present[(widest + 1) % present.size])
        return start, int(180 - gaps[widest])

    @staticmethod
    def opencv_hue_spread(hues):
        """Centre and extent of a set of OpenCV hues, measured round the circle.

        The centre is the mean of the hues once they are unwrapped onto their
        shortest arc, so it always lies inside that arc.

        Args:
            hues: Iterable of OpenCV hues (0-179).

        Returns:
            tuple[float, float, float] or None: (centre, minus, plus), where
                centre - minus and centre + plus are the ends of the arc.
                None when empty.
        """
        arc = ColorUtils.opencv_hue_arc(hues)
        if arc is None:
            return None
        start, length = arc
        unwrapped = (np.asarray(hues).astype(np.int64).ravel() - start) % 180
        mean = float(unwrapped.mean())
        return (start + mean) % 180, mean, length - mean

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
