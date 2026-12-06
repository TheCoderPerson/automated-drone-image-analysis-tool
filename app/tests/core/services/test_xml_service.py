import pytest
import os
import xml.etree.ElementTree as ET
from core.services.XmlService import XmlService


@pytest.fixture
def sample_xml(tmp_path):
    xml_content = """
    <data>
        <settings output_dir="/output" input_dir="/input" num_processes="4" identifier_color="(255, 0, 0)" min_area="10" max_area="200" hist_ref_path="None"
        kmeans_clusters="None" algorithm="some_algorithm" thermal="True">
            <options>
                <option name="option1" value="value1"/>
                <option name="option2" value="value2"/>
            </options>
        </settings>
        <images>
            <image path="image1.jpg" hidden="False">
                <areas_of_interest center="(50,50)" radius="10" area="150"/>
            </image>
            <image path="image2.jpg">
                <areas_of_interest center="(100,100)" radius="20" area="300"/>
            </image>
        </images>
    </data>
    """.strip()
    xml_path = tmp_path / "test.xml"
    with open(xml_path, "w") as f:
        f.write(xml_content)
    return xml_path


def test_initialization(sample_xml):
    service = XmlService(sample_xml)
    assert service.xml_path == sample_xml
    assert isinstance(service.xml, ET.ElementTree)


def test_get_settings(sample_xml):
    service = XmlService(sample_xml)
    settings, image_count = service.get_settings()
    assert settings["output_dir"] == "/output"
    assert settings["input_dir"] == "/input"
    assert settings["num_processes"] == 4
    assert settings["identifier_color"] == (255, 0, 0)
    assert settings["min_area"] == 10
    assert settings["max_area"] == 200
    assert settings["algorithm"] == "some_algorithm"
    assert settings["thermal"] == "True"
    assert settings["options"]["option1"] == "value1"
    assert settings["options"]["option2"] == "value2"
    assert image_count == 2


def test_get_images(sample_xml):
    service = XmlService(sample_xml)
    images = service.get_images()
    assert len(images) == 2
    assert images[0]["path"].endswith("image1.jpg")
    assert images[0]["hidden"] is False
    assert images[0]["areas_of_interest"][0]["area"] == 150.0
    assert images[0]["areas_of_interest"][0]["center"] == (50, 50)
    assert images[0]["areas_of_interest"][0]["radius"] == 10


def test_add_settings_to_xml():
    service = XmlService()
    service.add_settings_to_xml(output_dir="/new_output", num_processes=8)

    settings, _ = service.get_settings()
    assert "output_dir" in settings
    assert settings["output_dir"] == "/new_output"
    assert settings["num_processes"] == 8
    assert settings["min_area"] == 10  # Ensure defaults are set correctly


def test_add_image_to_xml():
    service = XmlService()
    new_image = {
        "path": "new_image.jpg",
        "aois": [
            {"center": (25, 25), "radius": 5, "area": 50}
        ]
    }
    service.add_image_to_xml(new_image)

    images = service.get_images()
    assert len(images) == 1
    assert images[0]["path"] == "new_image.jpg"  # Should now work correctly
    assert images[0]["areas_of_interest"][0]["center"] == (25, 25)


def test_save_xml_file(tmp_path):
    service = XmlService()
    path = tmp_path / "output.xml"
    service.save_xml_file(path)
    assert os.path.exists(path)


def test_cache_id_round_trip(tmp_path):
    """The analysis-time cache identity persists as an <image> attribute and
    parses back; images without one stay unchanged (legacy files)."""
    service = XmlService()
    service.add_image_to_xml({
        "path": "with_id.jpg",
        "cache_id": "flighta/dcim/100media/with_id.jpg",
        "aois": [{"center": (25, 25), "radius": 5, "area": 50}],
    })
    service.add_image_to_xml({
        "path": "without_id.jpg",
        "aois": [{"center": (30, 30), "radius": 5, "area": 50}],
    })
    out_path = tmp_path / "saved.xml"
    service.save_xml_file(out_path)

    reloaded = XmlService(out_path).get_images()
    assert reloaded[0]["cache_id"] == "flighta/dcim/100media/with_id.jpg"
    assert "cache_id" not in reloaded[1]


def test_user_corrected_aoi_position_round_trip(tmp_path, sample_xml):
    """A user-corrected AOI position (dragged map marker) persists through
    save/reload, and files without one parse exactly as before."""
    service = XmlService(sample_xml)
    images = service.get_images()
    aoi = images[0]["areas_of_interest"][0]
    assert "user_latitude" not in aoi  # legacy files stay untouched

    aoi["xml"].set("user_latitude", "36.123456")
    aoi["xml"].set("user_longitude", "-118.654321")
    out_path = tmp_path / "saved.xml"
    service.save_xml_file(out_path)

    reloaded = XmlService(out_path).get_images()
    aoi2 = reloaded[0]["areas_of_interest"][0]
    assert aoi2["user_latitude"] == pytest.approx(36.123456)
    assert aoi2["user_longitude"] == pytest.approx(-118.654321)
    # The untouched AOI on the second image must not gain an override.
    assert "user_latitude" not in reloaded[1]["areas_of_interest"][0]


def test_add_image_to_xml_writes_user_corrected_position():
    service = XmlService()
    service.add_image_to_xml({
        "path": "new_image.jpg",
        "aois": [{"center": (25, 25), "radius": 5, "area": 50,
                  "user_latitude": 36.5, "user_longitude": -118.25}],
    })
    aoi = service.get_images()[0]["areas_of_interest"][0]
    assert aoi["user_latitude"] == pytest.approx(36.5)
    assert aoi["user_longitude"] == pytest.approx(-118.25)


def test_malformed_user_corrected_position_is_ignored(tmp_path):
    xml_content = (
        '<data><images><image path="image1.jpg">'
        '<areas_of_interest center="(50,50)" radius="10" area="150" '
        'user_latitude="garbage" user_longitude="1.0"/>'
        '</image></images></data>'
    )
    path = tmp_path / "bad.xml"
    path.write_text(xml_content)
    aoi = XmlService(path).get_images()[0]["areas_of_interest"][0]
    assert "user_latitude" not in aoi
    assert "user_longitude" not in aoi


@pytest.fixture
def fov_corners():
    return [
        (39.50100000, -105.50200000),
        (39.50110000, -105.49900000),
        (39.49980000, -105.49890000),
        (39.49970000, -105.50210000),
    ]


def test_set_and_get_fov_alignment(sample_xml, fov_corners):
    service = XmlService(sample_xml)
    image_path = service.get_images()[0]["path"]
    tie_points = [(1200.0, 800.0, 39.5005, -105.5005)]

    assert service.set_image_fov_alignment(image_path, fov_corners, tie_points, 12.5) is True

    reloaded = service.get_images()
    alignment = reloaded[0].get("fov_alignment")
    assert alignment is not None
    assert len(alignment["corners"]) == 4
    for got, expected in zip(alignment["corners"], fov_corners):
        assert got[0] == pytest.approx(expected[0], abs=1e-7)
        assert got[1] == pytest.approx(expected[1], abs=1e-7)
    assert alignment["tie_points"][0] == pytest.approx((1200.0, 800.0, 39.5005, -105.5005))
    assert alignment["rotation"] == pytest.approx(12.5)
    # The second (unrefined) image must not gain an alignment.
    assert "fov_alignment" not in reloaded[1]


def test_fov_alignment_survives_save_reload(tmp_path, sample_xml, fov_corners):
    service = XmlService(sample_xml)
    image_path = service.get_images()[0]["path"]
    service.set_image_fov_alignment(image_path, fov_corners, None, 0.0)

    out_path = tmp_path / "saved.xml"
    service.save_xml_file(out_path)

    reloaded = XmlService(out_path).get_images()
    # AOIs must be unaffected by the new attributes.
    assert len(reloaded[0]["areas_of_interest"]) == 1
    assert reloaded[0]["areas_of_interest"][0]["center"] == (50, 50)
    alignment = reloaded[0].get("fov_alignment")
    assert alignment is not None
    assert alignment["tie_points"] == []


def test_clear_fov_alignment(sample_xml, fov_corners):
    service = XmlService(sample_xml)
    image_path = service.get_images()[0]["path"]
    service.set_image_fov_alignment(image_path, fov_corners)
    assert service.get_images()[0].get("fov_alignment") is not None

    assert service.clear_image_fov_alignment(image_path) is True
    assert "fov_alignment" not in service.get_images()[0]


def test_set_fov_alignment_unknown_image(sample_xml, fov_corners):
    service = XmlService(sample_xml)
    assert service.set_image_fov_alignment("nonexistent.jpg", fov_corners) is False


def test_malformed_fov_corners_treated_as_unrefined(tmp_path):
    xml_content = """
    <data>
        <images>
            <image path="img.jpg" fov_corner_tl="garbage" fov_corner_tr="1,2" fov_corner_br="3,4" fov_corner_bl="5,6">
                <areas_of_interest center="(10,10)" radius="5" area="20"/>
            </image>
        </images>
    </data>
    """.strip()
    xml_path = tmp_path / "bad.xml"
    with open(xml_path, "w") as f:
        f.write(xml_content)

    images = XmlService(xml_path).get_images()
    assert "fov_alignment" not in images[0]
    assert len(images[0]["areas_of_interest"]) == 1


# ---------------------------------------------------------------------------
# Run-wide AOI numbers
# ---------------------------------------------------------------------------

def test_aoi_number_round_trips_through_xml(tmp_path):
    """A persisted AOI 'number' survives add_image_to_xml -> save -> reload."""
    service = XmlService()
    service.add_image_to_xml({
        "path": "img.jpg",
        "aois": [
            {"center": (10, 10), "radius": 5, "area": 20, "number": 1},
            {"center": (30, 30), "radius": 6, "area": 25, "number": 2},
        ],
    })
    out_path = tmp_path / "numbered.xml"
    service.save_xml_file(out_path)

    aois = XmlService(out_path).get_images()[0]["areas_of_interest"]
    assert aois[0]["number"] == 1
    assert aois[1]["number"] == 2


def test_add_image_to_xml_omits_number_when_absent(tmp_path):
    """AOIs without a number must not gain a 'number' attribute."""
    service = XmlService()
    service.add_image_to_xml({
        "path": "img.jpg",
        "aois": [{"center": (10, 10), "radius": 5, "area": 20}],
    })
    out_path = tmp_path / "unnumbered.xml"
    service.save_xml_file(out_path)

    assert "number" not in XmlService(out_path).get_images()[0]["areas_of_interest"][0]


def test_legacy_xml_loads_without_number(sample_xml):
    """Legacy result files (no 'number' attribute) load with no 'number' key."""
    images = XmlService(sample_xml).get_images()
    for image in images:
        for aoi in image["areas_of_interest"]:
            assert "number" not in aoi


def test_ensure_aoi_numbers_backfills_legacy_file(sample_xml):
    """ensure_aoi_numbers assigns sequential numbers to an unnumbered file."""
    service = XmlService(sample_xml)
    images = service.get_images()

    assert service.ensure_aoi_numbers(images) is True
    assert images[0]["areas_of_interest"][0]["number"] == 1
    assert images[1]["areas_of_interest"][0]["number"] == 2


def test_ensure_aoi_numbers_is_idempotent(sample_xml):
    """A second ensure_aoi_numbers pass changes nothing and returns False."""
    service = XmlService(sample_xml)
    images = service.get_images()
    service.ensure_aoi_numbers(images)

    assert service.ensure_aoi_numbers(images) is False
    assert images[0]["areas_of_interest"][0]["number"] == 1
    assert images[1]["areas_of_interest"][0]["number"] == 2


def test_ensure_aoi_numbers_persists_to_xml(tmp_path, sample_xml):
    """Backfilled numbers are written to the XML elements and survive reload."""
    service = XmlService(sample_xml)
    images = service.get_images()
    service.ensure_aoi_numbers(images)

    out_path = tmp_path / "backfilled.xml"
    service.save_xml_file(out_path)

    reloaded = XmlService(out_path).get_images()
    assert reloaded[0]["areas_of_interest"][0]["number"] == 1
    assert reloaded[1]["areas_of_interest"][0]["number"] == 2


# ---------------------------------------------------------------------------
# Grid review state
# ---------------------------------------------------------------------------

def test_grid_review_round_trips_through_save_reload(tmp_path, sample_xml):
    """Grid attributes survive save -> reload, and AOI parsing is unaffected."""
    service = XmlService(sample_xml)
    image = service.get_images()[0]
    assert service.set_image_grid_review(image['xml'], 4, 4, {0, 1, 5}) is True

    out_path = tmp_path / "grid.xml"
    service.save_xml_file(out_path)

    reloaded = XmlService(out_path).get_images()
    grid = reloaded[0]['grid_review']
    assert grid == {'rows': 4, 'cols': 4, 'reviewed': {0, 1, 5}}
    # Regression for the <image> child-iteration hazard: the new attributes
    # must not introduce elements that get mis-parsed as AOIs.
    assert len(reloaded[0]['areas_of_interest']) == 1
    assert reloaded[0]['areas_of_interest'][0]['center'] == (50, 50)
    # The untouched image stays unreviewed.
    assert reloaded[1]['grid_review'] is None


def test_legacy_xml_loads_without_grid_review(sample_xml):
    """Files written before grid review load with grid_review None."""
    for image in XmlService(sample_xml).get_images():
        assert image['grid_review'] is None


def test_malformed_grid_attributes_treated_as_unreviewed(tmp_path):
    xml_content = """
    <data>
        <images>
            <image path="a.jpg" grid_rows="x" grid_cols="4" grid_reviewed="0,1">
                <areas_of_interest center="(10,10)" radius="5" area="20"/>
            </image>
            <image path="b.jpg" grid_rows="0" grid_cols="4"/>
            <image path="c.jpg" grid_rows="2" grid_cols="2" grid_reviewed="junk,3"/>
        </images>
    </data>
    """.strip()
    xml_path = tmp_path / "bad_grid.xml"
    with open(xml_path, "w") as f:
        f.write(xml_content)

    images = XmlService(xml_path).get_images()
    # Non-integer rows -> unreviewed; AOIs untouched.
    assert images[0]['grid_review'] is None
    assert len(images[0]['areas_of_interest']) == 1
    # Zero rows -> unreviewed.
    assert images[1]['grid_review'] is None
    # Junk tokens in reviewed list are dropped, valid ones kept.
    assert images[2]['grid_review'] == {'rows': 2, 'cols': 2, 'reviewed': {3}}


def test_clear_image_grid_review(sample_xml):
    service = XmlService(sample_xml)
    image = service.get_images()[0]
    service.set_image_grid_review(image['xml'], 2, 2, {0})
    assert service.get_images()[0]['grid_review'] is not None

    assert service.clear_image_grid_review(image['xml']) is True
    assert service.get_images()[0]['grid_review'] is None
    # Clearing an element with no grid attributes is harmless.
    assert service.clear_image_grid_review(image['xml']) is True


def test_ensure_aoi_numbers_fills_gaps_above_existing_max(tmp_path):
    """Partially numbered files keep existing numbers; gaps get max+1 upward."""
    xml_content = """
    <data>
        <images>
            <image path="a.jpg">
                <areas_of_interest center="(10,10)" radius="5" area="20" number="7"/>
                <areas_of_interest center="(20,20)" radius="5" area="20"/>
            </image>
            <image path="b.jpg">
                <areas_of_interest center="(30,30)" radius="5" area="20"/>
            </image>
        </images>
    </data>
    """.strip()
    xml_path = tmp_path / "partial.xml"
    with open(xml_path, "w") as f:
        f.write(xml_content)

    service = XmlService(xml_path)
    images = service.get_images()
    assert service.ensure_aoi_numbers(images) is True

    # The already-numbered AOI keeps its number.
    assert images[0]["areas_of_interest"][0]["number"] == 7
    # Unnumbered AOIs get unique numbers above the existing maximum.
    assert images[0]["areas_of_interest"][1]["number"] == 8
    assert images[1]["areas_of_interest"][0]["number"] == 9


# --------------------------------------------------------------------------- #
#  Cross-platform stored paths. A flight analyzed on a Windows ground station  #
#  is routinely reviewed on a Mac, so get_images() must not mistake a Windows  #
#  absolute path for a relative one and join it onto the result folder.        #
# --------------------------------------------------------------------------- #

def _xml_with_image_path(tmp_path, stored_path):
    xml_content = (
        '<data><settings output_dir="/o" input_dir="/i"/><images>'
        f'<image path="{stored_path}" hidden="False">'
        '<areas_of_interest center="(1,1)" radius="1" area="1"/>'
        '</image></images></data>'
    )
    xml_path = tmp_path / "ADIAT_Data.xml"
    xml_path.write_text(xml_content)
    return xml_path


def test_windows_absolute_path_is_not_joined_onto_result_folder(tmp_path):
    """Regression: "C:\\Flight1\\a.jpg" read as relative on POSIX.

    It used to be joined onto the XML's directory, yielding a path like
    "/results/C:\\Flight1\\a.jpg" -- missing for a reason unrelated to where
    the file is, and whose real filename could no longer be recovered by the
    path-recovery prompt.
    """
    xml_path = _xml_with_image_path(tmp_path, r"C:\Flight1\DJI_0042.JPG")
    images = XmlService(str(xml_path)).get_images()
    assert images[0]["path"] == r"C:\Flight1\DJI_0042.JPG"
    assert str(tmp_path) not in images[0]["path"]


def test_unc_absolute_path_is_not_joined_onto_result_folder(tmp_path):
    xml_path = _xml_with_image_path(tmp_path, r"\\nas\flights\DJI_0042.JPG")
    images = XmlService(str(xml_path)).get_images()
    assert images[0]["path"] == r"\\nas\flights\DJI_0042.JPG"


def test_relative_stored_path_still_resolves_against_xml_dir(tmp_path):
    """Backward compatibility: relative paths keep resolving as before."""
    xml_path = _xml_with_image_path(tmp_path, "sub/DJI_0042.JPG")
    images = XmlService(str(xml_path)).get_images()
    assert images[0]["path"] == os.path.join(str(tmp_path), "sub", "DJI_0042.JPG")


def test_relative_stored_path_is_normalized_not_left_with_parent_segments(tmp_path):
    """Regression: the resolved path must be comparable, not merely openable.

    add_image_to_xml stores the source image relative to the result folder, so
    a real file reads back as "../../input/DJI_0065.JPG". Joining that onto the
    XML directory produced ".../ADIAT_Results/../../input/DJI_0065.JPG", which
    opens the correct file -- so the viewer looked healthy -- but never
    compared equal to the ".../input/DJI_0065.JPG" that a scan of
    settings['input_dir'] produces for the same capture. Viewer's source-image
    list compares those two strings, so every AOI image was reported as having
    no detections and was appended to the list a second time.
    """
    results_dir = tmp_path / "output" / "ADIAT_Results"
    results_dir.mkdir(parents=True)
    xml_path = _xml_with_image_path(results_dir, "../../input/DJI_0065.JPG")

    images = XmlService(str(xml_path)).get_images()

    expected = os.path.join(str(tmp_path), "input", "DJI_0065.JPG")
    assert images[0]["path"] == expected
    assert ".." not in images[0]["path"]
    # The original spelling stays available for legacy cache lookups.
    assert images[0]["xml_path"] == "../../input/DJI_0065.JPG"


def test_posix_absolute_stored_path_is_unchanged(tmp_path):
    """Regression: "/Volumes/SD/a.jpg" was separator-rewritten on Windows.

    get_images() normalized '/' to os.sep before deciding whether the path was
    absolute, so a Mac-authored result file reviewed on a Windows ground
    station reported "\\Volumes\\SD\\DJI_0042.JPG" -- the mirror image of the
    Windows-path-on-POSIX bug above. Only relative paths are stored with
    forward slashes (see add_image_to_xml), so only relative paths get the
    rewrite.
    """
    xml_path = _xml_with_image_path(tmp_path, "/Volumes/SD/DJI_0042.JPG")
    images = XmlService(str(xml_path)).get_images()
    assert images[0]["path"] == "/Volumes/SD/DJI_0042.JPG"


def test_forward_slash_windows_absolute_path_is_unchanged(tmp_path):
    """An absolute path keeps its stored separators whatever they are.

    Companion to the POSIX case: the rewrite is skipped for anything absolute,
    not just for paths that are foreign to the running platform.
    """
    xml_path = _xml_with_image_path(tmp_path, "C:/Flight1/DJI_0042.JPG")
    images = XmlService(str(xml_path)).get_images()
    assert images[0]["path"] == "C:/Flight1/DJI_0042.JPG"


def test_relative_forward_slash_path_is_separator_normalized(tmp_path):
    """The rewrite must still happen for relative paths, which is why it exists.

    add_image_to_xml stores result-relative paths with '/' for portability, so
    reading one back has to produce a native path.
    """
    xml_path = _xml_with_image_path(tmp_path, "sub/deeper/DJI_0042.JPG")
    images = XmlService(str(xml_path)).get_images()
    assert images[0]["path"] == os.path.join(
        str(tmp_path), "sub", "deeper", "DJI_0042.JPG"
    )
    # On POSIX the native separator IS "/", so only Windows can assert its absence.
    if os.sep != "/":
        assert "/" not in images[0]["path"].replace(str(tmp_path), "")


def test_xml_path_attribute_preserved_for_legacy_cache_lookups(tmp_path):
    """'xml_path' must keep the raw stored string regardless of resolution."""
    xml_path = _xml_with_image_path(tmp_path, r"C:\Flight1\DJI_0042.JPG")
    images = XmlService(str(xml_path)).get_images()
    assert images[0]["xml_path"] == r"C:\Flight1\DJI_0042.JPG"


# ---------------------------------------------------------------------------
# Duplicate AOI links (duplicate_of = the primary AOI's run-wide number)
# ---------------------------------------------------------------------------

def test_legacy_xml_loads_without_duplicate_link(sample_xml):
    for image in XmlService(sample_xml).get_images():
        for aoi in image["areas_of_interest"]:
            assert "duplicate_of" not in aoi


def test_duplicate_link_round_trips_through_save_reload(tmp_path, sample_xml):
    service = XmlService(sample_xml)
    aoi = service.get_images()[0]["areas_of_interest"][0]
    aoi["xml"].set("duplicate_of", "7")
    out_path = tmp_path / "saved.xml"
    service.save_xml_file(out_path)

    reloaded = XmlService(out_path).get_images()
    assert reloaded[0]["areas_of_interest"][0]["duplicate_of"] == 7
    assert "duplicate_of" not in reloaded[1]["areas_of_interest"][0]


def test_add_image_to_xml_writes_duplicate_link():
    service = XmlService()
    service.add_image_to_xml({
        "path": "new_image.jpg",
        "aois": [{"center": (25, 25), "radius": 5, "area": 50, "number": 3, "duplicate_of": 1},
                 {"center": (75, 75), "radius": 5, "area": 50, "number": 4}],
    })
    aois = service.get_images()[0]["areas_of_interest"]
    assert aois[0]["duplicate_of"] == 1
    assert "duplicate_of" not in aois[1]
    assert "duplicate_of" not in aois[1]["xml"].attrib


def test_malformed_duplicate_link_is_ignored(tmp_path):
    xml_content = (
        '<data><images><image path="image1.jpg">'
        '<areas_of_interest center="(50,50)" radius="10" area="150" number="2" duplicate_of="abc"/>'
        '</image></images></data>'
    )
    path = tmp_path / "bad_duplicate.xml"
    path.write_text(xml_content)
    aoi = XmlService(path).get_images()[0]["areas_of_interest"][0]
    assert "duplicate_of" not in aoi
    assert aoi["number"] == 2


def test_results_written_before_wingtra_geotags_have_no_link(sample_xml):
    """Every existing ADIAT_Data.xml lacks the block; it must read as unlinked."""
    assert XmlService(sample_xml).get_wingtra_geotags() is None


def test_wingtra_geotags_link_survives_a_save_and_reload(sample_xml):
    service = XmlService(sample_xml)
    service.set_wingtra_geotags(r"C:\flights\Flight 1 geotags.csv", "loaded")
    service.save_xml_file(sample_xml)

    reloaded = XmlService(sample_xml)
    assert reloaded.get_wingtra_geotags() == {
        'csv_path': r"C:\flights\Flight 1 geotags.csv",
        'csv_paths': [r"C:\flights\Flight 1 geotags.csv"],
        'status': 'loaded'}
    # The rest of the file is untouched.
    assert len(reloaded.get_images()) == 2


def test_setting_the_wingtra_geotags_link_replaces_the_old_one(sample_xml, tmp_path):
    service = XmlService(sample_xml)
    service.set_wingtra_geotags(str(tmp_path / "a.csv"), "declined")
    service.set_wingtra_geotags(str(tmp_path / "b.csv"), "loaded")

    assert service.get_wingtra_geotags() == {
        'csv_path': str(tmp_path / "b.csv"), 'csv_paths': [str(tmp_path / "b.csv")], 'status': "loaded"}
    assert len(service.xml.getroot().findall('wingtra_geotags')) == 1


def test_legacy_colour_info_loads_without_avg_rgb(tmp_path):
    """Files written before color_avg_rgb existed load exactly as before."""
    xml_path = tmp_path / "legacy_colour.xml"
    xml_path.write_text(
        '<data><settings/><images><image path="a.jpg">'
        '<areas_of_interest center="(5, 5)" radius="3" area="9" '
        'color_rgb="(255, 0, 0)" color_hex="#ff0000" color_hue="0.0"/>'
        '</image></images></data>')

    color_info = XmlService(xml_path).get_images()[0]["areas_of_interest"][0]["color_info"]

    assert color_info == {'rgb': (255, 0, 0), 'hex': '#ff0000', 'hue_degrees': 0.0}


def test_avg_rgb_round_trips_through_save_reload(tmp_path):
    service = XmlService()
    service.add_image_to_xml({
        "path": "img.jpg",
        "aois": [{"center": (10, 10), "radius": 5, "area": 20,
                  "color_info": {'rgb': (255, 0, 0), 'hex': '#ff0000', 'hue_degrees': 0,
                                 'avg_rgb': (200, 198, 197)}}],
    })
    out_path = tmp_path / "colour.xml"
    service.save_xml_file(out_path)

    color_info = XmlService(out_path).get_images()[0]["areas_of_interest"][0]["color_info"]

    assert color_info['avg_rgb'] == (200, 198, 197)
    assert color_info['rgb'] == (255, 0, 0)


def test_malformed_avg_rgb_is_ignored():
    element = ET.Element('areas_of_interest', {
        'color_rgb': '(1, 2, 3)', 'color_hex': '#010203', 'color_hue': '10', 'color_avg_rgb': 'garbage'})

    color_info = XmlService.read_color_info(element)

    assert 'avg_rgb' not in color_info
    assert color_info['hue_degrees'] == 10.0


def test_write_color_info_omits_avg_rgb_when_unknown():
    element = ET.Element('areas_of_interest')

    XmlService.write_color_info(element, {'rgb': (1, 2, 3), 'hex': '#010203', 'hue_degrees': 10})
    XmlService.write_color_info(ET.Element('x'), None)

    assert element.get('color_avg_rgb') is None
    assert XmlService.read_color_info(element) == {'rgb': (1, 2, 3), 'hex': '#010203', 'hue_degrees': 10.0}


# ---------------------------------------------------------------------------
# save_xml_file: atomic replace
# ---------------------------------------------------------------------------

def _folder_files(folder):
    return sorted(p.name for p in folder.iterdir())


def test_save_replaces_the_file_and_leaves_no_temporary_files(sample_xml):
    service = XmlService(sample_xml)
    service.get_images()[0]["xml"].set("hidden", "True")

    service.save_xml_file(sample_xml)

    assert XmlService(sample_xml).get_images()[0]["hidden"] is True
    assert _folder_files(sample_xml.parent) == ["test.xml"]


def test_a_write_that_fails_part_way_leaves_the_results_file_intact(sample_xml, monkeypatch):
    """Disk full / share dropped mid-write: the old in-place write truncated
    the file first, so the results no longer parsed at all."""
    before = sample_xml.read_bytes()
    service = XmlService(sample_xml)
    service.get_images()[0]["xml"].set("hidden", "True")

    def failing_write(fh, *args, **kwargs):
        fh.write(b"<data><settings")
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(service.xml, "write", failing_write)

    with pytest.raises(OSError):
        service.save_xml_file(sample_xml)

    assert sample_xml.read_bytes() == before
    assert len(XmlService(sample_xml).get_images()) == 2
    assert _folder_files(sample_xml.parent) == ["test.xml"]


def test_a_full_disk_when_creating_the_temporary_file_does_not_truncate(sample_xml, monkeypatch):
    """Only a permission refusal may fall back to writing in place."""
    import builtins
    before = sample_xml.read_bytes()
    service = XmlService(sample_xml)
    real_open = builtins.open

    def open_without_space(path, mode="r", *args, **kwargs):
        if "x" in mode:
            raise OSError(28, "No space left on device")
        return real_open(path, mode, *args, **kwargs)
    monkeypatch.setattr(builtins, "open", open_without_space)

    with pytest.raises(OSError):
        service.save_xml_file(sample_xml)

    assert sample_xml.read_bytes() == before


def test_save_falls_back_to_writing_in_place_when_the_folder_refuses_new_files(sample_xml, monkeypatch):
    """A writable results file in a folder that accepts no new files saved
    fine before the atomic write and must keep saving."""
    import builtins
    service = XmlService(sample_xml)
    service.get_images()[0]["xml"].set("hidden", "True")
    real_open = builtins.open

    def open_without_create(path, mode="r", *args, **kwargs):
        if "x" in mode:
            raise PermissionError(13, "Permission denied")
        return real_open(path, mode, *args, **kwargs)
    monkeypatch.setattr(builtins, "open", open_without_create)

    service.save_xml_file(sample_xml)

    monkeypatch.undo()
    assert XmlService(sample_xml).get_images()[0]["hidden"] is True


def test_save_retries_a_move_that_is_refused_for_a_moment(sample_xml, monkeypatch):
    """Windows: a virus scanner holding the just-written temporary file makes
    the move fail with PermissionError until it lets go."""
    import core.services.XmlService as xml_service_module
    service = XmlService(sample_xml)
    service.get_images()[0]["xml"].set("hidden", "True")
    real_replace = os.replace
    attempts = []

    def replace_after_two_refusals(source, destination):
        attempts.append(source)
        if len(attempts) <= 2:
            raise PermissionError(13, "The process cannot access the file")
        return real_replace(source, destination)
    monkeypatch.setattr(xml_service_module, "_REPLACE_RETRY_DELAYS", (0.05, 0.1, 0.2, 0.4))
    monkeypatch.setattr(xml_service_module.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(os, "replace", replace_after_two_refusals)

    service.save_xml_file(sample_xml)

    assert len(attempts) == 3
    assert XmlService(sample_xml).get_images()[0]["hidden"] is True
    assert _folder_files(sample_xml.parent) == ["test.xml"]


@pytest.mark.parametrize("delays", [(), (0.05, 0.1)], ids=["no-retries", "retries-exhausted"])
def test_save_falls_back_to_writing_in_place_when_the_move_stays_refused(sample_xml, monkeypatch, delays):
    """A save that works the old way beats a refusal on every review change."""
    import core.services.XmlService as xml_service_module
    service = XmlService(sample_xml)
    service.get_images()[0]["xml"].set("hidden", "True")
    attempts = []

    def always_refused(source, destination):
        attempts.append(source)
        raise PermissionError(13, "The process cannot access the file")
    monkeypatch.setattr(xml_service_module, "_REPLACE_RETRY_DELAYS", delays)
    monkeypatch.setattr(xml_service_module.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(os, "replace", always_refused)

    service.save_xml_file(sample_xml)

    assert len(attempts) == len(delays) + 1
    assert XmlService(sample_xml).get_images()[0]["hidden"] is True
    assert _folder_files(sample_xml.parent) == ["test.xml"]


def test_a_move_that_fails_for_another_reason_is_not_retried(sample_xml, monkeypatch):
    import core.services.XmlService as xml_service_module
    before = sample_xml.read_bytes()
    service = XmlService(sample_xml)
    attempts = []

    def device_error(source, destination):
        attempts.append(source)
        raise OSError(5, "Input/output error")
    monkeypatch.setattr(xml_service_module, "_REPLACE_RETRY_DELAYS", (0.05, 0.1))
    monkeypatch.setattr(os, "replace", device_error)

    with pytest.raises(OSError):
        service.save_xml_file(sample_xml)

    assert len(attempts) == 1
    assert sample_xml.read_bytes() == before
    assert _folder_files(sample_xml.parent) == ["test.xml"]


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_save_keeps_the_results_file_permissions(sample_xml):
    os.chmod(sample_xml, 0o640)
    service = XmlService(sample_xml)

    service.save_xml_file(sample_xml)

    assert (os.stat(sample_xml).st_mode & 0o777) == 0o640


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_save_through_a_link_rewrites_the_real_file(sample_xml, tmp_path):
    link = tmp_path / "link.xml"
    os.symlink(sample_xml, link)
    service = XmlService(link)
    service.get_images()[0]["xml"].set("hidden", "True")

    service.save_xml_file(link)

    assert os.path.islink(link)
    assert XmlService(sample_xml).get_images()[0]["hidden"] is True


# ---------------------------------------------------------------------------
# user_created: which AOIs the reviewer drew (and may delete)
# ---------------------------------------------------------------------------

def _aoi_file(tmp_path, aoi_elements):
    path = tmp_path / "aois.xml"
    path.write_text(f'<data><images><image path="a.jpg">{aoi_elements}</image></images></data>')
    return path


def _user_created_flags(path):
    return [aoi["user_created"] for aoi in XmlService(path).get_images()[0]["areas_of_interest"]]


def test_a_detection_without_stored_pixels_is_not_user_created(tmp_path):
    """Detections over 100 pixels are saved without 'detected_pixels'; the
    viewer used to take that absence as "hand-drawn" and offer to delete them."""
    service = XmlService()
    service.add_image_to_xml({"path": "a.jpg", "aois": [
        {"center": (30, 20), "radius": 8, "area": 60.0, "detected_pixels": [(10 + i, 20) for i in range(60)]},
        {"center": (30, 25), "radius": 14, "area": 400.0,
         "detected_pixels": [(10 + i % 40, 20 + i // 40) for i in range(400)]},
    ]})
    path = tmp_path / "detections.xml"
    service.save_xml_file(path)

    aois = XmlService(path).get_images()[0]["areas_of_interest"]

    assert "detected_pixels" in aois[0] and "detected_pixels" not in aois[1]
    assert [aoi["user_created"] for aoi in aois] == [False, False]


def test_a_hand_drawn_aoi_is_user_created(tmp_path):
    """Current format: the viewer writes user_created="True"."""
    path = _aoi_file(tmp_path, '<area_of_interest center="(5, 5)" radius="3" area="18.8" user_created="True"/>')

    assert _user_created_flags(path) == [True]


def test_a_hand_drawn_aoi_without_the_flag_is_still_user_created(tmp_path):
    """Read-compatibility: without the attribute, the element name the viewer
    gives a hand-drawn AOI (<area_of_interest>) identifies it; the analysis
    writes <areas_of_interest>."""
    path = _aoi_file(
        tmp_path,
        '<area_of_interest center="(5, 5)" radius="3" area="18.8"/>'
        '<areas_of_interest center="(9, 9)" radius="14" area="400.0"/>')

    assert _user_created_flags(path) == [True, False]


def test_the_flag_wins_over_the_element_name(tmp_path):
    path = _aoi_file(
        tmp_path,
        '<area_of_interest center="(5, 5)" radius="3" area="18.8" user_created="False"/>'
        '<areas_of_interest center="(9, 9)" radius="14" area="400.0" user_created="True"/>')

    assert _user_created_flags(path) == [False, True]


def test_an_aoi_drawn_in_the_viewer_reloads_as_user_created(tmp_path):
    """End to end over the real writer: draw, save, reopen."""
    from unittest.mock import MagicMock, patch
    import numpy as np

    path = _aoi_file(tmp_path, '<areas_of_interest center="(9, 9)" radius="14" area="400.0" number="1"/>')
    service = XmlService(path)
    viewer = MagicMock()
    viewer.images = service.get_images()
    viewer.current_image = 0
    viewer.current_image_array = np.zeros((100, 100, 3), dtype=np.uint8)
    viewer.save_results = lambda operation, notify=True: service.save_xml_file(path) or True
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        AOIController(viewer).create_aoi_from_circle(50, 50, 10)

    assert _user_created_flags(path) == [False, True]


# ---------------------------------------------------------------------------
# Settings fidelity: zero/False values, run status, batch-run settings
# ---------------------------------------------------------------------------

def test_zero_and_false_settings_are_written_as_themselves(tmp_path):
    """Regression: every falsy value was written as "", so a stored 0 or
    False could not be told from "not set" and a run could not be reproduced
    from its own results file."""
    service = XmlService()
    service.add_settings_to_xml(
        max_area=0, aoi_radius=0, thermal=False, hist_ref_path=None, kmeans_clusters=None,
        options={'minTemp': 0, 'maxTemp': 35.5, 'expand': False, 'name': '', 'unset': None})
    path = tmp_path / "ADIAT_Data.xml"
    service.save_xml_file(path)

    attributes, options = XmlService(path).get_raw_settings()
    assert attributes['max_area'] == "0"
    assert attributes['aoi_radius'] == "0"
    assert attributes['thermal'] == "False"
    # None is still "not set".
    assert attributes['hist_ref_path'] == ""
    assert attributes['kmeans_clusters'] == ""
    assert options == {'minTemp': "0", 'maxTemp': "35.5", 'expand': "False", 'name': "", 'unset': ""}

    settings, _ = XmlService(path).get_settings()
    assert settings['max_area'] == 0
    assert settings['aoi_radius'] == 0
    assert settings['thermal'] == "False"
    assert settings['hist_ref_path'] == ""
    assert settings['kmeans_clusters'] == 0
    assert settings['options']['minTemp'] == "0"


def test_setting_text():
    assert XmlService.setting_text(None) == ""
    assert XmlService.setting_text(0) == "0"
    assert XmlService.setting_text(False) == "False"
    assert XmlService.setting_text(0.0) == "0.0"
    assert XmlService.setting_text("") == ""
    assert XmlService.setting_text((1, 2)) == "(1, 2)"


def test_settings_written_by_older_builds_still_load(tmp_path):
    """Backward compatibility: files that stored falsy values as "" and carry
    none of the newer attributes load exactly as they always did."""
    path = tmp_path / "legacy.xml"
    path.write_text(
        '<data><settings input_dir="/in" output_dir="/out" identifier_color="(0, 255, 0)" aoi_radius="" '
        'algorithm="ThermalRange" thermal="" num_processes="4" min_area="10" max_area="" hist_ref_path="" '
        'kmeans_clusters=""><options><option name="minTemp" value=""/><option name="maxTemp" value="40"/>'
        '</options></settings><images/></data>')

    service = XmlService(str(path))
    settings, image_count = service.get_settings()

    assert image_count == 0
    assert settings['max_area'] == 0
    assert settings['aoi_radius'] == 0
    assert settings['kmeans_clusters'] == 0
    assert settings['thermal'] == ""
    assert settings['options'] == {'minTemp': "", 'maxTemp': "40"}
    # Keys for attributes the file never recorded are absent, not defaulted.
    for key in ('processing_resolution', 'max_aois', 'batch_input_dir', 'batch_output_dir'):
        assert key not in settings
    assert service.get_run_status() is None


def test_newer_settings_round_trip(tmp_path):
    service = XmlService()
    service.add_settings_to_xml(
        algorithm='ColorRange', processing_resolution=0.5, max_aois=250,
        batch_input_dir='/mission/imagery', batch_output_dir='/mission/results')
    path = tmp_path / "ADIAT_Data.xml"
    service.save_xml_file(path)

    settings, _ = XmlService(path).get_settings()
    assert settings['processing_resolution'] == 0.5
    assert settings['max_aois'] == 250
    assert settings['batch_input_dir'] == '/mission/imagery'
    assert settings['batch_output_dir'] == '/mission/results'


def test_unusable_newer_settings_are_ignored(tmp_path):
    path = tmp_path / "odd.xml"
    path.write_text('<data><settings algorithm="ColorRange" processing_resolution="fast" max_aois="many" '
                    'batch_input_dir=""/><images/></data>')

    settings, _ = XmlService(str(path)).get_settings()

    for key in ('processing_resolution', 'max_aois', 'batch_input_dir', 'batch_output_dir'):
        assert key not in settings


def test_get_raw_settings_reports_what_the_file_holds(sample_xml):
    attributes, options = XmlService(sample_xml).get_raw_settings()

    assert attributes['algorithm'] == "some_algorithm"
    assert attributes['kmeans_clusters'] == "None"  # as stored, not defaulted
    assert 'aoi_radius' not in attributes            # never recorded in this file
    assert options == {'option1': "value1", 'option2': "value2"}


def test_get_raw_settings_without_settings_or_options(tmp_path):
    assert XmlService().get_raw_settings() == ({}, None)

    path = tmp_path / "no_options.xml"
    path.write_text('<data><settings algorithm="ColorRange"/><images/></data>')
    assert XmlService(str(path)).get_raw_settings() == ({'algorithm': "ColorRange"}, None)


def test_run_status_round_trips_through_save_reload(tmp_path):
    service = XmlService()
    assert service.get_run_status() is None

    service.set_run_status(cancelled=True, images_total=12, images_failed=3)
    assert service.get_run_status() == {'cancelled': True, 'images_total': 12, 'images_failed': 3}
    # Setting it again replaces the element rather than adding a second one.
    service.set_run_status(cancelled=False, images_total=12, images_failed=0)
    path = tmp_path / "ADIAT_Data.xml"
    service.save_xml_file(path)

    reloaded = XmlService(path)
    assert reloaded.get_run_status() == {'cancelled': False, 'images_total': 12, 'images_failed': 0}
    assert len(reloaded.xml.getroot().findall('run_status')) == 1
    # The status sits beside the images; it does not disturb reading them.
    assert reloaded.get_images() == []


def test_malformed_run_status_is_treated_as_unrecorded(tmp_path):
    path = tmp_path / "bad_status.xml"
    path.write_text('<data><settings algorithm="ColorRange"/><images/>'
                    '<run_status cancelled="False" images_total="lots" images_failed="0"/></data>')

    assert XmlService(str(path)).get_run_status() is None


def test_a_link_written_by_an_earlier_build_still_reads(tmp_path):
    """Earlier builds wrote one absolute path in a csv_path attribute."""
    csv_path = tmp_path / "flight" / "geotags.csv"
    csv_path.parent.mkdir()
    csv_path.write_text("x")
    xml_path = tmp_path / "ADIAT_Data.xml"
    xml_path.write_text(f'<data><images/><wingtra_geotags csv_path="{csv_path}" status="loaded"/></data>')

    link = XmlService(str(xml_path)).get_wingtra_geotags()

    assert link == {'csv_path': str(csv_path), 'csv_paths': [str(csv_path)], 'status': 'loaded'}


def test_several_csvs_are_linked_relative_to_the_results(tmp_path):
    """Stored relative, the link survives the results folder moving with its
    imagery; the first CSV still goes in csv_path for older builds."""
    import shutil

    results = tmp_path / "mission"
    (results / "flight1").mkdir(parents=True)
    (results / "flight2").mkdir()
    first = results / "flight1" / "g.csv"
    second = results / "flight2" / "g.csv"
    first.write_text("x")
    second.write_text("x")
    xml_path = results / "ADIAT_Data.xml"
    xml_path.write_text("<data><images/></data>")
    service = XmlService(str(xml_path))
    service.set_wingtra_geotags([str(first), str(second)], "loaded")
    service.save_xml_file(str(xml_path))

    text = xml_path.read_text()
    assert 'path="flight1/g.csv"' in text and 'path="flight2/g.csv"' in text
    assert f'csv_path="{first}"' in text

    moved = tmp_path / "moved"
    shutil.move(str(results), str(moved))
    link = XmlService(str(moved / "ADIAT_Data.xml")).get_wingtra_geotags()

    assert link['csv_paths'] == [str(moved / "flight1" / "g.csv"), str(moved / "flight2" / "g.csv")]
    assert link['csv_path'] == str(moved / "flight1" / "g.csv")


def test_a_relative_link_that_no_longer_resolves_falls_back_to_the_absolute_path(tmp_path):
    """Only the results file moved; the CSV stayed where it was."""
    csv_path = tmp_path / "flight" / "g.csv"
    csv_path.parent.mkdir()
    csv_path.write_text("x")
    results = tmp_path / "results"
    results.mkdir()
    xml_path = results / "ADIAT_Data.xml"
    xml_path.write_text("<data><images/></data>")
    service = XmlService(str(xml_path))
    service.set_wingtra_geotags([str(csv_path)], "loaded")
    service.save_xml_file(str(xml_path))

    elsewhere = tmp_path / "elsewhere" / "deeper"
    elsewhere.mkdir(parents=True)
    os.replace(str(xml_path), str(elsewhere / "ADIAT_Data.xml"))

    link = XmlService(str(elsewhere / "ADIAT_Data.xml")).get_wingtra_geotags()

    assert link['csv_paths'] == [str(csv_path)]


def test_an_already_relative_link_is_stored_verbatim(tmp_path):
    """Export bundles store paths relative to the bundled XML."""
    xml_path = tmp_path / "ADIAT_Data.xml"
    xml_path.write_text("<data><images/></data>")
    (tmp_path / "geotags").mkdir()
    (tmp_path / "geotags" / "g.csv").write_text("x")
    service = XmlService(str(xml_path))

    service.set_wingtra_geotags(["geotags\\g.csv"], "loaded", relative=False)

    assert service.xml.getroot().find('wingtra_geotags/csv').get('path') == "geotags/g.csv"
    assert service.get_wingtra_geotags()['csv_paths'] == [str(tmp_path / "geotags" / "g.csv")]


def test_a_decline_stores_no_paths(tmp_path):
    xml_path = tmp_path / "ADIAT_Data.xml"
    xml_path.write_text("<data><images/></data>")
    service = XmlService(str(xml_path))

    service.set_wingtra_geotags([], "declined")

    assert service.get_wingtra_geotags() == {'csv_path': '', 'csv_paths': [], 'status': 'declined'}


@pytest.mark.parametrize('written, expected', [
    ("True", True),
    ("False", False),
    (None, None),     # results written before the attribute existed
])
def test_recursive_setting_round_trip(tmp_path, written, expected):
    """The viewer lists source captures the way the analysis collected them,
    so whether it searched subfolders survives a save/reload; an absent
    value stays distinguishable from False."""
    service = XmlService()
    settings = {'input_dir': str(tmp_path)}
    if written is not None:
        settings['recursive'] = written
    service.add_settings_to_xml(**settings)
    path = str(tmp_path / "ADIAT_Data.xml")
    service.save_xml_file(path)
    loaded, _ = XmlService(path).get_settings()
    assert loaded['recursive'] is expected
