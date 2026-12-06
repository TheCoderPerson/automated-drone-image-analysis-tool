import hashlib
import os
import zipfile

from core.services.LoggerService import LoggerService


class ZipBundleService:
    """Service to generate ZIP archive files from file paths or directories.

    Provides functionality to create ZIP archives from lists of files or
    entire directory structures, preserving file organization.
    """

    def __init__(self):
        """
        Initialize the ZipBundleService.

        Sets up the service for creating ZIP archive files.
        """
        self.logger = LoggerService()

    def generate_zip_file(self, file_paths, output_path):
        """Generate a ZIP file from a list of file paths.

        Creates a ZIP archive containing the specified files. Files are
        added with their basename (filename only) in the archive.

        Args:
            file_paths: List of file paths to include in the ZIP.
            output_path: Path where the ZIP file will be created.
        """
        with zipfile.ZipFile(output_path, 'w') as zipf:
            for img_path in file_paths:
                # Check if the file exists before adding
                if os.path.exists(img_path):
                    zipf.write(img_path, os.path.basename(img_path))
                else:
                    self.logger.warning(f"File not found: {img_path}")

    def generate_zip_from_directory(self, directory_path, output_path):
        """Create a ZIP archive from a directory, preserving subdirectory structure.

        Recursively archives all files in the specified directory, maintaining
        the relative directory structure within the ZIP file.

        Args:
            directory_path: Root directory to archive.
            output_path: Destination ZIP file path.
        """
        # Written beside the destination and renamed into place only once it
        # is complete: a failure (disk full, a file vanishing mid-walk) used
        # to leave a truncated archive under the name the user chose, which
        # looks like a finished export until someone tries to open it.
        partial_path = f"{output_path}.part"
        try:
            with zipfile.ZipFile(partial_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
                for root, _, files in os.walk(directory_path):
                    for name in files:
                        src = os.path.join(root, name)
                        # make arcname relative to directory_path
                        arcname = os.path.relpath(src, directory_path)
                        zipf.write(src, arcname)
            os.replace(partial_path, output_path)
        except Exception:
            try:
                if os.path.exists(partial_path):
                    os.remove(partial_path)
            except OSError as cleanup_error:
                self.logger.warning(
                    f"Could not remove incomplete archive {partial_path}: {cleanup_error}")
            raise

    @staticmethod
    def _is_inside(relative_path):
        """Whether a relative path stays below the directory it is relative to."""
        if not relative_path or os.path.isabs(relative_path):
            return False
        return relative_path.split(os.sep)[0] != os.pardir

    @staticmethod
    def plan_archive_paths(source_paths, base_dir='', force_extension=None):
        """Decide where each source file goes inside an archive.

        The folder layout below ``base_dir`` is kept, so a bundle unpacks the
        way the flight was stored. What this adds is a guarantee: every
        returned path stays inside the archive and no two files share one.

        Neither held before. Paths were made relative to the folder recorded
        at analysis time, and once the images had been relinked to another
        location that relative path began with ``..`` - the copy landed
        outside the staging folder, so the bundle shipped without its images
        (or failed outright when the escape pointed back at the source file).

        Args:
            source_paths (list[str]): Files that will be added.
            base_dir (str): Folder the layout is relative to, normally the
                analysis input folder. Ignored when it does not contain every
                file; the files' own common folder is used instead.
            force_extension (str, optional): Replace each file's extension,
                e.g. ``'.jpg'`` for rendered output.

        Returns:
            dict: Source path -> archive-relative path using ``/`` separators.
        """
        paths = [path for path in source_paths if path]
        if not paths:
            return {}

        def relative_to(base, path):
            if not base:
                return None
            try:
                relative = os.path.relpath(path, base)
            except ValueError:      # another drive on Windows
                return None
            return relative if ZipBundleService._is_inside(relative) else None

        base = base_dir
        if not base or any(relative_to(base, path) is None for path in paths):
            # Relinked (or never recorded): lay the files out below the
            # folder they actually share today.
            try:
                base = os.path.commonpath([os.path.dirname(os.path.abspath(path)) for path in paths])
            except ValueError:      # no common folder, e.g. several drives
                base = ''

        planned = {}
        used = set()
        for path in paths:
            if path in planned:
                continue
            relative = relative_to(base, path)
            if relative is None:
                relative = os.path.basename(path)
            if force_extension:
                relative = os.path.splitext(relative)[0] + force_extension
            relative = relative.replace(os.sep, '/')
            if relative.lower() in used:
                # Two sources, one name: same file name in different folders
                # that flattened together, or a.tif and a.jpg both rendered to
                # a.jpg. Keep both rather than letting the second overwrite
                # the first.
                digest = hashlib.sha1(os.path.normcase(path).encode('utf-8')).hexdigest()[:8]
                folder, name = os.path.split(relative)
                relative = f"{folder}/{digest}_{name}" if folder else f"{digest}_{name}"
            used.add(relative.lower())
            planned[path] = relative
        return planned
