import json
import os
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import updateprompts as U

SID = "01a25b44-1e1d-7a12-8031-8b8128457c58"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A repo with one Codex session. Call repo(prompts) to write the log; returns the prompts file."""
    folder = tmp_path / "home/code/demo"
    folder.mkdir(parents=True)
    monkeypatch.setattr(U, "BASES", [tmp_path / "home"])
    monkeypatch.setattr(U, "CHATS", [])
    monkeypatch.setattr(U, "CODE", tmp_path / "home/code")
    monkeypatch.setattr(U, "CACHE", tmp_path / "cache/index.json")
    monkeypatch.setattr(U, "CONFIG", tmp_path / "updateprompts.toml")

    def write(prompts: list[str]) -> Path:
        meta = {"id": SID, "cwd": folder.as_posix(), "timestamp": "2099-01-01T00:00:00Z", "source": "cli"}
        turn = {"model": "gpt-x", "effort": "high", "approval_policy": "never", "sandbox_policy": {"type": "danger-full-access"}}
        rows = [("session_meta", meta), ("turn_context", turn)]
        rows += [("event_msg", {"type": "user_message", "message": p}) for p in prompts]
        log = tmp_path / f"home/.codex/sessions/2099/rollout-{SID}.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        lines = [{"timestamp": f"2099-01-01T00:00:{n:02}Z", "type": kind, "payload": payload} for n, (kind, payload) in enumerate(rows)]
        log.write_text("\n".join(map(json.dumps, lines)), encoding="utf8")
        os.utime(log, (4070995200 + len(prompts), 4070995200 + len(prompts)))  # 2 Jan 2099, after the last prompt
        return folder / "prompts.md"

    return write


def run(file: Path, *args: str) -> str:
    result = CliRunner().invoke(U.app, ["update", str(file.parent), "--since", "2098-12-01", *args], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    return result.output


def test_new_section_then_rerun_changes_nothing(repo):
    file = repo(["# AGENTS.md instructions for x", "Build it, with one page for every talk", "continue", "Test it"])
    file.write_text("# Prompts\n", encoding="utf8")
    run(file)
    text = file.read_text(encoding="utf8")
    assert "codex --yolo --model gpt-x --config model_reasoning_effort=high" in text
    assert "Build it, with one page for every talk\n\n---\n\nTest it" in text and "AGENTS.md" not in text and "continue" not in text
    run(file)
    assert file.read_text(encoding="utf8") == text


def test_edits_and_deletions_survive_a_continued_session(repo):
    file = repo(["Build the secret plan", "Delete me", "Deploy to production"])
    file.write_text("# Prompts\n", encoding="utf8")
    run(file)
    edited = file.read_text(encoding="utf8").replace("Build the secret plan", "Build [redacted]").replace("Delete me\n\n---\n\n", "")
    file.write_text(edited, encoding="utf8")
    repo(["Build the secret plan", "Delete me", "Deploy to production", "Now add tests"])
    run(file)
    text = file.read_text(encoding="utf8")
    assert "Build [redacted]" in text and "secret plan" not in text and "Delete me" not in text
    assert "Deploy to production\n\n---\n\nNow add tests" in text and text.count("codex resume") == 1


@pytest.mark.parametrize("marker", ["<!-- prompts: keep -->", f"<!-- prompts: skip {SID} -->"])
def test_markers_freeze_a_file_or_skip_a_session(repo, marker):
    file = repo(["Build it"])
    file.write_text(before := f"# Prompts\n\n{marker}\n", encoding="utf8")
    run(file)
    assert file.read_text(encoding="utf8") == before


def test_hand_written_section_is_reported_not_changed(repo):
    file = repo(["Build it", "Then this"])
    file.write_text(before := f"# Prompts\n\n## Mine, 01 Jan 2099\n\nBuild it\n\n<!-- codex resume {SID} -->\n", encoding="utf8")
    assert "1 later prompts" in run(file)
    assert file.read_text(encoding="utf8") == before
    run(file, "--backfill")
    assert "Build it\n\n---\n\nThen this" in file.read_text(encoding="utf8")


def test_dry_run_writes_nothing(repo):
    file = repo(["Build it, with one page for every talk I gave"])
    file.write_text("# Prompts\n", encoding="utf8")
    assert "+Build it" in run(file, "--dry-run")
    assert file.read_text(encoding="utf8") == "# Prompts\n"


def test_private_and_secrets(repo):
    U.CONFIG.write_text('[[redact]]\nmatch = "Acme"\nwith = "the client"\n', encoding="utf8")
    keep, *_ = U.clean([U.Prompt("Ask Acme <private>about Bob</private> with sk-abcdefghijklmnopqrstuvwx", False, "1"), U.Prompt("Hide\n#private", False, "2")])
    assert keep.text == "Ask the client [private] with [redacted API key]" and not _
    assert U.redact("password: hunter2!") == "password: [redacted password]"
    assert U.redact("password=sys.argv[2]") == "password=sys.argv[2]"


def test_headings_inside_a_pasted_prompt_do_not_split_a_section():
    text = f"# Prompts\n\n## Build, 01 Dec 2026\n\n<!--\ncodex\n-->\n\nDo this\n\n## Goal\n\nShip\n\n<!-- codex resume {SID} -->\n\n## Next\n\nMore\n"
    assert [s.text.split("\n")[0] for s in U.split_sections(text)[1]] == ["## Build, 01 Dec 2026", "## Next"]


def test_transcript_pasted_into_a_chat_is_cut_but_instructions_are_not():
    ask = "Draw this talk as a sketchnote. Keep it funny and simple."
    assert U.cut_paste(f"{ask}\n\n# Transcript\n\n" + "**Host**: [00:00] Hello\n" * 400).startswith(f"{ask}\n\n<!-- pasted: ")
    long = "Do this carefully.\n\n" + "- Read the file, then fix the next thing.\n" * 300
    assert U.cut_paste(long) == long


def test_long_prompt_saved_in_the_repo_becomes_a_link(repo):
    brief = "# Turn 1\n\n" + "Build the platform, one step at a time.\n" * 60
    file = repo([brief, "Deploy"])
    file.write_text("# Prompts\n", encoding="utf8")
    (file.parent / "prompts").mkdir()
    (file.parent / "prompts/01-brief.md").write_text(brief, encoding="utf8")
    run(file)
    assert "[PASTED](prompts/01-brief.md)\n\n---\n\nDeploy" in file.read_text(encoding="utf8")


def test_new_sections_go_in_date_order(repo):
    file = repo(["Build it, with one page for every talk I gave"])
    file.write_text("# Prompts\n\n## Newer, 09 Feb 2099\n\nx\n\n## Older, 01 Dec 2098\n\ny\n", encoding="utf8")
    run(file)
    text = file.read_text(encoding="utf8")
    assert text.index("## Newer") < text.index("Build it") < text.index("## Older")


def test_mistyped_folder_is_an_error(repo):
    file = repo(["Build it, with one page for every talk I gave"])
    result = CliRunner().invoke(U.app, ["update", str(file.parent.parent / "typo"), "--since", "2098-12-01"])
    assert result.exit_code == 2 and not list(file.parent.parent.rglob("prompts.md"))


def test_my_answer_to_an_agent_question_is_quoted():
    card = json.dumps([{"question": "Who should be admin?", "answer": "Only me"}])
    text = f"<send_user_message_question_reply>\n{card}\n</send_user_message_question_reply>"
    assert U.clean([U.Prompt(text, False, "1")])[0].text == "> Who should be admin?\n\nOnly me"
