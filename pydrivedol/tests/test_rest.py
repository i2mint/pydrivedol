"""Tests for PublicDriveFolder / sync_to_dir against a fake Drive v3 session (no network)."""

import hashlib
import json

import pytest
import requests

from pydrivedol import PublicDriveFolder, sync_to_dir

FOLDER = "https://drive.google.com/drive/folders/ROOT123456"
DIR = "application/vnd.google-apps.folder"


class FakeResponse:
    def __init__(self, payload=None, content=b""):
        self._payload, self.content = payload, content

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload

    def iter_content(self, n):
        for i in range(0, len(self.content), n):
            yield self.content[i : i + n]


class FakeDrive:
    """Folders: id -> list of items; blobs: id -> bytes. Pages of 2 to exercise paging."""

    def __init__(self, tree, blobs):
        self.tree, self.blobs, self.calls, self.fail = tree, blobs, [], set()

    def get(self, url, params=None, headers=None, **kw):
        self.calls.append((url, dict(params), dict(headers or {})))
        if params.get("alt") == "media":
            blob_id = url.rsplit("/", 1)[1]
            if blob_id in self.fail:
                raise requests.ConnectionError("boom")
            return FakeResponse(content=self.blobs[blob_id])
        if "q" not in params:  # files.get on the folder itself
            return FakeResponse({"id": url.rsplit("/", 1)[1]})
        parent = params["q"].split("'")[1]
        items = self.tree[parent]
        start = int(params.get("pageToken", 0))
        page = items[start : start + 2]
        nxt = start + 2 if start + 2 < len(items) else None
        return FakeResponse(
            {"files": page, **({"nextPageToken": str(nxt)} if nxt else {})}
        )


def _item(id, name, content=None, mime="audio/mpeg"):
    meta = {"id": id, "name": name, "mimeType": mime, "modifiedTime": "t"}
    if content is not None:
        meta.update(
            md5Checksum=hashlib.md5(content).hexdigest(), size=str(len(content))
        )
    return meta


@pytest.fixture
def drive():
    blobs = {"a": b"AAA", "b": b"BBBB", "c": b"CC", "d": b"D"}
    tree = {
        "ROOT123456": [
            _item("a", "a.mp3", blobs["a"]),
            _item("b", "b.txt", blobs["b"], "text/plain"),
            _item("sub", "sub", mime=DIR),
            _item("doc", "notes", mime="application/vnd.google-apps.document"),
        ],
        "sub": [_item("c", "c.mp3", blobs["c"]), _item("d", "d.mp3", blobs["d"])],
    }
    return FakeDrive(tree, blobs)


def test_mapping_lists_recursively_and_reads_bytes(drive):
    f = PublicDriveFolder(FOLDER, api_key="K", session=drive)
    assert sorted(f) == [
        "a.mp3",
        "b.txt",
        "sub/c.mp3",
        "sub/d.mp3",
    ]  # paged, native doc skipped
    assert f["sub/c.mp3"] == b"CC"
    assert f.meta("a.mp3")["size"] == 3
    assert all(h.get("X-Goog-Api-Key") == "K" for _, _, h in drive.calls)
    assert not any("key" in p for _, p, _ in drive.calls)  # never in the URL


def test_include_suffix_and_non_recursive(drive):
    assert sorted(PublicDriveFolder(FOLDER, session=drive, include=".mp3")) == [
        "a.mp3",
        "sub/c.mp3",
        "sub/d.mp3",
    ]
    assert sorted(PublicDriveFolder(FOLDER, session=drive, recursive=False)) == [
        "a.mp3",
        "b.txt",
    ]


def test_media_url_and_repr_do_not_leak_key_in_repr(drive):
    f = PublicDriveFolder(FOLDER, api_key="SECRET", session=drive)
    assert "SECRET" not in repr(f)
    assert f.media_url("a.mp3").endswith("key=SECRET")


def test_key_comes_from_env_by_default(drive, monkeypatch):
    monkeypatch.setenv("PYDRIVEDOL_API_KEY", "ENVKEY")
    f = PublicDriveFolder(FOLDER)
    f._session = drive  # stands in for the default session
    list(f)
    assert drive.calls[0][2]["X-Goog-Api-Key"] == "ENVKEY"


def test_sync_is_incremental(drive, tmp_path):
    f = PublicDriveFolder(FOLDER, session=drive)
    r1 = sync_to_dir(f, tmp_path, include=".mp3")
    assert sorted(r1.added) == ["a.mp3", "sub/c.mp3", "sub/d.mp3"]
    assert (tmp_path / "sub" / "c.mp3").read_bytes() == b"CC"
    assert not list(tmp_path.rglob("*.part"))

    media_before = sum(p.get("alt") == "media" for _, p, _ in drive.calls)
    r2 = sync_to_dir(f, tmp_path, include=".mp3")
    assert r2.downloaded == 0 and len(r2.unchanged) == 3
    assert sum(p.get("alt") == "media" for _, p, _ in drive.calls) == media_before

    drive.blobs["a"] = b"A2"
    drive.tree["ROOT123456"][0] = _item("a", "a.mp3", b"A2")
    (tmp_path / "sub" / "d.mp3").unlink()
    r3 = sync_to_dir(f, tmp_path, include=".mp3")
    assert r3.changed == ["a.mp3"] and r3.added == ["sub/d.mp3"]
    assert (tmp_path / "a.mp3").read_bytes() == b"A2"


def test_sync_prune_and_unsafe_names(drive, tmp_path):
    drive.tree["ROOT123456"].append(_item("e", "..", b"E"))
    drive.blobs["e"] = b"E"
    r = sync_to_dir(
        FOLDER, tmp_path, session=drive, include=lambda m: m["name"] != "b.txt"
    )
    assert "_.." in r.added and (tmp_path / "_..").exists()  # stays inside dest
    drive.tree["ROOT123456"] = [i for i in drive.tree["ROOT123456"] if i["id"] != "a"]
    r = sync_to_dir(FOLDER, tmp_path, session=drive, prune=True)
    assert "a.mp3" in r.removed and not (tmp_path / "a.mp3").exists()
    index = json.loads((tmp_path / ".pydrivedol" / "index.json").read_text())
    assert "a.mp3" not in index["files"]


def test_injected_session_gets_no_ambient_env_key(drive, monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "GEMINI")
    list(PublicDriveFolder(FOLDER, session=drive))
    assert all("X-Goog-Api-Key" not in h for _, _, h in drive.calls)


def test_error_text_does_not_contain_key(drive):
    f = PublicDriveFolder(FOLDER, api_key="SECRET", session=drive)
    assert "SECRET" not in repr(f) and all("SECRET" not in u for u, _, _ in drive.calls)


def test_case_and_file_vs_dir_collisions_get_distinct_local_names(drive):
    drive.tree["ROOT123456"] += [_item("z1", "A.mp3", b"1"), _item("z2", "sub", b"2")]
    names = list(PublicDriveFolder(FOLDER, session=drive))
    assert len({n.casefold() for n in names}) == len(names)
    assert not any(n == "sub" for n in names)  # would clash with the sub/ directory


def test_prune_refuses_empty_listing_and_narrower_include_does_not_prune(drive, tmp_path):
    sync_to_dir(FOLDER, tmp_path, session=drive)
    r = sync_to_dir(FOLDER, tmp_path, session=drive, include=".mp3", prune=True)
    assert r.removed == [] and (tmp_path / "b.txt").exists()
    drive.tree["ROOT123456"] = []
    with pytest.raises(ValueError, match="empty"):
        sync_to_dir(FOLDER, tmp_path, session=drive, prune=True)
    assert (tmp_path / "a.mp3").exists()


def test_one_failed_download_does_not_stop_the_rest(drive, tmp_path):
    drive.fail.add("a")
    r = sync_to_dir(FOLDER, tmp_path, session=drive)
    assert "a.mp3" in r.failed and "sub/c.mp3" in r.added
    assert not list(tmp_path.rglob("*.pydrivedol-part"))
    drive.fail.clear()
    assert sync_to_dir(FOLDER, tmp_path, session=drive).added == ["a.mp3"]


def test_corrupt_index_is_rebuilt(drive, tmp_path):
    sync_to_dir(FOLDER, tmp_path, session=drive)
    (tmp_path / ".pydrivedol" / "index.json").write_text("{trunc")
    assert sync_to_dir(FOLDER, tmp_path, session=drive).downloaded > 0


def _with_case_duplicate(drive):
    drive.blobs["a2"] = b"AAA"  # same bytes as "a", different name (case-only)
    drive.tree["ROOT123456"].insert(1, _item("a2", "A~a2.MP3", b"AAA"))


def test_dedupe_md5_skips_content_already_mirrored(drive, tmp_path):
    _with_case_duplicate(drive)
    media_before = sum(p.get("alt") == "media" for _, p, _ in drive.calls)
    r = sync_to_dir(FOLDER, tmp_path, session=drive, include=".mp3", dedupe="md5")
    assert sorted(r.added) == ["a.mp3", "sub/c.mp3", "sub/d.mp3"]
    assert r.duplicates == {"A~a2.MP3": "a.mp3"}
    assert sum(p.get("alt") == "media" for _, p, _ in drive.calls) - media_before == 3
    assert sorted(p.name for p in tmp_path.iterdir() if p.suffix.lower() == ".mp3") == ["a.mp3"]
    r2 = sync_to_dir(FOLDER, tmp_path, session=drive, include=".mp3", dedupe="md5")
    assert r2.downloaded == 0 and r2.duplicates == {"A~a2.MP3": "a.mp3"}  # still reported, still not fetched


def test_dedupe_is_off_by_default_and_validated(drive, tmp_path):
    _with_case_duplicate(drive)
    r = sync_to_dir(FOLDER, tmp_path, session=drive, include=".mp3")
    assert "A~a2.MP3" in r.added and r.duplicates == {}
    with pytest.raises(ValueError, match="dedupe"):
        sync_to_dir(FOLDER, tmp_path, session=drive, dedupe="sha1")


def test_dedupe_keeps_a_file_already_mirrored_as_unchanged(drive, tmp_path):
    _with_case_duplicate(drive)
    sync_to_dir(FOLDER, tmp_path, session=drive, include=".mp3")  # both mirrored, no dedupe
    r = sync_to_dir(FOLDER, tmp_path, session=drive, include=".mp3", dedupe="md5")
    assert "A~a2.MP3" in r.unchanged and r.duplicates == {}  # never deletes what is there


def test_dedupe_prefers_the_file_already_on_disk_over_listing_order(drive, tmp_path):
    sync_to_dir(FOLDER, tmp_path, session=drive, include="a.mp3")
    _with_case_duplicate(drive)  # the twin is listed *before* a.mp3 now
    r = sync_to_dir(FOLDER, tmp_path, session=drive, include=".mp3", dedupe="md5")
    assert r.duplicates == {"A~a2.MP3": "a.mp3"} and not (tmp_path / "A~a2.MP3").exists()


def test_dedupe_never_skips_empty_files_or_files_without_md5(drive, tmp_path):
    drive.blobs.update(e1=b"", e2=b"", g1=b"G", g2=b"G")
    drive.tree["ROOT123456"] += [
        _item("e1", "e1.mp3", b""), _item("e2", "e2.mp3", b""),
        {**_item("g1", "g1.mp3"), "size": "1"}, {**_item("g2", "g2.mp3"), "size": "1"},  # no md5
    ]
    r = sync_to_dir(FOLDER, tmp_path, session=drive, include=".mp3", dedupe="md5")
    assert {"e1.mp3", "e2.mp3", "g1.mp3", "g2.mp3"} <= set(r.added) and r.duplicates == {}


def test_dedupe_twin_that_fails_or_vanishes_is_replaced_by_its_duplicate(drive, tmp_path):
    _with_case_duplicate(drive)
    drive.fail.add("a")  # the first twin cannot be downloaded
    r = sync_to_dir(FOLDER, tmp_path, session=drive, include=".mp3", dedupe="md5")
    assert "a.mp3" in r.failed and "A~a2.MP3" in r.added and r.duplicates == {}
    drive.fail.clear()
    sync_to_dir(FOLDER, tmp_path, session=drive, include=".mp3", dedupe="md5")
    drive.tree["ROOT123456"].pop(0)  # the first twin leaves Drive: the other is no longer a duplicate
    r = sync_to_dir(FOLDER, tmp_path, session=drive, include=".mp3", dedupe="md5")
    assert r.duplicates == {} and "A~a2.MP3" in r.unchanged


def test_dedupe_with_prune_does_not_delete_the_kept_twin(drive, tmp_path):
    _with_case_duplicate(drive)
    r = sync_to_dir(FOLDER, tmp_path, session=drive, include=".mp3", dedupe="md5", prune=True)
    assert r.removed == [] and (tmp_path / "a.mp3").exists() and r.duplicates == {"A~a2.MP3": "a.mp3"}


def _listing_within(seconds, fn):
    """Run ``fn`` in a thread, failing the test if it does not finish (a hang)."""
    import threading

    out = {}
    t = threading.Thread(target=lambda: out.setdefault("v", fn()), daemon=True)
    t.start()
    t.join(seconds)
    assert not t.is_alive(), "the listing did not finish"
    return out["v"]


def test_a_file_listed_before_a_folder_of_its_name_moves_the_folder_aside(drive):
    """A file ``sub`` listed before the folder ``sub``: renaming only the file under it
    could never free a name its folder blocks, so the listing hung. The folder's files
    now share one new folder name."""
    drive.tree["ROOT123456"].insert(0, _item("f", "sub", b"F"))
    names = _listing_within(5, lambda: list(PublicDriveFolder(FOLDER, session=drive)))
    assert "sub" in names
    moved = [n for n in names if n.endswith(("/c.mp3", "/d.mp3"))]
    assert len(moved) == 2 and len({n.rsplit("/", 1)[0] for n in moved}) == 1
    assert not any(n.startswith("sub/") for n in moved)


def test_the_reserved_names_match_in_any_case(drive):
    drive.tree["ROOT123456"] += [
        _item("r", ".PYDRIVEDOL", b"r"),
        _item("p", "a.mp3.PYDRIVEDOL-PART", b"p"),
    ]
    names = set(PublicDriveFolder(FOLDER, session=drive))
    assert {"_.PYDRIVEDOL", "_a.mp3.PYDRIVEDOL-PART"} <= names


def test_names_that_differ_only_in_unicode_form_get_two_local_names(drive):
    import unicodedata

    nfc, nfd = (unicodedata.normalize(f, "café.txt") for f in ("NFC", "NFD"))
    drive.tree["ROOT123456"] += [_item("n1", nfc, b"1"), _item("n2", nfd, b"2")]
    names = list(PublicDriveFolder(FOLDER, session=drive))
    folded = [unicodedata.normalize("NFC", n).casefold() for n in names]
    assert len(set(folded)) == len(folded)


def test_a_folder_moved_aside_comes_back_in_one_run_when_the_file_goes(drive, tmp_path):
    """The file ``sub`` must be pruned before the folder ``sub``'s files are written."""
    drive.tree["ROOT123456"].insert(0, _item("f", "sub", b"F"))
    drive.blobs["f"] = b"F"
    first = sync_to_dir(FOLDER, tmp_path, session=drive)
    assert not first.failed and (tmp_path / "sub").is_file()
    drive.tree["ROOT123456"] = [i for i in drive.tree["ROOT123456"] if i["id"] != "f"]
    again = sync_to_dir(FOLDER, tmp_path, session=drive, prune=True)
    assert not again.failed
    assert (tmp_path / "sub" / "c.mp3").read_bytes() == b"CC"
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("sub~")]


def _old_mirror_with_two_forms(drive, tmp_path):
    """A mirror the old naming wrote: ``café.txt`` in NFC and NFD as two index entries.
    Returns ``(nfc, nfd, index_path)``, or skips where the two are not one disk file."""
    import os
    import unicodedata

    nfc, nfd = (unicodedata.normalize(f, "café.txt") for f in ("NFC", "NFD"))
    drive.tree["ROOT123456"].append(_item("n1", nfc, b"one"))
    drive.blobs["n1"] = b"one"
    sync_to_dir(FOLDER, tmp_path, session=drive)
    if not (tmp_path / nfd).exists() or not os.path.samefile(tmp_path / nfc, tmp_path / nfd):
        pytest.skip("this disk keeps NFC and NFD names apart")
    index_path = tmp_path / ".pydrivedol" / "index.json"
    index = json.loads(index_path.read_text())
    index["files"][nfd] = index["files"][nfc]
    index_path.write_text(json.dumps(index))
    (tmp_path / nfc).write_bytes(b"the other file's bytes")
    return nfc, nfd, index_path


def test_a_mirror_that_stored_two_unicode_forms_as_one_file_is_repaired(drive, tmp_path):
    """The listed name is fetched again, and the other name is dropped from the index,
    never unlinked (on this disk it is the listed file)."""
    nfc, nfd, index_path = _old_mirror_with_two_forms(drive, tmp_path)
    r = sync_to_dir(FOLDER, tmp_path, session=drive, prune=True)
    assert (tmp_path / nfc).read_bytes() == b"one" and nfc in r.changed
    assert nfd not in json.loads(index_path.read_text())["files"]
    again = sync_to_dir(FOLDER, tmp_path, session=drive)
    assert nfc in again.unchanged  # repaired once, not fetched on every run


def test_a_failed_repair_download_is_tried_again_next_run(drive, tmp_path):
    nfc, _, _ = _old_mirror_with_two_forms(drive, tmp_path)
    drive.fail.add("n1")
    assert nfc in sync_to_dir(FOLDER, tmp_path, session=drive).failed
    drive.fail.discard("n1")
    r = sync_to_dir(FOLDER, tmp_path, session=drive)
    assert nfc in r.changed and (tmp_path / nfc).read_bytes() == b"one"


def test_on_a_case_sensitive_disk_a_renamed_file_leaves_its_old_name_to_prune(drive, tmp_path):
    drive.tree["ROOT123456"].append(_item("p", "Photo.jpg", b"P"))
    drive.blobs["p"] = b"P"
    sync_to_dir(FOLDER, tmp_path, session=drive)
    if (tmp_path / "photo.jpg").exists():
        pytest.skip("this disk folds case")
    drive.tree["ROOT123456"][-1] = _item("p", "photo.jpg", b"P")
    r = sync_to_dir(FOLDER, tmp_path, session=drive, prune=True)
    assert "Photo.jpg" in r.removed and not (tmp_path / "Photo.jpg").exists()
    assert (tmp_path / "photo.jpg").read_bytes() == b"P"
