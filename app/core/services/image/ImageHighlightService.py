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
from helpers.ColorUtils import DEFAULT_IDENTIFIER_COLOR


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
                             areas_of_interest=None, mask=None):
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
            # Blend 70% highlight color with 30% original image for visibility
            alpha = 0.7  # Highlight strength
            highlighted_image[mask_indices] = (
                highlighted_image[mask_indices] * (1 - alpha) + rgb_color * alpha
            ).astype(np.uint8)

        return highlighted_image

    @staticmethod
    def highlight_aoi_pixels(image_array, areas_of_interest, highlight_color=DEFAULT_IDENTIFIER_COLOR):
        """
        Highlights detected pixels within areas of interest.

        Args:
            image_array (np.ndarray): The input image array.
            areas_of_interest (list): List of AOI dictionaries with detected_pixels.
            highlight_color (tuple): RGB color tuple for highlighting (default: magenta).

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
            highlighted_image[ys, xs] = highlight_color_array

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
