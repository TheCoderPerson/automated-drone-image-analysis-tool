"""Tests for MapTileCacheService: where map tiles are cached and how the folder is kept in bounds."""

import os

import pytest

from core.services.MapTileCacheService import MapTileCacheService


def _write_tile(folder, name, size, mtime):
    path = folder / name
    path.write_bytes(b'x' * size)
    os.utime(path, (mtime, mtime))
    return path


def test_tile_filename_keeps_sources_apart():
    assert MapTileCacheService.tile_filename('map', 15, 5442, 12420) == 'map_15_5442_12420.png'
    assert (MapTileCacheService.tile_filename('satellite', 15, 5442, 12420)
            != MapTileCacheService.tile_filename('map', 15, 5442, 12420))


def test_find_tile_prefers_the_cache_folder_then_the_legacy_one(tmp_path):
    cache, legacy = tmp_path / 'cache', tmp_path / 'legacy'
    cache.mkdir()
    legacy.mkdir()
    (legacy / 'map_15_1_2.png').write_bytes(b'old')
    assert MapTileCacheService.find_tile(cache, 'map', 15, 1, 2) is None
    assert MapTileCacheService.find_tile(cache, 'map', 15, 1, 2, legacy_dir=legacy) == legacy / 'map_15_1_2.png'

    (cache / 'map_15_1_2.png').write_bytes(b'new')
    assert MapTileCacheService.find_tile(cache, 'map', 15, 1, 2, legacy_dir=legacy) == cache / 'map_15_1_2.png'


def test_default_cache_dir_is_created_under_the_user_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(MapTileCacheService, 'DEFAULT_CACHE_DIR', tmp_path / 'home' / '.adiat' / 'map_tile_cache')
    monkeypatch.setattr(MapTileCacheService, 'LEGACY_CACHE_DIR', tmp_path / 'tmp' / 'adiat_map_cache')
    folder = MapTileCacheService.default_cache_dir()
    assert folder == tmp_path / 'home' / '.adiat' / 'map_tile_cache'
    assert folder.is_dir()
    # No tiles were ever cached in the old location, so there is nothing to fall back to
    assert MapTileCacheService.legacy_cache_dir() is None


def test_default_cache_dir_falls_back_when_the_user_folder_is_unwritable(tmp_path, monkeypatch):
    blocker = tmp_path / 'not_a_folder'
    blocker.write_text('a file where the cache folder would go')
    monkeypatch.setattr(MapTileCacheService, 'DEFAULT_CACHE_DIR', blocker / 'map_tile_cache')
    monkeypatch.setattr(MapTileCacheService, 'LEGACY_CACHE_DIR', tmp_path / 'tmp' / 'adiat_map_cache')
    assert MapTileCacheService.default_cache_dir() == tmp_path / 'tmp' / 'adiat_map_cache'
    assert (tmp_path / 'tmp' / 'adiat_map_cache').is_dir()


def test_legacy_cache_dir_is_reported_when_it_exists(tmp_path, monkeypatch):
    legacy = tmp_path / 'adiat_map_cache'
    legacy.mkdir()
    monkeypatch.setattr(MapTileCacheService, 'LEGACY_CACHE_DIR', legacy)
    assert MapTileCacheService.legacy_cache_dir() == legacy


def test_prune_leaves_a_folder_under_the_cap_alone(tmp_path):
    for i in range(5):
        _write_tile(tmp_path, f'map_15_{i}_0.png', 1000, 1000 + i)
    assert MapTileCacheService.prune(tmp_path, max_bytes=10_000) == 0
    assert len(list(tmp_path.iterdir())) == 5


def test_prune_removes_the_oldest_tiles_first(tmp_path):
    for i in range(10):
        _write_tile(tmp_path, f'map_15_{i}_0.png', 1000, 1000 + i)   # tile 0 is the oldest
    keep = _write_tile(tmp_path, 'notes.txt', 5000, 1)               # not a tile: never touched

    removed = MapTileCacheService.prune(tmp_path, max_bytes=6000)

    # Trimmed to 80% of the cap (4800 bytes): four tiles left, the newest ones
    assert removed == 6
    assert sorted(p.name for p in tmp_path.glob('*.png')) == [f'map_15_{i}_0.png' for i in range(6, 10)]
    assert keep.exists()


def test_prune_of_a_missing_folder_is_harmless(tmp_path):
    assert MapTileCacheService.prune(tmp_path / 'never_created') == 0


def test_background_prune_runs_once_per_folder(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(MapTileCacheService, 'prune', classmethod(lambda cls, folder: calls.append(folder)))
    monkeypatch.setattr(MapTileCacheService, '_pruned_dirs', set())

    assert MapTileCacheService.prune_in_background(tmp_path) is True
    assert MapTileCacheService.prune_in_background(tmp_path) is False
    # The second call started nothing; wait for the one thread that was started
    import threading
    for thread in threading.enumerate():
        if thread.name == 'adiat-tile-cache-prune':
            thread.join(5)
    assert calls == [tmp_path]
