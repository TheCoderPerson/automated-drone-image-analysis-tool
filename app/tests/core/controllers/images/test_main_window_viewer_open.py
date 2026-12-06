"""Tests for how MainWindow opens (and replaces) the results viewer.

The methods are exercised unbound on a stand-in so no MainWindow or Viewer has
to be built: what matters is which viewer ends up referenced and shown.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtWidgets import QApplication

from core.controllers.images.MainWindow import MainWindow

_VIEWER = "core.controllers.images.MainWindow.Viewer"


@pytest.fixture
def window(tmp_path):
    """Stand-in MainWindow pointing at an existing results file."""
    results = tmp_path / "ADIAT_Data.xml"
    results.write_text("<data><settings/><images/></data>")
    return SimpleNamespace(
        _view_results_mode='results',
        results_path=str(results),
        viewer=None,
        settings_service=MagicMock(),
        logger=MagicMock(),
        tr=lambda text: text,
        _show_error=MagicMock(),
        _recovery_session=None,
    )


@pytest.fixture(autouse=True)
def _no_leftover_override_cursor(app):
    yield
    while QApplication.overrideCursor() is not None:
        QApplication.restoreOverrideCursor()


def _open(window, how):
    if how == 'button':
        MainWindow._viewResultsButton_clicked(window)
    else:
        MainWindow._open_viewer_from_path(window, window.results_path)


@pytest.mark.parametrize("how", ['button', 'path'])
def test_a_viewer_that_refuses_to_close_is_not_replaced(window, how):
    """The open viewer holds review changes it could not save and the user
    chose to keep it. Replacing it would delete it while its threads run."""
    old_viewer = MagicMock()
    old_viewer.close.return_value = False
    window.viewer = old_viewer

    with patch(_VIEWER) as viewer_cls:
        _open(window, how)

    viewer_cls.assert_not_called()
    assert window.viewer is old_viewer
    assert QApplication.overrideCursor() is None


@pytest.mark.parametrize("how", ['button', 'path'])
def test_an_open_viewer_is_closed_before_it_is_replaced(window, how):
    old_viewer = MagicMock()
    old_viewer.close.return_value = True
    window.viewer = old_viewer

    with patch(_VIEWER) as viewer_cls:
        _open(window, how)

    old_viewer.close.assert_called_once()
    assert window.viewer is viewer_cls.return_value
    viewer_cls.return_value.show.assert_called_once()
    assert QApplication.overrideCursor() is None
