import math
import numpy as np
import cv2
import piexif
from PIL import Image, UnidentifiedImageError
import utm
from helpers.MetaDataHelper import MetaDataHelper
from helpers.PreferenceValues import PreferenceValues


class LocationInfo:
    """Provides functions to retrieve and convert locational data."""

    # The names format_coordinates took before it read the PositionFormat
    # setting. Kept so a caller still passing one gets what it asked for.
    _LEGACY_COORDINATE_FORMATS = {
        'Decimal Degrees': 'dd',
        'Degrees Minutes Seconds': 'dms',
        'Degrees Decimal Minutes': 'ddm',
    }

    @staticmethod
    def get_gps(full_path=None, exif_data=None):
        """
        Retrieve the GPS EXIF data stored in an image file.

        Args:
            full_path (str): The path to the image file.

        Returns:
            dict: Contains the decimal latitude and longitude values from the GPS data.
        """
        if full_path:
            try:
                with Image.open(full_path) as img:
                    if img.format != "JPEG":
                        return {}
            except (UnidentifiedImageError, OSError):
                return {}
            exif_dict = MetaDataHelper.get_exif_data_piexif(full_path)

        if exif_data:
            exif_dict = exif_data

        if not exif_dict or 'GPS' not in exif_dict or not exif_dict['GPS']:
            return {}

        try:
            latitude = exif_dict['GPS'][piexif.GPSIFD.GPSLatitude]
            latitude_ref = exif_dict['GPS'][piexif.GPSIFD.GPSLatitudeRef].decode('utf-8')
            longitude = exif_dict['GPS'][piexif.GPSIFD.GPSLongitude]
            longitude_ref = exif_dict['GPS'][piexif.GPSIFD.GPSLongitudeRef].decode('utf-8')

            lat_value = LocationInfo._convert_to_degrees(latitude)
            if latitude_ref != 'N':
                lat_value = -lat_value

            lon_value = LocationInfo._convert_to_degrees(longitude)
            if longitude_ref != 'E':
                lon_value = -lon_value

            return {'latitude': round(lat_value, 6), 'longitude': round(lon_value, 6)}

        except KeyError:
            return {}

    @staticmethod
    def convert_degrees_to_utm(lat, lng):
        """
        Convert decimal latitude and longitude values to UTM coordinates.

        Args:
            lat (float): The decimal latitude position.
            lng (float): The decimal longitude position.

        Returns:
            dict: Contains EASTING, NORTHING, ZONE_NUMBER, and ZONE_LETTER values representing the position in UTM.
        """
        utm_pos = utm.from_latlon(lat, lng)
        return {
            'easting': round(utm_pos[0], 2),
            'northing': round(utm_pos[1], 2),
            'zone_number': utm_pos[2],
            'zone_letter': utm_pos[3]
        }

    @staticmethod
    def convert_decimal_to_dms(lat, lng):
        """
        Convert decimal latitude and longitude values to degrees, minutes, seconds coordinates.

        Args:
            lat (float): The decimal latitude position.
            lng (float): The decimal longitude position.

        Returns:
            dict: Contains the degrees, minutes, and seconds values for latitude
                and longitude, including reference values.
        """
        degrees, minutes, seconds = LocationInfo._split_dms(lat)
        latitude = {
            'degrees': degrees,
            'minutes': minutes,
            'seconds': seconds,
            'reference': 'N' if lat >= 0 else 'S'
        }

        degrees, minutes, seconds = LocationInfo._split_dms(lng)
        longitude = {
            'degrees': degrees,
            'minutes': minutes,
            'seconds': seconds,
            'reference': 'E' if lng >= 0 else 'W'
        }

        return {'latitude': latitude, 'longitude': longitude}

    @staticmethod
    def _split_dms(value):
        """Degrees, minutes and seconds (to 2 decimals) of ``abs(value)``.

        The seconds are rounded before the value is split, so 59.996" carries
        into the next minute instead of printing as 60.0".
        """
        total = round(abs(value) * 3600, 2)
        minutes, seconds = divmod(total, 60)
        degrees, minutes = divmod(minutes, 60)
        return int(degrees), int(minutes), round(seconds, 2)

    @staticmethod
    def format_coordinates(lat, lon, format_type=None):
        """Format a position the way the PositionFormat preference asks.

        The one formatter for positions an operator reads: the status bar,
        AOI and cursor coordinates, their clipboard copies and the PDF report
        all use it, so one preference gives the same text everywhere.

        Args:
            lat (float): Latitude in decimal degrees.
            lon (float): Longitude in decimal degrees.
            format_type (str): The PositionFormat setting - one of the
                ``PreferenceValues.POSITION_FORMATS`` keys, or a label an
                older build stored for one - or one of this method's earlier
                names: 'Decimal Degrees', 'Degrees Minutes Seconds',
                'Degrees Decimal Minutes'. Anything else, None included,
                gives decimal degrees.

        Returns:
            str: For example
                - decimal degrees: "37.774900, -122.419400"
                - degrees, minutes, seconds: "37°46'29.64\"N 122°25'9.84\"W"
                - UTM: "10S 551130.77 4180998.88"
                - degrees, decimal minutes: "37°46.4940'N, 122°25.1640'W"
        """
        style = LocationInfo._coordinate_style(format_type)

        if style == 'dms':
            dms = LocationInfo.convert_decimal_to_dms(lat, lon)
            return ' '.join(
                f"{part['degrees']}°{part['minutes']}'{part['seconds']:.2f}\"{part['reference']}"
                for part in (dms['latitude'], dms['longitude']))

        if style == 'utm':
            try:
                position = LocationInfo.convert_degrees_to_utm(lat, lon)
            except ValueError:
                # UTM stops at 84 N / 80 S; beyond it, still show the position.
                return f"{lat:.6f}, {lon:.6f}"
            return (f"{position['zone_number']}{position['zone_letter']} "
                    f"{position['easting']:.2f} {position['northing']:.2f}")

        if style == 'ddm':
            lat_ddm = LocationInfo._format_decimal_to_ddm(lat, is_latitude=True)
            lon_ddm = LocationInfo._format_decimal_to_ddm(lon, is_latitude=False)
            return f"{lat_ddm}, {lon_ddm}"

        return f"{lat:.6f}, {lon:.6f}"

    @staticmethod
    def _coordinate_style(format_type):
        """'dd', 'dms', 'utm' or 'ddm' for any spelling of a coordinate format.

        The PositionFormat keys ('Lat/Long - Decimal Degrees', ...) are what
        the viewer holds. format_coordinates used to recognise only its own
        names, so every AOI and cursor coordinate came out in decimal degrees
        whatever the operator had chosen.
        """
        key = PreferenceValues.normalize_position_format(format_type)
        if key == PreferenceValues.POSITION_FORMAT_DMS:
            return 'dms'
        if key == PreferenceValues.POSITION_FORMAT_UTM:
            return 'utm'
        if key is not None:
            return 'dd'
        return LocationInfo._LEGACY_COORDINATE_FORMATS.get(format_type, 'dd')

    @staticmethod
    def _format_decimal_to_ddm(decimal, is_latitude):
        """
        Convert decimal degrees to DDM (Degrees Decimal Minutes) format string.

        Args:
            decimal (float): Decimal degrees
            is_latitude (bool): True for latitude, False for longitude

        Returns:
            str: String in DDM format (e.g., "37°7.4073'N")
        """
        direction = 'N' if decimal >= 0 and is_latitude else 'S' if is_latitude else 'E' if decimal >= 0 else 'W'
        decimal = abs(decimal)
        degrees = int(decimal)
        minutes = (decimal - degrees) * 60

        return f"{degrees}°{minutes:.4f}'{direction}"

    @staticmethod
    def haversine_m(lat1, lon1, lat2, lon2):
        """Great-circle distance between two points in meters."""
        r_earth = 6371000.0
        phi1 = math.radians(lat1)
        phi2 = math.radians(lat2)
        dphi = math.radians(lat2 - lat1)
        dlambda = math.radians(lon2 - lon1)
        a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
        return 2.0 * r_earth * math.asin(math.sqrt(a))

    @staticmethod
    def bearing(lat1, lon1, lat2, lon2):
        """Forward azimuth from point 1 to point 2, in degrees [0, 360)."""
        phi1 = math.radians(lat1)
        phi2 = math.radians(lat2)
        dlambda = math.radians(lon2 - lon1)
        x = math.sin(dlambda) * math.cos(phi2)
        y = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlambda)
        theta = math.atan2(x, y)
        return (math.degrees(theta) + 360.0) % 360.0

    @staticmethod
    def _convert_to_degrees(value):
        """
        Convert GPS coordinates stored in EXIF to degrees in float format.

        Args:
            value (exifread.utils.Ratio): The input value from the EXIF data.

        Returns:
            float: Decimal representation of the latitude or longitude.
        """
        d = float(value[0][0]) / float(value[0][1])
        m = float(value[1][0]) / float(value[1][1])
        s = float(value[2][0]) / float(value[2][1])

        return d + (m / 60.0) + (s / 3600.0)
