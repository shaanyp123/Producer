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


# ---- the exact version, and going back --------------------------------------------

import importlib.util
import json
import subprocess
import sys


def test_it_installs_exactly_the_version_that_was_checked(tmp_path):
    async def go():
        updater, root, calls, restarts = rig(tmp_path)
        await updater.check()
        await updater.install()
        assert calls[-1] == f"https://codeload.github.com/shaanyp123/Producer/zip/{NEW}"      # that version, not "the newest by now"
        # If something else arrives (the branch moved, or the download was swapped), nothing is installed.
        other, root2, calls2, restarts2 = rig(tmp_path / "two", latest="c" * 40)
        await other.check()
        with pytest.raises(UpdateError, match="wasn't the version that was checked"):
            await other.install()
        assert (root2 / "producer" / "__main__.py").read_text() == "print('old')\n" and restarts2 == []
        assert not (root2 / "data" / "update" / "pending").exists()
    asyncio.run(go())


def updated(tmp_path):
    async def go():
        updater, root, calls, restarts = rig(tmp_path)
        (root / "rollback.py").write_text((__import__("pathlib").Path(__file__).resolve().parents[1] / "rollback.py").read_text())
        (root / "start.bat").write_text("old start\r\n")
        updater.installed = {"sha": SHA, "branch": "main", "files": ["producer/__main__.py", "producer/gone.py", "start.bat"]}
        await updater.check()
        await updater.install()
        return updater, root, restarts
    return asyncio.run(go())


def test_an_update_keeps_what_is_needed_to_undo_it_until_it_is_seen_working(tmp_path):
    updater, root, restarts = updated(tmp_path)
    folder = root / "data" / "update"
    assert (root / "producer" / "__main__.py").read_text() == "print('new')\n" and not (root / "producer" / "gone.py").exists()
    journal = json.loads((folder / "journal.json").read_text())
    assert journal["sha"] == NEW and journal["before"]["sha"] == SHA
    assert sorted(journal["replaced"]) == ["producer/__main__.py", "start.bat"] and journal["added"] == ["README.md"] and journal["removed"] == ["producer/gone.py"]
    assert (folder / "pending").read_text() == NEW and updater.can_go_back
    assert not list(root.rglob("*.new"))
    updater.confirm_working()                                # it ran for a while: the update worked
    assert not (folder / "pending").exists() and updater.can_go_back                 # you can still go back by hand


def test_an_update_that_will_not_start_is_undone_by_the_stand_alone_script(tmp_path):
    updater, root, restarts = updated(tmp_path)
    (root / "producer" / "__main__.py").write_text("this is not python (((")         # the worst case: Producer itself is broken
    out = subprocess.run([sys.executable, str(root / "rollback.py")], capture_output=True, text=True, cwd=root)
    assert out.returncode == 0 and "Went back to the previous version (3 files put back)" in out.stdout
    assert (root / "producer" / "__main__.py").read_text() == "print('old')\n"
    assert (root / "producer" / "gone.py").read_text() == "old file\n" and (root / "start.bat").read_bytes() == b"old start\r\n"
    assert not (root / "README.md").exists()                                          # what the update added is gone
    assert (root / ".env").read_text() == "ANTHROPIC_API_KEY=secret\n" and (root / "data" / "state.json").read_text() == "{}"
    folder = root / "data" / "update"
    assert json.loads((folder / "installed.json").read_text())["sha"] == SHA and not (folder / "pending").exists()
    assert "no earlier version" in subprocess.run([sys.executable, str(root / "rollback.py")], capture_output=True, text=True, cwd=root).stdout

    async def after():
        calls = []
        again = Updater(root, lambda: None, fetch=lambda url, accept=None: NEW.encode())
        assert again.view()["undone"] == NEW[:7] and again.view()["version"] == SHA[:7]
        await again.check()
        assert again.status == "available" and "didn't start properly" in again.message     # it says so, and doesn't pretend to be current
    asyncio.run(after())


def test_going_back_by_hand_and_what_the_script_refuses_to_touch(tmp_path):
    updater, root, restarts = updated(tmp_path)

    async def go():
        updater.confirm_working()
        updater.status = "current"                           # Producer has restarted since the update
        assert updater.view()["can_go_back"]
        did = await updater.go_back()
        assert "Went back to the previous version" in did and len(restarts) == 2
        assert (root / "producer" / "__main__.py").read_text() == "print('old')\n"
        updater.status = "current"
        with pytest.raises(UpdateError, match="no earlier version"):
            await updater.go_back()
        live, root2, _, _ = rig(tmp_path / "live", blocked=lambda: "You're live.")
        with pytest.raises(UpdateError, match="live"):
            await live.go_back()
    asyncio.run(go())
    # A journal that names files outside the program is ignored, whoever wrote it.
    root = tmp_path / "evil"
    folder = root / "data" / "update"
    (folder / "previous").mkdir(parents=True)
    (root / ".env").write_text("KEY=keep")
    (root / "data" / "state.json").write_text("{}")
    (folder / "journal.json").write_text(json.dumps({"sha": NEW, "before": {}, "added": [".env", "data/state.json", "../outside.txt", "C:/x", "a/../../b"],
                                                     "replaced": [".env", "../../etc/passwd"], "removed": []}))
    (tmp_path / "outside.txt").write_text("keep")
    spec = importlib.util.spec_from_file_location("rb", __import__("pathlib").Path(__file__).resolve().parents[1] / "rollback.py")
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    module.roll_back(root)
    assert (root / ".env").read_text() == "KEY=keep" and (root / "data" / "state.json").exists() and (tmp_path / "outside.txt").read_text() == "keep"


def test_a_full_disk_part_way_changes_nothing(tmp_path, monkeypatch):
    async def go():
        updater, root, calls, restarts = rig(tmp_path)
        await updater.check()
        real, count = type(root).write_bytes, [0]

        def failing(self, data):
            count[0] += 1
            if count[0] == 2:
                raise OSError("disk full")
            return real(self, data)

        monkeypatch.setattr(type(root), "write_bytes", failing)
        with pytest.raises(UpdateError, match="Couldn't write"):
            await updater.install()
        monkeypatch.undo()
        assert (root / "producer" / "__main__.py").read_text() == "print('old')\n" and (root / "producer" / "gone.py").exists()
        assert not list(root.rglob("*.new")) and not (root / "data" / "update" / "pending").exists() and restarts == []
    asyncio.run(go())


def test_the_list_of_working_parts_holds_exact_versions(tmp_path):
    from producer.updater import write_known_good
    assert write_known_good(tmp_path) == 0 and not (tmp_path / "known-good.txt").exists()      # not a private install: left alone
    (tmp_path / "pyvenv.cfg").write_text("home = x\n")
    count = write_known_good(tmp_path)
    lines = (tmp_path / "known-good.txt").read_text().splitlines()
    assert count == len(lines) > 3 and all("==" in line and " " not in line for line in lines)
    assert any(line.lower().startswith("fastapi==") for line in lines) and not any(line.lower().startswith("pip==") for line in lines)
