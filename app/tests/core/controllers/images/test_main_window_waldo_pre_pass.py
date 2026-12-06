"""#15: the WALDO pre-pass runs when analysis starts, before any worker reads
the images.

Regression: it ran only when the viewer opened the results, so an algorithm
that sizes objects from GSD found no altitude on a WALDO folder's first
analysis (and batch runs never stamped at all).
"""

import importlib
from types import SimpleNamespace
from unittest.mock import MagicMock

from core.services.waldo import WaldoProcessResult

mw_module = importlib.import_module("core.controllers.images.MainWindow")
MainWindow = mw_module.MainWindow
prepass_module = importlib.import_module("core.controllers.images.viewer.WaldoPrePassController")


def _prepare(mw, monkeypatch, tmp_path, order, batch, batch_confirmed=True):
    monkeypatch.setattr(mw, '_run_waldo_pre_pass', lambda i, o: order.append(('prepass', i, o)))
    monkeypatch.setattr(mw.algorithmWidget, 'validate', lambda: None)
    monkeypatch.setattr(mw_module, 'AnalyzeService',
                        lambda *a, **k: order.append(('analyze',)) or MagicMock())
    monkeypatch.setattr(mw_module, 'QThread', MagicMock)
    monkeypatch.setattr(mw, '_start_terrain_acquisition', lambda *a, **k: None)
    # Survey + resume confirmation: returns the service, or None when the
    # operator declines (or there is nothing to analyze).
    monkeypatch.setattr(mw, '_prepare_batch_service',
                        lambda *a, **k: MagicMock() if batch_confirmed else None)
    monkeypatch.setattr(mw, '_start_batch_processing', lambda *a, **k: order.append(('batch',)))
    mw.batchModeCheckbox.setChecked(batch)
    mw.inputFolderLine.setText(str(tmp_path / "in"))
    mw.outputFolderLine.setText(str(tmp_path / "out"))


def test_single_run_stamps_before_the_analysis_starts(main_window, monkeypatch, tmp_path):
    order = []
    _prepare(main_window, monkeypatch, tmp_path, order, batch=False)
    main_window._startButton_clicked()
    assert order == [('prepass', str(tmp_path / "in"), str(tmp_path / "out")), ('analyze',)]


def test_batch_run_stamps_before_the_batches_start(main_window, monkeypatch, tmp_path):
    order = []
    _prepare(main_window, monkeypatch, tmp_path, order, batch=True)
    main_window._startButton_clicked()
    assert [step[0] for step in order] == ['prepass', 'batch']


def test_a_declined_batch_does_not_stamp_the_input(main_window, monkeypatch, tmp_path):
    """Stamping rewrites the image files, so a run the operator backs out of
    at the earlier-results prompt must not reach the pre-pass."""
    order = []
    _prepare(main_window, monkeypatch, tmp_path, order, batch=True, batch_confirmed=False)
    main_window._startButton_clicked()
    assert order == []


def _fake_window():
    lines = []
    return SimpleNamespace(logger=MagicMock(), _add_log_entry=lines.append,
                           tr=lambda text: text), lines


def test_pre_pass_outcome_is_reported_in_the_log(monkeypatch, tmp_path):
    calls = []

    def run_for_input_folder(self, input_dir, recursive=True, exclude_roots=()):
        calls.append((input_dir, recursive, tuple(exclude_roots)))
        return WaldoProcessResult(processed=7, errors=[("0_a.jpg", "no DEM")], cancelled=True)

    monkeypatch.setattr(prepass_module.WaldoPrePassController, 'run_for_input_folder', run_for_input_folder)
    window, lines = _fake_window()
    MainWindow._run_waldo_pre_pass(window, str(tmp_path / "in"), str(tmp_path / "out"))
    assert calls == [(str(tmp_path / "in"), True, (str(tmp_path / "out"),))]
    assert any("7 image(s)" in line for line in lines)
    assert any("1 image(s)" in line for line in lines)
    assert any("cancelled" in line for line in lines)


def test_no_waldo_input_logs_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(prepass_module.WaldoPrePassController, 'run_for_input_folder',
                        lambda self, *a, **k: None)
    window, lines = _fake_window()
    MainWindow._run_waldo_pre_pass(window, str(tmp_path), str(tmp_path / "out"))
    assert lines == []


def test_a_failing_pre_pass_never_blocks_the_analysis(monkeypatch, tmp_path):
    def boom(self, *a, **k):
        raise RuntimeError("disk gone")

    monkeypatch.setattr(prepass_module.WaldoPrePassController, 'run_for_input_folder', boom)
    window, lines = _fake_window()
    MainWindow._run_waldo_pre_pass(window, str(tmp_path), "")
    assert lines == []
    assert "disk gone" in window.logger.warning.call_args[0][0]
