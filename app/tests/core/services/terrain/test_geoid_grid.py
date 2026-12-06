"""GeoidGrid: the EGM96 undulation without PROJ, for code off the UI thread.

What matters:

* it answers what GeoidService (PROJ) answers, everywhere - the two read
  the same bundled grid, and a worker's AGL must not differ from the UI
  thread's by the choice of reader;
* it never touches PROJ, so it is safe beside the UI thread's own PROJ use;
* it is safe to call from several threads at once;
* without the grid it answers None, as GeoidService does, rather than 0.
"""

import ast
import inspect
import json
import os
import random
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from core.services.terrain import GeoidGrid
from core.services.terrain.GeoidService import GeoidService


@pytest.fixture(scope="module")
def proj():
    service = GeoidService()
    if service.get_undulation(51.5074, -0.1278, offline_only=True) is None:
        pytest.skip("PROJ cannot read the bundled EGM96 grid here")
    return service


def _points():
    rnd = random.Random(20261206)
    points = [(rnd.uniform(-89.9, 89.9), rnd.uniform(-180.0, 180.0)) for _ in range(500)]
    # Grid edges: the dateline either side, the poles' last rows, a node.
    points += [(0.0, 179.99), (0.0, -179.99), (45.0, 180.0), (45.0, -180.0),
               (89.9, 10.0), (-89.9, 10.0), (12.5, 0.0), (90.0, 0.0), (-90.0, 0.0)]
    return points


def test_it_answers_what_proj_answers(proj):
    worst = max(abs(GeoidGrid.get_undulation(lat, lon) - proj.get_undulation(lat, lon, offline_only=True))
                for lat, lon in _points())

    assert worst < 1e-6


def test_the_georgetown_separation():
    """The ~26-27 m the 2026-06-10 flights disagreed with the DEM by."""
    assert GeoidGrid.get_undulation(30.6, -97.7) == pytest.approx(-27.02, abs=0.01)


def test_longitude_wraps():
    assert GeoidGrid.get_undulation(30.0, 263.0) == pytest.approx(GeoidGrid.get_undulation(30.0, -97.0))
    assert GeoidGrid.get_undulation(30.0, -457.0) == pytest.approx(GeoidGrid.get_undulation(30.0, -97.0))


@pytest.mark.parametrize('lat, lon', [(90.5, 0.0), (-91.0, 0.0), (float('nan'), 0.0),
                                      (0.0, float('inf')), (None, 0.0), ('north', 0.0)])
def test_a_bad_coordinate_has_no_answer(lat, lon):
    assert GeoidGrid.get_undulation(lat, lon) is None


def test_it_never_imports_pyproj():
    tree = ast.parse(inspect.getsource(GeoidGrid))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split('.')[0])
            imported.update(f"{node.module}.{alias.name}" for alias in node.names)

    assert 'pyproj' not in imported
    assert not any('GeoidService' in name or name.endswith('.terrain.TerrainService')
                   for name in imported)


def test_threads_read_it_at_once(monkeypatch):
    # From a cold start, so the first read races too.
    monkeypatch.setattr(GeoidGrid, '_loaded', False)
    monkeypatch.setattr(GeoidGrid, '_grid', None)
    points = _points()[:100]
    results = {}
    start = threading.Barrier(6)

    def read(index):
        start.wait()
        results[index] = [GeoidGrid.get_undulation(lat, lon) for lat, lon in points]

    threads = [threading.Thread(target=read, args=(i,)) for i in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)

    assert len(results) == 6
    assert all(values == results[0] for values in results.values())
    assert None not in results[0]


def test_without_the_grid_there_is_no_answer(monkeypatch, tmp_path):
    monkeypatch.setattr(GeoidGrid, '_loaded', False)
    monkeypatch.setattr(GeoidGrid, '_grid', None)
    monkeypatch.setattr(GeoidGrid, 'bundled_grid_dir', lambda: tmp_path)

    assert GeoidGrid.get_undulation(30.0, -97.0) is None
    assert GeoidGrid.is_available() is False


def test_proj_and_the_grid_read_the_same_file():
    assert GeoidService._bundled_grid_dir() == GeoidGrid.bundled_grid_dir()
    assert (GeoidGrid.bundled_grid_dir() / GeoidGrid.GRID_FILE).is_file()


_LOADED_CODECS = """
import importlib.machinery, json, sys
from core.services.terrain import GeoidGrid
value = GeoidGrid.get_undulation(38.9072, -77.0369)
suffixes = tuple(importlib.machinery.EXTENSION_SUFFIXES)
print(json.dumps({
    'value': value,
    'modules': sorted(name for name, module in list(sys.modules.items())
                      if name.startswith('imagecodecs.')
                      and str(getattr(module, '__file__', '') or '').endswith(suffixes)),
}))
"""


def _spec_hidden_imports(spec_path):
    """The imagecodecs list app.spec declares, and whether the build uses it."""
    tree = ast.parse(spec_path.read_text(encoding='utf-8'))
    declared, used = None, False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        names = [target.id for target in node.targets if isinstance(target, ast.Name)]
        if 'imagecodecs_hiddenimports' in names:
            declared = ast.literal_eval(node.value)
        if 'common_hiddenimports' in names:
            used = any(isinstance(n, ast.Name) and n.id == 'imagecodecs_hiddenimports'
                       for n in ast.walk(node.value))
    return declared, used


def test_the_frozen_build_bundles_the_codecs_a_grid_read_loads():
    """imagecodecs imports its codecs by name, so PyInstaller cannot see them.

    app.spec lists them by hand. Read the grid in a fresh interpreter, see
    which codec extension modules that pulled in, and require every one of
    them in the spec - an imagecodecs upgrade that moves a codec fails here
    rather than as a frozen build whose Wingtra AGL lost its geoid.
    """
    pytest.importorskip('imagecodecs')
    app_dir = Path(GeoidGrid.__file__).resolve().parents[3]
    env = dict(os.environ, PYTHONPATH=str(app_dir))
    run = subprocess.run([sys.executable, '-c', _LOADED_CODECS], cwd=app_dir, env=env,
                         capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    loaded = json.loads(run.stdout.strip().splitlines()[-1])
    assert loaded['value'] is not None, "the grid read failed, so nothing was learned"

    declared, used = _spec_hidden_imports(app_dir.parent / 'app.spec')
    assert declared is not None, "app.spec no longer declares imagecodecs_hiddenimports"
    assert used, "imagecodecs_hiddenimports is not part of common_hiddenimports"
    assert set(loaded['modules']) <= set(declared), sorted(set(loaded['modules']) - set(declared))
