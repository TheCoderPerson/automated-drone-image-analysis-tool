"""
ImageHighlightService - Service for highlighting detected pixels and masks in images.

This service provides functionality for overlaying highlights on images to visualize
detection results, including mask-based highlighting and pixel-based highlighting.
"""

import os
import cv2
import numpy as np
import tifffile

from core.services.LoggerService import LoggerService
from helpers.AOIPixelHelper import in_bounds_coordinates
from helpers.ColorUtils import ColorUtils, DEFAULT_IDENTIFIER_COLOR

# How the Show Pixels of Interest overlay is drawn. These are the reviewer's
# preferences, stored with SettingsService: they are never written into a
# result file, so changing them alters neither the analysis nor what another
# reviewer sees when opening the same results.
#
# The colour is stored as "r,g,b". An empty or missing value means "use the
# colour the analysis was run with", which is what the overlay has always done.
PIXEL_HIGHLIGHT_COLOR_SETTING = 'PixelHighlightColor'
# Strength of the overlay in percent: 100 paints the detected pixels solid,
# lower values let the photo show through. 70 is the strength the overlay was
# hard-coded to before this became a setting.
PIXEL_HIGHLIGHT_OPACITY_SETTING = 'PixelHighlightOpacity'
DEFAULT_PIXEL_HIGHLIGHT_OPACITY = 70
# Below 10 % the overlay is too faint to tell from the photo, which would read
# as "nothing was detected" with the button lit.
MIN_PIXEL_HIGHLIGHT_OPACITY = 10
MAX_PIXEL_HIGHLIGHT_OPACITY = 100


def normalize_pixel_highlight_opacity(value):
    """Coerce a stored highlight opacity to a whole percentage within bounds.

    QSettings returns strings on some platforms, and a missing or corrupt
    value must fall back to the default rather than break image display.
    """
    try:
        opacity = int(round(float(value)))
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_PIXEL_HIGHLIGHT_OPACITY
    return max(MIN_PIXEL_HIGHLIGHT_OPACITY, min(MAX_PIXEL_HIGHLIGHT_OPACITY, opacity))


def get_pixel_highlight_opacity(settings_service):
    """Return the reviewer's highlight opacity preference in percent, or the default."""
    if settings_service is None:
        return DEFAULT_PIXEL_HIGHLIGHT_OPACITY
    return normalize_pixel_highlight_opacity(
        settings_service.get_setting(PIXEL_HIGHLIGHT_OPACITY_SETTING, DEFAULT_PIXEL_HIGHLIGHT_OPACITY))


def set_pixel_highlight_opacity(settings_service, value):
    """Store the highlight opacity preference; returns the percentage stored."""
    opacity = normalize_pixel_highlight_opacity(value)
    settings_service.set_setting(PIXEL_HIGHLIGHT_OPACITY_SETTING, opacity)
    return opacity


def get_pixel_highlight_color(settings_service):
    """Return the reviewer's highlight colour preference.

    Returns:
        tuple[int, int, int] or None: The chosen RGB colour, or None when the
            reviewer has not chosen one (or the stored value is unreadable)
            and the overlay follows the analysis colour.
    """
    if settings_service is None:
        return None
    return ColorUtils.normalize_rgb(settings_service.get_setting(PIXEL_HIGHLIGHT_COLOR_SETTING, ''))


def set_pixel_highlight_color(settings_service, rgb):
    """Store the highlight colour preference.

    Args:
        settings_service: SettingsService to store it with.
        rgb: Anything ColorUtils.normalize_rgb accepts, or None to go back to
            the analysis colour.

    Returns:
        tuple[int, int, int] or None: The colour stored, None when cleared.
    """
    color = ColorUtils.normalize_rgb(rgb)
    settings_service.set_setting(PIXEL_HIGHLIGHT_COLOR_SETTING, ColorUtils.rgb_to_setting(color) or '')
    return color


def resolve_pixel_highlight(settings_service, identifier_color=None):
    """Work out the colour and strength to draw the highlight overlay with.

    Args:
        settings_service: SettingsService holding the reviewer's preferences,
            or None for the defaults.
        identifier_color: The colour the analysis was run with, from the
            result file. Used when the reviewer has not chosen a colour.

    Returns:
        tuple[tuple[int, int, int], float]: RGB colour and blend strength
            (0.1-1.0) for apply_mask_highlight / highlight_aoi_pixels.
    """
    color = get_pixel_highlight_color(settings_service)
    if color is None:
        color = ColorUtils.normalize_rgb(identifier_color) or DEFAULT_IDENTIFIER_COLOR
    return color, get_pixel_highlight_opacity(settings_service) / 100.0


def _blend_strength(alpha):
    """A blend strength as a float within 0-1; anything unusable is the default."""
    try:
        alpha = float(alpha)
    except (TypeError, ValueError):
        return DEFAULT_PIXEL_HIGHLIGHT_OPACITY / 100.0
    if alpha != alpha:  # NaN
        return DEFAULT_PIXEL_HIGHLIGHT_OPACITY / 100.0
    return max(0.0, min(1.0, alpha))


class ImageHighlightService:
    """
    Service for applying visual highlights to images for detection visualization.

    Handles both mask-based highlighting (efficient for large detection areas) and
    pixel-based highlighting (for individual detected pixels).
    """

    @staticmethod
    def read_mask(mask_path):
        """
        Reads the detection mask stored for an image.

        A mask file that is missing, truncated or otherwise unreadable yields
        None instead of raising: the mask only drives an optional overlay, and
        an unreadable one used to take the whole image down with it (the
        viewer refused to show the photo while the overlay was switched on).
        The reason is logged here; callers decide whether to tell the user.

        Args:
            mask_path (str): Path to the mask file (.tif or .png).

        Returns:
            np.ndarray or None: 2-D uint8 mask, 255 on detected pixels, at the
                resolution it was stored at; None when there is no usable mask.
        """
        if not mask_path:
            return None
        if not os.path.exists(mask_path):
            LoggerService().warning(f"Detection mask not found: {mask_path}")
            return None

        try:
            # Load the mask depending on format
            if mask_path.lower().endswith((".tif", ".tiff")):
                # Read multi-band GeoTIFF and pull first band as mask
                data = tifffile.imread(mask_path)
                mask = data[0] if data.ndim == 3 else data  # (bands, height, width)
            else:
                # Fallback: load grayscale PNG
                mask = cv2.imread(mask_path, cv2.IMREAD_GRAYSCALE)
        except Exception as e:
            LoggerService().warning(f"Could not read detection mask {mask_path}: {e}")
            return None

        if mask is None or getattr(mask, 'ndim', 0) != 2:
            LoggerService().warning(f"Detection mask {mask_path} does not hold a usable mask band")
            return None

        return np.where(mask > 0, 255, 0).astype(np.uint8)

    @staticmethod
    def apply_mask_highlight(image_array, mask_path, identifier_color=DEFAULT_IDENTIFIER_COLOR,
                             areas_of_interest=None, mask=None,
                             alpha=DEFAULT_PIXEL_HIGHLIGHT_OPACITY / 100.0):
        """
        Applies a mask overlay to highlight detected pixels.

        Args:
            image_array (np.ndarray): The input image array in RGB format
                (ImageService.img_array), as the viewer and ZIP export pass it.
            mask_path (str): Path to the mask file (.tif or .png).
            identifier_color (tuple): RGB color tuple for highlighting (uses Object Identifier color).
            areas_of_interest (list, optional): Not used currently, but kept for future filtering.
            mask (np.ndarray, optional): The mask as read_mask() returned it, for
                callers that already hold it; mask_path is not read again.
            alpha (float): Highlight strength, 0-1: the share of the highlight
                colour in each detected pixel. 1 paints it solid. Defaults to
                the 70 % the overlay has always been drawn at.

        Returns:
            np.ndarray: The image array with mask applied. The input is returned
                unchanged when there is no usable mask.
        """
        if mask is None:
            mask = ImageHighlightService.read_mask(mask_path)

        if mask is None:
            return image_array

        # Resize mask if needed to match image dimensions
        if mask.shape[:2] != image_array.shape[:2]:
            mask = cv2.resize(mask, (image_array.shape[1], image_array.shape[0]), interpolation=cv2.INTER_NEAREST)

        highlighted_image = image_array.copy()

        # Apply the mask - blend highlight color with original image.
        # Image and identifier_color are both RGB, so no channel swap: a swap
        # here turns a red identifier blue and leaves the default green as-is.
        rgb_color = np.array([int(identifier_color[0]), int(identifier_color[1]), int(identifier_color[2])], dtype=np.uint8)

        # Create a blended overlay where mask pixels are highlighted
        mask_indices = mask > 0
        if np.any(mask_indices):
            # Blend the highlight colour into the photo: at the default 0.7,
            # 70% highlight colour and 30% original image.
            alpha = _blend_strength(alpha)
            highlighted_image[mask_indices] = (
                highlighted_image[mask_indices] * (1 - alpha) + rgb_color * alpha
            ).astype(np.uint8)

        return highlighted_image

    @staticmethod
    def highlight_aoi_pixels(image_array, areas_of_interest, highlight_color=DEFAULT_IDENTIFIER_COLOR, alpha=1.0):
        """
        Highlights detected pixels within areas of interest.

        Args:
            image_array (np.ndarray): The input image array.
            areas_of_interest (list): List of AOI dictionaries with detected_pixels.
            highlight_color (tuple): RGB color tuple for highlighting (default: magenta).
            alpha (float): Highlight strength, 0-1. The default paints the
                pixels solid, as this function always has.

        Returns:
            np.ndarray: The image array with highlighted pixels.
        """
        highlighted_image = image_array.copy()

        # Convert highlight color to numpy array
        highlight_color_array = np.array(highlight_color, dtype=np.uint8)

        if not (len(highlighted_image.shape) == 3 and highlighted_image.shape[2] == 3):
            return highlighted_image

        all_pixels = [
            p
            for aoi in (areas_of_interest or [])
            for p in (aoi.get("detected_pixels") or [])
        ]
        xs, ys = in_bounds_coordinates(all_pixels, highlighted_image.shape)
        if xs is not None:
            alpha = _blend_strength(alpha)
            if alpha >= 1.0:
                highlighted_image[ys, xs] = highlight_color_array
            else:
                highlighted_image[ys, xs] = (
                    highlighted_image[ys, xs] * (1 - alpha) + highlight_color_array * alpha
                ).astype(np.uint8)

        return highlighted_image

    @staticmethod
    def apply_visibility_mask(image_array, visible_mask, hidden_value=0):
        """
        Hide pixels outside the provided visibility mask.

        Args:
            image_array (np.ndarray): Input image array.
            visible_mask (np.ndarray): Boolean mask where True means visible.
            hidden_value (int): Fill value for hidden pixels.

        Returns:
            np.ndarray: Image with out-of-range pixels hidden.
        """
        if image_array is None or visible_mask is None:
            return image_array

        mask = np.asarray(visible_mask).astype(bool)
        if mask.shape[:2] != image_array.shape[:2]:
            mask = cv2.resize(
                mask.astype(np.uint8),
                (image_array.shape[1], image_array.shape[0]),
                interpolation=cv2.INTER_NEAREST
            ).astype(bool)

        masked_image = image_array.copy()
        masked_image[~mask] = hidden_value
        return masked_image

    @staticmethod
    def apply_boolean_mask_highlight(image_array, mask, highlight_color=(0, 255, 255), alpha=0.5):
        """
        Blend a color overlay onto pixels selected by a boolean mask.

        Args:
            image_array (np.ndarray): Input image array.
            mask (np.ndarray): Boolean mask of pixels to highlight.
            highlight_color (tuple): RGB highlight color.
            alpha (float): Blend strength for highlighted pixels.

        Returns:
            np.ndarray: Image with highlighted pixels.
        """
        if image_array is None or mask is None:
            return image_array

        mask = np.asarray(mask).astype(bool)
        if mask.shape[:2] != image_array.shape[:2]:
            mask = cv2.resize(
                mask.astype(np.uint8),
                (image_array.shape[1], image_array.shape[0]),
                interpolation=cv2.INTER_NEAREST
            ).astype(bool)

        if not np.any(mask):
            return image_array

        highlighted = image_array.copy()
        highlight_rgb = np.asarray(highlight_color, dtype=np.float32)
        highlighted[mask] = (
            (highlighted[mask].astype(np.float32) * (1.0 - alpha)) +
            (highlight_rgb * alpha)
        ).astype(np.uint8)
        return highlighted
