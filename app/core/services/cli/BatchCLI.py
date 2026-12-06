"""
BatchCLI.py -- command-line entry point for ADIAT batch image analysis.

Lets ADIAT run headless: point it at a parent folder and it analyzes every
subfolder containing images as a separate batch. Algorithm settings can be
supplied with command-line flags, taken from a previous run's ADIAT_Data.xml
(via --config), or both. It is invoked from __main__.py as:

    python app batch --input <parent> --output <root> [options]

The exit code is 0 only when every folder was analyzed and every image in it
was too. Anything less -- a folder that failed, images that could not be
analyzed, nothing to do, settings that do not hold up -- exits 1, so a script
can trust a 0.
"""

import argparse
import os
import pathlib
import sys
from ast import literal_eval

from core.services.AnalyzeService import AnalyzeService
from core.services.ConfigService import ConfigService, ALGORITHM_NAME_ALIASES
from core.services.XmlService import XmlService
from core.services.BatchAnalyzeService import (
    BatchAnalyzeService, RESULTS_COMPLETE, RESULTS_DIFFERENT
)


# Processing-resolution percentage labels accepted by --resolution, mapped to
# the scaling factor AnalyzeService expects.
RESOLUTION_PRESETS = {
    '100%': 1.0,
    '75%': 0.75,
    '50%': 0.5,
    '33%': 0.33,
    '25%': 0.25,
    '10%': 0.1,
}


def _say(text=''):
    """Write a line of the command's output to the terminal."""
    print(text, flush=True)


def _fail(text):
    """Write an error line to the terminal's error stream."""
    print(f"Error: {text}", file=sys.stderr, flush=True)


def _algorithms_conf_path():
    """Return the absolute path to the bundled algorithms.conf file."""
    if getattr(sys, 'frozen', False):
        app_root = sys._MEIPASS
    else:
        # app/core/services/cli/BatchCLI.py -> parents[3] is app/
        app_root = str(pathlib.Path(__file__).resolve().parents[3])
    return os.path.join(app_root, 'algorithms.conf')


def _resolve_algorithm(name):
    """Look up an algorithm configuration by name or label.

    Args:
        name: Algorithm name (e.g. 'ColorRange') or label (e.g. 'Color Range (RGB)').

    Returns:
        dict: The matching algorithm configuration.

    Raises:
        ValueError: If no algorithm matches the supplied name.
    """
    # Results files written by older builds can carry a misspelled name.
    name = ALGORITHM_NAME_ALIASES.get(name, name)
    algorithms = ConfigService(_algorithms_conf_path()).get_algorithms()
    for algorithm in algorithms:
        if name.lower() in (algorithm.get('name', '').lower(),
                            algorithm.get('label', '').lower()):
            return algorithm
    available = ', '.join(a.get('name', '') for a in algorithms)
    raise ValueError(f"Unknown algorithm '{name}'. Available: {available}")


def _parse_value(text):
    """Convert a string to a Python literal when possible.

    Used for option values from the config XML and from --option flags so that
    numbers, tuples and lists are restored to real Python objects. Plain strings
    that are not literals are returned unchanged.

    Args:
        text: The raw string value.

    Returns:
        The parsed Python object, or the original string if it is not a literal.
    """
    try:
        return literal_eval(text)
    except (ValueError, SyntaxError):
        return text


def _parse_template_value(text, legacy):
    """Restore an option value stored in a results file.

    An empty value needs care. Current builds store only None that way.
    Older builds stored every falsy value that way -- 0, False and None alike
    -- and passing the empty string on makes numeric options fail on every
    image (a temperature range starting at 0 was the usual casualty). Zero is
    the reading that is right for the numeric case and still falsy for the
    others.

    Args:
        text: The stored text.
        legacy: True if the file was written by a build that stored every
            falsy value as an empty string.

    Returns:
        The restored Python value.
    """
    if text is None or text == '':
        return 0 if legacy else None
    if not isinstance(text, str):
        return text
    return _parse_value(text)


def _parse_color(text):
    """Parse an 'R,G,B' string into a tuple of three integers.

    Args:
        text: Color string such as '0,255,0'.

    Returns:
        tuple: (red, green, blue) integers.

    Raises:
        ValueError: If the string is not three comma-separated integers
            between 0 and 255.
    """
    parts = [p.strip() for p in text.split(',')]
    if len(parts) != 3:
        raise ValueError(f"Identifier color must be 'R,G,B', got '{text}'")
    try:
        color = tuple(int(p) for p in parts)
    except ValueError:
        raise ValueError(f"Identifier color must be three integers, got '{text}'")
    if any(c < 0 or c > 255 for c in color):
        raise ValueError(f"Identifier color values must be between 0 and 255, got '{text}'")
    return color


def _build_parser():
    """Build the argparse parser for the batch subcommand.

    Returns:
        argparse.ArgumentParser: The configured parser.
    """
    parser = argparse.ArgumentParser(
        prog='app batch',
        description='Analyze every subfolder of a directory as a separate ADIAT batch.'
    )
    parser.add_argument('--input', required=True,
                        help='Parent folder; each subfolder containing images is one batch.')
    parser.add_argument('--output', required=True,
                        help='Output root for the per-batch results.')
    parser.add_argument('--config',
                        help='Previous ADIAT_Data.xml whose settings are used as a template.')
    parser.add_argument('--algorithm',
                        help='Algorithm name, e.g. ColorRange, RXAnomaly, ThermalRange.')
    parser.add_argument('--min-area', type=int,
                        help='Minimum area in pixels for an area of interest.')
    parser.add_argument('--max-area', type=int,
                        help='Maximum area in pixels (0 = no maximum).')
    parser.add_argument('--processes', type=int,
                        help='Number of parallel worker processes per batch (at least 1).')
    parser.add_argument('--identifier-color',
                        help="AOI highlight color as 'R,G,B', e.g. 0,255,0.")
    parser.add_argument('--aoi-radius', type=int,
                        help='Radius in pixels added around each area of interest.')
    parser.add_argument('--max-aois', type=int,
                        help='Area-of-interest count that triggers a warning.')
    parser.add_argument('--resolution', choices=sorted(RESOLUTION_PRESETS.keys()),
                        help='Processing resolution as a percentage of original size.')
    parser.add_argument('--histogram-ref',
                        help='Histogram reference image path.')
    parser.add_argument('--option', action='append', default=[], metavar='NAME=VALUE',
                        help='Algorithm-specific option; repeatable.')
    parser.add_argument('--no-coordinator', action='store_true',
                        help='Do not create a Search Coordinator project for the batches.')
    parser.add_argument('--resume', action='store_true',
                        help='Keep folders that already have finished results made with these '
                             'settings, and analyze only the rest.')
    parser.add_argument('--overwrite', action='store_true',
                        help='Replace finished results already in the output folder. Review flags '
                             'and comments saved in them are deleted. With --resume, replaces only '
                             'results made with different settings.')
    parser.add_argument('--project-name',
                        help='Name for the generated Search Coordinator project.')
    parser.add_argument('--coordinator-name', default='',
                        help='Name recorded as the project creator.')
    parser.add_argument('--skip-waldo-prepass', action='store_true',
                        help='Do not write synthesized WALDO metadata (altitude, attitude) '
                             'into WALDO input images before analysis.')
    return parser


def _read_template(path):
    """Read the settings of a previous run to use as a template.

    Args:
        path: Path given to --config.

    Returns:
        tuple: (settings, attributes) -- the parsed settings dictionary and
            the settings attributes exactly as stored, which tell which
            values the file actually recorded.

    Raises:
        ValueError: If the file is missing, cannot be read, or holds no
            analysis settings.
    """
    if not os.path.isfile(path):
        raise ValueError(f"Config file not found: {path}")
    try:
        xml_service = XmlService(path)
        settings, _ = xml_service.get_settings()
        attributes, _options = xml_service.get_raw_settings()
    except Exception as e:
        raise ValueError(
            f"Could not read settings from {path} ({e}). "
            "--config expects the ADIAT_Data.xml of a previous analysis."
        ) from e
    if not attributes:
        raise ValueError(
            f"{path} holds no analysis settings. "
            "--config expects the ADIAT_Data.xml of a previous analysis."
        )
    return settings, attributes


def _same_algorithm(name_a, name_b):
    """Return True if two algorithm names or labels refer to one algorithm."""
    try:
        return _resolve_algorithm(name_a)['name'] == _resolve_algorithm(name_b)['name']
    except ValueError:
        return False


def _build_analysis_config(args, notes=None):
    """Resolve the analysis configuration from --config and command-line flags.

    Settings are resolved in order: built-in defaults, then the --config
    template, then command-line flags, then individual --option entries.

    Args:
        args: Parsed argparse namespace.
        notes: Optional list that receives messages about decisions worth
            telling the user (for example template options that were set
            aside).

    Returns:
        dict: An analysis_config dictionary for BatchAnalyzeService.

    Raises:
        ValueError: If required settings cannot be resolved or a value is
            not usable.
    """
    if notes is None:
        notes = []

    # 1. Built-in defaults.
    algorithm_name = None
    identifier_color = (0, 255, 0)
    min_area = 10
    max_area = 0
    num_processes = 4
    max_aois = 100
    aoi_radius = 15
    hist_ref_path = None
    hist_ref_source = '--histogram-ref'
    processing_resolution = 1.0
    options = {}

    # 2. Seed from a previous run's ADIAT_Data.xml, if provided. Only values
    #    the file actually recorded are taken; anything else keeps its default.
    if args.config:
        settings, attributes = _read_template(args.config)
        algorithm_name = attributes.get('algorithm') or algorithm_name
        if attributes.get('identifier_color') not in (None, '', 'None'):
            identifier_color = settings['identifier_color']
        if 'min_area' in attributes:
            min_area = settings['min_area']
        if 'max_area' in attributes:
            max_area = settings['max_area']
        if attributes.get('num_processes') not in (None, '', 'None'):
            num_processes = settings['num_processes']
        if 'aoi_radius' in attributes:
            aoi_radius = settings['aoi_radius']
        if settings.get('hist_ref_path'):
            hist_ref_path = settings['hist_ref_path']
            hist_ref_source = '--config'
        # Recorded by current builds only; older results keep the defaults.
        processing_resolution = settings.get('processing_resolution', processing_resolution)
        max_aois = settings.get('max_aois', max_aois)

        if args.algorithm and algorithm_name and not _same_algorithm(args.algorithm, algorithm_name):
            # The template's options configure a different algorithm.
            if settings.get('options'):
                notes.append(
                    f"--algorithm {args.algorithm} differs from the --config file's algorithm "
                    f"({algorithm_name}); the file's algorithm options are not used."
                )
        else:
            # Restore option values from stored strings to real Python objects.
            legacy = 'processing_resolution' not in attributes
            for key, value in settings.get('options', {}).items():
                options[key] = _parse_template_value(value, legacy)

    # 3. Command-line flags override the config template.
    if args.algorithm:
        algorithm_name = args.algorithm
    if args.identifier_color:
        identifier_color = _parse_color(args.identifier_color)
    if args.min_area is not None:
        min_area = args.min_area
    if args.max_area is not None:
        max_area = args.max_area
    if args.processes is not None:
        num_processes = args.processes
    if args.aoi_radius is not None:
        aoi_radius = args.aoi_radius
    if args.max_aois is not None:
        max_aois = args.max_aois
    if args.resolution:
        processing_resolution = RESOLUTION_PRESETS[args.resolution]
    if args.histogram_ref:
        hist_ref_path = args.histogram_ref
        hist_ref_source = '--histogram-ref'

    if not algorithm_name:
        raise ValueError(
            "No algorithm specified. Use --algorithm NAME, or --config with a "
            "previous ADIAT_Data.xml."
        )
    algorithm = _resolve_algorithm(algorithm_name)

    # 4. Individual --option NAME=VALUE entries override algorithm options.
    given = {}
    for entry in args.option:
        if '=' not in entry:
            raise ValueError(f"--option must be NAME=VALUE, got '{entry}'")
        name, value = entry.split('=', 1)
        name = name.strip()
        if not name:
            raise ValueError(f"--option must be NAME=VALUE, got '{entry}'")
        given[name] = _parse_value(value.strip())
    _check_option_names(algorithm, given)
    options.update(given)

    # 5. Reject values no run could use, before any folder is touched.
    if num_processes < 1:
        raise ValueError(f"--processes must be at least 1, got {num_processes}")
    if min_area < 0:
        raise ValueError(f"--min-area cannot be negative, got {min_area}")
    if max_area < 0:
        raise ValueError(f"--max-area cannot be negative, got {max_area} (use 0 for no maximum)")
    if max_area > 0 and min_area >= max_area:
        raise ValueError(
            f"--min-area ({min_area}) must be smaller than --max-area ({max_area}); "
            "use --max-area 0 for no maximum"
        )
    if aoi_radius < 0:
        raise ValueError(f"--aoi-radius cannot be negative, got {aoi_radius}")
    if hist_ref_path and not os.path.isfile(hist_ref_path):
        raise ValueError(f"Histogram reference image not found ({hist_ref_source}): {hist_ref_path}")

    return {
        'algorithm': algorithm,
        'identifier_color': identifier_color,
        'min_area': min_area,
        'max_area': max_area,
        'num_processes': num_processes,
        'max_aois': max_aois,
        'aoi_radius': aoi_radius,
        'hist_ref_path': hist_ref_path,
        'kmeans_clusters': None,
        'options': options,
        'processing_resolution': processing_resolution,
    }


def _run_waldo_pre_pass(input_dir, output_dir):
    """Stamp WALDO captures before the batch reads them.

    WALDO cameras record no altitude; without the pre-pass, algorithms that
    size objects from GSD find none. The GUI runs it interactively at
    analysis start; here only the synthesis runs (see WaldoHeadlessPrePass).
    Never fatal: an unstamped image is still analyzed.
    """
    try:
        from core.services.waldo.WaldoHeadlessPrePass import run_headless_pre_pass
        run_headless_pre_pass(input_dir, exclude_roots=(output_dir,), message_cb=_say)
    except Exception as e:
        print(f"Warning: WALDO pre-pass failed for {input_dir}: {e}", file=sys.stderr, flush=True)


def _check_option_names(algorithm, given):
    """Reject --option names the algorithm does not have.

    A misspelled name is otherwise accepted and ignored, and the run goes
    ahead on the default the user meant to change. Names are checked against
    the algorithm's 'option_names' in algorithms.conf; an algorithm that
    lists none is not checked.

    Args:
        algorithm: Algorithm configuration dictionary.
        given: Options supplied with --option, keyed by name.

    Raises:
        ValueError: If a name is not one of the algorithm's options.
    """
    known = algorithm.get('option_names')
    if not known:
        return
    unknown = sorted(name for name in given if name not in known)
    if unknown:
        raise ValueError(
            "Unknown option(s) for {algorithm}: {unknown}. Valid options: {known}".format(
                algorithm=algorithm.get('name'),
                unknown=', '.join(unknown),
                known=', '.join(sorted(known)),
            )
        )


def _check_algorithm_accepts_options(config):
    """Set the algorithm up once, as each image's analysis will, to catch
    options it cannot run with.

    Without this a missing or unusable option fails separately on every
    image of every folder, long after the command was typed.

    Args:
        config: The analysis_config dictionary.

    Raises:
        ValueError: If the algorithm cannot be set up with these options.
    """
    algorithm = config['algorithm']
    name = algorithm.get('name')
    try:
        service_class = AnalyzeService._resolve_algorithm_service_class(algorithm)
        service_class(
            config['identifier_color'], config['min_area'], config['max_area'], config['aoi_radius'],
            algorithm.get('combine_overlapping_aois', True), config['options']
        )
    except KeyError as e:
        missing = e.args[0] if e.args else e
        raise ValueError(
            f"{name} needs the option '{missing}'. Pass it with --option {missing}=VALUE, "
            "or use --config with a previous ADIAT_Data.xml."
        ) from e
    except Exception as e:
        raise ValueError(f"{name} cannot run with these options: {e}") from e


def _check_existing_results(service, resume, overwrite):
    """Decide whether the run may go ahead given what the output already holds.

    Analyzing a folder replaces its results, and with them any review flags
    and comments saved there. A command line cannot ask "are you sure", so
    finished results are never replaced unless --overwrite says so.

    Args:
        service: The BatchAnalyzeService for the run.
        resume: True if --resume was given.
        overwrite: True if --overwrite was given.

    Returns:
        str: A warning to show before the run starts, or '' for none.

    Raises:
        ValueError: If there is nothing to analyze, or the run would replace
            finished results without --overwrite.
    """
    survey = service.survey_existing_results()
    total = survey['total']
    if total == 0:
        raise ValueError(f"No folders containing images were found in: {service.input_dir}")

    complete = survey[RESULTS_COMPLETE]
    different = survey[RESULTS_DIFFERENT]
    lost = "Review flags and comments saved in those results will be deleted."

    if resume:
        if different and not overwrite:
            raise ValueError(
                f"{different} of {total} folder(s) hold finished results made with different settings "
                "or from different images, so --resume cannot reuse them. Add --overwrite to replace "
                f"them, or use a different --output folder. {lost}"
            )
        replaced = different
    else:
        replaced = complete + different
        if replaced and not overwrite:
            raise ValueError(
                f"{replaced} of {total} folder(s) already have finished results in {service.output_dir}. "
                "Use --resume to keep them and analyze only the rest, --overwrite to replace them, "
                f"or a different --output folder. {lost}"
            )

    if replaced:
        return f"Warning: replacing finished results in {replaced} of {total} folder(s). {lost}"
    return ''


def _exit_code(outcome):
    """Return the process exit code for a finished run.

    Args:
        outcome: The run's BatchAnalyzeService.get_outcome() dictionary.

    Returns:
        int: 0 only if every folder completed and every image was analyzed.
    """
    clean = (
        outcome['total'] > 0
        and outcome['failed'] == 0
        and outcome['images_failed'] == 0
        and not outcome['cancelled']
        and not outcome['error']
    )
    return 0 if clean else 1


def run_batch_cli(argv):
    """Run ADIAT batch processing from the command line.

    Args:
        argv: Argument list excluding the leading 'batch' subcommand token.

    Returns:
        int: Process exit code -- 0 if every folder and every image was
            analyzed, 1 if anything was not or an error prevented the run.
    """
    args = _build_parser().parse_args(argv)

    notes = []
    try:
        analysis_config = _build_analysis_config(args, notes)
        _check_algorithm_accepts_options(analysis_config)
    except ValueError as e:
        _fail(e)
        return 1

    input_dir = os.path.abspath(args.input)
    output_dir = os.path.abspath(args.output)
    if not os.path.isdir(input_dir):
        _fail(f"input folder does not exist: {input_dir}")
        return 1
    if os.path.isfile(output_dir):
        _fail(f"output path is a file, not a folder: {output_dir}")
        return 1

    # A QCoreApplication backs the QObject-based services for a headless run.
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])

    service = BatchAnalyzeService(
        input_dir,
        output_dir,
        analysis_config,
        create_search_project=not args.no_coordinator,
        project_name=args.project_name,
        coordinator_name=args.coordinator_name,
        resume=args.resume,
    )

    try:
        warning = _check_existing_results(service, args.resume, args.overwrite)
    except ValueError as e:
        _fail(e)
        return 1

    service.sig_msg.connect(_say)

    _say("ADIAT batch processing")
    _say(f"  Input:     {input_dir}")
    _say(f"  Output:    {output_dir}")
    _say(f"  Algorithm: {analysis_config['algorithm'].get('name')}")
    for note in notes:
        _say(f"  Note: {note}")
    if warning:
        _say(warning)
    _say()

    # After the existing-results check, so a run that is refused leaves the
    # input untouched: stamping rewrites the image files.
    if not args.skip_waldo_prepass:
        _run_waldo_pre_pass(input_dir, output_dir)

    # Runs synchronously in this thread; BatchAnalyzeService manages the pools.
    service.process_batches()

    outcome = service.get_outcome()
    _say()
    _say(f"Done: {outcome['succeeded']} succeeded, {outcome['failed']} failed.")
    if outcome['cancelled']:
        _say(f"Cancelled: {outcome['cancelled_folders']} folder(s) stopped part-way, "
             f"{outcome['not_started']} not started. Run again with --resume to finish.")
    if outcome['images_failed']:
        _say(f"Warning: {outcome['images_failed']} image(s) in {outcome['folders_with_image_errors']} "
             "folder(s) could not be analyzed; see the summary and the log.")
    if outcome['error']:
        _say(f"Error: {outcome['error']}")
    if outcome['search_project_path']:
        _say(f"Search project: {outcome['search_project_path']}")
    if outcome['summary_path']:
        _say(f"Summary: {outcome['summary_path']}")

    return _exit_code(outcome)
