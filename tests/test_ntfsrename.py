"""ntfsrename on temporary folders: real rclone with a folder as "Drive", and local bash as "Plutonium"."""
import fcntl
import importlib.util
import json
import shutil
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest
from typer.testing import CliRunner

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_loader("ntfsrename", SourceFileLoader("ntfsrename", str(ROOT / "ntfsrename")))
NR = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = NR
SPEC.loader.exec_module(NR)
needs_rclone = pytest.mark.skipif(not shutil.which("rclone"), reason="rclone is not installed")


@pytest.fixture
def box(tmp_path, monkeypatch):
    class Box:
        docs, drive, plutonium = tmp_path / "Documents", tmp_path / "drive", tmp_path / "plutonium"
        repo = docs / "work"
        lock = tmp_path / "run.lock"

        def write(self, side, name, text="x"):
            path = getattr(self, side) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            return path

        def names(self, side):
            root = getattr(self, side)
            return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and ".drivegit" not in p.parts)

        def drivegit(self, tracked=()):
            self.write("repo", ".drivegit/config.json", json.dumps({"target": str(self.drive)}))
            self.write("repo", ".drivegit/state.json", json.dumps({"index": dict.fromkeys(tracked, "hash")}))

        def run(self, *args, code=0):
            result = CliRunner().invoke(NR.app, [str(arg) for arg in args])
            assert result.exit_code == code, (result.output, result.exception)
            return result.output

    b = Box()
    for folder in (b.docs, b.drive, b.plutonium):
        folder.mkdir()
    monkeypatch.setattr(NR, "DOCUMENTS", b.docs)
    monkeypatch.setattr(NR, "SYNC_LOCK", b.lock)
    monkeypatch.setattr(NR, "PLUTONIUM", ["bash"])
    monkeypatch.setattr(NR, "PLUTONIUM_DOCUMENTS", str(b.plutonium))
    return b


@pytest.mark.parametrize("old, new", [
    ("Cengage : Script - Notes.docx", "Cengage - Script - Notes.docx"),
    ("Reports: Armand.docx", "Reports - Armand.docx"),
    ("April 27, 6:54\u202fAM.pptx", "April 27, 6.54\u202fAM.pptx"),
    ("a:b.md", "a-b.md"),
    ("No experts?.docx", "No experts？.docx"),
    ('say "hi" <now>|*\\.md', "say 'hi' _now____.md"),
    (" Pricing .", "Pricing"),
    ("con.txt", "_con.txt"),
    ("COM1", "_COM1"),
    ("???", "？？？"),
    ("...", "_"),
    ("tab\there", "tab_here"),
])
def test_safe_names(old, new):
    assert not NR.is_safe(old)
    assert NR.safe_name(old) == new
    assert NR.is_safe(new)


@pytest.mark.parametrize("name", ["Commercial - 25th .docx", "console.log", "COM10", ".env", "naïve – ok.md"])
def test_names_that_windows_accepts_are_left_alone(name):
    assert NR.is_safe(name)


def test_dry_run_changes_nothing_then_a_run_renames_here_and_on_plutonium(box):
    box.write("docs", "a/it's $HOME: x.md")
    box.write("plutonium", "a/it's $HOME%3A x.md")
    assert "it's $HOME - x.md" in box.run("--dry-run")
    assert box.names("docs") == ["a/it's $HOME: x.md"]
    assert box.names("plutonium") == ["a/it's $HOME%3A x.md"]
    assert not box.lock.exists()
    box.run()
    assert box.names("docs") == box.names("plutonium") == ["a/it's $HOME - x.md"]
    assert "0 renamed, 0 blocked" in box.run()


def test_never_overwrites(box):
    for name in ("a: b.md", "a - b.md", "a : b.md"):
        box.write("docs", name, name)
    box.run()
    assert box.names("docs") == ["a - b-2.md", "a - b-3.md", "a - b.md"]
    assert (box.docs / "a - b.md").read_text() == "a - b.md"


def test_folders_are_renamed_after_their_contents_and_caches_are_skipped(box):
    box.write("docs", "x: y/p?.md")
    box.write("docs", "node_modules/q?.md")
    box.run()
    assert box.names("docs") == ["node_modules/q?.md", "x - y/p？.md"]


def test_names_that_differ_only_by_case_are_reported(box):
    box.write("docs", "A.md")
    box.write("docs", "a.md")
    assert "differs only by case" in box.run(code=1)
    assert box.names("docs") == ["A.md", "a.md"]


def test_plutonium_failure_changes_nothing_here(box, monkeypatch):
    box.write("docs", "a: b.md")
    monkeypatch.setattr(NR, "PLUTONIUM", ["false"])
    assert "--no-plutonium" in box.run(code=1)
    assert box.names("docs") == ["a: b.md"]
    box.run("--no-plutonium")
    assert box.names("docs") == ["a - b.md"]


def test_plutonium_file_is_never_overwritten(box):
    box.write("docs", "a: b.md")
    box.write("plutonium", "a%3A b.md", "old")
    box.write("plutonium", "a - b.md", "other")
    assert "Plutonium already has" in box.run(code=1)
    assert box.names("docs") == ["a: b.md"]
    assert (box.plutonium / "a - b.md").read_text() == "other"


def test_waits_for_a_running_sync(box):
    box.write("docs", "a: b.md")
    with box.lock.open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert "sync-plutonium.sh is running" in box.run(code=1)
    assert box.names("docs") == ["a: b.md"]


def test_only_the_given_paths(box):
    one, _ = box.write("docs", "a?.md"), box.write("docs", "b?.md")
    box.run(one)
    assert box.names("docs") == ["a？.md", "b?.md"]
    box.run(box.docs / "missing", code=2)


@needs_rclone
def test_drive_file_is_renamed_and_drivegit_command_is_shown(box):
    box.drivegit(tracked=["n/a: b.md"])
    box.write("repo", "n/a: b.md")
    box.write("drive", "n/a: b.md")
    box.write("repo", ".drivegit/remote-cache.json", "{}")
    output = box.run()
    assert box.names("drive") == ["n/a - b.md"]
    assert box.names("docs") == ["work/n/a - b.md"]
    assert not (box.repo / ".drivegit/remote-cache.json").exists()
    assert "(and in Drive)" in output and "drivegit add" in output and "--prune --dry-run" in output


@needs_rclone
def test_files_that_drive_lacks_or_already_renamed(box):
    box.drivegit()
    box.write("repo", "local: only.md")
    box.write("repo", "half: done.md")
    box.write("drive", "half - done.md")
    assert "drivegit add" not in box.run()
    assert box.names("docs") == ["work/half - done.md", "work/local - only.md"]
    assert box.names("drive") == ["half - done.md"]


@needs_rclone
@pytest.mark.parametrize("remote, message", [
    ({"a: b.md": "changed"}, "different contents"),
    ({"a: b.md": "x", "a - b.md": "x"}, "Drive already has"),
    ({"a - b.md": "someone else's"}, "different file"),
])
def test_drive_conflicts_are_blocked_but_other_files_continue(box, remote, message):
    box.drivegit()
    box.write("repo", "a: b.md")
    box.write("docs", "ok?.md")
    for name, text in remote.items():
        box.write("drive", name, text)
    assert message in box.run(code=1)
    assert box.names("docs") == ["ok？.md", "work/a: b.md"]
    assert box.names("drive") == sorted(remote)


@needs_rclone
def test_drivegit_accepts_the_suggested_commands(box, monkeypatch):
    """After a tracked file is renamed, drivegit's index follows without uploading or trashing anything."""
    import re, subprocess
    monkeypatch.setenv("PATH", f"{ROOT}:{__import__('os').environ['PATH']}")
    box.write("repo", "a: b.md")
    for command in (["init", str(box.drive)], ["add", "."], ["commit", "-m", "first"], ["push"]):
        subprocess.run(["drivegit", *command], cwd=box.repo, check=True, capture_output=True)
    command = re.search(r"new names: (.*)", box.run())[1]
    result = subprocess.run(command, shell=True, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0 to publish, 0 to trash" in result.stdout
    assert box.names("drive") == ["a - b.md"]
