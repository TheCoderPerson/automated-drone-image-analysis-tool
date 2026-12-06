"""Shared on-disk fixtures for WALDO tests: tiny real JPEGs with real EXIF.

Not a test module. Imported by the WALDO service, controller and dialog
tests that need files the real metadata readers and writers can open.
"""

from types import SimpleNamespace

import cv2
import numpy as np
import piexif

DRONE_DJI_NS = "http://www.dji.com/drone-dji/1.0/"
CANON_MAKE = b"Canon"
CANON_MODEL = b"Canon EOS 5DS R"


def rational(x, den=10000):
    return (int(round(x * den)), den)


def dms(v):
    v = abs(v)
    d = int(v)
    m = int((v - d) * 60)
    s = (v - d - m / 60) * 3600
    return ((d, 1), (m, 1), rational(s, 100))


def make_jpeg(path, lat, lon, h_ellipsoidal, when="2026:07:23 10:00:00",
              make=CANON_MAKE, model=CANON_MODEL, size=(48, 72)):
    """Write a small grey JPEG with camera, capture-time and GPS EXIF."""
    img = np.full((size[0], size[1], 3), 128, np.uint8)
    cv2.imwrite(str(path), img)
    zeroth = {}
    if make is not None:
        zeroth[piexif.ImageIFD.Make] = make
    if model is not None:
        zeroth[piexif.ImageIFD.Model] = model
    exif = {
        '0th': zeroth,
        'Exif': {piexif.ExifIFD.FocalLength: (50, 1),
                 piexif.ExifIFD.PixelXDimension: size[1],
                 piexif.ExifIFD.PixelYDimension: size[0],
                 piexif.ExifIFD.DateTimeOriginal: when.encode()},
        'GPS': {piexif.GPSIFD.GPSLatitudeRef: b"N" if lat >= 0 else b"S",
                piexif.GPSIFD.GPSLatitude: dms(lat),
                piexif.GPSIFD.GPSLongitudeRef: b"E" if lon >= 0 else b"W",
                piexif.GPSIFD.GPSLongitude: dms(lon),
                piexif.GPSIFD.GPSAltitudeRef: 0,
                piexif.GPSIFD.GPSAltitude: rational(h_ellipsoidal, 100)},
    }
    piexif.insert(piexif.dump(exif), str(path))
    return str(path)


def make_track(tmp_path, n=6, prefix="0_000_01_", lat0=39.0, lon0=-120.0,
               dlat=0.0005, h=1500.0, start_s=0, step_s=3, make=CANON_MAKE,
               subdir=None):
    """A straight northbound run of WALDO-named JPEGs, ``step_s`` apart."""
    folder = tmp_path if subdir is None else tmp_path / subdir
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for j in range(n):
        t = start_s + j * step_s
        hh, rem = divmod(10 * 3600 + t, 3600)
        mm, ss = divmod(rem, 60)
        paths.append(make_jpeg(
            folder / f"{prefix}{j:03d}.jpg", lat0 + j * dlat, lon0, h,
            when=f"2026:07:23 {hh:02d}:{mm:02d}:{ss:02d}", make=make))
    return paths


class FlatTerrain:
    """TerrainService stand-in: constant DEM elevation and geoid undulation."""
    enabled = True
    offline_only = False
    provider_id = "flat-test"

    def __init__(self, elev=1000.0, n=-30.0):
        self.elev, self.n = elev, n

    def warmup(self):
        pass

    def get_elevation(self, lat, lon, offline_only=False):
        return SimpleNamespace(source='terrain', elevation_m=self.elev, resolution_m=30.0)

    def get_geoid_undulation(self, lat, lon, offline_only=False):
        return self.n
