"""Reading a Wingtra photogrammetry CSV.

This logic shipped inside ``WingtraDataController`` with no coverage at all -
a CSV parser, a fuzzy header mapper, a filename matcher and a geoid-corrected
AGL calculation, all reachable only by driving a file dialog.

Two of these tests are about a wrong number rather than a crash, and those
are the ones that matter:

* the geoid correction. The CSV's altitude is ellipsoidal and the DEM is
  orthometric; differencing them directly overstates height above the ground
  by the local geoid separation, and the error is invisible on the bench.
* ``kappa_to_bearing``. The two conventions agree at 0 and 180, so getting
  the sign wrong mirrors every other heading through north and still looks
  plausible.
"""

import os
from types import SimpleNamespace

import cv2
import numpy as np
import piexif
import pytest

from core.services.image.WingtraDataService import (
    AGL_CANCELLED,
    AGL_IMPLAUSIBLE,
    AGL_NO_GEOID,
    AGL_NO_TERRAIN,
    AGL_TERRAIN_DISABLED,
    GEOTAG_PITCH_KEY,
    GEOTAG_ROLL_KEY,
    GEOTAGS_DECLINED,
    GEOTAGS_LOADED,
    METERS_TO_FEET,
    GeotagSource,
    WingtraCsvCandidate,
    WingtraImageData,
    apply_assignment,
    apply_geotag,
    assign_geotags,
    attach_geotags,
    build_column_map,
    build_load_report,
    candidate_folders,
    clear_geotag,
    compute_agl,
    find_wingtra_csvs,
    has_geotag,
    image_needs_geotags,
    imagery_needs_geotags,
    is_wingtra_image,
    kappa_to_bearing,
    link_csv_paths,
    merge_geotag_links,
    opk_camera_to_ned,
    opk_to_camera_pose,
    parse_wingtra_csv,
    plan_geotag_csvs,
    read_csv_image_names,
    resolve_altitude_ft,
    resolve_geotags_csvs,
    summarize_agl,
    summarize_errors,
    terrain_points,
    wingtra_agl_ft,
)
from helpers.PhotogrammetryHelper import build_camera_to_ned

WINGTRA_HEADER = (
    "# image name,latitude [decimal degrees],longitude [decimal degrees],"
    "altitude [meter],omega [degrees],phi [degrees],kappa [degrees],"
    "accuracy horizontal [meter],accuracy vertical [meter]"
)


def _write(tmp_path, *rows, header=WINGTRA_HEADER, name="flight.csv"):
    path = tmp_path / name
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return str(path)


def _row(name="IMG_0001.JPG", lat=30.2672, lon=-97.7431, alt=350.0,
         omega=0.5, phi=1.2, kappa=45.0):
    return f"{name},{lat},{lon},{alt},{omega},{phi},{kappa},0.02,0.03"


# ---------------------------------------------------------------------------
# parse_wingtra_csv
# ---------------------------------------------------------------------------

def test_a_wingtra_export_parses(tmp_path):
    data, errors = parse_wingtra_csv(_write(tmp_path, _row()))

    assert errors == []
    entry = data["IMG_0001.JPG"]
    assert entry.latitude == pytest.approx(30.2672)
    assert entry.altitude_asl == pytest.approx(350.0)
    assert entry.kappa == pytest.approx(45.0)
    assert entry.accuracy_h == pytest.approx(0.02)
    assert entry.altitude_agl is None      # not computed yet


def test_alternate_header_spellings_are_accepted(tmp_path):
    """The header text differs between Wingtra versions and hand-edited
    exports; matching it exactly rejected files that were perfectly usable."""
    header = "filename,lat,lon,alt,Omega,PHI,kappa"
    data, errors = parse_wingtra_csv(_write(
        tmp_path, "IMG_1.JPG,30.1,-97.1,300,0,1,90", header=header))

    assert errors == []
    assert data["IMG_1.JPG"].kappa == pytest.approx(90.0)
    # Accuracy columns are optional and default rather than fail.
    assert data["IMG_1.JPG"].accuracy_h == 0.0


def test_yaw_pitch_roll_columns_are_not_read_as_opk(tmp_path):
    """An Agisoft-style yaw/pitch/roll export is a different convention: yaw
    is clockwise, kappa counter-clockwise. Reading yaw as kappa mirrored
    every heading, so such a file is not a geotags file at all."""
    header = "label,latitude,longitude,altitude,yaw,pitch,roll"
    data, errors = parse_wingtra_csv(_write(
        tmp_path, "IMG_1.JPG,30.1,-97.1,300,90,0,0", header=header))

    assert data == {}
    assert any("Missing required columns" in e for e in errors)
    assert read_csv_image_names(_write(
        tmp_path, "IMG_1.JPG,30.1,-97.1,300,90,0,0", header=header, name="ypr.csv")) is None


def test_a_missing_required_column_rejects_the_file(tmp_path):
    header = "filename,lat,lon,alt"          # no orientation triple
    data, errors = parse_wingtra_csv(_write(tmp_path, "a.jpg,1,2,3", header=header))

    assert data == {}
    assert any("Missing required columns" in e for e in errors)
    assert any("omega" in e for e in errors)


def test_no_header_is_reported(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_text("", encoding="utf-8")

    data, errors = parse_wingtra_csv(str(path))

    assert data == {}
    assert errors == ["CSV file has no header row"]


def test_one_bad_row_does_not_cost_the_flight(tmp_path):
    """A truncated final line is normal in a card pull."""
    data, errors = parse_wingtra_csv(_write(
        tmp_path,
        _row("IMG_0001.JPG"),
        "IMG_0002.JPG,not-a-number,-97.7,350,0,1,45,0.02,0.03",
        _row("IMG_0003.JPG")))

    assert set(data) == {"IMG_0001.JPG", "IMG_0003.JPG"}
    assert len(errors) == 1
    assert "Row 3" in errors[0]


def test_a_blank_row_is_skipped_silently(tmp_path):
    """Trailing blank rows are not errors worth showing the operator."""
    data, errors = parse_wingtra_csv(_write(tmp_path, _row(), ",,,,,,,,"))

    assert set(data) == {"IMG_0001.JPG"}
    assert errors == []


def test_a_short_row_costs_only_itself(tmp_path):
    """A row missing its last cells used to raise on None.strip() and end
    the parse there, silently dropping every row after it."""
    data, errors = parse_wingtra_csv(_write(
        tmp_path,
        _row("IMG_0001.JPG"),
        "IMG_0002.JPG,30.1,-97.1",
        _row("IMG_0003.JPG")))

    assert set(data) == {"IMG_0001.JPG", "IMG_0003.JPG"}
    assert len(errors) == 1
    assert "IMG_0002.JPG" in errors[0] and "missing altitude" in errors[0]


def test_a_row_with_data_but_no_name_is_reported(tmp_path):
    data, errors = parse_wingtra_csv(_write(
        tmp_path, _row(), ",30.1,-97.1,300,0,1,45,0.02,0.03"))

    assert set(data) == {"IMG_0001.JPG"}
    assert errors == ["Row 3: no image name"]


def test_a_name_on_two_rows_is_ambiguous_and_skipped(tmp_path):
    """Nothing says which of the two rows is right."""
    data, errors = parse_wingtra_csv(_write(
        tmp_path, _row("A.JPG", kappa=10), _row("B.JPG"), _row("A.JPG", kappa=200)))

    assert set(data) == {"B.JPG"}
    assert any("A.JPG appears on rows 2, 4" in e for e in errors)


@pytest.mark.parametrize('bad', ["nan", "inf", "91"])
def test_impossible_coordinates_are_rejected(tmp_path, bad):
    data, errors = parse_wingtra_csv(_write(tmp_path, _row(lat=bad), _row("B.JPG")))

    assert set(data) == {"B.JPG"}
    assert len(errors) == 1


def test_a_missing_file_is_reported_not_raised(tmp_path):
    data, errors = parse_wingtra_csv(str(tmp_path / "nope.csv"))

    assert data == {}
    assert any("File not found" in e for e in errors)


def test_a_byte_order_mark_does_not_break_the_first_header(tmp_path):
    """Excel writes one; it used to land inside the first column name."""
    path = tmp_path / "bom.csv"
    path.write_text("﻿" + WINGTRA_HEADER + "\n" + _row() + "\n",
                    encoding="utf-8")

    data, errors = parse_wingtra_csv(str(path))

    assert errors == []
    assert "IMG_0001.JPG" in data


# ---------------------------------------------------------------------------
# build_column_map
# ---------------------------------------------------------------------------

def test_header_matching_ignores_case_and_padding():
    mapping = build_column_map(["  # Image Name ", "LATITUDE", "Lon", "ALT",
                                "Omega", "Phi", "Kappa"])

    assert mapping["image"] == "  # Image Name "
    assert mapping["latitude"] == "LATITUDE"
    assert mapping["longitude"] == "Lon"


def test_the_first_matching_alias_wins():
    """Alias order is the tie-break when an export carries two spellings."""
    mapping = build_column_map(["image", "image name", "lat", "lon", "alt",
                                "omega", "phi", "kappa"])

    assert mapping["image"] == "image name"   # earlier in the alias list


# ---------------------------------------------------------------------------
# assign_geotags: rows to images, scoped by folder
# ---------------------------------------------------------------------------

def _parsed(*names):
    return {name: WingtraImageData(name, 30.0, -97.0, 300.0, 0, 0, 0, 0, 0)
            for name in names}


def _source(folder, *names):
    return GeotagSource(path=str(folder / "geotags.csv"), rows=_parsed(*names))


def _dicts(folder, *names):
    return [{'path': str(folder / name), 'name': name} for name in names]


def test_exact_names_match(tmp_path):
    assignment = assign_geotags([_source(tmp_path, "A.JPG", "B.JPG")],
                                _dicts(tmp_path, "A.JPG", "B.JPG", "C.JPG"))

    assert len(assignment.matches) == 2
    assert assignment.unmatched_csv == {str(tmp_path / "geotags.csv"): []}
    assert assignment.unmatched_images == ["C.JPG"]


def test_case_differences_still_match(tmp_path):
    """The CSV and the image folder come from different tools."""
    assignment = assign_geotags([_source(tmp_path, "img_0001.jpg")],
                                _dicts(tmp_path, "IMG_0001.JPG"))

    assert len(assignment.matches) == 1


def test_an_exact_match_is_not_lost_to_a_case_folded_one(tmp_path):
    images = _dicts(tmp_path, "a.jpg", "A.JPG")
    assignment = assign_geotags([_source(tmp_path, "A.JPG")], images)

    (key,) = assignment.matches
    assert key.endswith("A.JPG")


def test_nothing_matching_reports_both_sides(tmp_path):
    """This is what the operator sees when the CSV is from another flight."""
    assignment = assign_geotags([_source(tmp_path, "X.JPG")], _dicts(tmp_path, "A.JPG", "B.JPG"))

    assert assignment.matches == {}
    assert assignment.unmatched_csv[str(tmp_path / "geotags.csv")] == ["X.JPG"]
    assert assignment.unmatched_images == ["A.JPG", "B.JPG"]


def test_two_flights_reusing_file_names_each_get_their_own_csv(tmp_path):
    """Every Wingtra flight restarts at DSC00001.JPG. Matched by name alone,
    the first CSV's rows landed on the second flight's photos too."""
    one, two = tmp_path / "flight1", tmp_path / "flight2"
    rows_one = _parsed("DSC00001.JPG")
    rows_one["DSC00001.JPG"].kappa = 10.0
    rows_two = _parsed("DSC00001.JPG")
    rows_two["DSC00001.JPG"].kappa = 200.0
    sources = [GeotagSource(str(one / "g.csv"), rows_one), GeotagSource(str(two / "g.csv"), rows_two)]
    images = _dicts(one, "DSC00001.JPG") + _dicts(two, "DSC00001.JPG")

    assignment = assign_geotags(sources, images)
    apply_assignment(images, assignment)

    assert images[0]['bearing'] == pytest.approx(kappa_to_bearing(10.0))
    assert images[1]['bearing'] == pytest.approx(kappa_to_bearing(200.0))
    assert assignment.ambiguous == []


def test_a_row_two_folders_claim_equally_is_ambiguous(tmp_path):
    """A CSV one level above two flights' photos cannot say which
    DSC00001.JPG it means; guessing puts a footprint on the wrong flight."""
    images = _dicts(tmp_path / "flight1", "DSC00001.JPG") + _dicts(tmp_path / "flight2", "DSC00001.JPG")

    assignment = assign_geotags([_source(tmp_path, "DSC00001.JPG")], images)

    assert assignment.matches == {}
    assert assignment.ambiguous == ["DSC00001.JPG"]


def test_the_image_beside_the_csv_wins_over_one_elsewhere(tmp_path):
    images = _dicts(tmp_path / "elsewhere", "A.JPG") + _dicts(tmp_path / "here", "A.JPG")

    assignment = assign_geotags([_source(tmp_path / "here", "A.JPG")], images)

    (key,) = assignment.matches
    assert os.path.join("here", "A.JPG") in key


def test_two_dicts_for_one_file_both_get_the_geotag(tmp_path):
    """The results and the flight's source list hold separate dicts for an
    image with an AOI."""
    result = {'path': str(tmp_path / "A.JPG"), 'name': "A.JPG"}
    source = {'path': str(tmp_path / "A.JPG"), 'name': "A.JPG"}

    assignment = assign_geotags([_source(tmp_path, "A.JPG")], [result, source])
    apply_assignment([result, source], assignment)

    assert has_geotag(result) and has_geotag(source)


def test_the_load_report_separates_results_from_other_frames(tmp_path):
    results = _dicts(tmp_path, "A.JPG", "B.JPG")
    others = _dicts(tmp_path, "C.JPG")
    source = _source(tmp_path, "A.JPG", "C.JPG", "Z.JPG")
    assignment = assign_geotags([source], results + others)

    report = build_load_report(assignment, [source], results, ["Row 9: bad"], ["/old.csv"])

    assert report.matched_results == 1
    assert report.matched_source_only == 1
    assert report.unmatched_results == 1
    assert report.unmatched_csv == 1
    assert report.errors == ["Row 9: bad"]
    assert report.replaced_files == ["/old.csv"]
    assert report.has_problems


# ---------------------------------------------------------------------------
# compute_agl
# ---------------------------------------------------------------------------

class _Terrain:
    """Terrain service stub returning one fixed answer."""

    def __init__(self, elevation_m=100.0, geoid_undulation_m=None,
                 source='terrain'):
        self._result = SimpleNamespace(
            elevation_m=elevation_m,
            geoid_undulation_m=geoid_undulation_m,
            source=source,
        )
        self.queries = []

    def get_elevation(self, lat, lon):
        self.queries.append((lat, lon))
        return self._result


class _CacheOnlyTerrain:
    """Answers from a cache of points; records each read's offline flag."""

    def __init__(self, cached):
        self.cached = set(cached)
        self.reads = []

    def get_elevation(self, lat, lon, offline_only=False):
        self.reads.append(offline_only)
        if (lat, lon) in self.cached or not offline_only:
            return SimpleNamespace(elevation_m=100.0, geoid_undulation_m=-26.0, source='terrain')
        return SimpleNamespace(elevation_m=None, geoid_undulation_m=None, source='flat')


def test_cache_only_agl_reads_nothing_from_the_network():
    """The UI thread's half of the recompute, after a worker's download."""
    data = _parsed("A.JPG", "B.JPG")
    data["A.JPG"].altitude_asl = 350.0
    terrain = _CacheOnlyTerrain(cached={(data["A.JPG"].latitude, data["A.JPG"].longitude)})
    data["B.JPG"].latitude += 0.5            # somewhere the worker could not fetch

    computed = compute_agl(data, terrain_service=terrain, offline_only=True)

    assert terrain.reads == [True, True]
    assert computed == 1
    # The geoid still comes off, on the thread that owns it.
    assert data["A.JPG"].altitude_agl == pytest.approx(350.0 + 26.0 - 100.0)
    assert data["B.JPG"].altitude_agl is None


def test_the_points_a_worker_downloads_are_the_points_compute_reads():
    data = _parsed("A.JPG", "B.JPG")
    terrain = _Terrain(elevation_m=100.0)

    compute_agl(data, terrain_service=terrain)

    assert terrain_points(data) == terrain.queries


def test_agl_is_the_difference_from_the_terrain():
    data = _parsed("A.JPG")
    data["A.JPG"].altitude_asl = 350.0

    computed = compute_agl(data, terrain_service=_Terrain(elevation_m=100.0, geoid_undulation_m=0.0))

    assert computed == 1
    assert data["A.JPG"].altitude_agl == pytest.approx(250.0)


def test_the_geoid_undulation_comes_off_first():
    """The number-wrong case. The CSV altitude is ellipsoidal and the DEM is
    orthometric; skipping this is wrong by the local geoid undulation - here
    it would understate AGL by 26 m, and where the geoid lies above the
    ellipsoid (most of Europe) it overstates it."""
    data = _parsed("A.JPG")
    data["A.JPG"].altitude_asl = 350.0

    compute_agl(data, terrain_service=_Terrain(elevation_m=100.0,
                                               geoid_undulation_m=-26.0))

    # 350 - (-26) - 100 = 276, not 250.
    assert data["A.JPG"].altitude_agl == pytest.approx(276.0)


def test_no_geoid_means_no_agl_rather_than_a_wrong_one():
    """Offline without a geoid grid, the old code silently differenced the
    ellipsoidal altitude against the DEM - tens of metres wrong."""
    data = _parsed("A.JPG")

    assert compute_agl(data, terrain_service=_Terrain(geoid_undulation_m=None)) == 0
    assert data["A.JPG"].altitude_agl is None
    assert data["A.JPG"].agl_issue == AGL_NO_GEOID


@pytest.mark.parametrize('altitude', [95.0, 101.0, 3000.0])
def test_an_implausible_agl_is_rejected_not_clamped(altitude):
    """The 1 m floor turned a datum mix-up into a plausible-looking 1 m AGL."""
    data = _parsed("A.JPG")
    data["A.JPG"].altitude_asl = altitude

    compute_agl(data, terrain_service=_Terrain(elevation_m=100.0, geoid_undulation_m=0.0))

    assert data["A.JPG"].altitude_agl is None
    assert data["A.JPG"].agl_issue == AGL_IMPLAUSIBLE
    assert data["A.JPG"].rejected_agl == pytest.approx(altitude - 100.0)


def test_no_dem_coverage_leaves_the_altitude_unset():
    """Reporting zero AGL for an image the DEM cannot answer for would feed
    a zero into GSD; absent is the honest answer."""
    data = _parsed("A.JPG")

    computed = compute_agl(data, terrain_service=_Terrain(source='fallback'))

    assert computed == 0
    assert data["A.JPG"].altitude_agl is None
    assert data["A.JPG"].agl_issue == AGL_NO_TERRAIN


def test_no_terrain_service_at_all_is_not_an_error(monkeypatch):
    """No DEM cache and no network: the load still succeeds, without AGL.

    ``terrain_service=None`` means "the viewer's shared one", so that is
    what has to report unavailability - patching it here also keeps the
    test off the network (CLAUDE.md 3.3).
    """
    import core.services.image.WingtraDataService as module
    monkeypatch.setattr(module, 'get_terrain_service', lambda logger=None: None)
    data = _parsed("A.JPG")

    assert compute_agl(data) == 0
    assert data["A.JPG"].altitude_agl is None
    assert data["A.JPG"].agl_issue == AGL_NO_TERRAIN


def test_terrain_turned_off_makes_no_lookups():
    terrain = _Terrain()
    data = _parsed("A.JPG")

    assert compute_agl(data, terrain_service=terrain, use_terrain=False) == 0
    assert terrain.queries == []
    assert data["A.JPG"].agl_issue == AGL_TERRAIN_DISABLED


def test_recomputing_clears_a_stale_agl():
    data = _parsed("A.JPG")
    data["A.JPG"].altitude_asl = 350.0
    compute_agl(data, terrain_service=_Terrain(elevation_m=100.0, geoid_undulation_m=0.0))

    compute_agl(data, terrain_service=_Terrain(source='fallback'))

    assert data["A.JPG"].altitude_agl is None


def test_progress_is_reported_and_cancel_stops_the_lookups():
    data = _parsed("A.JPG", "B.JPG", "C.JPG")
    terrain = _Terrain(geoid_undulation_m=0.0)
    seen = []

    computed = compute_agl(data, terrain_service=terrain,
                           progress=lambda done, total: seen.append((done, total)),
                           cancelled=lambda: len(seen) >= 1)

    assert computed == 1
    assert seen == [(1, 3)]
    assert [d.agl_issue for d in data.values()] == [None, AGL_CANCELLED, AGL_CANCELLED]


def test_a_failing_lookup_costs_one_image():
    class _Flaky(_Terrain):
        def get_elevation(self, lat, lon):
            self.queries.append((lat, lon))
            if len(self.queries) == 1:
                raise RuntimeError("tile server down")
            return self._result

    data = _parsed("A.JPG", "B.JPG")

    assert compute_agl(data, terrain_service=_Flaky(geoid_undulation_m=0.0)) == 1
    assert data["A.JPG"].agl_issue == AGL_NO_TERRAIN


def test_the_agl_summary_counts_reasons_and_range():
    rows = list(_parsed("A.JPG", "B.JPG", "C.JPG").values())
    rows[0].altitude_agl = 80.0
    rows[1].altitude_agl = 120.0
    rows[2].agl_issue = AGL_NO_GEOID

    summary = summarize_agl(rows)

    assert (summary.computed, summary.min_m, summary.max_m) == (2, 80.0, 120.0)
    assert summary.issues == {AGL_NO_GEOID: 1}
    assert summary.missing == 1


class TestTheViewersTerrainServiceIsUsed:
    """Without an injected service, Wingtra AGL comes from the viewer's
    shared terrain service, so it follows the operator's DEM source.

    It used to come from a private instance built on first use, which kept
    answering from that source after Preferences changed it: Wingtra AGL
    then disagreed with every other altitude in the viewer.
    """

    @pytest.fixture
    def shared(self, monkeypatch):
        """The real AOIService singleton over fake settings and a fake
        TerrainService whose Nth instance reports 100 * (N + 1) m."""
        from unittest.mock import MagicMock
        import core.services.image.AOIService as aoi_module

        settings = {'TerrainProviderId': 'terrarium',
                    'Terrain3DEPManifestPath': '', 'Terrain3DEPTilesDir': ''}
        fake_settings = MagicMock()
        fake_settings.get_setting.side_effect = (
            lambda key, default=None: settings.get(key, default))
        fake_settings.get_bool_setting.side_effect = lambda key, default=False: default
        monkeypatch.setattr('core.services.SettingsService.SettingsService',
                            lambda: fake_settings)
        built = []

        def build():
            # With a geoid: without one there is no AGL to compare.
            service = _Terrain(elevation_m=100.0 * (len(built) + 1), geoid_undulation_m=0.0)
            built.append(service)
            return service

        monkeypatch.setattr('core.services.terrain.TerrainService', build)
        monkeypatch.setattr(aoi_module, '_terrain_service', None)
        monkeypatch.setattr(aoi_module, '_terrain_service_built_for', None)
        return settings, built

    def test_it_is_the_shared_instance(self, shared):
        import core.services.image.AOIService as aoi_module
        from core.services.image.WingtraDataService import get_terrain_service

        assert get_terrain_service() is aoi_module._get_terrain_service()

    def test_a_change_of_elevation_source_reaches_wingtra_agl(self, shared):
        settings, built = shared
        data = _parsed("A.JPG")
        data["A.JPG"].altitude_asl = 350.0

        compute_agl(data)
        assert data["A.JPG"].altitude_agl == pytest.approx(250.0)

        settings['TerrainProviderId'] = 'usgs_3dep_local'
        compute_agl(data)

        assert len(built) == 2
        assert data["A.JPG"].altitude_agl == pytest.approx(150.0)
        assert built[1].queries == [(30.0, -97.0)]

    def test_no_shared_service_is_reported_once_per_load(self, monkeypatch):
        from unittest.mock import MagicMock
        import core.services.image.AOIService as aoi_module
        monkeypatch.setattr(aoi_module, '_get_terrain_service', lambda: None)
        logger = MagicMock()
        data = _parsed("A.JPG", "B.JPG")

        assert compute_agl(data, logger=logger) == 0
        assert logger.warning.call_count == 1

    def test_a_failing_shared_service_is_not_an_error(self, monkeypatch):
        from unittest.mock import MagicMock
        import core.services.image.AOIService as aoi_module

        def broken():
            raise RuntimeError("DEM cache unreadable")

        monkeypatch.setattr(aoi_module, '_get_terrain_service', broken)
        logger = MagicMock()

        assert compute_agl(_parsed("A.JPG"), logger=logger) == 0
        assert "DEM cache unreadable" in logger.warning.call_args.args[0]


def test_every_image_is_queried_once():
    data = _parsed("A.JPG", "B.JPG", "C.JPG")
    terrain = _Terrain(geoid_undulation_m=0.0)

    assert compute_agl(data, terrain_service=terrain) == 3
    assert len(terrain.queries) == 3


# ---------------------------------------------------------------------------
# kappa_to_bearing
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('kappa, bearing', [
    (0.0, 0.0),
    (90.0, 270.0),      # the sign case: CCW photogrammetric -> CW geographic
    (180.0, 180.0),     # agrees either way, which is why the error hides
    (270.0, 90.0),
    (-45.0, 45.0),
    (405.0, 315.0),     # wraps
])
def test_kappa_becomes_a_geographic_bearing(kappa, bearing):
    assert kappa_to_bearing(kappa) == pytest.approx(bearing)


def test_a_bearing_is_always_in_range():
    for kappa in (-720.0, -1.0, 359.9, 1080.0):
        assert 0.0 <= kappa_to_bearing(kappa) < 360.0


# ---------------------------------------------------------------------------
# opk_to_camera_pose: the full orientation, not just kappa
# ---------------------------------------------------------------------------

def test_a_level_camera_pose_is_kappa_alone():
    yaw, pitch, roll = opk_to_camera_pose(0.0, 0.0, 30.0)

    assert yaw == pytest.approx(kappa_to_bearing(30.0))
    assert pitch == pytest.approx(-90.0)
    assert roll == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize('omega, phi, kappa', [
    (3.0, -2.0, 45.0), (-8.0, 5.0, 170.0), (12.0, 9.0, -100.0), (0.5, 1.2, 90.0),
])
def test_the_pose_reproduces_the_csv_rotation_exactly(omega, phi, kappa):
    """The pose is only right if ADIAT's camera model, fed it, rebuilds the
    rotation the CSV describes - every ray, not just the optical axis."""
    yaw, pitch, roll = opk_to_camera_pose(omega, phi, kappa)

    rebuilt = build_camera_to_ned(pitch, yaw, roll)

    assert np.allclose(rebuilt, opk_camera_to_ned(omega, phi, kappa), atol=1e-12)


def test_omega_tilts_the_view_north_and_phi_rolls_it():
    """Pix4D: omega rotates about East, phi about North. With kappa 0 the
    image top points north, so omega is a forward tilt and phi a roll."""
    assert opk_to_camera_pose(5.0, 0.0, 0.0) == pytest.approx((0.0, -85.0, 0.0), abs=1e-9)
    assert opk_to_camera_pose(0.0, 5.0, 0.0) == pytest.approx((0.0, -90.0, 5.0), abs=1e-9)


# ---------------------------------------------------------------------------
# misc
# ---------------------------------------------------------------------------

def test_error_summaries_are_capped():
    """A malformed export produces one error per row; the operator needs the
    shape of it, not two thousand lines."""
    text = summarize_errors([f"Row {i}: bad" for i in range(25)], limit=10)

    assert text.count("\n") == 10
    assert "and 15 more errors" in text


def test_short_error_lists_are_not_annotated():
    assert summarize_errors(["one", "two"]) == "one\ntwo"


def test_the_feet_conversion_is_the_shared_constant():
    assert METERS_TO_FEET == pytest.approx(3.28084)


# ---------------------------------------------------------------------------
# finding a geotags CSV for the operator
# ---------------------------------------------------------------------------

def _images(folder, *names):
    """Result-image paths in *folder*; the files need not exist for the search."""
    return [str(folder / name) for name in names]


def test_only_the_image_column_of_a_wingtra_csv_is_read(tmp_path):
    path = _write(tmp_path, _row("A.JPG"), _row("B.JPG"))

    assert read_csv_image_names(path) == ["A.JPG", "B.JPG"]


def test_a_csv_missing_a_wingtra_column_is_not_a_geotags_file(tmp_path):
    """A bearing-track CSV has a position but no orientation triple."""
    path = _write(tmp_path, "2026-10-12T10:00:00Z,43.7,-110.7,2190",
                  header="timestamp,latitude,longitude,altitude")

    assert read_csv_image_names(path) is None


def test_an_unreadable_csv_is_not_a_geotags_file(tmp_path):
    path = tmp_path / "binary.csv"
    path.write_bytes(b"\xff\xfe\x00\x81garbage")

    assert read_csv_image_names(str(path)) is None


def test_the_search_covers_each_image_folder_and_its_parent(tmp_path):
    flight_a = tmp_path / "mission" / "flight_a"
    flight_b = tmp_path / "mission" / "flight_b"
    paths = _images(flight_a, "1.JPG", "2.JPG") + _images(flight_b, "3.JPG")

    folders = candidate_folders(paths)

    assert folders == [str(flight_a), str(tmp_path / "mission"), str(flight_b)]


def test_a_geotags_csv_beside_the_images_is_found(tmp_path):
    csv_path = _write(tmp_path, _row("A.JPG"), _row("B.JPG"), _row("C.JPG"),
                      name="Flight 1 geotags.csv")

    found = find_wingtra_csvs(_images(tmp_path, "A.JPG", "B.JPG"), ["A.JPG", "B.JPG"])

    assert len(found) == 1
    assert found[0].path == csv_path
    assert found[0].row_count == 3
    assert found[0].matched_count == 2


def test_a_geotags_csv_one_folder_up_is_found(tmp_path):
    """Operators move the photos into a subfolder; the CSV stays behind."""
    images = tmp_path / "images"
    images.mkdir()
    csv_path = _write(tmp_path, _row("A.JPG"))

    found = find_wingtra_csvs(_images(images, "A.JPG"), ["A.JPG"])

    assert [c.path for c in found] == [csv_path]


def test_names_match_case_insensitively(tmp_path):
    _write(tmp_path, _row("img_0001.jpg"))

    found = find_wingtra_csvs(_images(tmp_path, "IMG_0001.JPG"), ["IMG_0001.JPG"])

    assert len(found) == 1


def test_csvs_that_are_not_geotags_for_these_results_are_not_offered(tmp_path):
    """An unrelated CSV, and a Wingtra CSV from another flight, are both
    left alone - offering them would put the wrong footprints on the map."""
    _write(tmp_path, "1,2,3", header="a,b,c", name="notes.csv")
    _write(tmp_path, _row("OTHER_FLIGHT.JPG"), name="other.csv")

    assert find_wingtra_csvs(_images(tmp_path, "A.JPG"), ["A.JPG"]) == []


def test_the_csv_naming_the_most_results_comes_first(tmp_path):
    _write(tmp_path, _row("A.JPG"), name="partial.csv")
    best = _write(tmp_path, _row("A.JPG"), _row("B.JPG"), name="full.csv")

    found = find_wingtra_csvs(_images(tmp_path, "A.JPG", "B.JPG"), ["A.JPG", "B.JPG"])

    assert [c.path for c in found][0] == best
    assert [c.matched_count for c in found] == [2, 1]


def test_a_missing_folder_is_skipped(tmp_path):
    assert find_wingtra_csvs(_images(tmp_path / "gone", "A.JPG"), ["A.JPG"]) == []


def test_each_flights_csv_is_found_and_planned_together(tmp_path):
    """Two flights' CSVs cover different images: both load."""
    one, two = tmp_path / "flight1", tmp_path / "flight2"
    one.mkdir()
    two.mkdir()
    _write(one, _row("DSC00001.JPG"), name="g1.csv")
    _write(two, _row("DSC00001.JPG"), _row("DSC00002.JPG"), name="g2.csv")

    found = find_wingtra_csvs(_images(one, "DSC00001.JPG") + _images(two, "DSC00001.JPG", "DSC00002.JPG"))
    selected, alternatives = plan_geotag_csvs(found)

    assert sorted(c.matched_count for c in selected) == [1, 2]
    assert alternatives == []


def test_competing_csvs_for_the_same_images_are_alternatives():
    a = WingtraCsvCandidate('/f/full.csv', 3, 3, frozenset({'1', '2', '3'}))
    b = WingtraCsvCandidate('/f/copy.csv', 2, 2, frozenset({'1', '2'}))
    c = WingtraCsvCandidate('/g/other.csv', 1, 1, frozenset({'9'}))

    selected, alternatives = plan_geotag_csvs([b, c, a])

    assert selected == [a, c]
    assert alternatives == [b]


# ---------------------------------------------------------------------------
# the imagery gate: only offer geotags to imagery that needs them
# ---------------------------------------------------------------------------

def test_a_wingtra_payload_needs_geotags(tmp_path):
    assert image_needs_geotags(_jpeg_with_make(tmp_path, b'WINGTRA\x00'))


def test_an_image_without_heading_or_height_needs_geotags(tmp_path):
    assert image_needs_geotags(_jpeg_with_make(tmp_path, b'SONY', b'ILCE-7RM4'))


def test_an_image_with_its_own_heading_and_height_does_not(tmp_path, monkeypatch):
    """A DJI frame carries both. A CSV beside it sharing file names must not
    be offered as a replacement - that was how a yaw/pitch/roll CSV got
    applied to DJI imagery and mirrored its headings."""
    from core.services.image.ImageService import ImageService
    monkeypatch.setattr(ImageService, 'get_camera_yaw', lambda self: 123.0)
    monkeypatch.setattr(ImageService, 'get_relative_altitude', lambda self, unit='m': 80.0)

    path = _jpeg_with_make(tmp_path, b'DJI', b'M3T')

    assert not image_needs_geotags(path)
    assert not imagery_needs_geotags([path])


def test_missing_images_are_not_gated_in(tmp_path):
    assert not imagery_needs_geotags([str(tmp_path / "gone.jpg")])


def _jpeg_with_make(tmp_path, make, model=b'RGB61'):
    path = str(tmp_path / "frame.jpg")
    ok, encoded = cv2.imencode('.jpg', np.zeros((8, 8, 3), dtype=np.uint8))
    assert ok
    with open(path, 'wb') as handle:
        handle.write(encoded.tobytes())
    piexif.insert(piexif.dump({'0th': {piexif.ImageIFD.Make: make,
                                       piexif.ImageIFD.Model: model}}), path)
    return path


def test_a_wingtra_payload_is_recognised_by_its_make(tmp_path):
    """The RGB61 pads its Make with NULs; that must not hide it."""
    assert is_wingtra_image(_jpeg_with_make(tmp_path, b'WINGTRA\x00\x00\x00'))


def test_other_makes_are_not_wingtra(tmp_path):
    assert not is_wingtra_image(_jpeg_with_make(tmp_path, b'DJI', b'M3T'))


def test_an_unreadable_image_is_not_wingtra(tmp_path):
    path = tmp_path / "broken.jpg"
    path.write_bytes(b"not a jpeg")

    assert not is_wingtra_image(str(path))
    assert not is_wingtra_image(os.path.join(str(tmp_path), "missing.jpg"))


# ---------------------------------------------------------------------------
# the altitude every surface sizes a Wingtra image with
# ---------------------------------------------------------------------------

def test_the_operator_override_wins():
    assert resolve_altitude_ft({'wingtra_agl_ft': 318.0}, 250.0) == 250.0


def test_a_wingtra_agl_stands_in_without_an_override():
    assert resolve_altitude_ft({'wingtra_agl_ft': 318.0}, None) == 318.0


@pytest.mark.parametrize('image', [None, {}, {'wingtra_agl_ft': None}, {'wingtra_agl_ft': 0.0}])
def test_without_either_the_image_metadata_decides(image):
    """None, not zero: a zero would feed straight into GSD."""
    assert resolve_altitude_ft(image, None) is None
    assert wingtra_agl_ft(image) is None


def test_a_non_positive_override_is_no_override():
    """The altitude dialog stores -1 when the operator declines it."""
    assert resolve_altitude_ft({'wingtra_agl_ft': 318.0}, -1) == 318.0


# ---------------------------------------------------------------------------
# applying and removing geotags
# ---------------------------------------------------------------------------

def test_a_geotag_sets_pose_and_agl_in_feet():
    data = _parsed("A.JPG")["A.JPG"]
    data.omega, data.phi, data.kappa = 2.0, -3.0, 90.0
    data.altitude_agl = 100.0
    image = {}

    apply_geotag(image, data)

    yaw, pitch, roll = opk_to_camera_pose(2.0, -3.0, 90.0)
    assert image['bearing'] == pytest.approx(yaw)
    assert image[GEOTAG_PITCH_KEY] == pytest.approx(pitch)
    assert image[GEOTAG_ROLL_KEY] == pytest.approx(roll)
    assert image['bearing_quality'] == 'measured'
    assert image['wingtra_agl_ft'] == pytest.approx(100.0 * METERS_TO_FEET)


def test_a_geotag_without_agl_sets_only_the_pose():
    image = {}
    apply_geotag(image, _parsed("A.JPG")["A.JPG"])
    assert 'bearing' in image
    assert 'wingtra_agl_ft' not in image


def test_reapplying_without_an_agl_clears_the_old_one():
    """A reload that cannot reach the DEM must not leave the previous load's
    AGL sizing the image."""
    data = _parsed("A.JPG")["A.JPG"]
    data.altitude_agl = 100.0
    image = {}
    apply_geotag(image, data)

    data.altitude_agl = None
    apply_geotag(image, data)

    assert 'wingtra_agl_ft' not in image


def test_removing_a_geotag_restores_the_results_own_values():
    image = {'bearing': 12.0, 'bearing_quality': 'gap', 'name': 'A.JPG'}
    data = _parsed("A.JPG")["A.JPG"]
    data.altitude_agl = 100.0
    apply_geotag(image, data)
    apply_geotag(image, data)          # twice: the originals are saved once

    assert clear_geotag(image)
    assert image == {'bearing': 12.0, 'bearing_quality': 'gap', 'name': 'A.JPG'}
    assert not clear_geotag(image)


def test_removing_a_geotag_from_an_image_that_had_no_bearing():
    image = {}
    apply_geotag(image, _parsed("A.JPG")["A.JPG"])

    clear_geotag(image)

    assert image == {}


def test_applying_an_assignment_clears_images_it_no_longer_covers(tmp_path):
    images = _dicts(tmp_path, "A.JPG", "B.JPG")
    apply_assignment(images, assign_geotags([_source(tmp_path, "A.JPG", "B.JPG")], images))

    apply_assignment(images, assign_geotags([_source(tmp_path, "A.JPG")], images))

    assert has_geotag(images[0])
    assert not has_geotag(images[1]) and 'bearing' not in images[1]


# ---------------------------------------------------------------------------
# links: old single-path and new multi-path forms
# ---------------------------------------------------------------------------

def test_link_paths_read_both_forms():
    assert link_csv_paths({'csv_path': '/a.csv', 'status': 'loaded'}) == ['/a.csv']
    assert link_csv_paths({'csv_path': '/a.csv', 'csv_paths': ['/a.csv', '/b.csv']}) == ['/a.csv', '/b.csv']
    assert link_csv_paths(None) == []


def test_merged_links_prefer_any_copy_that_loaded():
    merged = merge_geotag_links([
        {'status': GEOTAGS_DECLINED, 'csv_path': ''},
        None,
        {'status': GEOTAGS_LOADED, 'csv_path': '/a.csv'},
        {'status': GEOTAGS_LOADED, 'csv_paths': ['/a.csv', '/b.csv']},
    ])

    assert merged['status'] == GEOTAGS_LOADED
    assert merged['csv_paths'] == ['/a.csv', '/b.csv']


def test_a_decline_stands_only_when_no_copy_loaded():
    assert merge_geotag_links([None, {'status': GEOTAGS_DECLINED}])['status'] == GEOTAGS_DECLINED
    assert merge_geotag_links([None, None]) is None


# ---------------------------------------------------------------------------
# applying geotags without a viewer (combined exports)
# ---------------------------------------------------------------------------

@pytest.fixture
def gated_in(monkeypatch):
    """The test images do not exist on disk; treat them as needing geotags."""
    import core.services.image.WingtraDataService as module
    monkeypatch.setattr(module, 'imagery_needs_geotags', lambda paths, sample=3: True)


def _images_dicts(folder, *names):
    return [{'path': str(folder / name)} for name in names]


def test_a_declined_link_stands(tmp_path, gated_in):
    _write(tmp_path, _row("A.JPG"))
    link = {'csv_path': '', 'status': GEOTAGS_DECLINED}

    assert resolve_geotags_csvs(link, _images_dicts(tmp_path, "A.JPG")) == []


def test_a_loaded_link_wins_over_the_search(tmp_path, gated_in):
    linked = _write(tmp_path, _row("A.JPG"), name="chosen.csv")
    _write(tmp_path, _row("A.JPG"), _row("B.JPG"), name="more_matches.csv")
    link = {'csv_path': linked, 'status': GEOTAGS_LOADED}

    assert resolve_geotags_csvs(link, _images_dicts(tmp_path, "A.JPG", "B.JPG")) == [linked]


def test_every_linked_csv_that_is_still_there_is_used(tmp_path, gated_in):
    first = _write(tmp_path, _row("A.JPG"), name="one.csv")
    second = _write(tmp_path, _row("B.JPG"), name="two.csv")
    link = {'status': GEOTAGS_LOADED, 'csv_paths': [first, str(tmp_path / "gone.csv"), second]}

    assert resolve_geotags_csvs(link, _images_dicts(tmp_path, "A.JPG")) == [first, second]


def test_a_moved_linked_csv_falls_back_to_the_search(tmp_path, gated_in):
    found = _write(tmp_path, _row("A.JPG"))
    link = {'csv_path': str(tmp_path / "moved.csv"), 'status': GEOTAGS_LOADED}

    assert resolve_geotags_csvs(link, _images_dicts(tmp_path, "A.JPG")) == [found]


@pytest.mark.parametrize('link', [None, {'csv_path': '', 'status': ''}])
def test_unlinked_results_use_the_best_csv_beside_them(tmp_path, gated_in, link):
    """Results never opened in a viewer have no link (every XML written before
    the link existed, too); the CSV the viewer would offer first is used."""
    _write(tmp_path, _row("A.JPG"), name="partial.csv")
    best = _write(tmp_path, _row("A.JPG"), _row("B.JPG"), name="full.csv")

    assert resolve_geotags_csvs(link, _images_dicts(tmp_path, "A.JPG", "B.JPG")) == [best]


def test_unlinked_imagery_with_its_own_pose_is_not_searched(tmp_path, monkeypatch):
    import core.services.image.WingtraDataService as module
    monkeypatch.setattr(module, 'imagery_needs_geotags', lambda paths, sample=3: False)
    _write(tmp_path, _row("A.JPG"))

    assert resolve_geotags_csvs(None, _images_dicts(tmp_path, "A.JPG")) == []


def test_attach_writes_pose_and_agl_into_matching_images(tmp_path, gated_in):
    csv_path = _write(tmp_path, _row("A.JPG", alt=350.0, omega=0, phi=0, kappa=90.0))
    # Display names may carry a run prefix; matching uses the file name
    images = [{'path': str(tmp_path / "A.JPG"), 'name': "[2] A.JPG"},
              {'path': str(tmp_path / "Z.JPG"), 'name': "[2] Z.JPG"}]

    applied = attach_geotags(images, None, terrain_service=_Terrain(elevation_m=100.0, geoid_undulation_m=0.0))

    assert applied == [csv_path]
    assert images[0]['bearing'] == pytest.approx(270.0)
    assert images[0]['wingtra_agl_ft'] == pytest.approx(250.0 * METERS_TO_FEET)
    assert 'bearing' not in images[1]


def test_attach_takes_the_geoid_off_with_the_bundled_grid(tmp_path, gated_in):
    """The CSV altitude is ellipsoidal. Off the UI thread the undulation is
    read from the grid directly - PROJ's own lookup is not safe there - and
    it is the value PROJ gives."""
    from core.services.terrain import GeoidGrid
    from core.services.terrain.GeoidService import GeoidService

    _write(tmp_path, _row("A.JPG", alt=350.0))
    images = [{'path': str(tmp_path / "A.JPG")}]
    undulation = GeoidGrid.get_undulation(30.2672, -97.7431)

    attach_geotags(images, None, terrain_service=_Terrain(elevation_m=100.0))

    assert undulation == pytest.approx(-26.6, abs=0.5)
    assert undulation == pytest.approx(
        GeoidService().get_undulation(30.2672, -97.7431, offline_only=True), abs=1e-6)
    assert images[0]['wingtra_agl_ft'] == pytest.approx((350.0 - undulation - 100.0) * METERS_TO_FEET)


def test_attach_without_a_csv_changes_nothing(tmp_path, gated_in):
    images = [{'path': str(tmp_path / "A.JPG")}]
    terrain = _Terrain()

    assert attach_geotags(images, None, terrain_service=terrain) == []
    assert images == [{'path': str(tmp_path / "A.JPG")}]
    assert terrain.queries == []


def test_attach_skips_a_csv_with_no_usable_rows(tmp_path, gated_in):
    bad = _write(tmp_path, "A.JPG,not-a-number,-97,350,0,0,45,0.02,0.03")
    images = [{'path': str(tmp_path / "A.JPG")}]

    assert attach_geotags(images, {'csv_path': bad, 'status': GEOTAGS_LOADED},
                          terrain_service=_Terrain()) == []
    assert 'bearing' not in images[0]


def test_attach_keeps_the_good_rows_of_a_damaged_csv(tmp_path, gated_in):
    """Nobody is there to fix the file, so one bad row costs only its image."""
    csv_path = _write(tmp_path, _row("A.JPG"), "B.JPG,not-a-number,-97,350,0,0,45,0.02,0.03")
    images = [{'path': str(tmp_path / "A.JPG")}, {'path': str(tmp_path / "B.JPG")}]

    assert attach_geotags(images, {'csv_path': csv_path, 'status': GEOTAGS_LOADED},
                          terrain_service=_Terrain()) == [csv_path]
    assert 'bearing' in images[0]
    assert 'bearing' not in images[1]


def test_attach_keeps_headings_when_the_terrain_fails(tmp_path, gated_in, monkeypatch):
    """A terrain service that cannot even be built used to raise out of
    attach_geotags and cost the run its headings too."""
    import core.services.image.WingtraDataService as module

    def broken(**kwargs):
        raise RuntimeError("no DEM cache")

    monkeypatch.setattr(module, 'TerrainService', broken)
    _write(tmp_path, _row("A.JPG"))
    images = [{'path': str(tmp_path / "A.JPG")}]

    assert attach_geotags(images, None)
    assert 'bearing' in images[0]
    assert 'wingtra_agl_ft' not in images[0]


def test_attach_honours_the_terrain_preference(tmp_path, gated_in):
    _write(tmp_path, _row("A.JPG"))
    images = [{'path': str(tmp_path / "A.JPG")}]
    terrain = _Terrain(geoid_undulation_m=0.0)

    attach_geotags(images, None, terrain_service=terrain, use_terrain=False)

    assert terrain.queries == []
    assert 'bearing' in images[0]


def test_attach_builds_its_own_terrain_service_without_proj_s_geoid(tmp_path, gated_in, monkeypatch):
    """Built on the calling thread, not shared, and without PROJ's geoid: a
    collation runs this on a worker, beside the UI thread's own PROJ use."""
    import core.services.image.WingtraDataService as module
    built = []

    def fake_terrain(**kwargs):
        built.append(kwargs)
        return _Terrain(elevation_m=100.0, geoid_undulation_m=0.0)

    monkeypatch.setattr(module, 'TerrainService', fake_terrain)
    monkeypatch.setattr(module, 'SettingsService', lambda: 'settings')
    shared = []
    monkeypatch.setattr(module, 'get_terrain_service', lambda logger=None: shared.append(True))
    _write(tmp_path, _row("A.JPG"))

    attach_geotags([{'path': str(tmp_path / "A.JPG")}], None)
    attach_geotags([{'path': str(tmp_path / "A.JPG")}], None)

    # One per call, never the viewer's: this may not be the UI thread.
    assert built == [{'enable_geoid': False, 'settings_service': 'settings'}] * 2
    assert shared == []


def test_compute_agl_prefers_the_terrain_services_own_geoid():
    data = _parsed("A")

    compute_agl(data, terrain_service=_Terrain(elevation_m=100.0, geoid_undulation_m=-25.0),
                geoid=lambda lat, lon: -30.0)

    assert data["A"].altitude_agl == pytest.approx(data["A"].altitude_asl + 25.0 - 100.0)


def test_compute_agl_falls_back_to_the_given_geoid():
    data = _parsed("A")
    asked = []

    compute_agl(data, terrain_service=_Terrain(elevation_m=100.0),
                geoid=lambda lat, lon: asked.append((lat, lon)) or -30.0)

    assert asked == [(data["A"].latitude, data["A"].longitude)]
    assert data["A"].altitude_agl == pytest.approx(data["A"].altitude_asl + 30.0 - 100.0)
