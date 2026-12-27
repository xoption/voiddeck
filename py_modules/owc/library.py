"""Saved and community mapping profiles. Runs in the plugin, as the normal user."""
import os
import re
import ssl
import tempfile
import urllib.parse
import urllib.request
from typing import List

from . import profiles

COMMUNITY_DB_URL = "https://github.com/OpenWinControls/CommunityProfiles/releases/latest/download/owcdb.txt"
COMMUNITY_BASE_URL = "https://raw.githubusercontent.com/OpenWinControls/CommunityProfiles/refs/heads/main/"
MAX_DOWNLOAD = 512 * 1024
CA_FILES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/ssl/cert.pem")
BACKUP_NAME = "Before voiddeck"

_PROFILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.\-]{0,59}")


class LibraryError(Exception):
    pass


def http_get(url: str) -> bytes:
    # Decky's bundled Python doesn't know where the system keeps its certificates.
    ca = next((p for p in CA_FILES if os.path.exists(p)), None)
    req = urllib.request.Request(url, headers={"User-Agent": "voiddeck"})
    try:
        with urllib.request.urlopen(req, timeout=15, context=ssl.create_default_context(cafile=ca)) as r:
            data = r.read(MAX_DOWNLOAD + 1)
    except OSError as e:  # URLError is one too
        raise LibraryError(f"download failed: {e}") from e
    if len(data) > MAX_DOWNLOAD:
        raise LibraryError("download too large")
    return data


def merge(cfg: dict, text: str) -> dict:
    """The config with a profile's mappings put in, and what was skipped."""
    try:
        new, warnings = profiles.import_yaml(cfg, text)
    except ValueError as e:
        raise LibraryError(str(e)) from e
    return {"config": new, "warnings": warnings}


class Library:
    def __init__(self, folder: str, fetch=http_get):
        self.folder = folder
        self._fetch = fetch

    def _path(self, name) -> str:
        if not isinstance(name, str) or not _PROFILE_NAME.fullmatch(name):
            raise LibraryError("invalid profile name (use letters, digits, spaces, _ . and -)")
        return os.path.join(self.folder, name + ".yaml")

    def names(self) -> List[str]:
        if not os.path.isdir(self.folder):
            return []
        found = (f[:-5] for f in os.listdir(self.folder) if f.endswith(".yaml"))
        return sorted((n for n in found if _PROFILE_NAME.fullmatch(n)), key=str.lower)

    def save(self, name: str, cfg: dict) -> None:
        path = self._path(name)
        text = profiles.export_yaml(cfg)
        os.makedirs(self.folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.folder, prefix=".profile-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, path)
        except BaseException:
            os.unlink(tmp)
            raise

    def back_up_once(self, cfg: dict) -> None:
        """Keep the mapping found on the first ever read, so there is always a way back to it."""
        if not os.path.isdir(self.folder):
            self.save(BACKUP_NAME, cfg)

    def load(self, name: str, cfg: dict) -> dict:
        with open(self._path(name), encoding="utf-8") as f:
            return merge(cfg, f.read(MAX_DOWNLOAD))

    def delete(self, name: str) -> None:
        try:
            os.remove(self._path(name))
        except FileNotFoundError:
            pass

    # -- community profiles -------------------------------------------------------------------

    @staticmethod
    def _safe_remote_name(name) -> bool:
        return (isinstance(name, str) and 0 < len(name) <= 120 and name not in (".", "..")
                and "/" not in name and "\\" not in name)

    def community_names(self, ctype: int) -> List[str]:
        if ctype not in (1, 2):
            raise LibraryError("unknown controller type")
        text = self._fetch(COMMUNITY_DB_URL).decode("utf-8", "replace")
        names = []
        for line in text.splitlines()[1:]:  # the first line is the database version
            parts = line.strip().split("/")
            if len(parts) == 2 and parts[0] == f"v{ctype}" and self._safe_remote_name(parts[1]):
                names.append(parts[1])
        return sorted(names, key=str.lower)

    def community_load(self, ctype: int, name: str, cfg: dict) -> dict:
        if ctype not in (1, 2) or not self._safe_remote_name(name):
            raise LibraryError("invalid profile name")
        url = f"{COMMUNITY_BASE_URL}v{ctype}/{urllib.parse.quote(name, safe='')}.yaml"
        return merge(cfg, self._fetch(url).decode("utf-8", "replace"))
