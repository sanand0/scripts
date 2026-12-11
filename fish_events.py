"""Read Fish command outcome logs and find the history fallback boundary."""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any


def month_paths(start: dt.datetime, end: dt.datetime, home: Path) -> Iterator[Path]:
    month = start.date().replace(day=1)
    last = end.date().replace(day=1)
    while month <= last:
        yield home / ".local/share/sanand-scripts/shell" / f"fish-{month:%Y-%m}.jsonl"
        month = (month.replace(day=28) + dt.timedelta(days=4)).replace(day=1)


def iter_logged_events(
    start: dt.datetime, end: dt.datetime, home: Path
) -> Iterator[dict[str, Any]]:
    """Yield valid command events in [start, end), oldest first."""
    events = []
    for path in month_paths(start, end, home):
        if not path.is_file():
            continue
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    event = json.loads(line)
                    when = dt.datetime.fromisoformat(event["time"])
                except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                    continue
                if start <= when < end and isinstance(event.get("command"), str):
                    event["_when"] = when
                    event["_source"] = "fish-command-log"
                    events.append(event)
    yield from sorted(events, key=lambda event: event["_when"])


def first_logged_at(home: Path) -> dt.datetime | None:
    """Return the earliest valid logged event timestamp, if any log exists."""
    directory = home / ".local/share/sanand-scripts/shell"
    earliest = None
    for path in sorted(directory.glob("fish-????-??.jsonl")):
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    when = dt.datetime.fromisoformat(json.loads(line)["time"])
                except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                    continue
                if earliest is None or when < earliest:
                    earliest = when
                break
    return earliest
