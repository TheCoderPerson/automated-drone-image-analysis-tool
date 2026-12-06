"""The altitude the Viewer hands the person-size reference tool.

The tool is gated on the GSD readout, and the readout takes its altitude from
``AltitudeController.get_effective_altitude_for_current_image``: the operator
override, else a Wingtra per-image AGL. These tests hold the Viewer to that
same answer for the dialog, and pin the ``custom_agl_altitude_ft`` attribute
the other viewer controllers read off the Viewer.

They replace tests of ``_refresh_current_gsd_service`` and
``_build_gsd_at_pixel_provider`` - per-pixel GSD plumbing the Viewer kept
"for the person-size tool" that the tool never read. Those tests passed while
the override the tool really used was being read from an attribute the Viewer
did not have, which is how an operator override that never reached the tool
got through CI. The plumbing is gone; the tests now sit on the live path.
"""

from unittest.mock import MagicMock

import pytest

from core.controllers.images.viewer.AltitudeController import AltitudeController
from core.controllers.images.viewer.Viewer import Viewer

FT_PER_M = 3.28084


class _ViewerStub:
    """The slice of Viewer under test, without building the window.

    Borrows the real methods and the real property, so the tests exercise
    Viewer's own code against a real AltitudeController.
    """

    _person_reference_agl_override = Viewer._person_reference_agl_override
    _current_person_reference_inputs = Viewer._current_person_reference_inputs
    _refresh_person_reference_dialog = Viewer._refresh_person_reference_dialog
    custom_agl_altitude_ft = Viewer.custom_agl_altitude_ft

    def __init__(self, image):
        self.images = [image]
        self.current_image = 0
        self.current_image_service = MagicMock()
        self.altitude_controller = AltitudeController(self)
        self.person_reference_dialog = None


# ---------------------------------------------------------------------------
# What the person tool is given
# ---------------------------------------------------------------------------

def test_operator_override_reaches_the_person_tool_in_metres():
    viewer = _ViewerStub({'name': 'DJI_0001.JPG'})
    viewer.altitude_controller.custom_agl_altitude_ft = 100.0 * FT_PER_M

    assert viewer._person_reference_agl_override() == pytest.approx(100.0, abs=1e-3)


def test_wingtra_agl_reaches_the_person_tool():
    """Wingtra imagery has no RelativeAltitude; its GSD - and so the tool's
    enabled button - exists only because of the geotags CSV. The tool must
    be handed that same altitude or it opens with nothing to project."""
    viewer = _ViewerStub({'name': 'W.JPG', 'wingtra_agl_ft': 318.0})

    assert viewer._person_reference_agl_override() == pytest.approx(318.0 * 0.3048)


def test_operator_override_outranks_a_wingtra_agl():
    viewer = _ViewerStub({'name': 'W.JPG', 'wingtra_agl_ft': 318.0})
    viewer.altitude_controller.custom_agl_altitude_ft = 200.0

    assert viewer._person_reference_agl_override() == pytest.approx(200.0 * 0.3048)


def test_other_imagery_keeps_its_own_altitude():
    viewer = _ViewerStub({'name': 'DJI_0001.JPG'})

    assert viewer._person_reference_agl_override() is None


def test_a_declined_prompt_is_not_an_altitude():
    """-1 records "the operator dismissed the negative-altitude prompt"."""
    viewer = _ViewerStub({'name': 'DJI_0001.JPG'})
    viewer.altitude_controller.custom_agl_altitude_ft = -1

    assert viewer._person_reference_agl_override() is None


def test_no_altitude_controller_means_no_override():
    viewer = _ViewerStub({'name': 'DJI_0001.JPG'})
    del viewer.altitude_controller

    assert viewer._person_reference_agl_override() is None


def test_an_open_dialog_is_refreshed_with_the_override():
    """The load pipeline's last step rebuilds the dialog for the new image;
    the override has to travel with it."""
    viewer = _ViewerStub({'name': 'DJI_0001.JPG', 'path': '/data/DJI_0001.JPG'})
    viewer.altitude_controller.custom_agl_altitude_ft = 100.0 * FT_PER_M
    viewer.person_reference_dialog = MagicMock()
    viewer.person_reference_dialog.isVisible.return_value = True

    viewer._refresh_person_reference_dialog()

    viewer.person_reference_dialog.update_for_image.assert_called_once()
    args, kwargs = viewer.person_reference_dialog.update_for_image.call_args
    assert args == (viewer.current_image_service, '/data/DJI_0001.JPG')
    assert kwargs['agl_override_m'] == pytest.approx(100.0, abs=1e-3)


# ---------------------------------------------------------------------------
# What the other viewer controllers read off the Viewer
# ---------------------------------------------------------------------------

def test_viewer_exposes_the_operator_override():
    """AOI geolocation, the cursor readout, the map, the exports and the
    similarity tools all read ``viewer.custom_agl_altitude_ft``. The value
    lives on the AltitudeController; the Viewer has to surface it or every
    one of them silently computes without the override."""
    viewer = _ViewerStub({'name': 'DJI_0001.JPG'})
    assert viewer.custom_agl_altitude_ft is None

    viewer.altitude_controller.custom_agl_altitude_ft = 328.0

    assert viewer.custom_agl_altitude_ft == 328.0
    assert getattr(viewer, 'custom_agl_altitude_ft', None) == 328.0


def test_viewer_does_not_expose_a_declined_prompt_as_an_override():
    """Readers treat any positive number as "set"; the -1 sentinel never
    passed that test, but None is what "not set" means to all of them."""
    viewer = _ViewerStub({'name': 'DJI_0001.JPG'})
    viewer.altitude_controller.custom_agl_altitude_ft = -1

    assert viewer.custom_agl_altitude_ft is None


def test_viewer_override_is_none_without_an_altitude_controller():
    viewer = _ViewerStub({'name': 'DJI_0001.JPG'})
    del viewer.altitude_controller

    assert viewer.custom_agl_altitude_ft is None


def test_viewer_override_is_a_real_viewer_attribute():
    """The readers use getattr(viewer, 'custom_agl_altitude_ft', None), which
    hid the attribute's absence for as long as it was absent."""
    assert isinstance(Viewer.custom_agl_altitude_ft, property)
