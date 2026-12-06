# -*- mode: python -*-
# ADIAT debug build: the release bundle (app.spec) with a console window,
# named ADIAT_Debug. Build with:  python -m PyInstaller -y app_debug.spec
#
# It used to carry its own copy of the bundle lists, which drifted: it
# omitted tzdata/timezonefinder (WALDO clock correction and the shadow
# time fallback), the EGM96 geoid grid, the dynamically imported
# algorithm modules, and still listed drones.pkl/xmp.pkl, which no longer
# exist. Running app.spec keeps the two identical.
import os

ADIAT_DEBUG_BUILD = True
_release_spec = os.path.join(SPECPATH, 'app.spec')  # noqa: F821 (PyInstaller global)
with open(_release_spec, encoding='utf-8') as _spec_file:
    exec(compile(_spec_file.read(), _release_spec, 'exec'))
