"""Read a Drive folder over the plain Drive v3 REST API, and mirror it to disk.

No PyDrive2 and no OAuth flow: a folder shared "anyone with the link" needs only an API
key; a private folder works the same way with an authorized session (for instance
``google.auth.transport.requests.AuthorizedSession``) passed as ``session=``. That
``session`` is the one seam between the two; everything else is shared.

>>> folder = PublicDriveFolder(folder_url, api_key=key)       # doctest: +SKIP
>>> list(folder)                                              # doctest: +SKIP
['intro.mp3', 'clips/a.mp4']
>>> folder.meta('clips/a.mp4')['size']                        # doctest: +SKIP
>>> report = sync_to_dir(folder, 'mirror/', include={'.mp4'})  # doctest: +SKIP
>>> report.added, report.changed, report.unchanged            # doctest: +SKIP
"""

import hashlib
import json
import os
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Optional, Union
from urllib.parse import urlencode

import requests

from pydrivedol.base import _FOLDER_MIMETYPE, _extract_folder_id, _q

#: Drive v3 files endpoint.
DRIVE_V3_FILES = "https://www.googleapis.com/drive/v3/files"

#: Environment variables the default key resolver reads, in order.
API_KEY_ENV_VARS = ("PYDRIVEDOL_API_KEY", "GOOGLE_API_KEY")

#: Metadata requested for every file in a listing.
LISTING_FIELDS = ("id", "name", "mimeType", "size", "modifiedTime", "md5Checksum")

#: Items Drive returns per listing page (its maximum).
LISTING_PAGE_SIZE = 1000

#: Values of ``sync_to_dir(dedupe=...)``: off, or skip content already mirrored under another path.
DEDUPE_MODES = (None, "md5")

#: Name of the (name -> md5) index :func:`sync_to_dir` keeps inside the mirror.
SYNC_INDEX_NAME = ".pydrivedol/index.json"

#: Suffix of the temporary file a download streams into.
PART_SUFFIX = ".pydrivedol-part"

#: Top-level name reserved for the mirror's own bookkeeping.
_RESERVED_NAME = ".pydrivedol"

#: Bytes read per chunk when streaming a download to disk.
DOWNLOAD_CHUNK_SIZE = 1 << 20

#: Retries of a transient failure (429/5xx) on the default session.
SESSION_RETRIES = 4

#: Seconds before a Drive request times out.
REQUEST_TIMEOUT = 60

_GOOGLE_NATIVE_PREFIX = "application/vnd.google-apps."


def _default_session():
    """A ``requests.Session`` that retries transient Drive errors with backoff."""
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry

    session = requests.Session()
    retry = Retry(
        total=SESSION_RETRIES,
        backoff_factor=1,
        status_forcelist=(429, 500, 502, 503, 504),
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def env_api_key() -> Optional[str]:
    """The default API-key resolver: the first of :data:`API_KEY_ENV_VARS` that is set."""
    for name in API_KEY_ENV_VARS:
        if os.environ.get(name):
            return os.environ[name]
    return None


def _as_filter(include) -> Callable[[dict], bool]:
    """Normalise ``include`` (None, a suffix or suffixes, or a predicate on the metadata)."""
    if include is None:
        return lambda meta: True
    if callable(include):
        return include
    suffixes = tuple(
        s.lower() for s in ([include] if isinstance(include, str) else include)
    )
    return lambda meta: meta["name"].lower().endswith(suffixes)


def _fold(path: str) -> str:
    """What two paths must differ in to be two files on a macOS or Windows disk: case
    and Unicode normalization (``café`` typed as NFC or NFD is one name there)."""
    return unicodedata.normalize("NFC", path).casefold()


def _safe_name(name: str) -> str:
    """A Drive name as one path component (Drive allows ``/``, ``..`` and NUL in names).

    >>> [_safe_name(n) for n in ("a/b", "..", ".PYDRIVEDOL", "x.mp3.PYDRIVEDOL-PART")]
    ['a_b', '_..', '_.PYDRIVEDOL', '_x.mp3.PYDRIVEDOL-PART']
    """
    name = name.replace("/", "_").replace("\\", "_").replace("\0", "_")
    folded = _fold(name)
    reserved = ("", ".", "..", _fold(_RESERVED_NAME))
    if folded in reserved or folded.endswith(_fold(PART_SUFFIX)):
        return "_" + name
    return name


def _is_free(path: str, taken: set) -> bool:
    """No taken file has this path (any case), and it is not inside a taken file."""
    key = _fold(path)
    if key in taken or key + "/" in taken:
        return False
    parts = key.split("/")
    return not any("/".join(parts[:i]) in taken for i in range(1, len(parts)))


def _tag(text: str) -> str:
    return "~" + hashlib.sha256(text.encode()).hexdigest()[:6]


class PublicDriveFolder(Mapping):
    """Read-only ``Mapping[path, bytes]`` over a Drive folder, through Drive v3 REST.

    Keys are paths inside the folder (``"sub/file.mp3"``); Google-native documents
    (Docs, Sheets, ...) have no bytes and are left out.

    Args:
        url_or_id: the folder's URL or its id.
        api_key: a string, a zero-argument callable returning one, or ``None`` for
            :func:`env_api_key`. Never shown in ``repr``. Not needed when ``session``
            authenticates the requests.
        session: a ``requests``-compatible session; default a plain
            ``requests.Session``. Pass an ``AuthorizedSession`` to read private folders.
        recursive: descend into subfolders.
        include: ``None``, a suffix or collection of suffixes, or a predicate
            ``meta -> bool`` (``meta`` holds ``name``, ``mimeType``, ...).
    """

    def __init__(
        self,
        url_or_id: str,
        *,
        api_key: Union[str, Callable[[], Optional[str]], None] = None,
        session=None,
        recursive: bool = True,
        include=None,
    ):
        self.folder_id = _extract_folder_id(url_or_id) or url_or_id.strip()
        self._api_key = api_key
        self._own_session = session is None
        self._session = session if session is not None else _default_session()
        self.recursive = recursive
        self._include = _as_filter(include)

    def __repr__(self):
        return f"{type(self).__name__}({self.folder_id!r}, recursive={self.recursive})"

    # -- request plumbing -------------------------------------------------------------

    def _key(self) -> Optional[str]:
        key = self._api_key
        if key is False:  # explicitly: never send a key
            return None
        if callable(key):
            return key()
        if key:
            return key
        # An injected session authenticates itself: do not add an ambient key to it.
        return env_api_key() if self._own_session else None

    def _params(self, **params) -> dict:
        return params

    def _headers(self) -> dict:
        key = self._key()
        return {"X-Goog-Api-Key": key} if key else {}

    def _get(self, url: str, **params):
        response = self._session.get(
            url,
            params=self._params(**params),
            headers=self._headers(),
            timeout=REQUEST_TIMEOUT,
            stream=False,
        )
        response.raise_for_status()
        return response

    # -- listing ----------------------------------------------------------------------

    def _children(self, folder_id: str) -> Iterator[dict]:
        page_token = None
        while True:
            params = dict(
                q=f"{_q(folder_id)} in parents and trashed = false",
                pageSize=LISTING_PAGE_SIZE,
                fields=f"nextPageToken, files({','.join(LISTING_FIELDS)})",
                supportsAllDrives="true",
                includeItemsFromAllDrives="true",
                orderBy="name,createdTime",
            )
            if page_token:
                params["pageToken"] = page_token
            data = self._get(DRIVE_V3_FILES, **params).json()
            yield from data.get("files", ())
            page_token = data.get("nextPageToken")
            if not page_token:
                return

    def _walk(self, folder_id: str, prefix: str = "") -> Iterator[tuple[str, dict]]:
        for item in self._children(folder_id):
            path = prefix + _safe_name(item["name"])
            if item["mimeType"] == _FOLDER_MIMETYPE:
                if self.recursive:
                    yield from self._walk(item["id"], path + "/")
            elif not item["mimeType"].startswith(_GOOGLE_NATIVE_PREFIX):
                if self._include(item):
                    yield path, item

    @cached_property
    def _index(self) -> dict[str, dict]:
        """``path -> metadata``, listed once; call :meth:`refresh` to list again.

        Paths are unique case-insensitively (macOS/Windows disks fold case), and no
        path is also a directory prefix of another.
        """
        index: dict[str, dict] = {}
        taken: set[str] = set()  # folded file paths and directory prefixes
        folders: dict[str, str] = {}  # folded folder path as listed -> the path it got

        def placed(path: str) -> str:
            """``path`` with each folder moved aside where a file already has its name
            (renaming only the file could never free a name its folder blocks)."""
            parts, out = path.split("/"), ""
            for i, part in enumerate(parts[:-1]):
                listed = _fold("/".join(parts[: i + 1]))
                if listed not in folders:
                    candidate, n = out + part, 0
                    while _fold(candidate) in taken:  # a file has this folder's name
                        candidate = out + part + _tag(listed) + (f"~{n}" if n else "")
                        n += 1
                    folders[listed] = candidate
                out = folders[listed] + "/"
            return out + parts[-1]

        for path, item in self._walk(self.folder_id):
            path = placed(path)
            candidate, n = path, 0
            while not _is_free(candidate, taken):
                stem, dot, ext = path.rpartition(".")
                tag = f"~{item['id'][:6]}" + (f"~{n}" if n else "")
                candidate = f"{stem}{tag}.{ext}" if dot else f"{path}{tag}"
                n += 1
            taken.add(_fold(candidate))
            parts = _fold(candidate).split("/")
            taken.update("/".join(parts[:i]) + "/" for i in range(1, len(parts)))
            index[candidate] = item
        return index

    def refresh(self) -> "PublicDriveFolder":
        """Forget the cached listing so the next access lists the folder again."""
        self.__dict__.pop("_index", None)
        return self

    # -- Mapping ----------------------------------------------------------------------

    def __iter__(self):
        return iter(self._index)

    def __len__(self):
        return len(self._index)

    def __contains__(self, path):
        return path in self._index

    def __getitem__(self, path: str) -> bytes:
        return self._get(
            self._media_endpoint(path), alt="media", supportsAllDrives="true"
        ).content

    # -- file-level extras ------------------------------------------------------------

    def meta(self, path: str) -> dict:
        """Metadata of one file: ``id``, ``name``, ``size`` (int), ``modifiedTime``, ``md5Checksum``..."""
        item = dict(self._index[path])
        if "size" in item:
            item["size"] = int(item["size"])
        return item

    def _media_endpoint(self, path: str) -> str:
        return f"{DRIVE_V3_FILES}/{self._index[path]['id']}"

    def media_url(self, path: str) -> str:
        """The ``alt=media`` URL of a file, for a server that proxies ``Range`` requests.

        It embeds the API key when one is configured: hand it to trusted server code only.
        """
        params = {"alt": "media", "supportsAllDrives": "true"}
        key = self._key()
        if key:
            params["key"] = key
        return f"{self._media_endpoint(path)}?{urlencode(params)}"

    def check_access(self) -> dict:
        """Fetch the folder itself; raises ``requests.HTTPError`` (404/403) if unreachable.

        A listing of a folder the key cannot see may come back empty rather than failing.
        """
        return self._get(
            f"{DRIVE_V3_FILES}/{self.folder_id}",
            fields="id,name,mimeType",
            supportsAllDrives="true",
        ).json()

    def download_to(self, path: str, dest: Union[str, Path]) -> Path:
        """Stream a file to ``dest`` atomically (a temporary file, then a rename)."""
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + PART_SUFFIX)
        try:
            response = self._session.get(
                self._media_endpoint(path),
                params=self._params(alt="media", supportsAllDrives="true"),
                headers=self._headers(),
                timeout=REQUEST_TIMEOUT,
                stream=True,
            )
            response.raise_for_status()
            with open(part, "wb") as f:
                for chunk in response.iter_content(DOWNLOAD_CHUNK_SIZE):
                    f.write(chunk)
            os.replace(part, dest)
        finally:
            part.unlink(missing_ok=True)
        return dest


@dataclass
class SyncReport:
    """What :func:`sync_to_dir` did, as lists of folder-relative paths."""

    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)  # path -> error text
    #: ``dedupe="md5"`` only: path skipped -> the already-mirrored path with the same md5
    duplicates: dict[str, str] = field(default_factory=dict)

    @property
    def downloaded(self) -> int:
        return len(self.added) + len(self.changed)


def _change_token(meta: dict) -> Optional[str]:
    """What says a file changed: its md5, else its modified time (None if neither)."""
    return meta.get("md5Checksum") or meta.get("modifiedTime")


def _dedupe_md5(meta: dict) -> Optional[str]:
    """The md5 to dedupe on: absent for a file with no md5 and for an empty file (all empty files are alike, and each is wanted)."""
    if str(meta.get("size")) == "0":
        return None
    return meta.get("md5Checksum") or None


def _load_index(path: Path) -> dict:
    """The index as ``{"files": {path: token}, "recursive": bool}``; empty if absent or corrupt."""
    try:
        data = json.loads(path.read_text())
        if isinstance(data.get("files"), dict):
            return data
    except (OSError, ValueError, AttributeError):
        pass
    return {"files": {}}


def _save_index(path: Path, index: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(index, indent=1))
    os.replace(tmp, path)


def _inside(root: Path, path: Path) -> bool:
    return path.resolve().is_relative_to(root.resolve())


def sync_to_dir(
    folder: Union[PublicDriveFolder, str],
    dest: Union[str, Path],
    *,
    include=None,
    index_name: str = SYNC_INDEX_NAME,
    prune: bool = False,
    dedupe: Optional[str] = None,
    **folder_kwargs,
) -> SyncReport:
    """Mirror a Drive folder into ``dest``, downloading only what is new or changed.

    An index (path -> md5) is kept in ``dest``, so a re-run with nothing changed
    downloads nothing. A file is fetched when it is absent locally or its md5 differs
    from the indexed one. A file that fails to download is reported in
    ``SyncReport.failed`` and the rest carry on.

    Args:
        folder: a :class:`PublicDriveFolder`, or a folder URL/id (then built with
            ``folder_kwargs``: ``api_key``, ``session``, ``recursive``).
        dest: the local directory (created if needed).
        include: as for :class:`PublicDriveFolder`; applied on top of the folder's own.
        index_name: index file, relative to ``dest``.
        prune: also delete local files this mirror downloaded that are no longer in the
            folder. Narrowing ``include`` never prunes; an empty listing, or a change of
            ``recursive`` since the last run, refuses to prune.
        dedupe: ``"md5"`` skips a file whose ``md5Checksum`` is already mirrored under
            another path, in any folder (``IMG_1.heic`` and ``IMG_1.HEIC``, or
            ``2023/x.pdf`` and ``archive/x.pdf``): the first path in listing order is
            kept (one already on disk wins), the rest are reported in
            ``SyncReport.duplicates`` as ``{skipped: kept}`` and do not exist locally.
            Off by default. Files with no md5, and empty files, are never skipped; a
            file mirrored before ``dedupe`` was turned on stays and is not reported.
    """
    if dedupe not in DEDUPE_MODES:
        raise ValueError(f"dedupe must be one of {DEDUPE_MODES}, got {dedupe!r}")
    if not isinstance(folder, PublicDriveFolder):
        folder = PublicDriveFolder(folder, **folder_kwargs)
    keep = _as_filter(include)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    index_path = dest / index_name
    index = _load_index(index_path)
    files = index["files"]

    folder.check_access()
    listing = folder.refresh()._index  # everything the folder exposes
    report = SyncReport()
    listed = {_fold(p): p for p in listing}
    # A mirror written before names were folded by case and Unicode form may hold two
    # index entries for ONE disk file (``café.txt`` in NFC and NFD on macOS), holding
    # whichever wrote last. The other name is dropped from the index, never unlinked
    # (it is the listed file), and the listed one loses its entry, so it is fetched
    # again, and again next run if that download fails. Where the two names are two
    # files (a case-sensitive disk), the stale one is left for prune.
    for path in [p for p in files if p not in listing and _fold(p) in listed]:
        twin = listed[_fold(path)]
        if _same_file(dest / path, dest / twin):
            files.pop(path)
            files.pop(twin, None)
    # prune first: a file that leaves the listing may hold the name of a folder that
    # comes back (``sub`` moved aside, then the file ``sub`` deleted), so it must be
    # gone before that folder's files are written
    if prune:
        if not listing:
            raise ValueError("refusing to prune: the folder listing is empty")
        if index.get("recursive", folder.recursive) != folder.recursive:
            raise ValueError(
                "refusing to prune: `recursive` differs from the last sync"
            )
        for path in sorted(set(files) - set(listing)):
            target = dest / path
            if _inside(dest, target):
                target.unlink(missing_ok=True)
                _prune_empty_dirs(target.parent, dest)
            files.pop(path)
            report.removed.append(path)
    mirrored_md5: dict[
        str, str
    ] = {}  # md5 -> a path already mirrored with that content
    if dedupe == "md5":
        for path, meta in listing.items():
            token = _change_token(meta)
            if (
                keep(meta)
                and _dedupe_md5(meta)
                and files.get(path) == token
                and _inside(dest, dest / path)
                and (dest / path).is_file()
            ):
                mirrored_md5.setdefault(_dedupe_md5(meta), path)
    for path, meta in listing.items():
        if not keep(meta):
            continue
        local = dest / path
        if not _inside(dest, local):
            report.failed[path] = "path escapes the destination"
            continue
        token = _change_token(meta := folder.meta(path))
        if (
            local.is_file()
            and files.get(path) == token
            and token is not None
        ):
            report.unchanged.append(path)
            continue
        existed = local.is_file()
        md5 = _dedupe_md5(meta) if dedupe == "md5" else None
        if md5 and not existed and md5 in mirrored_md5:
            report.duplicates[path] = mirrored_md5[md5]
            files.pop(path, None)  # a stale index entry for a path we no longer mirror
            continue
        try:
            folder.download_to(path, local)
        except (requests.RequestException, OSError) as e:
            report.failed[path] = type(e).__name__
            continue
        (report.changed if existed else report.added).append(path)
        if md5:
            mirrored_md5.setdefault(md5, path)
        files[path] = token
        _save_index(index_path, index)  # survives an interrupted run
    index["recursive"] = folder.recursive
    _save_index(index_path, index)
    return report


def _same_file(a: Path, b: Path) -> bool:
    """Both exist and are one file on this disk (one name folding to the other)."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _prune_empty_dirs(directory: Path, root: Path) -> None:
    root = root.resolve()
    while (
        directory.resolve() != root
        and directory.is_dir()
        and not any(directory.iterdir())
    ):
        directory.rmdir()
        directory = directory.parent
