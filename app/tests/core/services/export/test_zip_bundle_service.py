import pytest
import zipfile
import os
from unittest.mock import patch, MagicMock
from core.services.export.ZipBundleService import ZipBundleService


@pytest.fixture
def zip_service():
    return ZipBundleService()


@pytest.fixture
def example_file_paths():
    return ["app/tests/data/rgb/input/DJI_0082.JPG", "app/tests/data/rgb/input/DJI_0083.JPG"]


@pytest.fixture
def example_output_path():
    return "app/tests/data/output.zip"


def test_generate_zip_file(zip_service, example_file_paths, example_output_path):
    with patch("zipfile.ZipFile") as mock_zipfile, patch("os.path.exists", side_effect=lambda x: x in example_file_paths):
        mock_zip_instance = MagicMock()
        mock_zipfile.return_value.__enter__.return_value = mock_zip_instance

        zip_service.generate_zip_file(example_file_paths, example_output_path)

        mock_zipfile.assert_called_once_with(example_output_path, 'w')
        assert mock_zip_instance.write.call_count == len(example_file_paths)
        for file_path in example_file_paths:
            mock_zip_instance.write.assert_any_call(file_path, os.path.basename(file_path))


def test_generate_zip_file_with_missing_files(zip_service, example_file_paths, example_output_path):
    with patch("zipfile.ZipFile") as mock_zipfile, patch("os.path.exists", side_effect=lambda x: x == example_file_paths[0]):
        mock_zip_instance = MagicMock()
        mock_zipfile.return_value.__enter__.return_value = mock_zip_instance

        zip_service.generate_zip_file(example_file_paths, example_output_path)

        mock_zipfile.assert_called_once_with(example_output_path, 'w')
        mock_zip_instance.write.assert_called_once_with(example_file_paths[0], os.path.basename(example_file_paths[0]))


# ---------------------------------------------------------------------------
# generate_zip_from_directory: complete archive or none
# ---------------------------------------------------------------------------

def test_generate_zip_from_directory_writes_the_tree(tmp_path, zip_service):
    source = tmp_path / "src"
    (source / "sub").mkdir(parents=True)
    (source / "a.txt").write_text("a")
    (source / "sub" / "b.txt").write_text("b")
    out = tmp_path / "out.zip"

    zip_service.generate_zip_from_directory(str(source), str(out))

    with zipfile.ZipFile(out) as archive:
        assert sorted(name.replace("\\", "/") for name in archive.namelist()) == ["a.txt", "sub/b.txt"]
    assert not (tmp_path / "out.zip.part").exists()


def test_generate_zip_from_directory_failure_leaves_no_truncated_archive(tmp_path, zip_service):
    """A failure part-way used to leave a truncated file under the chosen
    name, and an existing archive there was already destroyed."""
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.txt").write_text("a")
    out = tmp_path / "out.zip"
    out.write_text("previous export")

    with patch.object(zipfile.ZipFile, "write", side_effect=OSError("disk full")):
        with pytest.raises(OSError, match="disk full"):
            zip_service.generate_zip_from_directory(str(source), str(out))

    assert out.read_text() == "previous export"
    assert not (tmp_path / "out.zip.part").exists()


# ---------------------------------------------------------------------------
# plan_archive_paths: every file inside the archive, none colliding
# ---------------------------------------------------------------------------

def test_plan_keeps_layout_below_the_input_folder(tmp_path):
    base = tmp_path / "flight"
    paths = [str(base / "DJI_0001.JPG"), str(base / "leg2" / "DJI_0002.JPG")]

    planned = ZipBundleService.plan_archive_paths(paths, str(base))

    assert planned == {paths[0]: "DJI_0001.JPG", paths[1]: "leg2/DJI_0002.JPG"}


def test_plan_uses_the_files_own_folder_when_they_were_relinked(tmp_path):
    """The recorded input folder no longer contains the images: a path
    relative to it starts with '..' and would leave the archive."""
    moved = tmp_path / "archive" / "flight"
    paths = [str(moved / "DJI_0001.JPG"), str(moved / "leg2" / "DJI_0002.JPG")]

    planned = ZipBundleService.plan_archive_paths(paths, str(tmp_path / "original" / "flight"))

    assert planned == {paths[0]: "DJI_0001.JPG", paths[1]: "leg2/DJI_0002.JPG"}
    assert not any(value.startswith("..") or os.path.isabs(value) for value in planned.values())


def test_plan_without_a_recorded_folder(tmp_path):
    paths = [str(tmp_path / "a" / "1.jpg"), str(tmp_path / "b" / "2.jpg")]

    planned = ZipBundleService.plan_archive_paths(paths, "")

    assert planned == {paths[0]: "a/1.jpg", paths[1]: "b/2.jpg"}


def test_plan_falls_back_to_file_names_when_there_is_no_common_folder(tmp_path):
    """Several Windows drives: relpath and commonpath both refuse."""
    paths = [str(tmp_path / "d_drive" / "img.jpg"), str(tmp_path / "e_drive" / "img.jpg")]

    with patch("core.services.export.ZipBundleService.os.path.relpath", side_effect=ValueError("mixed drives")), \
            patch("core.services.export.ZipBundleService.os.path.commonpath", side_effect=ValueError("mixed drives")):
        planned = ZipBundleService.plan_archive_paths(paths, "D:/flight")

    names = list(planned.values())
    assert names[0] == "img.jpg"
    assert names[1] != "img.jpg" and names[1].endswith("_img.jpg")   # kept, not overwritten


def test_plan_forced_extension_does_not_merge_two_sources(tmp_path):
    paths = [str(tmp_path / "a.tif"), str(tmp_path / "a.png")]

    planned = ZipBundleService.plan_archive_paths(paths, str(tmp_path), force_extension=".jpg")

    assert planned[paths[0]] == "a.jpg"
    assert planned[paths[1]].endswith("_a.jpg") and planned[paths[1]] != "a.jpg"


def test_plan_ignores_empty_paths():
    assert ZipBundleService.plan_archive_paths(["", None], "/x") == {}
