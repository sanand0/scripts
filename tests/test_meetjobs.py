import importlib.util
import datetime as dt
import json
import os
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_loader("meetjobs", SourceFileLoader("meetjobs", str(ROOT / "meetjobs")))
meetjobs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(meetjobs)


def test_meeting_stage_logs_attempt_and_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("SANAND_MEETING_JOBS_DIR", str(tmp_path))
    with meetjobs.obs.meeting_stage("2026-11-10 Team sync", "call", inputs=["recording.opus"]):
        pass
    try:
        with meetjobs.obs.meeting_stage("2026-11-10 Team sync", "call"):
            raise RuntimeError("offline")
    except RuntimeError:
        pass

    rows = meetjobs.obs.read_meeting_events()
    assert [(row["attempt"], row["status"]) for row in rows] == [
        (1, "running"), (1, "complete"), (2, "running"), (2, "failed")
    ]
    assert rows[-1]["error"] == "RuntimeError: offline"


def test_backfill_and_report_match_calendar_end(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("SANAND_MEETING_JOBS_DIR", str(tmp_path / "jobs"))
    transcript_dir = tmp_path / "Dropbox/notes/transcripts"
    transcript_dir.mkdir(parents=True)
    transcript = transcript_dir / "2026-11-10 Team sync.md"
    transcript.write_text("# Transcript\n")
    time = dt.datetime.fromisoformat("2026-11-10T11:05:00+08:00").timestamp()
    os.utime(transcript, (time, time))
    (tmp_path / "Documents/data/work").mkdir(parents=True)
    (tmp_path / "Documents/data/work/calendar-2026-11.jsonl").write_text(json.dumps({
        "id": "event-1", "title": "Team sync",
        "time": "2026-11-10T10:00:00+08:00", "end_time": "2026-11-10T11:00:00+08:00",
    }) + "\n")
    meetjobs.obs.append_meeting_stage("2026-11-10 Team sync", "meetcall", "complete",
        start="2026-11-10T10:00:00+08:00", end="2026-11-10T11:05:00+08:00",
        calendar_event_id="event-1")

    assert meetjobs.backfill("2026-11-01", "2026-12-01") == 1
    rows = meetjobs.report("2026-11-01", "2026-12-01", "json")
    assert rows[0]["time_from_meeting_end_seconds"] == 300
    assert rows[0]["stages"]["transcript"]["status"] == "complete"
    assert json.loads(capsys.readouterr().out.splitlines()[-1])[0]["job"] == "2026-11-10 Team sync"
    assert meetjobs.backfill("2026-11-01", "2026-12-01") == 0


def test_report_counts_attempts_across_month_files(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("SANAND_MEETING_JOBS_DIR", str(tmp_path / "jobs"))
    for start in ("2026-11-30T23:59:00+08:00", "2026-12-01T00:01:00+08:00"):
        row = meetjobs.obs.append_meeting_stage("2026-11-30 Late meeting", "call", "running", start=start)
        meetjobs.obs.append_meeting_stage("2026-11-30 Late meeting", "call", "complete",
            start=start, end=start, attempt=row["attempt"])
    rows = meetjobs.report("2026-11-30", "2026-12-01", "json")
    assert rows[0]["stages"]["call"]["attempts"] == 2
    capsys.readouterr()
