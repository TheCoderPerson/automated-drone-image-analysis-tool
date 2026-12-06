"""GeoidGrid - EGM96 geoid undulation from the bundled grid, without PROJ.

:class:`GeoidService` answers through PROJ, and PROJ state is thread-affine:
``GeoidService`` registers the grid directory and switches PROJ's network
access process-wide, and a pyproj transform on a worker thread beside the UI
thread's own hard-crashed a real session (see
``TelemetryEnrichmentService._build_terrain_service``). Code that runs off
the UI thread and still needs the geoid - converting an ellipsoidal GPS
altitude before it is differenced against a DEM - reads it here instead.

This is the same grid file PROJ reads (``resources/geoid/us_nga_egm96_15.tif``,
shipped with the app), interpolated bilinearly as PROJ's vertical grid shift
does, so the two agree to floating-point precision. It is read with tifffile
once, under a lock, into a read-only array; after that a lookup is plain
arithmetic and safe from any thread. Without the bundled file (a development
checkout without the asset) every lookup returns None, as GeoidService does
without a grid: there is no network fallback here.
"""

import math
import sys
import threading
from pathlib import Path
from typing import Optional

from core.services.LoggerService import LoggerService

GRID_FILE = 'us_nga_egm96_15.tif'

# GeoTIFF GTRasterTypeGeoKey values: where a tie point sits in its pixel.
_RASTER_TYPE_KEY = 1025
_PIXEL_IS_AREA = 1


def bundled_grid_dir() -> Path:
    """Directory holding the bundled EGM96 grid (frozen build vs. source tree)."""
    if getattr(sys, 'frozen', False):
        root = Path(sys._MEIPASS)
    else:
        # .../app/core/services/terrain/GeoidGrid.py -> parents[3] == .../app
        root = Path(__file__).resolve().parents[3]
    return root / 'resources' / 'geoid'


class _Grid:
    """The grid's samples and where they sit: row 0 at ``lat0``, column 0 at ``lon0``."""

    __slots__ = ('values', 'lat0', 'lon0', 'step_lat', 'step_lon', 'wraps')

    def __init__(self, values, lat0, lon0, step_lat, step_lon):
        self.values = values
        self.lat0 = lat0
        self.lon0 = lon0
        self.step_lat = step_lat
        self.step_lon = step_lon
        # A global grid omits the column at +180 deg: it is the one at -180.
        self.wraps = abs(values.shape[1] * step_lon - 360.0) < 1e-9

    def undulation(self, lat: float, lon: float) -> Optional[float]:
        rows, cols = self.values.shape
        if self.wraps:
            lon = ((lon - self.lon0) % 360.0) + self.lon0
        x = (lon - self.lon0) / self.step_lon
        y = (self.lat0 - lat) / self.step_lat
        if not (0.0 <= y <= rows - 1) or not (self.wraps or 0.0 <= x <= cols - 1):
            return None
        y0 = min(int(math.floor(y)), rows - 2)
        x0 = int(math.floor(x))
        fy = y - y0
        fx = x - x0
        if self.wraps:
            x0 %= cols
            x1 = (x0 + 1) % cols
        else:
            x0 = min(x0, cols - 2)
            fx = x - x0
            x1 = x0 + 1
        v = self.values
        value = ((1.0 - fx) * (1.0 - fy) * v[y0, x0] + fx * (1.0 - fy) * v[y0, x1]
                 + (1.0 - fx) * fy * v[y0 + 1, x0] + fx * fy * v[y0 + 1, x1])
        return float(value) if math.isfinite(value) else None


_lock = threading.Lock()
_loaded = False
_grid: Optional[_Grid] = None


def _read_grid(path: Path) -> Optional[_Grid]:
    import numpy as np
    import tifffile
    with tifffile.TiffFile(str(path)) as tif:
        page = tif.pages[0]
        tags = page.tags
        scale = tags['ModelPixelScaleTag'].value
        tie = tags['ModelTiepointTag'].value
        values = page.asarray().astype(np.float64)
        keys = tags['GeoKeyDirectoryTag'].value if 'GeoKeyDirectoryTag' in tags else ()
    step_lon, step_lat = float(scale[0]), float(scale[1])
    # The tie point maps raster (i, j) to (lon, lat).
    lon0 = float(tie[3]) - float(tie[0]) * step_lon
    lat0 = float(tie[4]) + float(tie[1]) * step_lat
    raster_type = None
    for index in range(4, len(keys) - 3, 4):
        if keys[index] == _RASTER_TYPE_KEY:
            raster_type = keys[index + 3]
    if raster_type == _PIXEL_IS_AREA:
        # Samples sit at pixel centres, half a pixel in from the corner.
        lon0 += step_lon / 2.0
        lat0 -= step_lat / 2.0
    values.setflags(write=False)
    return _Grid(values, lat0, lon0, step_lat, step_lon)


def _get_grid() -> Optional[_Grid]:
    global _loaded, _grid
    if _loaded:
        return _grid
    with _lock:
        if not _loaded:
            path = bundled_grid_dir() / GRID_FILE
            try:
                _grid = _read_grid(path) if path.is_file() else None
                if _grid is None:
                    LoggerService().warning(
                        f"GeoidGrid: bundled EGM96 grid not found at {path}; "
                        "geoid corrections off the UI thread are unavailable")
            except Exception as e:  # noqa: BLE001 - callers degrade without a geoid
                LoggerService().warning(f"GeoidGrid: could not read the EGM96 grid {path}: {e}")
                _grid = None
            _loaded = True
    return _grid


def get_undulation(lat: float, lon: float) -> Optional[float]:
    """The EGM96 geoid undulation N at (lat, lon), in metres, from any thread.

    ``orthometric height = ellipsoidal height - N``, as with
    :meth:`GeoidService.get_undulation`.

    Returns:
        float or None: None outside the grid, for a bad coordinate, or
        without the bundled grid.
    """
    try:
        lat = float(lat)
        lon = float(lon)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)) or not -90.0 <= lat <= 90.0:
        return None
    grid = _get_grid()
    if grid is None:
        return None
    return grid.undulation(lat, lon)


def is_available() -> bool:
    """Whether the bundled grid could be read."""
    return _get_grid() is not None
