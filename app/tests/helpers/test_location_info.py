import pytest
import piexif
import utm
from unittest.mock import patch, MagicMock
from PIL import Image, UnidentifiedImageError
from app.helpers.LocationInfo import LocationInfo


@pytest.fixture
def example_image_path(testData):
    """Absolute path, via the shared testData fixture - a hardcoded
    "app/tests/data/..." relative string only resolves when pytest runs from
    the repo root."""
    return testData['EXIF_Input_Path']


@pytest.fixture
def example_gps_data():
    return {
        'GPS': {
            piexif.GPSIFD.GPSLatitude: [(37, 1), (48, 1), (20, 1)],
            piexif.GPSIFD.GPSLatitudeRef: b'N',
            piexif.GPSIFD.GPSLongitude: [(122, 1), (25, 1), (20, 1)],
            piexif.GPSIFD.GPSLongitudeRef: b'W'
        }
    }


def test_get_gps_jpg(example_image_path, example_gps_data):
    # Simulate a valid JPEG file via PIL
    with patch("PIL.Image.open") as mock_open, \
            patch("piexif.load", return_value=example_gps_data):

        mock_img = MagicMock()
        mock_img.format = "JPEG"
        mock_open.return_value.__enter__.return_value = mock_img

        result = LocationInfo.get_gps(full_path=example_image_path)
        assert result == {'latitude': 37.805556, 'longitude': -122.422222}


def test_get_gps_non_jpg(example_image_path):
    # Simulate a non-JPEG image (e.g., PNG)
    with patch("PIL.Image.open") as mock_open:
        mock_img = MagicMock()
        mock_img.format = "PNG"
        mock_open.return_value.__enter__.return_value = mock_img

        result = LocationInfo.get_gps(full_path=example_image_path)
        assert result == {}


def test_convert_degrees_to_utm():
    lat, lng = 37.805556, -122.422222
    result = LocationInfo.convert_degrees_to_utm(lat, lng)
    utm_coordinates = utm.from_latlon(lat, lng)
    expected = {
        'easting': utm_coordinates[0],
        'northing': utm_coordinates[1],
        'zone_number': utm_coordinates[2],
        'zone_letter': utm_coordinates[3]
    }
    assert result['easting'] == pytest.approx(expected['easting'], rel=1e-5)
    assert result['northing'] == pytest.approx(expected['northing'], rel=1e-5)
    assert result['zone_number'] == expected['zone_number']
    assert result['zone_letter'] == expected['zone_letter']


def test_convert_decimal_to_dms():
    lat, lng = 37.805556, -122.422222
    result = LocationInfo.convert_decimal_to_dms(lat, lng)
    expected = {
        'latitude': {'degrees': 37, 'minutes': 48, 'seconds': 20.0, 'reference': 'N'},
        'longitude': {'degrees': 122, 'minutes': 25, 'seconds': 20.0, 'reference': 'W'}
    }
    assert result == expected


def test__convert_to_degrees():
    value = [(37, 1), (48, 1), (20, 1)]
    result = LocationInfo._convert_to_degrees(value)
    assert result == pytest.approx(37.805556, rel=1e-6)


# ---------------------------------------------------------------------------
# format_coordinates: the PositionFormat preference
#
# The viewer holds the preference as its stored key. The formatter used to
# know only its own names ('Decimal Degrees', ...), so every key fell through
# to decimal degrees. Expected strings are written out by hand.
# ---------------------------------------------------------------------------

SF = (37.7749, -122.4194)
SF_TEXT = {
    'Lat/Long - Decimal Degrees': '37.774900, -122.419400',
    'Lat/Long - Degrees, Minutes, Seconds': '37°46\'29.64"N 122°25\'9.84"W',
    'UTM': '10S 551130.77 4180998.88',
}


@pytest.mark.parametrize('key', sorted(SF_TEXT))
def test_format_coordinates_follows_each_position_format_key(key):
    assert LocationInfo.format_coordinates(*SF, key) == SF_TEXT[key]


@pytest.mark.parametrize('label, key', [
    ('Lat/Lon - Grados decimales', 'Lat/Long - Decimal Degrees'),
    ('Lat/Lon - Grados, minutos, segundos', 'Lat/Long - Degrees, Minutes, Seconds'),
    ('Lat/Long - Gradi, Minuti, Secondi', 'Lat/Long - Degrees, Minutes, Seconds'),
    ('Lat/Long - graden, minuten, seconden', 'Lat/Long - Degrees, Minutes, Seconds'),
])
def test_format_coordinates_reads_a_label_older_builds_stored(label, key):
    """Before PositionFormat was stored by key, a translated UI stored its label."""
    assert LocationInfo.format_coordinates(*SF, label) == SF_TEXT[key]


@pytest.mark.parametrize('name, expected', [
    ('Decimal Degrees', '37.774900, -122.419400'),
    ('Degrees Minutes Seconds', '37°46\'29.64"N 122°25\'9.84"W'),
    ('Degrees Decimal Minutes', "37°46.4940'N, 122°25.1640'W"),
])
def test_format_coordinates_keeps_its_original_names(name, expected):
    assert LocationInfo.format_coordinates(*SF, name) == expected


@pytest.mark.parametrize('format_type', [None, '', 'MGRS', 42])
def test_format_coordinates_falls_back_to_decimal_degrees(format_type):
    assert LocationInfo.format_coordinates(*SF, format_type) == '37.774900, -122.419400'


def test_format_coordinates_defaults_to_decimal_degrees():
    assert LocationInfo.format_coordinates(*SF) == '37.774900, -122.419400'


def test_format_coordinates_southern_and_eastern_hemispheres():
    sydney = (-33.8688, 151.2093)
    assert LocationInfo.format_coordinates(*sydney, 'Lat/Long - Degrees, Minutes, Seconds') == \
        '33°52\'7.68"S 151°12\'33.48"E'
    assert LocationInfo.format_coordinates(*sydney, 'UTM') == '56H 334368.63 6250948.35'


def test_format_coordinates_utm_outside_its_band_shows_decimal_degrees():
    """UTM stops at 84°N / 80°S; the readout must still show the position."""
    assert LocationInfo.format_coordinates(85.0, 10.0, 'UTM') == '85.000000, 10.000000'


def test_seconds_that_round_to_sixty_carry_into_the_minute():
    """46'59.996" rounds to 47'00.00", never to 46'60.00"."""
    lat = 37 + 46 / 60 + 59.996 / 3600

    dms = LocationInfo.convert_decimal_to_dms(lat, -122.4194)

    assert dms['latitude'] == {'degrees': 37, 'minutes': 47, 'seconds': 0.0, 'reference': 'N'}
    assert LocationInfo.format_coordinates(lat, -122.4194, 'Lat/Long - Degrees, Minutes, Seconds') \
        .startswith('37°47\'0.00"N ')


def test_seconds_carry_through_the_degree():
    lat = 37 + 59 / 60 + 59.999 / 3600

    assert LocationInfo.convert_decimal_to_dms(lat, 0.0)['latitude'] == \
        {'degrees': 38, 'minutes': 0, 'seconds': 0.0, 'reference': 'N'}
