#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["typer>=0.12", "zstandard>=0.25; python_version < '3.14'"]
# ///

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import re
import sqlite3
import sys
from collections.abc import Iterable
from enum import StrEnum
from pathlib import Path
from stat import S_ISREG
from typing import Any, Protocol
from urllib.parse import unquote, urlparse

import typer

try:
    from compression import zstd  # Python 3.14+
except ImportError:
    import zstandard as zstd

TS_MIN = "0001-01-01T00:00:00.000Z"
TS_MAX = "9999-12-31T23:59:59.999Z"
LOCAL_COMMAND_RE = re.compile(r"<command-name>/|^<local-command-stdout>", re.IGNORECASE)
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
PASTED_CONTENT_RE = re.compile(
    r'<pasted_content\s+id="([^"]+)">\n?(.*?)\n?</pasted_content(?:\s+id="\1")?>',
    re.DOTALL,
)
CLAUDE_INTERNAL_QUEUE_PREFIXES = ("<task-notification>", "<agent-message", "<event ")
COPILOT_INJECTED_USER_PREFIXES = ("<skill-context", "<system_notification>")


@dataclasses.dataclass
class Stats:
    files_scanned: int = 0
    files_empty: int = 0
    read_errors: int = 0
    invalid_json_lines: int = 0
    events_scanned: int = 0
    events_matched: int = 0
    db_sessions_scanned: int = 0
    db_turns_scanned: int = 0


@dataclasses.dataclass(frozen=True)
class SourcePos:
    file_path: str
    line_no: int


@dataclasses.dataclass(frozen=True)
class SessionEvent:
    session_id: str
    timestamp: str
    source: SourcePos
    raw: dict[str, Any]


@dataclasses.dataclass
class SessionSummary:
    session_id: str
    cwd: str = ""
    start_ts: str | None = None
    end_ts: str | None = None
    first_prompt: str = ""
    search_preview: str = ""
    files_count: int = 0
    source_kind: str = ""


@dataclasses.dataclass(frozen=True)
class SearchPattern:
    pattern: str
    regex: re.Pattern[str] | None = None
    needle: str = ""

    def search(self, text: str) -> bool:
        if self.regex is not None:
            return bool(self.regex.search(text))
        return self.needle in text.casefold()


def parse_iso8601(ts: Any) -> dt.datetime | None:
    if not isinstance(ts, str) or not ts:
        return None
    try:
        if ts.endswith("Z"):
            ts = ts[:-1] + "+00:00"
        return dt.datetime.fromisoformat(ts)
    except Exception:
        return None


def ts_key(ts: Any) -> tuple[int, str]:
    parsed = parse_iso8601(ts)
    if parsed is None:
        return (1, TS_MAX)
    return (0, parsed.isoformat())


def in_time_range(ts: str | None, since: str, until: str) -> bool:
    if ts is None:
        return False
    return ts_key(since) <= ts_key(ts) <= ts_key(until)


def json_pretty(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)


def indent_block(text: str, indent: str = "    ") -> str:
    return indent + text.replace("\n", "\n" + indent) + "\n"


def truncate_middle(text: str, max_chars: int) -> str:
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    half = max_chars // 2
    return text[:half] + "...truncated..." + text[-half:]


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def looks_like_local_command(text: str) -> bool:
    return bool(LOCAL_COMMAND_RE.search(text.strip()))


def is_warmup(text: str) -> bool:
    return text.strip().lower() == "warmup"


def md_heading(level: int, title: str) -> str:
    return "\n\n" + ("#" * level) + " " + title + "\n\n"


def md_code(lang: str, body: str) -> str:
    return f"```{lang}\n{body.rstrip()}\n```\n"


class Details(StrEnum):
    OPEN = "open"
    CLOSED = "closed"
    NONE = "none"


def md_details(summary: str, body: str, *, details: Details) -> str:
    if details is Details.NONE:
        return ""
    open_attr = " open" if details is Details.OPEN else ""
    payload = body.rstrip()
    if payload:
        payload += "\n\n"
    return f"\n\n<details{open_attr}><summary><strong>{summary}</strong></summary>\n\n{payload}</details>"


class Colors:
    def __init__(self) -> None:
        self.enabled = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
        self.reset = "\033[0m" if self.enabled else ""
        self.header = "\033[1;36m" if self.enabled else ""
        self.time = "\033[2;37m" if self.enabled else ""
        self.cwd = "\033[0;34m" if self.enabled else ""
        self.prompt = "\033[0m" if self.enabled else ""
        self.meta = "\033[2;90m" if self.enabled else ""

    def wrap(self, style: str, text: str) -> str:
        if not self.enabled:
            return text
        return f"{style}{text}{self.reset}"


def read_jsonl(
    path: Path, *, strict: bool, stats: Stats
) -> list[tuple[int, dict[str, Any]]]:
    rows: list[tuple[int, dict[str, Any]]] = []
    try:
        with (zstd.open if path.suffix == ".zst" else open)(
            path, "rt", encoding="utf-8"
        ) as handle:
            for line_no, line in enumerate(handle, start=1):
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    stats.invalid_json_lines += 1
                    if strict:
                        raise
                    continue
                if not isinstance(obj, dict):
                    stats.invalid_json_lines += 1
                    if strict:
                        raise ValueError(f"Non-object JSON on {path}:{line_no}")
                    continue
                rows.append((line_no, obj))
    except Exception:
        stats.read_errors += 1
        if strict:
            raise
    return rows


class Backend(Protocol):
    name: str
    default_root: Path

    def list_sessions(
        self,
        *,
        root: Path,
        strict: bool,
        cwd_filter: str,
        since: str,
        until: str,
        limit: int,
        max_chars: int,
        include_empty: bool,
        width: int,
        allow_warmup: bool,
        allow_local_commands: bool,
        search_re: SearchPattern | None,
    ) -> tuple[list[SessionSummary], Stats]: ...

    def stream_sessions(
        self,
        *,
        root: Path,
        strict: bool,
        cwd_filter: str,
        since: str,
        until: str,
        limit: int,
        max_chars: int,
        include_empty: bool,
        width: int,
        allow_warmup: bool,
        allow_local_commands: bool,
        search_re: SearchPattern | None,
    ) -> tuple[Iterable[SessionSummary], Stats]: ...

    def resolve_session(
        self, *, root: Path, strict: bool, session_id: str
    ) -> tuple[list[str], Stats]: ...

    def collect_events(
        self, *, root: Path, strict: bool, session_id: str
    ) -> tuple[list[SessionEvent], Stats]: ...

    def render_markdown(
        self,
        *,
        session_id: str,
        events: list[SessionEvent],
        include_meta: bool,
        details: Details,
        kind_filter: frozenset[str],
    ) -> str: ...


def _session_header(events: list[SessionEvent], session_id: str, cwd: str = "") -> str:
    start_ts: str | None = None
    end_ts: str | None = None
    files = sorted({event.source.file_path for event in events})
    for event in events:
        ts = event.raw.get("timestamp") or event.raw.get("created_at")
        if isinstance(ts, str):
            if start_ts is None or ts_key(ts) < ts_key(start_ts):
                start_ts = ts
            if end_ts is None or ts_key(ts) > ts_key(end_ts):
                end_ts = ts
    parts = [f"# {session_id}\n"]
    if cwd:
        parts.append(f"\n**cwd:** `{cwd}`\n")
    if start_ts is not None or end_ts is not None:
        parts.append(f"\n**when:** `{start_ts or ''}` .. `{end_ts or ''}`\n")
    parts.append("\n**files:**\n")
    for path in files:
        parts.append(f"- `{path}`\n")
    return "".join(parts)


def _normalize_kind(kind: str) -> str:
    return kind.strip().lower()


def _parse_kind_filters(values: list[str] | None) -> frozenset[str]:
    if not values:
        return frozenset()
    kinds: set[str] = set()
    for value in values:
        for item in value.split(","):
            normalized = _normalize_kind(item)
            if normalized:
                kinds.add(normalized)
    return frozenset(kinds)


def _unwrap_pasted_content(text: str) -> str:
    return PASTED_CONTENT_RE.sub(r"\2", text)


def _claude_queued_prompt_text(raw: dict[str, Any]) -> str:
    if raw.get("type") != "attachment" or raw.get("isSidechain") is True:
        return ""
    attachment = raw.get("attachment")
    if not isinstance(attachment, dict) or attachment.get("type") != "queued_command":
        return ""
    if attachment.get("commandMode") not in (None, "prompt"):
        return ""
    origin = attachment.get("origin")
    if isinstance(origin, dict):
        if origin.get("kind") not in (None, "human"):
            return ""
    elif origin not in (None, "human"):
        return ""
    prompt = attachment.get("prompt")
    if not isinstance(prompt, str):
        return ""
    text = _unwrap_pasted_content(prompt).strip()
    if not text or text.startswith(CLAUDE_INTERNAL_QUEUE_PREFIXES):
        return ""
    return text


def _event_kind(raw: dict[str, Any]) -> str:
    raw_type = raw.get("type")
    if not isinstance(raw_type, str) or not raw_type:
        return "unknown"
    if _claude_queued_prompt_text(raw):
        return "user"
    if raw_type in {"user", "assistant", "system"}:
        return raw_type
    if raw_type == "USER_INPUT":
        return "user"
    if raw_type == "PLANNER_RESPONSE":
        return "assistant"
    if raw_type == "GENERIC":
        return "tool"
    if raw_type == "SYSTEM_MESSAGE":
        return "system"
    if raw_type == "ERROR_MESSAGE":
        return "error"
    if raw_type == "CHECKPOINT":
        return "checkpoint"
    if raw_type in {"CONVERSATION_HISTORY", "SESSION_META"}:
        return "session"
    if raw_type in {"session.start", "session_meta"}:
        return "session"
    if raw_type == "turn_context":
        return "context"
    if raw_type in {"tool.execution_start", "tool.execution_complete"}:
        return "tool"
    if raw_type == "event_msg":
        payload = raw.get("payload")
        payload_type = payload.get("type") if isinstance(payload, dict) else None
        if payload_type == "user_message":
            return "user"
        if payload_type == "agent_message":
            return "assistant"
        if payload_type == "agent_reasoning":
            return "reasoning"
        if isinstance(payload_type, str) and payload_type:
            return _normalize_kind(payload_type)
        return "event"
    if raw_type == "response_item":
        payload = raw.get("payload")
        payload_type = payload.get("type") if isinstance(payload, dict) else None
        if payload_type == "message" and isinstance(payload, dict):
            role = payload.get("role")
            if isinstance(role, str) and role:
                return _normalize_kind(role)
        if payload_type == "agent_message":
            return "assistant"
        if payload_type in {
            "function_call",
            "custom_tool_call",
            "function_call_output",
            "custom_tool_call_output",
        }:
            return "tool"
        if isinstance(payload_type, str) and payload_type:
            return _normalize_kind(payload_type)
        return "response"
    if "." in raw_type:
        return _normalize_kind(raw_type.split(".", 1)[0])
    return _normalize_kind(raw_type)


def _matches_kind(event: SessionEvent, kind_filter: frozenset[str]) -> bool:
    return not kind_filter or _event_kind(event.raw) in kind_filter


def _parse_search_pattern(search: str) -> SearchPattern | None:
    if not search:
        return None
    if search.startswith("/"):
        closing = search.rfind("/")
        if closing <= 0:
            raise re.error("missing closing '/' in regex search")
        flags_text = search[closing + 1 :]
        if set(flags_text) - {"i"}:
            raise re.error(f"unsupported regex flags: {flags_text}")
        flags = re.IGNORECASE if "i" in flags_text else 0
        return SearchPattern(pattern=search, regex=re.compile(search[1:closing], flags=flags))
    return SearchPattern(pattern=search, needle=search.casefold())


def _search_text_matches(text: str, search_re: SearchPattern | None) -> bool:
    return search_re is None or search_re.search(text)


def _search_value_matches(value: Any, search_re: SearchPattern | None) -> bool:
    if search_re is None:
        return True
    if isinstance(value, str):
        return _search_text_matches(value, search_re)
    if isinstance(value, dict):
        return any(_search_value_matches(item, search_re) for item in value.values())
    if isinstance(value, list):
        return any(_search_value_matches(item, search_re) for item in value)
    if value is None:
        return False
    return _search_text_matches(str(value), search_re)


def _search_event_matches(raw: dict[str, Any], search_re: SearchPattern | None) -> bool:
    return _search_value_matches(raw, search_re)


def _merge_stats(total: Stats, part: Stats) -> None:
    for field in dataclasses.fields(Stats):
        setattr(total, field.name, getattr(total, field.name) + getattr(part, field.name))


def _truncate_search_line(text: str, width: int) -> str:
    if width <= 0:
        return ""
    if len(text) <= width:
        return text
    if width <= 3:
        return "." * width
    return text[: width - 3] + "..."


def _search_preview_width(width: int) -> int:
    return max(1, width - 4)


def _extract_matching_lines(value: Any, search_re: SearchPattern | None, width: int) -> list[str]:
    if search_re is None:
        return []
    if isinstance(value, str):
        matches: list[str] = []
        for line in value.splitlines() or [value]:
            if _search_text_matches(line, search_re):
                matches.append(_truncate_search_line(line, _search_preview_width(width)))
        return matches
    if isinstance(value, dict):
        matches: list[str] = []
        for item in value.values():
            matches.extend(_extract_matching_lines(item, search_re, width))
        return matches
    if isinstance(value, list):
        matches: list[str] = []
        for item in value:
            matches.extend(_extract_matching_lines(item, search_re, width))
        return matches
    if value is None:
        return []
    return _extract_matching_lines(str(value), search_re, width)


def _append_search_preview(summary: SessionSummary, lines: list[str]) -> None:
    if not lines:
        return
    seen = getattr(summary, "_search_preview_seen", None)
    if seen is None:
        seen = set()
        summary._search_preview_seen = seen
    preview_lines = summary.search_preview.splitlines() if summary.search_preview else []
    for line in lines:
        if line in seen:
            continue
        seen.add(line)
        preview_lines.append(line)
    summary.search_preview = "\n".join(preview_lines)


def _can_stream_ls(
    *, cwd_filter: str, since: str, until: str, search_re: SearchPattern | None
) -> bool:
    del search_re
    return not cwd_filter and since == TS_MIN and until == TS_MAX


def _print_summary(summary: SessionSummary, colors: Colors) -> None:
    header = colors.wrap(colors.header, f"# {summary.session_id}")
    suffix = f" [{summary.source_kind}]" if summary.source_kind else ""
    body = summary.search_preview or summary.first_prompt
    print(header + suffix + " " + colors.wrap(colors.time, summary.end_ts or ""), flush=True)
    print(colors.wrap(colors.cwd, indent_block(summary.cwd).rstrip()), flush=True)
    print(colors.wrap(colors.prompt, indent_block(body).rstrip()), flush=True)
    print(
        colors.wrap(colors.meta, indent_block(f"files: {summary.files_count}").rstrip()),
        flush=True,
    )
    print(flush=True)


class ClaudeBackend:
    name = "claude"
    default_root = Path("~/.claude/projects").expanduser()

    def _iter_files(
        self, root: Path, stats: Stats, *, recent_first: bool = False
    ) -> Iterable[Path]:
        if not root.exists():
            return []
        files: list[tuple[int, Path]] = []
        for project_dir in sorted(entry for entry in root.iterdir() if entry.is_dir()):
            for path in project_dir.rglob("*.jsonl"):
                try:
                    info = path.stat()
                except OSError:
                    continue
                if not S_ISREG(info.st_mode):
                    continue
                stats.files_scanned += 1
                if info.st_size == 0:
                    stats.files_empty += 1
                    continue
                files.append((-info.st_mtime_ns, path))
        if recent_first:
            # UUID filenames carry no date. Use mtimes to start streaming without reading every log.
            files.sort()
        return [path for _, path in files]

    def _normalize_text(self, content: Any) -> str:
        if content is None:
            return ""
        if isinstance(content, str):
            return _unwrap_pasted_content(content)
        if isinstance(content, list):
            return _unwrap_pasted_content(
                "\n\n".join(
                    item.get("text", "")
                    for item in content
                    if isinstance(item, dict)
                    and item.get("type") == "text"
                    and item.get("text")
                )
            )
        return ""

    def _first_prompt(
        self,
        event: dict[str, Any],
        *,
        allow_warmup: bool,
        allow_local_commands: bool,
    ) -> str:
        queued = _claude_queued_prompt_text(event)
        if queued:
            text = queued
        else:
            if (
                event.get("type") != "user"
                or event.get("isMeta") is True
                or event.get("isSidechain") is True
            ):
                return ""
            message = event.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            text = self._normalize_text(content).strip()
        if not text:
            return ""
        if (not allow_warmup) and is_warmup(text):
            return ""
        if (not allow_local_commands) and looks_like_local_command(text):
            return ""
        return text

    def _file_mentions_session(self, path: Path, session_id: str) -> bool:
        needle = session_id.encode("utf-8")
        overlap = len(needle)
        tail = b""
        try:
            with path.open("rb") as handle:
                while chunk := handle.read(262144):
                    if needle in (tail + chunk):
                        return True
                    tail = chunk[-overlap:]
        except OSError:
            return False
        return False

    def _stat_jsonl(self, path: Path, stats: Stats) -> os.stat_result | None:
        try:
            info = path.stat()
        except OSError:
            return None
        if not S_ISREG(info.st_mode):
            return None
        stats.files_scanned += 1
        if info.st_size == 0:
            stats.files_empty += 1
            return None
        return info

    def _session_files(
        self, root: Path, session_id: str, *, strict: bool, stats: Stats
    ) -> list[Path]:
        if not root.exists():
            return []
        matched_projects: list[Path] = []
        for entry in sorted(root.iterdir()):
            if not entry.is_dir():
                continue
            if (entry / f"{session_id}.jsonl").is_file() or (entry / session_id).is_dir():
                matched_projects.append(entry)
        if matched_projects:
            candidates: list[Path] = []
            seen: set[Path] = set()
            for project_dir in matched_projects:
                direct = project_dir / f"{session_id}.jsonl"
                if direct not in seen and self._stat_jsonl(direct, stats) is not None:
                    seen.add(direct)
                    candidates.append(direct)
                sub_dir = project_dir / session_id
                if sub_dir.is_dir():
                    for sub_path in sorted(sub_dir.rglob("*.jsonl")):
                        if sub_path not in seen and self._stat_jsonl(sub_path, stats) is not None:
                            seen.add(sub_path)
                            candidates.append(sub_path)
                for other in sorted(project_dir.glob("agent-*.jsonl")):
                    if other in seen:
                        continue
                    if self._stat_jsonl(other, stats) is None:
                        continue
                    if strict or self._file_mentions_session(other, session_id):
                        seen.add(other)
                        candidates.append(other)
            if candidates:
                return candidates
        return [
            path
            for path in self._iter_files(root, stats)
            if strict or self._file_mentions_session(path, session_id)
        ]

    def _tail_end_ts(self, path: Path, size: int) -> str | None:
        chunk_size = 65536
        offset = size
        carry = b""
        while offset > 0:
            read_from = max(0, offset - chunk_size)
            try:
                with path.open("rb") as handle:
                    handle.seek(read_from)
                    data = handle.read(offset - read_from) + carry
            except OSError:
                return None
            lines = data.splitlines()
            if read_from > 0 and lines:
                carry = lines[0]
                lines = lines[1:]
            else:
                carry = b""
            best: str | None = None
            for raw_line in reversed(lines):
                if b'"timestamp"' not in raw_line:
                    continue
                try:
                    obj = json.loads(raw_line.decode("utf-8"))
                except Exception:
                    continue
                if isinstance(obj, dict) and isinstance(obj.get("timestamp"), str):
                    ts = obj["timestamp"]
                    if best is None or ts_key(ts) > ts_key(best):
                        best = ts
            if best is not None:
                return best
            offset = read_from
        return None

    def _accumulate_session_event(
        self,
        sessions: dict[str, SessionSummary],
        file_sessions: set[str],
        path_str: str,
        event: dict[str, Any],
        *,
        allow_warmup: bool,
        allow_local_commands: bool,
        search_re: SearchPattern | None,
        width: int,
    ) -> None:
        sid = event.get("sessionId")
        if not isinstance(sid, str) or not sid:
            return
        session = sessions.setdefault(
            sid, SessionSummary(session_id=sid, source_kind="jsonl")
        )
        files = getattr(session, "_files", None)
        if files is None:
            files = set()
            session._files = files
        if path_str not in files:
            files.add(path_str)
            session.files_count += 1
        file_sessions.add(sid)
        cwd = event.get("cwd")
        if isinstance(cwd, str) and cwd and not session.cwd:
            session.cwd = cwd
        ts = event.get("timestamp")
        if isinstance(ts, str):
            if session.start_ts is None or ts_key(ts) < ts_key(session.start_ts):
                session.start_ts = ts
            if session.end_ts is None or ts_key(ts) > ts_key(session.end_ts):
                session.end_ts = ts
        if not session.first_prompt:
            session.first_prompt = self._first_prompt(
                event,
                allow_warmup=allow_warmup,
                allow_local_commands=allow_local_commands,
            )
        if search_re is not None and _search_event_matches(event, search_re):
            session._search_matched = True
            _append_search_preview(
                session, _extract_matching_lines(event, search_re, width)
            )

    def _scan_file_summary(
        self,
        path: Path,
        sessions: dict[str, SessionSummary],
        *,
        strict: bool,
        stats: Stats,
        since: str,
        until: str,
        allow_warmup: bool,
        allow_local_commands: bool,
        search_re: SearchPattern | None,
        width: int,
    ) -> set[str]:
        file_sessions: set[str] = set()
        path_str = str(path)
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        has_time_filter = since != TS_MIN or until != TS_MAX
        # Fast path for large logs without regex search: read head metadata + tail timestamp
        # instead of json.loads()-ing megabytes of middle tool outputs and API blobs.
        can_fast_head_tail = (not strict) and search_re is None and size > 65536
        can_prefilter_substr = (
            (not strict)
            and search_re is not None
            and search_re.regex is None
            and "\\" not in search_re.needle
        )
        if can_fast_head_tail:
            head_sid = ""
            head_cwd = ""
            head_start: str | None = None
            head_end: str | None = None
            head_prompt = ""
            is_sidechain_file = path.name.startswith("agent-") or path.parent.name == "subagents"
            try:
                with path.open("rt", encoding="utf-8") as handle:
                    for raw_line in handle:
                        line = raw_line.strip()
                        if not line:
                            continue
                        stats.events_scanned += 1
                        if head_sid and head_cwd and head_start and (head_prompt or is_sidechain_file):
                            break
                        if (
                            head_sid
                            and head_cwd
                            and head_start
                            and '"user"' not in line
                            and '"queued_command"' not in line
                        ):
                            continue
                        try:
                            obj = json.loads(line)
                        except Exception:
                            stats.invalid_json_lines += 1
                            continue
                        if not isinstance(obj, dict):
                            stats.invalid_json_lines += 1
                            continue
                        sid = obj.get("sessionId")
                        if isinstance(sid, str) and sid and not head_sid:
                            head_sid = sid
                        cwd = obj.get("cwd")
                        if isinstance(cwd, str) and cwd and not head_cwd:
                            head_cwd = cwd
                        ts = obj.get("timestamp")
                        if isinstance(ts, str):
                            if head_start is None or ts_key(ts) < ts_key(head_start):
                                head_start = ts
                            if head_end is None or ts_key(ts) > ts_key(head_end):
                                head_end = ts
                        if not head_prompt:
                            head_prompt = self._first_prompt(
                                obj,
                                allow_warmup=allow_warmup,
                                allow_local_commands=allow_local_commands,
                            )
            except OSError:
                stats.read_errors += 1
                return file_sessions
            tail_ts = self._tail_end_ts(path, size)
            if tail_ts is not None and (head_end is None or ts_key(tail_ts) > ts_key(head_end)):
                head_end = tail_ts
            if head_sid:
                if has_time_filter:
                    if head_end is None or ts_key(head_end) < ts_key(since):
                        return file_sessions
                    if head_start is not None and ts_key(head_start) > ts_key(until):
                        return file_sessions
                    if not (
                        head_start is not None
                        and ts_key(since) <= ts_key(head_start)
                        and ts_key(head_end) <= ts_key(until)
                    ):
                        can_fast_head_tail = False
                if can_fast_head_tail:
                    session = sessions.setdefault(
                        head_sid, SessionSummary(session_id=head_sid, source_kind="jsonl")
                    )
                    files = getattr(session, "_files", None)
                    if files is None:
                        files = set()
                        session._files = files
                    if path_str not in files:
                        files.add(path_str)
                        session.files_count += 1
                    file_sessions.add(head_sid)
                    if head_cwd and not session.cwd:
                        session.cwd = head_cwd
                    if head_start is not None and (
                        session.start_ts is None or ts_key(head_start) < ts_key(session.start_ts)
                    ):
                        session.start_ts = head_start
                    if head_end is not None and (
                        session.end_ts is None or ts_key(head_end) > ts_key(session.end_ts)
                    ):
                        session.end_ts = head_end
                    if head_prompt and not session.first_prompt:
                        session.first_prompt = head_prompt
                    return file_sessions

        if can_prefilter_substr and search_re is not None and not has_time_filter:
            needle = search_re.needle
            have_meta = False
            tail_ts = self._tail_end_ts(path, size) if size > 65536 else None
            try:
                with path.open("rt", encoding="utf-8") as handle:
                    for raw_line in handle:
                        line = raw_line.strip()
                        if not line:
                            continue
                        stats.events_scanned += 1
                        if (
                            have_meta
                            and tail_ts is not None
                            and needle not in line.casefold()
                            and "\\u" not in line
                        ):
                            continue
                        try:
                            event = json.loads(line)
                        except Exception:
                            stats.invalid_json_lines += 1
                            continue
                        if not isinstance(event, dict):
                            stats.invalid_json_lines += 1
                            continue
                        self._accumulate_session_event(
                            sessions,
                            file_sessions,
                            path_str,
                            event,
                            allow_warmup=allow_warmup,
                            allow_local_commands=allow_local_commands,
                            search_re=search_re,
                            width=width,
                        )
                        sid = event.get("sessionId")
                        if isinstance(sid, str) and sid in sessions:
                            s = sessions[sid]
                            if s.cwd and s.start_ts and s.first_prompt:
                                have_meta = True
            except OSError:
                stats.read_errors += 1
                return file_sessions
            if tail_ts is not None:
                for sid in file_sessions:
                    s = sessions[sid]
                    if s.end_ts is None or ts_key(tail_ts) > ts_key(s.end_ts):
                        s.end_ts = tail_ts
            return file_sessions

        for _, event in read_jsonl(path, strict=strict, stats=stats):
            stats.events_scanned += 1
            ts = event.get("timestamp")
            if has_time_filter and not in_time_range(
                ts if isinstance(ts, str) else None, since, until
            ):
                continue
            self._accumulate_session_event(
                sessions,
                file_sessions,
                path_str,
                event,
                allow_warmup=allow_warmup,
                allow_local_commands=allow_local_commands,
                search_re=search_re,
                width=width,
            )
        return file_sessions

    def list_sessions(self, **kwargs: Any) -> tuple[list[SessionSummary], Stats]:
        root: Path = kwargs["root"]
        strict: bool = kwargs["strict"]
        cwd_filter: str = kwargs["cwd_filter"]
        since: str = kwargs["since"]
        until: str = kwargs["until"]
        limit: int = kwargs["limit"]
        max_chars: int = kwargs["max_chars"]
        include_empty: bool = kwargs["include_empty"]
        width: int = kwargs["width"]
        allow_warmup: bool = kwargs["allow_warmup"]
        allow_local_commands: bool = kwargs["allow_local_commands"]
        search_re: SearchPattern | None = kwargs["search_re"]
        stats = Stats()
        sessions: dict[str, SessionSummary] = {}
        for path in self._iter_files(root, stats, recent_first=True):
            self._scan_file_summary(
                path,
                sessions,
                strict=strict,
                stats=stats,
                since=since,
                until=until,
                allow_warmup=allow_warmup,
                allow_local_commands=allow_local_commands,
                search_re=search_re,
                width=width,
            )
        summaries = []
        for session in sessions.values():
            if cwd_filter and cwd_filter not in session.cwd:
                continue
            if search_re is not None and not getattr(session, "_search_matched", False):
                continue
            if not include_empty and not (session.search_preview or session.first_prompt):
                continue
            session.first_prompt = truncate_middle(session.first_prompt, max_chars)
            summaries.append(session)
        summaries.sort(
            key=lambda s: (ts_key(s.end_ts or TS_MIN), s.session_id), reverse=True
        )
        if limit > 0:
            summaries = summaries[:limit]
        return summaries, stats

    def stream_sessions(self, **kwargs: Any) -> tuple[Iterable[SessionSummary], Stats]:
        root: Path = kwargs["root"]
        strict: bool = kwargs["strict"]
        limit: int = kwargs["limit"]
        max_chars: int = kwargs["max_chars"]
        include_empty: bool = kwargs["include_empty"]
        width: int = kwargs["width"]
        allow_warmup: bool = kwargs["allow_warmup"]
        allow_local_commands: bool = kwargs["allow_local_commands"]
        search_re: SearchPattern | None = kwargs["search_re"]
        stats = Stats()

        def iterator() -> Iterable[SessionSummary]:
            sessions: dict[str, SessionSummary] = {}
            emitted: set[str] = set()
            emitted_count = 0
            for path in self._iter_files(root, stats, recent_first=True):
                file_sessions = self._scan_file_summary(
                    path,
                    sessions,
                    strict=strict,
                    stats=stats,
                    since=TS_MIN,
                    until=TS_MAX,
                    allow_warmup=allow_warmup,
                    allow_local_commands=allow_local_commands,
                    search_re=search_re,
                    width=width,
                )
                for sid in file_sessions:
                    if sid in emitted:
                        continue
                    session = sessions[sid]
                    if search_re is not None and not getattr(session, "_search_matched", False):
                        continue
                    if not include_empty and not (session.search_preview or session.first_prompt):
                        continue
                    emitted.add(sid)
                    emitted_count += 1
                    yield dataclasses.replace(
                        session,
                        first_prompt=truncate_middle(session.first_prompt, max_chars),
                    )
                    if limit > 0 and emitted_count >= limit:
                        return

        return iterator(), stats

    def resolve_session(
        self, *, root: Path, strict: bool, session_id: str
    ) -> tuple[list[str], Stats]:
        stats = Stats()
        hits: list[str] = []
        for path in self._session_files(root, session_id, strict=strict, stats=stats):
            if not strict and path.stem == session_id:
                hits.append(str(path))
                continue
            for _, event in read_jsonl(path, strict=strict, stats=stats):
                if event.get("sessionId") == session_id:
                    hits.append(str(path))
                    break
        return hits, stats

    def collect_events(
        self, *, root: Path, strict: bool, session_id: str
    ) -> tuple[list[SessionEvent], Stats]:
        stats = Stats()
        events: list[SessionEvent] = []
        for path in self._session_files(root, session_id, strict=strict, stats=stats):
            is_primary_session_file = path.stem == session_id
            for line_no, event in read_jsonl(path, strict=strict, stats=stats):
                stats.events_scanned += 1
                ev_sid = event.get("sessionId")
                if ev_sid != session_id:
                    if not (is_primary_session_file and ev_sid is None):
                        continue
                ts = event.get("timestamp")
                events.append(
                    SessionEvent(
                        session_id=session_id,
                        timestamp=ts if isinstance(ts, str) else TS_MAX,
                        source=SourcePos(str(path), line_no),
                        raw=event,
                    )
                )
                stats.events_matched += 1
        events.sort(
            key=lambda event: (
                ts_key(event.timestamp),
                event.source.file_path,
                event.source.line_no,
            )
        )
        return events, stats

    def render_markdown(
        self,
        *,
        session_id: str,
        events: list[SessionEvent],
        include_meta: bool,
        details: Details,
        kind_filter: frozenset[str],
    ) -> str:
        cwd = ""
        for event in events:
            raw_cwd = event.raw.get("cwd")
            if isinstance(raw_cwd, str) and raw_cwd:
                cwd = raw_cwd
                break
        parts = [_session_header(events, session_id, cwd)]
        titles: dict[str, str] = {}
        artifacts: dict[str, str] = {}
        for event in events:
            raw = event.raw
            event_type = raw.get("type")
            key = "customTitle" if event_type == "custom-title" else "aiTitle"
            if event_type in ("custom-title", "ai-title") and isinstance(raw.get(key), str):
                titles[event_type] = raw[key]
            url = raw.get("frameUrl")
            if event_type == "frame-link" and isinstance(url, str) and url:
                artifacts.setdefault(url, raw.get("title") or raw.get("path") or "artifact")
        title = titles.get("custom-title") or titles.get("ai-title")
        if title:
            parts.append(f"\n**title:** {title}\n")
        for url, label in artifacts.items():
            parts.append(f"\n**artifact:** [{label}]({url})\n")
        for event in events:
            raw = event.raw
            owner = _event_kind(raw)
            if not _matches_kind(event, kind_filter):
                continue
            if owner not in {"user", "assistant", "system"}:
                continue
            sidechain = raw.get("isSidechain") is True
            agent_id = raw.get("agentId")
            actor = (
                f"subagent {agent_id}"
                if sidechain and isinstance(agent_id, str) and agent_id
                else "subagent" if sidechain else ""
            )
            label = (
                f"{actor}: {owner}"
                if actor
                else "meta" if owner == "user" and raw.get("isMeta") is True else owner
            )
            message = raw.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            text = _claude_queued_prompt_text(raw) or self._normalize_text(content).strip()
            extras: list[str] = []
            if details is not Details.NONE and isinstance(content, list):
                for item in content:
                    if not isinstance(item, dict):
                        continue
                    item_type = item.get("type")
                    if item_type == "tool_use":
                        extras.append(
                            md_details(
                                f"{label}: tool: {item.get('name', '')}".strip(),
                                md_code("json", json_pretty(item.get("input"))),
                                details=details,
                            )
                        )
                    elif item_type == "tool_result":
                        result_body = item.get("content")
                        if isinstance(result_body, str):
                            body = md_code("txt", result_body)
                        else:
                            body = md_code("json", json_pretty(result_body))
                        extras.append(
                            md_details(
                                f"{actor}: tool result" if actor else "tool result",
                                body,
                                details=details,
                            )
                        )
                    elif item_type == "thinking":
                        thinking = item.get("thinking")
                        if isinstance(thinking, str) and thinking.strip():
                            extras.append(
                                md_details(
                                    f"{label}: thinking",
                                    thinking,
                                    details=details,
                                )
                            )
            if text:
                if owner == "user" and looks_like_local_command(text):
                    text = strip_ansi(text)
                parts.append(md_heading(2, label))
                parts.append(text + "\n")
            parts.extend(extras)
            if include_meta and details is not Details.NONE:
                meta = {
                    key: raw.get(key)
                    for key in (
                        "timestamp",
                        "sessionId",
                        "cwd",
                        "agentId",
                        "isSidechain",
                    )
                    if raw.get(key) is not None
                }
                if meta:
                    parts.append(
                        md_details(
                            "meta",
                            md_code("json", json_pretty(meta)),
                            details=details,
                        )
                    )
        return "".join(parts).lstrip()


class CopilotBackend:
    name = "copilot"
    default_root = Path("~/.copilot").expanduser()

    def _db_path(self, root: Path) -> Path:
        return root / "session-store.db"

    def _legacy_root(self, root: Path) -> Path:
        return root / "session-state"

    def _connect(self, root: Path) -> sqlite3.Connection | None:
        db_path = self._db_path(root)
        if not db_path.exists():
            return None
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def _legacy_file_id(self, path: Path) -> str:
        return path.stem

    def _legacy_session_id(self, event: dict[str, Any], path: Path) -> str:
        data = event.get("data")
        if isinstance(data, dict) and isinstance(data.get("sessionId"), str):
            return data["sessionId"]
        return self._legacy_file_id(path)

    def _legacy_cwd(self, event: dict[str, Any]) -> str:
        data = event.get("data")
        if not isinstance(data, dict):
            return ""
        context = data.get("context")
        if isinstance(context, dict) and isinstance(context.get("cwd"), str):
            return context["cwd"]
        cwd = data.get("cwd")
        return cwd if isinstance(cwd, str) else ""

    def _is_injected_user_text(self, text: str) -> bool:
        return text.lstrip().startswith(COPILOT_INJECTED_USER_PREFIXES)

    def _legacy_first_prompt(
        self,
        event: dict[str, Any],
        *,
        allow_warmup: bool,
        allow_local_commands: bool,
    ) -> str:
        if event.get("type") != "user.message":
            return ""
        data = event.get("data")
        if not isinstance(data, dict) or data.get("source") not in (None, "user"):
            return ""
        text = data.get("content")
        if not isinstance(text, str):
            return ""
        text = text.strip()
        if not text or self._is_injected_user_text(text):
            return ""
        if (not allow_warmup) and is_warmup(text):
            return ""
        if (not allow_local_commands) and looks_like_local_command(text):
            return ""
        return text

    def _legacy_files(self, root: Path, stats: Stats) -> list[Path]:
        legacy_root = self._legacy_root(root)
        if not legacy_root.exists():
            return []
        files = sorted(legacy_root.glob("*.jsonl"))
        stats.files_scanned += len(files)
        return files

    def _session_state_events_path(self, root: Path, session_id: str) -> Path:
        return root / "session-state" / session_id / "events.jsonl"

    def _supplemental_db_events(
        self, *, root: Path, strict: bool, session_id: str, stats: Stats
    ) -> tuple[list[SessionEvent], list[str]]:
        path = self._session_state_events_path(root, session_id)
        if not path.exists():
            return [], []
        supplemental: list[SessionEvent] = []
        abort_timestamps: list[str] = []
        for line_no, event in read_jsonl(path, strict=strict, stats=stats):
            stats.events_scanned += 1
            raw_type = event.get("type")
            if raw_type == "abort":
                ts = event.get("timestamp")
                if isinstance(ts, str):
                    abort_timestamps.append(ts)
                continue
            if raw_type == "assistant.message":
                data = event.get("data")
                if not isinstance(data, dict):
                    continue
                if not data.get("toolRequests") and not data.get("reasoningText"):
                    continue
                raw = dict(event)
                raw["type"] = "assistant.details"
            elif raw_type not in {
                "tool.execution_start",
                "tool.execution_complete",
                "skill.invoked",
                "hook.start",
                "hook.end",
            }:
                continue
            else:
                raw = event
            ts = raw.get("timestamp")
            supplemental.append(
                SessionEvent(
                    session_id=session_id,
                    timestamp=ts if isinstance(ts, str) else TS_MAX,
                    source=SourcePos(str(path), line_no),
                    raw=raw,
                )
            )
            stats.events_matched += 1
        return supplemental, abort_timestamps

    def _db_matches_search(
        self,
        conn: sqlite3.Connection,
        session_id: str,
        *,
        cwd: str,
        summary: str,
        first_prompt: str,
        width: int,
        search_re: SearchPattern | None,
    ) -> list[str]:
        if search_re is None:
            return []
        lines: list[str] = []
        for text in (cwd, summary, first_prompt):
            lines.extend(_extract_matching_lines(text, search_re, width))
        for row in conn.execute(
            "select user_message, assistant_response from turns where session_id = ?",
            (session_id,),
        ):
            lines.extend(_extract_matching_lines(row["user_message"] or "", search_re, width))
            lines.extend(_extract_matching_lines(row["assistant_response"] or "", search_re, width))
        deduped: list[str] = []
        seen: set[str] = set()
        for line in lines:
            if line in seen:
                continue
            seen.add(line)
            deduped.append(line)
        return deduped

    def list_sessions(self, **kwargs: Any) -> tuple[list[SessionSummary], Stats]:
        root: Path = kwargs["root"]
        strict: bool = kwargs["strict"]
        cwd_filter: str = kwargs["cwd_filter"]
        since: str = kwargs["since"]
        until: str = kwargs["until"]
        limit: int = kwargs["limit"]
        max_chars: int = kwargs["max_chars"]
        include_empty: bool = kwargs["include_empty"]
        width: int = kwargs["width"]
        allow_warmup: bool = kwargs["allow_warmup"]
        allow_local_commands: bool = kwargs["allow_local_commands"]
        search_re: SearchPattern | None = kwargs["search_re"]
        stats = Stats()
        summaries: list[SessionSummary] = []
        conn = self._connect(root)
        db_ids: set[str] = set()
        if conn is not None:
            for row in conn.execute(
                """
                select
                    s.id,
                    s.cwd,
                    coalesce(s.summary, '') as summary,
                    s.created_at,
                    s.updated_at,
                    coalesce((select user_message from turns t where t.session_id = s.id order by turn_index asc limit 1), '') as first_prompt,
                    coalesce((select count(*) from session_files f where f.session_id = s.id), 0) as files_count
                from sessions s
                order by s.updated_at desc, s.created_at desc, s.id desc
                """
            ):
                stats.db_sessions_scanned += 1
                sid = str(row["id"])
                db_ids.add(sid)
                ts = row["updated_at"] or row["created_at"]
                if since != TS_MIN or until != TS_MAX:
                    if not in_time_range(ts, since, until):
                        continue
                cwd = (row["cwd"] or "").strip()
                if cwd_filter and cwd_filter not in cwd:
                    continue
                first_prompt = (row["first_prompt"] or "").strip()
                if first_prompt:
                    if (not allow_warmup) and is_warmup(first_prompt):
                        first_prompt = ""
                    if (not allow_local_commands) and looks_like_local_command(
                        first_prompt
                    ):
                        first_prompt = ""
                search_preview = self._db_matches_search(
                    conn,
                    sid,
                    cwd=cwd,
                    summary=(row["summary"] or "").strip(),
                    first_prompt=first_prompt,
                    width=width,
                    search_re=search_re,
                )
                if search_re is not None and not search_preview:
                    continue
                if not include_empty and not (search_preview or first_prompt):
                    continue
                summaries.append(
                    SessionSummary(
                        session_id=sid,
                        cwd=cwd,
                        start_ts=row["created_at"],
                        end_ts=row["updated_at"],
                        first_prompt=truncate_middle(first_prompt, max_chars),
                        search_preview="\n".join(search_preview),
                        files_count=int(row["files_count"] or 0),
                        source_kind="db",
                    )
                )
        for path in self._legacy_files(root, stats):
            rows = read_jsonl(path, strict=strict, stats=stats)
            if not rows:
                continue
            sid = self._legacy_file_id(path)
            if sid in db_ids:
                continue
            summary = SessionSummary(
                session_id=sid, files_count=1, source_kind="legacy"
            )
            matched_search = search_re is None
            for _, event in rows:
                stats.events_scanned += 1
                sid = self._legacy_session_id(event, path)
                summary.session_id = sid
                ts = event.get("timestamp")
                if isinstance(ts, str):
                    if summary.start_ts is None or ts_key(ts) < ts_key(
                        summary.start_ts
                    ):
                        summary.start_ts = ts
                    if summary.end_ts is None or ts_key(ts) > ts_key(summary.end_ts):
                        summary.end_ts = ts
                if not summary.cwd:
                    summary.cwd = self._legacy_cwd(event)
                if not summary.first_prompt:
                    summary.first_prompt = self._legacy_first_prompt(
                        event,
                        allow_warmup=allow_warmup,
                        allow_local_commands=allow_local_commands,
                    )
                if not matched_search and _search_event_matches(event, search_re):
                    matched_search = True
            if since != TS_MIN or until != TS_MAX:
                if not in_time_range(summary.end_ts or summary.start_ts, since, until):
                    continue
            if cwd_filter and cwd_filter not in summary.cwd:
                continue
            if not matched_search:
                continue
            if not include_empty and not (summary.search_preview or summary.first_prompt):
                continue
            summary.first_prompt = truncate_middle(summary.first_prompt, max_chars)
            summaries.append(summary)
        summaries.sort(
            key=lambda s: (ts_key(s.end_ts or TS_MIN), s.session_id), reverse=True
        )
        if limit > 0:
            summaries = summaries[:limit]
        return summaries, stats

    def stream_sessions(self, **kwargs: Any) -> tuple[Iterable[SessionSummary], Stats]:
        root: Path = kwargs["root"]
        strict: bool = kwargs["strict"]
        cwd_filter: str = kwargs["cwd_filter"]
        since: str = kwargs["since"]
        until: str = kwargs["until"]
        limit: int = kwargs["limit"]
        max_chars: int = kwargs["max_chars"]
        include_empty: bool = kwargs["include_empty"]
        width: int = kwargs["width"]
        allow_warmup: bool = kwargs["allow_warmup"]
        allow_local_commands: bool = kwargs["allow_local_commands"]
        search_re: SearchPattern | None = kwargs["search_re"]
        stats = Stats()

        def iterator() -> Iterable[SessionSummary]:
            emitted_count = 0
            conn = self._connect(root)
            db_ids: set[str] = set()
            if conn is not None:
                for row in conn.execute(
                    """
                    select
                        s.id,
                        s.cwd,
                        coalesce(s.summary, '') as summary,
                        s.created_at,
                        s.updated_at,
                        coalesce((select user_message from turns t where t.session_id = s.id order by turn_index asc limit 1), '') as first_prompt,
                        coalesce((select count(*) from session_files f where f.session_id = s.id), 0) as files_count
                    from sessions s
                    order by s.updated_at desc, s.created_at desc, s.id desc
                    """
                ):
                    stats.db_sessions_scanned += 1
                    sid = str(row["id"])
                    db_ids.add(sid)
                    ts = row["updated_at"] or row["created_at"]
                    if since != TS_MIN or until != TS_MAX:
                        if not in_time_range(ts, since, until):
                            continue
                    cwd = (row["cwd"] or "").strip()
                    if cwd_filter and cwd_filter not in cwd:
                        continue
                    first_prompt = (row["first_prompt"] or "").strip()
                    if first_prompt:
                        if (not allow_warmup) and is_warmup(first_prompt):
                            first_prompt = ""
                        if (not allow_local_commands) and looks_like_local_command(
                            first_prompt
                        ):
                            first_prompt = ""
                    search_preview = self._db_matches_search(
                        conn,
                        sid,
                        cwd=cwd,
                        summary=(row["summary"] or "").strip(),
                        first_prompt=first_prompt,
                        width=width,
                        search_re=search_re,
                    )
                    if search_re is not None and not search_preview:
                        continue
                    if not include_empty and not (search_preview or first_prompt):
                        continue
                    emitted_count += 1
                    yield SessionSummary(
                        session_id=sid,
                        cwd=cwd,
                        start_ts=row["created_at"],
                        end_ts=row["updated_at"],
                        first_prompt=truncate_middle(first_prompt, max_chars),
                        search_preview="\n".join(search_preview),
                        files_count=int(row["files_count"] or 0),
                        source_kind="db",
                    )
                    if limit > 0 and emitted_count >= limit:
                        return
            for path in self._legacy_files(root, stats):
                rows = read_jsonl(path, strict=strict, stats=stats)
                if not rows:
                    continue
                sid = self._legacy_file_id(path)
                if sid in db_ids:
                    continue
                summary = SessionSummary(session_id=sid, files_count=1, source_kind="legacy")
                matched_search = search_re is None
                for _, event in rows:
                    stats.events_scanned += 1
                    sid = self._legacy_session_id(event, path)
                    summary.session_id = sid
                    ts = event.get("timestamp")
                    if isinstance(ts, str):
                        if summary.start_ts is None or ts_key(ts) < ts_key(summary.start_ts):
                            summary.start_ts = ts
                        if summary.end_ts is None or ts_key(ts) > ts_key(summary.end_ts):
                            summary.end_ts = ts
                    if not summary.cwd:
                        summary.cwd = self._legacy_cwd(event)
                    if not summary.first_prompt:
                        summary.first_prompt = self._legacy_first_prompt(
                            event,
                            allow_warmup=allow_warmup,
                            allow_local_commands=allow_local_commands,
                        )
                    if not matched_search and _search_event_matches(event, search_re):
                        matched_search = True
                    _append_search_preview(
                        summary, _extract_matching_lines(event, search_re, width)
                    )
                    _append_search_preview(
                        summary, _extract_matching_lines(event, search_re, width)
                    )
                if since != TS_MIN or until != TS_MAX:
                    if not in_time_range(summary.end_ts or summary.start_ts, since, until):
                        continue
                if cwd_filter and cwd_filter not in summary.cwd:
                    continue
                if not matched_search:
                    continue
                if not include_empty and not (summary.search_preview or summary.first_prompt):
                    continue
                summary.first_prompt = truncate_middle(summary.first_prompt, max_chars)
                emitted_count += 1
                yield summary
                if limit > 0 and emitted_count >= limit:
                    return

        return iterator(), stats

    def resolve_session(
        self, *, root: Path, strict: bool, session_id: str
    ) -> tuple[list[str], Stats]:
        stats = Stats()
        hits: list[str] = []
        conn = self._connect(root)
        if conn is not None:
            row = conn.execute(
                "select 1 from sessions where id = ? limit 1", (session_id,)
            ).fetchone()
            if row is not None:
                hits.append(str(self._db_path(root)))
        session_events = root / "session-state" / session_id / "events.jsonl"
        if session_events.exists():
            hits.append(str(session_events))
        for path in self._legacy_files(root, stats):
            if path.stem == session_id:
                hits.append(str(path))
                break
        return hits, stats

    def collect_events(
        self, *, root: Path, strict: bool, session_id: str
    ) -> tuple[list[SessionEvent], Stats]:
        stats = Stats()
        events: list[SessionEvent] = []
        conn = self._connect(root)
        if conn is not None:
            session = conn.execute(
                "select id, cwd, repository, branch, summary, created_at, updated_at, host_type from sessions where id = ?",
                (session_id,),
            ).fetchone()
            if session is not None:
                events.append(
                    SessionEvent(
                        session_id=session_id,
                        timestamp=str(session["created_at"] or TS_MIN),
                        source=SourcePos(str(self._db_path(root)), 1),
                        raw={
                            "type": "session.start",
                            "timestamp": session["created_at"],
                            "sessionId": session_id,
                            "cwd": session["cwd"],
                            "repository": session["repository"],
                            "branch": session["branch"],
                            "summary": session["summary"],
                            "hostType": session["host_type"],
                        },
                    )
                )
                supplemental, abort_ts = self._supplemental_db_events(
                    root=root, strict=strict, session_id=session_id, stats=stats
                )
                unanswered_since: str | None = None
                for row in conn.execute(
                    "select turn_index, user_message, assistant_response, timestamp from turns where session_id = ? order by turn_index asc",
                    (session_id,),
                ):
                    stats.db_turns_scanned += 1
                    ts = str(row["timestamp"] or TS_MAX)
                    turn_index = int(row["turn_index"])
                    user_message = (row["user_message"] or "").strip()
                    assistant_response = (row["assistant_response"] or "").strip()
                    if user_message and not self._is_injected_user_text(user_message):
                        aborted = unanswered_since is not None and any(
                            ts_key(unanswered_since) <= ts_key(a) <= ts_key(ts)
                            for a in abort_ts
                        )
                        user_raw: dict[str, Any] = {
                            "type": "user.message",
                            "timestamp": ts,
                            "sessionId": session_id,
                            "turnIndex": turn_index,
                            "data": {"content": user_message},
                        }
                        if unanswered_since is not None and not aborted:
                            user_raw["steering"] = True
                        events.append(
                            SessionEvent(
                                session_id=session_id,
                                timestamp=ts,
                                source=SourcePos(
                                    str(self._db_path(root)), turn_index * 2 + 2
                                ),
                                raw=user_raw,
                            )
                        )
                        unanswered_since = None if assistant_response else ts
                    elif assistant_response:
                        unanswered_since = None
                    if assistant_response:
                        events.append(
                            SessionEvent(
                                session_id=session_id,
                                timestamp=ts,
                                source=SourcePos(
                                    str(self._db_path(root)), turn_index * 2 + 3
                                ),
                                raw={
                                    "type": "assistant.message",
                                    "timestamp": ts,
                                    "sessionId": session_id,
                                    "turnIndex": turn_index,
                                    "data": {
                                        "content": assistant_response,
                                        "toolRequests": [],
                                    },
                                },
                            )
                        )
                events.extend(supplemental)
                events.sort(
                    key=lambda event: (
                        ts_key(event.timestamp),
                        event.source.file_path,
                        event.source.line_no,
                    )
                )
                return events, stats
        for path in self._legacy_files(root, stats):
            rows = read_jsonl(path, strict=strict, stats=stats)
            if not rows:
                continue
            if path.stem != session_id:
                if all(
                    self._legacy_session_id(event, path) != session_id
                    for _, event in rows
                ):
                    continue
            for line_no, event in rows:
                stats.events_scanned += 1
                if self._legacy_session_id(event, path) != session_id:
                    continue
                ts = event.get("timestamp")
                events.append(
                    SessionEvent(
                        session_id=session_id,
                        timestamp=ts if isinstance(ts, str) else TS_MAX,
                        source=SourcePos(str(path), line_no),
                        raw=event,
                    )
                )
                stats.events_matched += 1
        events.sort(
            key=lambda event: (
                ts_key(event.timestamp),
                event.source.file_path,
                event.source.line_no,
            )
        )
        return events, stats

    def render_markdown(
        self,
        *,
        session_id: str,
        events: list[SessionEvent],
        include_meta: bool,
        details: Details,
        kind_filter: frozenset[str],
    ) -> str:
        def append_assistant_details(data: dict[str, Any]) -> None:
            reasoning = data.get("reasoningText")
            if isinstance(reasoning, str) and reasoning.strip():
                parts.append(
                    md_details(
                        "reasoning",
                        reasoning.rstrip(),
                        details=details,
                    )
                )
            tool_requests = data.get("toolRequests")
            if isinstance(tool_requests, list):
                for item in tool_requests:
                    if not isinstance(item, dict):
                        continue
                    label = f"tool request: {item.get('name', '')}".strip()
                    tool_call_id = item.get("toolCallId")
                    if isinstance(tool_call_id, str) and tool_call_id:
                        label += f" ({tool_call_id})"
                    parts.append(
                        md_details(
                            label,
                            md_code("json", json_pretty(item.get("arguments"))),
                            details=details,
                        )
                    )

        cwd = ""
        for event in events:
            raw = event.raw
            if isinstance(raw.get("cwd"), str) and raw["cwd"]:
                cwd = raw["cwd"]
                break
            data = raw.get("data")
            context = data.get("context") if isinstance(data, dict) else None
            if isinstance(context, dict) and isinstance(context.get("cwd"), str):
                cwd = context["cwd"]
                break
        parts = [_session_header(events, session_id, cwd)]
        for event in events:
            raw = event.raw
            if not _matches_kind(event, kind_filter):
                continue
            kind = raw.get("type")
            if kind == "session.start":
                summary = raw.get("summary")
                if isinstance(summary, str) and summary.strip():
                    parts.append(md_heading(2, "session"))
                    parts.append(summary.strip() + "\n")
                continue
            if kind == "user.message":
                data = raw.get("data")
                text = data.get("content") if isinstance(data, dict) else None
                if isinstance(text, str) and text.strip():
                    parts.append(md_heading(2, "user"))
                    parts.append(text.rstrip() + "\n")
            elif kind == "assistant.message":
                data = raw.get("data")
                content = data.get("content") if isinstance(data, dict) else ""
                if isinstance(content, str) and content.strip():
                    parts.append(md_heading(2, "assistant"))
                    parts.append(content.rstrip() + "\n")
                if details is not Details.NONE and isinstance(data, dict):
                    append_assistant_details(data)
            elif details is Details.NONE:
                continue
            elif kind == "assistant.details":
                data = raw.get("data")
                if isinstance(data, dict):
                    parts.append(md_heading(2, "assistant"))
                    append_assistant_details(data)
            elif kind in {"tool.execution_start", "tool.execution_complete"}:
                data = raw.get("data")
                if not isinstance(data, dict):
                    continue
                if kind == "tool.execution_start":
                    label = f"tool start: {data.get('toolName', '')}".strip()
                    tool_call_id = data.get("toolCallId")
                    if isinstance(tool_call_id, str) and tool_call_id:
                        label += f" ({tool_call_id})"
                    body = md_code("json", json_pretty(data.get("arguments")))
                else:
                    label = f"tool result: {data.get('toolCallId', '')}".strip()
                    result = data.get("result")
                    if isinstance(result, dict) and isinstance(
                        result.get("content"), str
                    ):
                        body = (
                            f"**success:** {'true' if data.get('success') else 'false'}\n\n"
                            + md_code("txt", result["content"])
                        )
                    else:
                        body = (
                            f"**success:** {'true' if data.get('success') else 'false'}\n\n"
                            + md_code("json", json_pretty(result))
                        )
                parts.append(md_details(label, body, details=details))
            elif kind == "skill.invoked":
                data = raw.get("data")
                if not isinstance(data, dict):
                    continue
                label = f"skill invoked: {data.get('name', '')}".strip()
                payload: dict[str, Any] = {}
                for key in ("name", "path"):
                    if data.get(key) is not None:
                        payload[key] = data.get(key)
                body = ""
                if payload:
                    body += md_code("json", json_pretty(payload))
                content = data.get("content")
                if isinstance(content, str) and content.strip():
                    body += md_code("md", content)
                parts.append(md_details(label, body, details=details))
            elif kind in {"hook.start", "hook.end"}:
                data = raw.get("data")
                if not isinstance(data, dict):
                    continue
                parts.append(
                    md_details(
                        kind,
                        md_code("json", json_pretty(data)),
                        details=details,
                    )
                )
            if include_meta and details is not Details.NONE:
                meta = {
                    key: raw.get(key)
                    for key in (
                        "timestamp",
                        "sessionId",
                        "cwd",
                        "turnIndex",
                        "repository",
                        "branch",
                        "hostType",
                    )
                    if raw.get(key) is not None
                }
                if meta:
                    parts.append(
                        md_details(
                            "meta",
                            md_code("json", json_pretty(meta)),
                            details=details,
                        )
                    )
        return "".join(parts).lstrip()


class CodexBackend:
    name = "codex"
    default_root = Path("~/.codex").expanduser()

    def _roots(self, root: Path) -> list[Path]:
        return [root / "sessions", root / "archived_sessions"]

    def _iter_files(self, root: Path, stats: Stats) -> list[Path]:
        files: list[Path] = []
        for base in self._roots(root):
            if not base.exists():
                continue
            if base.name == "sessions":
                iterator = base.rglob("*.jsonl*")
            else:
                iterator = base.glob("*.jsonl*")
            for path in iterator:
                if not path.name.endswith((".jsonl", ".jsonl.zst")) or not path.is_file():
                    continue
                stats.files_scanned += 1
                try:
                    if path.stat().st_size == 0:
                        stats.files_empty += 1
                        continue
                except Exception:
                    pass
                files.append(path)
        return sorted(files, reverse=True)

    def _content_text(self, content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if not isinstance(item, dict):
                    continue
                if item.get("type") in {"input_text", "output_text"} and isinstance(
                    item.get("text"), str
                ):
                    parts.append(item["text"])
            return "\n\n".join(parts)
        return ""

    def _tool_args(self, raw_args: Any) -> Any:
        if isinstance(raw_args, str):
            try:
                return json.loads(raw_args)
            except Exception:
                return raw_args
        return raw_args

    def _response_message_text(self, payload: dict[str, Any], role: str) -> str:
        if payload.get("type") != "message" or payload.get("role") != role:
            return ""
        meta = payload.get("internal_chat_message_metadata_passthrough")
        kinds = meta.get("content_item_kinds") if isinstance(meta, dict) else None
        if role == "user" and kinds and not any(
            isinstance(kind, str) and kind.startswith("user.") for kind in kinds
        ):
            return ""
        return self._content_text(payload.get("content")).strip()

    def _tool_command(self, args: Any) -> str:
        if isinstance(args, dict):
            if "cmd" in args and isinstance(args["cmd"], str):
                return args["cmd"]
            if "command" in args:
                command = args["command"]
                if isinstance(command, list):
                    return " ".join(str(part) for part in command)
                if isinstance(command, str):
                    return command
            if "tool_uses" in args and isinstance(args["tool_uses"], list):
                return f"{len(args['tool_uses'])} parallel calls"
        if isinstance(args, str):
            return args
        return ""

    def _session_id(self, rows: list[tuple[int, dict[str, Any]]], path: Path) -> str:
        for _, event in rows:
            if event.get("type") == "session_meta":
                payload = event.get("payload")
                sid = payload.get("id") if isinstance(payload, dict) else None
                if isinstance(sid, str) and sid:
                    return sid
        return path.stem

    def _summary_from_rows(
        self,
        rows: list[tuple[int, dict[str, Any]]],
        path: Path,
        *,
        since: str,
        until: str,
        cwd_filter: str,
        max_chars: int,
        include_empty: bool,
        width: int,
        search_re: SearchPattern | None,
    ) -> SessionSummary | None:
        sid = self._session_id(rows, path)
        summary = SessionSummary(session_id=sid, files_count=1, source_kind="jsonl")
        matched_search = search_re is None
        for _, event in rows:
            ts = event.get("timestamp")
            if isinstance(ts, str):
                if summary.start_ts is None or ts_key(ts) < ts_key(summary.start_ts):
                    summary.start_ts = ts
                if summary.end_ts is None or ts_key(ts) > ts_key(summary.end_ts):
                    summary.end_ts = ts
            payload = event.get("payload")
            if event.get("type") == "session_meta" and isinstance(payload, dict):
                cwd = payload.get("cwd")
                if isinstance(cwd, str) and cwd and not summary.cwd:
                    summary.cwd = cwd
            if (
                event.get("type") == "turn_context"
                and isinstance(payload, dict)
                and not summary.cwd
            ):
                cwd = payload.get("cwd")
                if isinstance(cwd, str) and cwd:
                    summary.cwd = cwd
            if (
                not summary.first_prompt
                and event.get("type") == "event_msg"
                and isinstance(payload, dict)
            ):
                if payload.get("type") == "user_message" and isinstance(
                    payload.get("message"), str
                ):
                    summary.first_prompt = payload["message"].strip()
            if not summary.first_prompt and event.get("type") == "response_item":
                summary.first_prompt = self._response_message_text(
                    payload if isinstance(payload, dict) else {}, "user"
                )
            if not matched_search and _search_event_matches(event, search_re):
                matched_search = True
            _append_search_preview(summary, _extract_matching_lines(event, search_re, width))
        if since != TS_MIN or until != TS_MAX:
            if not in_time_range(summary.end_ts or summary.start_ts, since, until):
                return None
        if cwd_filter and cwd_filter not in summary.cwd:
            return None
        if not matched_search:
            return None
        if not include_empty and not (summary.search_preview or summary.first_prompt):
            return None
        summary.first_prompt = truncate_middle(summary.first_prompt, max_chars)
        return summary

    def list_sessions(self, **kwargs: Any) -> tuple[list[SessionSummary], Stats]:
        root: Path = kwargs["root"]
        strict: bool = kwargs["strict"]
        cwd_filter: str = kwargs["cwd_filter"]
        since: str = kwargs["since"]
        until: str = kwargs["until"]
        limit: int = kwargs["limit"]
        max_chars: int = kwargs["max_chars"]
        include_empty: bool = kwargs["include_empty"]
        width: int = kwargs["width"]
        search_re: SearchPattern | None = kwargs["search_re"]
        stats = Stats()
        summaries: list[SessionSummary] = []
        for path in self._iter_files(root, stats):
            rows = read_jsonl(path, strict=strict, stats=stats)
            if not rows:
                continue
            stats.events_scanned += len(rows)
            summary = self._summary_from_rows(
                rows,
                path,
                since=since,
                until=until,
                cwd_filter=cwd_filter,
                max_chars=max_chars,
                include_empty=include_empty,
                width=width,
                search_re=search_re,
            )
            if summary is not None:
                summaries.append(summary)
                if (
                    limit > 0
                    and len(summaries) >= limit
                    and not cwd_filter
                    and since == TS_MIN
                    and until == TS_MAX
                ):
                    break
        summaries.sort(
            key=lambda s: (ts_key(s.end_ts or TS_MIN), s.session_id), reverse=True
        )
        if limit > 0:
            summaries = summaries[:limit]
        return summaries, stats

    def stream_sessions(self, **kwargs: Any) -> tuple[Iterable[SessionSummary], Stats]:
        root: Path = kwargs["root"]
        strict: bool = kwargs["strict"]
        cwd_filter: str = kwargs["cwd_filter"]
        since: str = kwargs["since"]
        until: str = kwargs["until"]
        limit: int = kwargs["limit"]
        max_chars: int = kwargs["max_chars"]
        include_empty: bool = kwargs["include_empty"]
        width: int = kwargs["width"]
        search_re: SearchPattern | None = kwargs["search_re"]
        stats = Stats()

        def iterator() -> Iterable[SessionSummary]:
            emitted_count = 0
            for path in self._iter_files(root, stats):
                rows = read_jsonl(path, strict=strict, stats=stats)
                if not rows:
                    continue
                stats.events_scanned += len(rows)
                summary = self._summary_from_rows(
                    rows,
                    path,
                    since=since,
                    until=until,
                    cwd_filter=cwd_filter,
                    max_chars=max_chars,
                    include_empty=include_empty,
                    width=width,
                    search_re=search_re,
                )
                if summary is None:
                    continue
                emitted_count += 1
                yield summary
                if limit > 0 and emitted_count >= limit:
                    return

        return iterator(), stats

    def resolve_session(
        self, *, root: Path, strict: bool, session_id: str
    ) -> tuple[list[str], Stats]:
        stats = Stats()
        hits: list[str] = []
        for path in self._iter_files(root, stats):
            rows = read_jsonl(path, strict=strict, stats=stats)
            if not rows:
                continue
            if self._session_id(rows, path) == session_id:
                hits.append(str(path))
                break
        return hits, stats

    def collect_events(
        self, *, root: Path, strict: bool, session_id: str
    ) -> tuple[list[SessionEvent], Stats]:
        stats = Stats()
        events: list[SessionEvent] = []
        for path in self._iter_files(root, stats):
            rows = read_jsonl(path, strict=strict, stats=stats)
            if not rows or self._session_id(rows, path) != session_id:
                continue
            for line_no, event in rows:
                stats.events_scanned += 1
                ts = event.get("timestamp")
                events.append(
                    SessionEvent(
                        session_id=session_id,
                        timestamp=ts if isinstance(ts, str) else TS_MAX,
                        source=SourcePos(str(path), line_no),
                        raw=event,
                    )
                )
                stats.events_matched += 1
            break
        events.sort(
            key=lambda event: (
                ts_key(event.timestamp),
                event.source.file_path,
                event.source.line_no,
            )
        )
        return events, stats

    def render_markdown(
        self,
        *,
        session_id: str,
        events: list[SessionEvent],
        include_meta: bool,
        details: Details,
        kind_filter: frozenset[str],
    ) -> str:
        cwd = ""
        call_map: dict[str, dict[str, Any]] = {}
        parts: list[str] = []
        for event in events:
            raw = event.raw
            payload = raw.get("payload")
            if raw.get("type") == "session_meta" and isinstance(payload, dict):
                raw_cwd = payload.get("cwd")
                if isinstance(raw_cwd, str) and raw_cwd:
                    cwd = raw_cwd
                    break
        parts.append(_session_header(events, session_id, cwd))
        legacy_chat = {
            _event_kind(event.raw)
            for event in events
            if event.raw.get("type") == "event_msg"
        }
        for event in events:
            raw = event.raw
            if not _matches_kind(event, kind_filter):
                continue
            kind = raw.get("type")
            payload = raw.get("payload")
            if kind == "session_meta" and isinstance(payload, dict):
                metadata = {
                    key: payload.get(key)
                    for key in (
                        "id",
                        "timestamp",
                        "cwd",
                        "originator",
                        "cli_version",
                        "source",
                        "model_provider",
                    )
                    if payload.get(key) is not None
                }
                parts.append(md_heading(2, "session"))
                parts.append(
                    "\n".join(f"**{key}:** {value}" for key, value in metadata.items())
                    + "\n"
                )
                continue
            if kind == "turn_context" and isinstance(payload, dict):
                if details is Details.NONE:
                    continue
                metadata = {
                    key: payload.get(key)
                    for key in ("cwd", "approval_policy", "model", "effort", "summary")
                    if payload.get(key) is not None
                }
                sandbox = payload.get("sandbox_policy")
                if isinstance(sandbox, dict):
                    metadata["sandbox"] = sandbox.get("mode") or sandbox.get("type")
                    metadata["network"] = sandbox.get("network_access")
                parts.append(
                    md_details(
                        "context",
                        "\n".join(f"**{k}:** {v}" for k, v in metadata.items()),
                        details=details,
                    )
                )
                continue
            if kind == "event_msg" and isinstance(payload, dict):
                if payload.get("type") == "user_message" and isinstance(
                    payload.get("message"), str
                ):
                    parts.append(md_heading(2, "user"))
                    parts.append(payload["message"].rstrip() + "\n")
                elif payload.get("type") == "agent_message" and isinstance(
                    payload.get("message"), str
                ):
                    parts.append(md_heading(2, "assistant"))
                    parts.append(payload["message"].rstrip() + "\n")
                elif payload.get("type") == "agent_reasoning" and isinstance(
                    payload.get("text"), str
                ):
                    parts.append(
                        md_details("reasoning", payload["text"], details=details)
                    )
                continue
            if kind == "response_item" and isinstance(payload, dict):
                payload_type = payload.get("type")
                role = payload.get("role")
                if payload_type == "message" and role in {"user", "assistant"} and role not in legacy_chat:
                    text = self._response_message_text(payload, role)
                    if text:
                        parts.append(md_heading(2, role))
                        parts.append(text + "\n")
                elif payload_type == "agent_message":
                    text = self._content_text(payload.get("content")).strip()
                    if text:
                        author = payload.get("author")
                        parts.append(md_heading(2, f"subagent {author}" if author else "subagent"))
                        parts.append(text + "\n")
                elif details is Details.NONE:
                    continue
                elif payload_type == "reasoning":
                    summary = payload.get("summary")
                    if isinstance(summary, list):
                        text = "\n\n".join(
                            item.get("text", "")
                            for item in summary
                            if isinstance(item, dict)
                            and isinstance(item.get("text"), str)
                        )
                    else:
                        text = ""
                    if text:
                        parts.append(md_details("reasoning", text, details=details))
                elif payload_type in {"function_call", "custom_tool_call"}:
                    args = self._tool_args(payload.get("arguments", payload.get("input")))
                    command = self._tool_command(args)
                    call_id = payload.get("call_id")
                    if isinstance(call_id, str):
                        call_map[call_id] = {
                            "name": payload.get("name", ""),
                            "command": command,
                        }
                    has_args = not (
                        args is None
                        or args == ""
                        or (isinstance(args, dict) and not args)
                        or (isinstance(args, list) and not args)
                    )
                    body = (
                        md_code("txt", args)
                        if isinstance(args, str)
                        else (md_code("bash", command) if command else "")
                        + (md_code("json", json_pretty(args)) if has_args else "")
                    )
                    parts.append(
                        md_details(
                            f"tool: {payload.get('name', '')}".strip(),
                            body,
                            details=details,
                        )
                    )
                elif payload_type in {
                    "function_call_output",
                    "custom_tool_call_output",
                }:
                    call = call_map.get(str(payload.get("call_id")), {})
                    output = payload.get("output")
                    text = output if isinstance(output, str) else json_pretty(output)
                    label = f"tool output: {call.get('name', 'unknown')}".strip()
                    parts.append(
                        md_details(label, md_code("txt", text), details=details)
                    )
            if include_meta and details is not Details.NONE:
                meta = {
                    key: raw.get(key)
                    for key in ("timestamp", "type")
                    if raw.get(key) is not None
                }
                if meta:
                    parts.append(
                        md_details(
                            "meta",
                            md_code("json", json_pretty(meta)),
                            details=details,
                        )
                    )
        return "".join(parts).lstrip()


class AgyBackend:
    name = "agy"
    default_root = Path("~/.gemini/antigravity-cli").expanduser()

    def _db_path(self, root: Path) -> Path:
        return root / "conversation_summaries.db"

    def _connect(self, root: Path) -> sqlite3.Connection | None:
        db_path = self._db_path(root)
        if not db_path.exists():
            return None
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def _parse_workspace_uris(self, raw: Any) -> str:
        if not isinstance(raw, str) or not raw.strip():
            return ""
        try:
            items = json.loads(raw)
        except Exception:
            items = [raw]
        if isinstance(items, str):
            items = [items]
        if not isinstance(items, list):
            return ""
        paths: list[str] = []
        for item in items:
            if not isinstance(item, str) or not item.strip():
                continue
            parsed = urlparse(item)
            path = unquote(parsed.path) if parsed.scheme == "file" else item.strip()
            if path and path not in paths:
                paths.append(path)
        return ", ".join(paths)

    def _normalize_db_ts(self, value: Any) -> str | None:
        if not isinstance(value, str) or not value.strip():
            return None
        text = value.strip()
        if text.startswith("0001-01-01"):
            return None
        return text

    def _load_db_metadata(self, root: Path, stats: Stats) -> dict[str, dict[str, Any]]:
        conn = self._connect(root)
        if conn is None:
            return {}
        meta: dict[str, dict[str, Any]] = {}
        try:
            rows = conn.execute(
                """
                select
                    conversation_id,
                    title,
                    preview,
                    step_count,
                    last_modified_time,
                    workspace_uris,
                    status,
                    source,
                    project_id,
                    agent_name,
                    parent_conversation_id,
                    nesting_depth,
                    last_user_input_time,
                    app_data_dir
                from conversation_summaries
                order by last_modified_time desc, conversation_id desc
                """
            )
            for row in rows:
                stats.db_sessions_scanned += 1
                cid = str(row["conversation_id"])
                meta[cid] = {
                    "conversation_id": cid,
                    "title": (row["title"] or "").strip(),
                    "preview": (row["preview"] or "").strip(),
                    "step_count": int(row["step_count"] or 0),
                    "end_ts": self._normalize_db_ts(row["last_modified_time"]),
                    "last_user_input_time": self._normalize_db_ts(row["last_user_input_time"]),
                    "cwd": self._parse_workspace_uris(row["workspace_uris"]),
                    "status": (row["status"] or "").strip(),
                    "source": (row["source"] or "").strip(),
                    "project_id": (row["project_id"] or "").strip(),
                    "agent_name": (row["agent_name"] or "").strip(),
                    "parent_conversation_id": (row["parent_conversation_id"] or "").strip(),
                    "nesting_depth": int(row["nesting_depth"] or 0),
                    "app_data_dir": (row["app_data_dir"] or "").strip(),
                }
        except sqlite3.Error:
            pass
        finally:
            conn.close()
        return meta

    def _transcript_for_dir(self, session_dir: Path) -> Path | None:
        logs_dir = session_dir / ".system_generated" / "logs"
        for name in ("transcript_full.jsonl", "transcript.jsonl"):
            candidate = logs_dir / name
            if candidate.is_file():
                return candidate
        return None

    def _transcript_path(
        self, root: Path, session_id: str, meta: dict[str, Any] | None = None
    ) -> Path | None:
        candidates = [root / "brain" / session_id, root / session_id]
        app_data_dir = meta.get("app_data_dir") if meta else ""
        if app_data_dir and app_data_dir != root.name:
            candidates.append(root.parent / app_data_dir / "brain" / session_id)
        for session_dir in candidates:
            path = self._transcript_for_dir(session_dir)
            if path is not None:
                return path
        return None

    def _brain_roots(self, root: Path) -> list[Path]:
        brain = root / "brain"
        if brain.is_dir():
            return [brain]
        if root.is_dir():
            return [root]
        return []

    def _discover_sessions(
        self, root: Path, stats: Stats
    ) -> list[tuple[str, Path | None, dict[str, Any] | None]]:
        db_meta = self._load_db_metadata(root, stats)
        transcripts: dict[str, tuple[Path, int]] = {}
        for brain_root in self._brain_roots(root):
            for entry in brain_root.iterdir():
                if not entry.is_dir():
                    continue
                path = self._transcript_for_dir(entry)
                if path is None:
                    continue
                try:
                    info = path.stat()
                except OSError:
                    continue
                if not S_ISREG(info.st_mode):
                    continue
                stats.files_scanned += 1
                if info.st_size == 0:
                    stats.files_empty += 1
                    continue
                transcripts.setdefault(entry.name, (path, info.st_mtime_ns))
        for cid, meta in db_meta.items():
            if cid in transcripts:
                continue
            path = self._transcript_path(root, cid, meta)
            if path is None:
                continue
            try:
                info = path.stat()
            except OSError:
                continue
            if not S_ISREG(info.st_mode):
                continue
            stats.files_scanned += 1
            if info.st_size == 0:
                stats.files_empty += 1
                continue
            transcripts[cid] = (path, info.st_mtime_ns)
        all_ids = set(db_meta) | set(transcripts)
        ordered: list[tuple[tuple[int, str], int, str, Path | None, dict[str, Any] | None]] = []
        for cid in all_ids:
            meta = db_meta.get(cid)
            t_info = transcripts.get(cid)
            path = t_info[0] if t_info else None
            mtime_ns = t_info[1] if t_info else 0
            sort_ts = meta["end_ts"] if meta and meta.get("end_ts") else None
            if sort_ts is None and mtime_ns:
                sort_ts = dt.datetime.fromtimestamp(
                    mtime_ns / 1e9, tz=dt.timezone.utc
                ).isoformat()
            ordered.append((ts_key(sort_ts or TS_MIN), mtime_ns, cid, path, meta))
        ordered.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        return [(cid, path, meta) for _, _, cid, path, meta in ordered]

    def _unwrap_tag(self, text: str, tag: str) -> str:
        match = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", text, re.DOTALL)
        return match.group(1).strip() if match else text.strip()

    def _user_prompt(
        self,
        event: dict[str, Any],
        *,
        allow_warmup: bool,
        allow_local_commands: bool,
    ) -> str:
        if event.get("type") != "USER_INPUT":
            return ""
        content = event.get("content")
        if not isinstance(content, str):
            return ""
        text = self._unwrap_tag(content, "USER_REQUEST")
        if not text:
            return ""
        if (not allow_warmup) and is_warmup(text):
            return ""
        if (not allow_local_commands) and looks_like_local_command(text):
            return ""
        return text

    def _db_fts_matches(
        self, root: Path, session_id: str, width: int, search_re: SearchPattern | None
    ) -> list[str]:
        if search_re is None:
            return []
        conn = self._connect(root)
        if conn is None:
            return []
        lines: list[str] = []
        try:
            for row in conn.execute(
                "select title, workspace, user_body, agent_body from conversations_fts where conversation_id = ?",
                (session_id,),
            ):
                for col in ("title", "workspace", "user_body", "agent_body"):
                    val = row[col]
                    if val:
                        lines.extend(_extract_matching_lines(val, search_re, width))
        except sqlite3.Error:
            pass
        finally:
            conn.close()
        return lines

    def _summary_for_session(
        self,
        *,
        root: Path,
        session_id: str,
        path: Path | None,
        meta: dict[str, Any] | None,
        strict: bool,
        stats: Stats,
        cwd_filter: str,
        since: str,
        until: str,
        max_chars: int,
        include_empty: bool,
        width: int,
        allow_warmup: bool,
        allow_local_commands: bool,
        search_re: SearchPattern | None,
    ) -> SessionSummary | None:
        cwd = meta["cwd"] if meta else ""
        if cwd_filter and cwd_filter not in cwd:
            return None
        if path is not None:
            rows = read_jsonl(path, strict=strict, stats=stats)
            if not rows:
                return None
            summary = SessionSummary(
                session_id=session_id,
                cwd=cwd,
                files_count=1,
                source_kind="jsonl",
            )
            matched_search = search_re is None
            if search_re is not None and meta:
                for field in ("title", "preview", "cwd"):
                    val = meta.get(field)
                    if val and _search_text_matches(val, search_re):
                        matched_search = True
                        _append_search_preview(
                            summary, _extract_matching_lines(val, search_re, width)
                        )
            for _, event in rows:
                stats.events_scanned += 1
                ts = event.get("created_at") or event.get("timestamp")
                if isinstance(ts, str):
                    if summary.start_ts is None or ts_key(ts) < ts_key(summary.start_ts):
                        summary.start_ts = ts
                    if summary.end_ts is None or ts_key(ts) > ts_key(summary.end_ts):
                        summary.end_ts = ts
                if not summary.first_prompt:
                    summary.first_prompt = self._user_prompt(
                        event,
                        allow_warmup=allow_warmup,
                        allow_local_commands=allow_local_commands,
                    )
                if search_re is not None and _search_event_matches(event, search_re):
                    matched_search = True
                    _append_search_preview(
                        summary, _extract_matching_lines(event, search_re, width)
                    )
            if summary.end_ts is None and meta and meta.get("end_ts"):
                summary.end_ts = meta["end_ts"]
            if not summary.first_prompt and meta:
                fallback = meta.get("preview") or meta.get("title") or ""
                if fallback:
                    if (allow_warmup or not is_warmup(fallback)) and (
                        allow_local_commands or not looks_like_local_command(fallback)
                    ):
                        summary.first_prompt = fallback
        else:
            if not meta:
                return None
            if meta["step_count"] == 0 and not include_empty:
                return None
            first_prompt = meta["preview"] or meta["title"]
            if first_prompt:
                if (not allow_warmup) and is_warmup(first_prompt):
                    first_prompt = ""
                if (not allow_local_commands) and looks_like_local_command(first_prompt):
                    first_prompt = ""
            summary = SessionSummary(
                session_id=session_id,
                cwd=cwd,
                start_ts=meta["end_ts"],
                end_ts=meta["end_ts"],
                first_prompt=first_prompt,
                files_count=0,
                source_kind="db",
            )
            matched_search = search_re is None
            if search_re is not None:
                for field in ("title", "preview", "cwd"):
                    val = meta.get(field)
                    if val and _search_text_matches(val, search_re):
                        matched_search = True
                        _append_search_preview(
                            summary, _extract_matching_lines(val, search_re, width)
                        )
                fts_lines = self._db_fts_matches(root, session_id, width, search_re)
                if fts_lines:
                    matched_search = True
                    _append_search_preview(summary, fts_lines)
        if since != TS_MIN or until != TS_MAX:
            if not in_time_range(summary.end_ts or summary.start_ts, since, until):
                return None
        if not matched_search:
            return None
        if not include_empty and not (summary.search_preview or summary.first_prompt):
            return None
        summary.first_prompt = truncate_middle(summary.first_prompt, max_chars)
        return summary

    def list_sessions(self, **kwargs: Any) -> tuple[list[SessionSummary], Stats]:
        root: Path = kwargs["root"]
        strict: bool = kwargs["strict"]
        cwd_filter: str = kwargs["cwd_filter"]
        since: str = kwargs["since"]
        until: str = kwargs["until"]
        limit: int = kwargs["limit"]
        max_chars: int = kwargs["max_chars"]
        include_empty: bool = kwargs["include_empty"]
        width: int = kwargs["width"]
        allow_warmup: bool = kwargs["allow_warmup"]
        allow_local_commands: bool = kwargs["allow_local_commands"]
        search_re: SearchPattern | None = kwargs["search_re"]
        stats = Stats()
        summaries: list[SessionSummary] = []
        for cid, path, meta in self._discover_sessions(root, stats):
            summary = self._summary_for_session(
                root=root,
                session_id=cid,
                path=path,
                meta=meta,
                strict=strict,
                stats=stats,
                cwd_filter=cwd_filter,
                since=since,
                until=until,
                max_chars=max_chars,
                include_empty=include_empty,
                width=width,
                allow_warmup=allow_warmup,
                allow_local_commands=allow_local_commands,
                search_re=search_re,
            )
            if summary is not None:
                summaries.append(summary)
        summaries.sort(
            key=lambda s: (ts_key(s.end_ts or TS_MIN), s.session_id), reverse=True
        )
        if limit > 0:
            summaries = summaries[:limit]
        return summaries, stats

    def stream_sessions(self, **kwargs: Any) -> tuple[Iterable[SessionSummary], Stats]:
        root: Path = kwargs["root"]
        strict: bool = kwargs["strict"]
        cwd_filter: str = kwargs["cwd_filter"]
        since: str = kwargs["since"]
        until: str = kwargs["until"]
        limit: int = kwargs["limit"]
        max_chars: int = kwargs["max_chars"]
        include_empty: bool = kwargs["include_empty"]
        width: int = kwargs["width"]
        allow_warmup: bool = kwargs["allow_warmup"]
        allow_local_commands: bool = kwargs["allow_local_commands"]
        search_re: SearchPattern | None = kwargs["search_re"]
        stats = Stats()

        def iterator() -> Iterable[SessionSummary]:
            emitted_count = 0
            for cid, path, meta in self._discover_sessions(root, stats):
                summary = self._summary_for_session(
                    root=root,
                    session_id=cid,
                    path=path,
                    meta=meta,
                    strict=strict,
                    stats=stats,
                    cwd_filter=cwd_filter,
                    since=since,
                    until=until,
                    max_chars=max_chars,
                    include_empty=include_empty,
                    width=width,
                    allow_warmup=allow_warmup,
                    allow_local_commands=allow_local_commands,
                    search_re=search_re,
                )
                if summary is None:
                    continue
                emitted_count += 1
                yield summary
                if limit > 0 and emitted_count >= limit:
                    return

        return iterator(), stats

    def resolve_session(
        self, *, root: Path, strict: bool, session_id: str
    ) -> tuple[list[str], Stats]:
        del strict
        stats = Stats()
        hits: list[str] = []
        db_meta = self._load_db_metadata(root, stats)
        meta = db_meta.get(session_id)
        if meta is not None:
            hits.append(str(self._db_path(root)))
        path = self._transcript_path(root, session_id, meta)
        if path is not None:
            stats.files_scanned += 1
            hits.append(str(path))
        elif meta is not None:
            app_dir = (
                root.parent / meta["app_data_dir"]
                if meta.get("app_data_dir") and meta["app_data_dir"] != root.name
                else root
            )
            for ext in (".db", ".pb"):
                conv_file = app_dir / "conversations" / f"{session_id}{ext}"
                if conv_file.is_file():
                    hits.append(str(conv_file))
                    break
        return hits, stats

    def collect_events(
        self, *, root: Path, strict: bool, session_id: str
    ) -> tuple[list[SessionEvent], Stats]:
        stats = Stats()
        db_meta = self._load_db_metadata(root, stats)
        meta = db_meta.get(session_id)
        path = self._transcript_path(root, session_id, meta)
        events: list[SessionEvent] = []
        if path is not None:
            stats.files_scanned += 1
            for line_no, event in read_jsonl(path, strict=strict, stats=stats):
                stats.events_scanned += 1
                ts = event.get("created_at") or event.get("timestamp")
                events.append(
                    SessionEvent(
                        session_id=session_id,
                        timestamp=ts if isinstance(ts, str) else TS_MAX,
                        source=SourcePos(str(path), line_no),
                        raw=event,
                    )
                )
                stats.events_matched += 1
        if meta is not None and (events or meta["step_count"] > 0 or meta["title"] or meta["preview"]):
            first_ts = events[0].timestamp if events else (meta["end_ts"] or TS_MIN)
            meta_raw: dict[str, Any] = {
                "type": "SESSION_META",
                "sessionId": session_id,
                "created_at": first_ts,
            }
            for src_key, dst_key in (
                ("cwd", "cwd"),
                ("title", "title"),
                ("preview", "preview"),
                ("parent_conversation_id", "parentConversationId"),
                ("agent_name", "agentName"),
                ("project_id", "projectId"),
                ("app_data_dir", "appDataDir"),
                ("source", "source"),
            ):
                if meta.get(src_key):
                    meta_raw[dst_key] = meta[src_key]
            if meta.get("nesting_depth"):
                meta_raw["nestingDepth"] = meta["nesting_depth"]
            if meta.get("step_count"):
                meta_raw["stepCount"] = meta["step_count"]
            events.insert(
                0,
                SessionEvent(
                    session_id=session_id,
                    timestamp=first_ts,
                    source=SourcePos(str(self._db_path(root)), 1),
                    raw=meta_raw,
                ),
            )
            stats.events_matched += 1
        return events, stats

    def render_markdown(
        self,
        *,
        session_id: str,
        events: list[SessionEvent],
        include_meta: bool,
        details: Details,
        kind_filter: frozenset[str],
    ) -> str:
        cwd = ""
        title = ""
        parent_id = ""
        agent_name = ""
        has_transcript = any(event.raw.get("type") != "SESSION_META" for event in events)
        for event in events:
            raw = event.raw
            if raw.get("type") == "SESSION_META":
                cwd = raw.get("cwd", "") or cwd
                title = raw.get("title", "") or title
                parent_id = raw.get("parentConversationId", "") or parent_id
                agent_name = raw.get("agentName", "") or agent_name
                break
        parts = [_session_header(events, session_id, cwd)]
        if title:
            parts.append(f"\n**title:** {title}\n")
        if parent_id:
            parts.append(f"\n**parent:** `{parent_id}`\n")
        if agent_name:
            parts.append(f"\n**agent:** `{agent_name}`\n")
        pending_tools: list[str] = []
        for event in events:
            raw = event.raw
            event_type = raw.get("type")
            if event_type == "USER_INPUT":
                pending_tools.clear()
            elif event_type == "PLANNER_RESPONSE":
                tool_calls = raw.get("tool_calls")
                if isinstance(tool_calls, list):
                    for call in tool_calls:
                        if isinstance(call, dict):
                            pending_tools.append(str(call.get("name") or ""))
            tool_name = (
                pending_tools.pop(0)
                if event_type == "GENERIC" and pending_tools
                else ""
            )
            if not _matches_kind(event, kind_filter):
                continue
            if event_type == "SESSION_META":
                if not has_transcript:
                    preview = raw.get("preview") or raw.get("title") or ""
                    if isinstance(preview, str) and preview.strip():
                        parts.append(md_heading(2, "session"))
                        parts.append(preview.strip() + "\n")
                continue
            if event_type == "USER_INPUT":
                text = self._user_prompt(
                    raw, allow_warmup=True, allow_local_commands=True
                )
                if text:
                    parts.append(md_heading(2, "user"))
                    parts.append(text + "\n")
            elif event_type == "PLANNER_RESPONSE":
                content = raw.get("content")
                if isinstance(content, str) and content.strip():
                    parts.append(md_heading(2, "assistant"))
                    parts.append(content.rstrip() + "\n")
                if details is not Details.NONE:
                    thinking = raw.get("thinking")
                    if isinstance(thinking, str) and thinking.strip():
                        parts.append(
                            md_details("thinking", thinking.rstrip(), details=details)
                        )
                    tool_calls = raw.get("tool_calls")
                    if isinstance(tool_calls, list):
                        for call in tool_calls:
                            if not isinstance(call, dict):
                                continue
                            name = str(call.get("name") or "")
                            args = call.get("args")
                            body = ""
                            if (
                                name == "run_command"
                                and isinstance(args, dict)
                                and isinstance(args.get("CommandLine"), str)
                            ):
                                body += md_code("bash", args["CommandLine"])
                            if args is not None and args != {}:
                                body += md_code("json", json_pretty(args))
                            parts.append(
                                md_details(
                                    f"tool: {name}".strip(), body, details=details
                                )
                            )
            elif details is Details.NONE:
                continue
            elif event_type == "GENERIC":
                label = f"tool result: {tool_name}".strip() if tool_name else "tool result"
                exit_code = raw.get("exit_code")
                error = raw.get("error")
                if isinstance(exit_code, int) and exit_code != 0:
                    label += f" (exit {exit_code})"
                elif error or raw.get("status") == "ERROR":
                    label += " (error)"
                body_parts: list[str] = []
                if isinstance(exit_code, int):
                    body_parts.append(f"**exit_code:** {exit_code}\n\n")
                if isinstance(error, str) and error.strip():
                    body_parts.append(f"**error:** {error.strip()}\n\n")
                content = raw.get("content")
                if isinstance(content, str) and content.strip():
                    body_parts.append(md_code("txt", content))
                if body_parts:
                    parts.append(md_details(label, "".join(body_parts), details=details))
            elif event_type == "SYSTEM_MESSAGE":
                content = raw.get("content")
                if isinstance(content, str) and content.strip():
                    body = self._unwrap_tag(content, "SYSTEM_MESSAGE")
                    parts.append(md_details("system", body, details=details))
            elif event_type == "ERROR_MESSAGE":
                error = raw.get("error") or raw.get("content")
                if isinstance(error, str) and error.strip():
                    parts.append(
                        md_details("error", md_code("txt", error), details=details)
                    )
            elif event_type == "CHECKPOINT":
                content = raw.get("content")
                if isinstance(content, str) and content.strip():
                    parts.append(
                        md_details("checkpoint", content.rstrip(), details=details)
                    )
            if include_meta and details is not Details.NONE:
                meta = {
                    key: raw.get(key)
                    for key in (
                        "created_at",
                        "step_index",
                        "type",
                        "source",
                        "status",
                        "model",
                        "input_tokens",
                        "cache_read_tokens",
                        "output_tokens",
                        "exit_code",
                    )
                    if raw.get(key) is not None
                }
                if meta:
                    parts.append(
                        md_details(
                            "meta",
                            md_code("json", json_pretty(meta)),
                            details=details,
                        )
                    )
        return "".join(parts).lstrip()


BACKENDS: dict[str, Backend] = {
    "claude": ClaudeBackend(),
    "copilot": CopilotBackend(),
    "codex": CodexBackend(),
    "agy": AgyBackend(),
}


def extract_prompts(
    backend: Backend, events: list[SessionEvent], kind_filter: frozenset[str] = frozenset()
) -> list[tuple[str, bool, str]]:
    """Return (unfenced text, is_steering, timestamp) per user prompt. updateprompts.py uses this."""
    legacy_user = any(
        e.raw.get("type") == "event_msg" and _event_kind(e.raw) == "user"
        for e in events
    )
    prompts: list[tuple[str, bool, str]] = []
    # State for steering detection across backends:
    claude_queue_pending = False
    claude_queue_saw_work = False
    copilot_busy = False
    copilot_saw_user = False
    codex_seen_turns: set[str] = set()
    codex_busy = False
    codex_saw_user = False
    agy_busy = False
    agy_saw_user = False

    for event in events:
        raw = event.raw
        raw_type = raw.get("type")
        text = ""
        is_steering = False

        if isinstance(backend, ClaudeBackend):
            if raw_type == "queue-operation":
                op = raw.get("operation")
                content = str(raw.get("content") or "").strip()
                if op == "enqueue" and content and not content.startswith(CLAUDE_INTERNAL_QUEUE_PREFIXES):
                    claude_queue_pending = True
                    claude_queue_saw_work = False
                elif op == "remove":
                    claude_queue_pending = False
                    claude_queue_saw_work = False
                continue
            if raw_type == "assistant" and raw.get("isSidechain") is not True:
                if claude_queue_pending:
                    claude_queue_saw_work = True
                continue
            queued = _claude_queued_prompt_text(raw)
            if queued:
                if not looks_like_local_command(queued):
                    text = queued
                    is_steering = True
            elif raw_type == "user":
                text = backend._first_prompt(
                    raw, allow_warmup=True, allow_local_commands=False
                )
                if text:
                    is_steering = (raw.get("promptSource") == "queued") or (
                        claude_queue_pending and claude_queue_saw_work
                    )
                    claude_queue_pending = False
                    claude_queue_saw_work = False

        elif isinstance(backend, CopilotBackend):
            if raw_type in {"assistant.turn_start", "tool.execution_start"}:
                if copilot_saw_user:
                    copilot_busy = True
                continue
            if raw_type == "abort":
                copilot_busy = False
                continue
            if raw_type == "assistant.message":
                data = raw.get("data")
                if isinstance(data, dict):
                    if data.get("toolRequests"):
                        if copilot_saw_user:
                            copilot_busy = True
                    elif str(data.get("content") or "").strip():
                        copilot_busy = False
                continue
            if raw_type == "user.message":
                data = raw.get("data")
                if isinstance(data, dict) and data.get("source") in (None, "user"):
                    candidate = data.get("content", "")
                    if (
                        isinstance(candidate, str)
                        and candidate.strip()
                        and not backend._is_injected_user_text(candidate)
                        and not looks_like_local_command(candidate)
                    ):
                        text = candidate
                        is_steering = (
                            bool(raw.get("steering"))
                            if "turnIndex" in raw
                            else (bool(raw.get("steering")) or copilot_busy)
                        )
                        copilot_saw_user = True

        elif isinstance(backend, CodexBackend):
            payload = raw.get("payload")
            if isinstance(payload, dict):
                if raw_type == "event_msg":
                    pt = payload.get("type")
                    if pt in {"task_started", "agent_reasoning"} and codex_saw_user:
                        codex_busy = True
                    elif pt in {"task_complete", "turn_complete", "turn_aborted", "agent_message"}:
                        codex_busy = False
                    elif pt == "user_message":
                        candidate = payload.get("message", "")
                        if isinstance(candidate, str) and candidate.strip():
                            text = candidate
                            is_steering = codex_busy
                            codex_saw_user = True
                elif raw_type == "response_item":
                    pt = payload.get("type")
                    if pt in {"function_call", "custom_tool_call"} and codex_saw_user:
                        codex_busy = True
                    elif pt == "message" and payload.get("role") == "assistant":
                        codex_busy = False
                    elif not legacy_user and pt == "message" and payload.get("role") == "user":
                        candidate = backend._response_message_text(payload, "user")
                        if candidate:
                            text = candidate
                            meta = payload.get("internal_chat_message_metadata_passthrough")
                            turn_id = meta.get("turn_id") if isinstance(meta, dict) else None
                            if isinstance(turn_id, str) and turn_id:
                                is_steering = turn_id in codex_seen_turns
                                codex_seen_turns.add(turn_id)
                            else:
                                is_steering = codex_busy
                            codex_saw_user = True

        elif isinstance(backend, AgyBackend):
            if raw.get("status") in {"CANCELED", "CANCELLED"}:
                agy_busy = False
                continue
            if raw_type == "PLANNER_RESPONSE":
                if raw.get("tool_calls"):
                    if agy_saw_user:
                        agy_busy = True
                elif raw.get("status") != "ERROR":
                    agy_busy = False
                continue
            if raw_type == "GENERIC":
                if agy_saw_user:
                    agy_busy = True
                continue
            if raw_type == "USER_INPUT":
                candidate = backend._user_prompt(
                    raw, allow_warmup=True, allow_local_commands=False
                )
                if candidate:
                    text = candidate
                    is_steering = (
                        bool(
                            raw.get("steering")
                            or raw.get("is_queued_message")
                            or raw.get("isQueuedMessage")
                        )
                        or agy_busy
                    )
                    agy_saw_user = True

        if not _matches_kind(event, kind_filter):
            continue
        if not isinstance(text, str) or not text.strip():
            continue
        prompts.append((text.strip(), is_steering, event.timestamp))
    return prompts


def fence_prompt(text: str) -> str:
    """Wrap a prompt in a code fence if its own headings or --- would break the prompts file."""
    if "---" in text or re.search(r"(?m)^ {0,3}(?:#{1,6}(?:\s|$)|=+\s*$)", text):
        fence = "`" * max(3, max((len(m) for m in re.findall(r"`+", text)), default=0) + 1)
        return f"{fence}\n{text}\n{fence}"
    return text


def render_prompts(
    backend: Backend, events: list[SessionEvent], kind_filter: frozenset[str]
) -> str:
    parts: list[str] = []
    for idx, (text, is_steering, _) in enumerate(extract_prompts(backend, events, kind_filter)):
        if idx > 0:
            parts.append("\n\n--- <!-- steering -->\n\n" if is_steering else "\n\n---\n\n")
        parts.append(fence_prompt(text))
    return "".join(parts)


def build_app(backend: Backend) -> typer.Typer:
    app = typer.Typer(add_completion=False)

    @app.command("ls")
    @app.command("list", hidden=True)
    def list_sessions(
        root: Path = typer.Option(
            backend.default_root, help=f"Log root (default: {backend.default_root})."
        ),
        strict: bool = typer.Option(False, help="Fail fast on invalid JSON lines."),
        stats: bool = typer.Option(False, help="Print scan stats as JSON to stderr."),
        cwd: str = typer.Option(
            "", help="Only show sessions whose cwd contains this substring."
        ),
        since: str = typer.Option(
            TS_MIN, help="Keep sessions on/after this timestamp (ISO8601)."
        ),
        until: str = typer.Option(
            TS_MAX, help="Keep sessions on/before this timestamp (ISO8601)."
        ),
        limit: int = typer.Option(0, help="Show at most N sessions (0 = no limit)."),
        max_chars: int = typer.Option(
            500, help="Truncate the displayed first prompt to N characters."
        ),
        width: int = typer.Option(
            80, help="Truncate displayed search-match lines to this total width."
        ),
        include_empty: bool = typer.Option(
            False, help="Include sessions even if no prompt is found."
        ),
        allow_warmup: bool = typer.Option(
            False, help="Allow 'Warmup' as the first prompt."
        ),
        allow_local_commands: bool = typer.Option(
            False, help="Allow local-command XML/stdout as the first prompt."
        ),
        search: str = typer.Option(
            "",
            help="Search session content. Use /pattern/ or /pattern/i for regex; plain text is a fast case-insensitive substring search.",
        ),
    ) -> None:
        colors = Colors()
        try:
            search_re = _parse_search_pattern(search)
        except re.error as exc:
            raise typer.BadParameter(f"Invalid regex: {exc}") from exc
        args = dict(
            root=root.expanduser(),
            strict=strict,
            cwd_filter=cwd,
            since=since,
            until=until,
            limit=limit,
            max_chars=max_chars,
            width=width,
            include_empty=include_empty,
            allow_warmup=allow_warmup,
            allow_local_commands=allow_local_commands,
            search_re=search_re,
        )
        if _can_stream_ls(cwd_filter=cwd, since=since, until=until, search_re=search_re):
            summaries, summary_stats = backend.stream_sessions(**args)
        else:
            buffered, summary_stats = backend.list_sessions(**args)
            summaries = buffered
        for summary in summaries:
            _print_summary(summary, colors)
        if stats:
            print(json_pretty(dataclasses.asdict(summary_stats)), file=sys.stderr)

    @app.command()
    def resolve(
        session_id: str = typer.Argument(..., help="Session ID to resolve."),
        root: Path = typer.Option(
            backend.default_root, help=f"Log root (default: {backend.default_root})."
        ),
        strict: bool = typer.Option(False, help="Fail fast on invalid JSON lines."),
        stats: bool = typer.Option(False, help="Print scan stats as JSON to stderr."),
    ) -> None:
        hits, resolve_stats = backend.resolve_session(
            root=root.expanduser(), strict=strict, session_id=session_id
        )
        if not hits:
            if stats:
                print(json_pretty(dataclasses.asdict(resolve_stats)), file=sys.stderr)
            raise typer.Exit(code=3)
        for hit in hits:
            print(hit)
        if stats:
            print(json_pretty(dataclasses.asdict(resolve_stats)), file=sys.stderr)

    kind_help = {
        "claude": "user, assistant, system. Tool calls and thinking are assistant; tool results are user.",
        "codex": "session, context, user, assistant, reasoning, tool.",
        "copilot": "session, user, assistant, tool, skill, hook. Reasoning is assistant.",
        "agy": "session, user, assistant, tool, system, error, checkpoint. Thinking and tool calls are assistant.",
    }.get(backend.name, "")

    @app.command("prompts")
    @app.command("md")
    def md(
        ctx: typer.Context,
        session_ids: list[str] = typer.Argument(..., help="Session IDs to render."),
        root: Path = typer.Option(
            backend.default_root, help=f"Log root (default: {backend.default_root})."
        ),
        strict: bool = typer.Option(False, help="Fail fast on invalid JSON lines."),
        stats: bool = typer.Option(False, help="Print scan stats as JSON to stderr."),
        out: str = typer.Option("-", help="Output path or '-' for stdout."),
        include_meta: bool = typer.Option(
            False, help="Include per-event metadata when details are open or closed."
        ),
        details: Details = typer.Option(
            Details.NONE,
            help="Optional blocks such as tool calls and reasoning: expanded, collapsed, or omitted.",
        ),
        kind: list[str] | None = typer.Option(
            None,
            "--kind",
            help=f"Filter by event kind (comma-separated or repeated). Markdown kinds: {kind_help}",
        ),
    ) -> None:
        total_stats = Stats()
        markdowns: list[str] = []
        for session_id in session_ids:
            events, event_stats = backend.collect_events(
                root=root.expanduser(), strict=strict, session_id=session_id
            )
            _merge_stats(total_stats, event_stats)
            if not events:
                if stats:
                    print(json_pretty(dataclasses.asdict(total_stats)), file=sys.stderr)
                raise typer.Exit(code=3)
            content = (
                render_prompts(backend, events, _parse_kind_filters(kind)) if ctx.command.name == "prompts" else backend.render_markdown(
                    session_id=session_id,
                    events=events,
                    include_meta=include_meta,
                    details=details,
                    kind_filter=_parse_kind_filters(kind),
                ).rstrip()
            )
            commands = {
                "codex": "codex resume",
                "claude": "claude --resume",
                "copilot": "copilot --resume",
                "agy": "agy --resume",
            }
            if backend.name in commands:
                content = "\n\n".join(filter(None, [content, f"<!-- {commands[backend.name]} {events[0].session_id} -->"]))
            markdowns.append(content)
        markdown = "\n\n".join(part for part in markdowns if part)
        if out == "-" or not out:
            sys.stdout.write(markdown)
        else:
            Path(out).write_text(markdown, encoding="utf-8")
        if stats:
            print(json_pretty(dataclasses.asdict(total_stats)), file=sys.stderr)

    @app.command()
    def dump(
        session_id: str = typer.Argument(..., help="Session ID to dump."),
        root: Path = typer.Option(
            backend.default_root, help=f"Log root (default: {backend.default_root})."
        ),
        strict: bool = typer.Option(False, help="Fail fast on invalid JSON lines."),
        stats: bool = typer.Option(False, help="Print scan stats as JSON to stderr."),
        kind: list[str] | None = typer.Option(
            None,
            "--kind",
            help="Only include event kinds matching these comma-separated or repeated values.",
        ),
    ) -> None:
        events, event_stats = backend.collect_events(
            root=root.expanduser(), strict=strict, session_id=session_id
        )
        if not events:
            if stats:
                print(json_pretty(dataclasses.asdict(event_stats)), file=sys.stderr)
            raise typer.Exit(code=3)
        kind_filter = _parse_kind_filters(kind)
        for event in events:
            if not _matches_kind(event, kind_filter):
                continue
            obj = dict(event.raw)
            obj["_source"] = {
                "file": event.source.file_path,
                "line": event.source.line_no,
            }
            sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
        if stats:
            print(json_pretty(dataclasses.asdict(event_stats)), file=sys.stderr)

    return app


def build_root_app(backends: dict[str, Backend] | None = None) -> typer.Typer:
    app = typer.Typer(add_completion=False)
    for name, backend in (backends or BACKENDS).items():
        app.add_typer(build_app(backend), name=name)
    return app


def run_backend(name: str) -> None:
    backend = BACKENDS[name]
    app = build_app(backend)
    app()


if __name__ == "__main__":
    build_root_app()()
