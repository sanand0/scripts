#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["ijson", "ruamel.yaml", "typer>=0.12"]
# ///
"""Build and query a deterministic, source-preserving local context index.

This is a candidate-discovery tool. Deep-read returned locators before making claims.

Examples:
  context.py rebuild
  context.py search 'Subject: project update' --source mail | jaq .
  context.py entity 'Alice Example' | moor
  context.py style 'how I explain verification' | jaq '.[].locator'
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Iterable
from contextlib import closing
from email.utils import parseaddr
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any
from urllib.parse import unquote, urlsplit

import ijson
import typer
from ruamel.yaml import YAML, YAMLError

SAFE_YAML = YAML(typ="safe")

app = typer.Typer(add_completion=False, help=__doc__)
DEFAULT_DB = Path("~/Documents/data/context/context.sqlite").expanduser()
DATE_FILE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:[ -]|$)")
WORD = re.compile(r"[^\W_]+(?:[._+@/-][^\W_]+)*", re.UNICODE)
CHAT_ROLE_HEADING = r"(#{1,2})[ \t]+(User|Assistant|ChatGPT|human|assistant)[ \t]*$"
CHAT_ROLE = re.compile(rf"^{CHAT_ROLE_HEADING}", re.MULTILINE)
CHAT_MARKER = re.compile(rf"^(?:{CHAT_ROLE_HEADING}| {{0,3}}(`{{3,}}|~{{3,}})([^\n]*))", re.MULTILINE)
CHAT_TIMESTAMP = re.compile(r"^_(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2}))_[ \t]*(?:\n|$)")
CHAT_URL = re.compile(r'^(?:- Link:|source:|link:)[ \t]+"?(https://(?:chatgpt\.com|chat\.openai\.com|claude\.ai)/[^\s"#]+)', re.MULTILINE)
WHITESPACE = re.compile(r"\s*")
ChatWitnesses = dict[str, dict[str, set[str]]]
# Keep action routing explicit: recognize concrete requests without treating bare "action" or "what happened" as action queries.
ACTION_INTENT = re.compile(
    r"\b(pending|open loops?|follow[- ]?up|commit|action items?|next steps?|meeting prep|prepare(?: me)? for (?:the )?meeting|briefing|last meeting)\b",
    re.IGNORECASE,
)
RECENT_INTENT = re.compile(r"\b(recent|latest|newest|last|today|yesterday|current)\b", re.IGNORECASE)
WHY_ORDER = ["subject", "sender", "entity", "about-link", "action", "recent", "broad", "historical"]
QUERY_STOP = set(
    """the a an and or of to in on for with from by as at is are was were be been being this that
these those it its i me my we our you your they their he she his her them localmcp local mcp bash use using go
through read search find look check based past conversations conversation content files file notes transcripts
transcript relevant extensively required require help suggest give share tell make create draft answer reply recent
latest current things stuff what where when who why how would should could can may might will do did done if than
then into about around against across via all any each some few more most much many one two three today tomorrow
yesterday week month year please feel free skills skill research online guardrails adapted audience situation""".split()  # noqa: SIM905
)
ACTION_STOP = {
    "what", "should", "could", "would", "about", "with", "from", "action", "item", "items", "todo", "follow",
    "open", "loop", "loops", "follow-up", "followup", "show", "list", "next", "step", "steps", "agenda", "need",
    "have", "there", "that", "this", "pending", "commit", "meeting", "prep", "prepare", "briefing", "last",
}
PositiveLimit = Annotated[int, typer.Option(min=1)]
SEARCH_FIELDS = "i.id,i.source,i.native_id,i.timestamp,i.title,i.locator,i.thread_id,i.conversation_id,i.author,i.role"
SEARCH_SNIPPET = "i.summary,substr(i.body,1,300) body"


class SourceConfig:
    """All input locations, kept injectable so rebuild behavior is fixture-testable."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.transcripts = home / "Dropbox/notes/transcripts"
        self.about = home / "Dropbox/notes/about"
        self.data = home / "Documents/data"
        self.whatsapp = self.data / "whatsapp"
        self.chatgpt = home / "Documents/chatgpt"
        self.claude = home / "Documents/claude"
        self.gemini = home / "Documents/gemini"
        self.innovation_team = home / "code/innovation-team"
        self.aibuilders = home / "code/aibuilders"
        self.mail_index = home / "Documents/Mail/mail-index.sqlite"
        self.log_path = home / ".cache/sanand-scripts/context/query-log.jsonl"
        self.assets = (
            home / "code/README.md",
            home / "code/talks/README.md",
            home / "code/datastories/config.json",
            home / "code/llmdemos/config.json",
            home / "code/llmevals/README.md",
            home / "code/blog/description.md",
            home / "code/til/README.md",
        )

    @classmethod
    def for_home(cls, home: Path) -> SourceConfig:
        return cls(Path(home))


def compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def display_path(path: Path, home: Path) -> str:
    try:
        return f"~/{path.relative_to(home).as_posix()}"
    except ValueError:
        return str(path)


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 3)
    if end < 0:
        return {}, text
    data = SAFE_YAML.load(text[4:end]) or {}
    if not isinstance(data, dict):
        raise TypeError("YAML frontmatter must be a mapping")
    return data, text[end + 5 :]


def safe_frontmatter(text: str, path: Path) -> tuple[dict[str, Any], str]:
    """Parse YAML frontmatter without letting one malformed file freeze the entire index rebuild."""
    try:
        return parse_frontmatter(text)
    except (YAMLError, TypeError) as error:
        detail = getattr(error, "problem", None) or str(error)
        typer.echo(f"🟡 Indexed without its metadata, fix the YAML: {path} ({detail})", err=True)
        end = text.find("\n---\n", 3) if text.startswith("---\n") else -1
        return {}, text[end + 5 :] if end >= 0 else text


def listify(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    values = value if isinstance(value, list) else [value]
    return [str(item).strip() for item in values if str(item).strip()]


def timestamp_from_name(name: str) -> str:
    match = DATE_FILE.match(name)
    return match.group(1) if match else ""


def normalize_timestamp(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text
    if re.fullmatch(r"\d{1,2} [A-Z][a-z]{2} \d{4}", text):
        return dt.datetime.strptime(text, "%d %b %Y").date().isoformat()
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        for pattern in ("%b %d, %Y, %I:%M %p", "%B %d, %Y, %I:%M %p"):
            try:
                local = dt.datetime.strptime(text, pattern)
                return local.astimezone(dt.UTC).isoformat()
            except ValueError:
                continue
        return text
    if parsed.tzinfo:
        return parsed.astimezone(dt.UTC).isoformat()
    return parsed.isoformat()


def parse_date(value: str, *, now: dt.datetime | None = None) -> str:
    if not value:
        return ""
    now = now or dt.datetime.now(dt.UTC)
    if match := re.fullmatch(r"(\d+)d", value.strip(), re.IGNORECASE):
        return (now - dt.timedelta(days=int(match.group(1)))).date().isoformat()
    try:
        return dt.date.fromisoformat(value[:10]).isoformat()
    except ValueError as error:
        raise typer.BadParameter(f"Expected ISO date or Nd, got {value!r}") from error


def json_lines(path: Path) -> Iterable[tuple[int, dict[str, Any]]]:
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line_number, line in enumerate(handle, 1):
            if line.strip():
                value = json.loads(line)
                if not isinstance(value, dict):
                    raise ValueError(f"{path}:{line_number}: expected a JSON object")
                yield line_number, value


SCHEMA = """
CREATE TABLE items (
  id INTEGER PRIMARY KEY, source TEXT NOT NULL, native_id TEXT NOT NULL DEFAULT '',
  timestamp TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', body TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL DEFAULT '', locator TEXT NOT NULL, thread_id TEXT NOT NULL DEFAULT '',
  conversation_id TEXT NOT NULL DEFAULT '', account TEXT NOT NULL DEFAULT '',
  author TEXT NOT NULL DEFAULT '', role TEXT NOT NULL DEFAULT '', extra TEXT NOT NULL DEFAULT '{}',
  title_aliases TEXT NOT NULL DEFAULT ''
);
CREATE VIRTUAL TABLE item_fts USING fts5(
  title, body, summary, author, title_aliases, content='items', content_rowid='id',
  tokenize='unicode61 remove_diacritics 2'
);
CREATE VIRTUAL TABLE item_vocab USING fts5vocab(item_fts, 'row');
CREATE TABLE actions (
  id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL REFERENCES items(id),
  action_text TEXT NOT NULL, owner TEXT NOT NULL DEFAULT '', due_date TEXT NOT NULL DEFAULT '',
  fingerprint TEXT NOT NULL
);
CREATE TABLE entities (
  entity_id INTEGER PRIMARY KEY, canonical_name TEXT NOT NULL, profile_path TEXT NOT NULL
);
CREATE TABLE aliases (entity_id INTEGER NOT NULL REFERENCES entities(entity_id), alias TEXT NOT NULL);
CREATE TABLE item_entities (
  item_id INTEGER NOT NULL REFERENCES items(id), entity_id INTEGER NOT NULL REFERENCES entities(entity_id),
  role TEXT NOT NULL, UNIQUE(item_id, entity_id, role)
);
CREATE TABLE source_status (
  source TEXT PRIMARY KEY, latest_item_time TEXT NOT NULL DEFAULT '', source_mtime TEXT NOT NULL DEFAULT '',
  row_count INTEGER NOT NULL DEFAULT 0, built_at TEXT NOT NULL, warning TEXT NOT NULL DEFAULT ''
);
CREATE INDEX items_source_time_idx ON items(source, timestamp);
CREATE INDEX items_thread_idx ON items(thread_id);
CREATE INDEX items_conversation_idx ON items(conversation_id);
CREATE INDEX actions_fingerprint_idx ON actions(fingerprint);
CREATE INDEX aliases_alias_idx ON aliases(alias COLLATE NOCASE);
CREATE INDEX item_entities_entity_idx ON item_entities(entity_id, item_id);
"""


def add_item(connection: sqlite3.Connection, **row: Any) -> int:
    fields = (
        "source", "native_id", "timestamp", "title", "body", "summary", "locator",
        "thread_id", "conversation_id", "account", "author", "role", "extra",
    )
    values = [row.get(field, "{}" if field == "extra" else "") for field in fields]
    cursor = connection.execute(
        f"INSERT INTO items({','.join(fields)}) VALUES({','.join('?' for _ in fields)})",
        values,
    )
    return int(cursor.lastrowid)


def action_parts(text: str) -> tuple[str, str, str]:
    owner = ""
    remainder = text.strip()
    if match := re.match(r"^([^:]{1,60}):\s+(.+)$", remainder):
        owner, remainder = match.groups()
    due = (re.search(r"\b\d{4}-\d{2}-\d{2}\b", remainder) or [""])[0]
    normalized = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", "", remainder.casefold())
    normalized = " ".join(re.findall(r"[\w@.+-]+", normalized))
    fingerprint = hashlib.sha256(normalized.encode()).hexdigest()[:20]
    return owner.strip(), due, fingerprint


def strong_aliases(text: str) -> set[str]:
    aliases: set[str] = set()
    metadata = re.compile(
        r"^\s*[-*]?\s*(Alias(?:es)?|E-?mail(?: address)?|Google(?: Chat)? ID|Chat ID|WhatsApp(?: ID)?|User ID):\s*(.+)$",
        re.IGNORECASE | re.MULTILINE,
    )
    for match in metadata.finditer(text):
        field, value = match.groups()
        if field.casefold().startswith("alias"):
            aliases.update(part.strip().casefold() for part in re.split(r"[,;]", value) if part.strip())
        aliases.update(item.casefold() for item in re.findall(
            r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b|\busers/\d+\b|\b\d+@(?:lid|c\.us)\b",
            value, re.IGNORECASE,
        ))
    return aliases


def identity_values(value: Any) -> Iterable[str]:
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from identity_values(item)
    elif isinstance(value, list):
        for item in value:
            yield from identity_values(item)
    elif value not in (None, ""):
        yield str(value)


# Restrict prefix fallback to simple multi-word names so emails, IDs, and paths cannot become person matches.
HUMAN_NAME = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*(?:\s+[^\W\d_]+(?:[-'’][^\W\d_]+)*)+", re.UNICODE)


def safe_prefix_entities(alias_entities: dict[str, set[int]], value: str) -> set[int]:
    """Return all entities behind a validated strict name prefix for fail-closed callers."""
    prefix = " ".join(value.strip().split()).casefold()
    if not HUMAN_NAME.fullmatch(prefix):
        return set()
    return {
        entity_id
        for alias, ids in alias_entities.items()
        if alias != prefix and alias.casefold().startswith(prefix)
        for entity_id in ids
    }


def linked_entities(alias_entities: dict[str, set[int]], *values: Any) -> set[int]:
    matches: set[int] = set()
    for value in values:
        for text in identity_values(value):
            candidates = {text.strip().casefold()}
            candidates.update(item.casefold() for item in re.findall(
                r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b|\busers/\d+\b|\b\d+@(?:lid|c\.us)\b",
                text, re.IGNORECASE,
            ))
            if display := re.match(r"\s*([^<]+?)\s*<[^>]+>\s*$", text):
                candidates.add(display.group(1).strip().casefold())
            for candidate in candidates:
                ids = alias_entities.get(candidate, set())
                if len(ids) == 1:
                    matches.update(ids)
                elif not ids:
                    prefix_ids = safe_prefix_entities(alias_entities, candidate)
                    if len(prefix_ids) == 1:
                        matches.update(prefix_ids)
    return matches


def link_item(connection: sqlite3.Connection, item_id: int, alias_entities: dict[str, set[int]], role: str, *values: Any) -> None:
    for entity_id in linked_entities(alias_entities, *values):
        connection.execute(
            "INSERT OR IGNORE INTO item_entities(item_id,entity_id,role) VALUES(?,?,?)",
            (item_id, entity_id, role),
        )


def file_mtime(paths: Iterable[Path]) -> str:
    values = [path.stat().st_mtime for path in paths if path.exists()]
    return dt.datetime.fromtimestamp(max(values), dt.UTC).isoformat() if values else ""


def native_chat_messages(source: str, record: dict) -> Iterable[tuple[str | None, str | None]]:
    if source == "claude":
        for message in record.get("chat_messages") or record.get("messages") or ():
            role = "user" if message.get("sender") in {"human", "user"} else message.get("sender")
            text_parts = [block["text"] for block in message.get("content") or ()
                          if block.get("type") in {"text", "voice_note"} and isinstance(block.get("text"), str)]
            yield from ((role, text) for text in dict.fromkeys((message.get("text"), "\n\n".join(text_parts), *text_parts)))
        return

    if isinstance(mapping := record.get("mapping"), dict):
        messages = []
        node_id = record.get("current_node")
        seen = set()
        while node_id and node_id not in seen and node_id in mapping:
            seen.add(node_id)
            node = mapping[node_id]
            if node.get("message"):
                messages.append(node["message"])
            node_id = node.get("parent")
        if node_id:
            return
    else:
        messages = record.get("messages") or ()
    for message in messages:
        content = message.get("content") or {}
        role = (message.get("author") or {}).get("role")
        if content.get("content_type") in {"text", "multimodal_text"}:
            parts = [part for part in content.get("parts") or () if isinstance(part, str)]
            yield from ((role, text) for text in dict.fromkeys(("\n".join(parts), "\n\n".join(parts), *parts)))


def chat_witnesses(source: str, directory: Path, capture_root: Path, paths: list[Path]) -> ChatWitnesses:
    """Collect native text that can corroborate a role-like heading inside a Markdown body."""
    ids = set()
    for path in paths:
        with path.open(encoding="utf-8-sig", errors="replace") as stream:
            header = stream.read(8192)
        # Resolve only exported conversation identities, never links copied into message text.
        if header.startswith("---\n"):
            header = header.partition("\n---\n")[0]
        elif marker := re.search(r"^##[ \t]+(?:User|ChatGPT|Assistant|human|assistant)[ \t]*$", header, re.MULTILINE):
            header = header[:marker.start()]
        if match := CHAT_URL.search(header):
            ids.add(urlsplit(match[1]).path.rstrip("/").rsplit("/", 1)[-1])

    witnesses = defaultdict(lambda: defaultdict(set))

    def collect(record: dict) -> None:
        if not isinstance(record, dict):
            return
        cid = record.get("conversation_id") or record.get("conversationUuid") or record.get("uuid") or record.get("id")
        if cid not in ids:
            return
        for role, text in native_chat_messages(source, record):
            if role not in {"user", "assistant"} or not isinstance(text, str):
                continue
            body = text.replace("\r\n", "\n").strip()
            if CHAT_ROLE.search(body):
                witnesses[cid][role].add(body)

    if not ids:
        return witnesses
    for path in sorted({directory / "conversations.json", *directory.glob("conversations-*.json")}):
        if not path.is_file():
            continue
        try:
            with path.open("rb") as stream:
                for record in ijson.items(stream, "item"):
                    collect(record)
        except (ijson.JSONError, OSError) as error:
            typer.echo(f"warning: could not read native chat evidence {path}: {type(error).__name__}", err=True)
    raw = capture_root / f"{source}-raw"
    for folder in ([raw] if source == "chatgpt" else raw.glob("*")):
        for path in folder.glob("*.json"):
            if path.stem not in ids:
                continue
            try:
                record = json.loads(path.read_bytes())
                collect(record)
            except (ValueError, OSError) as error:
                typer.echo(f"warning: could not read native chat evidence {path}: {type(error).__name__}", err=True)
    return witnesses


def chat_turns(path: Path, witnesses: ChatWitnesses | None = None) -> Iterable[dict[str, Any]]:
    """Parse exported Markdown using its role heading level and original line numbers."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    metadata, transcript = safe_frontmatter(text, path)
    first_line = transcript.lstrip("\n").partition("\n")[0].rstrip()
    # A legacy export can have a conversation title of "User" or "ChatGPT".
    legacy_header = re.match(r"\A\n*# [^\n]+\n\n(?:- [^\n]+\n)*- (?:Link|Created):", transcript)
    modern = first_line in {"# User", "# ChatGPT"} and (metadata.get("source") or not legacy_header)
    level = "#" if modern else "##"
    fence = ""
    markers = []
    fenced_markers = []
    for match in CHAT_MARKER.finditer(transcript):
        hashes, label, delimiter, tail = match.groups()
        if delimiter:
            if not fence and (delimiter[0] == "~" or "`" not in tail):
                fence = delimiter
            elif fence and delimiter.startswith(fence) and not tail.strip():
                fence = ""
                fenced_markers.clear()
        elif hashes == level and (not modern or label in {"User", "ChatGPT"}):
            (fenced_markers if fence else markers).append(match)
    # An unterminated fence can come from a truncated message. Preserve subsequent turn boundaries.
    markers.extend(fenced_markers)
    if not markers:
        return

    header = transcript[:markers[0].start()]
    title = re.search(r"^#[ \t]+(.+)$", header, re.MULTILINE)
    created = re.search(r"^- Created:[ \t]*(.+)$", header, re.MULTILINE)
    link = re.search(r"^- Link:[ \t]*(\S+)", header, re.MULTILINE)
    title = str(metadata.get("title") or (title[1] if title else "")).strip() or path.stem
    url = metadata.get("source") or metadata.get("link") or (link[1] if link else "")
    conversation_id = urlsplit(str(url)).path.rstrip("/").rsplit("/", 1)[-1] or path.stem
    if evidence := (witnesses or {}).get(conversation_id):
        boundaries = []
        body_end = 0
        for marker in markers:
            if marker.start() < body_end:
                continue
            boundaries.append(marker)
            start = WHITESPACE.match(transcript, marker.end()).end()
            if modern and (stamp := CHAT_TIMESTAMP.match(transcript[start:start + 80])):
                start = WHITESPACE.match(transcript, start + stamp.end()).end()
            role = "user" if marker[2] in {"User", "human"} else "assistant"
            # Only matching native text anchored at a role boundary can hide interior headings.
            for body in evidence.get(role, ()):
                end = start + len(body)
                if transcript.startswith(body, start) and transcript[end:end + 1] in {"", "\n"}:
                    body_end = max(body_end, end)
        markers = boundaries
    # The modern frontmatter date describes the export. The legacy Created field describes the conversation.
    created_at = normalize_timestamp(created[1]) if created else ""
    line = text.count("\n", 0, len(text) - len(transcript)) + 1
    previous = 0
    for turn, marker in enumerate(markers, 1):
        start = marker.start()
        line += transcript.count("\n", previous, start)
        previous = start
        end = markers[turn].start() if turn < len(markers) else len(transcript)
        body = transcript[marker.end():end].strip()
        timestamp = created_at
        if modern and (stamp := CHAT_TIMESTAMP.match(body)):
            try:
                timestamp = dt.datetime.fromisoformat(stamp[1]).astimezone(dt.UTC).isoformat()
            except ValueError:
                pass  # Preserve malformed timestamps as message text.
            else:
                body = body[stamp.end():].lstrip()
        yield {
            "native_id": f"{conversation_id}:{turn}", "title": title, "timestamp": timestamp,
            "body": body, "conversation_id": conversation_id, "line": line,
            "role": "user" if marker[2] in {"User", "human"} else "assistant",
        }


def whatsapp_aliases(config: SourceConfig, lids: set[str]) -> dict[str, str]:
    """Resolve candidate LIDs through the same local store used to build the archive."""
    if not lids:
        return {}
    cache_root = Path(os.environ.get("WABACKUP_CACHE_DIR", config.home / ".cache/sanand-scripts/wabackup"))
    archive_key = hashlib.sha256(str(config.whatsapp.resolve()).encode()).hexdigest()[:16]
    state = cache_root / archive_key / "state.json"
    if not state.is_file():
        return {}
    try:
        store = json.loads(state.read_text(encoding="utf-8"))["source"]["store_dir"]
        if not store or not Path(store).is_dir():
            return {}
        result = subprocess.run(
            ["wacli", "--read-only", "--store", store, "--json", "contacts", "resolve", *sorted(lids)],
            text=True, capture_output=True, check=True, timeout=10,
        )
        response = json.loads(result.stdout)
        if response.get("success") is not True:
            return {}
        matches = response["data"]
        return {
            row["input"]: phone + "@s.whatsapp.net" for row in matches
            if isinstance(row, dict) and row.get("resolved") is True and row.get("input") in lids
            and (phone := str(row.get("phone", "")).removeprefix("+")).isascii() and phone.isdecimal()
        }
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        typer.echo(f"warning: could not verify WhatsApp direct-chat aliases: {type(error).__name__}", err=True)
        return {}


def collapse_archive_copies(connection: sqlite3.Connection, config: SourceConfig) -> None:
    # Before ANALYZE, keep items outermost so SQLite probes the repeated-ID lookup once per item.
    rows = connection.execute("""
        WITH repeated AS (
          SELECT source,native_id FROM items
          WHERE source IN ('chatgpt','claude','whatsapp') AND native_id<>'' AND conversation_id<>''
          GROUP BY source,native_id HAVING count(*)>1
        )
        SELECT i.id,i.source,i.native_id,i.conversation_id,i.role,i.timestamp,i.body,i.locator,i.extra,i.title
        FROM items i CROSS JOIN repeated r USING(source,native_id) ORDER BY i.id
    """).fetchall()
    chats_by_message = defaultdict(set)
    for _, source, native_id, chat, *_ in rows:
        if source == "whatsapp":
            chats_by_message[native_id].add(chat)
    lids = {chat for chats in chats_by_message.values() if len(chats) > 1 for chat in chats if re.fullmatch(r"[0-9]+@lid", chat)}
    aliases = whatsapp_aliases(config, lids)

    groups = defaultdict(list)
    for item_id, source, native_id, chat, role, timestamp, body, locator, raw_extra, title in rows:
        extra = json.loads(raw_extra)
        if source == "whatsapp":
            if re.fullmatch(r"[0-9]+@c\.us", chat):
                chat = chat.partition("@")[0] + "@s.whatsapp.net"
            key = (source, aliases.get(chat, chat), native_id)
            quality = ("deletedForMe" in extra, bool(extra.get("isRecalled") or extra.get("deletedForMe")),
                       bool(extra.get("isEdited")), normalize_timestamp(extra.get("scrapedAt")), bool(body))
        else:
            # Legacy Markdown uses ordinal IDs. Require an exact turn match before merging copies.
            key = (source, chat, native_id, role, timestamp, body)
            quality = ()
        groups[key].append((quality, item_id, locator, extra, title))

    for copies in groups.values():
        if len(copies) == 1:
            continue
        _, kept, _, extra, title = max(copies, key=lambda row: (row[0], -row[1]))
        extra["alternate_locators"] = [locator for _, item_id, locator, _, _ in copies if item_id != kept]
        title_aliases = "\n".join(sorted({alias for *_, alias in copies if alias and alias != title}))
        connection.execute("UPDATE items SET extra=?,title_aliases=? WHERE id=?", (compact_json(extra), title_aliases, kept))
        for _, item_id, _, _, _ in copies:
            if item_id == kept:
                continue
            connection.execute(
                "INSERT OR IGNORE INTO item_entities SELECT ?,entity_id,role FROM item_entities WHERE item_id=?",
                (kept, item_id),
            )
            connection.execute("DELETE FROM item_entities WHERE item_id=?", (item_id,))
            connection.execute("DELETE FROM items WHERE id=?", (item_id,))


def index_swipe(connection: sqlite3.Connection, config: SourceConfig, paths: list[Path]) -> str:
    """Index current judgments, not unanswered prompts or superseded votes."""
    root = config.home / "Dropbox/Apps/swipe"
    paths.extend(sorted(p for p in root.glob("decisions-*.jsonl")
                        if re.fullmatch(r"decisions-\d{4}-\d{2}\.jsonl", p.name)))
    try:
        if any("conflicted copy" in p.name.casefold() for p in root.glob("decisions-*.jsonl")):
            raise ValueError("conflicted decision journal")
        events = []
        ids = set()
        for path in paths:
            for line, event in json_lines(path):
                if event["id"] in ids:
                    raise ValueError("duplicate decision event ID")
                ids.add(event["id"])
                events.append((event, f"{display_path(path, config.home)}#L{line}"))
        undone = {e["target"] for e, _ in events if e["op"] == "undo" and not e.get("orphaned")}
        groups = defaultdict(dict)
        # Match Swipe: latest user time wins, server order breaks ties; undo removes its target.
        for event, locator in sorted(events, key=lambda pair: (
                normalize_timestamp(pair[0]["time"]), pair[0]["seq"])):
            field = {"vote": "choice", "skip": "choice", "undecide": "choice",
                     "comment": "comment"}.get(event["op"])
            if not field or event["id"] in undone:
                continue
            card = event["snapshot"]
            key = tuple(card[k] for k in ("id", "question", "a", "b"))
            groups[key][field] = (event, locator)
        records = []
        for key, fields in groups.items():
            choice, comment = fields.get("choice"), fields.get("comment")
            vote = choice if choice and choice[0]["op"] == "vote" else None
            comment = comment if comment and comment[0].get("comment") else None
            if not (vote or comment):
                continue
            evidence = [pair for pair in (vote, comment, choice if not vote else None) if pair]
            event, locator = max(evidence, key=lambda pair: (
                normalize_timestamp(pair[0]["time"]), pair[0]["seq"]))
            card = event["snapshot"]
            answer = vote[0]["answer"] if vote else (choice[0]["op"] if choice else "No vote")
            body = f"Question: {key[1]}\nA: {key[2]}\nB: {key[3]}\nCurrent answer: {answer}"
            if comment:
                body += f"\nMy comment: {comment[0]['comment']}"
            summary = body + "\nCard context (agent-written): " + card.get("context", "")
            records.append(dict(
                source="swipe", native_id=hashlib.sha256(compact_json(key).encode()).hexdigest(),
                timestamp=normalize_timestamp(event["time"]), title=key[1], body=body, summary=summary,
                locator=locator, author="Anand", role="user",
                extra=compact_json({"card": key[0], "category": card.get("category", ""),
                    "sources": card.get("sources", []),
                    "evidence": [{"id": e["id"], "locator": loc} for e, loc in evidence]}),
            ))
    except (OSError, ValueError, KeyError, TypeError) as error:
        return f"Swipe journal unavailable or invalid: {error}"
    for record in records:
        add_item(connection, **record)
    return ""



# The archive is already versioned by phonesync. Index its published snapshots,
# not directory globs of historical copies left by the update-only laptop mirror.
PHONE_SOURCES = {
    "calls": "phone_calls", "sms": "phone_sms", "shared_files": "phone_files",
    "app_usage": "phone_usage", "readera": "phone_reading", "antennapod": "phone_podcast",
    "settings_system": "phone_settings", "settings_global": "phone_settings", "settings_secure": "phone_settings",
}
PHONE_NAMES = {
    "com.microsoft.emmx": "Microsoft Edge browser", "com.google.ai.edge.gallery": "Google AI Edge Gallery",
    "org.readera": "ReadEra ebook reader",
    "de.danoeh.antennapod": "AntennaPod podcast player", "com.termux": "Termux",
    "com.whatsapp": "WhatsApp", "com.whatsapp.w4b": "WhatsApp Business",
    "com.openai.chatgpt": "ChatGPT", "com.google.android.youtube": "YouTube",
    "org.telegram.messenger": "Telegram", "com.android.chrome": "Chrome browser",
    "com.google.android.apps.maps": "Google Maps", "com.devhd.feedly": "Feedly",
}
# Only operational settings; arbitrary Android settings can contain private IDs.
PHONE_SETTINGS = {"screen_brightness", "screen_brightness_mode", "screen_off_timeout", "font_scale", "accelerometer_rotation", "peak_refresh_rate", "min_refresh_rate", "user_refresh_rate", "low_power", "adaptive_battery_management_enabled", "wifi_scan_always_enabled", "ble_scan_always_enabled", "private_dns_mode", "adb_enabled", "adb_wifi_enabled", "lock_screen_allow_private_notifications", "lock_screen_show_notifications", "notification_badging", "doze_always_on", "wifi_on", "bluetooth_on", "mobile_data", "auto_time", "auto_time_zone", "haptic_feedback_enabled", "sound_effects_enabled"}


def phone_time(value: Any, *, milliseconds: bool = True) -> str:
    """Convert Android epoch values; zero means unknown, not 1970."""
    try:
        value = float(value)
        if value <= 0:
            return ""
        return dt.datetime.fromtimestamp(value / (1000 if milliseconds else 1), dt.UTC).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def phone_party(value: Any) -> str:
    """Keep alphanumeric sender IDs; mask phone numbers in broad search."""
    label = str(value or "").strip()
    if re.fullmatch(r"[+\d\s().-]+", label):
        digits = re.sub(r"\D", "", label)
        return "number ending " + digits[-4:] if digits else "unknown"
    return label or "unknown"


def phone_projection(name: str, data: dict, snapshot: str) -> dict | None:
    """Short searchable facts, never a substitute for the original record."""
    if name == "calls":
        kind = {1: "incoming", 2: "outgoing", 3: "missed", 4: "voicemail",
                5: "rejected", 6: "blocked", 7: "answered externally"}.get(data.get("type"), "unknown")
        party = phone_party(data.get("name") or data.get("number"))
        return {"timestamp": phone_time(data.get("date")), "title": f"{kind.title()} call: {party}",
                    "author": party, "body": f"{kind} phone call; duration {data.get('duration', 'unknown')} seconds; SIM {data.get('simid', 'unknown')}"}
    if name == "sms":
        kind = {1: "received", 2: "sent", 3: "draft", 4: "outbox", 5: "failed", 6: "queued"}.get(data.get("type"), "unknown")
        party = phone_party(data.get("address"))
        return {"timestamp": phone_time(data.get("date")), "title": f"SMS {kind}: {party}", "author": party,
                    "body": f"SMS metadata only; {kind}; read flag {data.get('read', 'unknown')}; message body not indexed"}
    if name == "shared_files":
        path = str(data.get("path", ""))
        if not path.startswith("/sdcard/") or not data.get("readable"):
            return None
        title = path.rsplit("/", 1)[-1]
        if title.startswith((".trashed-", ".pending-")):
            return None
        # Paths preserve the category (e.g. Download, Music, Recordings).
        return {"timestamp": phone_time(data.get("mtime")), "title": title,
                    "body": f"Last observed path: {path}; size {data.get('size')} bytes; timestamp is file modification, not download time; archive snapshot {snapshot}"}
    if name == "app_usage":
        # Daily native summaries only: weekly/monthly/yearly totals overlap.
        if data.get("kind") != "summary" or data.get("interval") != "daily":
            return None
        package = str(data.get("package", ""))
        if not package:
            return None
        used = data.get("totalTimeUsed")
        if not isinstance(used, (int, float)) or used <= 0:
            return None
        label = PHONE_NAMES.get(package, package)
        begin = phone_time(data.get("begin_ms"))
        return {"timestamp": phone_time(data.get("lastTimeUsed")) or begin,
                    "title": f"{label}: daily app usage",
                    "body": f"Package {package}; interval start {begin}; Android totalTimeUsed {used} ms ({used / 60000:.2f} min); appLaunchCount {data.get('appLaunchCount', 'unknown')}; not battery energy"}
    if name == "readera":
        if data.get("kind") != "book":
            return None
        book = data["record"]["data"]
        title = book.get("doc_title") or book.get("doc_file_name_title")
        if not title:
            return None
        raw = book.get("doc_position")
        try:
            pos = json.loads(raw) if isinstance(raw, str) else raw or {}
        except ValueError:
            pos = {}
        ratio = pos.get("ratio")
        progress = f"{100 * ratio:.1f}%" if isinstance(ratio, (float, int)) and 0 <= ratio <= 1 else "unknown"
        deleted = "; deleted in reader" if book.get("doc_delete_time") else ""
        return {"timestamp": phone_time(book.get("doc_last_read_time") or book.get("doc_activity_time")),
                    "title": str(title), "author": str(book.get("doc_authors") or ""),
                    "body": f"ReadEra reading position {progress}; page {pos.get('page', '?')} of {pos.get('pagesCount', '?')}; backup {snapshot}{deleted}"}
    if name == "antennapod":
        record = data.get("record", {})
        if data.get("kind") == "subscription":
            title = record.get("title")
            return {"timestamp": snapshot, "title": str(title), "body": f"AntennaPod podcast subscription; backup {snapshot}"} if title else None
        if data.get("kind") != "playback":
            return None
        title = record.get("episode_title")
        if not title:
            return None
        pos = record.get("position")
        last = record.get("last_played_time") or record.get("lastPlayedTime") or record.get("last_played")
        completed = record.get("playback_completion_date") or record.get("playbackCompletionDate")
        if not (pos or last or completed or record.get("played_duration")):
            return None
        return {"timestamp": phone_time(last or completed), "title": str(title),
                    "body": f"AntennaPod podcast playback: {record.get('podcast_title') or 'unknown feed'}; position {pos} ms; duration {record.get('duration')} ms; backup {snapshot}"}
    if name.startswith("settings_") and data.get("name") in PHONE_SETTINGS:
        key = data["name"]
        return {"timestamp": snapshot, "title": key.replace("_", " "),
                    "body": f"{name}: {key} = {data.get('value')}; archived snapshot {snapshot}, not live"}
    return None


# Structured numeric evidence remains available to analytical queries, without
# copying arbitrary provider fields or private message contents into the index.
PHONE_METRICS = {
    "calls": ("type", "duration", "simid"),
    "sms": ("type", "read"),
    "shared_files": ("size", "mtime", "readable"),
    "app_usage": ("package", "interval", "begin_ms", "lastTimeUsed", "totalTimeUsed", "appLaunchCount"),
}


def index_phone(connection: sqlite3.Connection, config: SourceConfig,
                source_paths: dict[str, list[Path]], alias_entities: dict[str, set[int]]) -> dict[str, str]:
    """Fail closed per snapshot; stable device/row IDs and original line locators."""
    warnings: dict[str, list[str]] = defaultdict(list)
    for manifest_path in sorted(config.data.glob("phone-*/manifest.json")):
        root = manifest_path.parent
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            device = str(manifest["device"]["device_id"])
            if manifest["format"] != 2 or root.name != f"phone-{device}":
                raise ValueError("invalid phone manifest identity")
            refs = manifest["sources"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            for target in set(PHONE_SOURCES.values()):
                warnings[target].append(f"{root.name}: manifest unavailable ({type(exc).__name__})")
            continue
        for name, target in PHONE_SOURCES.items():
            ref = refs.get(name)
            if not ref:
                if not name.startswith("settings_"):
                    warnings[target].append(f"{root.name}: no {name} snapshot")
                continue
            connection.execute("SAVEPOINT phone_source")
            try:
                path = root / ref["path"]
                if path.resolve().parent != root.resolve():
                    raise ValueError("snapshot path outside archive")
                snapshot = phone_time(ref.get("export_mtime"), milliseconds=False) or file_mtime([path])
                with path.open("rb") as handle:
                    if hashlib.file_digest(handle, "sha256").hexdigest() != ref["sha256"]:
                        raise ValueError("snapshot hash mismatch")
                    handle.seek(0)
                    for number, raw in enumerate(handle, 1):
                        entry = json.loads(raw)
                        meta, data = entry["_sync"], entry["data"]
                        # Deleted files aren't current inventory. Historical calls are
                        # retained events, not current call-log membership.
                        if meta.get("missing_since") and name not in {"calls", "sms"}:
                            continue
                        row = phone_projection(name, data, snapshot)
                        if not row:
                            continue
                        item = add_item(connection, source=target,
                            native_id=f"{device}:{name}:{meta['id']}",
                            locator=f"{display_path(path, config.home)}#L{number}",
                            role="observed", extra=compact_json({"device": device, "archive_source": name,
                                "snapshot": snapshot, "first_seen": meta.get("first_seen"),
                                "last_changed": meta.get("last_changed"), "missing_since": meta.get("missing_since"),
                                "metrics": {k: data[k] for k in PHONE_METRICS.get(name, ()) if k in data}}), **row)
                        if name == "calls":
                            link_item(connection, item, alias_entities, "counterparty", data.get("name"))
                connection.execute("RELEASE phone_source")
                source_paths[target].append(path)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                connection.execute("ROLLBACK TO phone_source")
                connection.execute("RELEASE phone_source")
                warnings[target].append(f"{root.name}/{name}: {exc}")
    # The legacy journal is merged across devices; never label an unknown
    # device as a phone. Phone-origin batches have explicit archive provenance.
    music = config.home / "Music"
    paths = sorted((music / "music-events/phone").glob("*.jsonl"))
    paths += [music / "music-events.jsonl"] if (music / "music-events.jsonl").exists() else []
    seen = set()
    for path in paths:
        try:
            for line, data in json_lines(path):
                device = str(data.get("device") or "")
                phone_origin = path.parent.name == "phone" or bool(re.search(r"phone|android|redmi", device, re.IGNORECASE))
                if not phone_origin or not data.get("id") or data["id"] in seen:
                    continue
                seen.add(data["id"])
                event = str(data.get("event") or data.get("type") or data.get("action") or "event")
                track = str(data.get("track") or data.get("query") or "")
                timing = {key: data[key] for key in ("duration_ms", "ms_from_request", "ms_to_ready", "ms") if key in data}
                add_item(connection, source="phone_music", native_id=str(data["id"]),
                         timestamp=normalize_timestamp(data.get("time") or data.get("timestamp")),
                         title=f"Music {event}: {track}", body=f"Music player event {event}; track/query {track}; timing {compact_json(timing)}",
                         role="observed", locator=f"{display_path(path, config.home)}#L{line}")
            source_paths["phone_music"].append(path)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            warnings["phone_music"].append(f"{path.name}: {type(exc).__name__}")
    # Reuse the existing usage index when the raw journal is inaccessible
    # (e.g. a mirrored file with restrictive ACLs). Never infer the device.
    usage = config.data / "usage/usage.sqlite"
    if usage.is_file():
        try:
            with closing(sqlite3.connect(usage.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                rows = db.execute("""SELECT time,action,target,duration_ms,source_id,part
                    FROM events WHERE source='music-events' AND lower(device)='phone'
                    ORDER BY time,source_id""")
                for stamp, event, track, duration, event_id, part in rows:
                    if not event_id or event_id in seen:
                        continue
                    seen.add(event_id)
                    add_item(connection, source="phone_music", native_id=str(event_id),
                        timestamp=normalize_timestamp(stamp), title=f"Music {event}: {track or ''}",
                        body=f"Music player playback telemetry: {event}; track/query {track or ''}; duration {duration} ms; derived from usage index",
                        role="observed", locator=f"{display_path(usage, config.home)}#events:{event_id}",
                        extra=compact_json({"original_path": part, "source_id": event_id, "derived": True}))
            source_paths["phone_music"].append(usage)
        except (OSError, sqlite3.Error) as exc:
            warnings["phone_music"].append(f"usage index: {type(exc).__name__}")
    if not seen:
        warnings["phone_music"].append("No verified phone-origin music events available")
    return {source: "; ".join(messages) for source, messages in warnings.items()}


def index_team_sites(connection: sqlite3.Connection, config: SourceConfig, source_paths: dict[str, list[Path]]) -> None:
    """Index the Innovation Team's demos and meeting items, and the AI Builders notes, from their repos."""
    shown: dict[str, str] = {}  # demo -> latest meeting that showed it
    for path in sorted((config.innovation_team / "meetings").glob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        try:
            meeting = SAFE_YAML.load(text)
        except YAMLError as error:
            detail = getattr(error, "problem", None) or str(error)
            typer.echo(f"🟡 Skipped malformed YAML, fix the file: {path} ({detail})", err=True)
            continue
        if not isinstance(meeting, dict):
            typer.echo(f"🟡 Skipped malformed YAML, fix the file: {path} (expected mapping)", err=True)
            continue
        date, display = timestamp_from_name(path.name), display_path(path, config.home)
        items = meeting.get("items") or []
        lines = [number for number, line in enumerate(text.splitlines(), 1) if line.startswith("  - ")]
        add_item(connection, source="innovation_team", native_id=path.stem, timestamp=date, title=meeting["headline"],
                 body=meeting.get("summary", ""), summary="Innovation Team meeting", locator=f"{display}#L1")
        for number, item in enumerate(items):
            if demo := item.get("demo"):
                shown[demo] = max(date, shown.get(demo, ""))
            add_item(
                connection, source="innovation_team", native_id=f"{path.stem}@{item.get('at', number)}", timestamp=date,
                title=item["title"], body="\n".join(filter(None, [item.get("text"), item.get("next")])),
                summary=f"Innovation Team meeting item at {item.get('at', '?')}. Demo: {demo or 'none'}",
                author=" / ".join(listify(item.get("who"))),
                # Nested lists also start with a dash, so point to a line only when the two counts agree.
                locator=f"{display}#L{lines[number] if len(lines) == len(items) else 1}", extra=compact_json(item),
            )
        source_paths["innovation_team"].append(path)
    for source, folder, people, dated, summary in (
        ("innovation_team", config.innovation_team / "demos", "people", "clip", "tagline"),
        ("aibuilders", config.aibuilders / "notes", "contributors", "updated", ""),
    ):
        for path in sorted(folder.glob("*.md")):
            text = path.read_text(encoding="utf-8")
            metadata, body = safe_frontmatter(text, path)
            lead = re.search(r"## In 30 seconds\s+(.+)", body)
            add_item(
                connection, source=source, native_id=f"{folder.name}/{path.stem}",
                timestamp=shown.get(path.stem) or str(metadata.get(dated) or "")[:10],
                title=metadata.get("title") or path.stem, body=text, author=" / ".join(listify(metadata.get(people))),
                summary=" ".join(filter(None, [metadata.get(summary) or (lead[1] if lead else ""), str(metadata.get("url") or "")])),
                locator=f"{display_path(path, config.home)}#L1",
            )
            source_paths[source].append(path)


def index_weekly(connection: sqlite3.Connection, config: SourceConfig, paths: list[Path]) -> None:
    """Index the weekly packs' own rows: commits, coding-agent prompts, talk notes, TILs and daily deeds."""
    # The packs' ledger.jsonl and swipe rows repeat sources that are indexed directly.
    # Codex's approval checks and scripted agents send one prompt many times: keep the first of each opening.
    seen: set[str] = set()
    for path in sorted((config.data / "weekly").glob("????-??-??/artifacts.jsonl")):
        for line, row in json_lines(path):
            kind = row["src"]
            title = f"{kind}: {' '.join(row['text'].split())[:120]}"
            if kind == "swipe" or title in seen:
                continue
            seen.add(title)
            add_item(
                connection, source="weekly", native_id=f"{row['ref']}#{line}", timestamp=normalize_timestamp(row["time"]),
                title=title, body=row["text"],
                summary=" ".join(filter(None, [kind, row.get("ctx", ""), row["ref"]])),
                role="user" if kind.endswith("-session") else "", locator=f"{display_path(path, config.home)}#L{line}",
            )
        paths.append(path)


def index_sources(connection: sqlite3.Connection, config: SourceConfig, built_at: str) -> None:
    source_paths: dict[str, list[Path]] = defaultdict(list)
    transcript_ids: dict[str, int] = {}
    transcript_people: dict[int, list[str]] = {}

    if config.transcripts.is_dir():
        for path in sorted(config.transcripts.glob("*.md")):
            if not DATE_FILE.match(path.name):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            metadata, body = safe_frontmatter(text, path)
            summary = "\n".join(listify(metadata.get("summary")))
            keywords = listify(metadata.get("keywords"))
            people = listify(metadata.get("people"))
            self_notes = "; ".join(note["note"] for note in metadata.get("notes-to-self") or [])
            native_id = path.name
            locator = display_path(path, config.home)
            item_id = add_item(
                connection, source="transcript", native_id=native_id,
                timestamp=timestamp_from_name(path.name),
                title=re.sub(r"^\d{4}-\d{2}-\d{2}[ -]*", "", path.stem), body=body,
                summary="\n".join(filter(None, [summary, "Keywords: " + ", ".join(keywords) if keywords else "", self_notes and f"Notes to self: {self_notes}"])),
                locator=locator, author=" / ".join(people),
                extra=compact_json({"people": people, "keywords": keywords}),
            )
            transcript_ids[path.name] = item_id
            transcript_people[item_id] = people
            for action in listify(metadata.get("actions")):
                owner, due, fingerprint = action_parts(action)
                connection.execute(
                    "INSERT INTO actions(item_id,action_text,owner,due_date,fingerprint) VALUES(?,?,?,?,?)",
                    (item_id, action, owner, due, fingerprint),
                )
            source_paths["transcript"].append(path)

    alias_entities: dict[str, set[int]] = defaultdict(set)
    if config.about.is_dir():
        for path in sorted(config.about.glob("*.md")):
            if path.name.startswith("week-"):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            heading = re.search(r"^#\s+(.+?)\s*$", text, re.MULTILINE)
            canonical = (heading.group(1) if heading else path.stem).strip()
            locator = display_path(path, config.home)
            about_item = add_item(
                connection, source="about", native_id=path.name, title=canonical,
                body=text, locator=locator,
            )
            cursor = connection.execute(
                "INSERT INTO entities(canonical_name,profile_path) VALUES(?,?)", (canonical, locator)
            )
            entity_id = int(cursor.lastrowid)
            aliases = {canonical.casefold(), path.stem.casefold(), *strong_aliases(text)}
            for alias in sorted(aliases):
                connection.execute("INSERT INTO aliases(entity_id,alias) VALUES(?,?)", (entity_id, alias))
                alias_entities[alias].add(entity_id)
            connection.execute(
                "INSERT OR IGNORE INTO item_entities(item_id,entity_id,role) VALUES(?,?,?)",
                (about_item, entity_id, "profile"),
            )
            cited_names = {
                unquote(Path(match).name)
                for match in re.findall(r"(?:\.\./transcripts/|Dropbox/notes/transcripts/)([^\]\)`\n]+?\.md)", text)
            }
            for name in cited_names:
                if item_id := transcript_ids.get(name):
                    connection.execute(
                        "INSERT OR IGNORE INTO item_entities(item_id,entity_id,role) VALUES(?,?,?)",
                        (item_id, entity_id, "evidence"),
                    )
            source_paths["about"].append(path)

    for item_id, people in transcript_people.items():
        for person in people:
            for entity_id in linked_entities(alias_entities, person):
                connection.execute(
                    "INSERT OR IGNORE INTO item_entities(item_id,entity_id,role) VALUES(?,?,?)",
                    (item_id, entity_id, "mentioned"),
                )

    account_dirs = []
    if config.data.is_dir():
        account_dirs = sorted(path for path in config.data.iterdir() if path.is_dir() and "@" in path.name)
    for account_dir in account_dirs:
        account = account_dir.name
        paths = [
            (path, source)
            for stem, source in (("mail", "mail"), ("calendar", "calendar"), ("chat", "gchat"))
            for path in sorted(account_dir.glob(f"{stem}-????-??.jsonl")) + [account_dir / f"{stem}.jsonl"]
            if path.exists()
        ]
        for path, source in paths:
            for line_number, row in json_lines(path):
                locator = f"{display_path(path, config.home)}#L{line_number}"
                if source == "mail":
                    author = str(row.get("from", ""))
                    role = "user" if parseaddr(author)[1].casefold() == account.casefold() else "other"
                    extra_keys = ("to", "cc", "bcc", "attachments", "size")
                    item_id = add_item(
                        connection, source=source, native_id=row.get("id", ""),
                        timestamp=normalize_timestamp(row.get("time")), title=row.get("subject", ""),
                        body=row.get("body", ""), summary=row.get("snippet", ""), locator=locator,
                        thread_id=row.get("thread_id") or row.get("threadId", ""), account=account,
                        author=author, role=role,
                        extra=compact_json({key: row[key] for key in extra_keys if key in row}),
                    )
                    link_item(connection, item_id, alias_entities, "sender", row.get("from"))
                    link_item(connection, item_id, alias_entities, "recipient", *(row.get(key) for key in ("to", "cc", "bcc")))
                elif source == "calendar":
                    extra_keys = (
                        "attendees", "attendee_status", "status", "end_time", "location", "hangout_link",
                        "recurring_event_id", "original_start_time",
                    )
                    item_id = add_item(
                        connection, source=source, native_id=row.get("id", ""),
                        timestamp=normalize_timestamp(row.get("time")), title=row.get("title", ""),
                        body=row.get("body", ""), locator=locator,
                        conversation_id=row.get("recurring_event_id", ""), account=account,
                        author=row.get("organizer", ""),
                        extra=compact_json({key: row[key] for key in extra_keys if key in row}),
                    )
                    link_item(connection, item_id, alias_entities, "organizer", row.get("organizer"))
                    link_item(connection, item_id, alias_entities, "attendee", row.get("attendees"))
                else:
                    extra_keys = ("sender_id", "space_id", "reactions", "attachments", "cards")
                    item_id = add_item(
                        connection, source=source, native_id=row.get("id", ""),
                        timestamp=normalize_timestamp(row.get("time")), title=row.get("space_name", ""),
                        body=row.get("body", ""), locator=locator, thread_id=row.get("thread_id", ""),
                        conversation_id=row.get("space_id", ""), account=account,
                        author=row.get("sender_name", ""),
                        extra=compact_json({key: row[key] for key in extra_keys if key in row}),
                    )
                    link_item(connection, item_id, alias_entities, "sender", row.get("sender_id"), row.get("sender_name"))
            source_paths[source].append(path)

        drive = account_dir / "drive.jsonl"
        if drive.exists():
            for line_number, row in json_lines(drive):
                extra = {key: value for key, value in row.items() if key not in {"id", "name", "modifiedTime", "webViewLink"}}
                add_item(
                    connection, source="drive", native_id=row.get("id", ""),
                    timestamp=normalize_timestamp(row.get("modifiedTime")), title=row.get("name", ""),
                    locator=row.get("webViewLink") or f"{display_path(drive, config.home)}#L{line_number}",
                    account=account, extra=compact_json(extra),
                )
            source_paths["drive"].append(drive)

    if config.whatsapp.is_dir():
        for path in sorted(config.whatsapp.glob("*.jsonl")):
            for line_number, row in json_lines(path):
                # Prefer the current wacli view; the top-level fields retain the CDP source.
                original = row
                current = row.get("wacli", {})
                row = dict(row)
                for target, source in (("time", "Timestamp"), ("conversationTitle", "ChatName"),
                                       ("text", "Text"), ("isOutgoing", "FromMe"),
                                       ("mediaType", "MediaType"), ("isEdited", "Edited"), ("isRecalled", "Revoked")):
                    if source in current:
                        row[target] = current[source]
                sender = current.get("SenderJID", "")
                if sender:
                    row["userId"] = sender
                # Retain display names when the CLI only has an empty name or numeric JID.
                display_name = current.get("SenderName", "")
                row["author"] = (display_name if display_name and not display_name.lstrip("+").isdigit() else row.get("author")) or display_name or sender
                if sender.endswith("@s.whatsapp.net"):
                    row["authorPhone"] = sender.partition("@")[0]
                extra_keys = (
                    "userId", "authorPhone", "isOutgoing", "reactions", "linkUrl", "linkSite",
                    "linkTitle", "mediaType", "scrapedAt", "mediaPath", "isEdited", "isRecalled",
                )
                extra = {key: row[key] for key in extra_keys if key in row}
                if current:
                    extra["deletedForMe"] = current.get("DeletedForMe", False)
                    if original.get("text") != row.get("text"):
                        extra["legacyText"] = original.get("text", "")
                author = row.get("author") or row.get("authorPhone") or row.get("userId", "")
                item_id = add_item(
                    connection, source="whatsapp", native_id=row.get("messageId", ""),
                    timestamp=normalize_timestamp(row.get("time")),
                    title=row.get("conversationTitle", path.stem), body=row.get("text", ""),
                    locator=f"{display_path(path, config.home)}#L{line_number}",
                    conversation_id=row.get("conversationId", ""), author=author,
                    role="user" if row.get("isOutgoing") else "other",
                    extra=compact_json(extra),
                )
                link_item(
                    connection, item_id, alias_entities, "sender",
                    row.get("userId"), row.get("authorPhone"), row.get("author"),
                )
            source_paths["whatsapp"].append(path)

    for source, directory in (("chatgpt", config.chatgpt), ("claude", config.claude), ("gemini", config.gemini)):
        if not directory.is_dir():
            continue
        paths = sorted(directory.glob("*.md"))
        # Gemini's raw captures have another format, so they can't confirm headings inside a message.
        witnesses = None if source == "gemini" else chat_witnesses(source, directory, config.data / "anand-chrome-tools", paths)
        for path in paths:
            location = display_path(path, config.home)
            for turn in chat_turns(path, witnesses):
                line = turn.pop("line")
                add_item(
                    connection, source=source, locator=f"{location}#L{line}", **turn,
                )
            source_paths[source].append(path)

    for path in config.assets:
        if not path.exists():
            continue
        display = display_path(path, config.home)
        if path.suffix == ".json":
            data = json.loads(path.read_text(encoding="utf-8"))
            entries = data if isinstance(data, list) else next((value for value in data.values() if isinstance(value, list)), [])
            for index, entry in enumerate(entries):
                if not isinstance(entry, dict):
                    continue
                key = str(entry.get("id") or entry.get("slug") or entry.get("title") or index)
                add_item(
                    connection, source="asset_registry", native_id=f"{display}#{key}",
                    timestamp=normalize_timestamp(entry.get("date") or entry.get("created")),
                    title=entry.get("title") or entry.get("name") or key,
                    body=compact_json(entry), summary=entry.get("summary") or entry.get("description", ""),
                    locator=f"{display}#{key}", extra=compact_json(entry),
                )
        else:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            asset_lines = [(number, line) for number, line in enumerate(lines, 1) if line.startswith("- ")]
            if path.name == "description.md":
                asset_lines = [(number, line) for number, line in enumerate(lines, 1) if ":description:" in line]
            if not asset_lines:
                asset_lines = [(1, "\n".join(lines))]
            for number, line in asset_lines:
                link = re.search(r"\[([^]]+)\]\(([^)]+)\)", line)
                title = link.group(1) if link else re.sub(r"^[^:]+:description:\s*|^-\s*", "", line)[:160]
                key = link.group(2) if link else line.split(":description:", 1)[0]
                add_item(
                    connection, source="asset_registry", native_id=f"{display}#{key}",
                    title=title, body=line, locator=f"{display}#L{number}",
                )
        source_paths["asset_registry"].append(path)

    feedly = config.data / "feedly"
    for path in sorted(feedly.glob("read-????-??.jsonl")) + [feedly / "pending.jsonl", feedly / "saved.jsonl"]:
        if not path.is_file():
            continue
        source_paths["feedly"].append(path)
        for line, row in json_lines(path):
            status = row["status"]
            timestamp = row["action_at"] if status == "read" else row["published"]
            add_item(connection, source="feedly", native_id=f"{status}:{row['id']}:{row['action_at'] if status == 'read' else ''}",
                     timestamp=normalize_timestamp(timestamp), title=row["title"], body=row["body"],
                     summary=f"Feedly {status}: {row['feed']} · {row['url']}",
                     author=row["author"], locator=f"{display_path(path, config.home)}#L{line}",
                     extra=compact_json({"status": status, "url": row["url"], "feed": row["feed"],
                                         "observed_at": row["observed_at"], "action_at": row["action_at"]}))
    index_team_sites(connection, config, source_paths)
    index_weekly(connection, config, source_paths["weekly"])
    swipe_warning = index_swipe(connection, config, source_paths["swipe"])
    phone_warnings = index_phone(connection, config, source_paths, alias_entities)
    collapse_archive_copies(connection, config)
    all_sources = ("transcript", "about", "mail", "calendar", "gchat", "whatsapp", "chatgpt", "claude", "gemini", "drive", "asset_registry", "innovation_team", "aibuilders", "weekly", "swipe", "feedly") + tuple(sorted(set(PHONE_SOURCES.values()) | {"phone_music"}))
    for source in all_sources:
        paths = source_paths[source]
        row = connection.execute(
            "SELECT count(*),coalesce(max(timestamp),'') FROM items WHERE source=?", (source,)
        ).fetchone()
        warning = swipe_warning if source == "swipe" else phone_warnings.get(source, "")
        if not paths and not warning:
            warning = "source missing or no production input found"
        elif not row[0] and source in {"chatgpt", "claude", "gemini"}:
            warning = f"no chat turns found in {len(paths)} Markdown files"
        connection.execute(
            "INSERT INTO source_status VALUES(?,?,?,?,?,?)",
            (source, row[1], file_mtime(paths), row[0], built_at, warning),
        )


def validate_database(connection: sqlite3.Connection) -> None:
    integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise RuntimeError(f"SQLite integrity check failed: {integrity}")
    # Counting an external-content FTS table reads items and cannot detect missing postings.
    connection.execute("INSERT INTO item_fts(item_fts,rank) VALUES('integrity-check',1)")
    missing = connection.execute("SELECT count(*) FROM items WHERE locator='' OR locator IS NULL").fetchone()[0]
    if missing:
        raise RuntimeError(f"{missing} indexed items have no locator")


def rebuild_database(database: Path, config: SourceConfig | None = None) -> dict[str, Any]:
    """Build privately and atomically publish the last successfully completed rebuild."""
    config = config or SourceConfig.for_home(Path.home())
    database = Path(database).expanduser()
    database.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    built_at = dt.datetime.now(dt.UTC).isoformat()
    with TemporaryDirectory(prefix=".context-rebuild-", dir=database.parent) as directory:
        temp = Path(directory) / database.name
        with closing(sqlite3.connect(temp)) as connection:
            connection.executescript(SCHEMA)
            index_sources(connection, config, built_at)
            connection.execute("INSERT INTO item_fts(item_fts) VALUES('rebuild')")
            connection.execute("PRAGMA optimize")
            validate_database(connection)
            connection.commit()
            counts = dict(connection.execute("SELECT source,row_count FROM source_status ORDER BY source"))
        database_bytes = temp.stat().st_size
        os.replace(temp, database)
    return {
        "database": str(database), "counts": counts, "database_bytes": database_bytes,
        "built_at": built_at, "rebuild_seconds": round(time.perf_counter() - started, 3),
    }


def connect(database: Path) -> sqlite3.Connection:
    uri = f"{Path(database).expanduser().absolute().as_uri()}?mode=ro&immutable=1"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def intent_text(query: str) -> str:
    text = unquote(query or "")
    cuts = [
        match.start() for pattern in (
            r"\n\s*(?:#+\s*)?Guardrails\s*:", r"\n\s*<skill\b", r"\n\s*Use relevant skills\s*:",
        ) if (match := re.search(pattern, text, re.IGNORECASE)) and match.start() > 0
    ]
    return text[:min(cuts)] if cuts else text[:1800]


def query_tokens(text: str) -> list[str]:
    seen: set[str] = set()
    tokens = []
    for token in WORD.findall(text):
        folded = token.casefold().strip("./-")
        if len(folded) > 2 and folded not in seen and folded not in QUERY_STOP and folded not in {"subject", "from"}:
            seen.add(folded)
            tokens.append(folded)
    return tokens[:18]


def fts_expression(tokens: list[str], column: str = "") -> str:
    prefix = f"{column}:" if column else ""
    return " OR ".join(f'{prefix}"{token}"' for token in tokens)


def cue(query: str, name: str) -> str:
    match = re.search(rf"^\s*>?\s*{name}:\s*(.+)$", query, re.IGNORECASE | re.MULTILINE)
    return match.group(1).strip() if match else ""


def iso_day(timestamp: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(timestamp[:10])
    except (ValueError, TypeError):
        return None


def hit_from_row(row: sqlite3.Row | dict[str, Any], snippet: str, score: float, why: set[str]) -> dict[str, Any]:
    item = dict(row)
    return {
        "source": item.get("source", ""), "timestamp": item.get("timestamp", ""),
        "title": item.get("title", ""), "author": item.get("author", ""),
        "role": item.get("role", ""), "native_id": item.get("native_id", ""),
        "thread_id": item.get("thread_id", ""), "conversation_id": item.get("conversation_id", ""),
        "locator": item.get("locator", ""), "snippet": snippet,
        "score": round(score, 8), "why": [reason for reason in WHY_ORDER if reason in why],
    }


def database_alias_entities(connection: sqlite3.Connection) -> dict[str, set[int]]:
    aliases: dict[str, set[int]] = defaultdict(set)
    for row in connection.execute("SELECT alias,entity_id FROM aliases"):
        aliases[row["alias"].casefold()].add(row["entity_id"])
    return aliases


def unique_query_entities(connection: sqlite3.Connection, query: str) -> list[int]:
    alias_entities = database_alias_entities(connection)
    folded = " ".join(query.casefold().split())
    exact_matches: list[tuple[int, int]] = []
    for alias, ids in alias_entities.items():
        normalized_alias = " ".join(alias.split())
        if len(ids) == 1 and re.search(rf"(?<!\w){re.escape(normalized_alias)}(?!\w)", folded):
            exact_matches.append((len(normalized_alias), next(iter(ids))))

    prefix_entities: dict[str, set[int]] = defaultdict(set)
    for alias, ids in alias_entities.items():
        words = [word.casefold() for word in WORD.findall(alias)]
        for end in range(2, len(words) + 1):
            prefix_entities[" ".join(words[:end])].update(ids)
    prefix_matches = [
        (len(prefix), next(iter(ids)))
        for prefix, ids in prefix_entities.items()
        if len(ids) == 1 and re.search(rf"(?<!\w){re.escape(prefix)}(?!\w)", folded)
    ]
    matches = exact_matches + prefix_matches
    return list(dict.fromkeys(entity_id for _, entity_id in sorted(matches, reverse=True)))


def item_filters(sources: list[str] | None, since: str, until: str, role: str) -> tuple[str, list[str]]:
    sql = ""
    params = []
    if sources:
        sql += f" AND i.source IN ({','.join('?' for _ in sources)})"
        params.extend(sources)
    for clause, value in (("i.timestamp>=?", since), ("i.timestamp<?", until), ("i.role=?", role)):
        if value:
            sql += f" AND {clause}"
            params.append(value)
    return sql, params


def ranked_fts(
    connection: sqlite3.Connection, tokens: list[str], filters: tuple[str, list[str]], *, column: str = "", limit: int,
) -> list[sqlite3.Row]:
    if not column and len(tokens) > 8:
        placeholders = ",".join("?" for _ in tokens)
        frequencies = dict(connection.execute(
            f"SELECT term,doc FROM item_vocab WHERE term IN ({placeholders})", tokens
        ))
        # Compound terms and some Unicode spellings may match FTS without an exact vocabulary key.
        tokens = [token for token in tokens if token in frequencies or connection.execute(
            "SELECT 1 FROM item_fts WHERE item_fts MATCH ? LIMIT 1", (fts_expression([token]),),
        ).fetchone()]
        selected = set(sorted(tokens, key=lambda token: (frequencies.get(token, 0), -len(token), token))[:8])
        tokens = [token for token in tokens if token in selected]
    if not (expression := fts_expression(tokens, column)):
        return []
    where, params = filters
    # Rank lightweight IDs before retrieving snippets so SQLite need not sort full message bodies.
    sql = f"""WITH ranked AS (
                SELECT i.id,bm25(item_fts,6,1,4,5,4) rank
                FROM item_fts JOIN items i ON i.id=item_fts.rowid WHERE item_fts MATCH ?{where}
                ORDER BY rank,i.id LIMIT ?
             )
             SELECT {SEARCH_FIELDS},{SEARCH_SNIPPET} FROM ranked JOIN items i USING(id)
             ORDER BY ranked.rank,i.id"""
    return connection.execute(sql, [expression, *params, limit]).fetchall()


def needs_historical(query: str, since: str, until: str, as_of: str) -> bool:
    years = [int(year) for year in re.findall(r"\b(19\d{2}|20\d{2})\b", query)]
    dates = [value for value in (since, until, as_of) if value]
    return any(year < 2026 for year in years) or any(value[:4].isdigit() and int(value[:4]) < 2026 for value in dates) or bool(re.search(r"\b(historical|archive|old email|years ago)\b", query, re.IGNORECASE))


def historical_hits(config: SourceConfig, tokens: list[str], since: str, until: str, limit: int) -> list[dict[str, Any]]:
    # The mbox FTS index uses detail=column, which supports terms but not phrase queries.
    clauses = [" AND ".join(f'"{part}"' for part in re.findall(r"[^\W_]+", token)) for token in tokens]
    if not config.mail_index.exists():
        typer.echo("note: older mail (2004-2025) not searched. It is only on Plutonium: run this there.", err=True)
        return []
    if not clauses:
        return []
    sql = """SELECT m.date_utc timestamp,m.subject title,m.sender author,m.message_id native_id,
                    s.path, m.byte_offset,m.byte_length,bm25(search) rank
             FROM search JOIN messages m ON m.id=search.rowid JOIN sources s ON s.id=m.source_id
             WHERE search MATCH ?"""
    params: list[Any] = [" OR ".join(clauses)]
    if since:
        sql += " AND m.date_utc>=?"
        params.append(since)
    if until:
        sql += " AND m.date_utc<?"
        params.append(until)
    sql += " ORDER BY rank,m.id LIMIT ?"
    params.append(limit)
    try:
        with closing(connect(config.mail_index)) as connection:
            rows = connection.execute(sql, params).fetchall()
    except sqlite3.DatabaseError as error:
        typer.echo(f"warning: could not search historical mail index {config.mail_index}: {error}", err=True)
        return []
    hits = []
    for row in rows:
        source_path = Path(row["path"])
        if not source_path.is_absolute():
            source_path = config.mail_index.parent / source_path
        hits.append({
            "source": "historical_mail", "timestamp": row["timestamp"] or "", "title": row["title"] or "",
            "author": row["author"] or "", "role": "", "native_id": row["native_id"] or "",
            "thread_id": "", "conversation_id": "",
            "locator": f'{source_path}#byte={row["byte_offset"]},{row["byte_length"]}',
            "snippet": " — ".join(filter(None, [row["title"], row["author"]])),
            "score": 0.0, "why": ["broad", "historical"],
        })
    return hits


def log_query(path: Path, *, mode: str, query: str, filters: dict[str, Any], hits: list[dict[str, Any]], started: float) -> None:
    entry = {
        "timestamp": dt.datetime.now(dt.UTC).isoformat(), "mode": mode, "query": query,
        "filters": filters, "result_count": len(hits),
        "result_sources": dict(sorted((source, sum(hit["source"] == source for hit in hits)) for source in {hit["source"] for hit in hits})),
        "latency_ms": round((time.perf_counter() - started) * 1000, 3),
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(compact_json(entry) + "\n")
    except OSError as error:
        typer.echo(f"warning: could not write context query log {path}: {error}", err=True)


def search_database(
    database: Path, query: str, *, sources: list[str] | None = None, since: str = "", until: str = "",
    as_of: str = "", limit: int = 20, config: SourceConfig | None = None,
    log_path: Path | None = None, mode: str = "search",
) -> list[dict[str, Any]]:
    started = time.perf_counter()
    if limit < 1:
        raise typer.BadParameter("--limit must be positive")
    config = config or SourceConfig.for_home(Path.home())
    since, until, as_of = parse_date(since), parse_date(until), parse_date(as_of)
    if since and until and since >= until:
        raise typer.BadParameter("--since must be before --until")
    if as_of and (not until or as_of < until):
        until = (dt.date.fromisoformat(as_of) + dt.timedelta(days=1)).isoformat()
    intent = intent_text(query)
    tokens = query_tokens(intent)
    if not tokens:
        return []
    connection = connect(database)
    candidates: dict[int, dict[str, Any]] = {}
    filters = item_filters(sources, since, until, "user" if mode == "style" else "")
    where, params = filters

    def add_ranking(rows: Iterable[sqlite3.Row], reason: str, weight: float) -> None:
        for rank, row in enumerate(rows, 1):
            candidate = candidates.setdefault(row["id"], {
                "row": row, "score": 0.0, "why": set(),
                "snippet": row["summary"] or row["body"] or row["title"],
            })
            candidate["score"] += weight / (40 + rank)
            candidate["why"].add(reason)

    lexical_limit = max(limit * 6, 80)
    add_ranking(
        ranked_fts(connection, tokens, filters, limit=lexical_limit),
        "broad", 1.0,
    )
    subject, sender = cue(query, "Subject"), cue(query, "From")
    if subject:
        add_ranking(
            ranked_fts(connection, query_tokens(intent_text(subject)), filters, column="title", limit=lexical_limit),
            "subject", 1.5,
        )
    if sender:
        add_ranking(
            ranked_fts(connection, query_tokens(intent_text(sender)), filters, column="author", limit=lexical_limit),
            "sender", 1.2,
        )

    query_entities = unique_query_entities(connection, intent)
    for entity_id in query_entities:
        entity_rows = connection.execute(
            f"""SELECT {SEARCH_FIELDS},{SEARCH_SNIPPET},max(ie.role='evidence') about_link
                FROM item_entities ie JOIN items i ON i.id=ie.item_id
                WHERE ie.entity_id=?{where} GROUP BY i.id ORDER BY i.timestamp DESC,i.id LIMIT 100""",
            [entity_id, *params],
        ).fetchall()
        add_ranking(entity_rows, "entity", 1.4)
        for row in entity_rows:
            if row["about_link"]:
                candidate = candidates[row["id"]]
                candidate["score"] += 0.025
                candidate["why"].add("about-link")

    if ACTION_INTENT.search(intent):
        action_rows = connection.execute(
            f"""SELECT {SEARCH_FIELDS},a.action_text FROM actions a JOIN items i ON i.id=a.item_id
                WHERE 1{where} ORDER BY i.timestamp DESC,a.id""", params,
        )
        action_terms = set(tokens).difference(ACTION_STOP)
        action_items: set[int] = set()
        for rank, row in enumerate(action_rows, 1):
            haystack = f'{row["action_text"]} {row["title"]}'.casefold()
            if action_terms and not any(term in haystack for term in action_terms):
                continue
            candidate = candidates.setdefault(row["id"], {"row": row, "score": 0.0, "why": set(), "snippet": row["action_text"]})
            if row["id"] not in action_items:
                candidate["score"] += 1.2 / (40 + rank)
                candidate["snippet"] = row["action_text"]
                action_items.add(row["id"])
            candidate["why"].add("action")

    if RECENT_INTENT.search(intent) or mode == "recent":
        reference = dt.date.fromisoformat(as_of) if as_of else dt.datetime.now(dt.UTC).date()
        for candidate in candidates.values():
            if day := iso_day(candidate["row"]["timestamp"]):
                age = (reference - day).days
                if 0 <= age <= 365:
                    candidate["score"] += 0.04 * (1 - age / 366)
                    candidate["why"].add("recent")

    hits = [hit_from_row(value["row"], value["snippet"], value["score"], value["why"]) for value in candidates.values()]
    explicit_history = sources and "historical_mail" in sources
    if mode != "style" and (explicit_history or (
        (not sources or "mail" in sources) and needs_historical(intent, since, until, as_of)
    )):
        history = historical_hits(config, tokens, since, until, max(limit * 3, 30))
        for rank, hit in enumerate(history, 1):
            hit["score"] = round(1 / (60 + rank), 8)
        hits.extend(history)
    hits.sort(
        key=lambda hit: (
            -hit["score"],
            -(iso_day(hit["timestamp"]) or dt.date.min).toordinal(),
            hit["source"],
            hit["native_id"],
        )
    )
    hits = hits[:limit]
    connection.close()
    log_query(
        log_path or Path(os.environ.get("CONTEXT_QUERY_LOG", config.log_path)), mode=mode, query=query,
        filters={"sources": sources or [], "since": since, "until": until, "as_of": as_of, "limit": limit},
        hits=hits, started=started,
    )
    return hits


def direct_item_hit(row: sqlite3.Row, why: str) -> dict[str, Any]:
    return hit_from_row(row, row["body"][:500] or row["summary"] or row["title"], 1.0, {why})


def thread_results(database: Path, thread_id: str) -> list[dict[str, Any]]:
    if not thread_id.strip():
        raise typer.BadParameter("Thread ID must be non-empty")
    connection = connect(database)
    rows = connection.execute("SELECT * FROM items WHERE thread_id=? ORDER BY timestamp,id", (thread_id,)).fetchall()
    connection.close()
    return [direct_item_hit(row, "broad") for row in rows]


def resolve_entities(connection: sqlite3.Connection, person: str) -> list[sqlite3.Row]:
    query = person.strip()
    exact = connection.execute(
        """SELECT e.entity_id,e.canonical_name,e.profile_path FROM entities e JOIN aliases a USING(entity_id)
           WHERE a.alias=? COLLATE NOCASE GROUP BY e.entity_id ORDER BY e.canonical_name,e.entity_id""",
        (query,),
    ).fetchall()
    if exact:
        return exact
    prefix_ids = safe_prefix_entities(database_alias_entities(connection), query)
    return [
        row for row in connection.execute(
            "SELECT entity_id,canonical_name,profile_path FROM entities ORDER BY canonical_name,entity_id"
        ) if row["entity_id"] in prefix_ids
    ]


def ambiguity_result(person: str, matches: Iterable[sqlite3.Row]) -> list[dict[str, Any]]:
    return [{"ambiguity": person.strip(), "matches": [row["canonical_name"] for row in matches]}]


def entity_results(database: Path, person: str, since: str = "", limit: int = 50) -> list[dict[str, Any]]:
    connection = connect(database)
    matches = resolve_entities(connection, person)
    if len(matches) != 1:
        connection.close()
        return ambiguity_result(person, matches) if matches else []
    entity = matches[0]
    sql = """SELECT DISTINCT i.* FROM item_entities ie JOIN items i ON i.id=ie.item_id
             WHERE ie.entity_id=?"""
    params: list[Any] = [entity["entity_id"]]
    if since:
        sql += " AND i.timestamp>=?"
        params.append(parse_date(since))
    sql += " ORDER BY i.timestamp DESC,i.id LIMIT ?"
    params.append(limit)
    items = [direct_item_hit(row, "entity") for row in connection.execute(sql, params)]
    connection.close()
    return [{"entity_id": entity["entity_id"], "canonical_name": entity["canonical_name"], "profile_path": entity["profile_path"], "items": items}]


def open_loop_results(database: Path, entity: str = "", limit: int = 50) -> list[dict[str, Any]]:
    connection = connect(database)
    entity_id = None
    if entity:
        matches = resolve_entities(connection, entity)
        if len(matches) != 1:
            connection.close()
            return ambiguity_result(entity, matches) if matches else []
        entity_id = matches[0]["entity_id"]
    sql = """SELECT a.*,i.timestamp,i.title,i.locator FROM actions a JOIN items i ON i.id=a.item_id"""
    params: list[Any] = []
    if entity_id is not None:
        sql += " WHERE EXISTS (SELECT 1 FROM item_entities ie WHERE ie.item_id=i.id AND ie.entity_id=?)"
        params.append(entity_id)
    sql += " ORDER BY i.timestamp DESC,a.id LIMIT ?"
    params.append(limit * 5)
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in connection.execute(sql, params):
        grouped[row["fingerprint"]].append({
            "action_text": row["action_text"], "owner": row["owner"], "due_date": row["due_date"],
            "timestamp": row["timestamp"], "title": row["title"], "locator": row["locator"],
        })
    output = []
    for fingerprint, occurrences in grouped.items():
        latest = max(item["timestamp"] for item in occurrences)
        later_evidence = []
        if entity_id is not None:
            later_evidence = [
                direct_item_hit(row, "entity")
                for row in connection.execute(
                    """SELECT DISTINCT i.* FROM item_entities ie JOIN items i ON i.id=ie.item_id
                       WHERE ie.entity_id=? AND i.timestamp>? ORDER BY i.timestamp LIMIT 10""",
                    (entity_id, latest),
                )
            ]
        output.append({
            "fingerprint": fingerprint, "action_text": occurrences[0]["action_text"],
            "occurrences": occurrences, "later_evidence": later_evidence, "completion_evidence": None,
        })
    connection.close()
    return sorted(output, key=lambda item: (-len(item["occurrences"]), item["fingerprint"]))[:limit]


def style_results(database: Path, query: str, *, limit: int = 20, config: SourceConfig | None = None, log_path: Path | None = None) -> list[dict[str, Any]]:
    return search_database(database, query, sources=["chatgpt", "claude", "mail"], limit=limit, config=config, log_path=log_path, mode="style")


def assets_results(database: Path, query: str, *, limit: int = 20, config: SourceConfig | None = None, log_path: Path | None = None) -> list[dict[str, Any]]:
    return search_database(database, query, sources=["asset_registry", "innovation_team", "aibuilders"], limit=limit, config=config, log_path=log_path, mode="assets")


def status_database(database: Path, config: SourceConfig | None = None, *, identities: bool = False) -> dict[str, Any]:
    config = config or SourceConfig.for_home(Path.home())
    connection = connect(database)
    rows = connection.execute("SELECT * FROM source_status ORDER BY source").fetchall()
    sources = {
        row["source"]: {key: row[key] for key in row.keys() if key != "source"}  # noqa: SIM118
        for row in rows
    }
    built_at = max((row["built_at"] for row in rows), default="")
    missing = [source for source, row in sources.items() if row["warning"]]
    now = dt.datetime.now(dt.UTC).date()
    stale = []
    for source, row in sources.items():
        freshness = row["source_mtime"] if source in {"about", "asset_registry"} else row["latest_item_time"]
        if (day := iso_day(freshness)) and (now - day).days > 14:
            stale.append(source)
    result: dict[str, Any] = {
        "database": str(Path(database).expanduser()), "database_bytes": Path(database).expanduser().stat().st_size,
        "built_at": built_at, "sources": sources, "missing_sources": missing, "stale_sources": stale,
    }
    if identities:
        ambiguous = [
            dict(row) for row in connection.execute(
                """SELECT alias,count(DISTINCT entity_id) profile_count FROM aliases
                   GROUP BY alias HAVING profile_count>1 ORDER BY alias"""
            )
        ]
        duplicates = [
            dict(row) for row in connection.execute(
                """SELECT lower(canonical_name) name,count(*) profile_count FROM entities
                   GROUP BY lower(canonical_name) HAVING profile_count>1 ORDER BY name"""
            )
        ]
        result["identities"] = {"ambiguous_aliases": ambiguous, "duplicate_profile_candidates": duplicates}
    connection.close()
    return result


def describe() -> dict[str, Any]:
    common_hit = ["source", "timestamp", "title", "author", "role", "native_id", "thread_id", "conversation_id", "locator", "snippet", "score", "why"]
    return {
        "name": "context.py", "database": str(DEFAULT_DB),
        "principle": "Candidate discovery only; deep-read original locators before claims.",
        "phone_sources": sorted(set(PHONE_SOURCES.values()) | {"phone_music"}),
        "output": {"default": "json", "search_hit_fields": common_hit},
        "commands": {
            "rebuild": {},
            "search": {"query": "string", "source": "repeatable string", "since": "date", "until": "date", "as_of": "date", "limit": "integer"},
            "entity": {"person": "string", "since": "date", "limit": "positive integer"},
            "recent": {"query": "string", "days": "positive integer", "limit": "positive integer"},
            "open-loops": {"entity": "string?", "limit": "positive integer"}, "thread": {"thread_id": "string"},
            "style": {"query": "string", "limit": "positive integer"}, "assets": {"query": "string", "limit": "positive integer"},
            "status": {"identities": "boolean"},
        },
    }


def emit(value: Any) -> None:
    text = json.dumps(value, ensure_ascii=False, indent=2)
    try:
        text.encode(sys.stdout.encoding or "utf-8")
    except UnicodeEncodeError:
        # Windows consoles may use cp1252; ASCII escapes keep JSON lossless.
        text = json.dumps(value, ensure_ascii=True, indent=2)
    typer.echo(text)


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    database: Annotated[Path, typer.Option("--database", "--db", help="Context SQLite database")] = DEFAULT_DB,
    describe_flag: Annotated[bool, typer.Option("--describe", help="Print machine-readable CLI schema")] = False,
) -> None:
    ctx.ensure_object(dict)
    ctx.obj["database"] = database.expanduser()
    if describe_flag:
        emit(describe())
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


@app.command()
def rebuild(ctx: typer.Context) -> None:
    """Rebuild, validate, and atomically replace the entire index."""
    typer.echo(f"Rebuilding context index at {ctx.obj['database']}", err=True)
    emit(rebuild_database(ctx.obj["database"]))


@app.command("search")
def search_command(
    ctx: typer.Context, query: str,
    source: Annotated[list[str] | None, typer.Option("--source")] = None,
    since: str = "", until: str = "",
    as_of: Annotated[str, typer.Option("--as-of")] = "", limit: PositiveLimit = 20,
) -> None:
    """Find cross-source lexical candidates with explained deterministic routing."""
    emit(search_database(ctx.obj["database"], query, sources=source or None, since=since, until=until, as_of=as_of, limit=limit))


@app.command()
def entity(ctx: typer.Context, person: str, since: str = "", limit: PositiveLimit = 50) -> None:
    """Show evidence explicitly connected to one unambiguous About identity."""
    emit(entity_results(ctx.obj["database"], person, since, limit))


@app.command()
def recent(ctx: typer.Context, query: str, days: int = typer.Option(..., min=1), limit: PositiveLimit = 20) -> None:
    """Search within the last N days and apply the deterministic recency signal."""
    now = dt.datetime.now(dt.UTC)
    emit(search_database(ctx.obj["database"], query, since=f"{days}d", as_of=now.date().isoformat(), limit=limit, mode="recent"))


@app.command("open-loops")
def open_loops(ctx: typer.Context, entity: str = "", limit: PositiveLimit = 50) -> None:
    """Group explicit transcript actions without inferring pending or done state."""
    emit(open_loop_results(ctx.obj["database"], entity, limit))


@app.command()
def thread(ctx: typer.Context, thread_id: str) -> None:
    """Reconstruct a Gmail or Google Chat thread using its native thread ID."""
    emit(thread_results(ctx.obj["database"], thread_id))


@app.command()
def style(ctx: typer.Context, query: str, limit: PositiveLimit = 20) -> None:
    """Find user-authored chat turns and sent mail; exclude assistant prose."""
    emit(style_results(ctx.obj["database"], query, limit=limit))


@app.command()
def assets(ctx: typer.Context, query: str, limit: PositiveLimit = 20) -> None:
    """Find entries in existing asset registries."""
    emit(assets_results(ctx.obj["database"], query, limit=limit))


@app.command()
def status(ctx: typer.Context, identities: bool = False) -> None:
    """Report index/source freshness and optional identity ambiguity diagnostics."""
    emit(status_database(ctx.obj["database"], identities=identities))


if __name__ == "__main__":
    app()
