"""The Viewer's GSD services take their altitude from the altitude controller's
per-image answer: the operator override, else a Wingtra per-image AGL.
Wingtra imagery has no RelativeAltitude, so without that fallback the
measure tool and the person-size reference had no GSD for it."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.controllers.images.viewer.AltitudeController import AltitudeController
from core.controllers.images.viewer.Viewer import Viewer


def _stub(image):
    stub = SimpleNamespace(
        images=[image],
        current_image=0,
        current_image_service=MagicMock(),
        use_terrain_elevation=True,
    )
    stub.altitude_controller = AltitudeController(stub)
    return stub


def test_the_measure_tools_gsd_service_uses_a_wingtra_agl():
    stub = _stub({'name': 'W.JPG', 'wingtra_agl_ft': 318.0})

    Viewer._refresh_current_gsd_service(stub)

    stub.current_image_service.get_gsd_service.assert_called_once_with(
        custom_altitude_ft=318.0)


def test_the_measure_tool_is_handed_that_gsd_service():
    """The service above is what the Measure tool measures with, so a
    Wingtra frame is measured at its geotag AGL - and the shadow estimate
    projects with that AGL too."""
    stub = _stub({'name': 'W.JPG', 'wingtra_agl_ft': 318.0})
    stub.messages = {'Estimated Average GSD': '2.5cm/px'}
    stub._get_current_image_gsd = lambda: Viewer._get_current_image_gsd(stub)
    Viewer._refresh_current_gsd_service(stub)

    context = Viewer._build_measure_context(stub)

    assert context.gsd_service is stub.current_gsd_service
    assert context.average_gsd_cm == 2.5
    assert context.agl_override_m == pytest.approx(318.0 * 0.3048)


def test_other_imagery_keeps_its_own_altitude():
    stub = _stub({'name': 'DJI_0001.JPG'})

    Viewer._refresh_current_gsd_service(stub)

    stub.current_image_service.get_gsd_service.assert_called_once_with(
        custom_altitude_ft=None)


def test_the_person_tool_uses_a_wingtra_agl():
    """The person overlay was drawn at the metadata altitude - none at all
    for Wingtra - while the GSD readout used the geotag AGL."""
    stub = _stub({'name': 'W.JPG', 'wingtra_agl_ft': 328.084})

    assert Viewer._person_reference_agl_override(stub) == pytest.approx(100.0, abs=1e-3)


def test_the_person_tool_prefers_the_operators_override():
    stub = _stub({'name': 'W.JPG', 'wingtra_agl_ft': 328.084})
    # Viewer.custom_agl_altitude_ft is the altitude controller's value.
    stub.altitude_controller.custom_agl_altitude_ft = 656.168

    assert Viewer._person_reference_agl_override(stub) == pytest.approx(200.0, abs=1e-3)


def test_the_person_tool_has_no_override_for_ordinary_imagery():
    assert Viewer._person_reference_agl_override(_stub({'name': 'D.JPG'})) is None
