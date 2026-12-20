from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
import sys

import pytest
from typer.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agentlog import (
    AgyBackend,
    ClaudeBackend,
    CopilotBackend,
    CodexBackend,
    Details,
    SearchPattern,
    SessionEvent,
    SessionSummary,
    SourcePos,
    Stats,
    _extract_matching_lines,
    _event_kind,
    _parse_kind_filters,
    _parse_search_pattern,
    _truncate_search_line,
    build_app,
    build_root_app,
    zstd,
)


RUNNER = CliRunner()


class FakeBackend:
    name = "fake"
    default_root = Path("/tmp/fake")

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.last_kind_filter: frozenset[str] = frozenset()
        self.last_search_pattern: str | None = None

    def stream_sessions(self, **_: object):
        search_re = _.get("search_re")
        width = _["width"]
        self.calls.append("stream")
        self.last_search_pattern = None if search_re is None else search_re.pattern
        search_preview = ""
        if search_re is not None:
            lines = _extract_matching_lines(
                "Needle really long matching content that should be truncated for display",
                search_re,
                width,
            )
            search_preview = "\n".join(lines)
        matches = search_re is None or bool(search_preview)
        return (
            iter(
                [
                    SessionSummary(
                        session_id="streamed-session",
                        cwd="/tmp/project",
                        end_ts="2026-04-01T00:00:00Z",
                        first_prompt="Stream this output",
                        search_preview=search_preview,
                        files_count=2,
                        source_kind="jsonl",
                    )
                ]
                if matches
                else []
            ),
            Stats(),
        )

    def list_sessions(self, **_: object):
        search_re = _.get("search_re")
        width = _["width"]
        self.calls.append("list")
        self.last_search_pattern = None if search_re is None else search_re.pattern
        search_preview = ""
        if search_re is not None:
            lines = _extract_matching_lines(
                "Buffer Needle content used for filtered output",
                search_re,
                width,
            )
            search_preview = "\n".join(lines)
        matches = search_re is None or bool(search_preview)
        return (
            (
                [
                    SessionSummary(
                        session_id="buffered-session",
                        cwd="/tmp/project",
                        end_ts="2026-04-01T00:00:00Z",
                        first_prompt="Buffer this output",
                        search_preview=search_preview,
                        files_count=1,
                        source_kind="jsonl",
                    )
                ]
                if matches
                else []
            ),
            Stats(),
        )

    def resolve_session(self, **_: object):
        raise AssertionError("resolve_session should not be called in ls tests")

    def collect_events(self, **_: object):
        session_id = _["session_id"]
        return (
            [
                SessionEvent(
                    session_id=session_id,
                    timestamp="2026-04-01T00:00:00Z",
                    source=SourcePos("/tmp/fake.jsonl", 1),
                    raw={"type": "user"},
                ),
                SessionEvent(
                    session_id=session_id,
                    timestamp="2026-04-01T00:00:01Z",
                    source=SourcePos("/tmp/fake.jsonl", 2),
                    raw={"type": "assistant"},
                ),
                SessionEvent(
                    session_id=session_id,
                    timestamp="2026-04-01T00:00:02Z",
                    source=SourcePos("/tmp/fake.jsonl", 3),
                    raw={"type": "system"},
                ),
            ],
            Stats(),
        )

    def render_markdown(
        self,
        *,
        session_id: str,
        events: list[SessionEvent],
        include_meta: bool,
        details: Details,
        kind_filter: frozenset[str],
    ):
        del include_meta, details
        self.last_kind_filter = kind_filter
        return f"# {session_id}\n" + "\n".join(
            _event_kind(event.raw)
            for event in events
            if not kind_filter or _event_kind(event.raw) in kind_filter
        )


def test_ls_streams_by_default() -> None:
    backend = FakeBackend()

    result = RUNNER.invoke(build_app(backend), ["ls"])

    assert result.exit_code == 0, result.stdout
    assert backend.calls == ["stream"]
    assert "streamed-session" in result.stdout
    assert "Stream this output" in result.stdout


def test_ls_uses_buffered_path_when_filters_require_global_scan() -> None:
    backend = FakeBackend()

    result = RUNNER.invoke(build_app(backend), ["ls", "--cwd", "/tmp"])

    assert result.exit_code == 0, result.stdout
    assert backend.calls == ["list"]
    assert "buffered-session" in result.stdout
    assert "Buffer this output" in result.stdout


def test_root_app_routes_backend_subcommands() -> None:
    backend = FakeBackend()

    result = RUNNER.invoke(build_root_app({"claude": backend}), ["claude", "ls"])

    assert result.exit_code == 0, result.stdout
    assert backend.calls == ["stream"]
    assert "streamed-session" in result.stdout


@pytest.mark.parametrize("flags", [[], ["--search", "needle"], ["--since", "2026-09-02"]])
def test_claude_ls_surfaces_recent_sessions_before_applying_limit(
    tmp_path: Path, flags: list[str]
) -> None:
    for index, (project, session, day) in enumerate([
        ("a-project", "old", "09-01"),
        ("z-project", "a-recent", "11-23"),
        ("z-project", "z-newest", "11-24"),
    ], start=1):
        path = tmp_path / project / f"{session}.jsonl"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({
            "sessionId": session,
            "type": "user",
            "timestamp": f"2026-{day}T00:00:00Z",
            "message": {"content": "Find the needle"},
        }) + "\n")
        os.utime(path, (index, index))

    result = RUNNER.invoke(
        build_app(ClaudeBackend()), ["ls", "--root", str(tmp_path), "--limit", "2", *flags]
    )

    assert result.exit_code == 0, result.output
    assert [line.split()[1] for line in result.stdout.splitlines() if line.startswith("# ")] == [
        "z-newest", "a-recent"
    ]


def test_parse_kind_filters_accepts_commas_and_repeated_values() -> None:
    assert _parse_kind_filters(["user,system", "assistant", "system"]) == frozenset(
        {"user", "system", "assistant"}
    )


def test_md_kind_filter_accepts_comma_separated_values() -> None:
    backend = FakeBackend()

    result = RUNNER.invoke(build_app(backend), ["md", "session-1", "--kind", "user,system"])

    assert result.exit_code == 0, result.stdout
    assert backend.last_kind_filter == frozenset({"user", "system"})
    assert result.stdout.splitlines() == ["# session-1", "user", "system"]


def test_dump_kind_filter_accepts_repeated_flags() -> None:
    backend = FakeBackend()

    result = RUNNER.invoke(
        build_app(backend),
        ["dump", "session-1", "--kind", "user", "--kind", "system"],
    )

    assert result.exit_code == 0, result.stdout
    payloads = [json.loads(line) for line in result.stdout.splitlines()]
    assert [payload["type"] for payload in payloads] == ["user", "system"]


def test_md_accepts_multiple_session_ids() -> None:
    backend = FakeBackend()

    result = RUNNER.invoke(build_app(backend), ["md", "session-1", "session-2"])

    assert result.exit_code == 0, result.stdout
    assert "# session-1" in result.stdout
    assert "# session-2" in result.stdout


@pytest.mark.parametrize("backend,events,command", [
    (ClaudeBackend(), [
        {"type": "user", "message": {"content": "First"}},
        {"type": "user", "isMeta": True, "message": {"content": "Hidden"}},
        {"type": "user", "message": {"content": "# Heading\n```\n---\n```"}},
    ], "claude --resume"),
    (CopilotBackend(), [
        {"type": "user.message", "data": {"content": "First"}},
        {"type": "assistant.message", "data": {"content": "Hidden"}},
        {"type": "user.message", "data": {"content": "# Heading\n```\n---\n```"}},
    ], "copilot --resume"),
    (CodexBackend(), [
        {"type": "event_msg", "payload": {"type": "user_message", "message": "First"}},
        {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Hidden"}]}},
        {"type": "event_msg", "payload": {"type": "user_message", "message": "# Heading\n```\n---\n```"}},
    ], "codex resume"),
    (AgyBackend(), [
        {"type": "USER_INPUT", "content": "<USER_REQUEST>\nFirst\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\nnow\n</ADDITIONAL_METADATA>"},
        {"type": "PLANNER_RESPONSE", "content": "Hidden"},
        {"type": "USER_INPUT", "content": "<USER_REQUEST>\n# Heading\n```\n---\n```\n</USER_REQUEST>"},
    ], "agy --resume"),
])
def test_prompts_and_md_resume(backend, events, command, tmp_path: Path) -> None:
    session_events = [SessionEvent("actual-id", "", SourcePos("log", i), raw) for i, raw in enumerate(events)]
    backend.collect_events = lambda **_: (session_events, Stats())
    result = RUNNER.invoke(build_app(backend), ["prompts", "id", "--out", str(tmp_path / "out.md")])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "out.md").read_text() == f"First\n\n---\n\n````\n# Heading\n```\n---\n```\n````\n\n<!-- {command} actual-id -->"
    result = RUNNER.invoke(build_app(backend), ["md", "id"])
    assert result.exit_code == 0, result.output
    assert result.stdout.endswith(f"<!-- {command} actual-id -->")


def test_claude_md_preserves_semantic_roles_thinking_and_artifacts() -> None:
    backend = ClaudeBackend()

    def event(type_: str, content: object = None, **raw: object) -> SessionEvent:
        if content is not None:
            raw["message"] = {"content": content}
        return SessionEvent(
            "session-1", "", SourcePos("main.jsonl", 1), {"type": type_, **raw}
        )

    events = [
        event("user", "Human prompt"),
        event("user", "Skill context", isMeta=True),
        event("user", "Delegated task", isSidechain=True, agentId="abcd"),
        event(
            "assistant",
            [
                {"type": "thinking", "thinking": "Inspect first"},
                {"type": "text", "text": "Subagent answer"},
            ],
            isSidechain=True,
            agentId="abcd",
        ),
        event("user", [{"type": "tool_result", "content": "Tool output"}]),
        event("custom-title", customTitle="Useful session"),
        event(
            "frame-link",
            title="Dashboard",
            frameUrl="https://example.com/artifact",
        ),
    ]
    markdown = backend.render_markdown(
        session_id="session-1",
        events=events,
        include_meta=False,
        details=Details.CLOSED,
        kind_filter=frozenset(),
    )

    assert "**title:** Useful session" in markdown
    assert "**artifact:** [Dashboard](https://example.com/artifact)" in markdown
    assert "## user\n\nHuman prompt" in markdown
    assert "## meta\n\nSkill context" in markdown
    assert "## subagent abcd: user\n\nDelegated task" in markdown
    assert "## subagent abcd: assistant\n\nSubagent answer" in markdown
    assert "<summary><strong>subagent abcd: assistant: thinking</strong></summary>" in markdown
    assert "<summary><strong>tool result</strong></summary>" in markdown
    assert "user: tool result" not in markdown
    assert not backend._first_prompt(
        events[2].raw, allow_warmup=False, allow_local_commands=False
    )




def test_codex_md_supports_current_schema_without_duplicating_legacy_chat() -> None:
    backend = CodexBackend()

    def event(type_: str, payload: dict[str, object]) -> SessionEvent:
        return SessionEvent("s", "", SourcePos("log", 1), {"type": type_, "payload": payload})

    def message(role: str, text: str, kinds: list[str] | None = None) -> SessionEvent:
        payload: dict[str, object] = {
            "type": "message",
            "role": role,
            "content": [{"type": "input_text" if role == "user" else "output_text", "text": text}],
        }
        if kinds:
            payload["internal_chat_message_metadata_passthrough"] = {"content_item_kinds": kinds}
        return event("response_item", payload)

    current = [
        message("user", "Injected instructions", ["agents_md.instructions"]),
        message("user", "Human prompt", ["user.text"]),
        message("assistant", "Progress update"),
        event("response_item", {"type": "custom_tool_call", "name": "exec", "call_id": "c", "input": "await tools.exec_command({cmd: 'pwd'})"}),
        event("response_item", {"type": "custom_tool_call_output", "call_id": "c", "output": "done"}),
        event("response_item", {"type": "agent_message", "author": "/root/research", "content": [{"type": "input_text", "text": "Subagent finding"}]}),
    ]
    markdown = backend.render_markdown(
        session_id="s", events=current, include_meta=False, details=Details.CLOSED, kind_filter=frozenset()
    )
    assert "Injected instructions" not in markdown
    assert "## user\n\nHuman prompt" in markdown
    assert "## assistant\n\nProgress update" in markdown
    assert "await tools.exec_command({cmd: 'pwd'})" in markdown
    assert "tool output: exec" in markdown
    assert "## subagent /root/research\n\nSubagent finding" in markdown

    legacy = [
        event("event_msg", {"type": "user_message", "message": "Legacy user"}),
        message("user", "Duplicate user"),
        event("event_msg", {"type": "agent_message", "message": "Legacy assistant"}),
        message("assistant", "Duplicate assistant"),
    ]
    markdown = backend.render_markdown(
        session_id="s", events=legacy, include_meta=False, details=Details.CLOSED, kind_filter=frozenset()
    )
    assert "Legacy user" in markdown and "Duplicate user" not in markdown
    assert "Legacy assistant" in markdown and "Duplicate assistant" not in markdown


@pytest.mark.parametrize("compressed, archived", [(False, False), (True, False), (True, True)])
def test_codex_ls_finds_current_schema_user_prompt(
    tmp_path: Path, compressed: bool, archived: bool
) -> None:
    session_id = "01a05c7a-3806-7b22-be3e-74de0971b68e"
    directory = (
        tmp_path / "archived_sessions"
        if archived
        else tmp_path / "sessions" / "2026" / "09" / "01"
    )
    path = directory / ("session.jsonl.zst" if compressed else "session.jsonl")
    path.parent.mkdir(parents=True)
    content = (
        json.dumps(
            {
                "timestamp": "2026-09-01T10:18:28Z",
                "type": "session_meta",
                "payload": {
                    "id": session_id,
                    "cwd": "/tmp/project",
                },
            }
        )
        + "\n"
        + json.dumps(
            {
                "timestamp": "2026-09-01T10:22:23Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "Human prompt"}],
                    "internal_chat_message_metadata_passthrough": {
                        "content_item_kinds": ["user.text"]
                    },
                },
            }
        )
        + "\n"
    )
    if compressed:
        with zstd.open(path, "wb") as stream:
            stream.write(content.encode())
    else:
        path.write_text(content, encoding="utf-8")

    result = RUNNER.invoke(
        build_app(CodexBackend()), ["ls", "--root", str(tmp_path)]
    )

    assert result.exit_code == 0, result.stdout
    assert session_id in result.stdout
    assert "Human prompt" in result.stdout
    for command, expected in (("resolve", str(path)), ("dump", "Human prompt")):
        result = RUNNER.invoke(build_app(CodexBackend()), [command, session_id, "--root", str(tmp_path)])
        assert result.exit_code == 0, result.stdout
        assert expected in result.stdout
    result = RUNNER.invoke(build_app(CodexBackend()), ["ls", "--root", str(tmp_path), "--search", "Human prompt"])
    assert result.exit_code == 0, result.stdout
    assert session_id in result.stdout


def test_ls_search_streams_search_results() -> None:
    backend = FakeBackend()

    result = RUNNER.invoke(build_app(backend), ["ls", "--search", "Needle"])

    assert result.exit_code == 0, result.stdout
    assert backend.calls == ["stream"]
    assert backend.last_search_pattern == "Needle"
    assert "streamed-session" in result.stdout
    assert "Needle really long matching content" in result.stdout
    assert "Stream this output" not in result.stdout


def test_parse_search_pattern_defaults_to_case_insensitive_substring() -> None:
    search = _parse_search_pattern("auth.")

    assert isinstance(search, SearchPattern)
    assert search.pattern == "auth."
    assert search.search("prefix AUTH.suffix")
    assert not search.search("prefix autx.suffix")


def test_parse_search_pattern_supports_regex_delimiters_and_i_flag() -> None:
    search = _parse_search_pattern(r"/auth./i")

    assert isinstance(search, SearchPattern)
    assert search.pattern == r"/auth./i"
    assert search.search("AUTHx")
    assert not search.search("autx")


def test_parse_search_pattern_supports_case_sensitive_regex() -> None:
    search = _parse_search_pattern(r"/auth./")

    assert isinstance(search, SearchPattern)
    assert search.search("authx")
    assert not search.search("AUTHx")


def test_search_output_truncates_lines_to_width() -> None:
    backend = FakeBackend()

    result = RUNNER.invoke(build_app(backend), ["ls", "--search", "Needle", "--width", "20"])

    assert result.exit_code == 0, result.stdout
    assert "Needle really..." in result.stdout
    assert "Needle really long matching content" not in result.stdout


def test_truncate_search_line_uses_ellipsis() -> None:
    assert _truncate_search_line("abcdefghijkl", 8) == "abcde..."


@pytest.mark.parametrize("option", [[], ["--details=none"], ["--details=closed"], ["--details=open"]])
def test_copilot_md_details_modes(tmp_path: Path, option: list[str]) -> None:
    root = tmp_path / "copilot"
    root.mkdir()
    conn = sqlite3.connect(root / "session-store.db")
    conn.execute(
        """
        create table sessions (
            id text primary key,
            cwd text,
            repository text,
            branch text,
            summary text,
            created_at text,
            updated_at text,
            host_type text
        )
        """
    )
    conn.execute(
        """
        create table turns (
            session_id text,
            turn_index integer,
            user_message text,
            assistant_response text,
            timestamp text
        )
        """
    )
    conn.execute(
        """
        insert into sessions (id, cwd, repository, branch, summary, created_at, updated_at, host_type)
        values (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "session-1",
            "/tmp/project",
            "owner/repo",
            "main",
            "Summary",
            "2026-04-01T00:00:00Z",
            "2026-04-01T00:00:10Z",
            "github",
        ),
    )
    conn.execute(
        """
        insert into turns (session_id, turn_index, user_message, assistant_response, timestamp)
        values (?, ?, ?, ?, ?)
        """,
        (
            "session-1",
            0,
            "User asks",
            "Assistant replies",
            "2026-04-01T00:00:05Z",
        ),
    )
    conn.commit()
    conn.close()

    events_path = root / "session-state" / "session-1" / "events.jsonl"
    events_path.parent.mkdir(parents=True)
    rows = [
        {
            "type": "assistant.message",
            "timestamp": "2026-04-01T00:00:05Z",
            "data": {
                "content": "Assistant replies",
                "reasoningText": "Step-by-step reasoning",
                "toolRequests": [
                    {
                        "toolCallId": "tool-1",
                        "name": "read_bash",
                        "arguments": {"shellId": "abc"},
                    }
                ],
            },
        },
        {
            "type": "tool.execution_start",
            "timestamp": "2026-04-01T00:00:06Z",
            "data": {
                "toolCallId": "tool-1",
                "toolName": "read_bash",
                "arguments": {"shellId": "abc"},
            },
        },
        {
            "type": "tool.execution_complete",
            "timestamp": "2026-04-01T00:00:07Z",
            "data": {
                "toolCallId": "tool-1",
                "success": True,
                "result": {"content": "tool output"},
            },
        },
        {
            "type": "skill.invoked",
            "timestamp": "2026-04-01T00:00:08Z",
            "data": {
                "name": "plan",
                "path": "/tmp/skills/plan/SKILL.md",
                "content": "# plan",
            },
        },
        {
            "type": "hook.start",
            "timestamp": "2026-04-01T00:00:09Z",
            "data": {"hookType": "postToolUse", "input": {"toolName": "read_bash"}},
        },
    ]
    with events_path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row))
            handle.write("\n")

    result = RUNNER.invoke(
        build_app(CopilotBackend()), ["md", "session-1", "--root", str(root), *option]
    )
    assert result.exit_code == 0, result.output
    markdown = result.stdout

    assert "## user\n\nUser asks" in markdown
    assert "## assistant\n\nAssistant replies" in markdown
    if not option or option == ["--details=none"]:
        assert markdown.count("## assistant") == 1
        assert "<details" not in markdown
        assert "tool output" not in markdown
        return
    tag = "<details open>" if option == ["--details=open"] else "<details>"
    for label in (
        "reasoning",
        "tool request: read_bash (tool-1)",
        "tool start: read_bash (tool-1)",
        "tool result: tool-1",
        "skill invoked: plan",
        "hook.start",
    ):
        assert f"{tag}<summary><strong>{label}</strong></summary>" in markdown


def _create_agy_db(root: Path, rows: list[tuple[object, ...]]) -> None:
    conn = sqlite3.connect(root / "conversation_summaries.db")
    conn.execute(
        """
        create table conversation_summaries (
            conversation_id text primary key,
            title text not null default '',
            preview text not null default '',
            step_count integer not null default 0,
            last_modified_time datetime not null,
            workspace_uris text not null,
            status text not null default '',
            source text not null default '',
            project_id text not null default '',
            agent_name text not null default '',
            parent_conversation_id text not null default '',
            nesting_depth integer not null default 0,
            last_user_input_time datetime not null default '0001-01-01 00:00:00+00:00',
            app_data_dir text not null default ''
        )
        """
    )
    conn.executemany(
        """
        insert into conversation_summaries (
            conversation_id, title, preview, step_count, last_modified_time,
            workspace_uris, agent_name, parent_conversation_id, nesting_depth, app_data_dir
        ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
    conn.close()


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8"
    )


def test_agy_ls_resolve_dump_and_search(tmp_path: Path) -> None:
    cli_root = tmp_path / "antigravity-cli"
    ide_root = tmp_path / "antigravity"
    cli_root.mkdir()
    (ide_root / "conversations").mkdir(parents=True)
    pb_path = ide_root / "conversations" / "ide-session.pb"
    pb_path.write_bytes(b"pb")

    _create_agy_db(
        cli_root,
        [
            (
                "full-session",
                "Full Transcript Title",
                "Full Transcript Title",
                4,
                "2026-12-20 02:58:15.050571098+00:00",
                json.dumps(["file:///home/user/code/scripts"]),
                "",
                "",
                0,
                "antigravity-cli",
            ),
            (
                "compact-session",
                "Compact Fallback",
                "Compact Fallback",
                2,
                "2026-12-19 10:00:00+00:00",
                json.dumps(["file:///home/user/2026-02%20Workwave", "file:///home/user/other"]),
                "",
                "",
                0,
                "antigravity-cli",
            ),
            (
                "ide-session",
                "",
                "Legacy IDE preview",
                12,
                "2026-02-19 13:49:27.909063075+00:00",
                json.dumps(["file:///home/user/2026-02%20Workwave"]),
                "",
                "",
                0,
                "antigravity",
            ),
            (
                "empty-session",
                "",
                "",
                0,
                "0001-01-01 00:00:00+00:00",
                json.dumps(["file:///home/user/code/scripts"]),
                "",
                "",
                0,
                "antigravity-cli",
            ),
        ],
    )

    # Full transcript takes precedence over compact transcript.jsonl.
    full_logs = cli_root / "brain" / "full-session" / ".system_generated" / "logs"
    _write_jsonl(
        full_logs / "transcript.jsonl",
        [{"type": "USER_INPUT", "created_at": "2026-12-20T02:57:00Z", "content": "Truncated prompt"}],
    )
    _write_jsonl(
        full_logs / "transcript_full.jsonl",
        [
            {
                "step_index": 0,
                "type": "USER_INPUT",
                "created_at": "2026-12-20T02:57:00Z",
                "content": "<USER_REQUEST>\nBuild agy support\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\nnow\n</ADDITIONAL_METADATA>",
            },
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "created_at": "2026-12-20T02:58:15Z",
                "content": "Done with special needle token",
            },
        ],
    )
    # Compact-only fallback when transcript_full.jsonl does not exist.
    _write_jsonl(
        cli_root / "brain" / "compact-session" / ".system_generated" / "logs" / "transcript.jsonl",
        [
            {
                "step_index": 0,
                "type": "USER_INPUT",
                "created_at": "2026-12-19T10:00:00Z",
                "content": "Plain user prompt without tags",
            }
        ],
    )
    # Transcript-only session not indexed in conversation_summaries.db.
    unindexed_path = (
        cli_root
        / "brain"
        / "unindexed-session"
        / ".system_generated"
        / "logs"
        / "transcript_full.jsonl"
    )
    _write_jsonl(
        unindexed_path,
        [
            {
                "step_index": 0,
                "type": "USER_INPUT",
                "created_at": "2026-12-18T08:00:00Z",
                "content": "<USER_REQUEST>\nUnindexed prompt\n</USER_REQUEST>",
            }
        ],
    )
    os.utime(unindexed_path, (1797580800, 1797580800))

    app = build_app(AgyBackend())
    result = RUNNER.invoke(app, ["ls", "--root", str(cli_root)])
    assert result.exit_code == 0, result.output
    ids = [line.split()[1] for line in result.stdout.splitlines() if line.startswith("# ")]
    assert ids == ["full-session", "compact-session", "unindexed-session", "ide-session"]
    assert "Build agy support" in result.stdout
    assert "Truncated prompt" not in result.stdout
    assert "/home/user/2026-02 Workwave, /home/user/other" in result.stdout
    assert "empty-session" not in result.stdout

    # --cwd decodes %20 and matches multi-root workspaces.
    result = RUNNER.invoke(app, ["ls", "--root", str(cli_root), "--cwd", "2026-02 Workwave"])
    assert result.exit_code == 0, result.output
    ids = [line.split()[1] for line in result.stdout.splitlines() if line.startswith("# ")]
    assert ids == ["compact-session", "ide-session"]

    # --search finds transcript content and DB previews.
    result = RUNNER.invoke(app, ["ls", "--root", str(cli_root), "--search", "needle token"])
    assert result.exit_code == 0, result.output
    assert "full-session" in result.stdout
    assert "Done with special needle token" in result.stdout
    assert "compact-session" not in result.stdout

    # resolve finds full transcript + db for CLI session, and .pb + db for IDE session.
    result = RUNNER.invoke(app, ["resolve", "full-session", "--root", str(cli_root)])
    assert result.exit_code == 0, result.output
    assert str(full_logs / "transcript_full.jsonl") in result.stdout
    assert str(cli_root / "conversation_summaries.db") in result.stdout

    result = RUNNER.invoke(app, ["resolve", "ide-session", "--root", str(cli_root)])
    assert result.exit_code == 0, result.output
    assert str(pb_path) in result.stdout

    # dump --kind user filters cleanly.
    result = RUNNER.invoke(app, ["dump", "full-session", "--root", str(cli_root), "--kind", "user"])
    assert result.exit_code == 0, result.output
    dumped = [json.loads(line) for line in result.stdout.splitlines()]
    assert [row["type"] for row in dumped] == ["USER_INPUT"]

    # DB-only session renders metadata gracefully in md.
    result = RUNNER.invoke(app, ["md", "ide-session", "--root", str(cli_root)])
    assert result.exit_code == 0, result.output
    assert "## session\n\nLegacy IDE preview" in result.stdout


@pytest.mark.parametrize("option", [[], ["--details=none"], ["--details=closed"], ["--details=open"]])
def test_agy_md_details_kinds_and_subagent(tmp_path: Path, option: list[str]) -> None:
    root = tmp_path / "antigravity-cli"
    root.mkdir()
    _create_agy_db(
        root,
        [
            (
                "sub-1",
                "Subagent Investigation",
                "Subagent Investigation",
                8,
                "2026-12-20 03:00:00+00:00",
                json.dumps(["file:///home/user/repo"]),
                "research",
                "parent-0",
                1,
                "antigravity-cli",
            )
        ],
    )
    _write_jsonl(
        root / "brain" / "sub-1" / ".system_generated" / "logs" / "transcript_full.jsonl",
        [
            {
                "step_index": 0,
                "type": "USER_INPUT",
                "created_at": "2026-12-20T02:55:00Z",
                "content": "<USER_REQUEST>\nCheck status\n</USER_REQUEST>",
            },
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "created_at": "2026-12-20T02:55:05Z",
                "model": "gemini-4-neon",
                "thinking": "Run git status first",
                "tool_calls": [
                    {"name": "run_command", "args": {"CommandLine": "git status"}},
                    {"name": "read_file", "args": {"Path": "/home/user/repo/README.md"}},
                ],
            },
            {
                "step_index": 2,
                "type": "GENERIC",
                "status": "DONE",
                "exit_code": 1,
                "created_at": "2026-12-20T02:55:06Z",
                "content": "fatal: not a git repo",
            },
            {
                "step_index": 3,
                "type": "GENERIC",
                "status": "ERROR",
                "error": "permission denied",
                "created_at": "2026-12-20T02:55:07Z",
                "content": "Encountered error",
            },
            {
                "step_index": 4,
                "type": "SYSTEM_MESSAGE",
                "created_at": "2026-12-20T02:55:08Z",
                "content": "Header\n\n<SYSTEM_MESSAGE>\nTask finished\n</SYSTEM_MESSAGE>",
            },
            {
                "step_index": 5,
                "type": "ERROR_MESSAGE",
                "created_at": "2026-12-20T02:55:09Z",
                "error": "HTTP 503",
            },
            {
                "step_index": 6,
                "type": "CHECKPOINT",
                "created_at": "2026-12-20T02:55:10Z",
                "content": "# Resuming from a compaction\nSummary here",
            },
            {
                "step_index": 7,
                "type": "PLANNER_RESPONSE",
                "created_at": "2026-12-20T02:55:11Z",
                "content": "All checked.",
            },
        ],
    )

    app = build_app(AgyBackend())
    result = RUNNER.invoke(app, ["md", "sub-1", "--root", str(root), *option])
    assert result.exit_code == 0, result.output
    md = result.stdout

    assert "**title:** Subagent Investigation" in md
    assert "**parent:** `parent-0`" in md
    assert "**agent:** `research`" in md
    assert "## user\n\nCheck status" in md
    assert "## assistant\n\nAll checked." in md
    assert md.endswith("<!-- agy --resume sub-1 -->")

    if not option or option == ["--details=none"]:
        assert "<details" not in md
        assert "Run git status first" not in md
        return

    tag = "<details open>" if option == ["--details=open"] else "<details>"
    for label in (
        "thinking",
        "tool: run_command",
        "tool: read_file",
        "tool result: run_command (exit 1)",
        "tool result: read_file (error)",
        "system",
        "error",
        "checkpoint",
    ):
        assert f"{tag}<summary><strong>{label}</strong></summary>" in md
    assert "```bash\ngit status\n```" in md
    assert "Task finished" in md

    # --kind tool alone still preserves paired tool names.
    tool_only = RUNNER.invoke(
        app, ["md", "sub-1", "--root", str(root), "--details=closed", "--kind", "tool"]
    )
    assert tool_only.exit_code == 0, tool_only.output
    assert "tool result: run_command (exit 1)" in tool_only.stdout
    assert "tool result: read_file (error)" in tool_only.stdout
    assert "## user" not in tool_only.stdout


def test_root_app_registers_agy() -> None:
    result = RUNNER.invoke(build_root_app(), ["agy", "md", "--help"])
    assert result.exit_code == 0, result.output
    assert "checkpoint" in result.stdout


def test_claude_steering_prompts_and_md_inclusion(tmp_path: Path) -> None:
    session_id = "e2e920cd-3c49-4a35-af92-9290ca3b8a44"
    log = tmp_path / "proj" / f"{session_id}.jsonl"
    _write_jsonl(
        log,
        [
            {
                "sessionId": session_id,
                "type": "user",
                "message": {"content": "<command-name>/effort</command-name>"},
            },
            {
                "sessionId": session_id,
                "type": "user",
                "promptSource": "typed",
                "message": {"content": "Initial battery check"},
            },
            {
                "sessionId": session_id,
                "type": "attachment",
                "isSidechain": False,
                "attachment": {
                    "type": "queued_command",
                    "commandMode": "prompt",
                    "origin": {"kind": "human"},
                    "prompt": "Implement this in ./flight",
                },
            },
            {
                "sessionId": session_id,
                "type": "attachment",
                "isSidechain": False,
                "attachment": {
                    "type": "queued_command",
                    "commandMode": "task-notification",
                    "origin": {"kind": "task-notification"},
                    "prompt": "<task-notification>done</task-notification>",
                },
            },
            {
                "sessionId": session_id,
                "type": "attachment",
                "isSidechain": False,
                "attachment": {
                    "type": "queued_command",
                    "commandMode": "prompt",
                    "origin": {"kind": "peer"},
                    "prompt": "[Subagent hand-back] report",
                },
            },
            {
                "sessionId": session_id,
                "type": "user",
                "promptSource": "queued",
                "message": {"content": "Queued while busy"},
            },
            {
                "sessionId": session_id,
                "type": "user",
                "promptSource": "typed",
                "message": {
                    "content": '\n\n<pasted_content id="6be7">\nFollow-up pasted prompt\n</pasted_content id="6be7">'
                },
            },
            {
                "sessionId": session_id,
                "type": "attachment",
                "isSidechain": False,
                "attachment": {
                    "type": "queued_command",
                    "commandMode": "prompt",
                    "prompt": "Legacy mid-turn steering without origin",
                },
            },
        ],
    )
    app = build_app(ClaudeBackend())
    res = RUNNER.invoke(app, ["prompts", session_id, "--root", str(tmp_path)])
    assert res.exit_code == 0, res.output
    assert res.stdout == (
        "Initial battery check"
        "\n\n--- <!-- steering -->\n\n"
        "Implement this in ./flight"
        "\n\n--- <!-- steering -->\n\n"
        "Queued while busy"
        "\n\n---\n\n"
        "Follow-up pasted prompt"
        "\n\n--- <!-- steering -->\n\n"
        "Legacy mid-turn steering without origin"
        f"\n\n<!-- claude --resume {session_id} -->"
    )

    md_res = RUNNER.invoke(app, ["md", session_id, "--root", str(tmp_path), "--kind", "user"])
    assert md_res.exit_code == 0, md_res.output
    assert "Implement this in ./flight" in md_res.stdout
    assert "Subagent hand-back" not in md_res.stdout


def test_codex_steering_prompts_current_and_legacy() -> None:
    backend = CodexBackend()

    def user_item(turn_id: str, text: str) -> dict[str, object]:
        return {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": text}],
                "internal_chat_message_metadata_passthrough": {
                    "turn_id": turn_id,
                    "content_item_kinds": ["user.text"],
                },
            },
        }

    current_events = [
        SessionEvent("cid", "", SourcePos("log", i), raw)
        for i, raw in enumerate(
            [
                user_item("turn-1", "First turn"),
                user_item("turn-2", "Second turn"),
                user_item("turn-2", "Steer inside second turn"),
                user_item("turn-3", "Third turn"),
            ]
        )
    ]
    backend.collect_events = lambda **_: (current_events, Stats())
    res = RUNNER.invoke(build_app(backend), ["prompts", "cid"])
    assert res.exit_code == 0, res.output
    assert res.stdout == (
        "First turn\n\n---\n\nSecond turn\n\n--- <!-- steering -->\n\n"
        "Steer inside second turn\n\n---\n\nThird turn\n\n<!-- codex resume cid -->"
    )

    legacy_events = [
        SessionEvent("lid", "", SourcePos("log", i), raw)
        for i, raw in enumerate(
            [
                {"type": "event_msg", "payload": {"type": "user_message", "message": "Start"}},
                {"type": "event_msg", "payload": {"type": "task_started"}},
                {"type": "event_msg", "payload": {"type": "user_message", "message": "Mid-task steer"}},
                {"type": "event_msg", "payload": {"type": "task_complete"}},
                {"type": "event_msg", "payload": {"type": "user_message", "message": "Next turn"}},
            ]
        )
    ]
    backend.collect_events = lambda **_: (legacy_events, Stats())
    res = RUNNER.invoke(build_app(backend), ["prompts", "lid"])
    assert res.exit_code == 0, res.output
    assert res.stdout == (
        "Start\n\n--- <!-- steering -->\n\nMid-task steer\n\n---\n\nNext turn\n\n<!-- codex resume lid -->"
    )


def test_copilot_steering_prompts_db_abort_and_legacy(tmp_path: Path) -> None:
    root = tmp_path / "copilot"
    root.mkdir()
    conn = sqlite3.connect(root / "session-store.db")
    conn.execute(
        "create table sessions (id text primary key, cwd text, repository text, branch text, summary text, created_at text, updated_at text, host_type text)"
    )
    conn.execute(
        "create table turns (session_id text, turn_index integer, user_message text, assistant_response text, timestamp text)"
    )
    conn.execute(
        "insert into sessions values ('s-db', '/tmp', '', '', '', '2026-12-01T10:00:00Z', '2026-12-01T10:10:00Z', 'cli')"
    )
    conn.executemany(
        "insert into turns values (?, ?, ?, ?, ?)",
        [
            ("s-db", 0, "Initial question", None, "2026-12-01T10:01:00Z"),
            ("s-db", 1, "Mid-turn correction", "Combined answer", "2026-12-01T10:03:00Z"),
            ("s-db", 2, "<skill-context name=\"code\">injected</skill-context>", None, "2026-12-01T10:04:00Z"),
            ("s-db", 3, "Aborted prompt", None, "2026-12-01T10:05:00Z"),
            ("s-db", 4, "Fresh prompt after abort", "Final answer", "2026-12-01T10:07:00Z"),
        ],
    )
    conn.commit()
    conn.close()

    _write_jsonl(
        root / "session-state" / "s-db" / "events.jsonl",
        [
            {"type": "tool.execution_start", "timestamp": "2026-12-01T10:02:00Z", "data": {"toolName": "bash"}},
            {"type": "abort", "timestamp": "2026-12-01T10:05:30Z", "data": {}},
            {"type": "tool.execution_start", "timestamp": "2026-12-01T10:06:30Z", "data": {"toolName": "bash"}},
        ],
    )
    _write_jsonl(
        root / "session-state" / "s-legacy.jsonl",
        [
            {"type": "user.message", "timestamp": "2026-12-01T11:00:00Z", "data": {"content": "Legacy Q1"}},
            {"type": "assistant.turn_start", "timestamp": "2026-12-01T11:00:01Z", "data": {}},
            {"type": "user.message", "timestamp": "2026-12-01T11:00:02Z", "data": {"content": "Legacy steer"}},
            {"type": "assistant.message", "timestamp": "2026-12-01T11:00:05Z", "data": {"content": "Done", "toolRequests": []}},
            {"type": "user.message", "timestamp": "2026-12-01T11:01:00Z", "data": {"content": "Legacy Q2"}},
        ],
    )

    app = build_app(CopilotBackend())
    res_db = RUNNER.invoke(app, ["prompts", "s-db", "--root", str(root)])
    assert res_db.exit_code == 0, res_db.output
    assert res_db.stdout == (
        "Initial question\n\n--- <!-- steering -->\n\nMid-turn correction"
        "\n\n---\n\nAborted prompt\n\n---\n\nFresh prompt after abort"
        "\n\n<!-- copilot --resume s-db -->"
    )

    res_leg = RUNNER.invoke(app, ["prompts", "s-legacy", "--root", str(root)])
    assert res_leg.exit_code == 0, res_leg.output
    assert res_leg.stdout == (
        "Legacy Q1\n\n--- <!-- steering -->\n\nLegacy steer\n\n---\n\nLegacy Q2"
        "\n\n<!-- copilot --resume s-legacy -->"
    )


def test_agy_steering_prompts_mid_turn_and_cancelled() -> None:
    backend = AgyBackend()
    events = [
        SessionEvent("aid", "", SourcePos("log", i), raw)
        for i, raw in enumerate(
            [
                {"type": "USER_INPUT", "content": "<USER_REQUEST>\nTask 1\n</USER_REQUEST>"},
                {"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "run_command", "args": {}}]},
                {"type": "GENERIC", "status": "DONE", "content": "ok"},
                {"type": "USER_INPUT", "content": "<USER_REQUEST>\nSteer mid-turn\n</USER_REQUEST>"},
                {"type": "PLANNER_RESPONSE", "status": "DONE", "content": "Finished task 1"},
                {"type": "USER_INPUT", "content": "<USER_REQUEST>\nTask 2 cancelled\n</USER_REQUEST>"},
                {"type": "PLANNER_RESPONSE", "status": "CANCELED", "tool_calls": [{"name": "run_command", "args": {}}]},
                {"type": "USER_INPUT", "content": "<USER_REQUEST>\nTask 3 fresh\n</USER_REQUEST>"},
            ]
        )
    ]
    backend.collect_events = lambda **_: (events, Stats())
    res = RUNNER.invoke(build_app(backend), ["prompts", "aid"])
    assert res.exit_code == 0, res.output
    assert res.stdout == (
        "Task 1\n\n--- <!-- steering -->\n\nSteer mid-turn"
        "\n\n---\n\nTask 2 cancelled\n\n---\n\nTask 3 fresh"
        "\n\n<!-- agy --resume aid -->"
    )


def test_claude_fast_session_lookup_and_large_file_summary(tmp_path: Path) -> None:
    # Unrelated invalid JSON in another project is not parsed during targeted resolve/collect_events.
    other = tmp_path / "other-project" / "unrelated.jsonl"
    other.parent.mkdir(parents=True)
    other.write_text("{not valid json\n", encoding="utf-8")

    sid = "target-session"
    target = tmp_path / "my-project" / f"{sid}.jsonl"
    sub = tmp_path / "my-project" / sid / "subagents" / "agent-1.jsonl"
    # Exceed 64 KB to exercise head+tail fast summary path in ls / --cwd / --search.
    big_blob = "x" * 70000
    _write_jsonl(
        target,
        [
            {
                "sessionId": sid,
                "cwd": "/workspace/my-project",
                "type": "user",
                "timestamp": "2026-12-20T01:00:00Z",
                "message": {"content": "Fast target prompt"},
            },
            {
                "sessionId": sid,
                "type": "assistant",
                "timestamp": "2026-12-20T01:05:00Z",
                "message": {"content": [{"type": "text", "text": big_blob + " searchable-token"}]},
            },
            {
                "sessionId": sid,
                "type": "assistant",
                "timestamp": "2026-12-20T01:10:00Z",
                "message": {"content": [{"type": "text", "text": "Final reply"}]},
            },
            {"sessionId": sid, "type": "ai-title", "aiTitle": "No timestamp on tail line"},
        ],
    )
    _write_jsonl(
        sub,
        [
            {
                "sessionId": sid,
                "isSidechain": True,
                "agentId": "sub1",
                "type": "assistant",
                "timestamp": "2026-12-20T01:06:00Z",
                "message": {"content": [{"type": "text", "text": "Subagent output"}]},
            }
        ],
    )

    app = build_app(ClaudeBackend())
    # Targeted resolve & md succeed even with strict=True despite broken JSON in unrelated project!
    res_resolve = RUNNER.invoke(app, ["resolve", sid, "--root", str(tmp_path), "--strict"])
    assert res_resolve.exit_code == 0, res_resolve.output
    assert str(target) in res_resolve.stdout
    assert str(sub) in res_resolve.stdout

    res_md = RUNNER.invoke(app, ["md", sid, "--root", str(tmp_path), "--strict"])
    assert res_md.exit_code == 0, res_md.output
    assert "Subagent output" in res_md.stdout

    # Head+tail fast ls picks up prompt, cwd, and latest timestamp (01:10:00Z) despite trailing non-ts line.
    res_ls = RUNNER.invoke(app, ["ls", "--root", str(tmp_path), "--cwd", "my-project"])
    assert res_ls.exit_code == 0, res_ls.output
    assert "2026-12-20T01:10:00Z" in res_ls.stdout
    assert "Fast target prompt" in res_ls.stdout
    assert "files: 2" in res_ls.stdout

    res_search = RUNNER.invoke(app, ["ls", "--root", str(tmp_path), "--search", "searchable-token"])
    assert res_search.exit_code == 0, res_search.output
    assert sid in res_search.stdout
