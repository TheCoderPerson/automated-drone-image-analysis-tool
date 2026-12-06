"""
MapTileCacheService - where downloaded map tiles live on disk.

The interactive maps (GPS map, alignment, team planning) and the PDF report
share one on-disk tile cache, so a tile fetched by any of them is available to
the others and in Offline Only mode.

The cache used to sit in the system temp folder. Temp folders are purged by
the OS (taking an operator's offline tiles with them), are shared between
accounts on a multi-user machine, and were never trimmed. It now lives beside
the terrain cache in the user's ``~/.adiat`` folder and is capped in size; the
old temp folder is still read so tiles cached by earlier versions keep
working.
"""

import os
import tempfile
import threading
from pathlib import Path
from typing import Optional

from core.services.LoggerService import LoggerService


class MapTileCacheService:
    """Resolves, reads and trims the shared map tile cache folder."""

    # Per-user cache, next to ~/.adiat/terrain_cache.
    DEFAULT_CACHE_DIR = Path.home() / '.adiat' / 'map_tile_cache'
    # Where versions before the move kept tiles. Read-only fallback.
    LEGACY_CACHE_DIR = Path(tempfile.gettempdir()) / 'adiat_map_cache'
    # Size cap for the cache folder. A tile is ~15-40 KB, so this is tens of
    # thousands of tiles - several missions' worth at every zoom level.
    MAX_CACHE_BYTES = 1024 * 1024 * 1024
    # Trimming stops this far below the cap so it does not run again at once.
    PRUNE_TARGET_FRACTION = 0.8

    _pruned_dirs = set()
    _prune_lock = threading.Lock()

    @classmethod
    def default_cache_dir(cls) -> Path:
        """The cache folder, created if needed.

        Falls back to the old temp location when the home folder cannot be
        written (locked-down profiles), so tiles are still cached somewhere.
        """
        for candidate in (cls.DEFAULT_CACHE_DIR, cls.LEGACY_CACHE_DIR):
            try:
                candidate.mkdir(parents=True, exist_ok=True)
                return candidate
            except OSError as e:
                LoggerService().warning(f"Map tile cache: cannot use {candidate}: {e}")
        return cls.LEGACY_CACHE_DIR

    @classmethod
    def legacy_cache_dir(cls) -> Optional[Path]:
        """The pre-move temp cache folder, or None when there is none to read."""
        try:
            if cls.LEGACY_CACHE_DIR.is_dir():
                return cls.LEGACY_CACHE_DIR
        except OSError:
            pass
        return None

    @staticmethod
    def tile_filename(source, zoom, x_tile, y_tile) -> str:
        """File name of one cached tile. The source is part of the name so
        layers never read each other's tiles."""
        return f"{source}_{zoom}_{x_tile}_{y_tile}.png"

    @classmethod
    def find_tile(cls, cache_dir, source, zoom, x_tile, y_tile, legacy_dir=None) -> Optional[Path]:
        """Path of a cached tile, or None when it is not cached.

        Args:
            cache_dir: The cache folder in use.
            source, zoom, x_tile, y_tile: The tile.
            legacy_dir: Optional older cache folder to fall back to.
        """
        name = cls.tile_filename(source, zoom, x_tile, y_tile)
        for folder in (cache_dir, legacy_dir):
            if folder is None:
                continue
            path = Path(folder) / name
            if path.exists():
                return path
        return None

    @classmethod
    def prune(cls, cache_dir, max_bytes=None) -> int:
        """Delete the oldest tiles until the folder fits the size cap.

        Args:
            cache_dir: Folder to trim.
            max_bytes: Size cap; defaults to MAX_CACHE_BYTES.

        Returns:
            int: Number of files removed.
        """
        cap = cls.MAX_CACHE_BYTES if max_bytes is None else max_bytes
        entries = []
        total = 0
        try:
            with os.scandir(cache_dir) as it:
                for entry in it:
                    try:
                        if not entry.is_file() or not entry.name.endswith('.png'):
                            continue
                        stat = entry.stat()
                    except OSError:
                        continue
                    entries.append((stat.st_mtime, stat.st_size, entry.path))
                    total += stat.st_size
        except OSError as e:
            LoggerService().warning(f"Map tile cache: cannot read {cache_dir}: {e}")
            return 0
        if total <= cap:
            return 0

        target = cap * cls.PRUNE_TARGET_FRACTION
        removed = 0
        entries.sort()  # oldest first
        for _mtime, size, path in entries:
            if total <= target:
                break
            try:
                os.remove(path)
            except OSError:
                continue
            total -= size
            removed += 1
        LoggerService().info(
            f"Map tile cache: removed {removed} old tiles from {cache_dir} to stay under "
            f"{cap // (1024 * 1024)} MB")
        return removed

    @classmethod
    def prune_in_background(cls, cache_dir) -> bool:
        """Trim ``cache_dir`` once per process, off the calling thread.

        Scanning a folder of tens of thousands of files is too slow to do
        while a map window is opening.

        Returns:
            bool: True when a trim was started, False when this folder was
            already trimmed in this process.
        """
        key = str(cache_dir)
        with cls._prune_lock:
            if key in cls._pruned_dirs:
                return False
            cls._pruned_dirs.add(key)
        thread = threading.Thread(
            target=cls.prune, args=(cache_dir,), name="adiat-tile-cache-prune", daemon=True)
        thread.start()
        return True
