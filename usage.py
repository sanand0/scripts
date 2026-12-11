#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["typer"]
# ///
"""Index local tool usage and report distinct usage days and source freshness.

\b
Examples:
  usage.py build
  usage.py tools --days 90 --until 2026-12-10
  usage.py coverage --format json | jaq '.[] | select(.status != "fresh")'
"""

import bisect
import gzip
import hashlib
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import tomllib
from collections.abc import Iterable, Iterator
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from glob import glob
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

import typer

HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG = HERE / "usage.toml"
DEFAULT_DB = Path.home() / "Documents/data/usage/usage.sqlite"
FIELDS = ("time", "actor", "device", "tool", "action", "target", "result", "duration_ms", "job", "source", "source_id")
INSERT = f"INSERT OR REPLACE INTO events ({', '.join(FIELDS)}, part, day) VALUES ({', '.join('?' for _ in range(13))})"
SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    time TEXT NOT NULL, actor TEXT, device TEXT, tool TEXT, action TEXT, target TEXT, result TEXT,
    duration_ms REAL, job TEXT, source TEXT, source_id TEXT, part TEXT, day TEXT,
    PRIMARY KEY (source, source_id, part)
);
CREATE INDEX IF NOT EXISTS events_part ON events(source, part);
CREATE INDEX IF NOT EXISTS events_day ON events(day);
CREATE INDEX IF NOT EXISTS events_time ON events(source, time);
CREATE TABLE IF NOT EXISTS inputs (source TEXT, part TEXT, stamp TEXT, PRIMARY KEY (source, part));
"""
app = typer.Typer(add_completion=False, invoke_without_command=True, help=__doc__, rich_markup_mode=None)


class Format(StrEnum):
    text = "text"
    json = "json"
    jsonl = "jsonl"


def expand(pattern: str) -> str:
    """Expand home paths and XDG env vars with their configured defaults."""
    return os.path.expanduser(re.sub(r"\$\{(\w+):-([^}]+)\}", lambda m: os.getenv(m[1]) or m[2], pattern))


def stamp(path: Path) -> tuple[int, ...]:
    if not path.exists():
        return ()
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def timestamp(value: str | float, zone: ZoneInfo) -> datetime:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000 if abs(value) >= 1e11 else value, UTC)
    seen = datetime.fromisoformat(value)
    return seen if seen.tzinfo else seen.replace(tzinfo=zone)


def read_db(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path.expanduser().resolve().as_uri() + "?mode=ro", uri=True)


def value_at(row: dict | list, keys: str):
    for key in keys.split("|"):
        value = row
        for field in key.split("."):
            if isinstance(value, dict):
                value = value.get(field)
            elif isinstance(value, list) and field.isdecimal() and int(field) < len(value):
                value = value[int(field)]
            else:
                value = None
                break
        if value is not None and value != "":
            return value
    return None


def files_for(spec: dict) -> dict[str, tuple[Path, str]]:
    if spec["format"] == "servicestatus":
        return {"journal": (HERE / "servicestatus", datetime.now(UTC).date().isoformat())}
    patterns = spec["path"] if isinstance(spec["path"], list) else [spec["path"]]
    paths = sorted({Path(p) for pattern in patterns for p in glob(expand(pattern))})
    if spec["format"] == "agentlog":
        return {
            str(root): (root, hashlib.sha256(repr([
                (str(p), stamp(p)) for mask in spec["watch"] for p in sorted(root.glob(mask))
            ]).encode()).hexdigest())
            for root in paths if root.is_dir()
        }
    return {
        str(path).removesuffix(".gz"): (path, repr((stamp(path), stamp(Path(str(path) + "-wal")))))
        for path in reversed(paths) if path.is_file()
    }


def browser_rows(path: Path) -> Iterator[dict]:
    with closing(read_db(path)) as source:
        columns = {col[1] for col in source.execute("PRAGMA table_info(activity)")}
        device = "device" if "device" in columns else "NULL"
        key = "coalesce(visit_key, record_id)" if "visit_key" in columns else "record_id"
        for seen, url, host, id_ in source.execute(f"""
            SELECT timestamp, url, {device}, {key} FROM activity
            WHERE activity_source = 'history' ORDER BY sort_visit_time, record_id
        """):
            yield {"time": seen, "target": url, "device": host or "unknown", "source_id": id_, "tool": "Edge", "action": "visit"}


def agent_rows(path: Path, actor: str) -> Iterator[dict]:
    from agentlog import BACKENDS, TS_MAX, TS_MIN

    sessions, stats = BACKENDS[actor].stream_sessions(
        root=path, strict=False, cwd_filter="", since=TS_MIN, until=TS_MAX, limit=0, max_chars=0,
        include_empty=True, width=0, allow_warmup=True, allow_local_commands=True, search_re=None,
    )
    for row in sessions:
        if seen := row.end_ts or row.start_ts:
            yield {"time": seen, "actor": actor, "tool": actor, "action": "session", "target": row.cwd, "source_id": row.session_id}
    if stats.read_errors or stats.invalid_json_lines:
        print(f"usage: {actor}: {stats.read_errors} read errors, {stats.invalid_json_lines} invalid lines", file=sys.stderr)


def service_rows(path: Path, since: str | None) -> Iterator[dict]:
    # Repeat the last three days to catch delayed journal results.
    now = datetime.now(UTC)
    days = max(3, (now - datetime.fromisoformat(since)).days + 2) if since else 90
    result = subprocess.run(
        [sys.executable, path, "--all", "--days", str(days), "--until", now.isoformat(), "--format", "jsonl"],
        check=True, stdout=subprocess.PIPE, text=True,
    )
    for line in result.stdout.splitlines():
        row = json.loads(line)
        yield {"time": row["time"], "actor": "scheduled", "tool": row["service"], "action": "run", "job": row["job"],
                   "result": row["level"], "source_id": f"{row['time']}:{row['service']}:{row['job']}:{row['level']}"}


def history_rows(path: Path) -> Iterator[dict]:
    command = ""
    with path.open(errors="replace") as stream:
        for number, line in enumerate(stream, 1):
            if line.startswith("- cmd: "):
                command = line[7:].rstrip("\n")
            elif line.startswith("  when: ") and command:
                yield {"time": int(line[8:]), "tool": command, "action": "exec", "source_id": str(number)}
                command = ""


def flat_rows(path: Path, spec: dict) -> Iterator[dict]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip() or not line.endswith("\n"):
                continue
            try:
                row = json.loads(line) if spec["format"] == "jsonl" else line.rstrip("\r\n").split("\t")
            except ValueError:
                print(f"usage: invalid JSON at {path.name}:{number}", file=sys.stderr)
                continue
            if any(value_at(row, k) not in (v if isinstance(v, list) else [v]) for k, v in spec.get("where", {}).items()):
                continue
            event = {key: val for key, keys in spec["fields"].items() if (val := value_at(row, keys)) is not None}
            if "time" not in event:
                continue  # e.g. phonesync summary records without event times
            if time_format := spec.get("time_format"):
                try:
                    event["time"] = datetime.strptime(event["time"], time_format).isoformat()
                except ValueError:
                    pass  # Newer exports can already be ISO dates.
            if isinstance(event.get("result"), bool):
                event["result"] = "error" if event["result"] else "ok"
            if (scale := spec.get("duration_scale")) and event.get("duration_ms") is not None:
                event["duration_ms"] = float(event["duration_ms"]) * scale
            yield {**spec.get("defaults", {}), "source_id": str(number), **event}


def executable_names(command: str) -> Iterator[str]:
    """Recognize executable positions, including common interpreter and uv wrappers."""
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";|&()")
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:
        words = command.split()
    group = []
    for word in [*words, ";"]:
        if word and set(word) <= set(";|&()"):
            args = iter(group)
            for arg in args:
                name = Path(arg).name
                if re.match(r"^[A-Za-z_]\w*=", arg) or name in {
                    "and", "or", "not", "if", "else", "while", "sudo", "time", "env", "nohup",
                    "command", "exec", "uv", "uvx", "run", "bash", "sh", "fish", "node", "python", "python3",
                }:
                    continue
                if arg in {"--with", "--from", "--python", "--project", "--directory"}:
                    next(args, None)
                elif arg in {"-c", "--command", "-e", "--eval"}:
                    break  # An interpreter argument can contain a complete private script.
                elif not arg.startswith("-"):
                    yield name
                    break
            group.clear()
        else:
            group.append(word)


def rows_for(name: str, path: Path, spec: dict, since: str | None) -> Iterator[dict]:
    match spec["format"]:
        case "browser":
            yield from browser_rows(path)
        case "agentlog":
            yield from agent_rows(path, name)
        case "servicestatus":
            yield from service_rows(path, since)
        case "fish-history":
            yield from history_rows(path)
        case "jsonl" | "tsv":
            yield from flat_rows(path, spec)
        case other:
            raise ValueError(f"Unknown source format {other!r} in {name}")


def normalized(rows: Iterable[dict], source: str, part: str, config: dict) -> Iterator[tuple]:
    zone = ZoneInfo(config["timezone"])
    for row in rows:
        try:
            when = timestamp(row["time"], zone)
        except (TypeError, ValueError, OverflowError) as err:
            print(f"usage: invalid timestamp in {source}/{Path(part).name} record {row.get('source_id')}: {type(err).__name__}", file=sys.stderr)
            continue
        event = {"actor": "me", "device": config["device"], **row, "source": source,
                 "time": when.astimezone(UTC).isoformat(timespec="microseconds")}
        event["tool"] = event.get("tool") or source
        names = tuple(dict.fromkeys(executable_names(event["tool"]))) if source in {"fish", "fish-history"} else ()
        for index, name in enumerate(names or [event.get("tool")]):
            # Keep command tokens only. Old history can contain unredacted arguments.
            tool_event = {**event, "tool": name if names or source not in {"fish", "fish-history"} else "fish",
                          "source_id": f"{event['source_id']}:{index}" if names else event["source_id"]}
            values = (tool_event.get(key) for key in FIELDS)
            fields = tuple(json.dumps(val, ensure_ascii=False) if isinstance(val, (dict, list)) else val for val in values)
            yield (*fields, part, when.astimezone(zone).date().isoformat())


def classify(db: sqlite3.Connection, config: dict) -> None:
    """Attach a likely named app to Edge resumes near a device-attributed visit."""
    apps = [(name, re.compile("|".join(spec["urls"]))) for name, spec in config["families"].items() if spec.get("phone_app")]
    visits = [(seen, url, id_) for seen, url, id_ in db.execute(
        "SELECT time, target, source_id FROM events WHERE source='browser' AND device='phone' ORDER BY time"
    )]
    seconds = [datetime.fromisoformat(seen).timestamp() for seen, _, _ in visits]
    db.execute("DELETE FROM events WHERE source='phone-edge'")

    def matched():
        for seen, target, id_ in db.execute("""
            SELECT time, target, source_id FROM events
            WHERE source='phone' AND tool='com.microsoft.emmx' AND action='ACTIVITY_RESUMED'
        """):
            kind = {"WebappActivity": "installed-pwa", "ChromeTabbedActivity": "tab"}.get((target or "").rsplit(".", 1)[-1])
            if not kind or not seconds:
                continue
            at = datetime.fromisoformat(seen).timestamp()
            i = bisect.bisect_left(seconds, at)
            nearest = min(range(max(0, i - 1), min(i + 1, len(seconds))), key=lambda j: abs(seconds[j] - at))
            if abs(seconds[nearest] - at) <= 300:
                _, url, visit_id = visits[nearest]
                if app := next((name for name, regex in apps if regex.search(url)), None):
                    yield {"time": seen, "device": "phone", "tool": app, "action": kind, "target": url, "result": "inferred",
                               "job": visit_id, "source_id": id_}

    db.executemany(INSERT, normalized(matched(), "phone-edge", "derived", config))


def build_index(db: sqlite3.Connection, config: dict, rebuild: bool) -> int:
    db.executescript(SCHEMA)
    db.execute("BEGIN IMMEDIATE")
    if rebuild:
        db.execute("DELETE FROM events")
        db.execute("DELETE FROM inputs")
    changed = set()
    inputs = {name: files_for(spec) for name, spec in config["sources"].items()}
    active = {(name, part) for name, parts in inputs.items() for part in parts} | {("phone-edge", "derived")}
    for name, part in set(db.execute("SELECT source, part FROM inputs")) - active:
        changed.add(name)
        db.execute("DELETE FROM events WHERE source=? AND part=?", (name, part))
        db.execute("DELETE FROM inputs WHERE source=? AND part=?", (name, part))

    # Replay the history fallback whenever the first captured shell command moves.
    for name in sorted(inputs, key=lambda source: source == "fish-history"):
        spec, parts = config["sources"][name], inputs[name]
        cutoff = None
        if name == "fish-history":
            cutoff = db.execute(
                "SELECT min(time) FROM events WHERE source='fish' AND device=?", (config["device"],)
            ).fetchone()[0]
        version = 6 if name in {"fish", "fish-history"} else 5
        signature = repr((version, spec, config["device"], config["timezone"], cutoff))
        for part, (path, fingerprint) in parts.items():
            fingerprint = signature + fingerprint
            cached = db.execute("SELECT stamp FROM inputs WHERE source=? AND part=?", (name, part)).fetchone()
            if cached == (fingerprint,):
                continue
            changed.add(name)
            print(f"usage: indexing {name} ({path.name})", file=sys.stderr, flush=True)
            since = None
            if spec["format"] == "servicestatus":
                since = db.execute("SELECT max(time) FROM events WHERE source=?", (name,)).fetchone()[0]
            else:
                db.execute("DELETE FROM events WHERE source=? AND part=?", (name, part))
            db.executemany(INSERT, normalized(rows_for(name, path, spec, since), name, part, config))
            db.execute("INSERT OR REPLACE INTO inputs VALUES (?, ?, ?)", (name, part, fingerprint))
        if cutoff:
            db.execute("DELETE FROM events WHERE source='fish-history' AND time >= ?", (cutoff,))
    classifier_stamp = repr(config["families"])
    previous_classifier = db.execute("SELECT stamp FROM inputs WHERE source='phone-edge' AND part='derived'").fetchone()
    if changed & {"browser", "phone"} or previous_classifier != (classifier_stamp,):
        classify(db, config)
        db.execute("INSERT OR REPLACE INTO inputs VALUES ('phone-edge', 'derived', ?)", (classifier_stamp,))
    return db.execute("SELECT count(*) FROM events").fetchone()[0]


def coverage_rows(db: sqlite3.Connection, config: dict, now: datetime) -> Iterator[dict]:
    latest = dict(db.execute("SELECT source, max(time) FROM events WHERE time <= ? GROUP BY source", (now.astimezone(UTC).isoformat(timespec="microseconds"),)))
    for name, spec in config["sources"].items():
        seen, expected = latest.get(name), spec.get("days")
        age = (now - datetime.fromisoformat(seen)).total_seconds() / 86400 if seen else None
        status = ("missing" if seen is None else "on-demand" if expected is None
                  else "expired" if age >= spec.get("fail_days", float("inf"))
                  else "stale" if age >= expected else "fresh")
        yield {"source": name, "newest": seen, "age_days": round(age, 2) if age is not None else None,
                   "expected_days": expected, "status": status}


def tool_rows(db: sqlite3.Connection, config: dict, days: int, until: date) -> Iterator[dict]:
    # Inclusive calendar dates in the user's configured timezone.
    first = until - timedelta(days=days - 1)
    families = config["families"]
    by_tool = {tool: family for family, spec in families.items() for tool in spec.get("tools", [])}
    urls = [(family, re.compile("|".join(spec["urls"]))) for family, spec in families.items() if spec.get("urls")]
    counts: dict[tuple, set] = {}
    for day, actor, device, tool, target, source in db.execute("""
        SELECT day, actor, device, tool, target, source FROM events
        WHERE day BETWEEN ? AND ? AND source != 'phone-edge'
          AND (source != 'phone' OR action = 'ACTIVITY_RESUMED')
    """, (first.isoformat(), until.isoformat())):
        family = by_tool.get(tool, tool)
        if source == "browser":
            family = next((name for name, regex in urls if regex.search(target)), tool)
        for key in ((family, device, actor), (family, "all", "all")):
            counts.setdefault(key, set()).add(day)
    for (family, device, actor), active in sorted(counts.items(), key=lambda row: (-len(row[1]), row[0])):
        yield {"family": family, "device": device, "actor": actor, "days_used": len(active), "first": min(active), "last": max(active)}


def emit(rows: Iterable[dict], fmt: Format) -> None:
    if fmt == Format.json:
        print(json.dumps(list(rows), ensure_ascii=False))
        return
    for index, row in enumerate(rows):
        if fmt == Format.jsonl:
            print(json.dumps(row, ensure_ascii=False))
        else:
            if index == 0:
                print(*row, sep="\t")
            print(*(value if value is not None else "" for value in row.values()), sep="\t")


@app.callback()
def main(
    ctx: typer.Context,
    db: Annotated[Path, typer.Option(envvar="USAGE_DB")] = DEFAULT_DB,
    config: Annotated[Path, typer.Option(envvar="USAGE_CONFIG")] = DEFAULT_CONFIG,
    describe: Annotated[bool, typer.Option("--describe")] = False,
) -> None:
    if describe:
        print(json.dumps({
            "name": "usage.py", "options": {"--db": "SQLite path", "--config": "TOML path"},
            "commands": {"build": {"--rebuild": "rescan all sources", "--dry-run": "list configured inputs", "--format": list(Format)},
                         "coverage": {"--format": list(Format), "--until": "ISO timestamp"},
                         "tools": {"--format": list(Format), "--days": "positive integer", "--until": "inclusive ISO date"}},
            "events": list(FIELDS),
        }, indent=2))
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        print(ctx.get_help())
        raise typer.Exit()
    with config.expanduser().open("rb") as stream:
        ctx.obj = db.expanduser(), tomllib.load(stream)


@app.command()
def build(ctx: typer.Context, rebuild: bool = False, dry_run: bool = False,
          fmt: Annotated[Format, typer.Option("--format")] = Format.text) -> None:
    """Update changed inputs transactionally."""
    path, config = ctx.obj
    if dry_run:
        emit(({"source": name, "inputs": len(files_for(spec))} for name, spec in config["sources"].items()), fmt)
        return
    os.umask(0o077)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=60)) as db, db:
        count = build_index(db, config, rebuild)
    if fmt == Format.text:
        print(f"{count} events")
    else:
        emit([{"events": count}], fmt)


@app.command()
def coverage(ctx: typer.Context, fmt: Annotated[Format, typer.Option("--format")] = Format.text, until: str = "") -> None:
    """Compare each source's newest event to its expected cadence."""
    path, config = ctx.obj
    now = timestamp(until, ZoneInfo(config["timezone"])) if until else datetime.now(UTC)
    with closing(read_db(path)) as db:
        emit(coverage_rows(db, config, now), fmt)


@app.command()
def tools(ctx: typer.Context, days: Annotated[int, typer.Option(min=1)] = 90,
          until: str = "", fmt: Annotated[Format, typer.Option("--format")] = Format.text) -> None:
    """Count calendar days with evidence for each family, device and actor."""
    path, config = ctx.obj
    end = date.fromisoformat(until) if until else datetime.now(ZoneInfo(config["timezone"])).date()
    with closing(read_db(path)) as db:
        emit(tool_rows(db, config, days, end), fmt)


if __name__ == "__main__":
    app()
