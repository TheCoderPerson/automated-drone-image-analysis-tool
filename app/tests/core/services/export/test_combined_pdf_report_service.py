"""Unit tests for CombinedPdfReportService and RunReportContext."""

import os
from unittest.mock import patch

import pytest

from core.services.export.CombinedPdfReportService import (
    CombinedPdfReportService,
    RunReportContext,
)


def _write_run(tmp_path, name, images):
    """Create <name>/ADIAT_Results/ADIAT_Data.xml plus the image files.

    Args:
        images: list of (filename, exists, hidden, aoi_flags) where aoi_flags
            is a list of bools (one AOI per flag).
    """
    run_dir = tmp_path / name
    results_dir = run_dir / "ADIAT_Results"
    results_dir.mkdir(parents=True)

    image_blocks = []
    for filename, exists, hidden, aoi_flags in images:
        if exists:
            (run_dir / filename).write_text("jpg")
        aois = "".join(
            f'<areas_of_interest center="(10, 10)" radius="5" area="20.0" '
            f'flagged="{flag}" number="{i + 1}"/>'
            for i, flag in enumerate(aoi_flags)
        )
        image_blocks.append(
            f'<image path="../{filename}" hidden="{hidden}" '
            f'width="100" height="100">{aois}</image>'
        )

    xml = (
        '<data>'
        '<settings input_dir="in" output_dir="out" identifier_color="(255, 0, 255)" '
        'aoi_radius="15" algorithm="HSVColorRange" thermal="False" num_processes="1" '
        'min_area="10" max_area="" hist_ref_path="" kmeans_clusters="">'
        '<options><option name="sensitivity" value="5"/></options>'
        '</settings>'
        f'<images>{"".join(image_blocks)}</images>'
        '</data>'
    )
    xml_path = results_dir / "ADIAT_Data.xml"
    xml_path.write_text(xml)
    return str(xml_path)


# ---------------------------------------------------------------------------
# RunReportContext.from_xml
# ---------------------------------------------------------------------------

def test_context_filters_mirror_the_single_run_report(tmp_path):
    xml_path = _write_run(tmp_path, "Flight1", [
        ("keep.jpg", True, "False", ["True", "False"]),   # flagged: keep only flagged AOI
        ("plain.jpg", True, "False", ["False"]),          # unflagged: dropped by default
        ("hidden.jpg", True, "True", ["True"]),           # hidden: dropped
        ("gone.jpg", False, "False", ["True"]),           # missing file: counted
    ])

    ctx = RunReportContext.from_xml(
        xml_path, 'Lat/Long - Decimal Degrees', 'ft',
        include_images_without_flagged_aois=False)

    assert [img['name'] for img in ctx.images] == ['keep.jpg']
    assert len(ctx.images[0]['areas_of_interest']) == 1
    assert ctx.images[0]['areas_of_interest'][0]['flagged'] is True
    assert ctx.unavailable_count == 1
    assert ctx.total_aoi_count == 1
    assert ctx.run_name == "Flight1"
    assert not hasattr(ctx, 'custom_agl_altitude_ft')


def test_context_include_flag_keeps_unflagged_images(tmp_path):
    xml_path = _write_run(tmp_path, "Flight2", [
        ("plain.jpg", True, "False", ["False", "False"]),
    ])

    ctx = RunReportContext.from_xml(
        xml_path, 'Lat/Long - Decimal Degrees', 'ft',
        include_images_without_flagged_aois=True)

    assert [img['name'] for img in ctx.images] == ['plain.jpg']
    assert len(ctx.images[0]['areas_of_interest']) == 2
    assert ctx.total_aoi_count == 2


def test_context_run_name_uses_parent_of_adiat_results(tmp_path):
    xml_path = _write_run(tmp_path, "Ridge Sortie", [
        ("a.jpg", True, "False", ["True"]),
    ])
    ctx = RunReportContext.from_xml(xml_path, 'Lat/Long - Decimal Degrees', 'ft')
    assert ctx.run_name == "Ridge Sortie"


# ---------------------------------------------------------------------------
# generate_combined_report
# ---------------------------------------------------------------------------

def _service(**kwargs):
    return CombinedPdfReportService(
        organization="TEXSAR", search_name="Test Search", **kwargs)


def test_combined_report_builds_one_pdf_across_runs(tmp_path):
    run1 = _write_run(tmp_path, "Flight1", [("a.jpg", True, "False", ["True"])])
    run2 = _write_run(tmp_path, "Flight2", [("b.jpg", True, "False", ["True"])])
    empty = _write_run(tmp_path, "Flight3", [("c.jpg", True, "False", ["False"])])
    output = tmp_path / "combined.pdf"

    service = _service()
    seen_runs = []

    def fake_details(progress_callback=None, cancel_check=None):
        seen_runs.append((service.viewer.run_name,
                          [img['name'] for img in service.images]))

    with patch.object(service, '_generate_overview_map', return_value=None), \
            patch.object(service, '_add_image_details', side_effect=fake_details):
        service.generate_combined_report(str(output), [run1, run2, empty])

    assert output.exists() and output.stat().st_size > 0
    # Per-run sections used each run's own context/images, in order, and the
    # image names carry the collision-proof run prefix.
    assert seen_runs == [
        ("Flight1", ["[1] a.jpg"]),
        ("Flight2", ["[2] b.jpg"]),
    ]


def test_combined_report_without_usable_runs_raises(tmp_path):
    empty = _write_run(tmp_path, "Flight1", [("a.jpg", True, "False", ["False"])])
    output = tmp_path / "combined.pdf"
    service = _service()

    with pytest.raises(ValueError):
        service.generate_combined_report(str(output), [empty])
    assert not output.exists()


def test_combined_report_skips_unreadable_files(tmp_path):
    run1 = _write_run(tmp_path, "Flight1", [("a.jpg", True, "False", ["True"])])
    junk = tmp_path / "junk.xml"
    junk.write_text("not xml <<<")
    output = tmp_path / "combined.pdf"
    service = _service()

    with patch.object(service, '_generate_overview_map', return_value=None), \
            patch.object(service, '_add_image_details'):
        service.generate_combined_report(str(output), [str(junk), run1])

    assert output.exists()


def test_cancel_between_runs_stops_the_build(tmp_path):
    run1 = _write_run(tmp_path, "Flight1", [("a.jpg", True, "False", ["True"])])
    run2 = _write_run(tmp_path, "Flight2", [("b.jpg", True, "False", ["True"])])
    output = tmp_path / "combined.pdf"
    service = _service()

    calls = []

    def cancel_after_first():
        return len(calls) >= 1

    with patch.object(service, '_generate_overview_map', return_value=None), \
            patch.object(service, '_add_image_details',
                         side_effect=lambda **k: calls.append(1)):
        service.generate_combined_report(
            str(output), [run1, run2], cancel_check=cancel_after_first)

    assert calls == [1]
    assert not output.exists()


def test_progress_offsets_accumulate_across_runs(tmp_path):
    run1 = _write_run(tmp_path, "Flight1", [("a.jpg", True, "False", ["True", "True"])])
    run2 = _write_run(tmp_path, "Flight2", [("b.jpg", True, "False", ["True"])])
    output = tmp_path / "combined.pdf"
    service = _service()
    updates = []

    def fake_details(progress_callback=None, cancel_check=None):
        # The base class reports run-local counts; the wrapper globalizes them
        if progress_callback:
            progress_callback(1, 99, "processing")

    with patch.object(service, '_generate_overview_map', return_value=None), \
            patch.object(service, '_add_image_details', side_effect=fake_details):
        service.generate_combined_report(
            str(output), [run1, run2],
            progress_callback=lambda c, t, m: updates.append((c, t, m)))

    run_updates = [u for u in updates if "processing" in u[2]]
    assert run_updates[0][:2] == (1, 3)   # run 1: offset 0 + 1 of grand total 3
    assert run_updates[1][:2] == (3, 3)   # run 2: offset 2 + 1
    assert "Flight1" in run_updates[0][2]
    assert "Flight2" in run_updates[1][2]


def test_context_collects_duplicate_sightings_before_filtering(tmp_path):
    """The duplicate's image has no flagged AOI, so the report drops it -
    its sighting must still be listed under the primary."""
    run_dir = tmp_path / "Flight9"
    results_dir = run_dir / "ADIAT_Results"
    results_dir.mkdir(parents=True)
    for name in ("primary.jpg", "dup.jpg"):
        (run_dir / name).write_text("jpg")
    xml = (
        '<data><settings input_dir="in" output_dir="out" identifier_color="(255, 0, 255)" '
        'aoi_radius="15" algorithm="HSVColorRange" thermal="False" num_processes="1" '
        'min_area="10" max_area="" hist_ref_path="" kmeans_clusters=""><options/></settings>'
        '<images>'
        '<image path="../primary.jpg" hidden="False" width="100" height="100">'
        '<areas_of_interest center="(10, 10)" radius="5" area="20.0" flagged="True" number="1"/></image>'
        '<image path="../dup.jpg" hidden="False" width="100" height="100">'
        '<areas_of_interest center="(60, 60)" radius="5" area="20.0" flagged="False" number="2" '
        'duplicate_of="1"/></image>'
        '</images></data>'
    )
    xml_path = results_dir / "ADIAT_Data.xml"
    xml_path.write_text(xml)

    ctx = RunReportContext.from_xml(str(xml_path), 'Lat/Long - Decimal Degrees', 'ft')

    assert [img['name'] for img in ctx.images] == ['primary.jpg']
    sightings = ctx.duplicate_sightings[1]
    assert [(s.image_name, s.number) for s in sightings] == [('dup.jpg', 2)]


# ---------------------------------------------------------------------------
# Wingtra geotags (load_run_contexts)
# ---------------------------------------------------------------------------

_GEOTAGS_HEADER = (
    "# image name,latitude [decimal degrees],longitude [decimal degrees],"
    "altitude [meter],omega [degrees],phi [degrees],kappa [degrees],"
    "accuracy horizontal [meter],accuracy vertical [meter]"
)


class _FlatTerrain:
    """Terrain stub: 100 m ground everywhere, no network (CLAUDE.md 3.3).

    Like TerrainService, it gives no undulation when built without the geoid.
    """

    def __init__(self, enable_geoid=True, **kwargs):
        self._geoid = -26.0 if enable_geoid else None

    def get_elevation(self, lat, lon):
        from types import SimpleNamespace
        return SimpleNamespace(elevation_m=100.0, geoid_undulation_m=self._geoid, source='terrain')


def _wingtra_run(tmp_path, link_status=None):
    """A one-image run with a geotags CSV beside its image.

    Args:
        link_status: None writes no <wingtra_geotags> block (every XML from
            before the link existed); otherwise the block's status.
    """
    xml_path = _write_run(tmp_path, "Wingtra", [("W1.JPG", True, "False", ["True"])])
    csv_path = tmp_path / "Wingtra" / "geotags.csv"
    csv_path.write_text(
        _GEOTAGS_HEADER + "\nW1.JPG,43.78,-110.72,350.0,0.5,1.2,90.0,0.02,0.03\n",
        encoding="utf-8")
    if link_status is not None:
        with open(xml_path, encoding="utf-8") as handle:
            xml = handle.read()
        block = f'<wingtra_geotags csv_path="{csv_path}" status="{link_status}" />'
        with open(xml_path, "w", encoding="utf-8") as handle:
            handle.write(xml.replace("</data>", block + "</data>"))
    return xml_path


@pytest.mark.parametrize('link_status', [None, 'loaded'])
def test_load_run_contexts_applies_wingtra_geotags(tmp_path, link_status):
    """Without the geotags a Wingtra AOI has no position but the camera's."""
    from core.services.export.CombinedPdfReportService import load_run_contexts
    xml_path = _wingtra_run(tmp_path, link_status)

    with patch("core.services.image.WingtraDataService.TerrainService", _FlatTerrain):
        contexts = load_run_contexts([xml_path], 'Lat/Long - Decimal Degrees', 'ft')

    from core.services.image.WingtraDataService import opk_to_camera_pose
    image = contexts[0].images[0]
    assert image['bearing'] == pytest.approx(opk_to_camera_pose(0.5, 1.2, 90.0)[0])
    assert image['bearing'] == pytest.approx(270.0, abs=2.0)
    # 350 m ellipsoidal over 100 m of ground, less the geoid there: read
    # from the bundled grid, since this runs off the UI thread.
    from core.services.terrain import GeoidGrid
    undulation = GeoidGrid.get_undulation(43.78, -110.72)
    assert undulation == pytest.approx(-9.0, abs=1.0)
    assert image['wingtra_agl_ft'] == pytest.approx((250.0 - undulation) * 3.28084)


def test_load_run_contexts_reads_every_reviewer_copys_link(tmp_path):
    """Two copies of one run: the first never loaded the geotags, the second
    did. The second's link must count - it was the only one read before."""
    from types import SimpleNamespace
    from core.services.export.CombinedPdfReportService import _wingtra_link
    from core.services.image.WingtraDataService import GEOTAGS_LOADED, merge_geotag_links

    first = SimpleNamespace(xml_service=SimpleNamespace(get_wingtra_geotags=lambda: None))
    second = SimpleNamespace(xml_service=SimpleNamespace(
        get_wingtra_geotags=lambda: {'status': GEOTAGS_LOADED, 'csv_path': '/x/g.csv'}))
    broken = SimpleNamespace(xml_service=None)

    link = merge_geotag_links(_wingtra_link(r) for r in (first, broken, second))

    assert link['status'] == GEOTAGS_LOADED
    assert link['csv_paths'] == ['/x/g.csv']


def test_load_run_contexts_honours_the_terrain_preference(tmp_path):
    """Terrain elevation off in Preferences: no DEM lookups, so no AGL - but
    the heading still applies."""
    from core.services.export.CombinedPdfReportService import load_run_contexts
    xml_path = _wingtra_run(tmp_path, 'loaded')

    with patch("core.services.image.WingtraDataService.TerrainService", _FlatTerrain):
        contexts = load_run_contexts([xml_path], 'Lat/Long - Decimal Degrees', 'ft',
                                     use_terrain_elevation=False)

    image = contexts[0].images[0]
    assert 'wingtra_agl_ft' not in image
    assert image['bearing'] == pytest.approx(270.0, abs=2.0)


def test_load_run_contexts_respects_a_declined_link(tmp_path):
    from core.services.export.CombinedPdfReportService import load_run_contexts
    xml_path = _wingtra_run(tmp_path, 'declined')

    with patch("core.services.image.WingtraDataService.TerrainService", _FlatTerrain):
        contexts = load_run_contexts([xml_path], 'Lat/Long - Decimal Degrees', 'ft')

    assert 'wingtra_agl_ft' not in contexts[0].images[0]


def test_a_geotags_failure_keeps_the_run(tmp_path):
    from unittest.mock import MagicMock
    from core.services.export.CombinedPdfReportService import load_run_contexts
    xml_path = _wingtra_run(tmp_path)
    logger = MagicMock()

    with patch("core.services.export.CombinedPdfReportService.attach_geotags",
               side_effect=RuntimeError("no DEM")):
        contexts = load_run_contexts([xml_path], 'Lat/Long - Decimal Degrees', 'ft', logger=logger)

    assert [ctx.run_name for ctx in contexts] == ["Wingtra"]
    assert "no DEM" in logger.warning.call_args.args[0]


# ---------------------------------------------------------------------------
# Report fixes shared with the single-run report
# ---------------------------------------------------------------------------

def test_an_image_included_only_for_the_scope_flag_gets_one_page(tmp_path):
    """The shared context keeps every AOI (the combined map exports place
    them); the report gives such an image one page, not one per AOI."""
    from core.services.export.PdfGeneratorService import REPORT_WITHOUT_AOIS
    xml_path = _write_run(tmp_path, "Flight2", [
        ("keep.jpg", True, "False", ["True", "False"]),
        ("plain.jpg", True, "False", ["False", "False", "False"]),
    ])
    ctx = RunReportContext.from_xml(
        xml_path, 'Lat/Long - Decimal Degrees', 'ft',
        include_images_without_flagged_aois=True)

    CombinedPdfReportService._limit_to_reported_aois(ctx)

    keep, plain = ctx.images
    assert len(keep['areas_of_interest']) == 1
    assert not keep.get(REPORT_WITHOUT_AOIS)
    assert plain['areas_of_interest'] == []
    assert plain[REPORT_WITHOUT_AOIS] is True
    assert ctx.total_aoi_count == 1


def test_cover_states_provenance_and_escapes_operator_text(tmp_path):
    run1 = _write_run(tmp_path, "Flight & <1>", [("a.jpg", True, "False", ["True"])])
    output = tmp_path / "combined.pdf"
    service = CombinedPdfReportService(
        organization="Search & Rescue", search_name="Op <North>", use_terrain_elevation=False)

    with patch.object(service, '_generate_overview_map', return_value=None), \
            patch.object(service, '_add_image_details'):
        service.generate_combined_report(str(output), [run1])

    assert output.exists() and output.stat().st_size > 0
    texts = [flowable.getPlainText() for flowable in service.story
             if hasattr(flowable, 'getPlainText')]
    assert texts[0].startswith("Search & Rescue - Op <North>")
    cover = "\n".join(texts[:3])
    assert "Generated by ADIAT" in cover
    assert "Manual AGL altitude override: none" in cover
    assert "Terrain elevation data: not used" in cover
    assert "1. Flight & <1>" in texts


def _record_run_status(xml_path, cancelled, images_total, images_failed):
    """Add the run_status element AnalyzeService writes to a results file."""
    with open(xml_path, encoding="utf-8") as handle:
        xml = handle.read()
    with open(xml_path, "w", encoding="utf-8") as handle:
        handle.write(xml.replace(
            "</data>",
            f'<run_status cancelled="{cancelled}" images_total="{images_total}" '
            f'images_failed="{images_failed}"/></data>'))


def test_each_run_section_states_how_its_analysis_ended(tmp_path):
    """Runs end differently: one cancelled part-way, one from an older build
    that recorded nothing. Each section says which; the cover, which spans
    them all, states no run status of its own."""
    cancelled = _write_run(tmp_path, "Flight1", [("a.jpg", True, "False", ["True"])])
    _record_run_status(cancelled, True, 12, 1)
    older = _write_run(tmp_path, "Flight2", [("b.jpg", True, "False", ["True"])])
    output = tmp_path / "combined.pdf"
    service = _service()

    with patch.object(service, '_generate_overview_map', return_value=None), \
            patch.object(service, '_add_image_details'):
        service.generate_combined_report(str(output), [cancelled, older])

    texts = [flowable.getPlainText() for flowable in service.story
             if hasattr(flowable, 'getPlainText')]
    first = texts.index("1. Flight1")
    second = texts.index("2. Flight2")
    assert any(t.startswith("Analysis run: CANCELLED - PARTIAL RESULTS. Not all 12 images")
               and t.endswith("1 image could not be analyzed") for t in texts[first:second])
    assert "Analysis run status: not recorded (results written by an earlier ADIAT version)" in texts[second:]
    assert not any(t.startswith("Analysis run") for t in texts[:first])


def _summary_table(service):
    from reportlab.platypus import Table
    return next(flowable for flowable in service.story if isinstance(flowable, Table))


def _cell(value):
    """A table cell's content: ReportLab keeps a flowable cell as a 1-tuple."""
    return value[0] if isinstance(value, (list, tuple)) else value


def _cell_text(value):
    value = _cell(value)
    return value.getPlainText() if hasattr(value, 'getPlainText') else value


def test_summary_table_states_each_runs_status(tmp_path):
    """Every scanned run gets a Status cell - including one with no report
    pages, where the table is the only place its status appears."""
    cancelled = _write_run(tmp_path, "Flight1", [("a.jpg", True, "False", ["True"])])
    _record_run_status(cancelled, True, 12, 1)
    failures = _write_run(tmp_path, "Flight2", [("b.jpg", True, "False", ["True"])])
    _record_run_status(failures, False, 40, 3)
    older = _write_run(tmp_path, "Flight3", [("c.jpg", True, "False", ["True"])])
    cancelled_without_aois = _write_run(tmp_path, "Flight4", [("d.jpg", True, "False", ["False"])])
    _record_run_status(cancelled_without_aois, True, 30, 0)
    output = tmp_path / "combined.pdf"
    service = _service()

    with patch.object(service, '_generate_overview_map', return_value=None), \
            patch.object(service, '_add_image_details'):
        service.generate_combined_report(
            str(output), [cancelled, failures, older, cancelled_without_aois])

    rows = [[_cell_text(value) for value in row] for row in _summary_table(service)._cellvalues]
    assert rows[0][-1] == "Status"
    by_run = {row[1]: row for row in rows[1:]}
    assert by_run["Flight1"][-1] == "Partial (cancelled), 1 failed"
    assert by_run["Flight2"][-1] == "Complete, 3 failed"
    assert by_run["Flight3"][-1] == "Not recorded"
    # No report pages, no section of its own: the row is all there is.
    assert by_run["Flight4"][0] == "-"
    assert by_run["Flight4"][-1] == "Partial (cancelled)"


def test_partial_runs_stand_out_in_the_summary_table(tmp_path):
    cancelled = _write_run(tmp_path, "Flight1", [("a.jpg", True, "False", ["True"])])
    _record_run_status(cancelled, True, 12, 0)
    complete = _write_run(tmp_path, "Flight2", [("b.jpg", True, "False", ["True"])])
    _record_run_status(complete, False, 12, 0)
    service = _service()

    with patch.object(service, '_generate_overview_map', return_value=None), \
            patch.object(service, '_add_image_details'):
        service.generate_combined_report(str(tmp_path / "combined.pdf"), [cancelled, complete])

    table = _summary_table(service)
    assert _cell(table._cellvalues[1][-1]).text == '<font color="#b00020"><b>Partial (cancelled)</b></font>'
    assert _cell(table._cellvalues[2][-1]).text == "Complete"


def test_summary_table_fits_the_page_and_escapes_run_names(tmp_path):
    """Run names wrap inside their column instead of pushing the table past
    the right edge, and operator text is not read as markup."""
    long_name = "Mission Alpha & <Grid> Search Block C Flight 12 North Ridge"
    run = _write_run(tmp_path, long_name, [("a.jpg", True, "False", ["True"])])
    _record_run_status(run, True, 1240, 12)
    service = _service()

    with patch.object(service, '_generate_overview_map', return_value=None), \
            patch.object(service, '_add_image_details'):
        service.generate_combined_report(str(tmp_path / "combined.pdf"), [run])

    table = _summary_table(service)
    frame = service.doc.pageTemplates[0].frames[0]
    width, _height = table.wrap(frame._aW, frame._aH)
    assert width <= frame._aW
    assert _cell_text(table._cellvalues[1][1]) == long_name


def test_cancel_during_the_build_leaves_no_file(tmp_path):
    run1 = _write_run(tmp_path, "Flight1", [("a.jpg", True, "False", ["True"])])
    output = tmp_path / "combined.pdf"
    service = _service()

    def cancel_check():
        doc = service.doc
        return doc is not None and doc.current_flowable > 2

    with patch.object(service, '_generate_overview_map', return_value=None), \
            patch.object(service, '_add_image_details'):
        service.generate_combined_report(
            str(output), [run1], progress_callback=lambda *args: None,
            cancel_check=cancel_check)

    assert not output.exists()
    assert not os.path.exists(f"{output}.part")


# ---------------------------------------------------------------------------
# Overview map: the whole of every run
# ---------------------------------------------------------------------------

def test_context_map_images_cover_the_whole_run(tmp_path):
    xml_path = _write_run(tmp_path, "Flight1", [
        ("keep.jpg", True, "False", ["True", "False"]),
        ("plain.jpg", True, "False", ["False"]),
        ("hidden.jpg", True, "True", ["True"]),
        ("gone.jpg", False, "False", ["True"]),   # not on this computer: no position to read
    ])

    ctx = RunReportContext.from_xml(
        xml_path, 'Lat/Long - Decimal Degrees', 'ft',
        include_images_without_flagged_aois=False)

    # The report pages are still filtered...
    assert [img['name'] for img in ctx.images] == ['keep.jpg']
    # ...but the map gets every image the computer has, with all its AOIs.
    assert [img['name'] for img in ctx.map_images] == ['keep.jpg', 'plain.jpg', 'hidden.jpg']
    assert len(ctx.map_images[0]['areas_of_interest']) == 2
    assert ctx.map_images[0] is not ctx.images[0]


def test_overview_map_shows_every_run_not_only_the_report_pages(tmp_path):
    run1 = _write_run(tmp_path, "Flight1", [("a.jpg", True, "False", ["True"]),
                                            ("a2.jpg", True, "False", ["False"])])
    nothing_found = _write_run(tmp_path, "Flight2", [("b.jpg", True, "False", ["False"])])
    output = tmp_path / "combined.pdf"
    service = _service()
    seen = {}

    def fake_map():
        seen['map'] = [img['name'] for img in service.all_images_for_map]
        seen['pages'] = [img['name'] for img in service.images]
        return None

    with patch.object(service, '_generate_overview_map', side_effect=fake_map), \
            patch.object(service, '_add_image_details'):
        service.generate_combined_report(str(output), [run1, nothing_found])

    assert seen['pages'] == ['[1] a.jpg']
    assert seen['map'] == ['a.jpg', 'a2.jpg', 'b.jpg']
