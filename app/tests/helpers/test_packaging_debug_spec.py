"""The debug build is the release build with a console window.

app_debug.spec used to carry its own bundle lists and drifted: no tzdata or
timezonefinder (WALDO clock correction, the shadow time fallback), no EGM96
geoid grid, none of the importlib-loaded algorithm modules, and two pickles
that no longer exist, so it could not even build. It now runs app.spec; these
tests execute both specs against stand-ins for PyInstaller's globals and
compare what each would bundle.
"""

import os
import platform
import sys
import types

import pytest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))


class _Recorder:
    def __init__(self, kind, calls):
        self.kind, self.calls = kind, calls

    def __call__(self, *args, **kwargs):
        record = types.SimpleNamespace(kind=self.kind, args=args, kwargs=kwargs,
                                       pure=[], zipped_data=[], scripts=[], binaries=[],
                                       zipfiles=[], datas=list(kwargs.get('datas', [])))
        self.calls.append(record)
        return record


def _run_spec(name, monkeypatch, system):
    hooks = types.ModuleType('PyInstaller.utils.hooks')
    hooks.collect_data_files = lambda package: [(f'<{package}-data>', package)]
    hooks.collect_submodules = lambda package: [f'{package}.<sub>']
    for module_name in ('PyInstaller', 'PyInstaller.utils'):
        monkeypatch.setitem(sys.modules, module_name, types.ModuleType(module_name))
    monkeypatch.setitem(sys.modules, 'PyInstaller.utils.hooks', hooks)
    monkeypatch.setattr(platform, 'system', lambda: system)
    # The release spec stamps the build from git; keep the test off the tree.
    import subprocess
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: types.SimpleNamespace(returncode=1, stdout=''))

    calls = []
    path = os.path.join(REPO_ROOT, name)
    namespace = {'__file__': path, 'SPECPATH': REPO_ROOT, 'SPEC': path,
                 '__name__': '__main__'}
    for kind in ('Analysis', 'PYZ', 'EXE', 'COLLECT', 'BUNDLE'):
        namespace[kind] = _Recorder(kind, calls)
    with open(path, encoding='utf-8') as handle:
        exec(compile(handle.read(), path, 'exec'), namespace)
    return {kind: [c for c in calls if c.kind == kind] for kind in
            ('Analysis', 'PYZ', 'EXE', 'COLLECT', 'BUNDLE')}


@pytest.mark.parametrize('system', ['Windows', 'Darwin'])
def test_debug_build_bundles_exactly_what_the_release_does(monkeypatch, system):
    release = _run_spec('app.spec', monkeypatch, system)
    debug = _run_spec('app_debug.spec', monkeypatch, system)

    (rel_a,), (dbg_a,) = release['Analysis'], debug['Analysis']
    assert dbg_a.kwargs['datas'] == rel_a.kwargs['datas']
    assert dbg_a.kwargs['hiddenimports'] == rel_a.kwargs['hiddenimports']
    assert dbg_a.kwargs['binaries'] == rel_a.kwargs['binaries']
    # The items the hand-kept copy had lost.
    assert ('<tzdata-data>', 'tzdata') in dbg_a.kwargs['datas']
    assert 'timezonefinder' in dbg_a.kwargs['hiddenimports']
    assert any('egm96' in src for src, _dest in dbg_a.kwargs['datas'])
    assert not any(src.endswith('.pkl') and 'drones' in src for src, _dest in dbg_a.kwargs['datas'])

    (rel_exe,), (dbg_exe,) = release['EXE'], debug['EXE']
    assert (rel_exe.kwargs['name'], rel_exe.kwargs['console']) == ('ADIAT', False)
    assert (dbg_exe.kwargs['name'], dbg_exe.kwargs['console']) == ('ADIAT_Debug', True)
    assert debug['COLLECT'][0].kwargs['name'] == 'ADIAT_Debug'
    assert len(release['BUNDLE']) == 1 and debug['BUNDLE'] == []
