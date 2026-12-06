# Batch Processing

ADIAT analyses routinely involve 2,000+ images. The established workflow is to
split imagery into folders of ~150 images and analyze each separately so that a
failure in one folder does not lose the rest. Batch mode builds that workflow
into ADIAT: point it at a parent folder and it analyzes **each subfolder as its
own batch**, one at a time, isolating per-folder failures.

## Decisions

| Question | Decision |
|----------|----------|
| Entry point | Both a UI checkbox **and** a headless CLI; the CLI can set algorithm settings. |
| Batch unit | Each folder that directly contains images = one batch. No auto-chunking. |
| Coordinator | Auto-create an `ADIAT_Search_*.xml` Search Coordinator project linking every successful batch, while each batch's `ADIAT_Data.xml` stays standalone-openable. |
| Earlier results | Never replaced without being asked: the GUI warns and asks, the CLI refuses without `--overwrite`. Replacing a folder's results deletes its review flags and comments. |

## Components

### 1. `BatchAnalyzeService` (engine)
`app/core/services/BatchAnalyzeService.py` — `QObject` orchestrator.

- **Discovery** — every folder directly containing a file with an image
  extension (`.jpg .jpeg .rjpeg .png .tif .tiff .dng .bmp .gif .webp .jp2`,
  any case) is a batch. Skipped: `ADIAT_Results`, hidden folders and files
  (names starting with `.`, including macOS `._*` companions), `$RECYCLE.BIN`
  and `System Volume Information`. An output folder nested inside the input is
  pruned; an output folder equal to or above the input is allowed.
- **Per folder** — one `AnalyzeService` pass with `recursive=False`, results in
  `<output>/<path relative to input>/ADIAT_Results/ADIAT_Data.xml`. A folder
  ends `Completed`, `Failed` (the pass crashed, did not finish, found no
  readable image, or analyzed none of its images) or `Cancelled` (stopped
  part-way). A completed folder still counts the images it could not analyze.
- **Results already on disk** are classified per folder: `complete` (finished,
  same folder and same detection settings), `different` (finished, other
  settings or other imagery), `incomplete` (cancelled, crashed, unreadable,
  zero-byte, or nothing analyzed) and `none`. A resume skips only `complete`.
- **Outcome** — `sig_done(succeeded, failed, project_path)` plus
  `get_outcome()` with cancelled/not-started counts, skipped folders, images
  that could not be analyzed, the summary path and any run error.
- **Search Coordinator project** — built only when the run was not cancelled
  part-way, from completed folders only.
- **`batch_summary.txt`** — per-folder status lines, `CANCELLED` and
  `[Not started]` entries, and images not analyzed.
- **ETA** — the whole-run estimate counts only folders still to be analyzed;
  folders a resume skips add nothing.

### 2. What a results file records
`ADIAT_Data.xml` (via `XmlService`) now also records, for every analysis:

- `processing_resolution` and `max_aois` settings attributes;
- every setting and option value as itself — `0` and `False` are no longer
  written as `""`;
- a `<run_status cancelled=".." images_total=".." images_failed="..">` element;
- for batch folders, `batch_input_dir` / `batch_output_dir`: the run the folder
  belongs to.

Files from older builds lack all of these and still load unchanged. A missing
run status means "unknown", not "incomplete", so an interrupted run from an
older build can still be resumed. Settings an older file does not record are
not compared.

### 3. MainWindow UI
`app/core/controllers/images/MainWindow.py`, checkbox defined in
`resources/views/images/MainWindow.ui`.

- Start in batch mode surveys the output folder **before** anything on screen
  changes. No image folders → error. Earlier finished results → a prompt:
  *Resume / Restart / Cancel* when some folders are finished, a Yes/No warning
  (default No) when all of them are, or when results made with other settings
  would be replaced. Declining leaves the previous run's results button as it
  was.
- Terrain pre-download starts for every image of every batch folder.
- Folder progress goes to the status bar (the log gets one line per folder).
- Completion reports cancelled runs, images that could not be analyzed, kept
  folders and run errors; the results button opens the Search Coordinator.
- Loading one batch folder's results restores the whole run (input/output set
  to the run's roots, batch mode on). Single-run results from this build turn
  batch mode off; results from older builds leave it as it is.
- The Image Analysis Guide turns batch mode off (it sets up one folder).
- Known, deliberately unchanged: the checkbox state is restored with
  `get_setting('BatchMode') is True`, and the AOI-limit warning
  (`max_aois` / `--max-aois`) is not raised during batch runs.

### 4. Headless CLI
`app/core/services/cli/BatchCLI.py`, invoked as `python app batch ...`.

- Required: `--input`, `--output`.
- Settings resolve in order: defaults → `--config` (a previous
  `ADIAT_Data.xml`) → flags (`--algorithm`, `--min-area`, `--max-area`,
  `--processes`, `--identifier-color`, `--aoi-radius`, `--max-aois`,
  `--resolution`, `--histogram-ref`) → repeatable `--option NAME=VALUE`.
  `--config` restores the processing resolution and AOI limit when recorded,
  takes only values the file recorded, reads an empty option value from an
  older build as `0`, and drops the template's options when `--algorithm`
  names a different algorithm.
- Validation before any folder is touched: `--processes` ≥ 1, non-negative
  areas and radius, `--min-area` < `--max-area` unless the maximum is 0, colour
  components 0–255, the histogram reference exists, an unreadable `--config`
  is a one-line error, `--option` names must be in the algorithm's
  `option_names` (in `algorithms.conf`), and the algorithm is set up once with
  the final options so a missing or unusable option fails up front.
- Existing results: without flags the command refuses if any folder already
  has finished results. `--resume` keeps finished results made with the same
  settings and redoes the rest; it still refuses to replace results made with
  other settings. `--overwrite` allows replacing finished results and prints a
  warning. Unfinished results are redone without asking.
- `--no-coordinator`, `--project-name`, `--coordinator-name` control the
  Search Coordinator project.
- WALDO captures in the input are stamped with synthesized altitude/attitude
  before analysis (as the GUI does at analysis start), so GSD-based
  algorithms see them on the first run. Stamping rewrites the image files, so
  it happens only once the existing-results check has let the run go ahead.
  A camera whose clock shows an unanswered fault is left unstamped until it
  is reviewed in ADIAT. `--skip-waldo-prepass` leaves the input images
  untouched.
- **Exit code** 0 only when at least one folder was found, every folder
  completed, every image was analyzed, and the run was neither cancelled nor
  stopped by an error; 1 otherwise.

### Supporting changes
- `AnalyzeService.__init__(..., recursive=True, extra_settings=None)`; it
  exposes `was_cancelled` and `failed_images` after `process_files()`.
- `run_in_workers` raises `ValueError` for tasks with fewer than one worker
  instead of yielding nothing.
- Each image algorithm in `algorithms.conf` lists its `option_names`; tests in
  `app/tests/algorithms/images/test_algorithm_option_names.py` keep the lists
  in step with what controllers produce and services read.

## Output layout

Batch output folder names **mirror the input folder names** — the algorithm
name is not appended. The recommended pattern is one output root per
algorithm run:

```
D:\Survey2026\
  Imagery\            <- input parent (Batch1, Batch2, ...)
  Results_AI\         <- output root for the AI run
    Batch1\ADIAT_Results\ADIAT_Data.xml
    Batch2\ADIAT_Results\ADIAT_Data.xml
    ADIAT_Search_Imagery_<timestamp>.xml
    batch_summary.txt
  Results_MRMAP\      <- output root for a separate MRMAP run
```

The output root may also be the input folder itself (results are written
inside each batch folder) or a folder above it. `AnalyzeService` only ever
deletes its own `ADIAT_Results` subfolder, so source imagery is never at risk.
Images directly in the input root form a batch named after the input folder,
suffixed `_root` if a subfolder already has that name.

## Tests

- `app/tests/core/services/test_batch_analyze_service.py` — discovery,
  output mapping, statuses, resume classification (including legacy files),
  ETA, summary, outcome, and runs with the real `AnalyzeService` (cancel
  mid-folder then resume, zero workers).
- `app/tests/core/services/cli/test_batch_cli.py` — parsing, validation,
  templates, the existing-results policy, exit codes, end-to-end runs.
- `app/tests/core/controllers/images/test_main_window_batch.py` — pytest-qt
  coverage of the checkbox, prompts, wizard, loading, terrain, progress,
  completion and one real run through the window.
- `test_analyze_service.py`, `test_xml_service.py`,
  `test_worker_process_helper.py` and `test_algorithm_option_names.py` cover
  the supporting changes.

## Open items

- **Per-folder algorithm tag (proposed, not built):** an optional `--tag` / UI
  field could append the algorithm tag so `Batch1` → `Batch1_AI`, matching the
  existing manual naming convention.
