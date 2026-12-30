"""phonerecordings: listing, naming, duplicate detection and safe saving. The phone and call are faked."""
import importlib.util
import json
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

SOURCE = Path(__file__).resolve().parents[1] / "phonerecordings"
SPEC = importlib.util.spec_from_loader("phonerecordings", SourceFileLoader("phonerecordings", str(SOURCE)))
PR = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PR
SPEC.loader.exec_module(PR)

SCREEN = "DCIM/ScreenRecorder/Screenrecorder-2026-12-30-09-19-06-741.mp4"
LISTING = "\n".join((
    "+0530",
    f"1798602795.9\t100\t248.2\t{SCREEN}",
    "1798599600.0\t50\t600.0\tRecordings/Voice it's 1.m4a",  # Written at 08:30, so it started at 08:20
    "1798599000.0\t50\t\tRecordings/broken.m4a",
    "1798599000.0\t50\t5\tRecordings/notes.txt",
    "END"))


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Folders, plus a fake phone, ffprobe and call. `calls_made` records each call command."""
    calls, notes, made, tags = tmp_path / "calls", tmp_path / "notes", [], {}
    calls.mkdir(), notes.mkdir()
    state = {"seconds": 248.0}

    def phone(script, output=subprocess.PIPE):
        if script.startswith("cd /sdcard && ffmpeg"):
            state["script"] = script
            output.write(b"opus")
            return b""
        return LISTING.encode()

    def probe(path):
        return {"seconds": state["seconds"], "source": tags.get(path.name)}

    monkeypatch.setattr(PR, "phone", phone)
    monkeypatch.setattr(PR, "probe", probe)
    monkeypatch.setattr(PR, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(PR.obs, "append_meeting_stage", lambda *a, **k: {"attempt": 1})
    monkeypatch.setattr(PR.subprocess, "run", lambda command, **k: made.append(command) or subprocess.CompletedProcess(command, 0))
    app = typer.Typer()
    app.command()(PR.main)

    def run(*args, **kwargs):
        return CliRunner().invoke(app, [*args, "--calls", str(calls), "--out", str(notes)], **kwargs)

    return type("Env", (), dict(calls=calls, notes=notes, made=made, tags=tags, state=state, run=staticmethod(run)))


def test_start_time_comes_from_the_name_or_the_end_minus_the_length():
    rows = PR.parse(LISTING)
    assert [row["start"] for row in rows[:2]] == ["2026-12-30T09:19:06+05:30", "2026-12-30T08:20:00+05:30"]
    assert not any("notes.txt" in row["path"] for row in rows)


def test_a_dropped_connection_is_not_a_short_list():
    with pytest.raises(typer.Exit):
        PR.parse(LISTING.removesuffix("\nEND"))


@pytest.mark.parametrize("title,expected", [
    ("Q: why? - Test", "Q why Test"), ("2026-12-30 Demo", "Demo"), ("  a/b\\c.  ", "a b c"), ("தமிழ் class", "தமிழ் class"), ("???", "")])
def test_titles_are_safe_on_windows(title, expected):
    assert PR.clean_title(title, "2026-12-30") == expected


def test_saves_and_transcribes(env):
    result = env.run("latest", "--title", "Demo", "--prompt", "Speakers: A")
    assert result.exit_code == 0, result.output
    assert (env.calls / "2026-12-30 Demo.opus").read_bytes() == b"opus"
    assert env.made[0][3:] == [str(SOURCE.with_name("call")), str(env.calls / "2026-12-30 Demo.opus"),
                               "--out", str(env.notes), "--prompt", "Speakers: A"]


def test_phone_paths_are_quoted(env):
    env.state["seconds"] = 600
    assert env.run("voice", "--title", "Voice").exit_code == 0
    assert "'Recordings/Voice it'\"'\"'s 1.m4a'" in env.state["script"]


def test_incomplete_audio_is_not_saved(env):
    env.state["seconds"] = 100
    assert env.run("latest", "--title", "Demo").exit_code == 1
    assert not list(env.calls.iterdir()) and not env.made


def test_a_renamed_finished_recording_is_not_paid_for_again(env):
    (env.calls / "2026-12-30 Renamed.opus").touch()
    env.tags["2026-12-30 Renamed.opus"] = SCREEN
    assert json.loads(env.run("--list", "--format", "json").stdout)[0]["status"] == "saved"
    note = env.notes / "2026-12-30 Renamed.md"
    note.write_text("---\ntranscription_status: incomplete\n---\n", encoding="utf-8")
    env.run("latest")
    assert len(env.made) == 1  # Resumes an interrupted transcript, without copying the audio again
    assert "script" not in env.state
    note.write_text("## Transcript\n", encoding="utf-8")
    assert env.run("latest").exit_code == 0
    assert len(env.made) == 1


def test_names_that_differ_only_by_case_are_refused(env):
    (env.calls / "2026-12-30 AI Tools.opus").touch()
    assert env.run("latest", "--title", "ai tools").exit_code == 2
    assert not env.made


@pytest.mark.parametrize("args", [(), ("latest",), ("nothing-like-this", "--title", "x"), ("recordings/", "--title", "x"), ("broken", "--title", "x")])
def test_unattended_runs_fail_instead_of_asking(env, args):
    assert env.run(*args).exit_code
    assert not env.made and not list(env.calls.iterdir())


def test_asks_for_the_recording_and_title(env, monkeypatch):
    monkeypatch.setattr(PR, "interactive", lambda: True)
    monkeypatch.setattr(PR, "suggest_title", lambda row: "Weekly sync")
    result = env.run(input="9\n\n\n")  # Out of range, then both defaults
    assert result.exit_code == 0 and "from 1 to 3" in result.output
    assert (env.calls / "2026-12-30 Weekly sync.opus").exists()


def test_prints_a_suggested_title_only(env, monkeypatch):
    monkeypatch.setattr(PR, "suggest_title", lambda row: "Weekly sync")
    assert env.run("latest", "--suggest").stdout.strip() == "Weekly sync"
    assert not env.made


def test_dry_run_changes_nothing(env):
    result = env.run("latest", "--title", "Demo", "--dry-run", "--format", "json")
    assert json.loads(result.stdout)["audio"].endswith("2026-12-30 Demo.opus")
    assert not env.made and not list(env.calls.iterdir())


@pytest.mark.parametrize("start,end,expected", [
    ("09:30", "10:30", ""),  # Starts after the recording: the nearest meeting is the wrong name
    ("09:00", "10:00", "Weekly sync")])
def test_suggests_only_an_event_that_covers_the_recording(monkeypatch, start, end, expected):
    event = {"summary": "Weekly: sync", **{key: {"dateTime": f"2026-12-30T{time}:00+05:30"} for key, time in (("start", start), ("end", end))}}
    monkeypatch.setattr(PR.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps({"items": [event]})))
    assert PR.suggest_title(PR.parse(LISTING)[0]) == expected
