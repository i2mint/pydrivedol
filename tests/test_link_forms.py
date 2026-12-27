"""The forms of link that Drive and Docs give."""

import pytest

from pydrivedol.base import GDFiles, GDReader, _extract_file_id

ID = "1AbCdEfGhIjKlMnOp"


@pytest.mark.parametrize(
    "url",
    [
        f"https://drive.google.com/file/u/1/d/{ID}/view",
        f"https://drive.google.com/a/example.com/file/d/{ID}/view",
        f"https://drive.google.com/open?id={ID}&id=another_one",
        f"https://drive.google.com/a/example.com/open?id={ID}",
        f"https://drive.google.com/a/example.com/uc?id={ID}&export=download",
        f"https://drive.google.com/u/1/uc?id={ID}&export=download",
        f"https://drive.google.com/open?authuser=0&id={ID}",
        f"https://drive.usercontent.google.com/download?id={ID}&export=download",
        f"https://docs.google.com/document/d/{ID}/edit",
        f"https://docs.google.com/spreadsheets/u/0/d/{ID}/edit#gid=0",
        f"https://docs.google.com/a/example.com/presentation/d/{ID}/edit",
        f"https://docs.google.com/uc?export=download&id={ID}",
    ],
)
def test_the_file_id_is_found(url):
    assert _extract_file_id(url) == ID


@pytest.mark.parametrize("kind", ["document", "forms", "spreadsheets"])
def test_a_published_copy_has_no_file_id(kind):
    url = f"https://docs.google.com/{kind}/d/e/2PACX-1vAbCdEf/pub"
    assert _extract_file_id(url) is None


def test_a_reader_takes_the_id_of_a_folder():
    drive = object()
    assert GDReader(ID, drive=drive).folder_id == ID
    assert GDFiles(drive, folder_url=ID).folder_id == ID
    url = f"https://drive.google.com/drive/folders/{ID}"
    assert GDReader(url, drive=drive).folder_id == ID
    with pytest.raises(ValueError, match="Invalid folder"):
        GDReader("https://example.com/x", drive=drive)
