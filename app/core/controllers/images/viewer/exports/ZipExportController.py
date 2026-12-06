"""
ZipExportController - Handles ZIP file generation for the image viewer.

This controller manages the export of image files to ZIP format for
easy distribution and archiving.
"""

import copy
import hashlib
import os
import shutil
import tempfile
import platform
import xml.etree.ElementTree as ET
from datetime import datetime

from PySide6.QtWidgets import QFileDialog, QMessageBox, QApplication, QDialog
from PySide6.QtCore import QThread, Signal
from core.services.export.AOIThumbnailService import AOIThumbnailService
from core.services.export.ExportOptionsService import ExportOptionsService
from core.services.export.ExportProvenanceService import EXPORT_INFO_FILENAME, ExportProvenance
from core.services.export.ZipBundleService import ZipBundleService
from core.services.LoggerService import LoggerService
from core.services.XmlService import XmlService
from core.services.image.WingtraDataService import GEOTAGS_LOADED, link_csv_paths
from core.services.image.ImageService import (
    ImageService,
    DEFAULT_AOI_CIRCLE_THICKNESS,
    get_aoi_circle_thickness,
)
from core.services.image.ImageHighlightService import ImageHighlightService
from helpers.FormatHelper import FormatHelper
from helpers.MetaDataHelper import MetaDataHelper
from helpers.PathHelper import is_absolute_any_platform, path_match_key
from helpers.ThreadHelper import release_when_finished

from core.views.images.viewer.dialogs.ZipExportDialog import ZipExportDialog
from helpers.TranslationMixin import TranslationMixin
from core.views.images.viewer.dialogs.ExportProgressDialog import ExportProgressDialog


class ZipExportThread(QThread):
    """Worker that stages a bundle in a temp folder and zips it."""

    success = Signal()
    errorOccurred = Signal(str)
    progressUpdated = Signal(int, int, str)
    canceled = Signal()

    def __init__(self, controller, images, export_mode, output_zip):
        super().__init__()
        self.controller = controller
        self.images = images
        self.export_mode = export_mode
        self.output_zip = output_zip
        self._cancel = False

    def cancel(self):
        """Ask the export to stop at its next step.

        The thread is never terminated: it stops between images, removes its
        staging folder and reports ``canceled`` on its own.
        """
        self._cancel = True

    def run(self):
        staging_root = tempfile.mkdtemp(prefix="adiat_zip_")
        total = len(self.images) or 1
        current = 0
        try:
            # Export step-by-step to update progress
            if self.export_mode == 'results_only':
                # The XML + detection masks, plus AOI close-ups instead of the
                # full images: the emailable transfer.
                self.progressUpdated.emit(0, total, self.tr("Collecting results files..."))
                self.controller._export_results_only(staging_root)
                for img in self.images:
                    if self._cancel:
                        self.canceled.emit()
                        return
                    self.controller._export_aoi_thumbnails(img, staging_root)
                    current += 1
                    self.progressUpdated.emit(
                        current, total,
                        self.tr("Cropping AOIs from {name}").format(name=os.path.basename(img.get('path', ''))))
            elif self.export_mode == 'native':
                # Native export: copy images preserving structure; update XML
                self.controller._export_native_prepare(self.images, staging_root)
                for img in self.images:
                    if self._cancel:
                        self.canceled.emit()
                        return
                    self.controller._export_native_copy_one(img, staging_root)
                    current += 1
                    self.progressUpdated.emit(
                        current, total,
                        self.tr("Copying {name}").format(name=os.path.basename(img.get('path', ''))))
                self.controller._export_native_finalize(staging_root)
            else:
                # Augmented export: render per image
                self.controller._export_augmented_prepare(self.images)
                for img in self.images:
                    if self._cancel:
                        self.canceled.emit()
                        return
                    self.controller._export_augmented_one(img, staging_root)
                    current += 1
                    self.progressUpdated.emit(
                        current, total,
                        self.tr("Rendering {name}").format(name=os.path.basename(img.get('path', ''))))

            # Last chance to stop: writing the archive cannot be interrupted.
            if self._cancel:
                self.canceled.emit()
                return

            self.controller._write_export_info(staging_root, self.export_mode, len(self.images))

            # Inform user we're finalizing (zipping, writing XML)
            self.progressUpdated.emit(total, total, self.tr("Finalizing export..."))

            # Zip directory at the end
            zip_generator = ZipBundleService()
            zip_generator.generate_zip_from_directory(staging_root, self.output_zip)
            self.success.emit()
        except Exception as e:
            self.errorOccurred.emit(str(e))
        finally:
            try:
                shutil.rmtree(staging_root, ignore_errors=True)
            except Exception:
                pass


class ZipExportController(TranslationMixin):
    """
    Controller for managing ZIP export functionality.

    Handles the export of image files to ZIP format, filtering out
    hidden images from the bundle.
    """

    def __init__(self, parent_widget, logger=None):
        """
        Initialize the ZIP export controller.

        Args:
            parent_widget: The parent widget for dialogs
            logger: Optional logger instance for error reporting
        """
        self.parent = parent_widget
        self.logger = logger or LoggerService()
        self.zip_thread = None
        self.progress_dialog = None
        self._export_options_service = None
        # Snapshot of the AOI circle thickness preference, taken on the GUI
        # thread in export_zip so the render thread never touches QSettings.
        self._aoi_circle_thickness = DEFAULT_AOI_CIRCLE_THICKNESS
        # Everything else the worker needs from the viewer, captured on the
        # GUI thread by _snapshot_export_context. Empty when the staging
        # methods are driven directly; they then read the viewer themselves.
        self._export_ctx = {}

    def _export_options(self):
        """Where the dialog's choices are remembered between exports."""
        if self._export_options_service is None:
            self._export_options_service = ExportOptionsService(logger=self.logger)
        return self._export_options_service

    def export_zip(self, images):
        """
        Export image files to ZIP format.

        Args:
            images: List of image data dictionaries

        Returns:
            bool: True if export was successful, False otherwise
        """
        try:
            # Show options dialog, as the operator last left it
            options_dialog = ZipExportDialog(self.parent)
            options_dialog.set_options(self._export_options().load_zip_options())
            if options_dialog.exec() != QDialog.Accepted:
                return False
            self._export_options().save_zip_options(options_dialog.get_options())

            export_mode = options_dialog.get_export_mode()  # 'native' | 'augmented' | 'results_only'
            include_no_flagged = options_dialog.should_include_images_without_flagged_aois()

            # Open file dialog for ZIP export
            file_name, _ = QFileDialog.getSaveFileName(
                self.parent,
                self.tr("Save Zip File"),
                "",
                self.tr("Zip files (*.zip)")
            )

            if not file_name:  # User cancelled
                return False

            if export_mode == 'results_only':
                # The complete results file travels regardless of visibility
                # or flags, and so does a close-up of every AOI in it.
                visible_images = list(images)
            else:
                # Filter visible images and track original indices
                visible_images = []
                visible_indices = []
                for idx, img in enumerate(images):
                    if not img.get('hidden', False):
                        visible_images.append(img)
                        visible_indices.append(idx)

                # Filter by flagged AOIs if checkbox is unchecked
                if not include_no_flagged:
                    # Get flagged AOIs from AOI controller
                    flagged_aois = {}
                    if hasattr(self.parent, 'aoi_controller') and hasattr(self.parent.aoi_controller, 'flagged_aois'):
                        flagged_aois = self.parent.aoi_controller.flagged_aois

                    # Only include images that have at least one flagged AOI
                    filtered_images = []
                    for img, orig_idx in zip(visible_images, visible_indices):
                        # Check if this image index (from original images list) has any flagged AOIs
                        if orig_idx in flagged_aois and len(flagged_aois[orig_idx]) > 0:
                            filtered_images.append(img)

                    visible_images = filtered_images

                if not visible_images:
                    self._report_nothing_to_export(include_no_flagged)
                    return False

            # Create and show progress dialog
            total_items = len(visible_images) or 1
            self.progress_dialog = ExportProgressDialog(
                self.parent,
                title=self.tr("Generating ZIP Export"),
                total_items=total_items
            )
            self.progress_dialog.set_title(self.tr("Preparing ZIP export..."))

            self._aoi_circle_thickness = get_aoi_circle_thickness(
                getattr(self.parent, 'settings_service', None))
            # Viewer state is read here, on the GUI thread, never by the worker.
            self._export_ctx = self._snapshot_export_context(export_mode)

            # A previous export that is still unwinding must outlive this
            # reassignment; dropping a running QThread aborts the process.
            release_when_finished(self.zip_thread)

            # Create worker thread
            self.zip_thread = ZipExportThread(self, visible_images, export_mode, file_name)

            # Connect signals
            self.zip_thread.success.connect(self._on_zip_success)
            self.zip_thread.errorOccurred.connect(self._on_zip_error)
            self.zip_thread.progressUpdated.connect(self._on_progress_updated)
            self.zip_thread.canceled.connect(self._on_zip_cancelled)

            # Connect cancel
            self.progress_dialog.cancel_requested.connect(self.zip_thread.cancel)

            # Start
            self.zip_thread.start()

            # Show progress dialog modal
            self.progress_dialog.show()
            QApplication.processEvents()
            if self.progress_dialog.exec() == QDialog.Rejected:
                self.zip_thread.cancel()

            return True

        except Exception as e:
            self.logger.error(f"Error generating Zip file: {str(e)}")
            self._show_error(
                self.tr("Failed to generate Zip file: {error}").format(error=str(e)))
            return False

    # ------------------------------------------------------------------
    # Viewer snapshot (GUI thread)
    # ------------------------------------------------------------------

    def _snapshot_export_context(self, export_mode):
        """Capture what the worker needs from the viewer, on the GUI thread.

        Args:
            export_mode (str): 'native', 'augmented' or 'results_only'.

        Returns:
            dict: Snapshot consumed by the staging methods.
        """
        ctx = {
            'provenance': ExportProvenance.from_viewer(self.parent),
            'show_aois': self._viewer_button_checked('showAOIsButton'),
            'show_pois': self._viewer_button_checked('showPOIsButton'),
            'identifier_color': self._identifier_color(),
            'input_dir': self._analysis_input_dir(),
        }
        if export_mode == 'native':
            # Copied now, while nothing else can touch the live tree.
            ctx['staged_xml'] = self._stage_results_xml()
        return ctx

    def _viewer_button_checked(self, name):
        """Whether one of the viewer's overlay toggles is on."""
        button = getattr(self.parent, name, None)
        try:
            return bool(button is not None and button.isChecked())
        except Exception:
            return False

    def _identifier_color(self):
        """RGB the viewer draws AOI circles and highlights in."""
        settings = getattr(self.parent, 'settings', None)
        if isinstance(settings, dict):
            return settings.get('identifier_color', (255, 255, 0))
        return (255, 255, 0)

    def _analysis_input_dir(self):
        """The image folder recorded at analysis time, or ''."""
        xml_service = getattr(self.parent, 'xml_service', None)
        if xml_service is None:
            return ''
        try:
            settings, _ = xml_service.get_settings()
        except Exception:
            return ''
        input_dir = settings.get('input_dir', '') if isinstance(settings, dict) else ''
        return input_dir if isinstance(input_dir, str) else ''

    def _stage_results_xml(self):
        """A detached copy of the results XML for the bundle to rewrite.

        The bundle's XML gets its image paths made portable, its unexported
        images removed and its Wingtra geotags link pointed at the bundled
        CSVs. Doing that to the viewer's own tree - as this export
        used to - left the open results pointing at ``../images/...``: the
        next flag or comment saved those paths over the original file, and it
        then opened with every image missing.

        Returns:
            tuple: (XmlService or None, dict mapping ``id(live <image>)`` to
            the matching element of the copy).
        """
        xml_path = getattr(self.parent, 'xml_path', None)
        live_tree = getattr(getattr(self.parent, 'xml_service', None), 'xml', None)

        if isinstance(live_tree, (ET.ElementTree, ET.Element)):
            # The live tree rather than the file: it is what the viewer shows,
            # and is still there when the results folder has gone offline.
            staged = XmlService()
            staged.xml_path = xml_path
            copied = copy.deepcopy(live_tree)
            staged.xml = copied if isinstance(copied, ET.ElementTree) else ET.ElementTree(copied)
            live_root = live_tree.getroot() if isinstance(live_tree, ET.ElementTree) else live_tree
            live_images = live_root.find('images')
            staged_images = staged.xml.getroot().find('images')
            element_map = {}
            if live_images is not None and staged_images is not None:
                element_map = {
                    id(live): staged_element
                    for live, staged_element in zip(list(live_images), list(staged_images))
                }
            return staged, element_map

        if isinstance(xml_path, str) and os.path.exists(xml_path):
            return XmlService(xml_path), {}
        return None, {}

    # ------------------------------------------------------------------
    # Native export (worker thread)
    # ------------------------------------------------------------------

    def _export_native_prepare(self, images, staging_root):
        """Prepare folders, the staged XML and the image layout for native export."""
        # Prepare folders
        images_root = os.path.join(staging_root, "images")
        os.makedirs(images_root, exist_ok=True)

        xml_path = getattr(self.parent, 'xml_path', None)
        xml_path = xml_path if isinstance(xml_path, str) else None
        staged = self._export_ctx.get('staged_xml')
        if staged is None:
            staged = self._stage_results_xml()
        xml_service, element_map = staged

        input_dir = self._export_ctx.get('input_dir')
        if input_dir is None:
            input_dir = self._analysis_input_dir()

        # Store for subsequent steps
        self._native_ctx = {
            'images_root': images_root,
            'xml_path': xml_path,
            'xml_service': xml_service,
            'element_map': element_map,
            'mask_src_dir': os.path.dirname(xml_path) if xml_path else '',
            'input_dir': input_dir,
            'archive_paths': ZipBundleService.plan_archive_paths(
                [img.get('path', '') for img in images], input_dir),
            'images': list(images),
            'copied': set(),
            'missing_images': [],
            'staging_root': staging_root,
            'results_root': os.path.join(staging_root, "ADIAT_Results")
        }
        os.makedirs(self._native_ctx['results_root'], exist_ok=True)

    def _stage_geotags(self, xml_service, results_root, images_base=None, images_root=None):
        """Bundle the Wingtra geotags CSVs the results are linked to, and point
        the staged XML at the copies with paths relative to it.

        In a native export a CSV under the folder the images are laid out
        from (*images_base*) travels beside the images it describes, so a
        fresh search finds it too; anything else goes to
        ``ADIAT_Results/geotags/``. A linked CSV missing at export time keeps
        its absolute path, so the recipient's viewer searches.
        """
        if xml_service is None:
            return
        try:
            link = xml_service.get_wingtra_geotags()
        except Exception:  # noqa: BLE001 - nothing to bundle
            return
        if not link or link.get('status') != GEOTAGS_LOADED:
            return
        linked = link_csv_paths(link)
        staged_links = []
        used = set()
        for path in linked:
            if not os.path.isfile(path):
                staged_links.append(path)
                self.logger.warning(f"ZIP export: linked Wingtra geotags CSV not found: {path}")
                continue
            rel_link = None
            if images_root and images_base:
                try:
                    rel = os.path.relpath(path, images_base)
                except ValueError:      # another drive on Windows
                    rel = None
                if rel is not None and not os.path.isabs(rel) and rel.split(os.sep)[0] != '..':
                    rel = rel.replace(os.sep, '/')
                    dst = self._contained_destination(images_root, rel)
                    rel_link = '../images/' + rel
            if rel_link is None:
                name = os.path.basename(path)
                candidate = name
                index = 1
                while candidate.lower() in used:
                    index += 1
                    candidate = f"{index}_{name}"
                used.add(candidate.lower())
                dst = os.path.join(results_root, 'geotags', candidate)
                rel_link = 'geotags/' + candidate
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(path, dst)
            staged_links.append(rel_link)
        xml_service.set_wingtra_geotags(staged_links, GEOTAGS_LOADED, relative=False)

    @staticmethod
    def _archive_base(archive_paths):
        """The folder the images' archive layout is relative to, or None.

        Recovered from the plan rather than recomputed, so a geotags CSV is
        laid out exactly as the images beside it are - including when they
        were relinked away from the analysis input folder.
        """
        for src_path, archive_path in (archive_paths or {}).items():
            parts = archive_path.split('/')
            source = os.path.abspath(src_path)
            base = source
            for _ in parts:
                base = os.path.dirname(base)
            # A path renamed to avoid a collision says nothing of the base.
            if os.path.normcase(os.path.join(base, *parts)) == os.path.normcase(source):
                return base
        return None

    def _archive_path_for(self, ctx, src_path, force_extension=None):
        """Archive-relative location of one source image.

        Planned up front for the whole export so every file lands inside the
        bundle and no two collide; a path the plan does not know (a staging
        method driven on its own) is planned by itself.
        """
        archive_paths = ctx.get('archive_paths')
        if not archive_paths or src_path not in archive_paths:
            planned = ZipBundleService.plan_archive_paths(
                [src_path], ctx.get('input_dir') or '', force_extension=force_extension)
            return planned.get(src_path, os.path.basename(src_path))
        return archive_paths[src_path]

    @staticmethod
    def _contained_destination(root, relative_path):
        """Join *relative_path* under *root*, refusing anything that escapes it.

        Args:
            root (str): Staging folder the file must stay inside.
            relative_path (str): Archive-relative path using ``/`` separators.

        Returns:
            str: The destination path.

        Raises:
            ValueError: If the path would resolve outside *root*.
        """
        destination = os.path.join(root, *relative_path.split('/'))
        real_root = os.path.normcase(os.path.realpath(root))
        real_destination = os.path.normcase(os.path.realpath(destination))
        if not real_destination.startswith(real_root + os.sep):
            raise ValueError(
                f"Refusing to write {relative_path!r} outside the export staging folder")
        return destination

    def _export_native_copy_one(self, img, staging_root):
        ctx = getattr(self, '_native_ctx', {})
        images_root = ctx.get('images_root')

        # Copy images preserving relative structure
        src_path = img.get('path', '')
        if not src_path or not os.path.exists(src_path):
            if src_path:
                ctx.setdefault('missing_images', []).append(src_path)
            return
        dst_path = self._contained_destination(images_root, self._archive_path_for(ctx, src_path))
        os.makedirs(os.path.dirname(dst_path), exist_ok=True)
        shutil.copy2(src_path, dst_path)
        ctx.setdefault('copied', set()).add(src_path)

    def _match_staged_images(self, ctx, images_xml):
        """Pair each exported image with its element in the staged XML.

        Args:
            ctx (dict): The native export context.
            images_xml: The staged tree's ``<images>`` element.

        Returns:
            dict: ``id(staged <image>)`` -> exported image dict.
        """
        xml_path = ctx.get('xml_path')
        element_map = ctx.get('element_map') or {}
        exported = ctx.get('images') or []

        matched = {}
        unmatched = []
        for img in exported:
            staged_element = element_map.get(id(img.get('xml')))
            if staged_element is not None:
                matched[id(staged_element)] = img
            else:
                unmatched.append(img)

        if unmatched:
            # No shared tree to pair through (a fresh parse, or image dicts
            # built elsewhere): pair on the file each entry names.
            by_key = {path_match_key(img['path']): img for img in unmatched if img.get('path')}
            for image_xml in images_xml:
                if id(image_xml) in matched:
                    continue
                stored = image_xml.get('path', '')
                if not stored:
                    continue
                full_path = stored
                if xml_path and not is_absolute_any_platform(full_path):
                    full_path = os.path.join(os.path.dirname(xml_path), full_path.replace('/', os.sep))
                img = by_key.get(path_match_key(full_path))
                if img is not None:
                    matched[id(image_xml)] = img
        return matched

    def _export_native_finalize(self, staging_root):
        ctx = getattr(self, '_native_ctx', {})
        xml_path = ctx.get('xml_path')
        xml_service = ctx.get('xml_service')
        mask_src_dir = ctx.get('mask_src_dir')

        # Copy mask TIFFs under ADIAT_Results; save XML inside ADIAT_Results
        results_root = ctx.get('results_root')
        xml_dst_path = os.path.join(results_root, os.path.basename(xml_path) if xml_path else 'ADIAT_Data.xml')
        missing_masks = []
        if xml_service and xml_service.xml is not None:
            root = xml_service.xml.getroot()
            images_xml = root.find('images')
            if images_xml is not None:
                matched = self._match_staged_images(ctx, images_xml)
                for image_xml in list(images_xml):
                    img = matched.get(id(image_xml))
                    if img is None:
                        # Hidden, or filtered out by the flagged-AOI option:
                        # its image is not in the bundle, so neither is its
                        # entry. The XML used to list every image, and the
                        # recipient opened a bundle full of missing images.
                        images_xml.remove(image_xml)
                        continue
                    # XML sits inside ADIAT_Results, images live at ../images/
                    archive_path = self._archive_path_for(ctx, img.get('path', ''))
                    image_xml.set('path', f"../images/{archive_path}")

                missing_masks = self._stage_masks(images_xml, mask_src_dir, results_root)

            self._stage_geotags(xml_service, results_root,
                                images_base=self._archive_base(ctx.get('archive_paths')),
                                images_root=ctx.get('images_root'))

            # Save the staged copy; the viewer's own tree is never written here.
            try:
                xml_service.save_xml_file(xml_dst_path)
            except Exception as e:
                self.logger.error(
                    f"Native ZIP export: could not write the bundle's results XML "
                    f"({xml_dst_path}): {e}")
                raise
        else:
            # No XML service available; just copy if exists
            if xml_path and os.path.exists(xml_path):
                shutil.copy2(xml_path, xml_dst_path)

        self._write_missing_note(
            results_root, "MISSING_MASKS.txt", missing_masks,
            "The following mask references in the results XML could not be "
            "found when this bundle was exported:")
        missing_images = ctx.get('missing_images') or []
        if missing_images:
            self.logger.warning(
                f"Native ZIP export: {len(missing_images)} image file(s) were not found "
                f"and are absent from the bundle: {missing_images}")
        self._write_missing_note(
            results_root, "MISSING_IMAGES.txt", missing_images,
            "The following images are listed in the results XML but could not "
            "be found when this bundle was exported, so they are not in it:")

    @staticmethod
    def _write_missing_note(results_root, file_name, entries, heading):
        """Disclose files a bundle could not include, rather than dropping them silently."""
        if not entries:
            return
        with open(os.path.join(results_root, file_name), 'w', encoding='utf-8') as fh:
            fh.write(heading + "\n")
            fh.write("\n".join(entries) + "\n")

    def _stage_masks(self, images_xml, xml_dir, results_root):
        """Copy the masks the staged XML references and make the references portable.

        Masks that live inside the results folder keep their relative layout.
        A mask relinked to somewhere OUTSIDE it (path recovery legitimately
        persists such absolute paths) is copied to a collision-safe spot under
        ``external_masks/`` INSIDE the staging tree, and the STAGED XML's
        reference is rewritten to that portable location - naively resolving
        ``../..`` references used to write the copy outside staging and ship a
        bundle whose masks were silently absent.

        Args:
            images_xml: The staged tree's ``<images>`` element (or None).
            xml_dir (str): Folder of the original results XML.
            results_root (str): ``ADIAT_Results`` folder inside staging.

        Returns:
            list[str]: Mask references that could not be found.
        """
        results_root = os.path.realpath(results_root)
        rel_by_source = {}   # realpath(source mask) -> archive-relative path
        used_rels = set()
        missing = []

        def _archive_rel(src):
            """Collision-safe archive location for one mask source file."""
            try:
                rel = os.path.relpath(src, xml_dir)
            except ValueError:
                rel = None                      # other drive on Windows
            if rel is not None and (os.path.isabs(rel) or rel.split(os.sep)[0] == '..'):
                rel = None                      # outside the results folder
            if rel is None:
                rel = os.path.join('external_masks', os.path.basename(src))
            rel = rel.replace('\\', '/')
            if rel.lower() in used_rels:
                digest = hashlib.sha1(
                    os.path.normcase(src).encode('utf-8')).hexdigest()[:8]
                rel = f"external_masks/{digest}_{os.path.basename(src)}"
            # Containment is enforced, never assumed: a destination that
            # resolves outside the staging tree falls back to a flat name.
            dst = os.path.normcase(os.path.realpath(os.path.join(results_root, rel)))
            if not dst.startswith(os.path.normcase(results_root) + os.sep):
                digest = hashlib.sha1(
                    os.path.normcase(src).encode('utf-8')).hexdigest()[:8]
                rel = f"external_masks/{digest}_{os.path.basename(src)}"
            return rel

        for image_xml in (images_xml if images_xml is not None else []):
            mask_attr = image_xml.get('mask_path', '')
            if not mask_attr:
                continue
            # Mirror XmlService.get_images: relative names resolve beside the XML.
            src = mask_attr
            if not os.path.isabs(src):
                src = os.path.join(xml_dir or '', src)
            src = os.path.normpath(src)
            if not os.path.exists(src):
                if mask_attr not in missing:
                    missing.append(mask_attr)
                continue
            src_key = os.path.normcase(os.path.realpath(src))
            rel = rel_by_source.get(src_key)
            if rel is None:
                rel = _archive_rel(src)
                rel_by_source[src_key] = rel
                used_rels.add(rel.lower())
                dst = os.path.join(results_root, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
            if mask_attr.replace('\\', '/') != rel:
                image_xml.set('mask_path', rel)
        return missing

    # ------------------------------------------------------------------
    # Results-only export (worker thread)
    # ------------------------------------------------------------------

    def _export_results_only(self, staging_root):
        """Stage just the results: the XML and the detection masks it references.

        The small emailable transfer (KB-MB instead of the full imagery). The
        recipient opens the XML wherever they unzip it; the source images are
        relinked to their own copy through the missing-image recovery flow.
        The whole run travels (hidden images and unflagged AOIs included).

        Masks are staged by :meth:`_stage_masks`. The original XML on disk is
        never modified; missing masks are disclosed in MISSING_MASKS.txt
        rather than silently dropped.
        """
        xml_path = getattr(self.parent, 'xml_path', None)
        if not xml_path or not os.path.exists(xml_path):
            raise FileNotFoundError("No results XML to export")
        # A fresh parse: the staged tree gets its mask references rewritten,
        # and that mutation must never touch the viewer's live XML service.
        xml_service = XmlService(xml_path)

        results_root = os.path.realpath(os.path.join(staging_root, "ADIAT_Results"))
        os.makedirs(results_root, exist_ok=True)
        xml_dst_path = os.path.join(results_root, os.path.basename(xml_path))

        xml_dir = os.path.dirname(os.path.abspath(xml_path))
        missing = self._stage_masks(xml_service.xml.getroot().find('images'), xml_dir, results_root)

        self._stage_geotags(xml_service, results_root)

        try:
            xml_service.save_xml_file(xml_dst_path)
        except Exception:
            # The un-rewritten original still beats an absent XML.
            shutil.copy2(xml_path, xml_dst_path)

        if missing:
            self.logger.warning(
                f"Results-only export: {len(missing)} referenced mask(s) were "
                f"not found and are absent from the bundle: {missing}")
        self._write_missing_note(
            results_root, "MISSING_MASKS.txt", missing,
            "The following mask references in the results XML "
            "could not be found when this bundle was exported:")

    # ------------------------------------------------------------------
    # Augmented export (worker thread)
    # ------------------------------------------------------------------

    def _export_augmented_prepare(self, images):
        """Plan where each rendered image goes before any is written."""
        input_dir = self._export_ctx.get('input_dir')
        if input_dir is None:
            input_dir = self._analysis_input_dir()
        self._augmented_ctx = {
            'input_dir': input_dir,
            # Rendered output is always JPEG, whatever the source was.
            'archive_paths': ZipBundleService.plan_archive_paths(
                [img.get('path', '') for img in images], input_dir, force_extension='.jpg'),
        }

    def _export_augmented_one(self, img, staging_root):
        """Render and write a single augmented image preserving metadata."""
        images_root = os.path.join(staging_root, "images")
        os.makedirs(images_root, exist_ok=True)

        ctx = getattr(self, '_augmented_ctx', None)
        if ctx is None:
            ctx = {'input_dir': self._export_ctx.get('input_dir', self._analysis_input_dir())}

        # Viewer overlay state: from the GUI-thread snapshot when there is one.
        if 'show_aois' in self._export_ctx:
            show_aois = self._export_ctx['show_aois']
            show_pois = self._export_ctx['show_pois']
            identifier_color = self._export_ctx['identifier_color']
        else:
            show_aois = self._viewer_button_checked('showAOIsButton')
            show_pois = self._viewer_button_checked('showPOIsButton')
            identifier_color = self._identifier_color()

        src_path = img.get('path', '')
        if not src_path or not os.path.exists(src_path):
            return

        dst_path = self._contained_destination(
            images_root, self._archive_path_for(ctx, src_path, force_extension='.jpg'))
        os.makedirs(os.path.dirname(dst_path), exist_ok=True)

        # Load image and render augmentations
        try:
            image_service = ImageService(src_path, img.get('mask_path', ''), **ImageService.pose_kwargs(img))
            # Before any overlay is drawn, so the close-ups show the clean pixels.
            self._export_aoi_thumbnails(img, staging_root, image_service.img_array)
            augmented = image_service.img_array
            if show_aois:
                augmented = image_service.circle_areas_of_interest(
                    identifier_color, img.get('areas_of_interest', []),
                    thickness=self._aoi_circle_thickness)
            if show_pois:
                if img.get('mask_path'):
                    augmented = ImageHighlightService.apply_mask_highlight(
                        augmented,
                        img.get('mask_path', ''),
                        identifier_color,
                        img.get('areas_of_interest', [])
                    )

            # Save RGB numpy array as JPEG
            ImageService.save_rgb_as_jpeg(augmented, dst_path)

            # Transfer metadata
            try:
                if platform.system() == "Darwin":
                    MetaDataHelper.transfer_exif(src_path, dst_path)
                    xmp_xml = MetaDataHelper.get_xmp_data(src_path, parse=False)
                    if xmp_xml:
                        MetaDataHelper.embed_xmp_xml(xmp_xml.encode('utf-8'), dst_path)
                else:
                    MetaDataHelper.transfer_all_exiftool(src_path, dst_path)
                    xmp_xml = MetaDataHelper.get_xmp_data(src_path, parse=False)
                    if xmp_xml:
                        MetaDataHelper.embed_xmp_xml(xmp_xml.encode('utf-8'), dst_path)
            except Exception:
                pass

        except Exception as e:
            self.logger.error(f"Failed to render augmented image for {src_path}: {e}")

    def _export_aoi_thumbnails(self, img, staging_root, img_array=None):
        """Write a named close-up of each of the image's AOIs to aoi_thumbnails/.

        Loose JPEGs so operators can drop them on a phone or email them; the
        viewer's own thumbnail cache is a single thumbnails.db now, so it no
        longer serves this purpose. Files are named by the run-wide AOI number
        the viewer shows (#N), or the AOI's position when it has none.

        Args:
            img: Image dict with 'path' and 'areas_of_interest'.
            staging_root: Export staging directory.
            img_array: The image's RGB pixels, free of overlays, when the caller
                already decoded them; otherwise they are decoded here once
                (pixels only, no metadata read) for all of the image's AOIs.
        """
        aois = img.get('areas_of_interest') or []
        src_path = img.get('path', '')
        if not aois or not src_path or not os.path.exists(src_path):
            return
        if img_array is None:
            try:
                img_array = ImageService.load_rgb_array(src_path)
            except Exception as e:
                self.logger.error(f"Could not load {src_path} for AOI close-ups: {e}")
                return

        identifier_color = self._export_ctx.get('identifier_color') or self._identifier_color()
        thumbnails = AOIThumbnailService(os.path.join(staging_root, "aoi_thumbnails"), logger=self.logger)
        stem = os.path.splitext(os.path.basename(src_path))[0]
        for aoi_idx, aoi in enumerate(aois):
            thumbnails.generate_thumbnail(
                src_path, aoi, output_name=f"{stem}_{FormatHelper.aoi_file_tag(aoi, aoi_idx)}",
                highlight_rgb=identifier_color, image_array=img_array)

    # ------------------------------------------------------------------
    # Provenance
    # ------------------------------------------------------------------

    _MODE_DESCRIPTIONS = {
        'native': "Native (original images, masks and results XML)",
        'augmented': "Augmented (images rendered with the viewer's overlays)",
        'results_only': "Results only (results XML, masks and AOI close-ups)",
    }

    def _write_export_info(self, staging_root, export_mode, image_count):
        """Record, inside the bundle, how it was produced.

        The ADIAT version and the operator's manual altitude override decide
        where every AOI is placed, and the override is stored in no results
        file. Without this note the recipient cannot reproduce the sender's
        positions, or explain why theirs differ.

        Args:
            staging_root (str): Export staging directory.
            export_mode (str): 'native', 'augmented' or 'results_only'.
            image_count (int): Number of images handed to the export.
        """
        provenance = self._export_ctx.get('provenance')
        if provenance is None:
            provenance = ExportProvenance.from_viewer(self.parent)
        lines = [
            "ADIAT ZIP export",
            provenance.version_line(),
            f"Exported: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"Export type: {self._MODE_DESCRIPTIONS.get(export_mode, export_mode)}",
            f"Images in this export: {image_count}",
        ]
        # Stored in the results XML too, but a recipient reads this first: a
        # partial run must not pass for a complete search.
        run_line = provenance.run_status_line()
        if run_line:
            lines.append(run_line)
        lines += [
            "",
            "Settings in effect when this export was made. AOI positions shown",
            "in ADIAT depend on them; they are not stored in the results XML.",
            provenance.altitude_line(),
            provenance.terrain_line(),
        ]
        with open(os.path.join(staging_root, EXPORT_INFO_FILENAME), 'w', encoding='utf-8') as fh:
            fh.write("\n".join(lines) + "\n")

    # ------------------------------------------------------------------
    # Worker signals
    # ------------------------------------------------------------------

    def _on_progress_updated(self, current, total, message):
        if hasattr(self, 'progress_dialog') and self.progress_dialog:
            self.progress_dialog.update_progress(current, total, message)
            QApplication.processEvents()

    def _on_zip_success(self):
        if hasattr(self, 'progress_dialog') and self.progress_dialog:
            self.progress_dialog.accept()
        message = self.tr("ZIP file created")
        if not self._show_toast(message, 3000, color="#00C853"):
            # Never finish silently: without a toast surface, say it in a box.
            QMessageBox.information(self.parent, self.tr("ZIP Export"), message)

    def _on_zip_error(self, error_message):
        if hasattr(self, 'progress_dialog') and self.progress_dialog and self.progress_dialog.isVisible():
            self.progress_dialog.reject()
        self._show_error(
            self.tr("Failed to generate Zip file: {error}").format(error=error_message)
        )

    def _on_zip_cancelled(self):
        # The worker stopped at a safe point and is removing its staging
        # folder; it is neither killed nor waited on. terminate() here used to
        # cut that cleanup short and leave the temp copies behind.
        release_when_finished(getattr(self, 'zip_thread', None))
        if hasattr(self, 'progress_dialog') and self.progress_dialog and self.progress_dialog.isVisible():
            self.progress_dialog.reject()
        self._show_toast(self.tr("ZIP export cancelled"), 3000, color="#FFA726")

    def _report_nothing_to_export(self, include_no_flagged):
        """Explain why there was nothing to bundle, and what to change."""
        if include_no_flagged:
            message = self.tr(
                "There are no images available to export.\n\n"
                "All images may be hidden or there are no images in the dataset."
            )
        else:
            message = self.tr(
                "There are no images with flagged AOIs to export.\n\n"
                "Please flag at least one AOI, or check 'Include images without flagged AOIs' "
                "to export all images."
            )
        QMessageBox.warning(self.parent, self.tr("No Images to Export"), message)

    def _show_toast(self, text, msec=3000, color="#00C853"):
        """Show a toast on the viewer.

        The viewer's toasts belong to its status controller. This used to look
        for a ``_show_toast`` method the viewer does not have, so every ZIP
        message - including "ZIP file created" - was silently dropped.

        Returns:
            bool: True if a toast was shown.
        """
        status_controller = getattr(self.parent, 'status_controller', None)
        if status_controller is not None and hasattr(status_controller, 'show_toast'):
            status_controller.show_toast(text, msec, color=color)
            return True
        if hasattr(self.parent, '_show_toast'):
            self.parent._show_toast(text, msec, color)
            return True
        return False

    def _show_error(self, text):
        """Show an error message if the parent has this method."""
        if hasattr(self.parent, '_show_error'):
            self.parent._show_error(text)
        else:
            # Fallback to message box
            QMessageBox.critical(self.parent, self.tr("Error"), text)
