"""Tests for the per-flight altitude anchor.

The model: a SAR mission folder holds several flights by several pilots
from several launch sites, so the estimated constant — the takeoff
elevation — is resolved per *flight segment* (aircraft serial + capture
time gaps), never per mission. Within a segment, camera = anchor + ATO.

Anchoring evidence, strongest first:
* a near-ground frame (datum never enters the arithmetic);
* the baro datum test — DJI slaves recorded altitude to the barometer
  (measured: spread exactly 0.0 over 238 real frames), so
  ``median(GPSAltitude − ATO)`` is the firmware's takeoff estimate and the
  datum question is a binary choice that overflown ground settles.

All numbers in the field-case tests are DJI_0064's: ATO 46.0 m, ground
307.2 m, GPSAltitude 358.1 m, geoid −26.6 m, surveyed launch 310.9 m. The
raw constant is 312.1 m — within 1.2 m of survey; the geoid-corrected one
(338.7 m) was the 254 ft error.

No files, no network (CLAUDE.md §3.3): frames and terrain are synthetic.
"""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from core.services.image import AltitudeAnchorService as registry
from core.services.image.AltitudeAnchorService import (
    ANCHOR_SOURCE_DATUM_TEST,
    ANCHOR_SOURCE_GPS_ENSEMBLE,
    ANCHOR_SOURCE_NEAR_GROUND,
    MISSION_SEGMENT_GAP_S,
    NEAR_GROUND_ATO_M,
    REASON_DATUM_UNRESOLVED,
    REASON_IMPLAUSIBLE,
    REASON_INCOHERENT,
    REASON_INSUFFICIENT,
    AltitudeAnchor,
    AltitudeAnchorService,
    clear_mission,
    get_mission_anchor,
    mission_anchor_elevation,
    set_mission_images,
)


@pytest.fixture(autouse=True)
def clean_registry():
    """The mission registry is module state; never leak between tests."""
    clear_mission()
    yield
    clear_mission()


class FakeTerrain:
    """Point elevations from a dict, one geoid value, call counting."""

    def __init__(self, elevations=None, default_elev=307.2, undulation=-26.6):
        self.elevations = elevations or {}
        self.default_elev = default_elev
        self.undulation = undulation
        self.elevation_calls = []
        self.geoid_calls = []

    def get_elevation(self, lat, lon, offline_only=False):
        self.elevation_calls.append((lat, lon, offline_only))
        elev = self.elevations.get((round(lat, 4), round(lon, 4)), self.default_elev)
        return SimpleNamespace(source='terrain', elevation_m=elev)

    def get_geoid_undulation(self, lat, lon, offline_only=False):
        self.geoid_calls.append((lat, lon))
        return self.undulation


def _fg(lat=30.6535, lon=-97.9536, agl=46.0, asl=358.1):
    return SimpleNamespace(lat=lat, lon=lon, agl_m=agl, asl_alt_m=asl)


def _service(frames, terrain=None, **kwargs):
    """A resolver whose frame reader is the given synthetic list."""
    frames = list(frames)
    reader = MagicMock(side_effect=lambda image: frames[image['i']])
    return AltitudeAnchorService(
        terrain_service=terrain or FakeTerrain(),
        logger=MagicMock(),
        frame_geometry_fn=reader,
        **kwargs,
    ), [{'path': f'img_{i}.jpg', 'i': i} for i in range(len(frames))]


class TestGpsEnsemble:
    """POD's path: strict_datum off, sensor-range plausibility governing."""

    def test_the_median_implied_takeoff_wins(self):
        frames = [_fg(agl=46.0 + i, asl=358.1 + i) for i in range(5)]
        terrain = FakeTerrain(default_elev=330.0)
        service, images = _service(frames, terrain)
        anchor = service.resolve(images)

        assert anchor.resolved
        assert anchor.source == ANCHOR_SOURCE_GPS_ENSEMBLE
        assert anchor.elevation_m == pytest.approx(338.7, abs=0.01)
        assert anchor.spread_m == pytest.approx(0.0, abs=0.01)

    def test_gps_noise_averages_down(self):
        noise = [7.5, -6.0, 2.0, -1.5, 0.0, 5.0, -8.0]
        frames = [_fg(asl=358.1 + n) for n in noise]
        terrain = FakeTerrain(default_elev=330.0)
        service, images = _service(frames, terrain)
        anchor = service.resolve(images)
        assert anchor.resolved
        assert abs(anchor.elevation_m - 338.7) < 3.0

    def test_incoherent_chains_are_refused(self):
        frames = [_fg(asl=358.1 + i * 40.0) for i in range(6)]
        service, images = _service(frames)
        anchor = service.resolve(images)
        assert not anchor.resolved
        assert anchor.reason == REASON_INCOHERENT

    def test_too_few_samples_are_refused(self):
        frames = [_fg(), _fg(asl=None), _fg(asl=None)]
        service, images = _service(frames)
        anchor = service.resolve(images)
        assert not anchor.resolved
        assert anchor.reason == REASON_INSUFFICIENT

    def test_no_readable_frames_is_the_same_bucket(self):
        """POD pinned this reason string before the extraction."""
        service = AltitudeAnchorService(
            terrain_service=FakeTerrain(), logger=MagicMock(),
            frame_geometry_fn=lambda image: None)
        anchor = service.resolve([{'path': 'a.jpg'}])
        assert anchor.reason == REASON_INSUFFICIENT

    def test_an_implausible_anchor_is_refused(self):
        frames = [_fg() for _ in range(5)]
        terrain = FakeTerrain(default_elev=307.2)
        service, images = _service(frames, terrain, max_plausible_agl_m=70.0)
        anchor = service.resolve(images)
        assert not anchor.resolved
        assert anchor.reason == REASON_IMPLAUSIBLE


class TestNearGroundRule:
    def test_a_launch_frame_anchors_datum_free(self):
        launch = (30.6540, -97.9530)
        frames = [SimpleNamespace(lat=launch[0], lon=launch[1], agl_m=3.0,
                                  asl_alt_m=323.6)] + [_fg() for _ in range(4)]
        terrain = FakeTerrain(elevations={(30.654, -97.953): 311.0},
                              default_elev=307.2)
        service, images = _service(frames, terrain)
        anchor = service.resolve(images)

        assert anchor.resolved
        assert anchor.source == ANCHOR_SOURCE_NEAR_GROUND
        assert anchor.elevation_m == pytest.approx(311.0)

    def test_a_cruising_mission_has_no_near_ground_frame(self):
        frames = [_fg(agl=NEAR_GROUND_ATO_M + 5.0 + i) for i in range(5)]
        terrain = FakeTerrain(default_elev=330.0)
        service, images = _service(frames, terrain)
        anchor = service.resolve(images)
        assert anchor.source == ANCHOR_SOURCE_GPS_ENSEMBLE

    def test_overrides_never_inform_the_anchor(self):
        service = AltitudeAnchorService(
            terrain_service=FakeTerrain(), logger=MagicMock(),
            custom_altitude_ft=300.0,
            frame_geometry_fn=lambda image: _fg())
        anchor = service.resolve([{'path': 'a.jpg'} for _ in range(5)])
        assert anchor.reason == REASON_INSUFFICIENT


class TestBaroDatumTest:
    """The strict path: measure the datum instead of assuming one."""

    def _resolve(self, frames, terrain, **kwargs):
        service, images = _service(frames, terrain, strict_datum=True, **kwargs)
        return service.resolve(images)

    def test_the_field_case_resolves_orthometric(self):
        """DJI_0064: raw constant 312.1 sits on overflown ground (307.2);
        the geoid-corrected 338.7 sits 31.5 m above anything flown."""
        frames = [_fg() for _ in range(5)]
        anchor = self._resolve(frames, FakeTerrain(default_elev=307.2))

        assert anchor.resolved
        assert anchor.source == ANCHOR_SOURCE_DATUM_TEST
        assert anchor.elevation_m == pytest.approx(312.1, abs=0.01)
        # And the AGL it yields is the surveyed one, not the 254 ft error.
        agl = anchor.elevation_m + 46.0 - 307.2
        assert agl == pytest.approx(50.9, abs=0.1)      # ~167 ft

    def test_an_ellipsoidal_recorder_resolves_ellipsoidal(self):
        """SRT-style: recorded altitude ellipsoidal, per video.csv.

        Ground truly at 338.7: the corrected candidate lands on it and the
        raw one is 26.6 m below anything flown.
        """
        frames = [_fg() for _ in range(5)]
        anchor = self._resolve(frames, FakeTerrain(default_elev=338.7))

        assert anchor.resolved
        assert anchor.source == ANCHOR_SOURCE_DATUM_TEST
        assert anchor.elevation_m == pytest.approx(338.7, abs=0.01)

    def test_relief_matching_both_candidates_refuses(self):
        """Ground at both elevations: the test cannot know which launch."""
        frames = [_fg(lat=30.6535), _fg(lat=30.6600), _fg(lat=30.6535),
                  _fg(lat=30.6600), _fg(lat=30.6535)]
        terrain = FakeTerrain(elevations={(30.66, -97.9536): 338.0},
                              default_elev=312.0)
        anchor = self._resolve(frames, terrain)
        assert not anchor.resolved
        assert anchor.reason == REASON_DATUM_UNRESOLVED

    def test_a_valley_launch_outside_the_flight_refuses(self):
        """Neither candidate near overflown ground -> no coin flip."""
        frames = [_fg() for _ in range(5)]
        anchor = self._resolve(frames, FakeTerrain(default_elev=290.0))
        assert not anchor.resolved
        assert anchor.reason == REASON_DATUM_UNRESOLVED

    def test_a_small_undulation_refuses(self):
        """Candidates closer than ground can separate: refuse, cheaply.

        The fallback's error is bounded by the same small separation.
        """
        frames = [_fg() for _ in range(5)]
        terrain = FakeTerrain(default_elev=307.2, undulation=-8.0)
        anchor = self._resolve(frames, terrain)
        assert not anchor.resolved
        assert anchor.reason == REASON_DATUM_UNRESOLVED

    def test_an_unslaved_recorder_refuses(self):
        """Spread means the altitude is not baro-slaved; the constant is
        not a takeoff estimate and must not be used as one."""
        frames = [_fg(asl=358.1 + i * 40.0) for i in range(6)]
        anchor = self._resolve(frames, FakeTerrain(default_elev=307.2))
        assert not anchor.resolved
        assert anchor.reason == REASON_INCOHERENT

    def test_no_geoid_data_refuses(self):
        """Without the undulation there is no second candidate to test."""
        frames = [_fg() for _ in range(5)]
        terrain = FakeTerrain(default_elev=307.2, undulation=None)
        anchor = self._resolve(frames, terrain)
        assert not anchor.resolved
        assert anchor.reason == REASON_DATUM_UNRESOLVED

    def test_a_near_ground_frame_outranks_the_datum_test(self):
        launch = (30.6540, -97.9530)
        frames = [SimpleNamespace(lat=launch[0], lon=launch[1], agl_m=3.0,
                                  asl_alt_m=None)] + [_fg() for _ in range(4)]
        terrain = FakeTerrain(elevations={(30.654, -97.953): 311.0},
                              default_elev=307.2)
        anchor = self._resolve(frames, terrain)
        assert anchor.source == ANCHOR_SOURCE_NEAR_GROUND


class TestSegmentation:
    """A SAR folder is many flights; the constant holds per flight."""

    T0 = datetime(2026, 8, 20, 10, 0, 0)

    def _meta(self, table):
        return lambda image: table[image['path']]

    def test_a_time_gap_starts_a_new_flight(self):
        table = {
            'a.jpg': ('SN1', self.T0),
            'b.jpg': ('SN1', self.T0 + timedelta(seconds=120)),
            'c.jpg': ('SN1', self.T0 + timedelta(seconds=MISSION_SEGMENT_GAP_S + 200)),
        }
        images = [{'path': p} for p in table]
        segments = AltitudeAnchorService.segment_mission(
            images, metadata_fn=self._meta(table))
        assert [[im['path'] for im in seg] for seg in segments] == [
            ['a.jpg', 'b.jpg'], ['c.jpg']]

    def test_simultaneous_pilots_are_split_by_serial(self):
        """Two aircraft interleave in capture time; time alone would merge
        them into one impossible flight."""
        table = {
            'a1.jpg': ('SN1', self.T0),
            'b1.jpg': ('SN2', self.T0 + timedelta(seconds=10)),
            'a2.jpg': ('SN1', self.T0 + timedelta(seconds=20)),
            'b2.jpg': ('SN2', self.T0 + timedelta(seconds=30)),
        }
        images = [{'path': p} for p in table]
        segments = AltitudeAnchorService.segment_mission(
            images, metadata_fn=self._meta(table))
        grouped = sorted([sorted(im['path'] for im in seg) for seg in segments])
        assert grouped == [['a1.jpg', 'a2.jpg'], ['b1.jpg', 'b2.jpg']]

    def test_unreadable_metadata_isolates_the_image(self):
        """No serial and no timestamp: the image can borrow no flight's
        launch site, so it anchors nothing and falls back."""
        table = {'a.jpg': ('SN1', self.T0), 'b.jpg': (None, None)}
        images = [{'path': p} for p in table]
        segments = AltitudeAnchorService.segment_mission(
            images, metadata_fn=self._meta(table))
        assert sorted(len(seg) for seg in segments) == [1, 1]

    def test_a_quick_battery_swap_merges_harmlessly(self):
        """Same site, sub-gap turnaround: same takeoff elevation anyway."""
        table = {
            'a.jpg': ('SN1', self.T0),
            'b.jpg': ('SN1', self.T0 + timedelta(seconds=MISSION_SEGMENT_GAP_S - 60)),
        }
        images = [{'path': p} for p in table]
        segments = AltitudeAnchorService.segment_mission(
            images, metadata_fn=self._meta(table))
        assert len(segments) == 1


class TestMissionRegistry:
    """Per-flight anchors, addressed by image path."""

    class FakeResolver:
        """Stands in for AltitudeAnchorService inside the registry."""

        calls = []
        anchors = {}
        segments = None

        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def resolve(self, images, offline_only=False):
            type(self).calls.append((tuple(im['path'] for im in images),
                                     offline_only))
            key = images[0]['path']
            return type(self).anchors.get(
                key, AltitudeAnchor(reason=REASON_DATUM_UNRESOLVED))

        @classmethod
        def segment_mission(cls, images, metadata_fn=None):
            if cls.segments is not None:
                return cls.segments
            return [list(images)]

    @pytest.fixture(autouse=True)
    def fake_resolver(self, monkeypatch):
        self.FakeResolver.calls = []
        self.FakeResolver.anchors = {}
        self.FakeResolver.segments = None
        monkeypatch.setattr(registry, 'AltitudeAnchorService', self.FakeResolver)
        yield

    def test_no_mission_means_no_anchor(self):
        assert get_mission_anchor() is None
        assert mission_anchor_elevation() is None

    def test_a_single_flight_resolves_without_a_path(self):
        self.FakeResolver.anchors['a.jpg'] = AltitudeAnchor(
            elevation_m=311.0, source=ANCHOR_SOURCE_NEAR_GROUND)
        set_mission_images([{'path': 'a.jpg'}])
        assert mission_anchor_elevation() == pytest.approx(311.0)
        # Cached: a second ask does not re-resolve.
        assert mission_anchor_elevation() == pytest.approx(311.0)
        assert len(self.FakeResolver.calls) == 1

    def test_one_flights_launch_never_anchors_another(self):
        """The SAR scenario: two flights, one launch frame.

        Flight A (with the launch frame) anchors its own images; flight B's
        resolve nothing and fall back, rather than borrowing A's ground.
        """
        flight_a = [{'path': 'a1.jpg'}, {'path': 'a2.jpg'}]
        flight_b = [{'path': 'b1.jpg'}, {'path': 'b2.jpg'}]
        self.FakeResolver.segments = [flight_a, flight_b]
        self.FakeResolver.anchors['a1.jpg'] = AltitudeAnchor(
            elevation_m=250.0, source=ANCHOR_SOURCE_NEAR_GROUND)
        set_mission_images(flight_a + flight_b)

        assert mission_anchor_elevation(image_path='a2.jpg') == pytest.approx(250.0)
        assert mission_anchor_elevation(image_path='b1.jpg') is None
        # And with several flights, a pathless ask answers nothing.
        assert mission_anchor_elevation() is None

    def test_an_unknown_path_resolves_nothing(self):
        set_mission_images([{'path': 'a.jpg'}])
        assert mission_anchor_elevation(image_path='elsewhere.jpg') is None

    def test_a_new_mission_drops_every_anchor(self):
        self.FakeResolver.anchors['a.jpg'] = AltitudeAnchor(
            elevation_m=311.0, source=ANCHOR_SOURCE_NEAR_GROUND)
        set_mission_images([{'path': 'a.jpg'}])
        mission_anchor_elevation()
        set_mission_images([{'path': 'other.jpg'}])
        assert registry._segment_anchors == {}

    def test_an_offline_failure_is_retried_by_a_full_access_caller(self):
        attempts = []

        class OfflineAware(self.FakeResolver):
            def resolve(self, images, offline_only=False):
                attempts.append(offline_only)
                if offline_only:
                    return AltitudeAnchor(reason=REASON_INSUFFICIENT)
                return AltitudeAnchor(elevation_m=311.0,
                                      source=ANCHOR_SOURCE_NEAR_GROUND)

        with patch.object(registry, 'AltitudeAnchorService', OfflineAware):
            set_mission_images([{'path': 'a.jpg'}])
            assert mission_anchor_elevation(offline_only=True) is None
            assert mission_anchor_elevation(offline_only=True) is None
            assert attempts == [True]
            assert mission_anchor_elevation(offline_only=False) == pytest.approx(311.0)
            assert mission_anchor_elevation(offline_only=True) == pytest.approx(311.0)
            assert attempts == [True, False]

    def test_a_full_access_failure_is_final(self):
        set_mission_images([{'path': 'a.jpg'}])
        assert mission_anchor_elevation(offline_only=False) is None
        assert mission_anchor_elevation(offline_only=False) is None
        assert len(self.FakeResolver.calls) == 1

    def test_the_registry_requires_a_measured_datum(self, monkeypatch):
        captured = {}
        base = self.FakeResolver

        class SpyResolver(base):
            def __init__(self, **kwargs):
                captured.update(kwargs)
                super().__init__(**kwargs)

        monkeypatch.setattr(registry, 'AltitudeAnchorService', SpyResolver)
        set_mission_images([{'path': 'a.jpg'}])
        get_mission_anchor(offline_only=True)
        assert captured.get('strict_datum') is True


class TestFetchingTheAnchorEvidence:
    """The network half of the cache-only anchor.

    Display callers resolve the flight anchor cache-only and keep a
    cache-only failure until something changes. ``fetch_anchor_terrain``
    is what changes it without the area download: a worker downloads the
    DEM beneath the flight's sampled frames and forgets the failure, so the
    next cache-only resolve answers.
    """

    class _Dem:
        """A point cache in front of a DEM; online reads always answer
        unless ``offline``."""

        enabled = True

        def __init__(self, offline=False):
            self.offline = offline
            self.cached = set()
            self.reads = []
            self.on_download = None

        def get_elevation(self, lat, lon, offline_only=False):
            self.reads.append(((lat, lon), offline_only))
            if (lat, lon) in self.cached:
                return SimpleNamespace(source='terrain', elevation_m=self.elevation(lat))
            if offline_only or self.offline:
                return SimpleNamespace(source='none', elevation_m=None)
            if self.on_download is not None:
                self.on_download()
            self.cached.add((lat, lon))
            return SimpleNamespace(source='terrain', elevation_m=self.elevation(lat))

        @staticmethod
        def elevation(lat):
            return 300.0 + (lat - 30.0) * 1000.0

        def get_geoid_undulation(self, lat, lon, offline_only=False):
            return -26.6

        def online_reads(self):
            return [point for point, offline in self.reads if not offline]

    @staticmethod
    def _flight(name, n=6, lat0=30.0):
        """A flight whose first frame was taken at the launch point."""
        images = [{'path': f'{name}{i}.jpg'} for i in range(n)]
        frames = {
            f'{name}{i}.jpg': _fg(lat=lat0 + i * 1e-4, lon=-97.0,
                                  agl=2.0 if i == 0 else 46.0, asl=None)
            for i in range(n)
        }
        return images, frames

    @pytest.fixture
    def mission(self, monkeypatch):
        """Registers flights; the registry's resolver reads ``dem``."""
        dem = self._Dem()
        frames = {}
        segments = []

        monkeypatch.setattr(AltitudeAnchorService, '_frame_geometry',
                            lambda self, image: frames[image['path']])
        monkeypatch.setattr(AltitudeAnchorService, 'segment_mission',
                            staticmethod(lambda images, metadata_fn=None: [list(s) for s in segments]))
        monkeypatch.setattr(AltitudeAnchorService, 'terrain',
                            property(lambda self: self._terrain or dem))

        def register(*flights):
            segments.clear()
            images = []
            for flight_images, flight_frames in flights:
                segments.append(flight_images)
                frames.update(flight_frames)
                images.extend(flight_images)
            set_mission_images(images)

        return SimpleNamespace(dem=dem, register=register)

    def test_the_anchor_resolves_cache_only_once_its_evidence_is_fetched(self, mission):
        mission.register(self._flight('a'))
        assert mission_anchor_elevation(offline_only=True, image_path='a3.jpg') is None

        assert registry.fetch_anchor_terrain('a3.jpg', mission.dem) is True

        # The launch frame's ground, read from the cache.
        assert mission_anchor_elevation(offline_only=True, image_path='a3.jpg') == pytest.approx(300.0)

    def test_evidence_fetched_before_anyone_asked_serves_the_first_ask(self, mission):
        mission.register(self._flight('a'))

        registry.fetch_anchor_terrain('a0.jpg', mission.dem)

        assert mission_anchor_elevation(offline_only=True, image_path='a0.jpg') == pytest.approx(300.0)

    def test_it_fetches_exactly_where_a_resolve_reads(self, mission):
        """The evidence points and the resolver must not drift apart."""
        images, frames = self._flight('a')
        mission.register((images, frames))
        reader = self._Dem()
        AltitudeAnchorService(terrain_service=reader, strict_datum=True,
                              logger=MagicMock()).resolve(images, offline_only=False)
        resolver_points = {point for point, _offline in reader.reads}

        registry.fetch_anchor_terrain('a0.jpg', mission.dem)

        assert set(mission.dem.online_reads()) == resolver_points
        assert resolver_points == {(fg.lat, fg.lon) for fg in frames.values()}

    def test_complete_evidence_is_not_fetched_again(self, mission):
        mission.register(self._flight('a'))
        registry.fetch_anchor_terrain('a0.jpg', mission.dem)
        mission.dem.reads = []

        assert registry.fetch_anchor_terrain('a5.jpg', mission.dem) is False
        assert mission.dem.reads == []

    def test_a_resolved_anchor_needs_nothing(self, mission):
        mission.register(self._flight('a'))
        assert mission_anchor_elevation(offline_only=False, image_path='a0.jpg') == pytest.approx(300.0)
        mission.dem.reads = []

        assert registry.fetch_anchor_terrain('a0.jpg', mission.dem) is False
        assert mission.dem.reads == []

    def test_a_full_access_failure_stays_final(self, mission):
        images, frames = self._flight('a')
        for fg in frames.values():
            fg.agl_m = 46.0          # no launch frame, no MSL: unresolvable
        mission.register((images, frames))
        assert mission_anchor_elevation(offline_only=False, image_path='a0.jpg') is None
        mission.dem.reads = []

        assert registry.fetch_anchor_terrain('a0.jpg', mission.dem) is False
        assert mission.dem.reads == []

    def test_nothing_downloadable_keeps_the_failure_and_tries_again_later(self, mission):
        mission.register(self._flight('a'))
        assert mission_anchor_elevation(offline_only=True, image_path='a0.jpg') is None
        offline = self._Dem(offline=True)

        assert registry.fetch_anchor_terrain('a0.jpg', offline) is False
        assert registry._segment_anchors[0].resolved is False      # still cached
        # Not marked complete: the next image's prefetch tries again.
        assert registry.fetch_anchor_terrain('a1.jpg', mission.dem) is True
        assert mission_anchor_elevation(offline_only=True, image_path='a1.jpg') == pytest.approx(300.0)

    def test_only_the_open_images_flight_is_fetched_and_forgotten(self, mission):
        mission.register(self._flight('a'), self._flight('b', lat0=30.01))
        assert mission_anchor_elevation(offline_only=True, image_path='a0.jpg') is None
        assert mission_anchor_elevation(offline_only=True, image_path='b0.jpg') is None

        registry.fetch_anchor_terrain('b2.jpg', mission.dem)

        assert {round(lat, 2) for lat, _lon in mission.dem.online_reads()} == {30.01}
        assert 0 in registry._segment_anchors          # flight a: untouched
        assert 1 not in registry._segment_anchors      # flight b: forgotten
        assert mission_anchor_elevation(offline_only=True, image_path='b2.jpg') == pytest.approx(310.0)

    def test_a_mission_registered_meanwhile_is_not_marked(self, mission):
        """A re-registration (the area download landing) starts afresh; a
        fetch for the old registration must not mark the new one."""
        mission.register(self._flight('a'))
        mission.dem.on_download = lambda: (setattr(mission.dem, 'on_download', None),
                                           mission.register(self._flight('a')))

        registry.fetch_anchor_terrain('a0.jpg', mission.dem)

        assert registry._segment_evidence == set()

    def test_no_mission_or_an_unknown_image_fetches_nothing(self, mission):
        assert registry.fetch_anchor_terrain('a0.jpg', mission.dem) is False
        mission.register(self._flight('a'))
        assert registry.fetch_anchor_terrain('elsewhere.jpg', mission.dem) is False
        assert registry.fetch_anchor_terrain(None, mission.dem) is False
        assert mission.dem.reads == []


# ---------------------------------------------------------------------------
# One frame whose ATO is off its flight's barometric reference
# ---------------------------------------------------------------------------

# A barometer-slaved recorder: GPSAltitude = takeoff estimate + ATO, so
# GPSAltitude - ATO is one constant across the flight (here 300 m, the
# launch point's elevation). The launch point is DEM 300 m; the flight
# cruises 120 m above it over ground at 250 m.
_LAUNCH = (30.0, -97.0)
_OFFSET_M = 300.0


def _slaved(lat, lon, ato, true_ato=None):
    """A frame on the slaved recorder; ``true_ato`` != ``ato`` is a bad ATO."""
    return _fg(lat=lat, lon=lon, agl=ato, asl=_OFFSET_M + (ato if true_ato is None else true_ato))


def _flight_terrain():
    return FakeTerrain(elevations={_LAUNCH: 300.0}, default_elev=250.0)


def _cruise(n=8):
    return [_slaved(30.001 + i * 1e-3, -97.0, 120.0) for i in range(n)]


class TestFrameConsistency:

    def _anchor(self, spread=0.0):
        return AltitudeAnchor(elevation_m=300.0, source=ANCHOR_SOURCE_NEAR_GROUND,
                              ato_offset_m=_OFFSET_M, ato_offset_spread_m=spread)

    def test_a_frame_on_its_flights_reference_is_consistent(self):
        assert self._anchor().frame_is_consistent(_slaved(30.0, -97.0, 120.0))

    def test_a_wrong_low_ato_is_caught(self):
        """ATO reads 4 m; the aircraft is 120 m up. Anchored, the camera sat
        116 m too low - no warning, and no rescue."""
        assert not self._anchor().frame_is_consistent(_slaved(30.0, -97.0, 4.0, true_ato=120.0))

    @pytest.mark.parametrize("error_m, consistent", [(9.0, True), (-9.0, True), (11.0, False), (-11.0, False)])
    def test_the_floor_is_ten_metres(self, error_m, consistent):
        fg = _fg(agl=120.0, asl=_OFFSET_M + 120.0 + error_m)
        assert self._anchor().frame_is_consistent(fg) is consistent

    def test_an_unslaved_recorders_noise_widens_the_tolerance(self):
        """GPS vertical noise (MAD 4 m) must not refuse ordinary frames."""
        fg = _fg(agl=120.0, asl=_OFFSET_M + 120.0 + 15.0)
        assert self._anchor(spread=4.0).frame_is_consistent(fg)
        assert not self._anchor(spread=4.0).frame_is_consistent(
            _fg(agl=120.0, asl=_OFFSET_M + 120.0 + 25.0))

    @pytest.mark.parametrize("fg", [
        None,
        _fg(agl=4.0, asl=None),                   # no GPS altitude: nothing to test
        SimpleNamespace(lat=30.0, lon=-97.0, agl_m=None, asl_alt_m=420.0),
    ])
    def test_without_evidence_a_frame_is_accepted(self, fg):
        assert self._anchor().frame_is_consistent(fg)

    def test_without_a_flight_offset_every_frame_is_accepted(self):
        anchor = AltitudeAnchor(elevation_m=300.0, source=ANCHOR_SOURCE_NEAR_GROUND)
        assert anchor.frame_is_consistent(_slaved(30.0, -97.0, 4.0, true_ato=120.0))

    def test_a_resolved_anchor_carries_its_flights_offset(self):
        frames = [_slaved(*_LAUNCH, 2.0)] + _cruise()
        service, images = _service(frames, terrain=_flight_terrain(), strict_datum=True)

        anchor = service.resolve(images)

        assert anchor.elevation_m == pytest.approx(300.0)
        assert (anchor.ato_offset_m, anchor.ato_offset_spread_m) == (pytest.approx(_OFFSET_M), 0.0)

    def test_an_incoherent_flight_has_no_offset_to_hold_frames_to(self):
        """GPS and ATO disagreeing across the flight (MAD > 15 m) define no
        constant; the anchor (here from the launch frame) is kept, untested."""
        frames = [_slaved(*_LAUNCH, 2.0)] + [
            _fg(lat=30.001 + i * 1e-3, lon=-97.0, agl=120.0, asl=_OFFSET_M + 120.0 + 40.0 * (i % 3 - 1))
            for i in range(9)]
        service, images = _service(frames, terrain=_flight_terrain(), strict_datum=True)

        anchor = service.resolve(images)

        assert anchor.resolved
        assert anchor.ato_offset_m is None

    def test_a_bad_low_ato_cannot_pose_as_the_launch_frame(self):
        """The near-ground rule takes the lowest frame. One reading 1 m while
        120 m up over 250 m ground made 250 m the takeoff point for the whole
        flight - plausible enough to pass, and 50 m wrong for every frame."""
        bad = _slaved(30.02, -97.0, 1.0, true_ato=120.0)
        frames = [_slaved(*_LAUNCH, 2.0)] + _cruise() + [bad]
        service, images = _service(frames, terrain=_flight_terrain(), strict_datum=True)

        anchor = service.resolve(images)

        assert anchor.elevation_m == pytest.approx(300.0)


class TestTheRegistryRefusesAnInconsistentFrame:
    """Every consumer asks mission_anchor_elevation, so all refuse alike."""

    @pytest.fixture
    def mission(self, monkeypatch):
        frames = {'launch.jpg': _slaved(*_LAUNCH, 2.0),
                  'bad.jpg': _slaved(30.02, -97.0, 4.0, true_ato=120.0)}
        frames.update({f'c{i}.jpg': fg for i, fg in enumerate(_cruise())})
        reads = []

        def read(self, image):
            reads.append(image['path'])
            assert image.get('wingtra_agl_ft') is None, "the frame's own ATO, never an override"
            return frames[image['path']]

        terrain = _flight_terrain()
        monkeypatch.setattr(AltitudeAnchorService, '_frame_geometry', read)
        monkeypatch.setattr(AltitudeAnchorService, 'terrain', property(lambda self: terrain))
        # One flight: the fake paths carry no serial or capture time to split on.
        monkeypatch.setattr(AltitudeAnchorService, 'segment_mission',
                            staticmethod(lambda images, metadata_fn=None: [list(images)]))
        images = [{'path': path} for path in frames]
        set_mission_images(images)
        return SimpleNamespace(reads=reads, images=images)

    def test_the_flight_is_anchored_and_the_bad_frame_is_not(self, mission):
        assert mission_anchor_elevation(offline_only=False, image_path='c3.jpg') == pytest.approx(300.0)
        assert mission_anchor_elevation(offline_only=False, image_path='launch.jpg') == pytest.approx(300.0)
        assert mission_anchor_elevation(offline_only=False, image_path='bad.jpg') is None

    def test_aoi_geolocation_reads_the_same_verdict(self, mission):
        """estimate_aoi_gps gates the low-ATO rescue on this lookup, so the
        refused frame is rescued (and its inverse, GSD and footprint with
        it) while the rest of its flight stays anchored."""
        from core.services.image.AOIService import AOIService
        assert AOIService._flight_anchor_elevation({'path': 'bad.jpg'}) is None
        assert AOIService._flight_anchor_elevation({'path': 'c3.jpg'}) == pytest.approx(300.0)

    def test_the_flight_anchor_itself_is_unchanged(self, mission):
        anchor = get_mission_anchor(offline_only=False, image_path='bad.jpg')
        assert anchor.elevation_m == pytest.approx(300.0)

    def test_each_frame_is_read_once(self, mission):
        mission_anchor_elevation(offline_only=False, image_path='bad.jpg')
        before = mission.reads.count('bad.jpg')
        for _ in range(3):
            assert mission_anchor_elevation(offline_only=False, image_path='bad.jpg') is None
        assert mission.reads.count('bad.jpg') == before

    def test_a_new_mission_forgets_the_verdicts(self, mission):
        mission_anchor_elevation(offline_only=False, image_path='bad.jpg')
        set_mission_images(mission.images)
        assert registry._frame_consistency == {}
