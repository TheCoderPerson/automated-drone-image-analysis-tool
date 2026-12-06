"""
ExportProvenanceService - what an export has to say about how it was made.

An AOI's exported position is not a property of the image alone. It depends
on the ADIAT build that computed it, on whether terrain elevation was used,
and on the operator's manual altitude override - a setting that lives only in
the viewer session and is written to no file. Without those three facts in
the export itself, nobody holding the KML, the CalTopo map, the PDF or the ZIP
can reproduce the coordinates, or tell why two exports of one mission differ.

What an export shows also depends on how the analysis behind it ended. A run
cancelled part-way keeps what it had processed, so its results are partial:
an area that shows no AOIs may simply not have been searched. The results
file records that (``XmlService.get_run_status``), and an export that drops
it presents a partial search as a complete one.

This module is the single place every export reads them from, so they agree:

- :func:`altitude_override_ft` is how an export asks the viewer for the
  override. The value lives on ``viewer.altitude_controller``
  (``Viewer.custom_agl_altitude_ft`` exposes the same value); CalTopo and the
  PDF once read an attribute the viewer lacked and silently got nothing.
- :func:`run_status_of` reads how the analysis ended from a results file,
  :func:`describe_run_status` words it as a sentence and
  :func:`run_status_label` as a table cell.
- :class:`ExportProvenance` renders the facts as plain lines for a document.

The lines are English on purpose, like the rest of the exported document text
(see ``FormatHelper.altitude_lines``): an export is read outside ADIAT, often
by another team, and a report half in one language is worse than one in one.
"""

from core.services.SettingsService import SettingsService

FEET_PER_METER = 3.28084

# Shipped inside ZIP bundles, next to the results folder.
EXPORT_INFO_FILENAME = "ADIAT_Export_Info.txt"

# The results file predates run-status recording (or its record is unreadable):
# nothing says whether the analysis that produced it finished. Distinct from
# None, which means there is no results file to ask at all.
RUN_STATUS_NOT_RECORDED = 'not_recorded'


def _positive_number(value):
    """Return *value* as a float when it is a real, positive number.

    Args:
        value: Anything a viewer attribute might hold.

    Returns:
        float or None: None for missing values, the -1 "declined" sentinel,
        booleans and stand-in objects.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if value > 0 else None


def altitude_override_ft(viewer):
    """The operator's manual AGL altitude override, in feet, or None.

    Args:
        viewer: The results viewer, or a stand-in for one (the combined
            report builds a per-run context that has no override at all).

    Returns:
        float or None: The override when one is set and positive.
    """
    if viewer is None:
        return None

    controller = getattr(viewer, 'altitude_controller', None)
    getter = getattr(controller, 'get_effective_altitude', None)
    if callable(getter):
        try:
            value = _positive_number(getter())
        except Exception:
            value = None
        if value is not None:
            return value

    # Stand-in viewers (and older callers) carry the value directly.
    return _positive_number(getattr(viewer, 'custom_agl_altitude_ft', None))


def run_status_of(source):
    """How the analysis behind a results file ended, as the file records it.

    Args:
        source: An ``XmlService``, or a viewer / run context that holds one as
            ``xml_service``.

    Returns:
        dict, str or None: ``{'cancelled': bool, 'images_total': int,
        'images_failed': int}`` when the file records it;
        :data:`RUN_STATUS_NOT_RECORDED` when the file predates the record or
        the record is unreadable; None when there is no results file to ask
        (a stand-in viewer), so no status should be stated.
    """
    if source is None:
        return None
    # A holder's results file first: a viewer is asked through its
    # xml_service, never for a get_run_status of its own.
    xml_service = getattr(source, 'xml_service', None)
    getter = getattr(xml_service if xml_service is not None else source, 'get_run_status', None)
    if not callable(getter):
        return None
    try:
        status = getter()
    except Exception:
        return RUN_STATUS_NOT_RECORDED
    if status is None:
        return RUN_STATUS_NOT_RECORDED
    if not isinstance(status, dict):
        # A test double answering for a results file it does not have.
        return None
    try:
        return {
            'cancelled': bool(status['cancelled']),
            'images_total': max(int(status['images_total']), 0),
            'images_failed': max(int(status['images_failed']), 0),
        }
    except (KeyError, TypeError, ValueError):
        return RUN_STATUS_NOT_RECORDED


def _image_count(count):
    """'1 image' / '238 images'."""
    return f"{count} image" if count == 1 else f"{count} images"


def describe_run_status(status):
    """The run-status line of an export, or None when there is nothing to say.

    A cancelled run is stated as partial results, with what that means to
    whoever plans a search from the export: no AOIs is not evidence of an
    empty area.

    Args:
        status: A value returned by :func:`run_status_of`.

    Returns:
        str or None
    """
    if status is None:
        return None
    if status == RUN_STATUS_NOT_RECORDED:
        return "Analysis run status: not recorded (results written by an earlier ADIAT version)"
    if not isinstance(status, dict):
        return None
    total = status.get('images_total', 0)
    failed = status.get('images_failed', 0)
    if status.get('cancelled'):
        line = (
            f"Analysis run: CANCELLED - PARTIAL RESULTS. Not all {_image_count(total)} were "
            f"analyzed; an area with no AOIs may not have been searched"
        )
        if failed:
            line += f". {_image_count(failed)} could not be analyzed"
        return line
    if failed:
        return f"Analysis run: complete - {failed} of {_image_count(total)} could not be analyzed"
    return f"Analysis run: complete - all {_image_count(total)} analyzed"


def run_status_label(status):
    """A run status in a few words, for a table cell; '' when there is none.

    The short form of :func:`describe_run_status`. A partial run leads with
    "Partial", the word a reader scanning the column needs.

    Args:
        status: A value returned by :func:`run_status_of`.

    Returns:
        str
    """
    if status == RUN_STATUS_NOT_RECORDED:
        return "Not recorded"
    if not isinstance(status, dict):
        return ""
    failed = status.get('images_failed', 0)
    label = "Partial (cancelled)" if status.get('cancelled') else "Complete"
    if failed:
        label += f", {failed} failed"
    return label


def run_status_is_partial(status):
    """True when the run was cancelled before every image was analyzed."""
    return isinstance(status, dict) and bool(status.get('cancelled'))


def app_version(viewer=None):
    """The ADIAT version producing this export.

    Args:
        viewer: Optional viewer; its ``app_version`` is used when it has one.

    Returns:
        str: The version string, or "unknown" when none is recorded.
    """
    version = getattr(viewer, 'app_version', None)
    if not isinstance(version, str) or not version.strip():
        try:
            version = SettingsService().get_setting('app_version')
        except Exception:
            version = None
    if not isinstance(version, str) or not version.strip():
        return "unknown"
    return version.strip()


class ExportProvenance:
    """The facts needed to reproduce an export's positions."""

    def __init__(self, version="unknown", altitude_override=None, use_terrain=True, run_status=None):
        """
        Args:
            version (str): ADIAT version string.
            altitude_override (float or None): Manual AGL override in feet.
            use_terrain (bool): Whether terrain elevation data was used.
            run_status: How the analysis behind the export ended, as
                :func:`run_status_of` returns it. None states nothing: an
                export spanning several runs states each run's on its own.
        """
        self.version = version or "unknown"
        self.altitude_override_ft = _positive_number(altitude_override)
        self.use_terrain = bool(use_terrain)
        self.run_status = run_status

    @classmethod
    def from_viewer(cls, viewer):
        """Read the provenance of an export started from *viewer*.

        Must be called on the GUI thread: it reads viewer state that worker
        threads have no business touching.

        Args:
            viewer: The results viewer (or a stand-in).

        Returns:
            ExportProvenance
        """
        use_terrain = getattr(viewer, 'use_terrain_elevation', True)
        if not isinstance(use_terrain, bool):
            use_terrain = True
        return cls(
            version=app_version(viewer),
            altitude_override=altitude_override_ft(viewer),
            use_terrain=use_terrain,
            run_status=run_status_of(viewer),
        )

    def version_line(self):
        """'Generated by ADIAT 2.2.0'."""
        return f"Generated by ADIAT {self.version}"

    def altitude_line(self):
        """The altitude basis of every computed position, override or not.

        Stated in both cases: "none" is information too - it tells the reader
        the positions came from each image's own metadata.
        """
        if self.altitude_override_ft is None:
            return "Manual AGL altitude override: none (altitude from image metadata)"
        meters = self.altitude_override_ft / FEET_PER_METER
        return (
            f"Manual AGL altitude override: {self.altitude_override_ft:.1f} ft "
            f"({meters:.1f} m) - operator-entered, used for AOI positions, "
            f"GSD and coverage"
        )

    def terrain_line(self):
        """Whether terrain elevation data shaped the positions."""
        return f"Terrain elevation data: {'used' if self.use_terrain else 'not used'}"

    def run_status_line(self):
        """How the analysis behind the export ended, or None (see describe_run_status)."""
        return describe_run_status(self.run_status)

    def lines(self):
        """All provenance lines, in reading order.

        The version comes first (callers rely on it); the run status, when
        there is one, follows it, ahead of the settings that shaped positions.

        Returns:
            list[str]
        """
        lines = [self.version_line()]
        run_line = self.run_status_line()
        if run_line:
            lines.append(run_line)
        lines += [self.altitude_line(), self.terrain_line()]
        return lines

    def text(self, separator="\n"):
        """The provenance lines joined into one block.

        Args:
            separator (str): Line separator for the target document.

        Returns:
            str
        """
        return separator.join(self.lines())
