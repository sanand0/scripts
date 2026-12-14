from datetime import date, datetime, timezone
import json
from pathlib import Path
import sqlite3
from unittest.mock import patch

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import activities
import usage


def test_usage_evidence_excludes_background_and_uses_completion_date(tmp_path, monkeypatch):
    db_path = tmp_path / "usage.sqlite"
    monkeypatch.setenv("USAGE_DB", str(db_path))
    monkeypatch.setattr(activities, "TASK_SNAPSHOTS", tmp_path)
    task = {"record": "task", "account": "me", "listId": "list", "id": "task1", "status": "completed",
            "completed": "2026-12-12T03:00:00Z", "title": "Finish draft"}
    for day in ("2026-12-13", "2026-12-14"):
        (tmp_path / f"{day}.jsonl").write_text(json.dumps(task) + "\n")
    start = datetime(2026, 12, 12, tzinfo=timezone.utc)
    context = activities.Context(start.date(), start, datetime(2026, 12, 13, tzinfo=timezone.utc), 100, True)
    with sqlite3.connect(db_path) as db:
        db.executescript(usage.SCHEMA)
        db.executemany(usage.INSERT, [
            ("2026-12-12T01:00:00+00:00", "me", "phone", "org.readera", action, None, None,
             None, None, "phone", str(index), "archive", "2026-12-12")
            for index, action in enumerate(("ACTIVITY_RESUMED", "FOREGROUND_SERVICE_START"))
        ])
        db.executemany(usage.INSERT, [
            ("2026-12-12T02:00:00+00:00", "agent", "graphene", "LocalMCP2", "bash", None, result,
             None, None, "localmcp", str(index), "archive", "2026-12-12")
            for index, result in enumerate(("ok", "error"))
        ])
    rows = activities.collect_usage(context)
    assert any("ReadEra: foreground activity resumes ×1" in row.activity for row in rows)
    assert any("errors ×1" in row.activity and "[agent · usage.sqlite/localmcp" in row.activity for row in rows)
    assert any(row.type == "task" and "marked complete (1): Finish draft" in row.activity for row in rows)
    assert "chats no indexed evidence yet" in rows[0].activity


def test_usage_patch_preserves_prior_episodes_without_index(tmp_path, monkeypatch):
    monkeypatch.setenv("USAGE_DB", str(tmp_path / "missing.sqlite"))
    monkeypatch.setattr(activities, "TASK_SNAPSHOTS", tmp_path)
    start = activities.day_bounds(date(2026, 12, 12))[0]
    row = activities.Activity(start, "usage", "Prior episode", "usage", "prior")
    path = tmp_path / "2026-12-12.tsv"
    activities.write_report(path, start.date(), [row], start)
    assert activities.patch_reports(tmp_path, ["usage"], start, 100, 7) == 1
    text = path.read_text()
    assert "Prior episode" in text
    assert "usage.sqlite unavailable" in text
    assert activities.patch_reports(tmp_path, ["usage"], start, 100, 7) == 0


def test_browser_activity_appends_non_graphene_device_and_keeps_three_columns(tmp_path):
    rows = [
        {"timestamp": "2026-12-10T01:00:00Z", "title": "Example", "url": "https://example.com", "device": "phone"},
        {"timestamp": "2026-12-10T01:01:00Z", "title": "Example", "url": "https://example.com", "device": "graphene"},
    ]
    context = activities.Context(
        date(2026, 12, 10),
        datetime(2026, 12, 10, tzinfo=timezone.utc),
        datetime(2026, 12, 11, tzinfo=timezone.utc),
        20,
        True,
    )
    with patch.object(activities, "command_json", return_value=rows):
        result = activities.collect_browser(context)

    assert len(result) == 2
    assert any(" · phone" in row.activity for row in result)
    assert any(" · graphene" not in row.activity for row in result)

    output = tmp_path / "activities.tsv"
    activities.write_report(output, context.day, result, context.start)
    lines = [line for line in output.read_text().splitlines() if not line.startswith("#")]
    assert lines[0] == "Time\tType\tActivity"
    assert all(len(line.split("\t")) == 3 for line in lines[1:])


def test_shell_log_survives_legacy_history_failure_and_keeps_failures(tmp_path):
    now = datetime.now().astimezone().replace(microsecond=0)
    shell_logs = tmp_path / ".local/share/sanand-scripts/shell"
    shell_logs.mkdir(parents=True)
    path = shell_logs / f"fish-{now:%Y-%m}.jsonl"
    events = [
        {
            "time": (now + activities.dt.timedelta(seconds=index)).isoformat(),
            "duration_ms": 1,
            "status": 1 if index == 0 else 0,
            "pipestatus": [1] if index == 0 else [0],
            "cwd": str(tmp_path),
            "command": "false" if index == 0 else f"uv run tool-{index}",
            "host": "graphene",
            "session": "test",
            "terminal": "plain",
        }
        for index in range(5)
    ]
    path.write_text("".join(json.dumps(event) + "\n" for event in events))
    context = activities.Context(
        now.date(),
        now - activities.dt.timedelta(minutes=1),
        now + activities.dt.timedelta(minutes=5),
        20,
        True,
    )
    failed_history = activities.subprocess.CompletedProcess(
        args=["fish"], returncode=1, stdout=b"", stderr=b"history unavailable"
    )
    with (
        patch.object(activities.Path, "home", return_value=tmp_path),
        patch.object(activities.subprocess, "run", return_value=failed_history),
        patch.object(activities, "eprint"),
    ):
        activities.SHELL_CACHE = None
        activities.preload_shell_commands(context.start, context.end)
        result = activities.collect_shell(context)

    assert len(activities.SHELL_CACHE[2]) == 5
    assert any("[failed: 1]" in item.activity for item in result)


def test_shell_logs_skip_legacy_history_after_logging_begins(tmp_path):
    now = datetime.now().astimezone().replace(microsecond=0)
    shell_logs = tmp_path / ".local/share/sanand-scripts/shell"
    shell_logs.mkdir(parents=True)
    (shell_logs / f"fish-{now:%Y-%m}.jsonl").write_text(
        json.dumps({"time": now.isoformat(), "command": "uv run tool"}) + "\n"
    )
    context = activities.Context(
        now.date(), now + activities.dt.timedelta(seconds=1),
        now + activities.dt.timedelta(minutes=1), 20, True
    )
    with (
        patch.object(activities.Path, "home", return_value=tmp_path),
        patch.object(activities.subprocess, "run", side_effect=AssertionError("legacy history should not run")),
    ):
        activities.SHELL_CACHE = None
        activities.preload_shell_commands(context.start, context.end)


def test_feedly_actions_use_action_timestamp_and_ignore_pending(tmp_path, monkeypatch):
    monkeypatch.setattr(activities, "FEEDLY_ROOT", tmp_path)
    read = {"id": "a", "status": "read", "action_at": "2026-12-11T23:30:00+00:00",
            "title": "A useful article", "feed": "Example", "url": "https://example.com"}
    (tmp_path / "read-2026-12.jsonl").write_text(json.dumps(read) + "\n")
    (tmp_path / "pending.jsonl").write_text(json.dumps({**read, "id": "b", "status": "pending"}) + "\n")
    from datetime import timedelta
    tz = timezone(timedelta(hours=8))
    start = datetime(2026, 12, 12, tzinfo=tz)
    ctx = activities.Context(start.date(), start, start + timedelta(days=1), 20, True)
    result = activities.collect_feedly(ctx)
    assert len(result) == 1
    assert "Marked read: A useful article" in result[0].activity
    assert result[0].when == datetime(2026, 12, 12, 7, 30, tzinfo=tz)
