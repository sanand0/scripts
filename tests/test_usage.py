"""Usage source replay and pre-cleanup snapshot contracts."""

import gzip
import importlib.machinery
import importlib.util
import json
import sqlite3
import sys
import tomllib
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import usage


def load_script(name):
    path = Path(usage.HERE, name)
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    sys.modules[name] = module
    loader.exec_module(module)
    return module


def test_usage_replays_partitions_and_matches_phone(tmp_path):
    def put(path, *rows):
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))

    history = tmp_path / "browsing.db"
    phone = tmp_path / "app_usage--phone.jsonl"
    localmcp = tmp_path / "events-2026-12.jsonl.gz"
    skilluse = tmp_path / "skilluse.tsv"
    with sqlite3.connect(history) as db:
        db.execute("CREATE TABLE activity(timestamp, url, device, visit_key, record_id, sort_visit_time, activity_source)")
        db.executemany("INSERT INTO activity VALUES (?, ?, ?, ?, ?, ?, ?)", [
            ("2026-12-10T01:00:00Z", "https://tools.s-anand.net/music/", "phone", "synced", "a", 1, "history"),
            ("2026-12-10T01:00:00Z", "https://tools.s-anand.net/music/", "phone", "synced", "b", 1, "history"),
            ("2026-12-10T02:00:00Z", "https://s-anand.net/", "graphene", "blog", "c", 2, "history"),
        ])
    put(phone, {"data": {"timestamp_ms": 1796864460000, "package": "com.microsoft.emmx",
                         "type": "ACTIVITY_RESUMED", "class": "org.chromium.WebappActivity"},
                "_sync": {"id": "phone-event"}})
    with gzip.open(localmcp, "wt") as file:
        json.dump({"operation": "tool_call", "timestamp": "2026-12-10T01:30:00Z", "tool": "bash", "is_error": True}, file)
        file.write("\n")
    skilluse.write_text("agent\tdate\tskill\tsession_id\ncodex\t28 Sep 2026\tdemo\tsession\n")
    config = tomllib.loads(usage.DEFAULT_CONFIG.read_text())
    original = config["sources"]
    config["sources"] = {
        name: {**original[name], "path": str(path)}
        for name, path in {"browser": history, "phone": phone, "localmcp": localmcp, "skilluse": skilluse}.items()
    }
    with sqlite3.connect(":memory:") as db:
        assert usage.build_index(db, config, False) == 6
    with db:
        assert usage.build_index(db, config, False) == 6
        assert db.execute("SELECT tool, action, result, job FROM events WHERE source='phone-edge'").fetchone() == (
            "Music", "installed-pwa", "inferred", "synced"
        )
        assert db.execute("SELECT actor, result FROM events WHERE source='localmcp'").fetchone() == ("agent", "error")
        health = {r["source"]: r["status"] for r in usage.coverage_rows(db, config, datetime(2026, 12, 10, 3, tzinfo=UTC))}
        assert health["skilluse"] == "stale"
        tools = {(r["family"], r["device"], r["actor"]): r["days_used"]
                 for r in usage.tool_rows(db, config, 1, date(2026, 12, 10))}
        assert tools["Music", "phone", "me"] == tools["Blog", "graphene", "me"] == 1
    with db:
        phone.unlink()
        assert usage.build_index(db, config, False) == 4
        assert usage.build_index(db, config, True) == 4


def test_tasks_snapshot_keeps_previous_rows_and_preserves_file_on_failure(tmp_path):
    tasks = load_script("googletasks")

    class Gws:
        def __init__(self):
            self.items = [{"id": "done", "title": "Done", "status": "completed"}]
            self.fail = False

        def pages(self, *method, **kwargs):
            if method[-2] == "tasklists":
                yield {"id": "notes", "title": "Notes"}
                yield {"id": "empty", "title": "Empty"}
            elif self.fail:
                raise RuntimeError("list failed")
            elif kwargs["tasklist"] == "notes":
                assert kwargs["showCompleted"] and kwargs["showHidden"] and kwargs["showAssigned"]
                yield from self.items

    gws = Gws()
    path = tasks.snapshot_tasks(gws, "person@example.com", tmp_path)
    assert path.stat().st_mode & 0o777 == 0o600
    gws.items = [{"id": "open", "title": "Open", "status": "needsAction"}]
    tasks.snapshot_tasks(gws, "person@example.com", tmp_path)
    before_failure = path.read_bytes()
    assert {row["id"] for row in map(json.loads, before_failure.splitlines())} == {"notes", "empty", "open", "done"}
    gws.fail = True
    with pytest.raises(RuntimeError):
        tasks.snapshot_tasks(gws, "person@example.com", tmp_path)
    assert path.read_bytes() == before_failure


def test_shell_history_is_only_indexed_before_postexec_capture(tmp_path):
    captured = tmp_path / "fish.jsonl"
    history = tmp_path / "fish_history"
    history.write_text("- cmd: call old\n  when: 1796864400\n- cmd: opus duplicate\n  when: 1796864460\n")
    captured.write_text(json.dumps({"time": "2026-12-10T01:01:00Z", "command": "opus now", "host": "graphene"}) + "\n")
    config = tomllib.loads(usage.DEFAULT_CONFIG.read_text())
    config["sources"] = {
        "fish-history": {**config["sources"]["fish-history"], "path": str(history)},
        "fish": {**config["sources"]["fish"], "path": str(captured)},
    }
    with sqlite3.connect(":memory:") as db:
        assert usage.build_index(db, config, False) == 2
    assert db.execute("SELECT tool FROM events WHERE source='fish-history'").fetchall() == [("call",)]
    captured.unlink()
    with db:
        assert usage.build_index(db, config, False) == 2
    assert db.execute("SELECT tool FROM events WHERE source='fish-history' ORDER BY time").fetchall() == [("call",), ("opus",)]


def test_usage_does_not_index_interpreter_program_as_tool_name():
    assert list(usage.executable_names("fish -c 'echo private arguments'; uv run call foo.opus")) == ["call"]


def test_music_event_merge_uses_instants_and_ids(tmp_path, monkeypatch):
    music = load_script("phonemusic")
    path = tmp_path / "music-events.jsonl"
    both = {"id": "same", "time": "2026-12-10T08:15:00+08:00"}
    path.write_text(json.dumps(both) + "\n" + json.dumps({"id": "laptop", "time": "2026-12-10T08:00:00+08:00"}) + "\n")
    phone = json.dumps(both) + "\n" + json.dumps({"id": "phone", "time": "2026-12-10T00:01:00Z"}) + "\n"
    monkeypatch.setattr(music, "run_gio", lambda *_, **kwargs: phone)
    left, right, content = music.merge_events(path, tmp_path / "phone")
    assert (left, right) == (1, 1)
    assert [row["id"] for row in map(json.loads, content.splitlines())] == ["laptop", "phone", "same"]


def test_phone_usage_excludes_background_activity():
    config = tomllib.loads(usage.DEFAULT_CONFIG.read_text())
    with sqlite3.connect(":memory:") as db:
        db.executescript(usage.SCHEMA)
        rows = [
            {"time": "2026-12-10T01:00:00Z", "tool": "background", "action": "STANDBY_BUCKET_CHANGED"},
            {"time": "2026-12-10T01:00:01Z", "tool": "foreground", "action": "ACTIVITY_RESUMED"},
            {"time": "2026-12-11T01:00:00Z", "tool": "foreground", "action": "NOTIFICATION_SEEN"},
        ]
        db.executemany(usage.INSERT, usage.normalized(
            [{**row, "source_id": str(i), "device": "phone"} for i, row in enumerate(rows)],
            "phone", "fixture", config))
        tools = list(usage.tool_rows(db, config, 2, date(2026, 12, 11)))
        assert {row["family"] for row in tools} == {"foreground"}
        assert all(row["days_used"] == 1 for row in tools)
        assert db.execute("SELECT count(*) FROM events").fetchone()[0] == 3


def test_music_event_phone_archive_is_one_way_and_replayable(tmp_path, monkeypatch):
    music = load_script("phonemusic")
    monkeypatch.setattr(music, "MUSIC", tmp_path)
    name = "2026-12-11-batch.jsonl"
    empty = "2026-12-11-empty.jsonl"
    calls = []
    old = json.dumps({"id": "old", "time": "2026-12-10T01:00:00Z"}) + "\n"
    new = json.dumps({"id": "new", "time": "2026-12-11T01:00:00Z"}) + "\n"

    def adb(command, **kwargs):
        from types import SimpleNamespace
        calls.append(command)
        if command[3] == "shell":
            output = "yes\n" if "-f" in command else f"{name}\n{empty}\n"
        elif command[-1].endswith("music-events.jsonl"):
            output = old
        elif command[-1].endswith(name):
            output = new
        else:
            output = ""
        return SimpleNamespace(stdout=output)

    monkeypatch.setattr(music.subprocess, "run", adb)
    music.collect_events("device", transport="adb")
    assert json.loads((tmp_path / "music-events.jsonl").read_text()) == json.loads(old)
    assert (tmp_path / "music-events" / "phone" / name).read_text() == new
    assert not (tmp_path / "music-events" / "phone" / empty).exists()
    calls.clear()
    music.collect_events("device", transport="adb")
    assert not any(call[-1].endswith(name) for call in calls)
    config = tomllib.loads(usage.DEFAULT_CONFIG.read_text())
    config["sources"] = {"music-events": {**config["sources"]["music-events"],
        "path": [str(tmp_path / "music-events.jsonl"), str(tmp_path / "music-events/phone/*.jsonl")]}}
    with sqlite3.connect(":memory:") as db:
        assert usage.build_index(db, config, False) == 2
        assert usage.build_index(db, config, False) == 2
