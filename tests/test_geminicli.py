from __future__ import annotations

import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys
from uuid import uuid4

import pytest
from typer.testing import CliRunner

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "geminicli"
CID = "c_0123456789abcdef"
CID2 = "c_fedcba9876543210"
R1 = "r_1111111111111111"
R2 = "r_2222222222222222"


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    mod = runpy.run_path(str(CLI))
    monkeypatch.setitem(mod["backup"].__globals__, "CACHE_DIR", tmp_path / "cache")
    return mod


def make_turn(
    cid: str,
    rid: str,
    parent: str | None,
    prompt: str | None,
    reply_text: str,
    *,
    ts_sec: int = 1795000000,
    attachments: list | None = None,
    draft_extra: dict[int, object] | None = None,
    t3_extra: dict[int, object] | None = None,
    empty_draft: bool = False,
):
    t2_inner = [prompt, None, None, None, attachments or [[]]]
    t2 = [t2_inner, 1, None, 0, "e6fa609c3fa255c0"]
    rc = f"rc_{rid[2:]}"
    if empty_draft:
        drafts = []
    else:
        max_d = max([37, *(draft_extra or {}).keys()]) + 1
        draft = [None] * max_d
        draft[0] = rc
        draft[1] = [reply_text]
        for idx, val in (draft_extra or {}).items():
            draft[idx] = val
        drafts = [draft]
    max_t3 = max([31, *(t3_extra or {}).keys()]) + 1
    t3 = [None] * max_t3
    t3[0] = drafts
    t3[3] = rc
    t3[21] = "3.1 Pro"
    t3[31] = "gemini-4-neon"
    for idx, val in (t3_extra or {}).items():
        t3[idx] = val
    parent_ref = [cid, parent, f"rc_{parent[2:]}"] if parent else None
    return [[cid, rid], parent_ref, t2, t3, [ts_sec, 0]]


def capture(
    raw: Path,
    turns: list,
    *,
    cid: str = CID,
    when: int = 1795000000000,
    current: bool = True,
    coverage: str = "branch",
    cursor: str | None = None,
    auth_user: str = "0",
    account_id: str = "root.node@gmail.com",
    has_cursor: bool = False,
) -> Path:
    raw.mkdir(parents=True, exist_ok=True)
    payload = [turns, cursor, None, []]
    data = json.dumps(payload).encode()
    digest = hashlib.sha256(data).hexdigest()
    path = f"/u/{auth_user}/_/BardChatUi/data/batchexecute" if auth_user != "0" else "/_/BardChatUi/data/batchexecute"
    info = {
        "format": 1,
        "hash": digest,
        "coverage": coverage,
        "updateTime": when,
        "path": path,
        "accountId": account_id,
        "authUser": auth_user,
        "request": {"conversationId": cid, "hasCursor": has_cursor},
    }
    if current:
        p = raw / f"{cid}.json"
        p.write_bytes(data)
        (raw / f"{cid}.backup.json").write_text(json.dumps(info))
        return p
    vdir = raw / "versions" / cid
    vdir.mkdir(parents=True, exist_ok=True)
    vp = vdir / f"{digest}.json"
    vp.write_bytes(data)
    odir = raw / "observations"
    odir.mkdir(exist_ok=True)
    (odir / f"1-{uuid4()}.json").write_text(json.dumps({**info, "id": cid}))
    return vp


def run_backup(cli, raw: Path, output: Path, *opts: str):
    return CliRunner().invoke(
        cli["backup_app"],
        ["--raw-dir", str(raw), "--markdown-dir", str(output), "--format", "jsonl", *opts],
    )


# ---------- CLI & Browser Automation Tests ----------

def test_describe_and_cli_helpers(cli, tmp_path, monkeypatch):
    result = CliRunner().invoke(cli["app"], ["--describe"])
    assert result.exit_code == 0, result.stdout
    data = json.loads(result.stdout)
    assert data["name"] == "geminicli"
    assert data["default_cdp_url"] == "http://localhost:9222"
    assert "backup" in data["subcommands"]
    assert "--dry-run" in " ".join(data["examples"])

    assert cli["prompt_text"](("hello", "world"), "") == "hello world"
    assert cli["prompt_text"]((), "from stdin\n") == "from stdin"
    with pytest.raises(ValueError, match="prompt is required"):
        cli["prompt_text"]((), "")

    note = tmp_path / "note.txt"
    note.write_text("ok")
    assert cli["validate_files"]([note]) == [note]
    with pytest.raises(ValueError, match="file not found"):
        cli["validate_files"]([tmp_path / "missing.txt"])

    assert cli["normalize_save_args"](["--save"]) == ["--save", "."]
    assert cli["normalize_save_args"](["--save", "--model", "Neon"]) == ["--save", ".", "--model", "Neon"]
    assert cli["normalize_save_args"](["--save", "out.md"]) == ["--save", "out.md"]

    # Account resolution via accounts.json
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "accounts.json").write_text(json.dumps({
        "accounts": {
            "root.node@gmail.com": {"id": "root.node@gmail.com", "email": "root.node@gmail.com", "authUser": "0", "name": "Personal"},
            "work@example.com": {"id": "work@example.com", "email": "work@example.com", "authUser": "1", "name": "Work"},
        }
    }))
    assert cli["gemini_app_url"](None, raw) == "https://gemini.google.com/app"
    assert cli["gemini_app_url"]("0", raw) == "https://gemini.google.com/app"
    assert cli["gemini_app_url"]("1", raw) == "https://gemini.google.com/u/1/app"
    assert cli["gemini_app_url"]("work@example.com", raw) == "https://gemini.google.com/u/1/app"
    with pytest.raises(ValueError, match="Unknown Gemini account"):
        cli["gemini_app_url"]("nobody", raw)


def test_dry_run_validates_files_and_reads_stdin(cli, tmp_path):
    f = tmp_path / "doc.txt"
    result = CliRunner().invoke(cli["app"], ["--dry-run", "--file", str(f)], input="prompt")
    assert result.exit_code != 0
    f.write_text("hello")
    result = CliRunner().invoke(
        cli["app"],
        ["--dry-run", "--model", "Neon", "--account", "1", "--temporary", "--pick", "Canvas", "--file", str(f)],
        input="from stdin",
    )
    assert result.exit_code == 0, result.stdout
    out = json.loads(result.stdout)
    assert out["prompt"] == "from stdin"
    assert out["model"] == "Neon"
    assert out["url"] == "https://gemini.google.com/u/1/app"
    assert out["temporary"] is True
    assert out["picks"] == ["Canvas"]
    assert out["submit"] is False
    assert out["files"] == [str(f)]


def test_open_dispatch_opens_newest_match(tmp_path, monkeypatch):
    from playwright import sync_api

    monkeypatch.setattr(sync_api, "sync_playwright", lambda: pytest.fail("open must not launch browser"))
    folder = tmp_path / "Documents" / "gemini"
    folder.mkdir(parents=True)
    older = folder / "SVD Old.md"
    older.write_text("# SVD Old\n\n- Link: https://gemini.google.com/app/aaaa1111\n- Updated: 2026-01-01T00:00:00Z\n")
    newer = folder / "Understanding SVD Intuitively.md"
    newer.write_text("# Understanding SVD Intuitively\n\n- Link: https://gemini.google.com/u/1/app/bbbb2222\n- Updated: 2026-12-01T00:00:00Z\n")

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.syspath_prepend(str(ROOT))
    opened = []
    monkeypatch.setattr(subprocess, "run", lambda args, *, check: opened.append((args, check)))
    monkeypatch.setattr(sys, "argv", [str(CLI), "open", "svd"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(CLI), run_name="__main__")
    assert exc.value.code == 0
    assert opened == [(["xdg-open", str(newer)], True)]


def test_browser_ui_helpers_and_save_flow(cli, tmp_path):
    from playwright.sync_api import sync_playwright

    saved_file = tmp_path / "reply.md"
    attachment = tmp_path / "notes.txt"
    attachment.write_text("hello")

    html = """
    <main>
      <div class="toolbar">
        <button aria-label="Turn on temporary chat" onclick="window.__temp = true"></button>
        <button data-test-id="bard-mode-menu-button" onclick="document.getElementById('modes').hidden = false">Neon</button>
        <button aria-label="Upload and tools" onclick="document.getElementById('tools').hidden = false">Tools</button>
      </div>
      <div id="modes" hidden>
        <button data-test-id="bard-mode-option-1" onclick="document.querySelector('[data-test-id=bard-mode-menu-button]').textContent='Carbon'; document.getElementById('modes').hidden=true;">Code and complex work\nCarbon</button>
        <button data-test-id="bard-mode-option-2">Deeper analysis\nNeon</button>
      </div>
      <div id="tools" hidden>
        <button role="menuitem" onclick="window.__tool = 'Canvas'; document.getElementById('tools').hidden=true;">Canvas</button>
      </div>
      <input type="file" accept=".txt,.pdf" />
      <input type="file" accept="image/*" />
      <div role="textbox" aria-label="Enter a prompt for Gemini" contenteditable="true"></div>
      <button aria-label="Send message" onclick="
        history.replaceState({}, '', '/u/1/app/abcdef1234567890');
        document.getElementById('thread').innerHTML = '<model-response><message-content>Visible text</message-content><button aria-label=\\'Copy\\' onclick=\\'navigator.clipboard.writeText(&quot;**Copied Markdown**&quot;)\\'></button></model-response>';
      ">Send</button>
      <div id="thread"></div>
    </main>
    """

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.route("https://gemini.test/**", lambda route: route.fulfill(content_type="text/html", body=html))
        page.goto("https://gemini.test/app")

        # Verify mode selection + error reporting
        with pytest.raises(RuntimeError, match="not found; modes:"):
            cli["_select_mode"](page, "MissingMode", 0)
        chosen = cli["_select_mode"](page, "Carbon", 0)
        assert "Carbon" in chosen
        assert cli["_composer_mode"](page) == "Carbon"

        # Verify tool drawer click via --pick fallback
        cli["_click_ui_text"](page, "Canvas", 0)
        assert page.evaluate("window.__tool") == "Canvas"

        # Verify file attachment chooses non-image input for .txt
        cli["_attach_files"](page, [attachment], 0)
        assert page.locator('input[type="file"]:not([accept*="image"])').evaluate("el => el.files[0]?.name") == "notes.txt"

        # Verify submit + Copy interception -> Markdown saved
        box = cli["_visible_first"](page, cli["PROMPT_SELECTORS"], "prompt box")
        box.fill("Explain this")
        cli["_visible_first"](page, cli["SEND_SELECTORS"], "send").click()
        page.wait_for_url("**/app/abcdef1234567890", timeout=5000)
        page.evaluate("() => { navigator.clipboard.writeText = async text => { window.geminicliCopy = text; }; }")
        last_reply = page.locator("model-response").last
        last_reply.locator('button[aria-label="Copy"]').click()
        copied = page.wait_for_function("window.geminicliCopy || false").json_value()
        saved_file.write_text(cli["saved_markdown"](page.url, "Explain this", copied))
        text = saved_file.read_text()
        assert "link: https://gemini.test/u/1/app/abcdef1234567890" in text
        assert "## User\n\nExplain this" in text
        assert "## Gemini\n\n**Copied Markdown**" in text
        browser.close()


# ---------- Backup & Widget Conversion Tests ----------

def test_backup_dry_run_publish_mtime_and_idempotence(cli, tmp_path, monkeypatch):
    raw, output = tmp_path / "raw", tmp_path / "out"
    when = 1795000000000
    turns = [make_turn(CID, R1, None, "First prompt", "First answer", ts_sec=1795000000)]
    capture(raw, turns, when=when)
    (raw / "catalog.json").write_text(json.dumps({
        CID: {"updateTime": when, "title": "Catalog Title", "accountId": "root.node@gmail.com", "authUser": "0"},
    }))

    dry = run_backup(cli, raw, output, "--dry-run")
    assert dry.exit_code == 0, dry.output
    assert json.loads(dry.stdout)["status"] == "would-create"
    assert not output.exists()

    res = run_backup(cli, raw, output)
    assert res.exit_code == 0, res.output
    target, = output.glob("*.md")
    assert target.name == "Catalog Title.md"
    assert target.stat().st_mtime_ns == when * 1_000_000
    content = target.read_text()
    assert f"- Link: https://gemini.google.com/app/{CID[2:]}" in content
    assert "- Account: root.node@gmail.com" in content
    assert "- Model: 3.1 Pro (gemini-4-neon)" in content
    assert "## User\n\nFirst prompt" in content
    assert "## Assistant\n\nFirst answer" in content

    # Warm-cache rerun skips snapshot parsing
    reads = []
    orig_snap = cli["snapshot"]
    monkeypatch.setitem(orig_snap.__globals__, "snapshot", lambda *a: (reads.append(a[0]), orig_snap(*a))[1])
    warm = run_backup(cli, raw, output, "--verbose")
    assert warm.exit_code == 0, warm.output
    assert json.loads(warm.stdout)["status"] == "up-to-date"
    assert not reads


def test_backup_stitches_paginated_versions(cli, tmp_path):
    raw, output = tmp_path / "raw", tmp_path / "out"
    t1 = make_turn(CID, R1, None, "Oldest question", "Oldest answer", ts_sec=1795000000)
    t2 = make_turn(CID, R2, R1, "Newest question", "Newest answer", ts_sec=1795000100)

    # Current capture is paginated (only newest turn + nextCursor)
    capture(raw, [t2], when=1795000100000, current=True, coverage="partial", cursor="next_cursor")
    # Older page in versions/ + observations/
    capture(raw, [t2], when=1795000100000, current=False, coverage="partial", cursor="next_cursor")
    capture(raw, [t1], when=1795000000000, current=False, coverage="partial", has_cursor=True)
    (raw / "catalog.json").write_text(json.dumps({
        CID: {"updateTime": 1795000100000, "title": "Stitched Chat", "authUser": "1"},
    }))

    res = run_backup(cli, raw, output, "--verbose")
    assert res.exit_code == 0, res.output
    row = json.loads(res.stdout)
    assert row["status"] == "done"
    assert row["source"] == "stitched"
    assert row["messages"] == 4
    text = (output / "Stitched Chat.md").read_text()
    assert text.index("Oldest question") < text.index("Newest question")
    assert f"- Link: https://gemini.google.com/u/1/app/{CID[2:]}" in text


def test_incomplete_newer_capture_preserves_prior_and_revisions(cli, tmp_path):
    raw, output = tmp_path / "raw", tmp_path / "out"
    capture(raw, [make_turn(CID, R1, None, "Prompt", "Complete reply")], when=1795000000000)
    assert run_backup(cli, raw, output).exit_code == 0
    target, = output.glob("*.md")
    old_bytes = target.read_bytes()

    # Newer partial/empty-draft capture must stay deferred
    capture(raw, [make_turn(CID, R1, None, "Prompt", "", ts_sec=1795000005, empty_draft=True)], when=1795000005000, coverage="partial")
    res = run_backup(cli, raw, output, "--verbose")
    assert res.exit_code == 0
    assert json.loads(res.stdout)["status"] == "deferred"
    assert target.read_bytes() == old_bytes

    # Newer complete branch replaces and archives old bytes in .revisions/
    capture(raw, [make_turn(CID, R1, None, "Prompt", "Updated reply", ts_sec=1795000010)], when=1795000010000)
    res = run_backup(cli, raw, output, "--verbose")
    assert res.exit_code == 0
    assert "Updated reply" in target.read_text()
    rev, = (output / ".revisions" / CID).glob("*.md")
    assert rev.read_bytes() == old_bytes


def test_titles_differing_only_by_case_get_windows_safe_names(cli, tmp_path):
    raw, output = tmp_path / "raw", tmp_path / "out"
    when = 1795000000000
    capture(raw, [make_turn(CID, R1, None, "P1", "Reply 1")], when=when)
    capture(raw, [make_turn(CID2, R2, None, "P2", "Reply 2", ts_sec=1795000001)], cid=CID2, when=when + 1000)
    (raw / "catalog.json").write_text(json.dumps({
        CID: {"updateTime": when, "title": "AI COE"},
        CID2: {"updateTime": when + 1000, "title": "AI CoE"},
    }))
    res = run_backup(cli, raw, output)
    assert res.exit_code == 0, res.output
    assert {path.name for path in output.glob("*.md")} == {"AI COE.md", "AI CoE (2).md"}

    # Repair exports that already collide, without changing content; reruns are stable.
    (output / "AI CoE (2).md").rename(output / "AI CoE.md")
    before = sorted(path.read_bytes() for path in output.glob("*.md"))
    names = []
    for _ in range(2):
        assert run_backup(cli, raw, output).exit_code == 0
        names.append({path.name for path in output.glob("*.md")})
        assert {name.casefold() for name in names[-1]} == {"ai coe.md", "ai coe (2).md"}
        assert sorted(path.read_bytes() for path in output.glob("*.md")) == before
    assert names[0] == names[1]


def test_long_title_truncation_and_hash_error(cli, tmp_path):
    raw, output = tmp_path / "raw", tmp_path / "out"
    long_title = "Word " * 70
    capture(raw, [make_turn(CID, R1, None, "Prompt", "Reply")], when=1795000000000)
    (raw / "catalog.json").write_text(json.dumps({CID: {"updateTime": 1795000000000, "title": long_title}}))
    assert run_backup(cli, raw, output).exit_code == 0
    target, = output.glob("*.md")
    assert len(target.name.encode()) < 255
    assert json.loads(run_backup(cli, raw, output, "--verbose").stdout)["status"] == "up-to-date"

    # Corrupt capture reports error and exits 1
    capture(raw, [make_turn(CID2, R2, None, "P2", "R2")], cid=CID2, when=1795000001000)
    (raw / f"{CID2}.json").write_text("{}")
    err = run_backup(cli, raw, output)
    assert err.exit_code == 1


def test_widgets_convert_to_screen_reader_friendly_markdown(cli, tmp_path):
    raw, output = tmp_path / "raw", tmp_path / "out"
    d12_dict = {
        "4": [[[[[None, None, None, [
            "places/ChIJ_TEST", "ChIJ_TEST", None, None, None, None, None, "+65 6123 4567",
            "10 Bayfront Ave, Singapore", None, None, None, None, 4.7,
            "https://maps.google.com/?cid=12345", "https://example.com/place",
        ]]]]]],
        "13": [[None, None, [[[1], "https://drive.google.com/open?id=drive123", "Design Spec.pdf"]]]],
        "57": [[["http://googleusercontent.com/immersive_entry_chip/0"], "imm_1", None, "Interactive Demo"]],
        "60": [[[[[None, 2, "clip.mp4"]], ["A serene ocean sunrise"], ["http://googleusercontent.com/generated_video_content/0"]]]],
        "81": [[["imm_map"], ["http://googleusercontent.com/map_location_reference/0"], ["ChIJ_TEST"], "Marina Cafe", 2, [
            None, None, None, ["places/ChIJ_TEST", "ChIJ_TEST", None, None, None, None, None, "+65 6123 4567",
                               "10 Bayfront Ave, Singapore", None, None, None, None, 4.7, "https://maps.google.com/?cid=12345"]]]],
        "87": [
            [None, [None, 4, "theme.mp3"]],
            None,
            ["Ocean Dawn", None, None, None, "Ambient", ["Calm", "Warm"]],
            [None, None, "Verse 1\nWaves roll in"],
            None, None, ["http://googleusercontent.com/generated_music_content/0"],
        ],
        "93": [["Morning Brief", [1790330400], [1790328728, 0], "Asia/Singapore"]],
        "96": ["sched-1", "Morning Brief", "hash", "Active"],
    }
    d12 = [
        d12_dict,
        None, None, None,
        [[["http://googleusercontent.com/youtube_content/0"], None, None, None, [
            [["Demo Talk", "abc123", "https://www.youtube.com/watch?v=abc123", "Tech Channel", None, [""], None, 10, None, "PT5M30S", "2026-05-01"]]
        ]]],  # 4: youtube
        None, None,
        [[[[None, None, None, [None, 1, "art.png", "https://lh3.googleusercontent.com/gg/fake"]]]]],  # 7: gen image
        None, None, None, None, None, None, None,
        [[None, None, None, [[None]*10 + ["Pocket Gadget", None, "https://example.com/shop", "SGD 42.00", None, None, "4.8", 12, None, "999", None, None, None, None, None, None, None, "ShopCo"]]]],  # 15: shopping
        None,
        [[["Grand Hotel", [], 4.6, 200, "5-star hotel", "Central stay.", "https://example.com/hotel", "$199"]]],  # 17: hotels
    ] + [None] * 10
    # 27: weather card
    d12[27] = [[[["http://googleusercontent.com/card_content/0", None, None, json.dumps([{"snippet": json.dumps({
        "current_conditions": {"forecast_location": "Singapore", "current_weather_conditions": {"temperature": "30°C", "condition": "sunny", "humidity": "70%", "precipitation": {"chance": "10%"}}},
        "daily_forecasts": {"daily_weather_forecasts": [{"forecast_day": "Today", "high_temperature": "32°C", "low_temperature": "26°C", "day_time_condition": "partly cloudy", "day_time_precipitation": {"chance": "20%"}}]},
    })}])]]]]
    d12.extend([None] * 28)
    d12[34] = [[["http://googleusercontent.com/action_card_content/1"], {"154": ["", "Terminal MCP", "Allow **Run command**?"]}]]
    d12[39] = [["Event created"]]
    d12[55] = ["Research Plan", [[1, "Web", "Step one research"]]]

    body = "\n\n".join([
        "http://googleusercontent.com/card_content/0",
        "http://googleusercontent.com/map_content/0",
        "Visit [Marina Cafe](http://googleusercontent.com/map_location_reference/0).",
        "http://googleusercontent.com/youtube_content/0",
        "http://googleusercontent.com/image_generation_content/0",
        "http://googleusercontent.com/generated_video_content/0",
        "http://googleusercontent.com/generated_music_content/0",
        "http://googleusercontent.com/immersive_entry_chip/0",
        "http://googleusercontent.com/deep_research_confirmation_content/0",
        "http://googleusercontent.com/action_card_content/1",
        '<EntityCard entity_id="999" entity_type="product" title="Pocket Gadget"/>',
        '<Section title="Overview"><TextBox text="Vanakkam" subtext="Greeting"/></Section>',
        '<Sequence><Step title="Start" subtitle="First">Do this</Step></Sequence>',
        '<Timeline><TimelineEvent time="2026" title="Launch">Released</TimelineEvent></Timeline>',
        '<Expansion term="MCP">Model Context Protocol</Expansion>',
        '<ElicitationsGroup message="Next steps"><Elicitation label="Go deeper" query="Go deeper"/></ElicitationsGroup>',
        '<FollowUp label="Ask more" query="Ask more"/>',
        '<Carousel><Image alt="Sunset" caption="Harbor sunset" src="x"/></Carousel>',
        '```json?chameleon\n{"component":"Bento","children":[{"component":"BentoCard","props":{"heading":"Card A","subheading":"Details"},"actions":{"open_url":"https://example.com/a"}}]}\n```',
        '```python?code_reference&code_event_index=1\nprint(42)\n```',
        "Inline `<FollowUp label='Literal'/>` stays untouched.",
    ])

    turn = make_turn(
        CID, R1, None, "Show all widgets", body,
        attachments=[[[None, 11, "brief.pdf", None, None, None, ["https://drive.google.com/open?id=att1"]]]],
        draft_extra={
            2: [None, [[["Fact", 0, 4], [1], [["https://example.com/ground#:~:text=x", "Grounded Source"]]]]],
            12: d12,
            30: [["imm_1", "u1", "Interactive Demo", None, "```html\n<h1>Hi</h1>\n```"]],
            37: [["Reasoning step details"], [[[""], "Connected to {tool_logo_placeholder} {tool_name_placeholder}", "Workspace"]]],
        },
        t3_extra={
            1: [["singapore weather", 1]],
            4: [[None, [], None, None, None, ["Checking Tools"]]],
            5: [[None, ["google", [None, None, "Google Search"]]]],
        },
    )
    capture(raw, [turn], when=1795000000000)
    (raw / "catalog.json").write_text(json.dumps({CID: {"updateTime": 1795000000000, "title": "All Widgets"}}))

    res = run_backup(cli, raw, output, "--verbose")
    assert res.exit_code == 0, res.output
    md = (output / "All Widgets.md").read_text()

    assert "Attachments: [brief.pdf](https://drive.google.com/open?id=att1)" in md
    assert "<summary>Thinking: Checking Tools</summary>" in md
    assert "**Tools:** Google Search, Connected to Workspace" in md
    assert "**Searches:** `singapore weather`" in md
    assert "**Singapore** (Current): 30°C, sunny, humidity 70%, rain 10%" in md
    assert "Today: 26°C–32°C, partly cloudy, rain 20%" in md
    assert "[Marina Cafe](https://maps.google.com/?cid=12345)" in md
    assert "YouTube: [Demo Talk](https://www.youtube.com/watch?v=abc123) (Tech Channel · 5:30 · 2026-05-01)" in md
    assert "[Generated image: art.png]" in md
    assert "> **Generated video (`clip.mp4`)**: A serene ocean sunrise" in md
    assert "> **Generated music:** Ocean Dawn (Ambient — Calm, Warm; file: `theme.mp3`)" in md
    assert "<summary>Lyrics: Ocean Dawn</summary>" in md
    assert "<summary>Canvas: Interactive Demo</summary>" in md
    assert "### Research Plan: Research Plan" in md
    assert "> **Tool permission request (Terminal MCP):** Allow Run command?" in md
    assert "[Pocket Gadget](https://example.com/shop) (SGD 42.00)" in md
    assert "### Overview" in md
    assert "**Vanakkam** (Greeting)" in md
    assert "1. **Start** (First): Do this" in md
    assert "- **2026 — Launch**: Released" in md
    assert "MCP (Model Context Protocol)" in md
    assert "**Next steps**\n- Go deeper" in md
    assert "**Follow-up:** Ask more" in md
    assert "- Image: Harbor sunset — Sunset" in md
    assert "- [Card A](https://example.com/a) — Details" in md
    assert "```python\nprint(42)\n```" in md
    assert "`<FollowUp label='Literal'/>`" in md
    assert "### Hotels" in md and "[Grand Hotel](https://example.com/hotel)" in md
    assert "> Event created" in md
    assert "> Scheduled action: **Morning Brief** — Status: Active (Asia/Singapore)" in md
    assert "- [Grounded Source](https://example.com/ground)" in md
    assert "- [Design Spec.pdf](https://drive.google.com/open?id=drive123)" in md
    assert "googleusercontent.com" not in md
