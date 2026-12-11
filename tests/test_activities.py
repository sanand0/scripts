from datetime import date, datetime, timezone
import json
from pathlib import Path
from unittest.mock import patch

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import activities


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
