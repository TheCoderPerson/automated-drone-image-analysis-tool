"""CacheFirstTerrain - read the DEM from the cache, download only what is missing.

The viewer reads the DEM cache-only on the UI thread, where a tile download
freezes navigation, and fills the cache from worker threads. Each worker
repeats the same reading the UI thread will do with this in front of its own
terrain service: every read tries the cache first, only a miss goes to the
network, and ``downloaded`` then says whether the UI thread's cache-only
results would now come out differently - the condition for redrawing.

Used by the image's readouts (ImageService.fetch_working_altitude_terrain),
the flight anchor (AltitudeAnchorService.fetch_anchor_terrain), the GPS map
footprint (FootprintService.fetch_footprint_terrain) and the Wingtra AGL
recompute (WingtraDataController).
"""


class CacheFirstTerrain:
    """A terrain service that downloads only what its cache lacks."""

    def __init__(self, terrain_service):
        self._terrain = terrain_service
        self.downloaded = False

    @property
    def enabled(self):
        return bool(getattr(self._terrain, 'enabled', False))

    def get_elevation(self, lat, lon, offline_only=False):
        cached = self._terrain.get_elevation(lat, lon, offline_only=True)
        if offline_only or answered(cached):
            return cached
        fetched = self._terrain.get_elevation(lat, lon)
        if answered(fetched):
            self.downloaded = True
        return fetched


def answered(result) -> bool:
    """Whether an elevation lookup found terrain (not a flat stand-in)."""
    return (result is not None and getattr(result, 'source', None) == 'terrain'
            and getattr(result, 'elevation_m', None) is not None)
