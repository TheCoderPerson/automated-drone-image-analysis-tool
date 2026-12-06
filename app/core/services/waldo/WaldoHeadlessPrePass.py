"""
WaldoHeadlessPrePass - WALDO metadata synthesis for runs with no operator.

WALDO cameras record no altitude or attitude; the pre-pass synthesises
them into the images' XMP. Interactive runs use WaldoPrePassController
(analysis start and viewer open). The command-line batch has nobody to
answer its dialogs, so this runs the synthesis alone, so that algorithms
sizing objects from GSD find the altitude on the first analysis.

Remembered choices stand in for the operator, and nothing that needs a
confirmation is decided here:

* A camera whose clock shows the provable ahead-of-file-time fault, with no
  remembered choice, is HELD BACK. Stamping rewrites the files, which
  destroys the file-time evidence, so the fault could never be offered in
  the viewer afterwards. Its images are analysed without WALDO altitude
  and the operator is told to open them in ADIAT first.
* Clock corrections and flight logs are not applied here. They need the
  operator's confirmation, or are re-applied from memory by the viewer, and
  neither changes the synthesised altitude the analysis reads.
"""

from typing import Callable, Optional, Sequence

from PySide6.QtCore import QCoreApplication

from core.services.LoggerService import LoggerService
from core.services.waldo import WaldoClockDecisions
from core.services.waldo.WaldoMetadataService import WaldoMetadataService, WaldoProcessResult
from helpers.PathHelper import iter_input_files


def clock_evidence_at_risk(service: WaldoMetadataService, camera: int, paths: Sequence[str],
                           settings_service=None) -> bool:
    """True when stamping ``paths`` would destroy an unanswered clock-fault proof.

    Only the ahead-of-file-time proof (a proposed face shift) lives in the
    file mtime; a timezone mismatch survives stamping and is still offered
    later. A remembered choice (accepted or declined) means the operator has
    already answered, so nothing is lost.
    """
    try:
        proposal = service.propose_clock_correction(list(paths))
    except Exception:
        return False
    if proposal is None or not proposal.face_shift_h:
        return False
    return WaldoClockDecisions.lookup(paths, camera, settings_service) is None


def run_headless_pre_pass(input_dir: str, exclude_roots: Sequence[str] = (),
                          settings_service=None,
                          message_cb: Optional[Callable[[str], None]] = None,
                          terrain_factory: Optional[Callable[[], object]] = None,
                          logger: Optional[LoggerService] = None) -> Optional[WaldoProcessResult]:
    """Synthesise WALDO metadata for every capture under ``input_dir``.

    Args:
        input_dir: Analysis input; enumerated recursively, as the batch is.
        exclude_roots: Folders to skip (the output folder when it is inside
            the input).
        settings_service: For the configured DEM provider and remembered
            clock choices; a SettingsService by default.
        message_cb: Receives one line per progress/outcome message.
        terrain_factory: Builds the TerrainService (tests substitute one);
            by default the operator's configured provider.
        logger: LoggerService for diagnostics.

    Returns:
        The synthesis result, an empty one when every capture was current,
        or None when the input holds no WALDO capture.
    """
    logger = logger or LoggerService()

    def say(text: str):
        logger.info(f"WALDO headless pre-pass: {text}")
        if message_cb is not None:
            message_cb(text)

    paths = list(iter_input_files(input_dir, recursive=True, exclude_roots=exclude_roots))
    waldo_paths = WaldoMetadataService.waldo_capture_paths(paths)
    if not waldo_paths:
        return None

    if settings_service is None:
        from core.services.SettingsService import SettingsService
        settings_service = SettingsService()
    from core.services.terrain.TerrainService import TerrainService
    dem_id = TerrainService.configured_provider_id(settings_service)

    detect = WaldoMetadataService(terrain_service=None, dem_id=dem_id)
    if not detect.synthesis_pending(waldo_paths):
        return WaldoProcessResult(already_current=len(waldo_paths))

    to_stamp = []
    held_back = []
    for camera, cam_paths in WaldoMetadataService.group_by_camera(waldo_paths).items():
        if clock_evidence_at_risk(detect, camera, cam_paths, settings_service):
            held_back.append((camera, len(cam_paths)))
            continue
        to_stamp.extend(cam_paths)

    result = WaldoProcessResult()
    for camera, count in held_back:
        warning = QCoreApplication.translate(
            "WaldoHeadlessPrePass",
            "{count} image(s) from {camera} were not stamped: their clock shows a fault "
            "that only ADIAT can offer to correct before the files are rewritten. They "
            "are analyzed without WALDO altitude; open them in ADIAT once to review the "
            "clock, then re-run.").format(count=count, camera=WaldoMetadataService.camera_label(camera))
        result.warnings.append(warning)
        say(warning)
    if not to_stamp:
        return result

    try:
        terrain = terrain_factory() if terrain_factory else TerrainService(settings_service=settings_service)
    except Exception as e:
        logger.warning(f"WALDO headless pre-pass: terrain service unavailable ({e})")
        terrain = None

    say(QCoreApplication.translate(
        "WaldoHeadlessPrePass", "Synthesizing WALDO metadata for {count} image(s)...").format(
            count=len(to_stamp)))
    stamped = WaldoMetadataService(terrain_service=terrain, dem_id=dem_id).process_folder(to_stamp)
    result.processed = stamped.processed
    result.already_current = stamped.already_current
    result.skipped = stamped.skipped
    result.errors = stamped.errors
    result.warnings.extend(stamped.warnings)
    result.notes = stamped.notes
    result.cancelled = stamped.cancelled

    say(QCoreApplication.translate(
        "WaldoHeadlessPrePass",
        "WALDO metadata: {processed} image(s) stamped, {current} already current, "
        "{errors} failed.").format(
            processed=stamped.processed, current=stamped.already_current,
            errors=len(stamped.errors)))
    for name, why in stamped.errors[:5]:
        say(f"  {name}: {why}")
    for line in stamped.warnings + stamped.notes:
        say(line)
    return result
