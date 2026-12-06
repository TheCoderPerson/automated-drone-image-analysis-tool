"""
ThumbnailCacheService - Manages persistent caching of AOI thumbnails for performance.

This service handles:
- Persistent disk caching of thumbnails
- In-memory LRU cache for fast access
- Background thumbnail generation
- Smart extraction without loading full images
"""

import os
import hashlib
import json
from pathlib import Path
from typing import Optional, Tuple, Dict, Any
from functools import lru_cache
import numpy as np
import cv2
from PIL import Image
import io
import shutil

from PySide6.QtCore import QThread, Signal, QObject, QMutex, QMutexLocker, QThreadPool, QRunnable
from PySide6.QtGui import QPixmap, QIcon, QImage
import qimage2ndarray

from core.services.LoggerService import LoggerService
from core.services.cache.ThumbnailBlobStore import ThumbnailBlobStore


class ThumbnailCacheService:
    """
    Service for managing thumbnail caching with persistent storage.

    Features:
    - Persistent disk cache in user's home directory
    - LRU memory cache for fast access
    - Smart region extraction without loading full images
    - Thread-safe operations
    """

    def __init__(self, cache_dir: Optional[str] = None, max_memory_cache: int = 4000, dataset_cache_dir: Optional[str] = None):
        """
        Initialize the thumbnail cache service.

        Args:
            cache_dir: Optional global cache directory (if None, only per-dataset cache is used)
            max_memory_cache: Maximum items in memory cache
            dataset_cache_dir: Per-dataset cache directory (optional, checked first)
        """
        self.logger = LoggerService()

        # Set up global cache directory (only if explicitly provided)
        # If not provided, we only use per-dataset cache
        self.cache_dir = Path(cache_dir) if cache_dir else None
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            # self.logger.info(f"Thumbnail cache initialized at {self.cache_dir}")

        # Set up per-dataset cache directory (optional)
        self.dataset_cache_dir = Path(dataset_cache_dir) if dataset_cache_dir else None
        if self.dataset_cache_dir:
            self.dataset_cache_dir.mkdir(parents=True, exist_ok=True)

        # Thread safety
        self.mutex = QMutex()

        # One SQLite blob container per cache directory, created lazily. New
        # thumbnails are written there instead of as loose .jpg files, so a
        # results folder copies as one file; legacy loose files stay readable.
        self._blob_stores: Dict[str, ThumbnailBlobStore] = {}
        self._blob_stores_lock = QMutex()

        # Memory cache size
        self.max_memory_cache = max_memory_cache

        # Clear the LRU cache to set max size
        self.get_thumbnail_from_memory.cache_clear()

    def get_cache_key(self, image_path: str, aoi_data: Dict[str, Any]) -> str:
        """
        Generate a unique cache key for a thumbnail.

        Uses only the filename and AOI coordinates to make caches fully portable
        across machines and time. Modification time is NOT included so cached
        thumbnails remain valid when files are copied/moved.

        Args:
            image_path: Path to the source image
            aoi_data: AOI dictionary with center and radius

        Returns:
            Unique hash key for this thumbnail
        """
        # Use only the filename to make cache portable across machines
        # Drone images have unique filenames, so this is safe
        filename = os.path.basename(image_path)

        center = aoi_data.get('center', (0, 0))
        radius = aoi_data.get('radius', 50)

        # Create unique identifier using filename and AOI coordinates only
        # NOTE: mtime is intentionally NOT included to allow caches to work
        # when files are copied between machines (which changes mtime)
        identifier = f"{filename}:{center[0]}:{center[1]}:{radius}"

        # Generate hash
        return hashlib.md5(identifier.encode()).hexdigest()

    def get_legacy_cache_key(self, image_path: str, aoi_data: Dict[str, Any], xml_path: Optional[str] = None) -> str:
        """
        Generate cache key using the OLD formula (for backward compatibility).

        This is used to find caches generated before the portable key update.
        Uses the original XML path if provided (for relocated files).

        Args:
            image_path: Path to the source image (current location)
            aoi_data: AOI dictionary with center and radius
            xml_path: Original path from XML (for relocated files)

        Returns:
            Unique hash key using old formula
        """

        # Use XML path if provided (for relocated files), otherwise use absolute path
        # The XML path is the original path from when cache was generated
        if xml_path:
            # Convert forward slashes to platform separator
            cache_path = xml_path.replace('/', os.sep)
            # Make absolute if it was stored as relative
            if not os.path.isabs(cache_path):
                cache_path = os.path.abspath(cache_path)
        else:
            cache_path = os.path.abspath(image_path)

        try:
            mtime = os.path.getmtime(image_path)
        except Exception:
            mtime = 0

        center = aoi_data.get('center', (0, 0))
        radius = aoi_data.get('radius', 50)

        # OLD identifier format
        identifier = f"{cache_path}:{mtime}:{center[0]}:{center[1]}:{radius}"

        return hashlib.md5(identifier.encode()).hexdigest()

    def get_cache_path(self, cache_key: str, cache_dir: Optional[Path] = None) -> Path:
        """
        Get the disk cache path for a cache key.

        Args:
            cache_key: Cache key hash
            cache_dir: Optional override cache directory (defaults to self.cache_dir)

        Returns:
            Path to cache file
        """
        # Use specified directory or dataset cache (no global cache fallback)
        if cache_dir:
            base_dir = cache_dir
        elif self.dataset_cache_dir:
            base_dir = self.dataset_cache_dir
        elif self.cache_dir:
            base_dir = self.cache_dir
        else:
            raise ValueError("No cache directory available")

        # Use flat directory structure for all thumbnails (main images and AOIs)
        # No subdirectories needed - modern file systems handle thousands of files efficiently
        base_dir.mkdir(exist_ok=True, parents=True)
        return base_dir / f"{cache_key}.jpg"

    # Fill for the part of an AOI's square that lies outside the image.
    # Matches the gallery's thumbnail background.
    EDGE_PAD_VALUE = 40

    @classmethod
    def pad_crop_to_square(cls, crop: np.ndarray, offset_x: int, offset_y: int, side: int) -> np.ndarray:
        """Place a clamped AOI crop back into the square it was cut from.

        A thumbnail shows the square of side ``side`` centred on the AOI. When
        the AOI sits near the image edge, the part of that square outside the
        image cannot be cropped, leaving a rectangle. Resizing that rectangle
        to a square thumbnail distorts the target, so the missing part is
        filled instead and the AOI keeps its shape and stays centred.

        Args:
            crop: The clamped crop, shape (h, w) or (h, w, channels).
            offset_x: Columns of the square lost off the left edge of the image.
            offset_y: Rows of the square lost off the top edge of the image.
            side: Side length of the unclamped square, in pixels.

        Returns:
            The crop itself when already ``side`` x ``side``, otherwise a new
            ``side`` x ``side`` array with the crop in place.
        """
        crop_h, crop_w = crop.shape[:2]
        if side <= 0 or (crop_h == side and crop_w == side):
            return crop
        offset_x = max(0, min(int(offset_x), side - 1))
        offset_y = max(0, min(int(offset_y), side - 1))
        square = np.full((side, side) + crop.shape[2:], cls.EDGE_PAD_VALUE, dtype=crop.dtype)
        paste_h = min(crop_h, side - offset_y)
        paste_w = min(crop_w, side - offset_x)
        square[offset_y:offset_y + paste_h, offset_x:offset_x + paste_w] = crop[:paste_h, :paste_w]
        return square

    def extract_aoi_region_fast(self, image_path: str, aoi_data: Dict[str, Any],
                                target_size: Tuple[int, int] = (180, 180)) -> Optional[np.ndarray]:
        """
        Extract AOI region from image WITHOUT loading the entire image into memory.

        This uses PIL's lazy loading to only read the required region.

        Args:
            image_path: Path to the source image
            aoi_data: AOI dictionary with center and radius
            target_size: Target thumbnail size

        Returns:
            Numpy array of the thumbnail or None
        """
        try:
            center = aoi_data.get('center')
            radius = aoi_data.get('radius', 50)

            if not center:
                return None

            cx, cy = center
            crop_radius = radius + 10  # Add padding

            # Calculate crop bounds
            x1 = int(cx - crop_radius)
            y1 = int(cy - crop_radius)
            x2 = int(cx + crop_radius)
            y2 = int(cy + crop_radius)

            # Use PIL for efficient region extraction
            with Image.open(image_path) as img:
                # PIL doesn't load the entire image until needed
                width, height = img.size

                # Clamp to image bounds
                left = max(0, x1)
                top = max(0, y1)
                right = min(width, x2)
                bottom = min(height, y2)
                if right <= left or bottom <= top:
                    return None

                # Crop the region (PIL only loads this portion)
                cropped = img.crop((left, top, right, bottom))

                # Convert to RGB if needed
                if cropped.mode != 'RGB':
                    cropped = cropped.convert('RGB')

                # An AOI near the image edge yields a crop that is not
                # square; pad it back to the square it was cut from so the
                # resize below cannot stretch it.
                square = self.pad_crop_to_square(
                    np.array(cropped), left - x1, top - y1, x2 - x1
                )
                resized = Image.fromarray(square).resize(target_size, Image.Resampling.LANCZOS)

                # Convert to numpy array
                return np.array(resized)

        except Exception as e:
            self.logger.error(f"Error extracting AOI region: {e}")
            return None

    @lru_cache(maxsize=4000)
    def get_thumbnail_from_memory(self, cache_key: str) -> Optional[QIcon]:
        """
        Get thumbnail from memory cache.

        This is an LRU cache that automatically evicts least recently used items.

        Args:
            cache_key: Unique cache key

        Returns:
            QIcon or None
        """
        # This method is just for the LRU decorator
        # Actual loading happens in get_thumbnail
        return None

    def _resolve_cache_dir(self, cache_dir: Optional[Path] = None) -> Optional[Path]:
        """Pick the effective cache directory (override > dataset > global)."""
        if cache_dir:
            return Path(cache_dir)
        if self.dataset_cache_dir:
            return self.dataset_cache_dir
        return self.cache_dir

    def _blob_store(self, cache_dir: Optional[Path]) -> Optional[ThumbnailBlobStore]:
        """Get (or lazily create) the blob container for a cache directory."""
        if cache_dir is None:
            return None
        key = str(cache_dir)
        with QMutexLocker(self._blob_stores_lock):
            store = self._blob_stores.get(key)
            if store is None:
                try:
                    Path(cache_dir).mkdir(parents=True, exist_ok=True)
                    store = ThumbnailBlobStore(cache_dir, logger=self.logger)
                except Exception as e:
                    self.logger.error(f"Could not open thumbnail store in {cache_dir}: {e}")
                    return None
                self._blob_stores[key] = store
            return store

    def save_thumbnail_to_disk(self, cache_key: str, thumbnail_array: np.ndarray, cache_dir: Optional[Path] = None) -> bool:
        """
        Save thumbnail to disk cache.

        Written into the directory's SQLite blob container rather than as a
        loose .jpg, so large searches copy as one file per cache directory.

        Args:
            cache_key: Unique cache key
            thumbnail_array: Numpy array of thumbnail (RGB format)
            cache_dir: Optional override cache directory

        Returns:
            True if saved successfully
        """
        try:
            store = self._blob_store(self._resolve_cache_dir(cache_dir))
            if store is None:
                return False

            # Convert RGB to BGR for cv2 encoding (cv2 expects BGR format)
            if len(thumbnail_array.shape) == 3 and thumbnail_array.shape[2] == 3:
                thumbnail_bgr = cv2.cvtColor(thumbnail_array, cv2.COLOR_RGB2BGR)
            else:
                thumbnail_bgr = thumbnail_array

            # Encode as JPEG with balanced quality (80 = good balance of quality and speed)
            success, encoded = cv2.imencode('.jpg', thumbnail_bgr, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if not success:
                return False

            return store.put(cache_key, encoded.tobytes())

        except Exception as e:
            self.logger.error(f"Error saving thumbnail to disk: {e}")
            return False

    def save_thumbnail_from_array(self, image_path: str, aoi_data: Dict[str, Any],
                                  thumbnail_array: np.ndarray, cache_dir: Optional[Path] = None) -> bool:
        """
        Save a pre-generated thumbnail array to disk cache.

        This is used during detection to save thumbnails that have already been extracted.

        Args:
            image_path: Path to source image
            aoi_data: AOI dictionary
            thumbnail_array: Pre-generated thumbnail as numpy array
            cache_dir: Optional cache directory (defaults to dataset_cache_dir if set)

        Returns:
            True if saved successfully
        """
        try:
            cache_key = self.get_cache_key(image_path, aoi_data)

            # Use dataset cache if available and no override specified
            target_dir = cache_dir if cache_dir else self.dataset_cache_dir

            return self.save_thumbnail_to_disk(cache_key, thumbnail_array, target_dir)

        except Exception as e:
            self.logger.error(f"Error saving thumbnail from array: {e}")
            return False

    def load_thumbnail_from_disk(self, cache_key: str) -> Optional[np.ndarray]:
        """
        Load thumbnail from disk cache.

        Checks in order (blob container first, then legacy loose files):
        1. Per-dataset cache (if configured)
        2. Global cache

        Args:
            cache_key: Unique cache key

        Returns:
            Numpy array or None
        """
        try:
            for base_dir in (self.dataset_cache_dir, self.cache_dir):
                if not base_dir:
                    continue

                # Blob container (where new thumbnails live)
                store = self._blob_store(base_dir)
                if store is not None:
                    jpeg_bytes = store.get(cache_key)
                    if jpeg_bytes:
                        decoded = cv2.imdecode(np.frombuffer(jpeg_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
                        if decoded is not None:
                            return cv2.cvtColor(decoded, cv2.COLOR_BGR2RGB)

                # Legacy loose .jpg written by older builds
                cache_path = self.get_cache_path(cache_key, base_dir)
                if cache_path.exists():
                    with Image.open(cache_path) as img:
                        return np.array(img.convert('RGB'))

            return None

        except Exception as e:
            self.logger.error(f"Error loading thumbnail from disk: {e}")
            return None

    def is_cached(self, image_path: str, aoi_data: Dict[str, Any]) -> bool:
        """
        Check if a thumbnail is already cached (memory or disk) without loading it.

        Checks both new (portable) and legacy cache keys for backward compatibility.

        Args:
            image_path: Path to source image
            aoi_data: AOI dictionary

        Returns:
            True if cached, False otherwise
        """
        # Try new (portable) cache key first
        cache_key = self.get_cache_key(image_path, aoi_data)

        # Check memory cache
        cached_icon = self.get_thumbnail_from_memory(cache_key)
        if cached_icon is not None:
            return True

        # Legacy key covers caches written by old builds (loose files only)
        xml_path = aoi_data.get('_xml_path')  # Extract original XML path if provided
        legacy_key = self.get_legacy_cache_key(image_path, aoi_data, xml_path)

        for base_dir in (self.dataset_cache_dir, self.cache_dir):
            if not base_dir:
                continue

            store = self._blob_store(base_dir)
            if store is not None and store.has(cache_key):
                return True

            if self.get_cache_path(cache_key, base_dir).exists():
                return True

            if legacy_key != cache_key and self.get_cache_path(legacy_key, base_dir).exists():
                return True

        return False

    def get_thumbnail(self, image_path: str, aoi_data: Dict[str, Any],
                      target_size: Tuple[int, int] = (180, 180)) -> Optional[QIcon]:
        """
        Get thumbnail with multi-level caching.

        Checks in order:
        1. Memory cache (fastest)
        2. Disk cache with new key (fast)
        3. Disk cache with legacy key (backward compatibility)
        4. Generate new (slower)

        Args:
            image_path: Path to source image
            aoi_data: AOI dictionary
            target_size: Target thumbnail size

        Returns:
            QIcon or None
        """
        cache_key = self.get_cache_key(image_path, aoi_data)

        # Fast path: in-memory cache lookup. Hold the mutex only for the
        # microsecond in-memory operations, never across the disk reads and
        # full-resolution image decode below. Up to four worker threads and the
        # GUI thread (which loads already-cached rows synchronously) all call
        # this; holding the lock across generation let a worker's decode +
        # LANCZOS resize + JPEG encode block the GUI thread for the whole
        # operation. Concurrent generation of the same key is harmless: both
        # threads write the same file and return an equivalent array.
        with QMutexLocker(self.mutex):
            cached_icon = self.get_thumbnail_from_memory(cache_key)
            if cached_icon is not None:
                return cached_icon

        # Check disk cache with new (portable) key
        thumbnail_array = self.load_thumbnail_from_disk(cache_key)

        # If not found, try legacy key (for backward compatibility with old caches)
        if thumbnail_array is None:
            xml_path = aoi_data.get('_xml_path')  # Extract original XML path if provided
            legacy_key = self.get_legacy_cache_key(image_path, aoi_data, xml_path)
            if legacy_key != cache_key:  # Only try if different
                thumbnail_array = self.load_thumbnail_from_disk(legacy_key)

        if thumbnail_array is None:
            # Generate new thumbnail
            thumbnail_array = self.extract_aoi_region_fast(image_path, aoi_data, target_size)

            if thumbnail_array is None:
                return None

            # Save to disk cache with new key (prefer dataset cache)
            target_cache_dir = self.dataset_cache_dir if self.dataset_cache_dir else self.cache_dir
            if target_cache_dir:
                self.save_thumbnail_to_disk(cache_key, thumbnail_array, target_cache_dir)

        # Convert to QIcon
        qimage = qimage2ndarray.array2qimage(thumbnail_array, normalize=False)
        pixmap = QPixmap.fromImage(qimage)
        icon = QIcon(pixmap)

        # Update memory cache (replace the None placeholder)
        # We need to clear the specific cache entry and re-add it
        with QMutexLocker(self.mutex):
            self.get_thumbnail_from_memory.cache_clear()
            self.get_thumbnail_from_memory.__wrapped__(self, cache_key)  # Call uncached version
            self.get_thumbnail_from_memory.cache_info()  # Refresh cache

        return icon

    def clear_disk_cache(self):
        """Clear all thumbnails from disk cache."""
        try:
            # Drop the store handles first: their database files are about to
            # be deleted, and fresh stores will recreate the schema lazily
            with QMutexLocker(self._blob_stores_lock):
                self._blob_stores = {}
            if self.cache_dir:
                shutil.rmtree(self.cache_dir)
                self.cache_dir.mkdir(parents=True, exist_ok=True)
            if self.dataset_cache_dir:
                shutil.rmtree(self.dataset_cache_dir)
                self.dataset_cache_dir.mkdir(parents=True, exist_ok=True)
            # self.logger.info("Disk cache cleared")
        except Exception as e:
            self.logger.error(f"Error clearing disk cache: {e}")

    def get_cache_stats(self) -> Dict[str, Any]:
        """
        Get cache statistics.

        Returns:
            Dictionary with cache statistics
        """
        # Count disk cache entries: blob containers plus legacy loose files
        disk_count = 0
        disk_size = 0
        for base_dir in (self.cache_dir, self.dataset_cache_dir):
            if not base_dir:
                continue
            store = self._blob_store(base_dir)
            if store is not None:
                disk_count += store.count()
                disk_size += store.total_bytes()
            disk_count += sum(1 for _ in base_dir.rglob("*.jpg"))
            disk_size += sum(f.stat().st_size for f in base_dir.rglob("*.jpg"))

        # Get memory cache stats
        cache_info = self.get_thumbnail_from_memory.cache_info()

        return {
            'disk_count': disk_count,
            'disk_size_mb': disk_size / (1024 * 1024),
            'memory_hits': cache_info.hits,
            'memory_misses': cache_info.misses,
            'memory_current_size': cache_info.currsize,
            'memory_max_size': cache_info.maxsize
        }


class ThumbnailWorker(QRunnable):
    """
    Worker for generating thumbnails in background.
    """

    def __init__(self, cache_service: ThumbnailCacheService,
                 image_path: str, aoi_data: Dict[str, Any],
                 callback: callable = None):
        """
        Initialize thumbnail worker.

        Args:
            cache_service: The thumbnail cache service
            image_path: Path to source image
            aoi_data: AOI dictionary
            callback: Optional callback function(cache_key, icon)
        """
        super().__init__()
        self.cache_service = cache_service
        self.image_path = image_path
        self.aoi_data = aoi_data
        self.callback = callback

    def run(self):
        """Generate thumbnail in background.

        The callback is always invoked, with ``icon`` None when generation
        failed, so the caller can release whatever it tracks for this
        thumbnail instead of treating it as loading forever.
        """
        icon = None
        cache_key = None
        try:
            cache_key = self.cache_service.get_cache_key(self.image_path, self.aoi_data)
            icon = self.cache_service.get_thumbnail(
                self.image_path,
                self.aoi_data,
                target_size=(180, 180)
            )
        except Exception as e:
            # Don't crash the thread pool
            self.cache_service.logger.error(
                f"Error generating thumbnail for {self.image_path}: {e}"
            )

        if self.callback:
            try:
                self.callback(cache_key, icon)
            except Exception as e:
                self.cache_service.logger.error(
                    f"Error delivering thumbnail for {self.image_path}: {e}"
                )
