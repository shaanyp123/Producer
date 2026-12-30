import asyncio
import io
import zipfile

import pytest

from producer.updater import UpdateError, Updater, read_download

SHA = "a" * 40
NEW = "b" * 40


def make_zip(files, comment=NEW, top="Producer-branch/"):
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w") as z:
        for name, data in files.items():
            z.writestr(top + name if top else name, data)
        z.comment = comment.encode()
    return blob.getvalue()


GOOD = {"producer/__main__.py": "print('new')\n", "start.bat": "@echo off\necho hi\n", "README.md": "new readme"}


def rig(tmp_path, files=GOOD, latest=NEW, blocked=lambda: None):
    root = tmp_path / "Producer"
    (root / "producer").mkdir(parents=True)
    (root / "data").mkdir()
    (root / "producer" / "__main__.py").write_text("print('old')\n")
    (root / "producer" / "gone.py").write_text("old file\n")
    (root / ".env").write_text("ANTHROPIC_API_KEY=secret\n")
    (root / "data" / "state.json").write_text("{}")
    calls, restarts = [], []

    def fetch(url, accept=None):
        calls.append(url)
        if isinstance(files, Exception):
            raise files
        return latest.encode() if "api.github.com" in url else make_zip(files)

    return Updater(root, lambda: restarts.append(1), blocked, fetch), root, calls, restarts


def test_update_replaces_program_files_and_keeps_private_ones(tmp_path):
    up, root, calls, restarts = rig(tmp_path, {**GOOD, ".env": "ANTHROPIC_API_KEY=stolen", "data/state.json": "wiped"})
    up.installed = {"sha": SHA, "files": ["producer/__main__.py", "producer/gone.py", ".env", "../outside.txt"]}
    (tmp_path / "outside.txt").write_text("keep")
    asyncio.run(up.check())
    assert up.status == "available" and up.view()["latest"] == NEW[:7]
    asyncio.run(up.install())
    assert restarts == [1] and up.status == "restarting"
    assert (root / "producer" / "__main__.py").read_text() == "print('new')\n"
    assert (root / "start.bat").read_bytes() == b"@echo off\r\necho hi\r\n"      # Windows line endings
    assert not (root / "producer" / "gone.py").exists()                             # no longer part of Producer
    assert (root / ".env").read_text() == "ANTHROPIC_API_KEY=secret\n"              # never touched
    assert (root / "data" / "state.json").read_text() == "{}"
    assert (tmp_path / "outside.txt").read_text() == "keep"
    assert (root / "data" / "update" / "previous" / "producer" / "__main__.py").read_text() == "print('old')\n"
    assert all(url.startswith(("https://api.github.com/", "https://codeload.github.com/")) for url in calls)
    again = Updater(root, lambda: None, fetch=up.fetch)
    asyncio.run(again.check())
    assert again.status == "current" and again.view()["version"] == NEW[:7]


@pytest.mark.parametrize("files", [
    {"producer/__main__.py": "def broken(:\n", "start.bat": "x"},      # would not start
    {"README.md": "not producer"},                                     # wrong contents
    {**GOOD, "../evil.py": "x"},                                       # tries to write outside the folder
    {**GOOD, "C:/evil.py": "x"},
])
def test_bad_downloads_change_nothing(tmp_path, files):
    up, root, _, restarts = rig(tmp_path, files)
    with pytest.raises(UpdateError):
        asyncio.run(up.install())
    assert not restarts and up.status == "error"
    assert (root / "producer" / "__main__.py").read_text() == "print('old')\n"
    assert not (tmp_path / "evil.py").exists()


def test_damaged_zip_and_no_internet(tmp_path):
    with pytest.raises(UpdateError):
        read_download(b"not a zip")
    up, root, _, restarts = rig(tmp_path, OSError("offline"))
    asyncio.run(up.check(quiet=True))
    assert up.status == "unknown"                 # the startup check fails silently
    asyncio.run(up.check())
    assert up.status == "error"
    with pytest.raises(UpdateError):
        asyncio.run(up.install())
    assert not restarts


def test_no_update_while_live_or_in_a_developer_copy(tmp_path):
    up, root, calls, restarts = rig(tmp_path, blocked=lambda: "You're live.")
    with pytest.raises(UpdateError, match="live"):
        asyncio.run(up.install())
    assert not calls
    up.blocked = lambda: None
    (root / ".git").mkdir()
    with pytest.raises(UpdateError):
        asyncio.run(up.install())
    assert not restarts and not up.view()["can_install"]


def test_channel_file_picks_the_branch(tmp_path):
    up, root, calls, _ = rig(tmp_path)
    (root / "update-channel.txt").write_text("main\n")
    asyncio.run(up.check())
    assert calls[-1].endswith("/commits/heads/main")
    (root / "update-channel.txt").write_text("../../other/repo\n")
    assert up.branch != "../../other/repo"
