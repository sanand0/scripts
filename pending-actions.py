#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["typer>=0.12", "ruamel.yaml"]
# ///
"""Read-only evidence for pending-actions.md. ISO dates default to Singapore.
Examples:
  uv run pending-actions.py inventory
  uv run pending-actions.py candidates swipe --after EVENT_ID | jaq .
  uv run pending-actions.py verify < edits.md
"""

import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import typer
from ruamel.yaml import YAML, YAMLError

SAFE_YAML = YAML(typ="safe")

app = typer.Typer(help=__doc__, add_completion=False)
home = Path.home()
notes = home / "Dropbox/notes"
docs = home / "Documents"
swipe = home / "Dropbox/Apps/swipe"
tz = ZoneInfo("Asia/Singapore")
accounts = ["s.anand@straive.com", "root.node@gmail.com", "anand@study.iitm.ac.in"]
sources = [
    "work",
    "personal",
    "iitm",
    "chat",
    "whatsapp",
    "transcripts",
    "ai",
    "todo",
    "swipe",
]
intent = re.compile(
    r"\btodo\b|remind me|let.s (?:make|do)|\bi(?:.ll| will| need to| want to| should| must|.d (?:like|love) to)\b|\bwill check\b"
    r"|\bi(?:.m| am) (?:also |now )?going to\b|\b(?:make a|mental) note\b|tak(?:e|ing) away|gave me .{0,20}idea|my next thing",
    re.IGNORECASE,
)


def stamp(s: str) -> datetime:
    d = datetime.fromisoformat(s)
    return d.astimezone(tz) if d.tzinfo else d.replace(tzinfo=tz)


def emit(**fields) -> None:
    print(json.dumps(fields, default=str, ensure_ascii=False), flush=True)


def rows(p: Path) -> Iterator[tuple[int, dict]]:
    with p.open() as f:
        for i, line in enumerate(f, 1):
            if line.strip():
                yield i, json.loads(line)


def tasks() -> Iterator[tuple[int, str]]:
    lines = (notes / "@todo.md").read_text().splitlines()
    for i, line in enumerate(lines):
        if not re.match(r"^\s*- \[.\] ", line):
            continue
        end = i + 1
        while end < len(lines) and (
            not lines[end].strip()
            or len(lines[end]) - len(lines[end].lstrip())
            > len(line) - len(line.lstrip())
        ):
            end += 1
        yield i + 1, "\n".join(lines[i:end]).rstrip()


def cards(start: datetime, end: datetime, after: str) -> Iterator[dict]:
    """Replay targeted undo across months. Keep comments independent from votes."""
    history = defaultdict(list)
    changed = {}
    found = not after
    last = None
    for p in sorted(swipe.glob("decisions-*.jsonl")):
        for i, e in rows(p):
            if stamp(e.get("accepted") or e["time"]) > end:
                continue
            loc = f"{p.name}:{i}"
            last = (loc, e["id"], e["time"])
            k = e["card"]
            if found and (after or stamp(e.get("accepted") or e["time"]) >= start):
                changed[k] = loc
            if e["id"] == after:
                found = True
            history[k].append((loc, e))
    if not found or not last:
        raise typer.BadParameter("Missing Swipe data or checkpoint")
    typer.echo(f"Swipe checkpoint {last}", err=True)
    for k, loc in changed.items():
        ignored = set()
        state = {}
        for ref, e in reversed(history[k]):
            if e["id"] in ignored:
                continue
            op = e["op"]
            if op == "undo":
                ignored.add(e["target"])
            elif op == "comment":
                state.setdefault("comment", (ref, e.get("comment", "")))
            elif op in ("vote", "skip", "undecide"):
                state.setdefault("choice", (ref, op, e.get("answer", e.get("option"))))
            else:
                raise ValueError((ref, op))
        e = history[k][-1][1]
        s = e.get("snapshot") or next(
            (r["snapshot"] for _, r in reversed(history[k]) if r.get("snapshot")), {}
        )
        yield dict(
            ref=loc,
            card=k,
            question=e.get("question"),
            **{x: s.get(x) for x in ("a", "b", "context", "tags", "sources")},
            **state,
        )


def turns(p: Path) -> Iterator[dict]:
    """Keep every speaker and multiline paragraph. Fall back to full text."""
    lines = p.read_text().splitlines()
    offset = 0
    if lines and lines[0] == "---":
        offset = lines.index("---", 1) + 1
        try:
            meta = SAFE_YAML.load("\n".join(lines[1 : offset - 1])) or {}
        except YAMLError as e:  # one bad file must not stop the audit
            detail = getattr(e, "problem", None) or str(e)
            typer.echo(f"🟡 Skipped malformed YAML, read the turns instead: {p.name}: {detail}", err=True)
            meta = {}
        yield {"ref": f"{p.name}:1", **{k: meta.get(k) for k in ("actions", "notes-to-self")}}
    starts = [
        (i, m[1])
        for i, l in enumerate(lines)
        if i >= offset and (m := re.match(r"^\*\*(.+?)\*\*:", l))
    ]
    if not any("anand" in name.lower() for _, name in starts):
        typer.echo(f"🟡 Check speaker identity: {p.name}", err=True)
    if not starts or starts[0][0] > offset:
        starts.insert(0, (offset, "?"))
    for (i, name), (j, _) in zip(starts, starts[1:] + [(len(lines), "")]):
        text = "\n".join(lines[i:j]).strip()
        if text:
            yield {"ref": f"{p.name}:{i + 1}", "speaker": name, "text": text}


def collect(src: str, start: datetime, end: datetime, after: str) -> Iterator[dict]:
    if src == "swipe":
        yield from cards(start, end, after)
        return
    if src == "todo":
        for i, t in tasks():
            if not re.match(r"\s*- \[[xX]\]", t) and "#SKIP" not in t.splitlines()[0]:
                yield {"ref": f"@todo.md:{i}", "text": t}
        return
    if src in ("ai", "transcripts"):
        for folder in (
            [notes / "transcripts"]
            if src == "transcripts"
            else [docs / "chatgpt", docs / "claude"]
        ):
            if not folder.is_dir():
                raise FileNotFoundError(folder)
            for p in sorted(folder.glob("*.md")):
                modified = datetime.fromtimestamp(p.stat().st_mtime, tz)
                if not (
                    start <= modified <= end
                    or src == "transcripts"
                    and start.date().isoformat()
                    <= p.name[:10]
                    <= end.date().isoformat()
                ):
                    continue
                if src == "transcripts":
                    yield from turns(p)
                else:
                    yield {"ref": str(p), "time": modified, "size": p.stat().st_size}
        return
    folder = (
        docs
        / "data"
        / (
            "whatsapp"
            if src == "whatsapp"
            else accounts[0 if src == "chat" else sources.index(src)]
        )
    )
    paths = sorted(
        folder.glob(
            {"chat": "chat-????-??", "whatsapp": "*"}.get(src, "mail-*") + ".jsonl"
        )
    )
    if not paths:
        raise FileNotFoundError(folder)
    for p in paths:
        if p.stat().st_mtime < start.timestamp() and (
            src == "whatsapp" or p.stem[-7:] < start.strftime("%Y-%m")
        ):
            continue
        for i, r in rows(p):
            if not start <= stamp(r["time"]) <= end:
                continue
            w = r.get("wacli") or {}
            yield {
                "ref": f"{p.name}:{i}",
                "time": r["time"],
                "id": r.get("id") or r.get("messageId"),
                "thread": r.get("thread_id"),
                "sender": r.get("from") or r.get("sender_name") or r.get("author"),
                "jid": w.get("SenderJID"),
                "space": r.get("space_id"),
                "subject": r.get("subject"),
                "text": r.get("body") or r.get("text") or r.get("snippet") or "",
            }


def window(since: str, until: str, deep: bool) -> tuple[datetime, datetime]:
    end = stamp(until) if until else datetime.now(tz)
    today = end.replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - timedelta(days=3)
    if deep or today.weekday() == 6:
        start = today - timedelta(days=7 + (today.weekday() + 1) % 7)
    return min(start, stamp(since)) if since else start, end


@app.command()
def inventory(
    since: str = "", until: str = "", deep: bool = False, after: str = ""
) -> None:
    """Count available records. Counts do not imply review."""
    start, end = window(since, until, deep)
    emit(since=start.isoformat(), until=end.isoformat())
    for src in sources:
        typer.echo(f"Scanning {src}", err=True)
        data = list(collect(src, start, end, after))
        times = [stamp(str(r["time"])) for r in data if r.get("time")]
        emit(
            source=src,
            count=len(data),
            earliest=min(times, default=None),
            latest=max(times, default=None),
            speakers=Counter(r["speaker"] for r in data if "speaker" in r),
        )


@app.command()
def candidates(
    source: str,
    since: str = "",
    until: str = "",
    deep: bool = False,
    after: str = "",
    offset: int = 0,
    limit: int = 60,
    width: int = 0,
    search: str = "",
) -> None:
    """Page JSONL. Width 0 retains full text. Search is optional regex."""
    if source not in sources or offset < 0 or limit < 1 or width < 0:
        raise typer.BadParameter(str(sources))
    data = list(collect(source, *window(since, until, deep), after))
    data.sort(
        key=lambda r: stamp(str(r["time"])).timestamp() if r.get("time") else 0,
        reverse=True,
    )
    matches = [
        r for r in data if not search or re.search(search, str(r), re.IGNORECASE)
    ]
    for r in matches[offset : offset + limit]:
        if intent.search(str(r.get("comment", r.get("text", "")))):
            r["check"] = True
        if width and len(r.get("text", "")) > width:
            r["text"] = r["text"][:width]
            r["shortened"] = True
        emit(**{k: v for k, v in r.items() if v is not None})
    stop = min(offset + limit, len(matches))
    typer.echo(
        f"{source} available={len(data)} matched={len(matches)} through={stop} next={stop if stop < len(matches) else 'END'}",
        err=True,
    )


@app.command()
def verify() -> None:
    """Read raw replacement block on stdin. Flag removed children and changed IDs."""
    original = list(tasks())
    used = set()
    blocks = re.split(
        r'(?m)^[ \t]*<!-- Replace: "(.*)" -->\s*$', sys.stdin.read().rstrip()
    )
    if len(blocks) < 3 or blocks[0].strip():
        raise typer.BadParameter("Expected Replace markers")
    failed = False
    for key, new in zip(blocks[1::2], blocks[2::2]):
        new = new.strip("\n")
        hits = [(i, t) for i, t in original if key in t.splitlines()[0]]
        if len(hits) != 1 or hits[0][0] in used:
            emit(error="Ambiguous or repeated task", key=key)
            failed = True
            continue
        i, old = hits[0]
        used.add(i)
        ids = r"<!-- id:.*?-->"
        removed = list(
            (Counter(old.splitlines()[1:]) - Counter(new.splitlines()[1:])).elements()
        )
        valid = (
            bool(re.match(r"^" + re.escape(old[: old.index("-")]) + r"- \[.\] ", new))
            and re.findall(ids, old) == re.findall(ids, new)
            and re.findall(ids, old.splitlines()[0])
            == re.findall(ids, new.partition("\n")[0])
        )
        emit(line=i, valid_identity=valid, removed=removed)
        failed |= not valid or bool(removed)
    raise typer.Exit(int(failed))


@app.command()
def summarize() -> None:
    """Only mutating command. Aggregate transcript summarizer JSONL."""
    p = subprocess.Popen(
        ["uv", "run", "summarize.py", "transcript"],
        cwd=Path(__file__).parent,
        stdout=subprocess.PIPE,
        text=True,
    )
    counts = Counter()
    for line in p.stdout:
        r = json.loads(line)
        counts[r.get("status", "error")] += 1
        if r.get("error") or r.get("status", "error") in ("failed", "error"):
            emit(failure=r)
    emit(counts=counts, exit_code=p.wait())
    raise typer.Exit(p.returncode or int(bool(counts["failed"] + counts["error"])))


@app.command()
def live(
    source: str, query: str = "in:inbox", token: str = "", limit: int = 30
) -> None:
    """Resolve a page of live Gmail IDs or upcoming primary calendar events."""
    import os

    if source not in sources[:3] or not 1 <= limit <= 100:
        raise typer.BadParameter("Use work, personal or iitm and 1–100 rows")
    acct = accounts[sources.index(source)]
    env = os.environ.copy()
    for key in ["GOOGLE_WORKSPACE_CLI_TOKEN", "GOOGLE_WORKSPACE_CLI_CREDENTIALS_FILE"]:
        env.pop(key, None)
    env["GOOGLE_WORKSPACE_CLI_CONFIG_DIR"] = str(
        home / ".config" / ("gws" if source == "work" else "gws-" + acct)
    )

    def get(command: str, **params) -> dict:
        return json.loads(
            subprocess.check_output(
                ["gws", *command.split(), "--params", json.dumps(params)],
                env=env,
                stderr=subprocess.PIPE,
            )
        )

    if get("gmail users getProfile", userId="me")["emailAddress"].lower() != acct:
        raise ValueError("Wrong account")
    params = {"maxResults": limit}
    if token:
        params["pageToken"] = token
    if query == "calendar":
        now = datetime.now(tz)
        result = get(
            "calendar events list",
            calendarId="primary",
            timeMin=now.isoformat(),
            timeMax=(now + timedelta(days=8)).isoformat(),
            singleEvents=True,
            orderBy="startTime",
            **params,
        )
        for e in result.get("items", []):
            emit(**{k: e.get(k) for k in ("id", "summary", "start", "htmlLink")})
    else:
        typer.echo(f"Resolving {acct} {query}", err=True)
        result = get("gmail users messages list", userId="me", q=query, **params)
        for m in result.get("messages", []):
            r = get(
                "gmail users messages get",
                userId="me",
                id=m["id"],
                format="full",
                fields="snippet,payload/headers",
            )
            emit(
                **m,
                **{
                    h["name"].lower(): h["value"]
                    for h in r["payload"]["headers"]
                    if h["name"].lower() in ("from", "subject", "date")
                },
                snippet=r.get("snippet"),
            )
    typer.echo("next=" + result.get("nextPageToken", "END"), err=True)


if __name__ == "__main__":
    app()
