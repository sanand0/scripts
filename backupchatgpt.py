#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["typer>=0.12", "websockets>=15"]
# ///
"""Incrementally back up ChatGPT's rendered history in a private background Edge tab.

Loads ../tools/aiscrapers/*.js on every page; no scraping logic or APIs in Python.
Sidebar discovery is partial: archived/project/older chats may never appear.
Use --conversation URL to add known omissions. See README.md for export reconciliation.
Full scans check both rendered history boundaries, not all branches. Incremental
updates trust the saved prefix before an unchanged message anchor; --rescan checks it.
Interrupted Work activity without a message ID uses a labelled local prompt-based ID.
Full scans retain a hidden saved prefix only when the entire saved suffix is observed.
Chat-local extraction failures and active generation stay pending while the batch
continues, including isolated load timeouts. Two consecutive load failures stop
further requests; authentication, rate limiting, CDP and write errors stop immediately.
DOM timestamps are retained when available; missing timestamps are never invented.
Publishes Title.md in ~/Documents/chatgpt using chatgpt-to-markdown filename rules.
Canonical JSONL/Markdown stay in ~/Documents/data/chatgpt; prior shared files are
archived there before replacement. Later exports may overwrite shared Markdown;
unchanged captures leave those exports alone. Do not run both writers concurrently.

Examples:
  backupchatgpt.py --limit 20 --format jsonl > /tmp/chatgpt-run.jsonl
  backupchatgpt.py --rescan --limit 5 --name research | moor
  backupchatgpt.py --conversation https://chatgpt.com/c/UUID --dry-run
  backupchatgpt.py --describe | jaq .
"""
from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Iterator
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
import datetime as dt
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
from select import select as wait_readable
import subprocess
import sys
import time
import tempfile
from urllib.parse import urlsplit
from urllib.request import urlopen
from uuid import UUID

import typer
import websockets
from websockets.exceptions import WebSocketException

from archive.backupwhatsapp import CDPPage, cdp_http_base
import chatgpt_streams
from chatgpt_streams import ROOT, captured_turns, replay_branch
from conversation_backup_cache import cache_version, cached_file, file_stamp, load_cache
import conversation_renames
from conversation_renames import retitle_markdown
import sanand_observability as obs

app = typer.Typer(add_completion=False, help=__doc__)
SCRAPERS = Path(__file__).resolve().parent.parent / "tools" / "aiscrapers"
RAW_DIR = Path.home() / "Documents/data/anand-chrome-tools/chatgpt-raw"
MARKDOWN_DIR = Path.home() / "Documents/chatgpt"
EXPORT_MAX_AGE_DAYS = 30
CONVERTER = Path(__file__).resolve().parent.parent / "chatgpt-to-markdown/chatgpt-to-markdown.js"
SOURCES = ("chatgptscraper.js", "chatgpt-sidebar-scraper.js")
UUID_PATTERN = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
LOCAL_ACTIVITY_PATTERN = rf"local-activity:({UUID_PATTERN}):(0|[1-9][0-9]*)"
NAVIGATION_INTERVAL = 10
SYNC_CAPTURE_TIMEOUT = 20
SYNC_RETRY_DELAY_MS = {404: 24 * 60 * 60 * 1000, 429: 5 * 60 * 1000}


class IncompleteChat(ValueError):
    """A chat-local extraction failure; preserve it and continue the batch."""


class ChatLoadFailure(IncompleteChat):
    """A transient conversation load error; repeated failures stop requests."""


class ChatLoadTimeout(ChatLoadFailure):
    """Ambiguous missing content after the bounded load wait."""


# Read-only: never invoke generation controls. The agent UI uses aria-label=Stop
# without the historical stop-button test ID. Ignore hidden stale controls.
GENERATION_ACTIVE = """!![...document.querySelectorAll('[data-is-streaming="true"], [data-testid="stop-button"], button[aria-label="Stop"], button[aria-label="Stop streaming"], button[aria-label="Stop generating"]')].some(n => !n.closest('[hidden], [aria-hidden="true"]') && n.getClientRects().length)"""


def encoded(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value) -> str:
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def duration(seconds: float) -> str:
    minutes, seconds = divmod(max(0, round(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"


def size(n: int) -> str:
    return f"{n}B" if n < 1000 else f"{n / 1000:.0f}KB" if n < 1_000_000 else f"{n / 1_000_000:.1f}MB"


def message_stats(rows: list[dict]) -> dict:
    return dict(messages=len(rows), prompts=sum(r["role"] == "user" for r in rows), replies=sum(r["role"] == "assistant" for r in rows))


def unchanged_anchor(messages: list[dict], previous: list[dict]) -> str | None:
    """Only the oldest captured message can anchor the prefix: later matches could hide an edit."""
    if not messages:
        return None
    first = messages[0]
    if first["id"].startswith("local-activity:"):
        return None  # A locally derived position is not an immutable message ID.
    old = next((m for m in previous if m["id"] == first["id"]), None)
    if old and all(first.get(k) == old.get(k) for k in ("id", "role", "content", "parts")):
        return first["id"]
    return None


def merge_tail(previous: list[dict], messages: list[dict], anchor: str) -> list[dict]:
    if unchanged_anchor(messages, previous) != anchor:
        raise IncompleteChat("Incremental anchor changed; prior backup retained")
    index = next(i for i,m in enumerate(previous) if m["id"] == anchor)
    return previous[:index] + messages


def full_scan_prefix(previous: list[dict], messages: list[dict]) -> int:
    """Reuse a hidden prefix only when the entire saved suffix is still visible."""
    anchor = unchanged_anchor(messages, previous)
    if not anchor:
        return 0
    index = next(i for i, row in enumerate(previous) if row['id'] == anchor)
    suffix = [row['id'] for row in previous[index:]]
    return index if [row['id'] for row in messages[:len(suffix)]] == suffix else 0


def result_line(summary: dict) -> str:
    return (f'ID={summary["conversationId"]}\t({summary["position"]}/{summary["total"]})'
            f'\tmessages={summary["messages"]}\tprompts={summary["prompts"]}'
            f'\tcaptured={summary.get("captured_messages", summary["messages"]):03}\treused={summary.get("reused_messages", 0):03}'
            f'\telapsed={duration(summary["duration_ms"] / 1000)}\tmarkdown={size(summary["markdown_bytes"])}'
            f'\tcanonical={"dry-run" if summary.get("dry_run") else "updated" if summary["changed"] else "unchanged"}\tshared={summary["shared_status"]}')


def page_event(page, name: str, data: dict) -> None:
    if trace := getattr(page, "backup_trace", None):
        trace.event(name, {**getattr(page, "backup_context", {}), **data})


def atomic(path: Path, text: str | bytes, *, create_only: bool = False) -> bool:
    data = text.encode() if isinstance(text, str) else text
    if not create_only and path.exists() and path.read_bytes() == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with tmp.open("wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    if create_only:
        try:
            os.link(tmp, path)  # Publish atomically and refuse an intervening file.
        finally:
            tmp.unlink()
    else:
        tmp.replace(path)
    return True


def identity(value: str) -> str:
    if "://" in value:
        url = urlsplit(value)
        if url.scheme != "https" or url.netloc != "chatgpt.com":
            raise ValueError("Conversation URLs must be https://chatgpt.com/.../c/UUID")
        match = re.search(r"/c/([^/?#]+)", url.path)
        value = match[1] if match else ""
    return str(UUID(value))


def filename(title: str, cid: str) -> str:
    title = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", title).strip(" .") or "Untitled"
    title = title.encode()[:170].decode("utf-8", errors="ignore")
    return f"{title} [{cid}].jsonl"


def file_id(path: Path) -> str:
    return identity(path.stem.rsplit(" [", 1)[-1].removesuffix("]"))


SAFE_ENTITY_ID_RE = r"[A-Za-z0-9_~.-]{4,160}"
ENTITY_SOURCE_RE = re.compile(
    r"^https://chatgpt\.com/(?:dots(?:/[A-Za-z0-9_~.-]+)?#topic=([A-Za-z0-9_~.-]+)|scheduled#task=([A-Za-z0-9_~.-]+))$"
)


def markdown_owner(path: Path) -> str | None:
    """Read identity only from export metadata or scraper frontmatter, never message bodies."""
    if path.is_symlink():
        return None
    with path.open("rb") as stream:
        header = stream.read(8192).decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
    if header.startswith("---\n"):
        header = header.split("\n---", 1)[0]
    else:
        header = re.split(r"\n#+ (?:User|Assistant|ChatGPT)\s*\n", header, maxsplit=1)[0]
    match = re.search(r'^(?:- Link: |source: ")(https://chatgpt\.com/[^\s"]+)', header, re.M)
    if not match:
        return None
    if entity := ENTITY_SOURCE_RE.fullmatch(match[1]):
        return f"dot-topic~{entity[1]}" if entity[1] else f"task~{entity[2]}"
    try:
        return identity(match[1])
    except ValueError:
        return None


def markdown_index(directory: Path) -> dict[Path, str | None]:
    return {path: markdown_owner(path) for path in sorted(directory.glob("*.md"))}


def markdown_version(path: Path) -> tuple[float | None, bool]:
    """Read the source version from converter metadata, including older exports."""
    with path.open("rb") as stream:
        header = stream.read(8192).decode("utf-8-sig", errors="replace")
    header = header.replace("\r\n", "\n")
    if header.startswith("---\n"):
        header = header.split("\n---", 1)[0]
        match = re.search(r"^date: (.+)$", header, re.M)
        if match:
            try:
                date = dt.datetime.fromisoformat(match[1].strip('"'))
                if date.tzinfo:
                    return date.timestamp(), 'capture: "stream-replay"' in header.splitlines()
            except ValueError:
                pass
    else:
        # Legacy exports show local time rounded to minutes. Protect the whole minute.
        header = re.split(r"\n#+ (?:User|Assistant|ChatGPT)\s*\r?\n", header, maxsplit=1)[0]
        match = re.search(r"^- Updated: (.+)$", header, re.M)
        if match:
            try:
                return dt.datetime.strptime(match[1], "%b %d, %Y, %I:%M %p").timestamp() + 60, False
            except ValueError:
                pass
    return None, False


def markdown_blocks(version: tuple[float | None, bool], source_time: float, *, native: bool) -> bool:
    updated, replay = version
    if updated is None:
        return True
    if native and replay and abs(updated - source_time) <= .001:
        return False
    return updated >= source_time - .001


def markdown_stem(title: str, cid: str) -> str:
    """Match conversationFilename() in chatgpt-to-markdown's scraper-format.js."""
    base = re.sub(r"[^A-Za-z0-9_]+", " ", title).strip() or cid.replace("-", " ")
    base = base[:230].rstrip()
    return f"_{base}" if re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", base, re.I) else base


def publish_markdown(canonical: Path, cid: str, title: str, directory: Path, index: dict, previous: dict,
                     metrics: dict | None = None, *, source_time: float | None = None,
                     rename_only: bool = False, dry_run: bool = False, revision_root: Path | None = None,
                     native: bool = False, replace_same: bytes | None = None) -> dict:
    """Publish by UUID, preserving the best local transcript for metadata-only renames."""
    matches = [p for p, owner in index.items() if owner == cid]
    base = markdown_stem(title, cid)
    compatible = [p for p in matches if re.fullmatch(re.escape(base) + r"(?: \(\d+\))?", p.stem)]
    if rename_only:
        versions = {p: markdown_version(p)[0] for p in matches}
        if not source_time or not title.strip() or title.strip().casefold() in {"new chat", "untitled"}:
            return dict(changed=False, held=True)
        current = [p for p, t in versions.items() if t is not None and abs(t - source_time) <= .001]
        if len(current) != 1 or any(t is None or t > source_time + .001 for t in versions.values()):
            return dict(changed=False, held=True)
        original = current[0].read_bytes()
        data = retitle_markdown(original, title)
        if data == original and len(compatible) == len(matches):
            return dict(changed=False, held=True)
    else:
        if source_time is not None:
            for path in matches:
                version = markdown_version(path)
                if markdown_blocks(version, source_time, native=native) and not (
                    replace_same is not None and native and version[0] is not None
                    and abs(version[0] - source_time) <= .001 and not version[1]
                    and path.read_bytes() == replace_same
                ):
                    return dict(changed=False, held=True)
        data = canonical.read_bytes()
    fingerprint = hashlib.sha256(data).hexdigest()
    location = str(directory.resolve())
    if previous.get("hash") == fingerprint and previous.get("directory") == location and matches and not rename_only:
        return dict(previous, file=matches[0].name, changed=False, removed=[], bytes=len(data))
    target = compatible[0] if compatible else directory / f"{base}.md"
    count = 0
    while True:
        # Match NTFS case-insensitive semantics even when running on ext4.
        other = next((p for p in index if p.name.casefold() == target.name.casefold()), None)
        if other is None:
            break
        if index[other] == cid:
            if target.exists():
                target = other
            break
        count += 1
        target = directory / f"{base} ({count}).md"
    if len(target.name.encode()) > 255:
        raise ValueError("Title exceeds the converter's filename limit; shorten the chat title")
    if dry_run:
        return dict(changed=True, file=target.name)
    revision_root = revision_root or (directory if source_time is not None else canonical.parent) / ".revisions"
    removed = []
    for path in dict.fromkeys([*matches, target]):
        if not path.exists():
            continue
        if markdown_owner(path) != cid:
            raise ValueError(f"Markdown identity changed during publication: {path}; stop the converter and retry")
        old = path.read_bytes()
        if old != data or path != target:
            revision = revision_root / cid / f"shared-{digest([str(path), hashlib.sha256(old).hexdigest()])}"
            atomic(revision.with_suffix(".md"), old)
            atomic(revision.with_suffix(".json"), encoded(dict(source=str(path), conversationId=cid)) + "\n")
    if metrics:
        details = f'elapsed={duration(metrics["duration_ms"] / 1000)} prompts={metrics["prompts"]} messages={metrics["messages"]} markdown={size(len(data))}'
        print(f"Publishing local Markdown ID={cid} ({details})", file=sys.stderr, flush=True)
    changed = atomic(target, data)
    index[target] = cid
    for path in matches:
        if path != target:
            path.unlink()  # Exact prior bytes were archived above.
            index.pop(path)
            removed.append(path.name)
    return dict(hash=fingerprint, file=target.name, directory=location, changed=changed or bool(removed), removed=removed, bytes=len(data))


def raw_snapshot(path: Path) -> tuple[bytes, dict, dict]:
    """Validate the identity and write pair without waiting for the extension."""
    data = path.read_bytes()
    info = json.loads(path.with_suffix(".backup.json").read_bytes())
    value = json.loads(data)
    if (not isinstance(value, dict) or not isinstance(info, dict) or
        info.get("hash") != hashlib.sha256(data).hexdigest() or
        value.get("is_temporary_chat")):
        raise ValueError("Snapshot identity or sidecar hash mismatch")
    # Older pages carry identity in the request URL only. They can corroborate
    # a cursor chain but cannot supply its head, title or server timestamp.
    if ("conversation_id" not in value and "id" not in value and
        info.get("path") == f"/backend-api/conversations/{path.stem}/messages" and
        info.get("coverage") == "partial" and info.get("updateTime") is None and
        isinstance(info.get("query"), dict) and isinstance(info["query"].get("before"), str) and
        info["query"]["before"] and valid_window(value, older=True)):
        return data, {k: value[k] for k in ("messages", "page_info")}, info
    if value.get("conversation_id", value.get("id")) != path.stem:
        raise ValueError("Snapshot identity or sidecar hash mismatch")
    return data, value, info


def raw_messages(snapshot: dict, *, complete: bool = False) -> list[dict]:
    messages = snapshot.get("messages")
    tip = snapshot.get("current_node")
    if complete and not tip:
        raise ValueError("Snapshot has no active tip")
    if messages is None:
        nodes = snapshot.get("mapping", {})
        messages = []
        node_id = tip
        visited = set()
        while node_id in nodes and node_id not in visited:
            visited.add(node_id)
            node = nodes[node_id]
            if node.get("message") is not None:
                messages.append(node["message"])
            node_id = node.get("parent")
        if complete and node_id is not None:
            raise ValueError("Snapshot has a broken active branch")
        messages.reverse()
    elif complete and (not messages or messages[-1].get("id") != tip or
                       any(snapshot.get("page_info", {}).get(k) is not False
                           for k in ("has_previous_page", "has_next_page"))):
        raise ValueError("Snapshot has an incomplete active branch")
    return messages


def raw_has_reply(snapshot: dict, prompt_ids: set[str]) -> bool:
    seen_prompt = False
    for message in raw_messages(snapshot):
        seen_prompt = seen_prompt or message.get("id") in prompt_ids
        if (seen_prompt and message.get("status") == "finished_successfully" and
            not message.get("metadata", {}).get("is_visually_hidden_from_conversation") and
            message.get("channel") == "final" and message.get("author", {}).get("role") in {"assistant", "tool"}):
            return True
    return False


def unfinished_snapshot(messages: list[dict], tip: str | None) -> str | None:
    # Older sidecars could mark an unfilled final image as a complete branch.
    if any(m.get("author", {}).get("role") == "tool" and m.get("channel") == "final" and
           m.get("content", {}).get("content_type") == "multimodal_text" and m["content"].get("parts") == []
           for m in messages):
        return "img"
    tip_message = next((m for m in messages if m.get("id") == tip), {})
    if tip_message.get("status") == "in_progress":
        return "img" if "image_gen_estimated_duration_ms" in (tip_message.get("metadata") or {}) else "wip"
    return None


def read_observation(path: Path) -> dict | None:
    try:
        obs = json.loads(path.read_bytes())
        if (obs["format"] == 1 and re.fullmatch(UUID_PATTERN, obs["id"]) and
            re.fullmatch(r"[0-9a-f]{64}", obs["hash"]) and type(obs["tabId"]) is int and
            type(obs["startedAt"]) is int and type(obs["finishedAt"]) is int and
            0 < obs["startedAt"] <= obs["finishedAt"] and isinstance(obs["query"], dict) and
            isinstance(obs["path"], str) and isinstance(obs["queryKeys"], list) and
            all(isinstance(key, str) for key in obs["queryKeys"])):
            return obs
    except (ValueError, KeyError, TypeError):
        pass
    return None


def snapshot_observations(raw_dir: Path, previous: dict, current: dict) -> tuple[dict, dict]:
    observations = defaultdict(list)
    stamps = defaultdict(list)
    for path in sorted((raw_dir / "observations").glob("*.json")):
        try:
            obs = cached_file(path, previous, current, read_observation)
        except OSError:
            continue
        if obs is not None:
            observations[obs["id"]].append(obs)
            stamps[obs["id"]].append([path.name, current[path.name][0]])
    return observations, stamps


def cursor_window(path: Path, cid: str, *, older: bool) -> dict | None:
    try:
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != path.stem:
            return None
        value = json.loads(data)
        if value.get("conversation_id", value.get("id", cid if older else None)) == cid and valid_window(value, older=older):
            return value
    except (OSError, ValueError, AttributeError):
        pass
    return None


def valid_window(value: dict, *, older: bool) -> bool:
    try:
        page, messages = value["page_info"], value["messages"]
        return (not value.get("is_temporary_chat") and "mapping" not in value and
            isinstance(messages, list) and messages and
            all(isinstance(m.get("id"), str) and m["id"] and isinstance(m.get("content"), dict) for m in messages) and
            page["start_cursor"] == messages[0]["id"] and page["end_cursor"] == messages[-1]["id"] and
            type(page["has_previous_page"]) is bool and page["has_next_page"] is older)
    except (KeyError, TypeError, AttributeError):
        return False


def same_message(old: dict, new: dict, *, overlap: bool = False) -> bool:
    attachments = ("attachments", "files", "files_v2", "sync_sources")
    fields = ("id", "content", "author", "channel", "recipient", "status", *attachments)
    metadata = (*attachments, "is_visually_hidden_from_conversation")
    if overlap:
        fields += ("create_time",)
        metadata += ("parent_id", "content_references")
    return all(old.get(k) == new.get(k) for k in fields) and all(
        (old.get("metadata") or {}).get(k) == (new.get("metadata") or {}).get(k) for k in metadata
    )


def complete_window(head: dict, messages: list[dict]) -> dict:
    return dict(head, messages=messages, page_info=dict(has_previous_page=False, has_next_page=False))


def transcript_records(messages: list[dict]) -> list[dict]:
    # Across tree and paginated responses, ignore only records that renderSnapshot always skips.
    return [
        m for m in messages
        if not (m.get("metadata") or {}).get("is_visually_hidden_from_conversation") and
        not (m.get("author", {}).get("role") == "tool" and m.get("channel") != "final")
    ]


def hidden_system_only(snapshot: dict) -> bool:
    messages = raw_messages(snapshot, complete=True)
    return bool(messages) and all(
        message.get("author", {}).get("role") == "system" and
        (message.get("metadata") or {}).get("is_visually_hidden_from_conversation") is True
        for message in messages
    )


def same_records(old: list[dict], new: list[dict], *, overlap: bool = False) -> bool:
    return len(old) == len(new) and all(same_message(a, b, overlap=overlap) for a, b in zip(old, new))


def join_window(previous: list[dict], head: dict, messages: list[dict], *, tree: bool) -> list[dict] | None:
    """Fill the missing beginning only when the new window includes the old tip."""
    positions = {m["id"]: i for i, m in enumerate(messages)}
    start = next((i for i, m in enumerate(previous) if m["id"] == messages[0]["id"]), 0)
    end = positions.get(previous[-1]["id"], len(messages))
    if not start or end >= len(messages) - 1 or len(positions) != len(messages):
        return None
    if any(m["id"] in positions for m in previous[:start]):
        return None
    old, new = previous[start:], messages[:end + 1]
    if tree:
        old, new = transcript_records(old), transcript_records(new)
    if not old or not same_records(old, new, overlap=True):
        return None
    combined = previous[:start] + messages
    if not unfinished_snapshot(combined, head["current_node"]):
        return combined
    return None


def recover_cursor_pages(version_dir: Path, cid: str, observations: list[dict], previous: dict,
                         previous_complete: bool, source_time: float, update: float,
                         dependencies: dict) -> tuple[dict | None, str | None, dict]:
    """Reconstruct an active branch from cursor chains or a verified overlap."""
    base_pattern = rf"/backend-api/conversations?/{cid}"
    bases = [obs for obs in observations if re.fullmatch(base_pattern, obs["path"])]
    dated = defaultdict(list)
    for obs in bases:
        stamp = obs.get("updateTime")
        if type(stamp) in (int, float) and math.isfinite(stamp) and stamp > 0 and stamp >= source_time:
            dated[stamp].append(obs)
    latest = max(dated, default=0)
    if not latest or latest + 1 < update:
        return None, None, {}
    newest = max(dated[latest], key=lambda obs: obs["startedAt"])

    def cursor_query(obs, *, older=False):
        # ChatGPT sends this display-metadata flag on heads but omits it on older
        # pages. The extension may record only its name in queryKeys.
        advisory = {"include_model_switcher_metadata"}
        query = {key: val for key, val in obs["query"].items() if key not in advisory}
        allowed = {"num_turns", "include_has_versions", "before"} if older else {"num_turns", "include_has_versions"}
        if set(obs["queryKeys"]) - advisory == query.keys() and query.keys() <= allowed:
            return query

    def standard_query(obs):
        return cursor_query(obs) is not None

    windows_by_hash = {}

    def load_window(obs, *, older):
        fingerprint = obs["hash"]
        key = fingerprint, older
        if key not in windows_by_hash:
            path = version_dir / f"{fingerprint}.json"
            dependencies[path.name] = file_stamp(path)
            windows_by_hash[key] = cursor_window(path, cid, older=older)
        return windows_by_hash[key]

    def valid_head(obs, *, partial=True):
        head = load_window(obs, older=False)
        if (head and head["page_info"]["has_previous_page"] is partial and head.get("update_time") == obs["updateTime"] and
            head.get("current_node") == head["messages"][-1]["id"]):
            return head
        return None

    def same_head(a, b):
        return a and all(a.get(k) == b.get(k) for k in ("messages", "current_node", "page_info", "update_time"))

    def agrees_with_other_heads(head, *, partial):
        return all(
            same_head(valid_head(obs, partial=partial), head)
            for obs in dated[head["update_time"]] if standard_query(obs)
        )

    if newest.get("coverage") in {"tree", "branch"}:
        decision = newest.get("decision")
        # The accepted tree retains alternate branches. Markdown renders only the active branch.
        if (decision == "lower-coverage" and newest["coverage"] == "branch" and previous_complete and
            "mapping" in previous and newest["updateTime"] > source_time and standard_query(newest)):
            head = valid_head(newest, partial=False)
            if (head and agrees_with_other_heads(head, partial=False) and
                len({m["id"] for m in head["messages"]}) == len(head["messages"]) and
                not unfinished_snapshot(head["messages"], head["current_node"])):
                return head, "retained-branch", {}
        held = decision and decision not in {"promote", "unchanged", "reviewed"}
        return None, f"Newer snapshot preserved in version history ({decision})" if held else None, {}
    if not standard_query(newest) or (not isinstance(previous.get("messages"), list) and not previous_complete):
        return None, None, {}

    def visit(anchor, base):
        base_query = cursor_query(anchor)
        # A new base request in this tab may switch versions, even for the same conversation.
        later = sorted((other for other in bases if other is not anchor and other["tabId"] == anchor["tabId"] and
                        other["startedAt"] >= anchor["startedAt"]), key=lambda other: other["startedAt"])

        def visit_end(through):
            # An equivalent base refetch can overlap a base response or a linked older page.
            return next((other["startedAt"] for other in later if not (
                other["startedAt"] < through and other["path"] == anchor["path"] and
                cursor_query(other) == base_query and same_head(valid_head(other), base)
            )), math.inf)

        pages = defaultdict(list)
        for obs in observations:
            if (obs["path"] != f"{anchor['path']}/messages" or obs["tabId"] != anchor["tabId"] or
                anchor["startedAt"] >= obs["startedAt"]):
                continue
            query = cursor_query(obs, older=True)
            if query is not None and isinstance(before := query.pop("before", None), str) and query == base_query:
                pages[before].append(obs)
        windows = [base]
        seen = {m["id"] for m in base["messages"]}
        started, finished = anchor["startedAt"], anchor["finishedAt"]
        while windows[-1]["page_info"]["has_previous_page"]:
            cursor = windows[-1]["page_info"]["start_cursor"]
            boundary = visit_end(finished)
            # The extension reads response clones independently, so captures
            # can finish out of order even when the UI requests them in order.
            options = [p for p in pages[cursor] if started < p["startedAt"] < boundary and
                       p["finishedAt"] < visit_end(p["finishedAt"])]
            gap = dict(kind="older-page", savedPages=len(windows) - 1, beforeMessageId=cursor)
            if not options:
                gap["missingPagesAtLeast"] = 1
                break
            obs, *repeats = sorted(options, key=lambda p: p["startedAt"])
            page = load_window(obs, older=True)
            if (not page or page.get("current_node") not in (None, base["current_node"]) or
                page.get("update_time") not in (None, base["update_time"]) or
                any(not same_head(load_window(repeat, older=True), page) for repeat in repeats)):
                return None, dict(gap, kind="page-conflict")
            ids = {m["id"] for m in page["messages"]}
            if len(ids) != len(page["messages"]) or ids & seen:
                return None, dict(gap, kind="page-conflict")
            seen.update(ids)
            windows.append(page)
            started, finished = obs["startedAt"], max(finished, obs["finishedAt"])
        else:
            gap = {}
        messages = [m for page in reversed(windows) for m in page["messages"]]
        if len(seen) != len(messages) or unfinished_snapshot(messages, base["current_node"]):
            return None, dict(kind="page-conflict", savedPages=len(windows) - 1)
        return messages, gap

    tree = "mapping" in previous

    def assemble(head, before):
        recovered = None
        best_gap = {}
        partials = []
        before_ids = {m["id"] for m in before}
        visible_before = transcript_records(before) if tree else []
        visible_ids = {m["id"] for m in visible_before}
        for anchor in dated[head["update_time"]]:
            if not standard_query(anchor):
                continue
            base = valid_head(anchor)
            # The same window may be served again with different advisory URL metadata.
            if not same_head(base, head):
                continue
            messages, gap = visit(anchor, base)
            if gap:
                if (gap["savedPages"], gap["kind"] == "page-conflict") > (
                    best_gap.get("savedPages", -1), best_gap.get("kind") == "page-conflict"
                ):
                    best_gap = gap
                if messages and gap["savedPages"]:
                    partials.append(messages)
                continue
            shared = [m for m in messages if m["id"] in before_ids]
            if not same_records(before, shared):
                # Compare the transcript too when the tree and list expose different internal records.
                shared = [m for m in transcript_records(messages) if m["id"] in visible_ids] if tree else []
                if not visible_before or not same_records(visible_before, shared, overlap=True):
                    return None, "Complete pages conflict with the accepted snapshot", dict(kind="page-conflict"), []
            if recovered and recovered != messages:
                return None, "Conflicting older pages for the same snapshot", dict(kind="page-conflict"), []
            recovered = messages
        return recovered, None, best_gap, partials

    def extend(head, before, partials):
        if joined := join_window(before, head, head["messages"], tree=tree):
            return joined
        recovered = None
        for messages in partials:
            if not (joined := join_window(before, head, messages, tree=tree)):
                continue
            if recovered:
                old, new = (transcript_records(recovered), transcript_records(joined)) if tree else (recovered, joined)
                if not same_records(old, new, overlap=True):
                    return None
            recovered = joined
        return recovered

    head = valid_head(newest)
    if not head:
        return None, None, {}
    before = raw_messages(previous, complete=previous_complete)
    recovered, reason, gap, partials = assemble(head, before)
    if recovered:
        return complete_window(head, recovered), "cursor-pages", {}
    if reason:
        return None, reason, gap
    if not source_time or source_time >= head["update_time"] or not agrees_with_other_heads(head, partial=True):
        return None, "No complete, consistent cursor chain in the saved pages", gap
    # Reuse an earlier visit only after proving its chain independently.
    if not previous_complete:
        before, _, _, _ = assemble(previous, before)
    if not before:
        return None, "No complete, consistent cursor chain in the saved pages", gap
    if joined := extend(head, before, partials):
        return complete_window(head, joined), "overlap", {}

    # A saved intermediate visit can bridge the gap even after the latest window has moved past the old tip.
    for stamp in sorted(dated):
        if not source_time < stamp < latest:
            continue
        anchor = max(dated[stamp], key=lambda obs: obs["startedAt"])
        if not standard_query(anchor) or not (middle := valid_head(anchor)) or not agrees_with_other_heads(middle, partial=True):
            continue
        recovered, reason, _, saved = assemble(middle, before)
        if reason or not (bridged := recovered or extend(middle, before, saved)):
            continue
        before = bridged
        if joined := extend(head, before, partials):
            return complete_window(head, joined), "overlap", {}
    return None, "No complete, consistent cursor chain in the saved pages", gap


def snapshot_attempts(events_dir: Path) -> dict:
    """Find the latest unsuccessful base fetch for each known conversation."""
    attempts = {}
    for path in events_dir.glob("*/diagnostic.json"):
        try:
            start = json.loads(path.with_name("00000.json").read_bytes())
            match = re.fullmatch(rf"/backend-api/conversations?/({UUID_PATTERN})", start["path"])
            if not match or start["method"] != "GET" or type(start["startedAt"]) is not int:
                continue
            cid, = match.groups()
            if cid in attempts and attempts[cid][0] >= start["startedAt"]:
                continue
            diagnostic = json.loads(path.read_bytes())
            status = diagnostic.get("httpStatus")
            gap = dict(kind="snapshot-incomplete")
            if type(status) is int and status != 200:
                gap = dict(kind="http", httpStatus=status)
                if status == 404:
                    body = "".join(json.loads(p.read_bytes()).get("text", "") for p in sorted(path.parent.glob("[0-9]*.json")))
                    try:
                        if json.loads(body)["detail"]["code"] == "conversation_deleted":
                            gap["kind"] = "deleted"  # ChatGPT's own verdict; inaccessible chats stay pending.
                    except (ValueError, TypeError, KeyError):
                        pass
            elif diagnostic.get("contiguous") is False or diagnostic.get("hasEnd") is False:
                missing = chatgpt_streams.fragment_gap(sorted(p for p in path.parent.glob("*.json") if p.stem.isdecimal()))
                gap.update(missing)
            attempts[cid] = [start["startedAt"], gap]
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    return attempts


BACKUP_ACTIONS = {
    "reopen": "Open or reload the chat to capture its current messages.",
    "scroll": "Scroll up to load older messages, then rerun backup.",
    "429": "The last fetch was rate-limited. Wait, then reopen one chat at a time.",
    "wait": "Let the reply finish, including any images, then reload if needed.",
    "check": "See the warning or use --verbose --format jsonl for details.",
}


def backup_action(status: str, pending: str, gap: dict) -> str | None:
    if status in {"error", "unknown-markdown-version", "replay-held"}:
        return "check"
    if status not in {"missing", "stale-capture", "deferred"}:
        return None
    if gap.get("httpStatus") == 429 or gap.get("lastFailedFetch", {}).get("httpStatus") == 429:
        return "429"
    kind = gap.get("kind")
    if kind in {"older-page", "page-conflict"}:
        return "scroll"
    if status == "deferred" and pending in {"img", "wip"}:
        return "wait"
    if kind in {"snapshot-incomplete", "stream-incomplete", "stream-unlinked", "stream-unverified"} or gap.get("capturedTurns"):
        return "reopen"
    return None


def sync_http_status(message: dict) -> int | None:
    gap = message.get("gap", {})
    return gap.get("httpStatus", gap.get("lastFailedFetch", {}).get("httpStatus"))


def sync_candidate(message: dict) -> bool:
    return (message["status"] in {"missing", "stale-capture", "deferred"} and
            message.get("action") != "wait" and
            sync_http_status(message) not in {401, 403, 410})


def report_backup_gaps(results: dict, attempted: set, sync_command: str, now_ms: int, attempts: dict) -> None:
    count = defaultdict(int)
    for cid, message in results.items():
        if message["status"] not in {"missing", "stale-capture", "deferred"} or message.get("action") == "wait":
            continue
        status = sync_http_status(message)
        delay = SYNC_RETRY_DELAY_MS.get(status, 0)
        if delay and cid in attempts and now_ms - attempts[cid][0] < delay:
            if status == 429:
                count["limited"] += 1
            continue  # A recent 404 already has a scheduled retry window.
        if status in {401, 403, 410}:
            count["access"] += 1
        elif cid in attempted:
            count["capture"] += 1
        else:
            count["sync"] += 1
    if count["sync"]:
        backup_notice(f"{count['sync']} chats need a newer or fuller capture. Start signed-in Edge on "
                      f"localhost:9222 and run `{sync_command}`.")
    if count["capture"]:
        backup_notice(f"{count['capture']} chats stayed incomplete after sync. Check Anand Chrome Tools "
                      "Settings → ChatGPT backups for folder access and pending fragments. Open the flagged chat, "
                      "scroll up if it needs older pages, then run `chatcli backup`.")
    if count["access"]:
        backup_notice(f"{count['access']} chats were unavailable. Open the flagged chats in the correct ChatGPT "
                      f"account or workspace, then run `{sync_command}`. Use a data export if access cannot be restored.")
    if count["limited"]:
        backup_notice(f"{count['limited']} chats hit ChatGPT's rate limit. Wait at least five minutes, "
                      f"then run `{sync_command}`.")


@contextmanager
def snapshot_renderer(directory: Path):
    """Start one converter on demand and give each render the same timeout as before."""
    source, target = directory / "input.json", directory / "render.md"
    process = None

    def stop():
        nonlocal process
        if process is not None:
            process.kill()
            process.communicate()
            process = None

    def render(data: bytes, replay: bool, *, previous: str | None = None, export: bool = False) -> Path:
        nonlocal process
        source.write_bytes(data)
        if process is None:
            process = subprocess.Popen(
                ["node", "--input-type=module", "-e", r"""
import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
for await (const mode of readline.createInterface({input: process.stdin})) {
  try {
    const {renderSnapshot, processConversation} = await import(process.argv[1]);
    const input = JSON.parse(fs.readFileSync('input.json', 'utf8'));
    if (mode === 'export') {
      const {conversation, assets} = input;
      renderSnapshot(conversation); // Require a complete, visible active branch.
      const temp = fs.mkdtempSync('export-');
      try {
        await processConversation(conversation, temp, assets);
        fs.renameSync(path.join(temp, fs.readdirSync(temp)[0]), 'render.md');
      } finally {
        fs.rmSync(temp, {recursive: true, force: true});
      }
      process.stdout.write('1');
      continue;
    }
    let markdown = renderSnapshot(input, {
      rich: mode !== 'legacy', wrappers: mode !== 'plain', voice: mode === 'native' || mode === 'replay',
    });
    if (mode === 'replay') markdown = markdown.replace('\n---\n', '\ncapture: "stream-replay"\n---\n');
    fs.writeFileSync('render.md', markdown);
    process.stdout.write('1');
  } catch (error) {
    fs.writeFileSync('render.md', String(error).split('\n', 1)[0]);
    process.stdout.write('0');
  }
}
""", CONVERTER.as_uri()], cwd=directory, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, bufsize=0,
            )
        try:
            mode = "export" if export else previous or ("replay" if replay else "native")
            process.stdin.write(f"{mode}\n".encode())
            if not wait_readable([process.stdout], [], [], 30)[0]:
                raise subprocess.TimeoutExpired("ChatGPT Markdown renderer", 30)
            result = process.stdout.read(1)
            if result == b"0":
                raise ValueError(f"Markdown rendering failed: {target.read_text()}")
            if result != b"1":
                raise OSError("Markdown renderer exited without a result")
        except (OSError, subprocess.TimeoutExpired):
            stop()
            raise
        return target

    try:
        yield render
    finally:
        stop()


def verified_entity_snapshot(path: Path) -> tuple[dict, dict]:
    data = path.read_bytes()
    info = json.loads(path.with_suffix(".backup.json").read_bytes())
    value = json.loads(data)
    when = info.get("updateTime") if isinstance(info, dict) else None
    if (not isinstance(value, dict) or not isinstance(info, dict)
            or info.get("hash") != hashlib.sha256(data).hexdigest()
            or info.get("coverage") not in {"branch", "tree", "partial"}
            or (when is not None and (type(when) not in (int, float) or not math.isfinite(when) or when < 0))):
        raise ValueError(f"Invalid entity snapshot or sidecar hash mismatch: {path.name}")
    return value, info


def complete_entity_capture(path: Path) -> bool:
    try:
        _, info = verified_entity_snapshot(path)
    except (OSError, ValueError):
        return False
    return info["coverage"] != "partial"


def entity_frontmatter_meta(path: Path) -> tuple[str | None, str | None]:
    with path.open("rb") as stream:
        header = stream.read(8192).decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
    if not header.startswith("---\n"):
        return None, None
    front = header.split("\n---", 1)[0]
    sha = re.search(r'^capture_sha256: "([0-9a-f]{64})"$', front, re.M)
    cov = re.search(r'^coverage: "([a-z]+)"$', front, re.M)
    return sha[1] if sha else None, cov[1] if cov else None


def parse_unix_seconds(raw_val) -> float:
    if type(raw_val) in (int, float) and math.isfinite(raw_val) and raw_val > 0:
        return raw_val / 1000 if raw_val > 1e12 else float(raw_val)
    if isinstance(raw_val, str) and raw_val.strip():
        try:
            d = dt.datetime.fromisoformat(raw_val.strip().replace("Z", "+00:00"))
            return d.timestamp() if d.tzinfo else 0.0
        except ValueError:
            return 0.0
    return 0.0


def format_iso_seconds(seconds: float) -> str:
    return dt.datetime.fromtimestamp(seconds, dt.UTC).isoformat().replace("+00:00", "Z")


def render_chatgpt_entity_markdown(title: str, source_url: str, when: float, combined_hash: str,
                                   coverage: str, account_id: str | None, body: str) -> bytes:
    lines = [
        "---",
        f"title: {json.dumps(title, ensure_ascii=False)}",
        f"date: {format_iso_seconds(when)}",
        f'source: "{source_url}"',
        f'capture_sha256: "{combined_hash}"',
    ]
    if coverage == "partial":
        lines.append('coverage: "partial"')
    if isinstance(account_id, str) and account_id.strip() and "\n" not in account_id:
        lines.append(f"account: {json.dumps(account_id.strip(), ensure_ascii=False)}")
    lines.extend(["---", "", body.rstrip() + "\n"])
    return "\n".join(lines).encode()


def render_dot_topic_body(topic: dict, dot_name: str, items_val: dict | None,
                          msgs_val: dict | None, room_msgs: list[dict]) -> tuple[str, str]:
    raw_title = str(topic.get("title") or topic.get("id") or "Untitled Topic").strip()
    title = f"Dot — {raw_title}"
    meta = []
    if dot_name:
        meta.append(f"- **Dot:** {dot_name}")
    if topic.get("status"):
        meta.append(f"- **Status:** {topic['status']}")
    cadence = topic.get("scheduled_cadence_label") or topic.get("scheduled_cadence_detail_label") or topic.get("timing_mode")
    if cadence:
        meta.append(f"- **Cadence:** {cadence}")
    if topic.get("scheduled_next_run_at"):
        meta.append(f"- **Next run:** {topic['scheduled_next_run_at']}")
    if topic.get("automation_id"):
        meta.append(f"- **Automation ID:** `{topic['automation_id']}`")
    if topic.get("created_at"):
        meta.append(f"- **Created:** {topic['created_at']}")
    if topic.get("last_activity_at"):
        meta.append(f"- **Last activity:** {topic['last_activity_at']}")
    sections = ["## Overview\n\n" + "\n".join(meta)]
    desc = topic.get("description")
    if isinstance(desc, str) and desc.strip():
        sections.append(desc.strip())

    if isinstance(items_val, dict):
        summary_lines = []
        start_obj = items_val.get("start")
        if isinstance(start_obj, dict) and start_obj.get("label"):
            s_when = start_obj.get("created_at")
            summary_lines.append(f"- {f'{s_when}: ' if s_when else ''}**{str(start_obj['label']).strip()}**")
        rows = items_val.get("data") or items_val.get("items") or []
        if isinstance(rows, list) and rows:
            ordered = sorted(
                [r for r in rows if isinstance(r, dict)],
                key=lambda r: (parse_unix_seconds(r.get("completed_at") or r.get("updated_at") or r.get("created_at")), str(r.get("id") or "")),
            )
            for row in ordered:
                stamp_str = row.get("completed_at") or row.get("updated_at") or row.get("created_at")
                item_title = str(row.get("title") or row.get("kind") or row.get("type") or "").strip()
                text = row.get("summary") or row.get("description") or row.get("text")
                if not text and isinstance(row.get("content"), dict):
                    text = row["content"].get("text")
                body_str = str(text).strip() if isinstance(text, str) and text.strip() else ""
                prefix = f"- {stamp_str}: " if stamp_str else "- "
                if item_title and body_str:
                    sep = " " if item_title.endswith((".", "!", "?")) else ". "
                    summary_lines.append(f"{prefix}**{item_title}**{sep}{body_str}")
                elif item_title:
                    summary_lines.append(f"{prefix}**{item_title}**")
                elif body_str:
                    summary_lines.append(f"{prefix}{body_str}")
                else:
                    summary_lines.append(f"{prefix}`{json.dumps(row, ensure_ascii=False)}`")
                for att in row.get("attachments") or []:
                    if isinstance(att, dict) and (att.get("name") or att.get("title") or att.get("url")):
                        a_name = str(att.get("name") or att.get("title") or att.get("url")).strip()
                        a_url = att.get("url")
                        summary_lines.append(f"  - [{a_name}]({a_url})" if isinstance(a_url, str) and a_url.startswith("http") else f"  - {a_name}")
        if summary_lines:
            sections.append("## Summary\n\n" + "\n".join(summary_lines))

    msg_rows = []
    if isinstance(msgs_val, dict):
        raw_m = msgs_val.get("messages") or msgs_val.get("items") or msgs_val.get("data") or []
        if isinstance(raw_m, list):
            msg_rows.extend([m for m in raw_m if isinstance(m, dict)])
    seen_mids = {m.get("id") for m in msg_rows if m.get("id")}
    for rm in room_msgs:
        if rm.get("id") not in seen_mids:
            msg_rows.append(rm)
    if msg_rows:
        msg_rows.sort(key=lambda m: (parse_unix_seconds(m.get("at") or m.get("created_at") or m.get("create_time")), str(m.get("id") or "")))
        turns = []
        assistant_label = dot_name if dot_name and dot_name != "Dot" else "ChatGPT"
        for m in msg_rows:
            speaker = str(m.get("speaker") or "").lower()
            role = str((m.get("author") or {}).get("role") or m.get("role") or "").lower()
            label = "User" if (speaker in {"owner", "user", "human"} or role == "user") else assistant_label
            parts = (m.get("content") or {}).get("parts") if isinstance(m.get("content"), dict) else None
            txt = "\n\n".join(str(p) for p in parts if isinstance(p, str)) if isinstance(parts, list) else (m.get("text") or (m.get("content") or {}).get("text") or "")
            att_lines = []
            for att in m.get("attachments") or ((m.get("metadata") or {}).get("attachments") if isinstance(m.get("metadata"), dict) else None) or []:
                if isinstance(att, dict) and (att.get("name") or att.get("title")):
                    att_lines.append(f"- Attachment: {att.get('name') or att.get('title')}")
            full_txt = "\n\n".join(filter(None, [txt.strip() if isinstance(txt, str) else "", "\n".join(att_lines)]))
            if full_txt:
                raw_when = m.get("created_at")
                if not raw_when:
                    sec = parse_unix_seconds(m.get("at") or m.get("create_time"))
                    raw_when = format_iso_seconds(sec) if sec else ""
                turns.append(f"### {label}\n\n" + (f"_{raw_when}_\n\n" if raw_when else "") + full_txt)
        if turns:
            sections.append("## Messages\n\n" + "\n\n".join(turns))
    elif isinstance(items_val, dict) and items_val.get("has_visible_messages"):
        sections.append("_Topic messages have not been captured yet; run `chatcli backup --sync` or click a progress step in the Dot drawer._")
    elif not isinstance(items_val, dict):
        sections.append("_Topic summary and messages have not been captured yet; run `chatcli backup --sync` or open this task in the Dot drawer._")
    return title, "\n\n".join(sections)


def render_chatgpt_task_body(raw_val: dict, coverage: str) -> tuple[str, str]:
    task = raw_val.get("automation") if isinstance(raw_val.get("automation"), dict) else raw_val
    raw_title = str(task.get("title") or task.get("display_title") or task.get("name") or task.get("id") or "Untitled Task").strip()
    title = f"Task — {raw_title}"
    meta = []
    if isinstance(task.get("is_enabled"), bool):
        status = "enabled" if task["is_enabled"] else (str(task.get("status")) if task.get("status") else "paused")
    else:
        status = str(task.get("status") or "unknown")
    meta.append(f"- **Status:** {status}")
    owner = task.get("owner") if isinstance(task.get("owner"), dict) else {}
    if owner.get("display_name"):
        meta.append(f"- **Owner:** {owner['display_name']}")
    if task.get("executor"):
        meta.append(f"- **Executor:** {task['executor']}")
    if task.get("default_timezone"):
        meta.append(f"- **Timezone:** {task['default_timezone']}")
    comp = task.get("schedule_components") if isinstance(task.get("schedule_components"), dict) else None
    sched = task.get("schedule")
    if task.get("display_schedule"):
        meta.append(f"- **Schedule:** {task['display_schedule']}")
    elif comp and comp.get("frequency"):
        by_day = f" ({comp['by_day']})" if comp.get("by_day") else ""
        hr = comp.get("by_hour")
        mn = comp.get("by_minute") or 0
        at_hm = f" at {hr:02d}:{mn:02d}" if isinstance(hr, int) else ""
        meta.append(f"- **Schedule:** {comp['frequency']}{by_day}{at_hm}")
    elif isinstance(sched, dict) and sched.get("frequency"):
        meta.append(f"- **Schedule:** {sched['frequency']}")
    if task.get("last_run_time"):
        meta.append(f"- **Last run:** {task['last_run_time']}")
    next_runs = task.get("next_run_times")
    next_run = (next_runs[0] if isinstance(next_runs, list) and next_runs else None) or task.get("target_time_utc") or (sched.get("next_run_at") if isinstance(sched, dict) else None)
    if next_run:
        meta.append(f"- **Next run:** {next_run}")
    conv_id = task.get("conversation_id")
    if isinstance(conv_id, str) and re.fullmatch(UUID_PATTERN, conv_id):
        meta.append(f"- **Conversation:** https://chatgpt.com/c/{conv_id}")
    sections = ["## Overview\n\n" + "\n".join(meta)]
    if isinstance(sched, str) and sched.strip():
        sections.append(f"## Schedule Rule\n\n```\n{sched.strip()}\n```")
    prompt = task.get("prompt")
    if isinstance(prompt, str) and prompt.strip():
        sections.append("## Prompt\n\n" + prompt.strip())
    elif coverage == "partial":
        sections.append("_Summary capture only; open Scheduled Tasks in ChatGPT to capture the full task prompt._")
    return title, "\n\n".join(sections)


def collect_chatgpt_entities(raw_dir: Path) -> list[dict]:
    specs = []
    dots_dir = raw_dir / "dots"
    dots_cat = {}
    if (dots_dir / "catalog.json").is_file():
        try:
            dots_cat = json.loads((dots_dir / "catalog.json").read_text())
        except (OSError, ValueError):
            dots_cat = {}

    room_topic_msgs: dict[str, list[dict]] = defaultdict(list)
    room_stamps: dict[str, tuple] = {}
    for dot_entry in (dots_cat.values() if isinstance(dots_cat, dict) else []):
        room_id = dot_entry.get("roomId") if isinstance(dot_entry, dict) else None
        room_path = raw_dir / f"{room_id}.json" if isinstance(room_id, str) and re.fullmatch(UUID_PATTERN, room_id) else None
        if room_path and room_path.is_file():
            try:
                room_val = json.loads(room_path.read_text())
                for m in room_val.get("messages") or []:
                    tid = (m.get("metadata") or {}).get("activity_topic_id") if isinstance(m, dict) else None
                    if isinstance(tid, str) and tid:
                        room_topic_msgs[tid].append(m)
                        room_stamps[tid] = (room_path.name, file_stamp(room_path))
            except (OSError, ValueError):
                pass

    topics_dir = dots_dir / "topics"
    if topics_dir.is_dir():
        topics_cat = {}
        if (topics_dir / "catalog.json").is_file():
            try:
                topics_cat = json.loads((topics_dir / "catalog.json").read_text())
            except (OSError, ValueError):
                topics_cat = {}
        for path in sorted(topics_dir.glob("*.json")):
            name = path.name
            if name == "catalog.json" or name.endswith((".backup.json", "-header.json", "-items.json", "-messages.json")):
                continue
            topic_id = path.stem
            if not re.fullmatch(SAFE_ENTITY_ID_RE, topic_id):
                continue
            cat_entry = topics_cat.get(topic_id) if isinstance(topics_cat.get(topic_id), dict) else {}
            dot_id = str(cat_entry.get("dotId") or "")
            if not dot_id and path.with_suffix(".backup.json").is_file():
                try:
                    info_peek = json.loads(path.with_suffix(".backup.json").read_text())
                    m_dot = re.match(r"^/backend-api/tbo/([^/]+)/activity/topics", str(info_peek.get("path") or ""))
                    if m_dot:
                        dot_id = m_dot[1]
                except (OSError, ValueError):
                    pass
            dot_name = str((dots_cat.get(dot_id) or {}).get("title") or "Dot") if isinstance(dots_cat, dict) and dot_id else "Dot"
            items_p = topics_dir / f"{topic_id}-items.json"
            msgs_p = topics_dir / f"{topic_id}-messages.json"
            extras = [ep for ep in (items_p, msgs_p) if ep.is_file()]
            stamps = [[path.name, file_stamp(path), file_stamp(path.with_suffix(".backup.json"))],
                      *[[ep.name, file_stamp(ep), file_stamp(ep.with_suffix(".backup.json"))] for ep in extras]]
            if topic_id in room_stamps:
                stamps.append(list(room_stamps[topic_id]))
            source_url = f"https://chatgpt.com/dots/{dot_id}#topic={topic_id}" if dot_id else f"https://chatgpt.com/dots#topic={topic_id}"
            specs.append(dict(
                kind="dot-topic", owner=f"dot-topic~{topic_id}", public_id=topic_id, dot_id=dot_id,
                source_url=source_url, primary=path, items_path=items_p if items_p.is_file() else None,
                msgs_path=msgs_p if msgs_p.is_file() else None, dot_name=dot_name,
                room_msgs=room_topic_msgs.get(topic_id, []), stamps=stamps,
            ))

    tasks_dir = raw_dir / "tasks"
    if tasks_dir.is_dir():
        for path in sorted(tasks_dir.glob("*.json")):
            if path.name == "catalog.json" or path.name.endswith(".backup.json"):
                continue
            task_id = path.stem
            if not re.fullmatch(SAFE_ENTITY_ID_RE, task_id):
                continue
            specs.append(dict(
                kind="chatgpt-task", owner=f"task~{task_id}", public_id=task_id,
                source_url=f"https://chatgpt.com/scheduled#task={task_id}", primary=path,
                stamps=[[path.name, file_stamp(path), file_stamp(path.with_suffix(".backup.json"))]],
            ))
    return specs


def preserves_transcript(path: Path, rendered: bytes) -> bool:
    """A stream replay may extend existing Markdown only if the visible prefix agrees."""
    original = path.read_bytes().replace(b"\r\n", b"\n")
    prefix = original.partition(b"\n---\n")[2].strip()
    body = rendered.partition(b"\n---\n")[2].strip()
    return bool(original.startswith(b"---\n") and prefix and (body == prefix or body.startswith(prefix + b"\n\n# ")))


def raw_backup(raw_dir: Path, markdown_dir: Path, dry_run: bool, output_format: str, *,
               verbose: bool = False, cache_path: Path | None = None,
               sync: bool = False, limit: int = 10, reconvert: bool = False) -> int:
    if not raw_dir.is_dir():
        raise ValueError(f"Raw capture directory {raw_dir} is missing. Connect the data folder in Anand Chrome "
                         "Tools Settings, enable ChatGPT backups, and open a chat in Edge.")
    if raw_dir.resolve() == markdown_dir.resolve():
        raise ValueError("Raw and Markdown directories must be separate")
    if not CONVERTER.is_file():
        raise ValueError(f"Markdown converter is missing: {CONVERTER}")
    catalog_path = raw_dir / "catalog.json"
    catalog = json.loads(catalog_path.read_text()) if catalog_path.is_file() else {}
    if not isinstance(catalog, dict):
        raise ValueError("Invalid ChatGPT capture catalog")
    catalog_times = {}
    catalog_titles = {}
    for cid, entry in catalog.items():
        update = entry.get("updateTime") if isinstance(entry, dict) else entry
        if not re.fullmatch(UUID_PATTERN, cid) or type(update) not in (int, float) or not math.isfinite(update) or update <= 0:
            raise ValueError("Invalid ChatGPT capture catalog")
        catalog_times[cid] = update
        title = entry.get("title") if isinstance(entry, dict) else None
        if isinstance(title, str) and title.strip():
            catalog_titles[cid] = title
    version = cache_version(Path(__file__), Path(chatgpt_streams.__file__), Path(conversation_renames.__file__),
                            CONVERTER, CONVERTER.with_name("scraper-format.js"), CONVERTER.with_name("rich-to-markdown.js"),
                            CONVERTER.with_name("package-lock.json")) + [reconvert]
    previous = load_cache(cache_path, version)
    current = dict(version=version, markdown={}, streams={}, observations={}, renames={}, chats={}, entities={})
    index = {
        path: cached_file(path, previous.get("markdown", {}), current["markdown"], markdown_owner)
        for path in sorted(markdown_dir.glob("*.md"))
    }
    owned = defaultdict(list)
    for path, owner in index.items():
        owned[owner].append(path)
    paths = {p.stem: p for p in raw_dir.glob("*.json") if re.fullmatch(UUID_PATTERN, p.stem)}
    turns = captured_turns(raw_dir / "events", previous.get("streams", {}), current["streams"])
    renames = {cid: rename for (_, cid), rename in conversation_renames.captured_renames(
        raw_dir / "events", "chatgpt", previous.get("renames", {}), current["renames"]
    ).items()}
    observation_dir = raw_dir / "observations"
    observation_stamp = file_stamp(observation_dir) if sync else None
    observations, observation_stamps = snapshot_observations(
        raw_dir, previous.get("observations", {}), current["observations"]
    )
    attempts = snapshot_attempts(raw_dir / "events")
    actions = set()
    results = {}
    planned = set()
    label_width = len("would-update" if dry_run else "missing")
    failures = 0
    with tempfile.TemporaryDirectory(prefix="chatgpt-render-") as tmp, snapshot_renderer(Path(tmp)) as render_snapshot:
        def scan(cid, *, refreshed=False):
            nonlocal failures
            path = paths.get(cid)
            matches = owned[cid]
            message = dict(conversationId=cid)
            catalog_title = catalog_titles.get(cid)
            rename = renames.get(cid)
            title = catalog_title or (matches[0].stem if matches else "—")
            pending_label = "part"
            update = latest_update = catalog_times.get(cid, 0)
            known_turns = turns.get(cid, [])
            seen_snapshots = observations.get(cid, [])
            attempt = attempts.get(cid)
            if attempt and any(obs["startedAt"] >= attempt[0] and not obs["path"].endswith("/messages")
                               for obs in seen_snapshots):
                attempt = None
            versions_dir = raw_dir / "versions" / cid
            key = [update, catalog_title, rename, None if path is None else
                   [file_stamp(path), file_stamp(path.with_suffix(".backup.json"))],
                   [[p.name, current["markdown"][p.name][0]] for p in matches],
                   [list(turn.signature) for turn in known_turns], attempt]
            saved_key, saved_pages, saved_result = previous.get("chats", {}).get(cid, (None, None, None))
            if attempt and attempt[1]["kind"] == "deleted" and (
                path is None or attempt[0] > json.loads(path.with_suffix(".backup.json").read_bytes()).get("startedAt", 0)
            ):
                replay, status = False, "deleted"
                message["status"] = status
            elif key == saved_key and (saved_pages is None or (
                saved_pages[0] == observation_stamps.get(cid, []) and
                all(file_stamp(versions_dir / name) == stamp for name, stamp in saved_pages[1].items())
            )):
                current["chats"][cid] = [key, saved_pages, saved_result]
                if saved_result is None:
                    return dict(status="up-to-date"), latest_update, title
                message, replay, latest_update, title, pending_label = saved_result
                status = message["status"]
            else:
                replay = False
                page_dependencies = None
                gap = {}
                try:
                    versions = [markdown_version(p) for p in matches]
                    ready = False
                    if path is None:
                        status = "missing"
                        value, messages, source_time, tip = {}, [], 0, ROOT
                    else:
                        data, value, info = raw_snapshot(path)
                        messages = raw_messages(value)
                        tip = value.get("current_node")
                        source_time = value.get("update_time") if "id" in value or "conversation_id" in value else 0
                        if type(source_time) in (int, float) and math.isfinite(source_time):
                            latest_update = max(latest_update, source_time)
                        snapshot_title = value.get("title")
                        if isinstance(snapshot_title, str) and snapshot_title.strip() and (not catalog_title or latest_update > update):
                            title = snapshot_title
                        unfinished = unfinished_snapshot(messages, tip)
                        if info.get("coverage") == "partial" or unfinished == "img":
                            status = "deferred"
                            pending_label = unfinished or "part"
                        elif info.get("coverage") not in {"tree", "branch"} or type(source_time) not in (int, float) or not math.isfinite(source_time) or source_time <= 0 or source_time != info.get("updateTime"):
                            raise ValueError("Snapshot has no verified coverage or server update time")
                        else:
                            status = "stale-capture" if source_time + 1 < update else ""
                            ready = not status
                        if (not unfinished and status in {"deferred", "stale-capture"} and
                            type(source_time) in (int, float) and math.isfinite(source_time)):
                            page_dependencies = [observation_stamps.get(cid, []), {}]
                            assembled, detail, gap = recover_cursor_pages(
                                versions_dir, cid, seen_snapshots, value, info.get("coverage") in {"branch", "tree"},
                                source_time, update, page_dependencies[1]
                            )
                            if assembled:
                                value = assembled
                                data = None
                                source_time, tip = value["update_time"], value["current_node"]
                                latest_update = max(latest_update, source_time)
                                title = value.get("title") or title
                                message["sourceType"] = detail
                                status, ready = "", True
                            elif detail:
                                message["reason"] = detail
                                if status == "deferred" and value.get("page_info", {}).get("has_previous_page") is True:
                                    pending_label = "pages"
                    if known_turns and status != "deferred":
                        if path is not None:
                            messages = raw_messages(value, complete=True)
                        stream_gap = {}
                        recovered = replay_branch(known_turns, messages, tip, source_time, update, stream_gap)
                        if recovered:
                            messages, stream_title, source_time = recovered
                            title = catalog_title or stream_title or (title if title != "—" else cid)
                            value = dict(conversation_id=cid, title=title, update_time=source_time, messages=messages,
                                         current_node=messages[-1]["id"], page_info=dict(has_previous_page=False, has_next_page=False))
                            data = None
                            latest_update = max(latest_update, source_time)
                            message.pop("reason", None)
                            message["sourceType"] = "stream-replay"
                            ready = replay = True
                        elif not gap:
                            gap = stream_gap
                    native_title = value.get("title")
                    title_time = source_time if (
                        isinstance(native_title, str) and native_title.strip() and type(source_time) in (int, float)
                    ) else 0
                    metadata_title = catalog_title if catalog_title and update >= title_time else None
                    metadata_time = update if metadata_title else 0
                    if rename and rename["finishedAt"] / 1000 >= max(title_time or 0, update if catalog_title else 0):
                        metadata_title, metadata_time = rename["title"], rename["finishedAt"] / 1000
                    written = max((t for t, _ in versions), default=None) if all(t is not None for t, _ in versions) else None
                    blocks = ready and any(markdown_blocks(v, source_time, native=not replay) for v in versions)
                    if metadata_title:
                        title = metadata_title
                        if ready and title != native_title:
                            value, data = dict(value, title=title), None
                        if written is not None and metadata_time >= written and (not ready or (replay and blocks)):
                            result = publish_markdown(matches[0], cid, title, markdown_dir, index, {}, source_time=written,
                                                      rename_only=True, dry_run=dry_run)
                            if result["changed"]:
                                message["file"] = result["file"]
                                message["renameStatus"] = "would-rename" if dry_run else "renamed"
                    if (status == "missing" and not replay and (update or rename) and
                        any(t is not None and t >= update - .001 for t, _ in versions)):
                        if message.get("renameStatus"):
                            status, ready = message.pop("renameStatus"), False
                        else:
                            current["chats"][cid] = [key, page_dependencies, None]
                            return dict(status="up-to-date"), latest_update, title
                    if not ready and status not in {"renamed", "would-rename"}:
                        if attempt and gap and gap.get("kind") not in {"older-page", "page-conflict"}:
                            gap["lastFailedFetch"] = attempt[1]
                        elif not gap and attempt:
                            gap = attempt[1]
                        if not gap:
                            kind = {"missing": "catalog-only", "stale-capture": "newer-update"}.get(status, "partial")
                            if pending_label in {"img", "wip"}:
                                kind = "image-pending" if pending_label == "img" else "generation-pending"
                            gap = dict(kind=kind)
                        message["gap"] = gap
                    if ready:
                        # Same-version migration is opt-in, native only, and must exactly match
                        # the prior converter output. Never replace a richer archive or manual edit.
                        replace_same = None
                        if reconvert and blocks and not replay and matches and all(
                            t is not None and not r and abs(t - source_time) <= .001 for t, r in versions
                        ):
                            previous_bytes = matches[0].read_bytes()
                            header = previous_bytes.partition(b"\n---\n")[0]
                            marked = b'converter: "chatgpt-to-markdown/1.16.0"' in header.splitlines()
                            voice_labels = re.search(rb"(?m)^(?:audio_transcription|audio_asset_pointer|real_time_user_audio_video_asset_pointer)$", previous_bytes)
                            legacy_rich = re.search(rb"<(?:box|card|grid|row|Chart|WritingBlock|CodeBlock|Cite|Entity)\b|\{@body", previous_bytes)
                            if (marked or voice_labels or legacy_rich) and all(p.read_bytes() == previous_bytes for p in matches[1:]):
                                payload = data if data is not None else encoded(value).encode()
                                modes = ["plain"] if marked else ["legacy"]
                                if marked and voice_labels:
                                    modes.insert(0, "pre-voice")
                                for mode in modes:
                                    if render_snapshot(payload, False, previous=mode).read_bytes() == previous_bytes:
                                        if render_snapshot(payload, False).read_bytes() != previous_bytes:
                                            replace_same, blocks = previous_bytes, False
                                        break
                        if blocks:
                            if replay:
                                status = "up-to-date" if all(t is not None for t, _ in versions) else "replay-held"
                                if status == "up-to-date" and not any(
                                    is_replay and abs(t - source_time) <= .001 for t, is_replay in versions
                                ):
                                    replay = False
                                    del message["sourceType"]
                            else:
                                title_source = written if written is not None and metadata_time >= written else source_time
                                result = publish_markdown(path, cid, value.get("title") or "", markdown_dir, index, {},
                                                          source_time=title_source, rename_only=True, dry_run=dry_run)
                                if result["changed"]:
                                    status = "would-rename" if dry_run else "renamed"
                                    message["file"] = result["file"]
                                else:
                                    status = "up-to-date" if all(t is not None for t, _ in versions) else "unknown-markdown-version"
                                    if status == "unknown-markdown-version":
                                        files = ", ".join(p.name for p, (t, _) in zip(matches, versions) if t is None)
                                        message["warning"] = f"Check the update date in {files} before replacing the Markdown."
                        elif hidden_system_only(value):
                            status = "no-visible-messages"
                        else:
                            rendered = render_snapshot(data if data is not None else encoded(value).encode(), replay)
                            if markdown_owner(rendered) != cid:
                                raise ValueError("Rendered Markdown identity mismatch")
                            output = rendered.read_bytes() if replay and matches else b""
                            if replay and not all(preserves_transcript(p, output) for p in matches):
                                status = "replay-held"
                                message["reason"] = "Existing Markdown does not match the recovered transcript prefix"
                            elif dry_run:
                                status = "would-update" if matches else "would-create"
                            else:
                                result = publish_markdown(rendered, cid, value.get("title") or cid, markdown_dir, index, {},
                                                          source_time=source_time, native=not replay, replace_same=replace_same)
                                status = "up-to-date" if result.get("held") else "updated" if matches else "created"
                                if result.get("file"):
                                    message["file"] = result["file"]
                except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                    failures += 1
                    status = "error"
                    message["error"] = str(exc)
                message["status"] = status
                if action := backup_action(status, pending_label, gap):
                    message["action"] = action
                if status in {"up-to-date", "unknown-markdown-version", "deferred", "missing", "stale-capture",
                              "replay-held", "no-visible-messages"}:
                    current["chats"][cid] = [key, page_dependencies, [message, replay, latest_update, title, pending_label]]
            if sync and not dry_run and "file" in message:
                owned[cid] = [p for p, owner in index.items() if owner == cid]
                for p in owned[cid]:
                    current["markdown"][p.name] = [file_stamp(p), cid]
            result = message, latest_update, title
            if status == "deleted" and not matches:
                return result  # Nothing archived and nothing to do.
            if refreshed and sync_candidate(message):
                return result  # Report a pending outcome once when this visit ends.
            severity = "error" if "error" in message else "warning" if "warning" in message else None
            if severity:
                detail = " ".join(message[severity].splitlines())
                print(f"{severity}[chatcli-backup]: {cid} {detail}", file=sys.stderr, flush=True)
            if not (severity or verbose or (dry_run and (status.startswith("would-") or message.get("renameStatus")))):
                return result
            if verbose:
                if severity:
                    icon, label = "🔴", "check"
                elif status in {"deleted", "no-visible-messages"}:
                    icon, label = "⚪", status
                elif status in {"deferred", "missing", "stale-capture", "replay-held"}:
                    icon, label = "🟡", {"deferred": pending_label, "missing": "missing",
                                         "stale-capture": "stale", "replay-held": "held"}[status]
                else:
                    icon, label = "🟢", status if status.startswith("would-") else "replay" if replay else "done"
                action = message.get("action")
                if action:
                    label = action
                try:
                    updated_at = dt.datetime.fromtimestamp(latest_update, dt.UTC).isoformat().replace("+00:00", "Z") if latest_update else None
                except (OverflowError, OSError, ValueError):
                    updated_at = None
                message = dict(message, label=label, updatedAt=updated_at, title=" ".join(title.split()))
            if output_format == "jsonl":
                print(encoded(message), flush=True)
            elif verbose:
                if action:
                    actions.add(action)
                filename = message.get("file") or (matches[0].name if matches else f"[UNSAVED] {message['title']}")
                print(f"{icon} {label:<{label_width}}\t{cid}\t{updated_at or '—'}\t{filename}", flush=True)
            elif not severity:
                print(f"{cid}\t{message.get('renameStatus', status)}\t{message.get('file', '')}", flush=True)
            return result

        def capture_state(cid):
            path = raw_dir / f"{cid}.json"
            return file_stamp(path), file_stamp(path.with_suffix(".backup.json")), len(observations[cid])

        def check(cid, visited_at):
            nonlocal observation_stamp
            stamp = file_stamp(observation_dir)
            if stamp != observation_stamp:
                for path in observation_dir.glob("*.json"):
                    if path.name in current["observations"]:
                        continue
                    try:
                        obs = cached_file(path, {}, current["observations"], read_observation)
                    except OSError:
                        continue
                    if obs:
                        observations[obs["id"]].append(obs)
                        observation_stamps[obs["id"]].append([path.name, current["observations"][path.name][0]])
                observation_stamp = stamp
            state = capture_state(cid)
            if state == checked[cid]:
                return None
            if state[0] is not None:
                paths[cid] = raw_dir / f"{cid}.json"
                # The extension commits the data and sidecar separately.
                if state[:2] != checked[cid][:2]:
                    try:
                        raw_snapshot(paths[cid])
                    except (OSError, ValueError):
                        return None
            checked[cid] = state
            message, _, _ = scan(cid, refreshed=True)
            results[cid] = message
            pages = {obs["query"].get("before") for obs in observations[cid]
                     if obs["startedAt"] >= visited_at and obs["path"].endswith("/messages")}
            return message, len(pages)

        ids = paths.keys() | catalog_times.keys() | turns.keys() | renames.keys()
        checked = {}
        if sync:
            sync_log(f"Scanning {len(ids)} local conversations")
        pending = []
        now_ms = time.time_ns() // 1_000_000
        for cid in sorted(ids):
            message, updated, title = scan(cid)
            results[cid] = message
            if message["status"].startswith("would-"):
                planned.add(cid)
            if sync and sync_candidate(message):
                retry_delay = SYNC_RETRY_DELAY_MS.get(sync_http_status(message), 0)
                if not retry_delay or attempts[cid][0] <= now_ms - retry_delay:
                    pending.append((updated, cid, " ".join(title.split())))
        attempted = set()
        if sync:
            sync_stopped = False
            selected = [(cid, title) for _, cid, title in sorted(pending, key=lambda chat: (-chat[0], chat[1]))[:limit]]
            sync_log(f"Scanned {len(ids)} conversations. Selected {len(selected)} of {len(pending)} refreshable pending")
            if dry_run:
                for cid, title in selected:
                    sync_log(f"Would visit {cid} {title}")
            elif selected:
                checked = {cid: capture_state(cid) for cid, _ in selected}
                try:
                    attempted = asyncio.run(sync_pending(selected, check))
                except (OSError, RuntimeError, TimeoutError, WebSocketException) as exc:
                    failures += 1
                    sync_stopped = True
                    next_action = ("Wait at least five minutes before retrying." if "rate limited" in str(exc).lower() else
                                   "Start Edge with CDP port 9222, sign in at https://chatgpt.com/, and check extension folder access.")
                    print(f"error[chatcli-backup]: {exc}. {next_action}", file=sys.stderr, flush=True)
            entity_targets = find_pending_chatgpt_entities(raw_dir, limit)
            if not sync_stopped and (entity_targets["dot_topics"] or entity_targets["scheduled_tasks"]):
                if dry_run:
                    for item in entity_targets["dot_topics"]:
                        sync_log(f"Would sync Dot topic {item['id']} {item['title']}")
                    if entity_targets["scheduled_tasks"]:
                        sync_log(f"Would visit /scheduled for {len(entity_targets['scheduled_tasks'])} partial task(s)")
                else:
                    try:
                        asyncio.run(sync_chatgpt_entities(raw_dir, entity_targets))
                    except (OSError, RuntimeError, TimeoutError, WebSocketException) as exc:
                        failures += 1
                        print(f"error[chatcli-backup]: Cannot sync Dots or scheduled tasks: {exc}. "
                              "Open ChatGPT in signed-in Edge and check extension folder access.", file=sys.stderr, flush=True)
            for cid in checked:
                check(cid, now_ms)  # Pick up writes that reached disk after the visit ended.

        entity_tmp = Path(tmp) / "entity.md"
        for spec in collect_chatgpt_entities(raw_dir):
            owner_id = spec["owner"]
            public_id = spec["public_id"]
            matches = owned[owner_id]
            key = [spec["stamps"], [[p.name, current["markdown"][p.name][0]] for p in matches]]
            saved_key, saved_row = previous.get("entities", {}).get(owner_id, (None, None))
            if key == saved_key and saved_row is not None:
                current["entities"][owner_id] = [key, saved_row]
                row, latest_update, title = saved_row
                status = row["status"]
            else:
                row = dict(conversationId=public_id, kind=spec["kind"])
                latest_update = 0.0
                title = public_id
                try:
                    val, info = verified_entity_snapshot(spec["primary"])
                    hash_parts = [info["hash"]]
                    coverage = info["coverage"]
                    account_id = info.get("accountId")
                    latest_update = parse_unix_seconds(info.get("updateTime")) or parse_unix_seconds(info.get("finishedAt"))
                    if spec["kind"] == "dot-topic":
                        items_val = msgs_val = None
                        items_complete = False
                        msgs_complete = False
                        if spec["items_path"]:
                            items_val, i_info = verified_entity_snapshot(spec["items_path"])
                            hash_parts.append(f"items:{i_info['hash']}")
                            latest_update = max(latest_update, parse_unix_seconds(i_info.get("updateTime")))
                            items_complete = i_info["coverage"] != "partial"
                        if spec["msgs_path"]:
                            msgs_val, m_info = verified_entity_snapshot(spec["msgs_path"])
                            hash_parts.append(f"msgs:{m_info['hash']}")
                            latest_update = max(latest_update, parse_unix_seconds(m_info.get("updateTime")))
                            msgs_complete = m_info["coverage"] != "partial"
                        if spec["room_msgs"]:
                            hash_parts.append(f"room:{digest(spec['room_msgs'])}")
                        needs_msgs = not isinstance(items_val, dict) or items_val.get("has_visible_messages") is not False
                        coverage = "branch" if (items_complete and (not needs_msgs or msgs_complete)) else "partial"
                        title, body = render_dot_topic_body(val, spec["dot_name"], items_val, msgs_val, spec["room_msgs"])
                    else:
                        title, body = render_chatgpt_task_body(val, coverage)

                    combined_hash = hash_parts[0] if len(hash_parts) == 1 else hashlib.sha256("|".join(hash_parts).encode()).hexdigest()
                    when_sec = latest_update or (time.time())
                    md_bytes = render_chatgpt_entity_markdown(title, spec["source_url"], when_sec, combined_hash, coverage, account_id, body)
                    entity_tmp.write_bytes(md_bytes)
                    if markdown_owner(entity_tmp) != owner_id:
                        raise ValueError("Rendered entity Markdown identity mismatch")

                    versions = [markdown_version(p) for p in matches]
                    existing_metas = [entity_frontmatter_meta(p) for p in matches]
                    blocks = any(markdown_blocks(v, when_sec, native=True) for v in versions)
                    replace_same = None
                    if blocks and len(matches) == 1 and versions[0][0] is not None and abs(versions[0][0] - when_sec) <= 0.001:
                        prev_sha, prev_cov = existing_metas[0]
                        if prev_sha and prev_sha != combined_hash and not (coverage == "partial" and prev_cov is None):
                            replace_same = matches[0].read_bytes()
                            blocks = False
                    if blocks:
                        rename_time = versions[0][0] if len(versions) == 1 and versions[0][0] is not None else when_sec
                        res = publish_markdown(entity_tmp, owner_id, title, markdown_dir, index, {},
                                               source_time=rename_time, rename_only=True, dry_run=dry_run)
                        if res["changed"]:
                            status = "would-rename" if dry_run else "renamed"
                            row["file"] = res["file"]
                            if not dry_run:
                                written_path = markdown_dir / res["file"]
                                if written_path.is_file():
                                    owned[owner_id] = [written_path]
                                    current["markdown"][written_path.name] = [file_stamp(written_path), owner_id]
                        else:
                            status = "up-to-date" if all(t is not None for t, _ in versions) else "unknown-markdown-version"
                    elif dry_run:
                        res = publish_markdown(entity_tmp, owner_id, title, markdown_dir, index, {},
                                               source_time=when_sec, dry_run=True)
                        status = "would-update" if matches else "would-create"
                        row["file"] = res["file"]
                    else:
                        res = publish_markdown(entity_tmp, owner_id, title, markdown_dir, index, {},
                                               source_time=when_sec, native=True, replace_same=replace_same)
                        status = "up-to-date" if res.get("held") else "updated" if matches else "created"
                        if res.get("file"):
                            row["file"] = res["file"]
                            written_path = markdown_dir / res["file"]
                            if written_path.is_file():
                                stat = written_path.stat()
                                os.utime(written_path, ns=(stat.st_atime_ns, round(when_sec * 1_000_000_000)))
                                owned[owner_id] = [written_path]
                                current["markdown"][written_path.name] = [file_stamp(written_path), owner_id]
                except (ValueError, OSError) as exc:
                    failures += 1
                    status = "error"
                    row["error"] = str(exc)
                row["status"] = status
                if status == "up-to-date":
                    key = [spec["stamps"], [[p.name, current["markdown"][p.name][0]] for p in owned[owner_id] if p.name in current["markdown"]]]
                    current["entities"][owner_id] = [key, [row, latest_update, title]]
                elif status in {"created", "updated", "renamed"} and not dry_run and "file" in row:
                    key = [spec["stamps"], [[p.name, current["markdown"][p.name][0]] for p in owned[owner_id] if p.name in current["markdown"]]]
                    current["entities"][owner_id] = [key, [dict(row, status="up-to-date"), latest_update, title]]

            severity = "error" if "error" in row else "warning" if "warning" in row else None
            if severity:
                print(f"{severity}[chatcli-backup]: {public_id} {' '.join(row[severity].splitlines())}", file=sys.stderr, flush=True)
            if not (severity or verbose or (dry_run and status.startswith("would-"))):
                continue
            out_row = dict(row)
            if verbose:
                icon, label = ("🔴", "check") if severity else ("🟢", status if status.startswith("would-") else "done")
                updated_at = format_iso_seconds(latest_update) if latest_update else None
                out_row.update(label=label, updatedAt=updated_at, title=" ".join(title.split()))
            if output_format == "jsonl":
                print(encoded(out_row), flush=True)
            elif verbose:
                fname = out_row.get("file") or (matches[0].name if matches else f"[UNSAVED] {out_row['title']}")
                print(f"{icon} {out_row['label']:<{label_width}}\t{public_id}\t{out_row.get('updatedAt') or '—'}\t{fname}", flush=True)
            elif not severity:
                print(f"{public_id}\t{status}\t{out_row.get('file', '')}", flush=True)
        def emit_export(row, title, source_time):
            if verbose and output_format == "jsonl":
                row.update(title=" ".join(title.split()), updatedAt=format_iso_seconds(source_time), label=row["status"])
            if output_format == "jsonl":
                print(encoded(row), flush=True)
            elif verbose:
                print(f"🟢 {row['status']:<{label_width}}\t{row['conversationId']}\t"
                      f"{format_iso_seconds(source_time)}\t{row['file']}", flush=True)
            else:
                print(f"{row['conversationId']}\t{row['status']}\t{row['file']}", flush=True)

        restored = audit_backup_export(markdown_dir, index, planned, previous, current, render_snapshot,
                                       dry_run, verbose, emit_export)
    for cid, timestamp in restored.items():
        if timestamp + 1 >= catalog_times.get(cid, 0):
            results.pop(cid, None)
    sync_command = "chatcli backup --sync --verbose"
    if markdown_dir.resolve() != MARKDOWN_DIR.resolve():
        sync_command += f" --markdown-dir {shlex.quote(str(markdown_dir))}"
    if raw_dir.resolve() != RAW_DIR.resolve():
        sync_command += f" --raw-dir {shlex.quote(str(raw_dir))}"
    report_backup_gaps(results, attempted, sync_command, now_ms, attempts)
    entity_gaps = find_pending_chatgpt_entities(raw_dir, None)
    topics = [item for item in entity_gaps["dot_topics"] if not item["active"]]
    if topics:
        first = topics[0]
        count = len(topics)
        label = "topic" if count == 1 else "topics"
        link = f"https://chatgpt.com/dots/{first['dot_id']}#topic={first['id']}"
        extra = f" Run `{sync_command}` to list the other topics." if count > 1 else ""
        backup_notice(f"Run history or messages are incomplete for {count} Dot {label}. Open {first['title']!r} "
                      f"in the Dot Activity drawer ({link}), load older runs or the linked chat, then run `chatcli backup`."
                      + extra)
    if tasks := len(entity_gaps["scheduled_tasks"]):
        backup_notice(f"{tasks} scheduled tasks have partial captures. Open https://chatgpt.com/scheduled "
                      f"in Edge or run `{sync_command}`.")
    if actions:
        print()
        for action, meaning in BACKUP_ACTIONS.items():
            if action in actions:
                print(f"{action:<6} {meaning}")
    if cache_path is not None and not dry_run and current != previous:
        try:
            atomic(cache_path, encoded(current) + "\n")
        except OSError:
            pass  # A disposable cache must not block publication.
    return failures


def records(messages: list[dict], cid: str, metadata: dict | None = None) -> list[dict]:
    result = []
    for message in messages:
        payload = {k: v for k,v in message.items() if k not in {"contentHash", "conversationId"}}
        if metadata is not None:
            payload["conversation"] = metadata
        result.append(dict(payload, conversationId=cid, contentHash=digest(payload)))
    return result


def validate(rows: list[dict], previous: list[dict], activity_previous: list[dict] | None = None) -> None:
    if not rows:
        raise IncompleteChat("Empty extraction; previous backup retained")
    ids = [r["id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise IncompleteChat("Duplicate message IDs")
    earlier_users = set()
    old_by_id = {row['id']: row for row in (previous if activity_previous is None else activity_previous)}
    if {mid for mid in old_by_id if mid.startswith('local-activity:')} - set(ids):
        raise IncompleteChat("Previously saved local activity missing; prior backup retained")
    for row in rows:
        local = re.fullmatch(LOCAL_ACTIVITY_PATTERN, row["id"])
        if local:
            if row.get("idSource") != "local-activity" or row["role"] != "assistant" or local.group(1) not in earlier_users:
                raise IncompleteChat("Local activity is missing its preceding prompt or provenance")
            old = old_by_id.get(row['id'])
            if old and any(row.get(k) != old.get(k) for k in ('role', 'content', 'parts', 'idSource')):
                raise IncompleteChat("Previously saved local activity changed; prior backup retained")
        else:
            try:
                UUID(row["id"])
            except ValueError as exc:
                raise IncompleteChat("Unstable/positional message ID; full immutable UUID required") from exc
        if row["role"] not in {"user", "assistant"} or not row["content"].strip():
            raise IncompleteChat("Invalid message role/content")
        if row['role'] == 'user':
            earlier_users.add(row['id'])
    previous_ids = {r["id"] for r in previous}
    if previous_ids - set(ids):
        raise IncompleteChat("Extraction missing previously saved IDs (incomplete history or changed branch); backup retained")
    if [i for i in ids if i in previous_ids] != [r["id"] for r in previous]:
        raise IncompleteChat("Previously saved messages reordered; backup retained")


def read_rows(path: Path, cid: str) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line_no, line in enumerate(path.read_text().splitlines(), 1):
        try:
            row = json.loads(line)
            if row["conversationId"] != cid or records([row], cid)[0] != row:
                raise ValueError("conversation identity/content hash mismatch")
            rows.append(row)
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"{path}:{line_no}: invalid backup: {exc}") from exc
    validate(rows, [])
    return rows


def save(path: Path, rows: list[dict], markdown: str, title: str | None = None) -> bool:
    """Archive the prior canonical snapshot before replacing it; replay repairs interrupted MD writes."""
    text = "".join(encoded(r) + "\n" for r in rows)
    target = path.with_name(filename(title, file_id(path))) if title is not None else path
    if target != path and target.exists():
        raise ValueError(f"Rename target already exists: {target}; reconcile duplicate backups first")
    old_markdown = path.with_suffix(".md").read_text() if path.with_suffix(".md").exists() else None
    if path.exists() and (path.read_text() != text or old_markdown != markdown):
        revision = path.parent / ".revisions" / rows[0]["conversationId"] / digest([path.read_text(), old_markdown])
        atomic(revision.with_suffix(".jsonl"), path.read_text())
        if path.with_suffix(".md").exists():
            atomic(revision.with_suffix(".md"), path.with_suffix(".md").read_text())
    changed = atomic(path, text)
    changed = atomic(path.with_suffix(".md"), markdown) or changed
    if target != path:
        path.with_suffix(".md").replace(target.with_suffix(".md"))
        path.replace(target)  # Canonical file moves last; interruption can replay the pair.
        return True
    return changed


async def inject(page: CDPPage) -> None:
    # Read at execution time, never cache/vendor/translate the sibling sources.
    for name in SOURCES:
        source = (SCRAPERS / name).read_text()
        page_event(page, "scraper_source", dict(source_file=name, sha256=hashlib.sha256(source.encode()).hexdigest()))
        await page.evaluate("() => {" + source + ";return true;}")


@asynccontextmanager
async def owned_page(cdp_url: str, *, inspect=True):
    def version():
        with urlopen(cdp_http_base(cdp_url) + "/json/version", timeout=5) as response:
            return json.load(response)
    try:
        info = await asyncio.to_thread(version)
    except OSError as exc:
        raise RuntimeError(f"CDP unavailable at {cdp_url}; start authenticated Edge with port 9222") from exc
    if "Edg/" not in info.get("Browser", ""):
        raise RuntimeError("Expected an existing Microsoft Edge CDP session")
    async with websockets.connect(info["webSocketDebuggerUrl"], max_size=None) as socket:
        browser = CDPPage(socket, "", info["Browser"])
        target = (await browser.command("Target.createTarget", url="about:blank", background=True))["targetId"]
        page = None
        keep = False
        try:
            # Attach only our target. No activation, focus emulation, or ownership of user tabs.
            def target_socket():
                with urlopen(cdp_http_base(cdp_url) + "/json/list", timeout=5) as response:
                    return next(t["webSocketDebuggerUrl"] for t in json.load(response) if t["id"] == target)
            async with websockets.connect(await asyncio.to_thread(target_socket), max_size=None, open_timeout=10) as page_socket:
                page = CDPPage(page_socket, "", info["Browser"])
                yield page
                if inspect:
                    keep = getattr(page, "backup_keep_open", False) or await page.evaluate(f"() => ({GENERATION_ACTIVE})")
        except BaseException:
            keep = inspect
            raise
        finally:
            if keep:
                retain_page(page, target)
            else:
                await browser.command("Target.closeTarget", targetId=target)


def retain_page(page, target):
    if page is not None:
        page_event(page, "inspection_tab_retained", dict(target_id=target, url=page.url))
        if trace := getattr(page, "backup_trace", None):
            trace.counters.update(inspection_target_id=target, inspection_url=page.url)
            trace.counters.setdefault("inspection_tabs", []).append(dict(target_id=target, url=page.url))
    print(f"Inspection tab kept open target={target} url={obs.clean_url(page.url) if page is not None else 'about:blank'}; close it manually after inspecting", file=sys.stderr, flush=True)


async def navigate(page: CDPPage, url: str, conversation: bool = False) -> None:
    started = time.monotonic()
    page_event(page, "navigation_start", dict(url=url))
    await asyncio.sleep(max(0, NAVIGATION_INTERVAL - (time.monotonic() - getattr(page, "last_navigation", 0))))
    page.last_navigation = time.monotonic()
    result = await page.command("Page.navigate", url=url)
    if result.get("errorText"):
        raise RuntimeError(f"Navigation failed: {result['errorText']}")
    previous = None
    injected = False
    for attempt in range(60):
        await asyncio.sleep(1)
        status = await page.evaluate('''() => ({busy: GENERATION_ACTIVE, url:location.href, login:!!document.querySelector('[data-testid="login-button"],a[href="/auth/login"]'),
          history:!!document.querySelector('nav[aria-label="Chat history"] a[href*="/c/"]'),
          assistant:!!document.querySelector('[data-message-author-role="assistant"],[data-markdown-text-style="assistant-message"]'),
          users:document.querySelectorAll('[data-message-author-role="user"],[data-user-message-bubble="true"]').length,
          assistants:document.querySelectorAll('[data-message-author-role="assistant"],[data-markdown-text-style="assistant-message"]').length,
          images:document.querySelectorAll("main img").length, message_units:document.querySelectorAll("main [data-chatgpt-search-message-ids], main [data-message-id]").length,
          readyState:document.readyState, challenge:!!document.querySelector('#challenge-running,#challenge-stage,iframe[src*="challenges.cloudflare.com"]'),
          rate_limited:/Too many requests|Rate limit|Try again later/i.test([...document.querySelectorAll('[role="alert"]')].map(n=>n.innerText).join(" ")),
          load_error:/Could not load (?:this )?(?:ChatGPT )?conversation|Unable to load conversation|Something went wrong while loading/i.test(document.querySelector('main [role="alert"]')?.innerText || (document.querySelector('[data-user-message-bubble],[data-message-author-role]') ? '' : document.querySelector('main')?.innerText||'')),
          error:/Conversation not found|You do not have access/i.test(document.querySelector('main [role="alert"]')?.innerText || (document.querySelector('[data-user-message-bubble],[data-message-author-role]') ? '' : document.querySelector('main')?.innerText||''))})'''.replace('GENERATION_ACTIVE', GENERATION_ACTIVE))
        if conversation and "/c/" in urlsplit(status["url"]).path and status.get("readyState") in {"interactive", "complete"} and not any(status.get(k) for k in ("login", "busy", "challenge", "rate_limited", "load_error", "error")):
            if identity(status["url"]) != identity(url):
                raise RuntimeError("Opened a different conversation")
            if not injected:
                await inject(page)
                injected = True
            # Readiness follows the scraper's contract, including image-only replies.
            counts = await page.evaluate("""() => {const messages=chatgptscraper.extractMessages(document);
              return {users:messages.filter(m=>m.role==='user').length,assistants:messages.filter(m=>m.role==='assistant').length};}""")
            status.update(counts, assistant=bool(counts["assistants"]))
        if status != previous or attempt % 10 == 0 or attempt == 59:
            page_event(page, "navigation_state", dict(status, poll=attempt + 1, duration_ms=round((time.monotonic() - started) * 1000)))
        if attempt and attempt % 10 == 0:
            print(f'  loading elapsed={duration(time.monotonic()-started)} users={status.get("users", 0)} assistants={status.get("assistants", 0)} challenge={str(status.get("challenge", False)).lower()}', file=sys.stderr, flush=True)
        previous = status
        page.url = status["url"]
        if status["login"] or "/auth/" in status["url"]:
            raise RuntimeError("ChatGPT authentication unavailable; sign in to Edge manually")
        if status.get("challenge"):
            raise RuntimeError("ChatGPT browser challenge; stop requests and inspect the tab")
        if status.get("rate_limited"):
            raise RuntimeError("ChatGPT rate limited; stop requests and retry later")
        if status.get("busy"):
            raise IncompleteChat("Generation still running; deferred without touching controls")
        if status.get("load_error"):
            error = ChatLoadFailure if conversation else RuntimeError
            raise error("ChatGPT could not load this conversation; prior backup retained")
        if status["error"]:
            raise IncompleteChat("Conversation missing/inaccessible; prior backup retained")
        if (status["assistant"] if conversation else status["history"]):
            if conversation and identity(status["url"]) != identity(url):
                raise RuntimeError("Opened a different conversation")
            await asyncio.sleep(3)  # React can hydrate user text before assistant content.
            if not injected:
                await inject(page)
            page_event(page, "navigation_ready", dict(duration_ms=round((time.monotonic() - started) * 1000)))
            return
    # A deliberately unanswered prompt is valid, but give replies the full load
    # window to hydrate before treating a user-only page as ready.
    if (conversation and injected and status.get("users") and not status.get("assistants")
            and status.get("readyState") in {"interactive", "complete"}
            and "/c/" in urlsplit(status["url"]).path and identity(status["url"]) == identity(url)):
        page_event(page, "navigation_ready", dict(duration_ms=round((time.monotonic() - started) * 1000), prompt_only=True))
        return
    page_event(page, "navigation_failed", dict(status, duration_ms=round((time.monotonic() - started) * 1000)))
    error = ChatLoadTimeout if conversation else RuntimeError
    raise error(f'ChatGPT load timeout after 60s: users={status.get("users", 0)} assistants={status.get("assistants", 0)} challenge={status.get("challenge", False)}; inspect navigation_state events')


# Only navigation/scroll orchestration lives here. All message and link extraction stays in tools.
SCROLL = r'''({sidebar, reset, direction, edge}) => {
  const scope = [...document.querySelectorAll(sidebar ? 'nav[aria-label="Chat history"]' : 'main')]
    .find(e => e.clientHeight > 0);
  if (!scope) throw Error('Missing scroll scope');
  const anchor = [...scope.querySelectorAll(sidebar ? 'a[href*="/c/"]' : '[data-user-message-bubble],[data-message-author-role],[data-markdown-text-style="assistant-message"]')]
    .find(e => e.getClientRects().length);
  const candidates = [];
  // Follow the message's ancestors so nested code editors cannot become the history scroller.
  for (let e=anchor?.parentElement||scope;e;e=e.parentElement) candidates.push(e);
  const elements = candidates.filter(e => e.clientHeight>0 && /auto|scroll/.test(getComputedStyle(e).overflowY));
  const scroller = elements.sort((a,b)=>(b.scrollHeight-b.clientHeight)-(a.scrollHeight-a.clientHeight))[0] || document.scrollingElement;
  if (reset) window.__backupScroller = scroller;
  const e = window.__backupScroller;
  if (!e?.isConnected) throw Error('Scroll container disappeared');
  const before = e.scrollTop;
  if (edge === 'bottom') e.scrollTop = e.scrollHeight;
  if (edge === 'top') e.scrollTop = 0;
  if (direction) e.scrollTop += direction * Math.max(1,e.clientHeight*0.65);
  return {top:e.scrollTop,height:e.scrollHeight,viewport:e.clientHeight,before,
    container:{tag:e.tagName,id:e.id},
    boundary:direction<0 ? e.scrollTop<=1 : e.scrollTop+e.clientHeight>=e.scrollHeight-2};
}'''


SYNC_STATE = '''cid => {
  const path = new RegExp('^/backend-api/conversations?/' + cid + '(?:/messages)?$');
  const requests = performance.getEntriesByType('resource').filter(r => path.test(new URL(r.name).pathname));
  const failures = requests.filter(r => r.responseStatus >= 400).map(r => r.responseStatus);
  const alert = [...document.querySelectorAll('[role="alert"]')].map(n => n.textContent).join(' ');
  const scroller = window.__backupScroller;
  return {
    ready: location.origin === 'https://chatgpt.com' && location.pathname.endsWith('/c/' + cid) &&
      [...document.querySelectorAll('main')].some(e => e.clientHeight > 0 &&
        e.querySelector('[data-user-message-bubble],[data-message-author-role],[data-markdown-text-style]')),
    busy: GENERATION_ACTIVE,
    blocked: location.pathname.includes('/auth/') || failures.includes(401) || failures.includes(403) ||
      !!document.querySelector('[data-testid="login-button"],#challenge-running,#challenge-stage,iframe[src*="challenges.cloudflare.com"]'),
    limited: failures.includes(429) || /Too many requests|Rate limit|Try again later/i.test(alert),
    missing: failures.includes(404) || failures.includes(410) || /Conversation not found|You do not have access/i.test(alert),
    failed: failures.some(status => status >= 500),
    scrollRestored: !!scroller && (!scroller.isConnected || scroller.scrollTop > 1),
    pageResponses: requests.filter(r => r.responseStatus === 200 && new URL(r.name).pathname.endsWith('/messages')).length,
  };
}'''.replace('GENERATION_ACTIVE', GENERATION_ACTIVE)


def sync_log(message: str) -> None:
    print(f"Sync: {message}", file=sys.stderr, flush=True)


async def sync_visit(page: CDPPage, cid: str, check) -> str:
    """Let the extension capture native history, stopping once publication is proven."""
    await asyncio.sleep(max(0, NAVIGATION_INTERVAL - (time.monotonic() - getattr(page, "last_navigation", 0))))
    visited_at = time.time_ns() // 1_000_000
    if (fresh := check(cid, visited_at)) and not sync_candidate(fresh[0]):
        return fresh[0]["status"]
    page.last_navigation = time.monotonic()
    url = f"https://chatgpt.com/c/{cid}"
    result = await page.command("Page.navigate", url=url, timeout=20)
    if result.get("errorText"):
        return f"navigation failed ({result['errorText']})"
    pages = 0
    scrolled_at = -1
    retry_at = 0
    responses_at_scroll = 0
    gap = fresh[0].get("gap", {}) if fresh else {}
    rendered = False
    deadline = time.monotonic() + SYNC_CAPTURE_TIMEOUT
    await asyncio.sleep(0.4)
    while time.monotonic() < deadline:
        if fresh := check(cid, visited_at):
            message, captured_pages = fresh
            if not sync_candidate(message):
                return message["status"]
            gap = message.get("gap", {})
            if captured_pages > pages:
                pages = captured_pages
                deadline = time.monotonic() + SYNC_CAPTURE_TIMEOUT
                sync_log(f"{cid} captured {pages} older page(s); checking for overlap")
        state = await page.evaluate(SYNC_STATE, cid, timeout=5)
        if state["limited"] or state["blocked"]:
            reason = "rate limited" if state["limited"] else "sign-in or browser challenge required"
            raise RuntimeError(f"ChatGPT {reason}; stopping sync")
        if state["missing"] or state["busy"] or state["failed"]:
            return "conversation unavailable" if state["missing"] else "reply in progress" if state["busy"] else "server error"
        if state["ready"] and not rendered:
            rendered = True
            deadline = time.monotonic() + SYNC_CAPTURE_TIMEOUT
        first_scroll = scrolled_at != pages
        # ChatGPT can replace the scroller or restore its position during hydration.
        # Once an older page responds, wait for the extension to write it before scrolling again.
        retry_scroll = (state["scrollRestored"] and time.monotonic() >= retry_at and
                        state["pageResponses"] == responses_at_scroll)
        if state["ready"] and gap.get("beforeMessageId") and (first_scroll or retry_scroll):
            sync_log(f"{cid} scrolling up to load older messages")
            await page.evaluate(SCROLL, dict(sidebar=False, reset=True, direction=0, edge="top"), timeout=5)
            # A hidden Edge tab defers scroll and intersection events until a frame.
            # Force one frame on this target while leaving the tab hidden and unfocused.
            await page.command("Page.captureScreenshot", clip=dict(x=0, y=0, width=1, height=1, scale=1), timeout=10)
            scrolled_at = pages
            retry_at = time.monotonic() + 2
            responses_at_scroll = state["pageResponses"]
            if first_scroll:
                deadline = time.monotonic() + SYNC_CAPTURE_TIMEOUT
        await asyncio.sleep(0.4)
    return "older history still pending" if scrolled_at >= 0 else "no usable capture arrived"


async def sync_pending(targets: list[tuple[str, str]], check) -> set[str]:
    refreshed = attempted = 0
    try:
        async with owned_page("http://localhost:9222", inspect=False) as page:
            for attempted, (cid, title) in enumerate(targets, 1):
                sync_log(f"[{attempted}/{len(targets)}] Opening {cid} {title}")
                outcome = await sync_visit(page, cid, check)
                refreshed += outcome in {"created", "updated", "up-to-date", "renamed"}
                sync_log(f"[{attempted}/{len(targets)}] {cid} {outcome}")
    finally:
        sync_log(f"{refreshed} refreshed, {attempted - refreshed} unresolved, {len(targets) - attempted} unvisited")
    return {cid for cid, _ in targets[:attempted]}


def find_pending_chatgpt_entities(raw_dir: Path, limit: int | None) -> dict:
    dot_topics = []
    scheduled_tasks = []
    for spec in collect_chatgpt_entities(raw_dir):
        try:
            val, info = verified_entity_snapshot(spec["primary"])
        except (OSError, ValueError):
            continue
        when = parse_unix_seconds(info.get("updateTime")) or parse_unix_seconds(info.get("finishedAt"))
        if spec["kind"] == "dot-topic" and spec.get("dot_id"):
            items_ok = False
            needs_msgs = True
            msgs_ok = False
            active = val.get("status") == "in_progress"
            if spec["items_path"]:
                try:
                    i_val, i_info = verified_entity_snapshot(spec["items_path"])
                    items_ok = i_info["coverage"] != "partial"
                    needs_msgs = i_val.get("has_visible_messages") is not False
                    if isinstance(i_val.get("topic"), dict):
                        active = i_val["topic"].get("status", val.get("status")) == "in_progress"
                except (OSError, ValueError):
                    items_ok = False
            if spec["msgs_path"]:
                msgs_ok = complete_entity_capture(spec["msgs_path"])
            if not (items_ok and (not needs_msgs or msgs_ok)):
                title_str = str(val.get("title") or "").strip()
                if title_str:
                    dot_topics.append(dict(
                        id=spec["public_id"], dot_id=spec["dot_id"], title=title_str,
                        when=when, active=active,
                    ))
        elif spec["kind"] == "chatgpt-task":
            if info["coverage"] == "partial":
                scheduled_tasks.append(spec["public_id"])
    dot_topics.sort(key=lambda t: (-t["when"], t["id"]))
    return dict(dot_topics=dot_topics[:limit], scheduled_tasks=scheduled_tasks)


async def sync_chatgpt_entities(raw_dir: Path, entity_targets: dict) -> None:
    topics_dir = raw_dir / "dots" / "topics"
    tasks_dir = raw_dir / "tasks"
    by_dot: dict[str, list[dict]] = defaultdict(list)
    for item in entity_targets["dot_topics"]:
        by_dot[item["dot_id"]].append(item)
    click_topic = r'''({title, occ}) => {
      const norm = s => (s || '').replace(/\s+/g, ' ').trim();
      const matches = [...document.querySelectorAll('ul button[aria-label], button[aria-label]')]
        .filter(button => norm(button.getAttribute('aria-label')) === norm(title));
      const button = matches[occ] || matches[0];
      if (!button) return false;
      button.scrollIntoView({ block: 'center' });
      button.click();
      return true;
    }'''

    async with owned_page("http://localhost:9222", inspect=False) as page:
        try:
            await page.command("Emulation.setFocusEmulationEnabled", enabled=True, timeout=5)
        except Exception:
            pass
        for dot_id, items in by_dot.items():
            url = f"https://chatgpt.com/dots/{dot_id}"
            sync_log(f"Opening Dot {url} for {len(items)} incomplete topic(s)")
            nav = await page.command("Page.navigate", url=url, timeout=25)
            if nav.get("errorText"):
                sync_log(f"Dot navigation failed: {nav['errorText']}")
                continue
            summary_ready = False
            for _ in range(30):
                await asyncio.sleep(0.6)
                if await page.evaluate('() => !!document.querySelector(\'button[aria-label="Summary"]\')', timeout=5):
                    summary_ready = True
                    break
            if not summary_ready:
                sync_log("Dot Summary button did not appear; skipping Dot sync")
                continue
            await page.evaluate('() => { document.querySelector(\'button[aria-label="Summary"]\')?.click(); return true; }', timeout=5)
            for _ in range(15):
                await asyncio.sleep(0.5)
                if await page.evaluate(r"() => [...document.querySelectorAll('ul button[aria-label]')].length > 0", timeout=5):
                    break
            # Scroll the Activity list down briefly so topics beyond the initial 25 are rendered too, then return to top
            for _ in range(5):
                scrolled = await page.evaluate(r'''() => {
                  const btn = [...document.querySelectorAll('ul button[aria-label]')].find(b => b.offsetParent !== null);
                  let scroller = btn?.closest('ul')?.parentElement;
                  while (scroller && scroller !== document.body && !/auto|scroll/.test(getComputedStyle(scroller).overflowY)) scroller = scroller.parentElement;
                  if (!scroller) return false;
                  const before = scroller.scrollTop;
                  scroller.scrollTop = scroller.scrollHeight;
                  return scroller.scrollTop > before;
                }''', timeout=5)
                if not scrolled:
                    break
                await asyncio.sleep(0.8)
            await page.evaluate(r'''() => {
              const btn = [...document.querySelectorAll('ul button[aria-label]')].find(b => b.offsetParent !== null);
              let scroller = btn?.closest('ul')?.parentElement;
              while (scroller && scroller !== document.body && !/auto|scroll/.test(getComputedStyle(scroller).overflowY)) scroller = scroller.parentElement;
              if (scroller) scroller.scrollTop = 0;
            }''', timeout=5)
            await asyncio.sleep(0.4)

            clicked_titles: dict[str, int] = defaultdict(int)

            refreshed_topics = 0
            for idx, item in enumerate(items, 1):
                tid = item["id"]
                t_title = item["title"]
                occ = clicked_titles[t_title.strip()]
                clicked_titles[t_title.strip()] += 1
                topic = dict(title=t_title, occ=occ)
                items_file = topics_dir / f"{tid}-items.json"
                msgs_file = topics_dir / f"{tid}-messages.json"
                clicked = False
                for direction in (0, 1, -1):
                    clicked = await page.evaluate(click_topic, topic, timeout=5)
                    if clicked:
                        break
                    for _ in range(6):
                        moved = await page.evaluate(
                            r'''dir => {
                              const btn = [...document.querySelectorAll('ul button[aria-label]')].find(b => b.offsetParent !== null);
                              let scroller = btn?.closest('ul')?.parentElement;
                              while (scroller && scroller !== document.body && !/auto|scroll/.test(getComputedStyle(scroller).overflowY)) scroller = scroller.parentElement;
                              if (!scroller) return false;
                              const before = scroller.scrollTop;
                              scroller.scrollTop += (dir >= 0 ? 1 : -1) * Math.max(250, scroller.clientHeight * 0.8);
                              return scroller.scrollTop !== before;
                            }''',
                            direction,
                            timeout=5,
                        )
                        await asyncio.sleep(0.35)
                        clicked = await page.evaluate(click_topic, topic, timeout=5)
                        if clicked or not moved:
                            break
                    if clicked:
                        break
                if not clicked:
                    sync_log(f"[{idx}/{len(items)}] Dot topic button not found in drawer: {t_title}")
                    continue
                deadline = time.monotonic() + 8.0
                items_val = None
                while time.monotonic() < deadline:
                    if items_file.is_file() and items_file.with_suffix(".backup.json").is_file():
                        try:
                            items_val, _ = verified_entity_snapshot(items_file)
                            break
                        except (OSError, ValueError):
                            pass
                    await asyncio.sleep(0.3)
                has_msgs = not isinstance(items_val, dict) or items_val.get("has_visible_messages") is not False
                if has_msgs and not (msgs_file.is_file() and msgs_file.with_suffix(".backup.json").is_file()):
                    trigger_count = 0
                    for _ in range(10):
                        trigger_count = await page.evaluate("() => document.querySelectorAll('button[data-activity-chat-trigger]').length", timeout=5)
                        if trigger_count:
                            break
                        await asyncio.sleep(0.3)
                    order = [*range(1, trigger_count), 0] if trigger_count > 1 else [0] if trigger_count == 1 else []
                    for t_idx in order:
                        await page.evaluate(f"() => document.querySelectorAll('button[data-activity-chat-trigger]')[{t_idx}]?.click()", timeout=5)
                        m_deadline = time.monotonic() + 3.0
                        got = False
                        while time.monotonic() < m_deadline:
                            if msgs_file.is_file() and msgs_file.with_suffix(".backup.json").is_file():
                                try:
                                    verified_entity_snapshot(msgs_file)
                                    got = True
                                    break
                                except (OSError, ValueError):
                                    pass
                            await asyncio.sleep(0.25)
                        if got:
                            break
                got_items = complete_entity_capture(items_file)
                got_msgs = not has_msgs or complete_entity_capture(msgs_file)
                if got_items and got_msgs:
                    refreshed_topics += 1
                    sync_log(f"[{idx}/{len(items)}] Synced Dot topic: {t_title}")
                else:
                    pending = ["run history"] if not got_items else []
                    if not got_msgs:
                        pending.append("messages")
                    sync_log(f"[{idx}/{len(items)}] Dot topic needs complete {' and '.join(pending)}: {t_title}")
                # Return to Activity topic list for the next topic
                await page.evaluate('''() => {
                  const back = document.querySelector('button[aria-label="Back to activity"]');
                  if (back) { back.click(); return 'back'; }
                  const act = [...document.querySelectorAll('button')].find(b => (b.innerText || '').trim() === 'Activity');
                  if (act) { act.click(); return 'activity'; }
                  return null;
                }''', timeout=5)
                await asyncio.sleep(0.5)
            sync_log(f"Dot topics synced: {refreshed_topics}/{len(items)}")

        if entity_targets["scheduled_tasks"]:
            before_partial = len(entity_targets["scheduled_tasks"])
            sync_log(f"Opening https://chatgpt.com/scheduled for {before_partial} partial task(s)")
            nav = await page.command("Page.navigate", url="https://chatgpt.com/scheduled", timeout=25)
            if not nav.get("errorText"):
                s_deadline = time.monotonic() + 10.0
                while time.monotonic() < s_deadline:
                    rem = find_pending_chatgpt_entities(raw_dir, 1)["scheduled_tasks"]
                    if not rem:
                        break
                    await asyncio.sleep(0.5)
                after_partial = len(find_pending_chatgpt_entities(raw_dir, 1)["scheduled_tasks"])
                sync_log(f"Scheduled tasks upgraded: {max(0, before_partial - after_partial)}/{before_partial}")


async def sweep(page, sidebar: bool, direction: int, max_steps: int, checkpoint=None, anchor_previous=None) -> dict:
    started = time.monotonic()
    page_event(page, "scroll_start", dict(sidebar=sidebar, direction=direction, max_steps=max_steps))
    last = None
    stable = 0
    expanded_total = 0
    visible_before = set() if sidebar else getattr(page, "backup_visible", set())
    for step in range(max_steps):
        snapshot = await page.evaluate('''async sidebar => {
          const collapsed = () => sidebar ? [] : [...document.querySelectorAll('[data-user-message-bubble="true"] button[aria-expanded="false"], [data-message-author-role="user"] button[aria-expanded="false"]')]
            .filter(b=>/^Show more$/i.test(b.innerText.trim()) && !b.closest('[hidden], [aria-hidden="true"]') && b.getClientRects().length);
          let expanded = 0;
          // Only unfold prompt text in our owned tab. Never activate assistant,
          // generation, reasoning, edit, or submit controls.
          if (!sidebar && !GENERATION_ACTIVE) {
            for (const button of collapsed()) {button.click(); expanded++;}
            if (expanded) await new Promise(resolve=>setTimeout(resolve,250));
          }
          return {expanded_prompts:expanded,collapsed_prompts:collapsed().length,captured: sidebar
          ? chatgptSidebarScraper.captureChats(document,window.__backupState)
          : chatgptscraper.captureMessages(document,window.__backupState),
          visible: sidebar ? [] : chatgptscraper.extractMessages(document).map(m=>m.id),
          blocked: location.pathname.includes("/auth/") || !!document.querySelector('[data-testid="login-button"],a[href="/auth/login"],#challenge-running,#challenge-stage,iframe[src*="challenges.cloudflare.com"]') || /Too many requests|Rate limit|Try again later/i.test([...document.querySelectorAll('[role="alert"]')].map(n=>n.innerText).join(" ")),
          busy: GENERATION_ACTIVE};}'''.replace('GENERATION_ACTIVE', GENERATION_ACTIVE), sidebar)
        if snapshot.get("blocked"):
            raise RuntimeError("ChatGPT authentication/challenge/rate limit during scan; stop requests and retry later")
        if not sidebar and snapshot["busy"]:
            raise IncompleteChat("Generation still running; deferred without touching controls")
        expanded_total += snapshot.get("expanded_prompts", 0)
        if snapshot.get("expanded_prompts"):
            page_event(page, "prompt_expansion", dict(expanded=snapshot["expanded_prompts"], remaining=snapshot.get("collapsed_prompts", 0)))
            print(f'  expanded_prompts={snapshot["expanded_prompts"]:03}', file=sys.stderr, flush=True)
        if snapshot.get("collapsed_prompts"):
            raise IncompleteChat("Long prompt remains collapsed; incomplete capture deferred")
        captured = snapshot["captured"]
        if checkpoint:
            checkpoint(captured)
        visible = set(snapshot["visible"])
        unstable = [mid for mid in visible if not re.fullmatch(rf"(?:{UUID_PATTERN}|{LOCAL_ACTIVITY_PATTERN})", mid)]
        if unstable:
            page_event(page, "capture_anomaly", dict(step=step, reason="unstable_ids", unstable_ids=unstable[:10]))
            raise IncompleteChat("Unstable/positional message IDs in rendered history; scan incomplete")
        if len(visible) != len(snapshot["visible"]):
            page_event(page, "capture_anomaly", dict(step=step, reason="duplicate_ids", visible_count=len(snapshot["visible"]), unique_count=len(visible)))
            raise IncompleteChat("Duplicate visible message IDs")
        if visible_before and visible and not visible_before.intersection(visible):
            page_event(page, "capture_anomaly", dict(step=step, reason="non_overlapping_windows", previous_ids=sorted(visible_before)[:5], visible_ids=snapshot["visible"][:5]))
            raise IncompleteChat("Non-overlapping virtualized windows; history gap possible")
        visible_before = visible or visible_before
        if not sidebar:
            page.backup_visible = visible_before
        geometry = await page.evaluate(SCROLL, dict(sidebar=sidebar, reset=step == 0, direction=0))
        signature = digest([captured, geometry])
        stable = stable + 1 if signature == last else 0
        last = signature
        boundary = geometry["top"] <= 1 if direction < 0 else geometry["top"] + geometry["viewport"] >= geometry["height"] - 2
        anchor = unchanged_anchor(captured, anchor_previous) if anchor_previous and not snapshot["busy"] else None
        if step % 20 == 0 or stable == 3 or (stable >= 3 and not snapshot["busy"]):
            page_event(page, "scroll_checkpoint", dict(sidebar=sidebar, direction=direction, step=step, captured=len(captured), visible=len(visible), stable=stable, boundary=boundary, busy=snapshot["busy"], geometry=geometry, duration_ms=round((time.monotonic() - started) * 1000)))
        if step % 20 == 0:
            print(f'  direction={"up" if direction < 0 else "dn"} step={step:03}/{max_steps:03} captured={len(captured):03} elapsed={duration(time.monotonic() - started)}', file=sys.stderr, flush=True)
        if anchor:
            if stable >= 3:
                result = dict(steps=step + 1, boundary=boundary, count=len(captured), expanded_prompts=expanded_total, duration_ms=round((time.monotonic()-started)*1000), anchor_id=anchor)
                page_event(page, "scroll_anchor", result)
                return result
            await asyncio.sleep(1)  # Confirm the anchor after hydration without scrolling past it.
            continue
        if stable >= 3 and not snapshot["busy"]:
            if boundary:
                result = dict(steps=step + 1, boundary=True, count=len(captured), expanded_prompts=expanded_total, duration_ms=round((time.monotonic() - started) * 1000))
                page_event(page, "scroll_finish", dict(result, sidebar=sidebar, direction=direction))
                return result
            raise IncompleteChat("Scrolling plateau away from boundary; scan incomplete")
        await page.evaluate(SCROLL, dict(sidebar=sidebar, reset=False, direction=direction))
        await asyncio.sleep(0.7 if not boundary else 1)
    raise IncompleteChat(f"Scroll budget exhausted after {max_steps} steps; scan incomplete")


def select(catalog, conversations, name, rescan, limit, today):
    wanted = {identity(c) for c in conversations}
    candidates = [(cid, c) for cid, c in catalog.items() if (not wanted or cid in wanted) and name.casefold() in c["title"].casefold()]
    if not wanted and not rescan:
        candidates = [(cid, c) for cid, c in candidates if (c.get("pending") or c.get("checked", "") < today or c.get("changed")) and (not c.get("pending") or time.time() - c.get("attempted", 0) >= 900)]
    return sorted(candidates, key=lambda pair: (not pair[1].get("changed", False), pair[1].get("rank", 1_000_000) if pair[1].get("changed") else 1_000_000, pair[1].get("checked", "")))[:limit]


def selection_counts(catalog, conversations, name, rescan, limit, today):
    matching = select(catalog, conversations, name, True, len(catalog), today)
    due = sum(bool(conversations or rescan or c.get("pending") or c.get("checked", "") < today or c.get("changed")) for _, c in matching)
    eligible = len(select(catalog, conversations, name, rescan, len(catalog), today))
    return dict(known=len(catalog), selected=min(limit, eligible), due=due,
                deferred_limit=max(0, eligible-limit), cooldown=due-eligible,
                not_due=len(matching)-due, filtered=len(catalog)-len(matching))


def discovery_due(discovery: dict, rescan: bool = False) -> bool:
    return rescan or time.time() - discovery.get("attempted", 0) >= 900


async def run(cdp_url, out_dir, conversations, name, rescan, limit, dry_run, output_format, scroll_steps, markdown_dir=None):
    cache = Path.home() / ".cache/sanand-scripts/backupchatgpt"
    # Keep the namespace when the same archive is mounted under another home alias.
    marker = out_dir / ".backupchatgpt-state"
    state_key = marker.read_text().strip() if marker.exists() else digest(str(out_dir.resolve()))[:16]
    if not re.fullmatch(r"[a-f0-9]{16}", state_key):
        raise ValueError(f"Invalid cache namespace in {marker}")
    state_path = cache / state_key / "catalog.json"
    catalog = json.loads(state_path.read_text()) if state_path.exists() else {}
    discovery_path = state_path.with_name("discovery.json")
    discovery = json.loads(discovery_path.read_text()) if discovery_path.exists() else {}
    trace = obs.new_run("backupchatgpt", cache_dir=cache, args=obs.sanitize_args(dict(conversation=conversations, name=name, limit=limit, rescan=rescan, dry_run=dry_run, cdp_url=cdp_url, out_dir=out_dir, scroll_steps=scroll_steps, markdown_dir=markdown_dir)))
    trace.counters.update(script_file=str(Path(__file__).resolve()), script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    trace.event("script_source", trace.counters)
    def persist():
        if not dry_run:
            atomic(state_path, encoded(catalog) + "\n")
    def discovered(chats):
        for rank, chat in enumerate(chats):
            cid = identity(chat["url"])
            old = catalog.get(cid, {})
            catalog[cid] = dict(old, **chat, rank=rank, seen=trace.run_id,
                                changed=old.get("changed", False) or old.get("title") != chat["title"] or rank < old.get("rank", rank))
        persist()
    today = dt.datetime.now(dt.UTC).date().isoformat()
    active_id = None
    context = dict(stage="preflight")
    completed = 0
    failed = 0
    attempted = 0
    consecutive_load_failures = 0
    failures = []
    selected = []
    chat_started = time.monotonic()
    candidate = []
    def capture_candidate(messages):
        nonlocal candidate
        candidate = messages
    def publish(path, cid, title, rows, started=None):
        if markdown_dir is not None and not dry_run:
            metrics = dict(message_stats(rows), duration_ms=round((time.monotonic() - started) * 1000) if started is not None else 0)
            result = publish_markdown(path.with_suffix(".md"), cid, title, markdown_dir, markdown_files, catalog[cid].get("markdown", {}), metrics)
            catalog[cid]["markdown"] = {k: result[k] for k in ("hash", "file", "directory")}
            trace.event("markdown_publication", dict(conversationId=cid, changed=result["changed"], archived_names=len(result["removed"]), markdown_bytes=result["bytes"], **metrics))
            persist()
            return result
    def incomplete(exc):
        if active_id and catalog[active_id].get("pending"):
            catalog[active_id]["error"] = str(exc) or type(exc).__name__
            catalog[active_id]["error_context"] = dict(context, run_id=trace.run_id, observed_messages=len(candidate))
            if candidate and not dry_run:
                partial = out_dir / ".incomplete" / active_id / digest(candidate)
                atomic(partial.with_suffix(".jsonl"), "".join(encoded(r) + "\n" for r in records(candidate, active_id)))
                atomic(partial.with_suffix(".json"), encoded(dict(status="incomplete", reason=str(exc) or type(exc).__name__, run_id=trace.run_id, **context, **message_stats(candidate))) + "\n")
        persist()
    paths = {}
    try:
        markdown_files = markdown_index(markdown_dir) if markdown_dir is not None else {}
        if not dry_run:
            for directory in dict.fromkeys([out_dir, *([markdown_dir] if markdown_dir is not None else [])]):
                directory.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryFile(dir=directory):
                    pass
            atomic(marker, state_key + "\n")
        for path in out_dir.glob("*.jsonl"):
            cid = file_id(path)
            if cid in paths:
                raise ValueError(f"Duplicate canonical backups for {cid}; reconcile before running")
            paths[cid] = path
            rows = read_rows(path, cid)
            catalog.setdefault(cid, dict(title=cid, url=f"https://chatgpt.com/c/{cid}"))
            if path.with_suffix(".md").exists():
                publish(path, cid, rows[0].get("conversation", {}).get("title", catalog[cid]["title"]), rows)
        for cid, chat in catalog.items():
            if cid not in paths or not paths[cid].with_suffix(".md").exists():
                chat.update(checked="", changed=True)
        if not conversations and not discovery_due(discovery, rescan) and not select(catalog, [], name, False, limit, today):
            waiting = [cid for cid,c in catalog.items() if c.get("pending")]
            counts = selection_counts(catalog, [], name, False, limit, today)
            discovery_error = discovery.get("error")
            status = "incomplete" if discovery_error else "no-eligible-conversations"
            trace.finish(dict(status=status, discovery_partial=True, discovery_error=discovery_error, pending=waiting, **counts))
            print(encoded(dict(type="run", status=status, skipped=len(catalog), pending=waiting, **counts, discovery_error=discovery_error)) if output_format == "jsonl" else f"Run status={status} known={len(catalog)} due={counts['due']} cooldown={counts['cooldown']} pending={len(waiting)} discovery_error={discovery_error or 'none'} elapsed={duration(time.monotonic()-trace.started)} logs={trace.events_path}", flush=True)
            return bool(discovery_error)
        async with AsyncExitStack() as pages:
            page = await pages.enter_async_context(owned_page(cdp_url))
            page.backup_trace = trace
            page.backup_context = context
            trace.event("browser", dict(browser_version=getattr(page, "browser_version", "")))
            print("Using automation-owned background tab", file=sys.stderr, flush=True)
            discovery_error = None if conversations else discovery.get("error")
            discovery_source = "cached"
            if not conversations and discovery_due(discovery, rescan):
                discovery_source = "live"
                discovery = dict(attempted=time.time(), attempted_day=today, scan_id=trace.run_id, error="interrupted-discovery", exhaustive=False)
                if not dry_run:
                    atomic(discovery_path, encoded(discovery) + "\n")
                context["stage"] = "discovery"
                await navigate(page, "https://chatgpt.com/")
                await page.evaluate("() => {window.__backupState=chatgptSidebarScraper.createScraperState();}")
                discovery_error = None
                try:
                    await sweep(page, True, -1, scroll_steps, discovered)
                    await sweep(page, True, 1, scroll_steps, discovered)
                    if await page.evaluate('() => /Unable to load history/i.test(document.querySelector(\'nav[aria-label="Chat history"]\')?.innerText||"")'):
                        discovery_error = "sidebar-history-load-error"
                except IncompleteChat as exc:
                    discovery_error = str(exc)
                if not dry_run:
                    atomic(discovery_path, encoded(dict(discovery, error=discovery_error)) + "\n")
            missing = sum(c.get("seen") != discovery.get("scan_id") for c in catalog.values()) if discovery.get("scan_id") else None
            for chat in catalog.values():
                chat["sidebar_status"] = ("observed" if chat.get("seen") == discovery["scan_id"] else "not-observed") if discovery.get("scan_id") else "not-checked"
            trace.event("discovery", dict(known=len(catalog), not_observed=missing, partial=True, source=discovery_source, error=discovery_error))
            print(f"Partial sidebar discovery source={discovery_source}: {len(catalog)} known; unobserved={missing if missing is not None else 'not checked'}; {discovery_error or 'no exhaustive coverage claim'}", file=sys.stderr, flush=True)
            for value in conversations:
                cid = identity(value)
                catalog.setdefault(cid, dict(title=cid, url=value if "://" in value else f"https://chatgpt.com/c/{cid}"))
            persist()
            selected = select(catalog, conversations, name, rescan, limit, today)
            counts = selection_counts(catalog, conversations, name, rescan, limit, today)
            trace.event("selection", dict(counts, skipped=len(catalog)-len(selected)))
            print(f"Selected conversations={len(selected)} " + " ".join(f"{k}={counts[k]}" for k in ("known", "due", "deferred_limit", "cooldown", "not_due", "filtered")), file=sys.stderr, flush=True)
            for position, (cid, chat) in enumerate(selected, 1):
                active_id, candidate = None, []
                context.update(stage="opening-tab", position=position)
                if getattr(page, "url", "") and not getattr(page, "backup_keep_open", False) and await page.evaluate(f"() => ({GENERATION_ACTIVE})"):
                    page.backup_keep_open = True
                if getattr(page, "backup_keep_open", False):
                    last_navigation = getattr(page, "last_navigation", 0)
                    await pages.aclose()
                    page = await pages.enter_async_context(owned_page(cdp_url))
                    page.last_navigation = last_navigation
                    page.backup_trace, page.backup_context = trace, context
                try:
                    active_id = cid
                    candidate = []
                    chat_started = time.monotonic()
                    previous = read_rows(paths[cid], cid) if cid in paths else []
                    incremental = bool(previous) and not rescan and chat.get("prompt_expansion_checked", False)
                    context.update(conversationId=cid, position=position, total=len(selected), stage="opening")
                    trace.event("conversation_start", dict(context, expected_url=chat["url"], previous_messages=len(previous), incremental=incremental))
                    print(f"Scanning ID={cid} ({position}/{len(selected)}) mode={'incremental' if incremental else 'full'} run_elapsed={duration(time.monotonic() - trace.started)}", file=sys.stderr, flush=True)
                    if previous and not rescan and not chat.get("prompt_expansion_checked"):
                        print("  Full scan verifies prompt expansion before prefix reuse", file=sys.stderr, flush=True)
                    chat.update(attempted=time.time(), pending=True, error="interrupted-before-validation")
                    persist()
                    attempted = position
                    await navigate(page, chat["url"], True)
                    consecutive_load_failures = 0
                    await page.evaluate("() => {window.__backupState=chatgptscraper.createScraperState(document);}")
                    page.backup_visible = set()
                    if incremental:
                        context["stage"] = "scroll-down"
                        await page.evaluate(SCROLL, dict(sidebar=False, reset=True, direction=0, edge="bottom"))
                        await asyncio.sleep(1)
                        down = await sweep(page, False, 1, scroll_steps, capture_candidate)
                        if not down["count"]:
                            raise IncompleteChat("Empty tail at bottom; prior backup retained")
                        context["stage"] = "scroll-up"
                        up = await sweep(page, False, -1, scroll_steps, capture_candidate, anchor_previous=previous)
                    else:
                        context["stage"] = "scroll-up"
                        up = await sweep(page, False, -1, scroll_steps, capture_candidate)
                        context["stage"] = "scroll-down"
                        down = await sweep(page, False, 1, scroll_steps, capture_candidate)
                    context["stage"] = "validation"
                    result = await page.evaluate("""() => {const messages=__backupState.messages;
                      const positions=new Map(messages.map((m,i)=>[m.id,i]));
                      return {messages,metadata:__backupState.metadata,orderValid:[...__backupState.successorsById].every(([id,next])=>[...next].every(n=>positions.get(id)<positions.get(n)))};}""")
                    if not result["orderValid"]:
                        raise IncompleteChat("Conflicting observed message ordering")
                    title = result["metadata"]["title"]
                    if title == "ChatGPT Conversation":
                        title = chat["title"]
                    path = paths.get(cid, out_dir / filename(title, cid))
                    anchor = up.get("anchor_id")
                    reused = 0
                    expected_prefix = previous
                    if anchor:
                        reused = next(i for i,m in enumerate(previous) if m["id"] == anchor)
                        result["messages"] = merge_tail(previous, result["messages"], anchor)
                        expected_prefix = previous[:reused+1]
                        trace.event("prefix_reused", dict(context, anchor_id=anchor, reused_messages=reused, captured_messages=up["count"], prefix_assumption=True))
                        print(f"  anchor={anchor} reused={reused:03} captured={up['count']:03}", file=sys.stderr, flush=True)
                    elif up.get("boundary") and down.get("boundary"):
                        reused = full_scan_prefix(previous, result["messages"])
                        if reused:
                            result["messages"] = previous[:reused] + result["messages"]
                            trace.event("prefix_reused", dict(context, anchor_id=result["messages"][reused]["id"], reused_messages=reused, captured_messages=len(result["messages"])-reused, prefix_assumption=True, full_scan=True))
                            print(f"  retained_saved_prefix={reused:03}", file=sys.stderr, flush=True)
                    # Some Work views hydrate the prompt while omitting a saved reply.
                    if result["messages"] and all(m["role"] == "user" for m in result["messages"]):
                        raw_path = RAW_DIR / f"{cid}.json"
                        try:
                            _, native, raw_info = raw_snapshot(raw_path)
                        except (FileNotFoundError, ValueError):
                            native, raw_info = {}, {}
                        if raw_info.get("coverage") in {"branch", "tree"}:
                            if raw_has_reply(native, {m["id"] for m in result["messages"]}):
                                raise IncompleteChat("Rendered prompt-only view omits a reply present in native capture")
                    timestamps = {r["id"]: r["timestamp"] for r in previous if "timestamp" in r}
                    for message in result["messages"]:
                        if message["id"] in timestamps:
                            message.setdefault("timestamp", timestamps[message["id"]])
                    metadata = dict(result["metadata"], title=title, date=(previous[0].get("conversation", {}).get("date") if previous else None) or chat.get("date", result["metadata"]["date"]))
                    if identity(metadata["source"]) != cid:
                        raise IncompleteChat("Scraper metadata belongs to a different conversation")
                    rows = records(result["messages"], cid, metadata)
                    missing_ids = {r["id"] for r in previous}-{r["id"] for r in rows}
                    validation = dict(context, **message_stats(rows), previous_messages=len(previous), missing_previous_ids=len(missing_ids), missing_id_sample=sorted(missing_ids)[:5], order_valid=result["orderValid"], content_hash=digest(rows), previous_content_hash=digest(previous))
                    trace.event("validation_start", validation)
                    validate(rows, expected_prefix, previous)
                    trace.event("validation", validation)
                    markdown = await page.evaluate("({rows,metadata}) => chatgptscraper.messagesToMarkdown(rows,metadata)", dict(rows=rows, metadata=metadata))
                    if await page.evaluate(f"() => ({GENERATION_ACTIVE})"):
                        raise IncompleteChat("Generation started during extraction; deferred without publishing")
                    context["stage"] = "writing"
                    trace.event("write_start", dict(context, markdown_bytes=len(markdown.encode())))
                    changed = False if dry_run else save(path, rows, markdown, title)
                    context["stage"] = "publication"
                    publication = publish(out_dir / filename(title, cid), cid, title, rows, chat_started)
                    coverage = "matched-prefix+rendered-tail" if anchor or reused else "rendered-boundaries"
                    chat.update(title=title, url=metadata["source"], checked=today, changed=False, pending=False, error=None, date=metadata["date"], coverage=coverage, prompt_expansion_checked=True, messages=len(rows), contentHash=digest(rows))
                    chat.pop("error_context", None)
                    persist()  # Commit each chat, so interruption resumes from remaining/oldest chats.
                    completed += 1
                    summary = dict(conversationId=cid, position=position, total=len(selected), status="validated", coverage=coverage, expanded_prompts=up.get("expanded_prompts", 0)+down.get("expanded_prompts", 0), reused_messages=reused, captured_messages=up["count"] if anchor else len(rows)-reused, **message_stats(rows), changed=changed, shared_status="disabled" if markdown_dir is None else "dry-run" if dry_run else "updated" if publication["changed"] else "unchanged", dry_run=dry_run, duration_ms=round((time.monotonic()-chat_started)*1000), markdown_bytes=len(markdown.encode()), jsonl_bytes=sum(len((encoded(r)+"\n").encode()) for r in rows), timestamps=sum("timestamp" in r for r in rows), up=up, down=down)
                    trace.event("conversation", summary)
                    print(encoded(summary) if output_format == "jsonl" else result_line(summary), flush=True)
                except IncompleteChat as exc:
                    failed += 1
                    consecutive_load_failures = consecutive_load_failures + 1 if isinstance(exc, ChatLoadFailure) else 0
                    incomplete(exc)
                    page.backup_keep_open = True
                    remaining = len(selected)-position
                    failure = dict(context, completed=completed, failed=failed, consecutive_load_failures=consecutive_load_failures, pending_count=len(selected)-completed, unattempted=remaining, observed_messages=len(candidate), error=str(exc), duration_ms=round((time.monotonic()-chat_started)*1000))
                    failures.append(failure)
                    trace.event("conversation_incomplete", failure)
                    action = "stopping after repeated load failures" if consecutive_load_failures >= 2 else "continuing" if remaining else "batch finished with pending chats"
                    print(f"Incomplete ID={cid} ({position}/{len(selected)}) stage={context['stage']} reason={exc} completed={completed} failed={failed} unattempted={remaining}; {action}", file=sys.stderr, flush=True)
                    if output_format == "jsonl":
                        print(encoded(dict(type="conversation", status="incomplete", **failure)), flush=True)
                    if consecutive_load_failures >= 2:
                        raise RuntimeError(f"Stopping after {consecutive_load_failures} consecutive conversation load failures; retry later. Latest: {exc}") from exc
            context["stage"] = "closing-tab"
        flagged = [cid for cid,c in catalog.items() if c.get("pending")]
        due_remaining = selection_counts(catalog, [], "", False, len(catalog), today)["due"]
        status = "incomplete" if failed or discovery_error else "partial"
        trace.finish(dict(status=status, conversations=completed, completed=completed, failures=failures, failed=failed, unattempted=0, due_remaining=due_remaining, pending_count=len(selected)-completed, flagged_pending_count=len(flagged), selected=len(selected), discovery_partial=True, discovery_error=discovery_error))
        if output_format == "jsonl":
            print(encoded(dict(type="run", status=status, failures=failures, failed=failed, unattempted=0, due_remaining=due_remaining, sidebar_exhaustive=False, discovery_error=discovery_error, selected=len(selected), completed=completed, pending_count=len(selected)-completed, flagged_pending_count=len(flagged), duration_ms=round((time.monotonic()-trace.started)*1000), skipped=len(catalog)-len(selected), pending=flagged)), flush=True)
        else:
            print(f"Run status={status} completed={completed}/{len(selected)} failed={failed} unattempted=0 due_remaining={due_remaining} pending={len(selected)-completed} flagged_pending={len(flagged)} discovery_error={discovery_error or 'none'} elapsed={duration(time.monotonic()-trace.started)} logs={trace.events_path}", flush=True)
    except BaseException as exc:
        incomplete(exc)
        failure = dict(context, completed=completed, failed=failed, failures=failures, consecutive_load_failures=consecutive_load_failures, due_remaining=selection_counts(catalog, [], "", False, len(catalog), today)["due"], selected=len(selected), pending_count=len(selected)-completed, flagged_pending_count=sum(bool(c.get("pending")) for c in catalog.values()), unattempted=len(selected)-attempted, observed_messages=len(candidate), conversation_duration_ms=round((time.monotonic()-chat_started)*1000))
        trace.exception(exc, **failure)
        trace.finish(dict(status="failed", error_type=type(exc).__name__, error_message=str(exc), **failure))
        print(f'Incomplete ID={active_id or "none"} ({context.get("position", 0)}/{len(selected)}) stage={context["stage"]} completed={completed} failed={failed} pending={failure["pending_count"]} unattempted={failure["unattempted"]} flagged_pending={failure["flagged_pending_count"]} due_remaining={failure["due_remaining"]} elapsed={duration(time.monotonic()-chat_started)} logs={trace.events_path}', file=sys.stderr, flush=True)
        if output_format == "jsonl":
            print(encoded(dict(type="run", status="incomplete", error=str(exc) or type(exc).__name__, pending=[cid for cid,c in catalog.items() if c.get("pending")], **failure)), flush=True)
        raise

    return failed or bool(discovery_error)


@app.command(help=__doc__)
def main(
    conversation: list[str] = typer.Option([], "--conversation", help="Repeatable conversation URL or UUID; bypass daily schedule."),
    name: str = typer.Option("", help="Case-insensitive title substring."),
    rescan: bool = typer.Option(False, help="Full history scan without the anchor shortcut; refresh sidebar, bounded by --limit."),
    limit: int = typer.Option(20, "--limit", "-n", min=1),
    dry_run: bool = typer.Option(False, help="Extract/validate without writing backups or discovery state; logs still written."),
    cdp_url: str = typer.Option("http://localhost:9222"),
    out_dir: Path = typer.Option(Path.home() / "Documents/data/chatgpt"),
    markdown_dir: Path = typer.Option(Path.home() / "Documents/chatgpt", help="Shared Markdown folder, using chatgpt-to-markdown filenames; keep separate from --out-dir."),
    format: str = typer.Option("text", help="text (TSV) or jsonl."),
    scroll_steps: int = typer.Option(300, min=5, help="Maximum steps per scroll direction; exhaustion is incomplete."),
    describe: bool = typer.Option(False, "--describe"),
):
    if describe:
        from inspect import signature
        from typer.main import get_command
        # Derive types from our CLI signature; Typer 0.29 no longer exposes Click's .type.
        types = {"str": "text", "list[str]": "text", "int": "integer", "bool": "boolean", "Path": "path"}
        params = signature(main).parameters
        print(encoded(dict(command="backupchatgpt", parameters=[dict(name=p.name, flags=p.opts+p.secondary_opts, type=types[params[p.name].annotation], multiple=p.multiple, default=str(p.default) if isinstance(p.default, Path) else p.default, help=p.help) for p in get_command(app).params], output="Conversation summaries plus final run record; canonical JSONL preserves scraper messages plus conversation metadata, conversationId and contentHash", coverage="Partial sidebar, current rendered branch only; no timestamp API", sources=[str(SCRAPERS / n) for n in SOURCES])))
        return
    if format not in {"text", "jsonl"}:
        raise typer.BadParameter("--format must be text or jsonl")
    os.umask(0o077)
    for value in conversation:
        identity(value)
    # A single process owns state/output, including custom output directories.
    lock_dir = Path.home() / ".cache/sanand-scripts/backupchatgpt"
    lock_dir.mkdir(parents=True, exist_ok=True)
    with (lock_dir / "run.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if markdown_dir.expanduser().resolve() == out_dir.expanduser().resolve():
                raise ValueError("--markdown-dir must be separate from the canonical --out-dir")
            failed = asyncio.run(run(cdp_url, out_dir.expanduser(), conversation, name, rescan, limit, dry_run, format, scroll_steps, markdown_dir.expanduser()))
        except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
            print(f"backupchatgpt: {exc}", file=sys.stderr, flush=True)
            raise typer.Exit(1) from exc
        if failed:
            raise typer.Exit(1)


raw_app = typer.Typer(add_completion=False)
reconcile_app = typer.Typer(add_completion=False)
EXPORT_SHARD = re.compile(r"conversations(?:-\d+)?\.json")


def export_manifest_warnings(directory: Path, shards: dict[str, Path]) -> Iterator[str]:
    """Check the manifest against the files we will scan, even if its index is stale."""
    try:
        manifest = json.loads((directory / "export_manifest.json").read_bytes())
    except (OSError, ValueError) as exc:
        yield f"Cannot read export_manifest.json: {exc}"
        return

    def compare(label: str, files: list[str]) -> Iterator[str]:
        listed = set(files)
        if len(listed) != len(files):
            yield f"{label} lists duplicate conversation shards"
        if extras := sorted(shards.keys() - listed):
            yield f"Shards on disk unlisted in {label}: {', '.join(extras)}"
        if missing := sorted(listed - shards.keys()):
            yield f"{label} lists shards missing from disk: {', '.join(missing)}"

    try:
        logical = manifest["logical_files"]["conversations.json"]
        files = logical["files"]
        if not isinstance(files, list) or not all(isinstance(f, str) and EXPORT_SHARD.fullmatch(f) for f in files):
            raise ValueError
        yield from compare("logical_files", files)
        if "shard_count" in logical and (type(logical["shard_count"]) is not int or logical["shard_count"] != len(shards)):
            yield f"logical_files shard_count disagrees with the {len(shards)} shards on disk"
    except (KeyError, TypeError, ValueError):
        yield "Invalid conversation index in export_manifest.json"
    if isinstance(manifest, dict) and "export_files" in manifest:
        inventory = manifest["export_files"]
        if not isinstance(inventory, list) or not all(isinstance(f, dict) and isinstance(f.get("path"), str) for f in inventory):
            yield "Invalid export_files inventory in export_manifest.json"
            return
        entries = [f for f in inventory if EXPORT_SHARD.fullmatch(f["path"])]
        yield from compare("export_files", [f["path"] for f in entries])
        for entry in entries:
            if (path := shards.get(entry["path"])) and "size_bytes" in entry and path.stat().st_size != entry["size_bytes"]:
                yield f"export_files size_bytes disagrees with {path.name} on disk"


def export_shards(directory: Path) -> dict[str, Path]:
    return {path.name: path for path in sorted(directory.glob("conversations*.json"))
            if EXPORT_SHARD.fullmatch(path.name) and path.is_file()}


def export_rows(shard: Path) -> Iterator[tuple[str, dict]]:
    try:
        rows = json.loads(shard.read_bytes())
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid JSON in {shard.name}") from exc
    if not isinstance(rows, list):
        raise ValueError(f"Expected a conversation array in {shard.name}")
    for index, row in enumerate(rows, 1):
        if row == {}:  # Official shards may end with an empty object.
            continue
        cid = (row.get("conversation_id") or row.get("id")) if isinstance(row, dict) else None
        if not isinstance(cid, str) or not re.fullmatch(UUID_PATTERN, cid):
            raise ValueError(f"Invalid conversation UUID in {shard.name}, entry {index}")
        yield cid.lower(), row


def backup_notice(message: str, *, warning: bool = True) -> None:
    prefix = "warning[chatcli-backup]: " if warning else "Backup: "
    print(prefix + " ".join(message.splitlines()), file=sys.stderr, flush=True)


def audit_backup_export(directory: Path, index: dict, planned: set, previous: dict, current: dict,
                        render, dry_run: bool, verbose: bool, emit) -> dict[str, float]:
    """Check official export UUIDs and restore only conversations with no Markdown owner."""
    shards = export_shards(directory)
    extract = f"Extract the ChatGPT export into {shlex.quote(str(directory))}, then run `chatcli backup`."
    refresh = f"Request a fresh ChatGPT data export. Copy the emailed link and run `chatgpt-export`. {extract}"
    manifest = directory / "export_manifest.json"
    if not shards and not manifest.exists():
        if directory.resolve() == MARKDOWN_DIR.resolve():
            backup_notice(f"No local ChatGPT export for a coverage check. {refresh}")
        return {}

    cached = current["export"] = {}
    owners = {owner for owner in index.values() if owner} | planned
    sources = defaultdict(list)
    if manifest.exists():
        for warning in export_manifest_warnings(directory, shards):
            backup_notice(f"{warning}. {extract}")
    for shard in shards.values():
        try:
            ids = cached_file(shard, previous.get("export", {}), cached,
                              lambda path: [cid for cid, _ in export_rows(path)])
        except (OSError, ValueError) as exc:
            backup_notice(f"Cannot check {shard}: {exc}. {extract}")
            continue
        for cid in ids:
            sources[cid].append(shard)

    restored = {}
    missing = sources.keys() - owners
    by_shard = defaultdict(set)
    for cid in missing:
        if len(sources[cid]) == 1:
            by_shard[sources[cid][0]].add(cid)
    assets = None
    for shard, wanted in by_shard.items():
        try:
            for cid, conversation in export_rows(shard):
                if cid not in wanted:
                    continue
                if file_stamp(shard) != cached[shard.name][0]:
                    raise ValueError("shard changed during reconciliation")
                try:
                    source_time = parse_unix_seconds(conversation.get("update_time") or conversation.get("create_time"))
                    if not source_time or not isinstance(conversation.get("mapping"), dict) or conversation.get("is_temporary_chat"):
                        raise ValueError("no dated, durable conversation tree")
                    if assets is None:
                        names = directory / "conversation_asset_file_names.json"
                        assets = dict(assetNames=json.loads(names.read_bytes()) if names.is_file() else {},
                                      assetFiles={p.stem: p.name for p in directory.glob("*.dat") if p.is_file()})
                    title = conversation.get("title")
                    title = title if isinstance(title, str) and title.strip() else cid
                    payload = dict(conversation=dict(conversation, conversation_id=cid, title=title), assets=assets)
                    rendered = render(encoded(payload).encode(), False, export=True)
                    if markdown_owner(rendered) != cid:
                        raise ValueError("rendered Markdown identity mismatch")
                    file = publish_markdown(rendered, cid, title, directory, index, {}, dry_run=True)["file"]
                    target = directory / file
                    if not dry_run:
                        atomic(target, rendered.read_bytes(), create_only=True)
                    index[target] = cid  # Also reserve names in a dry run.
                    emit(dict(conversationId=cid, status="would-create" if dry_run else "created",
                              sourceType="official-export", file=file), title, source_time)
                    restored[cid] = source_time
                except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                    backup_notice(f"Export chat {cid} from {shard.name} could not be restored: {exc}. "
                                  f"Open https://chatgpt.com/c/{cid} in Edge, then run `chatcli backup`.")
        except (OSError, ValueError) as exc:
            backup_notice(f"Cannot read {shard}: {exc}. {extract}")

    if leftovers := missing - restored.keys():
        reconcile = "chatcli reconcile-export"
        if directory.resolve() != MARKDOWN_DIR.resolve():
            reconcile += f" --markdown-dir {shlex.quote(str(directory))}"
        backup_notice(f"{len(leftovers)} exported chats still lack Markdown. "
                      f"Run `{reconcile}` for their IDs and source shards.")
    if verbose or cached != previous.get("export") or restored:
        verb = "would restore" if dry_run else "restored"
        backup_notice(f"Checked {len(sources)} export IDs across {len(cached)} readable shards. "
                      f"Backup {verb} {len(restored)}, with {len(missing - restored.keys())} unmatched after recovery.",
                      warning=False)
    if cached and (age := (time.time() - max(entry[0][3] for entry in cached.values()) / 1e9) / 86400) >= EXPORT_MAX_AGE_DAYS:
        backup_notice(f"The latest local ChatGPT export files are {int(age)} days old. {refresh}")
    return restored


@reconcile_app.command()
def reconcile_export(
    export_dir: Path | None = typer.Option(None, help="Extracted official export directory. Defaults to --markdown-dir."),
    markdown_dir: Path = typer.Option(Path.home() / "Documents/chatgpt", help="Existing Markdown archive directory."),
    format: str = typer.Option("text", help="Output format: text (UUID, title, shard as TSV) or jsonl."),
):
    """List official export conversations missing from the Markdown archive.

    The scan is read-only. It includes every conversation shard on disk and
    reports manifest discrepancies and a summary on stderr.

    Examples:
      chatcli reconcile-export
      chatcli reconcile-export --export-dir ~/Downloads/chatgpt-export
      chatcli reconcile-export --format jsonl | jaq -r '.title'
    """
    if format not in {"text", "jsonl"}:
        raise typer.BadParameter("--format must be text or jsonl")
    markdown_dir = markdown_dir.expanduser()
    export_dir = export_dir.expanduser() if export_dir else markdown_dir
    try:
        shards = export_shards(export_dir)
        if not shards:
            raise ValueError(f"No official conversation shards found in {export_dir}")
        if not markdown_dir.is_dir():
            raise ValueError(f"Markdown archive directory is missing: {markdown_dir}")
        for warning in export_manifest_warnings(export_dir, shards):
            typer.echo(f"warning[chatcli-reconcile-export]: {warning}", err=True)
        typer.echo(f"Comparing {len(shards)} export shards with Markdown ownership.", err=True)
        owners = set(markdown_index(markdown_dir).values()) - {None}
        seen = set()
        for shard in shards.values():
            for cid, row in export_rows(shard):
                seen.add(cid)
                if cid not in owners:
                    title = row.get("title") if isinstance(row.get("title"), str) else ""
                    if format == "jsonl":
                        typer.echo(encoded(dict(id=cid, title=title, shard=shard.name)))
                    else:
                        title = re.sub(r"[\x00-\x1f\x7f-\x9f]+", " ", title)
                        typer.echo(f"{cid}\t{title}\t{shard.name}")
        typer.echo(f"{len(seen)} export UUIDs, {len(owners)} Markdown UUIDs, {len(seen - owners)} unmatched export UUIDs.", err=True)
    except (OSError, ValueError) as exc:
        typer.echo(f"error[chatcli-reconcile-export]: {exc}", err=True)
        raise typer.Exit(1) from exc


@raw_app.command()
def backup_raw(
    raw_dir: Path = typer.Option(RAW_DIR, help="Local extension capture directory."),
    markdown_dir: Path = typer.Option(MARKDOWN_DIR, help="Markdown publication and local export directory."),
    dry_run: bool = typer.Option(False, help="Show proposed changes without publishing."),
    format: str = typer.Option("text", help="Output format: text (TSV) or jsonl."),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show each chat’s status, ID, UTC update, title, and any action needed."),
    sync: bool = typer.Option(False, "--sync", help="After the local scan, refresh pending conversations in background Edge on localhost:9222."),
    limit: int = typer.Option(10, "--limit", "-n", min=1, help="Maximum pending conversations to visit with --sync, newest first."),
    reconvert: bool = typer.Option(False, "--reconvert", help="Re-render same-version native Markdown only when it exactly matches the old converter; archive prior bytes."),
):
    """Update Markdown from local ChatGPT captures and repair gaps from nearby export shards.

    Examples:
      chatcli backup --sync --limit 10
      chatcli backup --sync --dry-run
      chatcli backup --verbose --format jsonl | jaq .
      chatcli backup --markdown-dir /tmp/chatgpt-preview
      chatcli backup --reconvert --dry-run
    """
    if format not in {"text", "jsonl"}:
        raise typer.BadParameter("--format must be text or jsonl")
    os.umask(0o077)
    try:
        raw_dir, markdown_dir = raw_dir.expanduser(), markdown_dir.expanduser()
        lock_dir = Path.home() / ".cache/sanand-scripts/backupchatgpt"
        scope = digest([str(raw_dir.resolve()), str(markdown_dir.resolve())])
        cache_path = lock_dir / f"raw-{scope}.json"
        options = dict(verbose=verbose, cache_path=cache_path, sync=sync, limit=limit, reconvert=reconvert)
        if dry_run:
            failed = raw_backup(raw_dir, markdown_dir, True, format, **options)
        else:
            lock_dir.mkdir(parents=True, exist_ok=True)
            with (lock_dir / "run.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                failed = raw_backup(raw_dir, markdown_dir, False, format, **options)
    except (OSError, ValueError, RuntimeError, WebSocketException) as exc:
        print(f"error[chatcli-backup]: {exc}", file=sys.stderr)
        raise typer.Exit(1) from exc
    if failed:
        raise typer.Exit(1)


if __name__ == "__main__":
    if sys.argv[1:2] == ["raw"]:
        raw_app(args=sys.argv[2:], prog_name="chatcli backup")
    elif sys.argv[1:2] == ["reconcile-export"]:
        reconcile_app(args=sys.argv[2:], prog_name="chatcli reconcile-export")
    else:
        app()
