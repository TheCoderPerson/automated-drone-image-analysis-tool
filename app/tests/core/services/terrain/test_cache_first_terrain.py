"""CacheFirstTerrain: how every worker fills the cache the UI thread reads.

A worker reads through it with downloads allowed; the UI thread then reads
the same points cache-only. What matters: a cached point is never
downloaded again, a miss is, and ``downloaded`` is true exactly when the UI
thread's cache-only reads would now answer differently.
"""

from types import SimpleNamespace

from core.services.terrain.CacheFirstTerrain import CacheFirstTerrain, answered


class _Dem:
    enabled = True

    def __init__(self, cached=(), offline=False):
        self.cached = set(cached)
        self.offline = offline
        self.reads = []

    def get_elevation(self, lat, lon, offline_only=False):
        self.reads.append(((lat, lon), offline_only))
        if (lat, lon) in self.cached or (not offline_only and not self.offline):
            self.cached.add((lat, lon))
            return SimpleNamespace(source='terrain', elevation_m=300.0)
        return SimpleNamespace(source='none', elevation_m=None)


def test_a_cached_point_is_not_downloaded():
    dem = _Dem(cached={(1.0, 2.0)})
    reader = CacheFirstTerrain(dem)

    assert reader.get_elevation(1.0, 2.0).source == 'terrain'
    assert dem.reads == [((1.0, 2.0), True)]
    assert reader.downloaded is False


def test_a_miss_is_downloaded_and_noted():
    dem = _Dem()
    reader = CacheFirstTerrain(dem)

    assert reader.get_elevation(1.0, 2.0).source == 'terrain'
    assert dem.reads == [((1.0, 2.0), True), ((1.0, 2.0), False)]
    assert reader.downloaded is True


def test_a_cache_only_read_stays_cache_only():
    dem = _Dem()
    reader = CacheFirstTerrain(dem)

    assert reader.get_elevation(1.0, 2.0, offline_only=True).source == 'none'
    assert [offline for _point, offline in dem.reads] == [True]


def test_a_failed_download_is_not_noted():
    reader = CacheFirstTerrain(_Dem(offline=True))

    reader.get_elevation(1.0, 2.0)

    assert reader.downloaded is False


def test_it_reports_the_services_switch():
    dem = _Dem()
    dem.enabled = False

    assert CacheFirstTerrain(dem).enabled is False


def test_only_terrain_with_a_value_counts_as_an_answer():
    assert answered(SimpleNamespace(source='terrain', elevation_m=0.0))
    assert not answered(SimpleNamespace(source='terrain', elevation_m=None))
    assert not answered(SimpleNamespace(source='flat', elevation_m=0.0))
    assert not answered(None)
