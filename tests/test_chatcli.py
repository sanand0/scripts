from __future__ import annotations

import time
import asyncio
import importlib.util
import importlib.machinery
import json
import sys
from pathlib import Path

import pytest
from playwright.async_api import async_playwright
from typer.testing import CliRunner

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader("chatcli", str(ROOT / "chatcli"))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
assert SPEC and SPEC.loader
chatcli = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = chatcli
SPEC.loader.exec_module(chatcli)

RUNNER = CliRunner()


def test_describe_is_machine_readable() -> None:
    result = RUNNER.invoke(chatcli.app, ["--describe"])

    assert result.exit_code == 0, result.stdout
    data = json.loads(result.stdout)
    assert data["name"] == "chatcli"
    assert data["default_cdp_url"] == "http://localhost:9222"
    assert "inspect" in data["actions"]
    assert any("inspect" in example for example in data["examples"])
    assert "--dry-run" in " ".join(data["examples"])


def test_chat_url_includes_model() -> None:
    assert chatcli.chat_url(None) == "https://chatgpt.com/"
    assert chatcli.chat_url(None, temporary=True) == "https://chatgpt.com/?temporary-chat=true"
    assert chatcli.chat_url("gpt-5 thinking") == "https://chatgpt.com/?model=gpt-5+thinking"


def test_prompt_from_args_or_stdin() -> None:
    assert chatcli.prompt_text(("hello", "world"), "") == "hello world"
    assert chatcli.prompt_text((), "from stdin\n") == "from stdin"
    with pytest.raises(ValueError, match="prompt is required"):
        chatcli.prompt_text((), "")


def test_validate_files_requires_existing_paths(tmp_path: Path) -> None:
    existing = tmp_path / "note.txt"
    existing.write_text("hello\n")

    assert chatcli.validate_files([existing]) == [existing]
    with pytest.raises(ValueError, match="file not found"):
        chatcli.validate_files([tmp_path / "missing.txt"])


def test_save_path_defaults_to_timestamped_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class FrozenDatetime:
        @classmethod
        def now(cls) -> object:
            class Value:
                def strftime(self, _: str) -> str:
                    return "2026-06-26-12-34-56"

            return Value()

    monkeypatch.setattr(chatcli, "datetime", FrozenDatetime)

    assert chatcli.save_path(None) == Path.cwd() / "chatgpt-2026-06-26-12-34-56.txt"
    assert chatcli.save_path(tmp_path) == tmp_path / "chatgpt-2026-06-26-12-34-56.txt"
    assert chatcli.save_path(tmp_path / "answer.md") == tmp_path / "answer.md"


def test_saved_markdown_includes_link_prompt_and_response() -> None:
    markdown = chatcli.saved_markdown("https://chatgpt.com/c/abc", "Question?", "# Answer\n")

    assert markdown == (
        "---\n"
        "link: https://chatgpt.com/c/abc\n"
        "---\n"
        "\n"
        "## User\n"
        "\n"
        "Question?\n"
        "\n"
        "## ChatGPT\n"
        "\n"
        "# Answer\n"
    )


def test_cdp_target_id_matches_page_target() -> None:
    async def run() -> str:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page()
            try:
                cdp_id = await chatcli.cdp_target_id(page)
                session = await page.context.new_cdp_session(page)
                targets = await session.send("Target.getTargets")
                assert any(target["targetId"] == cdp_id and target["type"] == "page" for target in targets["targetInfos"])
                return cdp_id
            finally:
                await browser.close()

    assert asyncio.run(run())


def test_copy_response_waits_for_assistant_turn() -> None:
    async def run() -> str:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page()
            await page.set_content(
                """
                <main>
                  <section data-testid="conversation-turn-0">
                    <div data-message-author-role="assistant">stale assistant text</div>
                    <button data-testid="copy-turn-action-button" aria-label="Copy response"
                      onclick="window.__copied = 'stale assistant text'"></button>
                  </section>
                  <section data-testid="conversation-turn-1">
                    <div data-message-author-role="user">prompt text</div>
                    <button data-testid="copy-turn-action-button" aria-label="Copy message"
                      onclick="window.__copied = 'prompt text'"></button>
                  </section>
                </main>
                <script>
                Object.defineProperty(navigator, 'clipboard', {
                  value: {readText: async () => window.__copied || ''}
                });
                setTimeout(() => {
                  document.querySelector('main').insertAdjacentHTML('beforeend', `
                    <section data-testid="conversation-turn-2">
                      <div data-message-author-role="assistant">assistant text</div>
                      <button data-testid="copy-turn-action-button" aria-label="Copy response"
                        onclick="window.__copied = 'assistant text'"></button>
                    </section>
                  `);
                }, 100);
                </script>
                """
            )
            try:
                return await chatcli.copy_response_markdown(page, "prompt text")
            finally:
                await browser.close()

    assert asyncio.run(run()) == "assistant text"


def test_copy_response_falls_back_when_clipboard_stays_stale() -> None:
    async def run() -> str:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page()
            await page.set_content(
                """
                <main>
                  <section data-testid="conversation-turn-1">
                    <div data-message-author-role="user">prompt text</div>
                  </section>
                  <section data-testid="conversation-turn-2">
                    <div data-message-author-role="assistant">fresh assistant text</div>
                    <button data-testid="copy-turn-action-button" aria-label="Copy response"></button>
                  </section>
                </main>
                <script>
                Object.defineProperty(navigator, 'clipboard', {
                  value: {readText: async () => 'stale clipboard text'}
                });
                </script>
                """
            )
            try:
                return await chatcli.copy_response_markdown(page, "prompt text")
            finally:
                await browser.close()

    assert asyncio.run(run()) == "fresh assistant text"


def test_copy_response_fallback_waits_for_stable_assistant_text() -> None:
    async def run() -> str:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page()
            await page.set_content(
                """
                <main>
                  <section data-testid="conversation-turn-1">
                    <div data-message-author-role="user">prompt text</div>
                  </section>
                  <section data-testid="conversation-turn-2">
                    <div data-message-author-role="assistant" id="answer">fresh</div>
                    <button data-testid="copy-turn-action-button" aria-label="Copy response"></button>
                  </section>
                </main>
                <script>
                Object.defineProperty(navigator, 'clipboard', {
                  value: {readText: async () => 'stale clipboard text'}
                });
                setTimeout(() => {
                  document.querySelector('#answer').textContent = 'fresh assistant text';
                }, 300);
                </script>
                """
            )
            try:
                return await chatcli.copy_response_markdown(page, "prompt text")
            finally:
                await browser.close()

    assert asyncio.run(run()) == "fresh assistant text"


def test_normalize_save_args_allows_optional_target() -> None:
    assert chatcli.normalize_save_args(["--save"]) == ["--save", "."]
    assert chatcli.normalize_save_args(["--save", "--model", "gpt-5"]) == ["--save", ".", "--model", "gpt-5"]
    assert chatcli.normalize_save_args(["--save", "out.md"]) == ["--save", "out.md"]
    assert chatcli.normalize_save_args(["--save=out.md"]) == ["--save=out.md"]


def test_dry_run_requires_no_cdp(tmp_path: Path) -> None:
    existing = tmp_path / "note.txt"
    existing.write_text("hello\n")

    result = RUNNER.invoke(
        chatcli.app,
        ["--dry-run", "--model", "gpt-5", "--file", str(existing), "--", "Say", "hi"],
    )

    assert result.exit_code == 0, result.stdout
    data = json.loads(result.stdout)
    assert data["submit"] is False
    assert data["prompt"] == "Say hi"
    assert data["files"] == [str(existing)]


def test_backup_dispatch_uses_local_raw_command(monkeypatch):
    import runpy

    command = []

    def execvp(file, args):
        command.extend(args)
        raise SystemExit(0)

    monkeypatch.setattr(chatcli.os, "execvp", execvp)
    monkeypatch.setattr(sys, "argv", [str(ROOT / "chatcli"), "backup", "--dry-run", "--format", "jsonl"])
    with pytest.raises(SystemExit) as exit_status:
        runpy.run_path(str(ROOT / "chatcli"), run_name="__main__")
    assert exit_status.value.code == 0
    assert command == ["uv", "run", "--script", str(ROOT / "backupchatgpt.py"), "raw", "--dry-run", "--format", "jsonl"]


@pytest.mark.parametrize(("cli", "archive"), [("chatcli", "chatgpt"), ("claudecli", "claude")])
def test_open_dispatch_opens_latest_title_match(cli, archive, tmp_path, monkeypatch, capsys):
    import os
    import runpy
    import subprocess
    from playwright import sync_api

    def unexpected_browser():
        pytest.fail("Opening an archived conversation must not use the browser automation client")

    monkeypatch.setattr(sync_api, "sync_playwright", unexpected_browser)

    folder = tmp_path / "Documents" / archive
    folder.mkdir(parents=True)
    latest = folder / "AI Tools Review.md"
    latest.write_text('---\ntitle: "AI Tools: Review"\ndate: 2026-12-10T08:00:00Z\n---\n')
    older = folder / "AI Tools Notes.md"
    older.write_text("# AI Tools: Notes\n\n- Updated: Dec 9, 2026, 12:50 PM\n")
    os.utime(older, (latest.stat().st_mtime + 100, latest.stat().st_mtime + 100))
    (folder / "Other.md").write_text("# Other\n\n- Updated: 2026-12-11T08:00:00Z\n\n## User\nAI Tools:")
    fallback = folder / "Older export.md"
    fallback.write_text("## User\nAn older export with no title metadata.")
    grading = folder / "TDS 2026 09 GA6 Grading.md"
    grading.write_text('---\ntitle: "TDS 2026-09 GA6 Grading"\ndate: 2026-12-19T01:30:40Z\n---\n')
    (folder / "AI Tools Directory.md").mkdir()
    revision = folder / ".revisions"
    revision.mkdir()
    (revision / "AI Tools.md").write_text("# AI Tools: Review\n\n- Updated: 2026-12-11T08:00:00Z\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.syspath_prepend(str(ROOT))
    opened = []
    monkeypatch.setattr(subprocess, "run", lambda args, *, check: opened.append((args, check)))

    cases = [
        ("ai tools:", 0, latest),
        ("AI Tools Review.md", 0, latest),
        ("TDS 2026 09", 0, grading),
        ("TDS 2026 09 GA6 Grading", 0, grading),
        ("TDS 2026 09 GA6 Grading.md", 0, grading),
        ("TDS 2026-09 GA6 Grading.MD", 0, grading),
        ("older export", 0, fallback),
        ("missing title", 1, None),
        (" ", 2, None),
        (".md", 2, None),
    ]
    for query, status, _ in cases:
        monkeypatch.setattr(sys, "argv", [str(ROOT / cli), "open", query])
        with pytest.raises(SystemExit) as exit_status:
            runpy.run_path(str(ROOT / cli), run_name="__main__")
        assert exit_status.value.code == status, capsys.readouterr()

    assert opened == [(["xdg-open", str(path)], True) for _, _, path in cases if path]


# Current ChatGPT markup (Dec 2026): one [data-turn-key] holds the prompt and its final response.
CURRENT_TURN = """
<div data-turn-key="t{n}"><div data-talvt-turn-state="{state}">
  <div data-accepted-prompt-id="u{n}"><div data-user-message-bubble="true">{prompt}</div>
    <button aria-label="Copy message" onclick="window.__copied = '{prompt}'"></button></div>
  {reply}
</div></div>
"""


def current_turn(n: int, prompt: str, answer: str | None, state: str = "complete") -> str:
    reply = "" if answer is None else (
        f'<div data-final-response><h4 data-conversation-role="assistant">ChatGPT said:</h4>'
        f'<div data-response-body="r{n}"><div data-markdown-copy="contents"><p>{answer}</p></div></div></div>'
        f'<div><button aria-label="Copy" onclick="window.__copied = \'**{answer}**\'"></button></div>'
    )
    return CURRENT_TURN.format(n=n, state=state, prompt=prompt, reply=reply)


def run_page(html: str, action):
    async def run():
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page()
            await page.set_content(html)
            try:
                return await action(page)
            finally:
                await browser.close()

    return asyncio.run(run())


CLIPBOARD = "<script>Object.defineProperty(navigator, 'clipboard', {value: {readText: async () => window.__copied || ''}});</script>"


def test_copy_response_reads_current_turn_markup_after_it_finishes() -> None:
    html = f"""<main id="thread">{current_turn(1, "older prompt", "older answer")}
      {current_turn(2, "prompt text", None, state="in_progress")}</main>
      <form data-chatgpt-composer><button aria-label="Stop" id="stop">Stop</button></form>{CLIPBOARD}
      <script>setTimeout(() => {{
        document.querySelector('[data-turn-key="t2"]').outerHTML = `{current_turn(2, "prompt text", "fresh answer")}`;
        document.getElementById('stop').remove();
      }}, 400);</script>"""
    # Markdown comes from the reply's Copy button, not the prompt's "Copy message" or the older turn.
    assert run_page(html, lambda page: chatcli.copy_response_markdown(page, "prompt text")) == "**fresh answer**"


def test_copy_response_fallback_skips_the_hidden_heading() -> None:
    html = f"""<main>{current_turn(1, "prompt text", "visible answer")}</main>
      <script>Object.defineProperty(navigator, 'clipboard', {{value: {{readText: async () => 'stale'}}}});</script>"""
    assert run_page(html, lambda page: chatcli.copy_response_markdown(page, "prompt text")) == "visible answer"


def test_visible_first_tries_all_selectors_in_one_wait() -> None:
    import time

    async def action(page):
        start = time.monotonic()
        box = await chatcli.visible_first(page, chatcli.PROMPT_SELECTORS[1:] + ['div[role="textbox"]'], "prompt box", timeout=3000)
        return await box.get_attribute("aria-label"), time.monotonic() - start

    html = '<form data-chatgpt-composer><div contenteditable="true" role="textbox" aria-label="Ask ChatGPT"></div></form>'
    label, elapsed = run_page(html, action)
    assert label == "Ask ChatGPT"
    assert elapsed < 2


def test_match_project_prefers_exact_then_unique_substring() -> None:
    projects = [{"name": n, "url": f"https://chatgpt.com/g/{n}/project"} for n in ["Daily", "Weekly", "Daily Notes"]]
    assert chatcli.match_project(projects, "daily")["name"] == "Daily"
    assert chatcli.match_project(projects, "week")["name"] == "Weekly"
    with pytest.raises(RuntimeError, match="ambiguous"):
        chatcli.match_project(projects, "dai")
    with pytest.raises(RuntimeError, match="not found; projects: Daily, Weekly, Daily Notes"):
        chatcli.match_project(projects, "Monthly")


SLIDER_MENU = """
<form data-chatgpt-composer><button type="button" aria-label="Select ChatGPT model" data-selected-reasoning-effort="medium"
  onclick="document.getElementById('menu').hidden = false; document.getElementById('slider').focus()">6 Medium</button></form>
<div role="menu" id="menu" hidden><div data-reasoning-slider tabindex="0" id="slider"><span id="label"></span></div>
  <div role="menuitemradio">GPT-6.2</div></div>
<script>
  const steps = [["Instant", "none"], ["Medium", "medium"], ["High", "high"]];
  let at = 1;
  const show = () => {
    document.getElementById("label").textContent = `${steps[at][0]}, ${at + 1} of 3.`;
    const button = document.querySelector("button");
    button.dataset.selectedReasoningEffort = steps[at][1];
    button.textContent = `6 ${steps[at][0]}`;
  };
  show();
  document.addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft") at = Math.max(0, at - 1);
    if (e.key === "ArrowRight") at = Math.min(2, at + 1);
    if (e.key === "Escape") document.getElementById("menu").hidden = true;
    show();
  });
</script>"""


def test_select_reasoning_steps_the_power_slider() -> None:
    async def action(page):
        label = await chatcli.select_reasoning(page, "high", 0)
        return label, await chatcli.composer_model(page), await page.locator("#menu").is_hidden()

    assert run_page(SLIDER_MENU, action) == ("High", {"label": "6 High", "effort": "high"}, True)


def test_select_reasoning_lists_available_levels_and_restores() -> None:
    async def action(page):
        with pytest.raises(RuntimeError, match="offers: Instant, Medium, High"):
            await chatcli.select_reasoning(page, "Extended", 0)
        return await chatcli.composer_model(page)

    assert run_page(SLIDER_MENU, action) == {"label": "6 Medium", "effort": "medium"}


def test_add_connector_picks_the_matching_suggestion() -> None:
    html = """<form data-chatgpt-composer><div contenteditable="true" role="textbox" aria-label="Ask ChatGPT"></div></form>
      <div id="list" hidden>
        <button data-list-navigation-item="true" onclick="window.__picked = 'template'">Template Creator<br>Create templates</button>
        <button data-list-navigation-item="true" onclick="window.__picked = 'drive'">Google Drive<br>Drive, Docs, Sheets or Slides</button>
      </div>
      <script>
        // Like ChatGPT: the list shows while the @query has no space; Enter would send the message.
        const box = document.querySelector('[role=textbox]');
        box.addEventListener('input', () => document.getElementById('list').hidden = !/(^|\\s)@\\S+$/.test(box.textContent));
        box.addEventListener('keydown', (e) => { if (e.key === 'Enter') window.__sent = true; });
      </script>"""

    async def action(page):
        box = await chatcli.visible_first(page, chatcli.PROMPT_SELECTORS, "prompt box")
        await box.fill("Find my notes")
        await chatcli.add_connector(page, box, "google drive", 0)
        picked = await page.evaluate("window.__picked")
        with pytest.raises(RuntimeError, match="'Slack' not in suggestions"):
            await chatcli.add_connector(page, box, "Slack", 0)
        return picked, await page.evaluate("window.__sent || false"), await box.text_content()

    picked, sent, text = run_page(html, action)
    assert (picked, sent) == ("drive", False)
    assert "@Slack" not in text


def test_copied_markdown_matches_visible_text_despite_syntax() -> None:
    assert chatcli.text_matches_response("> hello from a test\n\n**done**", "hello from a test\n\ndone")
    assert chatcli.text_matches_response("# Title\n\n- [link](https://x.y) item", "Title\nlink item")
    assert not chatcli.text_matches_response("stale clipboard text", "fresh assistant text")
    assert not chatcli.text_matches_response("", "fresh")


def test_conversation_link_waits_for_server_id() -> None:
    html = """<script>
      history.replaceState({}, "", "/c/local-chatgpt%3A8ba806c6-47a9-4c2c-9bab-4d56804cc9c7");
      setTimeout(() => history.replaceState({}, "", "/c/6b23b368-7d80-83ec-9c2f-72764b54ae0e"), 700);
    </script>"""
    async def action(page):
        await page.route("https://chatgpt.test/**", lambda route: route.fulfill(content_type="text/html", body=html))
        await page.goto("https://chatgpt.test/")
        return await chatcli.conversation_link(page)

    link = run_page("", action)
    assert link.endswith("/c/6b23b368-7d80-83ec-9c2f-72764b54ae0e")


def test_click_text_matches_by_name_quickly_and_reports_misses() -> None:
    html = """
      <main>
        <button aria-label="Select ChatGPT model" onclick="window.__clicked = 'model'">6 Instant</button>
        <button hidden onclick="window.__clicked = 'hidden'">Tools</button>
        <button onclick="window.__clicked = 'tools'">Tools</button>
      </main>"""

    async def action(page):
        start = time.monotonic()
        await chatcli.click_text(page, "Select ChatGPT model", "pick", exact=False)
        by_name = await page.evaluate("window.__clicked"), time.monotonic() - start
        await chatcli.click_text(page, "Tools", "pick")
        by_text = await page.evaluate("window.__clicked")
        with pytest.raises(RuntimeError, match="could not click pick: 'Missing'"):
            await chatcli.click_text(page, "Missing", "pick", timeout=500)
        return by_name, by_text

    (by_name, elapsed), by_text = run_page(html, action)
    assert by_name == "model" and elapsed < 2
    assert by_text == "tools"
