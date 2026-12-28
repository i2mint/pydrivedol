"""Bytes are stored as given; the client secrets and the saved login are two files."""

import json
from datetime import datetime, timedelta

import pytest
from test_wrapped import FOLDER, FakeDrive, FakeFile

import pydrivedol.base as B
from pydrivedol.base import GDStore

EVERY_BYTE = bytes(range(256))


class _Utf8File(FakeFile):
    """Encodes text as PyDrive2 does by default."""

    def SetContentString(self, content, encoding="utf-8"):
        self["content"] = content.encode(encoding)


class _Drive(FakeDrive):
    def CreateFile(self, meta):
        return _as_utf8(super().CreateFile(meta))


def _as_utf8(file):
    file.__class__ = _Utf8File
    return file


def test_a_store_writes_the_exact_bytes():
    drive = _Drive()
    store = GDStore(FOLDER, drive=drive)
    store["dir/new.bin"] = EVERY_BYTE
    assert store["dir/new.bin"] == EVERY_BYTE
    store["dir/new.bin"] = EVERY_BYTE[::-1]  # an update of the same file
    assert store["dir/new.bin"] == EVERY_BYTE[::-1]
    assert [f["title"] for f in drive.files.values()].count("new.bin") == 1


def test_with_pydrive2_files_new_and_updated(monkeypatch):
    """PyDrive2's own file class sends the bytes and the type of the name, and the
    temporary file is closed before it is removed (Windows refuses otherwise)."""
    files = pytest.importorskip("pydrive2.files")
    sent, removed_while_open = [], []

    class File(files.GoogleDriveFile):
        def _send(self, param=None):
            body = self._BuildMediaBody()
            sent.append((body.mimetype(), body.getbytes(0, body.size())))
            self.UpdateMetadata({"id": "id1", "alternateLink": "link"})

        _FilesInsert = _FilesUpdate = _send

    class Drive:
        def ListFile(self, params):
            found = [{"id": "id1"}] if sent else []
            return type("Listing", (), {"GetList": lambda self: found})()

        def CreateFile(self, meta):
            self.file = File(metadata=meta)
            return self.file

    drive = Drive()
    monkeypatch.setattr(GDStore, "_refresh_cache", lambda self: None)
    remove = B.os.remove

    def checked_remove(path):
        removed_while_open.append(not drive.file.content.closed)
        remove(path)

    monkeypatch.setattr(B.os, "remove", checked_remove)
    store = GDStore(FOLDER, drive=drive)
    store["a.png"] = EVERY_BYTE
    store["a.png"] = EVERY_BYTE[::-1]
    assert sent == [("image/png", EVERY_BYTE), ("image/png", EVERY_BYTE[::-1])]
    assert removed_while_open == [False, False]
    for name in ("a.csv.gz", "a.tgz", "a.svgz", "README"):
        sent.clear()
        store[name] = EVERY_BYTE
        store[name] = EVERY_BYTE
        assert len(sent) == 2 and sent[0] == sent[1], name


SECRETS = {
    "installed": {
        "client_id": "made-up-id",
        "client_secret": "made-up-value",
        "auth_uri": "https://example.com/auth",
        "token_uri": "https://example.com/token",
        "redirect_uris": ["http://localhost"],
    }
}


@pytest.fixture
def logins(monkeypatch):
    """PyDrive2's own GoogleAuth, with the browser step faked: the client ids it signed in with."""
    auth = pytest.importorskip("pydrive2.auth")
    client = pytest.importorskip("oauth2client.client")
    signed_in = []

    class Auth(auth.GoogleAuth):
        beside_secrets = True

        def LocalWebserverAuth(self, *args, **kwargs):
            self.LoadClientConfigFile()
            assert self.settings.get("get_refresh_token") or not self.beside_secrets
            signed_in.append(self.client_config["client_id"])
            self.credentials = client.OAuth2Credentials(
                access_token="t",
                client_id="made-up-id",
                client_secret="made-up-value",
                refresh_token="r",
                token_expiry=datetime.utcnow() + timedelta(days=1),
                token_uri="https://example.com/token",
                user_agent=None,
            )

        def Authorize(self):
            pass

    monkeypatch.setattr(B, "GoogleAuth", Auth)
    monkeypatch.setattr(B, "GoogleDrive", lambda gauth: gauth)
    return signed_in


def test_the_login_is_saved_beside_the_client_secrets(tmp_path, logins):
    secrets = tmp_path / "client_secrets.json"
    secrets.write_text(json.dumps(SECRETS))
    B._init_google_drive(str(secrets))
    assert json.loads(secrets.read_text()) == SECRETS
    saved = tmp_path / "client_secrets.login.json"
    assert json.loads(saved.read_text())["access_token"] == "t"
    drive = B._init_google_drive(str(secrets))
    assert logins == ["made-up-id"]  # signed in once, then read from the saved login
    assert drive.credentials.access_token == "t"


def test_a_saved_login_file_is_still_accepted(tmp_path, logins):
    secrets = tmp_path / "client_secrets.json"
    secrets.write_text(json.dumps(SECRETS))
    B._init_google_drive(str(secrets))
    mine = tmp_path / "mycreds.txt"
    mine.write_text((tmp_path / "client_secrets.login.json").read_text())
    assert B._init_google_drive(str(mine)).credentials.access_token == "t"
    assert len(logins) == 1


def test_the_settings_file_is_read(tmp_path, logins, monkeypatch):
    secrets = tmp_path / "other_secrets.json"
    secrets.write_text(json.dumps(SECRETS))
    settings = tmp_path / "settings.yaml"
    settings.write_text(f"client_config_file: '{secrets.as_posix()}'\n")
    login = tmp_path / "login.json"
    monkeypatch.setattr(B.GoogleAuth, "beside_secrets", False)
    B._init_google_drive(str(login), str(settings))
    assert logins == ["made-up-id"] and login.exists()


def test_a_service_account_key_as_credentials_file_says_what_to_use(tmp_path, logins):
    key = tmp_path / "service-account-key.json"
    key.write_text(json.dumps({"type": "service_account", "client_email": "a@b.c"}))
    with pytest.raises(ValueError, match="drive_from_service_account"):
        B.GDReader(FOLDER, credentials_file=str(key))
    assert logins == []  # refused before any sign-in
