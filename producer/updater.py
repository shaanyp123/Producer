"""One-click updates: fetch the newest version from GitHub and swap it in.

What it touches: only Producer's own program files. It never reads, changes or
uploads `.env` (keys and passwords), `data/` (widgets and settings) or `.venv/`.
It only ever talks to GitHub, over HTTPS, and sends nothing but the request.

The files are fetched by this program rather than a web browser, so Windows
does not mark them as "downloaded from the internet" and there is nothing to
unblock afterwards.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import shutil
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable

REPO = "shaanyp123/Producer"
DEFAULT_BRANCH = "claude/admiring-thompson-1mmqu1"
CHANNEL_FILE = "update-channel.txt"   # one line: the branch updates come from
RESTART_CODE = 42                     # start.bat starts Producer again when it sees this

# Never written, replaced or deleted by an update, whatever the download contains.
PROTECTED = {".env", "data", ".venv", ".git"}
MUST_CONTAIN = {"producer/__main__.py", "start.bat"}
MAX_DOWNLOAD = 30_000_000
MAX_UNPACKED = 60_000_000
MAX_FILES = 2_000
_SHA = re.compile(r"^[0-9a-f]{40}$")
_BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,120}$")


class UpdateError(Exception):
    """An update that could not be done. The message is shown in the control panel."""


def _fetch(url: str, accept: str | None = None) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "updater", **({"Accept": accept} if accept else {})})
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 (https only, fixed hosts)
        data = response.read(MAX_DOWNLOAD + 1)
    if len(data) > MAX_DOWNLOAD:
        raise UpdateError("The download was much bigger than expected, so it was not used.")
    return data


def _safe_parts(name: str) -> tuple[str, ...] | None:
    """The path inside the download, without its top folder. None if it must be skipped."""
    if "\\" in name or ":" in name or name.startswith("/"):
        raise UpdateError("The download contained an unexpected file name, so it was not used.")
    parts = PurePosixPath(name).parts[1:]  # drop "Producer-<branch>/"
    if not parts:
        return None
    if any(part in ("..", ".") for part in parts):
        raise UpdateError("The download contained an unexpected file name, so it was not used.")
    if parts[0] in PROTECTED or parts[0].lower() in PROTECTED:
        return None
    return parts


def read_download(blob: bytes) -> tuple[dict[str, bytes], str | None]:
    """Check the downloaded ZIP and return ({relative path: contents}, version id)."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile:
        raise UpdateError("The download was damaged. Try again.") from None
    files: dict[str, bytes] = {}
    total = 0
    with archive:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        if len(infos) > MAX_FILES:
            raise UpdateError("The download had far more files than expected, so it was not used.")
        for info in infos:
            parts = _safe_parts(info.filename)
            if parts is None:
                continue
            total += info.file_size
            if total > MAX_UNPACKED:
                raise UpdateError("The download was much bigger than expected, so it was not used.")
            data = archive.read(info)
            if parts[-1].lower().endswith(".bat"):
                # Windows needs these line endings in .bat files.
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            files["/".join(parts)] = data
        comment = archive.comment.decode("ascii", "ignore").strip()
    if not MUST_CONTAIN <= set(files):
        raise UpdateError("The download doesn't look like Producer, so it was not used.")
    for name, data in files.items():
        if name.endswith(".py"):
            try:
                compile(data, name, "exec")
            except (SyntaxError, ValueError):
                raise UpdateError("The new version has a mistake in it, so it was not installed. Nothing changed.") from None
    return files, comment if _SHA.match(comment) else None


class Updater:
    def __init__(
        self,
        root: Path,
        restart: Callable[[], Any],
        blocked: Callable[[], str | None] = lambda: None,
        fetch: Callable[..., bytes] = _fetch,
    ) -> None:
        self.root = root
        self.folder = root / "data" / "update"
        self.restart = restart
        self.blocked = blocked      # returns a reason not to update right now, or None
        self.fetch = fetch
        self.status = "unknown"     # unknown | checking | current | available | installing | restarting | error
        self.message = ""
        self.latest: str | None = None
        self.on_change: Callable[[], Any] | None = None
        self.installed = self._read_installed()

    # ---- where this copy stands ---------------------------------------------

    def _read_installed(self) -> dict[str, Any]:
        try:
            saved = json.loads((self.folder / "installed.json").read_text(encoding="utf-8"))
            return saved if isinstance(saved, dict) else {}
        except (OSError, ValueError):
            return {}

    @property
    def branch(self) -> str:
        try:
            line = (self.root / CHANNEL_FILE).read_text(encoding="utf-8").strip().splitlines()[0].strip()
        except (OSError, IndexError):
            return DEFAULT_BRANCH
        return line if _BRANCH.match(line) and ".." not in line else DEFAULT_BRANCH

    @property
    def developer_copy(self) -> bool:
        return (self.root / ".git").exists()

    def view(self) -> dict[str, Any]:
        version = self.installed.get("sha")
        return {
            "status": self.status,
            "message": self.message,
            "version": version[:7] if isinstance(version, str) else None,
            "latest": self.latest[:7] if self.latest else None,
            "can_install": self.status not in ("installing", "restarting", "checking") and not self.developer_copy,
            "developer_copy": self.developer_copy,
        }

    async def _set(self, status: str, message: str = "") -> None:
        self.status, self.message = status, message
        if self.on_change:
            await self.on_change()

    # ---- checking -----------------------------------------------------------

    async def check(self, quiet: bool = False) -> None:
        """Ask GitHub what the newest version is. `quiet` is the check made at startup."""
        if self.status in ("checking", "installing", "restarting"):
            return
        previous = (self.status, self.message)
        await self._set("checking")
        url = f"https://api.github.com/repos/{REPO}/commits/heads/{self.branch}"
        try:
            text = (await asyncio.to_thread(self.fetch, url, "application/vnd.github.sha")).decode("ascii", "ignore").strip()
            if not _SHA.match(text):
                raise UpdateError("GitHub gave an unexpected answer.")
        except (UpdateError, OSError, urllib.error.URLError, ValueError):
            if quiet:
                await self._set(*previous)
            else:
                await self._set("error", "Couldn't reach GitHub to check. Try again in a minute.")
            return
        self.latest = text
        if self.installed.get("sha") == text:
            await self._set("current", "You have the newest version.")
        elif self.installed.get("sha"):
            await self._set("available", "A newer version is ready.")
        else:
            # This copy was installed by hand, so there is no record of which version it is.
            await self._set("available", "Click update once so Producer knows which version it has.")

    # ---- installing ---------------------------------------------------------

    async def install(self) -> str:
        if self.developer_copy:
            raise UpdateError("This is a developer copy, so it updates through git instead.")
        if self.status in ("installing", "restarting"):
            raise UpdateError("An update is already running.")
        reason = self.blocked()
        if reason:
            raise UpdateError(reason)
        await self._set("installing", "Downloading the new version…")
        try:
            url = f"https://codeload.github.com/{REPO}/zip/refs/heads/{self.branch}"
            try:
                blob = await asyncio.to_thread(self.fetch, url)
            except (OSError, urllib.error.URLError, ValueError):
                raise UpdateError("Couldn't download the update. Check your internet and try again.") from None
            files, sha = await asyncio.to_thread(read_download, blob)
            await asyncio.to_thread(self._swap_in, files, sha)
        except UpdateError as err:
            await self._set("error", str(err))
            raise
        except OSError:
            await self._set("error", "Couldn't write the new files. Is the Producer folder read-only or open in another program?")
            raise UpdateError(self.message) from None
        await self._set("restarting", "Updated. Producer is restarting…")
        self.restart()
        return "Updated. Producer is restarting…"

    def _swap_in(self, files: dict[str, bytes], sha: str | None) -> None:
        root = self.root
        self.folder.mkdir(parents=True, exist_ok=True)
        # Keep one copy of what is being replaced, in data/update/previous.
        previous = self.folder / "previous"
        shutil.rmtree(previous, ignore_errors=True)
        for name in files:
            current = root / name
            if current.is_file():
                keep = previous / name
                keep.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(current, keep)
        for name, data in files.items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".new")
            tmp.write_bytes(data)
            os.replace(tmp, target)
        # Files the last update installed that are no longer part of Producer.
        for name in self.installed.get("files") or []:
            if not isinstance(name, str) or name in files:
                continue
            try:
                parts = _safe_parts("x/" + name)
            except UpdateError:
                continue
            if parts:
                root.joinpath(*parts).unlink(missing_ok=True)
        self.installed = {"sha": sha, "branch": self.branch, "files": sorted(files)}
        tmp = self.folder / "installed.tmp"
        tmp.write_text(json.dumps(self.installed, indent=1), encoding="utf-8")
        os.replace(tmp, self.folder / "installed.json")
