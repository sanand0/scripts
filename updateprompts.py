#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["typer>=0.12", "rapidfuzz>=3", "zstandard>=0.25; python_version < '3.14'"]
# ///
"""Update prompts.md from coding-agent logs and saved ChatGPT / Claude / Gemini chats.

What is already in a prompts file wins. This only ADDS: new sessions become new sections, and
sessions that continued get their new prompts appended. Edit, shorten, redact or delete anything:
each section's closing comment records how far it was synced, so removed prompts stay removed.

\b
Keep things out, or fixed:
  <private>...</private>            typed in a prompt: replaced by [private]
  #private                          on its own line in a prompt: that prompt is left out
  <!-- prompts: keep -->            in a section: never touch it. Above all sections: the whole file
  <!-- prompts: skip SESSION -->    anywhere in the file: never add that session
  ~/code/notes/updateprompts.toml   private rules: skip = [IDs], [[redact]] match = regex, with = text
API keys, tokens and passwords are always redacted.

\b
Examples:
  updateprompts.py --dry-run                     # preview for this repo, last 7 days
  updateprompts.py ~/code/blog --since 30d       # write new sections and continuations
  updateprompts.py talks/x/prompts.md --session https://chatgpt.com/c/6b29db74-...
  updateprompts.py compare ~/code/blog | jaq .   # your text vs the logs, as JSONL
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
import tomllib
from dataclasses import dataclass, field
from difflib import unified_diff
from pathlib import Path

import typer
from rapidfuzz import fuzz

import agentlog as A

HOME = Path.home()
CODE = HOME / "code"
CACHE = HOME / ".cache/sanand-scripts/updateprompts/index.json"
CONFIG = CODE / "notes/updateprompts.toml"
# C:/graphene is Plutonium's hourly mirror of graphene's agent history. Harmless where it doesn't exist.
BASES = [HOME, Path("C:/graphene")]
CHATS = [HOME / "Documents" / d for d in ("chatgpt", "claude", "gemini")]

# --- Rules learnt from 713 hand-written sections. Change these to change what gets into prompts.md.
KEEP_CONTINUE = False  # "continue", "proceed", ... with nothing else
THROWAWAY_UNDER = 40  # ignore new sessions with fewer characters typed in all: "What is 2 + 2?"
KEEP_ANSWERS = True  # my replies to questions the agent asked, each under the quoted question
KEEP_SIDE_NOTES = False  # full side-agent note; False = only what I wrote, plus the note's headline as a comment
LINK_PASTES_OVER = 1500  # a longer prompt that's also a file in the repo becomes a link to that file
CUT_PASTES_OVER = 6000  # in a longer chat prompt, drop the pasted transcript or data. Coding-agent prompts stay whole

UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
AGENT_ID = re.compile(rf"(?:codex resume|--resume[= ]|--conversation[= ])\s*(?:codex resume )?({UUID})")
CHAT_ID = re.compile(
    r"(?:chatgpt\.com/(?:g/[^/\s]+/)?c/|claude\.ai/chat/|gemini\.google\.com/(?:u/\d+/)?app/)([0-9a-f-]{16,36})"
)
SYNCED = re.compile(r" # synced (\S+)")
SEPARATOR = re.compile(r"^-{3,}\s*(?:<!--.*?-->)?\s*$")
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
DATE = r"\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+20\d\d"
OWN_HEADING = re.compile(rf"{DATE}|\((?:Codex|Claude|Copilot|Gemini|ChatGPT|Antigravity)[^)]*\)", re.IGNORECASE)
# Text that agents inject as "user" messages. Not mine.
NOISE = re.compile(
    r"# AGENTS\.md instructions|<(?:environment_context|subagent_notification|task-notification|turn_aborted|"
    r"user_instructions|skill|user_shell_command|system-reminder|local-command|command-|bash-|agent-message|event |"
    r"permissions|INSTRUCTIONS|artifact-content|codex_internal|hook)|\[Request interrupted|"
    r"This session is being continued|Caveat: |\[Image: source|Base directory for this skill|"
    r"(?:cd \S+\s+)?(?:codex|claude|agy|copilot)(?: resume \S+)?(?: --[^\n]*)?$|Warning: apply_patch was"  # my launch command, pasted into the agent by mistake
)
CONTINUE = re.compile(r"(?:ok|yes|sorry|please)?[, ]*(?:con?t\w*n\w*e|proceed|go on|resume)[.! ]*(?:please)?[.!]*", re.IGNORECASE)
SIDE_NOTE = re.compile(r"Here is a note offered by a side agent:\s*((?:>.*(?:\n|$)|\s*\n)+)")
PASTE_START = re.compile(
    r"^(?:#+ *(?:transcript|chat|conversation)\b.*|\*\*[^*\n]{1,60}\*\*:? *\[?\d|\[?\d{1,2}:\d\d(?::\d\d)?\]?\s|<[a-z][\w-]*>\s*$|"
    r"\((?:txt|pdf|csv)\) \d+ bytes|Traceback |[\[{]\s*$|-{3,}\s*$|# .+)",
    re.IGNORECASE | re.MULTILINE,
)
VOICE_DATA = re.compile(r"```json\s*\{\s*\"start_timestamp\".*?```", re.DOTALL)  # ChatGPT voice mode adds this
ANSWERS = re.compile(r"<send_user_message_question_reply>\s*(.*?)\s*</send_user_message_question_reply>", re.DOTALL)
SECRETS = [
    ("API key", re.compile(r"\b(?:sk-[\w-]{20,}|AIza[\w-]{30,}|gh[pousr]_\w{30,}|github_pat_\w{30,}|xox[abpr]-[\w-]{20,}|AKIA[A-Z0-9]{16}|hf_\w{30,}|npm_\w{30,}|cfut_\w{20,})")),
    ("token", re.compile(r"\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,}")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL)),
    # Needs a digit or symbol, and must not look like code: password=sys.argv[2]
    ("password", re.compile(r"(?i)(?<=password)(\s+is\s+|\s*[:=]\s*)(?![\w.]+[\[(])[`'\"]?(?=\S*[\d!@#%^&*])[^\s`'\"<>{}$]{6,}[`'\"]?")),
]

app = typer.Typer(add_completion=False, help=__doc__, rich_markup_mode=None)


@dataclass
class Prompt:
    text: str
    steering: bool
    ts: str


@dataclass
class Session:
    id: str
    tool: str
    path: Path
    cwd: str = ""
    start: str = ""
    interactive: bool = True
    title: str = ""
    command: str = ""  # how it was launched
    footer: str = ""  # how to resume or open it
    prompts: list[Prompt] = field(default_factory=list)


def config() -> dict:
    return tomllib.loads(CONFIG.read_text(encoding="utf8")) if CONFIG.exists() else {}


def tilde(path: str) -> str:
    """Same folder, same name, whichever machine or container logged it."""
    path = path.replace("\\", "/")
    return re.sub(r"^(?:/home/\w+|/c/Users/\w+|C:/Users/\w+)(?=/|$)", "~", re.sub(r"^(?:C:|/c)/code(?=/|$)", "~/code", path))


# --- Find sessions


def log_files() -> dict[str, tuple[str, Path]]:
    """Session ID → (tool, newest copy). Reading only names keeps this fast over thousands of logs."""
    found: dict[str, tuple[str, Path]] = {}
    for base in BASES:
        for tool, folder, pattern in (
            ("codex", ".codex/sessions", "**/*.jsonl*"),
            ("codex", ".codex/archived_sessions", "*.jsonl*"),
            ("claude", ".claude/projects", "*/*.jsonl"),
            ("copilot", ".copilot/session-state", "*/events.jsonl"),
            ("agy", ".gemini/antigravity-cli/brain", "*/.system_generated/logs/transcript_full.jsonl"),
        ):
            for path in (base / folder).glob(pattern):
                name = path.name if tool in {"codex", "claude"} else path.relative_to(base / folder).parts[0]
                if ids := re.findall(UUID, name):
                    old = found.get(ids[-1])
                    if not old or path.stat().st_mtime > old[1].stat().st_mtime:
                        found[ids[-1]] = (tool, path)
    return found


def open_log(path: Path):
    return A.zstd.open(path, "rt", encoding="utf8", errors="replace") if path.suffix == ".zst" else path.open(encoding="utf8", errors="replace")


def head(path: Path, limit: int = 60) -> list[dict]:
    rows = []
    with open_log(path) as lines:
        for line, _ in zip(lines, range(limit)):
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass  # half-written last line of a live session
    return rows


def agy_meta(path: Path) -> dict:
    root = path.parents[4]
    return A.BACKENDS["agy"]._load_db_metadata(root, A.Stats()).get(path.parents[2].name, {})


def describe(tool: str, path: Path) -> dict:
    """cwd, start and whether I typed it (not a sub-agent or a script)."""
    if tool == "agy":
        rows, meta = head(path, 1), agy_meta(path)
        return {"cwd": tilde(meta.get("cwd") or ""), "start": rows[0].get("created_at", "") if rows else "", "interactive": not meta.get("parent_conversation_id")}
    rows = head(path, 1 if tool in {"codex", "copilot"} else 60)
    if tool == "codex":
        meta = (rows[0].get("payload") or {}) if rows else {}
        source = meta.get("source")
        return {"cwd": tilde(meta.get("cwd") or ""), "start": meta.get("timestamp") or "", "interactive": isinstance(source, str) and source != "exec"}
    if tool == "copilot":
        data = rows[0].get("data") or {} if rows else {}
        return {"cwd": tilde((data.get("context") or {}).get("cwd") or ""), "start": data.get("startTime") or "", "interactive": True}
    pick = lambda key: next((row[key] for row in rows if row.get(key)), "")
    return {"cwd": tilde(pick("cwd")), "start": pick("timestamp"), "interactive": not pick("entrypoint").startswith("sdk")}


def sessions() -> dict[str, Session]:
    cache = json.loads(CACHE.read_text(encoding="utf8")) if CACHE.exists() else {}
    out, fresh = {}, {}
    files = log_files()
    for n, (sid, (tool, path)) in enumerate(files.items(), 1):
        # A session's first lines never change, so the path alone is a safe key
        info = cache.get(str(path))
        if not info:
            if n % 200 == 0:
                print(f"\rReading new logs [{n}/{len(files)}]", end="", file=sys.stderr, flush=True)
            info = describe(tool, path)
        fresh[str(path)] = info
        out[sid] = Session(sid, tool, path, **info)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(fresh), encoding="utf8")
    return out


def chat_files() -> dict[str, Path]:
    found = {}
    for folder in CHATS:
        for path in folder.glob("*.md"):
            with path.open(encoding="utf8", errors="replace") as f:
                if match := CHAT_ID.search(f.read(700)):
                    found[match[1]] = path
    return found


# --- Read one session


def load(s: Session) -> Session:
    """Fill in prompts, title, launch command and footer."""
    if s.tool == "chat":
        return load_chat(s)
    backend = A.BACKENDS[s.tool]
    root = {"claude": s.path.parents[1], "copilot": s.path.parents[2], "agy": s.path.parents[4] if s.tool == "agy" else None}.get(s.tool)
    if s.tool == "codex":  # agentlog scans every log for an ID; we already know the file
        backend = type("OneFile", (A.CodexBackend,), {"_iter_files": lambda *_: [s.path]})()
        root = s.path.parent
    if s.tool == "copilot":  # the mirrored database can't be opened read-only; the event log has the same prompts
        backend = type("NoDatabase", (A.CopilotBackend,), {"_connect": lambda *_: None})()
    events, _ = backend.collect_events(root=root, strict=False, session_id=s.id)
    s.prompts = clean([Prompt(text, steering, ts) for text, steering, ts in A.extract_prompts(backend, events)])
    raw = [event.raw for event in events]
    model = effort = ""
    free = False  # ran without permission prompts
    if s.tool == "codex":
        turn = next((r["payload"] for r in raw if r.get("type") == "turn_context"), {})
        sandbox = turn.get("sandbox_policy")
        model, effort = turn.get("model") or "", turn.get("effort") or ""
        free = turn.get("approval_policy") == "never" and "danger-full-access" in json.dumps(sandbox)
        flags = " --yolo" if free else ""
        # Sessions stopped before their first turn log neither
        s.command = f"codex{flags}" + (f" --model {model}" if model else "") + (f" --config model_reasoning_effort={effort}" if effort else "")
        s.footer = f"codex resume {s.id}{flags}"
    elif s.tool == "claude":
        replies = [r for r in raw if r.get("type") == "assistant" and not r.get("isSidechain")]
        full = next((m for r in replies if (m := (r.get("message") or {}).get("model", "")) and m != "<synthetic>"), "")
        family = re.match(r"claude-([a-z]+)", full)
        model = family[1] if family else full
        effort = next((r["effort"] for r in replies if isinstance(r.get("effort"), str)), "")
        flags = " --dangerously-skip-permissions" if any(r.get("permissionMode") == "bypassPermissions" for r in raw) else ""
        s.command = f"claude{flags}" + (f" --model {model}" if model else "") + (f" --effort {effort}" if effort else "")
        s.footer = f"claude --resume {s.id}{flags}"
        s.title = next((r["aiTitle"] for r in reversed(raw) if r.get("aiTitle")), "")
    elif s.tool == "copilot":
        change = next((r["data"] for r in raw if r.get("type") == "session.model_change"), {})
        free = any((r.get("data") or {}).get("allowAllPermissions") for r in raw if r.get("type") == "session.permissions_changed")
        flags = " --yolo" if free else ""
        s.command = f"copilot{flags} --model {change.get('newModel') or 'auto'}" + (f" --effort {change['reasoningEffort']}" if change.get("reasoningEffort") else "")
        s.footer = f"copilot --resume={s.id}{flags}"
    elif s.tool == "agy":
        full = next((r["model"] for r in raw if r.get("model")), "")
        match = re.fullmatch(r"(.+)-(low|medium|high)", full)
        s.command = f"agy --model {match[1]} --effort {match[2]}" if match else f"agy --model {full}".removesuffix(" --model ")
        s.footer = f"agy --conversation={s.id}"
        s.title = agy_meta(s.path).get("title") or ""
    return s


def tidy_export(text: str) -> str:
    """Undo what the chat exporters add: quote marks, Markdown escapes and app links."""
    if all(line.startswith(">") for line in text.split("\n")):
        text = re.sub(r"(?m)^> ?", "", text)
    text = re.sub(r"\[\$([\w-]+)\]\(app://[^)]*\)", r"@\1", text)
    text = re.sub(r"(?m)^\[[^\]\n]*\]\(file_\w+\.dat\)(?: \(\d+x\d+\))?\s*", "", text)  # attached screenshots
    text = re.sub(r"^@Create image\s*", "", text.replace("&#x20;", " ").strip())
    return re.sub(r"\\([~_*`\[\](){}<>#@.:|-])", r"\1", text).replace("\\\n", "\n").strip()


def load_chat(s: Session) -> Session:
    text = s.path.read_text(encoding="utf8", errors="replace")
    link = re.search(r'https://[^\s"]*' + re.escape(s.id), text)
    s.footer = f"{s.path.stem}: {link[0] if link else s.id}"
    s.title = s.path.stem
    turn = re.compile(r"^#{1,2} (User|Human|ChatGPT|Claude|Assistant|Gemini)\s*$", re.IGNORECASE | re.MULTILINE)
    marks = list(turn.finditer(text))
    created = re.search(r"^(?:date: |- (?:Created|Updated): )(.+)$", text, re.MULTILINE)
    raw = []
    for n, mark in enumerate(marks):
        if mark[1].lower() not in {"user", "human"}:
            continue
        body = text[mark.end() : marks[n + 1].start() if n + 1 < len(marks) else len(text)].strip("\n")
        ts = re.match(r"_(\d{4}-\d\d-\d\dT[\d:.]+Z)_\s*", body)
        body = body[ts.end() :] if ts else body
        if all(line.startswith("    ") or not line.strip() for line in body.split("\n")):
            body = re.sub(r"(?m)^ {4}", "", body)  # older Claude exports indent my messages
        raw.append(Prompt(tidy_export(body.strip()), False, ts[1] if ts else f"#{len(raw) + 1:04}"))
    s.start = raw[0].ts if raw and raw[0].ts[0] != "#" else created[1] if created else ""
    s.prompts = [Prompt(cut_paste(p.text), p.steering, p.ts) for p in clean(raw)]
    return s


# --- Clean and redact


def redact(text: str) -> str:
    text = re.sub(r"<private>.*?</private>", "[private]", text, flags=re.DOTALL | re.IGNORECASE)
    for name, pattern in SECRETS:
        text = pattern.sub(lambda m, name=name: "".join(m.groups()) + f"[redacted {name}]", text)
    for rule in config().get("redact", []):
        text = re.sub(rule["match"], rule.get("with", "[redacted]"), text)
    return text


def answers(match: re.Match) -> str:
    if not KEEP_ANSWERS:
        return ""
    return "\n\n".join(f"> {a['question']}\n\n{a['answer']}" for a in json.loads(match[1]))


def side_note(match: re.Match) -> str:
    if KEEP_SIDE_NOTES:
        return match[0]
    headline = re.search(r"Heads up · (.+)", match[1])
    return f"<!-- Re: {headline[1].strip().replace('--', '–')} -->\n" if headline else ""


def cut_paste(text: str) -> str:
    """Keep what I typed; note the size of a pasted transcript or data dump that follows it."""
    if len(text) > CUT_PASTES_OVER:
        for mark in PASTE_START.finditer(text):
            if mark.start() > 40 and len(text) - mark.start() > 0.6 * len(text):
                pasted = text[mark.start() :].lstrip("- \n")
                first = pasted.split("\n")[0][:60].replace("--", "–").replace(">", "")
                return f"{text[: mark.start()].strip()}\n\n<!-- pasted: {len(pasted):,} characters, from: {first} -->"
    return text


def clean(prompts: list[Prompt]) -> list[Prompt]:
    out = []
    for p in prompts:
        text = A._unwrap_pasted_content(p.text).strip()
        if NOISE.match(text) or re.search(r"(?m)^#private\s*$", text):
            continue
        text = SIDE_NOTE.sub(side_note, ANSWERS.sub(answers, VOICE_DATA.sub("", text))).strip()
        if not text or (not KEEP_CONTINUE and CONTINUE.fullmatch(text)):
            continue
        out.append(Prompt(redact(text), p.steering, p.ts))
    return out


# --- Read and write prompts files


@dataclass
class Section:
    text: str
    start: int  # offset in the file

    @property
    def ids(self) -> list[str]:
        comments = " ".join(re.findall(r"<!--.*?-->", self.text, re.DOTALL))
        return list(dict.fromkeys(AGENT_ID.findall(comments) or CHAT_ID.findall(comments)))

    @property
    def prompts(self) -> list[str]:
        """Prompts as written, without comments."""
        parts, current, fence = [], [], ""
        for line in self.text.split("\n")[1:]:
            if mark := FENCE.match(line):
                fence = "" if fence and mark[1].startswith(fence) and not line.strip(" `~\r") else fence or mark[1]
            if not fence and SEPARATOR.match(line):
                parts.append(current)
                current = []
            else:
                current.append(line)
        texts = (re.sub(r"<!--.*?-->", "", "\n".join(p), flags=re.DOTALL).strip() for p in [*parts, current])
        return [t for t in texts if t]


def split_sections(text: str) -> tuple[str, list[Section]]:
    """Split at my own ## headings. Unfenced ## lines inside a pasted prompt are not headings."""
    lines = text.splitlines(keepends=True)
    intro = re.split(r"(?m)^## ", text)[0]
    whole = bool(re.search(r"<!--[^>]*(?:codex|claude|copilot|agy|https://)", intro))  # one build prompt under the title
    starts, offset, fence, after_footer = [0] if whole else [], 0, "", not whole
    for n, line in enumerate(lines):
        if mark := FENCE.match(line):
            fence = "" if fence and mark[1].startswith(fence) and not line.strip(" `~\r\n") else fence or mark[1]
        elif not fence and line.startswith("## "):
            following = next((x for x in lines[n + 1 : n + 5] if x.strip()), "")
            if after_footer or OWN_HEADING.search(line) or (following.startswith("<!--") and not whole):
                starts.append(offset)
                after_footer = False
        if AGENT_ID.search(line):
            after_footer = True
        offset += len(line)
    ends = [*starts[1:], len(text)]
    return text[: starts[0]] if starts else text, [Section(text[a:b], a) for a, b in zip(starts, ends)]


def normal(text: str) -> str:
    """Compare words only: ignore fences, escapes, emphasis, punctuation and spacing."""
    text = re.sub(r"\]\((?:https?:|mailto:|/plugins/)[^)]*\)", "]", re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL))
    fenced = re.fullmatch(r"(`{3,})[^\n]*\n(.*)\n\1", text.strip(), re.DOTALL)
    return re.sub(r"[\W_]+", " ", fenced[2] if fenced else text).lower().strip()


def similarity(a: str, b: str) -> float:
    if a == b:
        return 1
    part = fuzz.partial_ratio(a, b) * 0.85 if min(len(a), len(b)) > 60 else 0
    return min(max(fuzz.ratio(a, b), part) / 100, 0.999)


def align(mine: list[str], logged: list[str], cutoff: float = 0.55) -> list[tuple[int | None, int | None, float]]:
    """Best in-order pairing of my prompts with logged prompts. None = no counterpart."""
    a, b = [normal(x) for x in mine], [normal(x) for x in logged]
    sim = [[s if (s := similarity(x, y)) > cutoff else 0 for y in b] for x in a]
    best = [[0.0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in reversed(range(len(a))):
        for j in reversed(range(len(b))):
            best[i][j] = max(best[i + 1][j], best[i][j + 1], best[i + 1][j + 1] + sim[i][j])
    i = j = 0
    out = []
    while i < len(a) or j < len(b):
        if i < len(a) and j < len(b) and sim[i][j] and abs(best[i][j] - best[i + 1][j + 1] - sim[i][j]) < 1e-9:
            out.append((i, j, sim[i][j]))
            i, j = i + 1, j + 1
        elif i < len(a) and best[i][j] == best[i + 1][j]:
            out.append((i, None, 0.0))
            i += 1
        else:
            out.append((None, j, 0.0))
            j += 1
    return out


def saved_pastes(folder: Path) -> dict[str, Path]:
    """Long prompts I saved as files (e.g. prompts/01-brief.md), by their text."""
    files = [*folder.glob("*prompt*.md"), *folder.glob("prompts/**/*.md")]
    return {normal(p.read_text(encoding="utf8", errors="replace")): p for p in files if p.name != "prompts.md" and p.stat().st_size > LINK_PASTES_OVER}


def body(prompts: list[Prompt], file: Path) -> str:
    pastes = saved_pastes(file.parent) if any(len(p.text) > LINK_PASTES_OVER for p in prompts) else {}
    out = ""
    for n, p in enumerate(prompts):
        note, typed, pasted = re.fullmatch(r"(<!-- Re: .*? -->\n)?(.*?)(\n\n<!-- pasted: .*? -->)?", p.text, re.DOTALL).groups(default="")
        text = note + A.fence_prompt(typed) + pasted
        if len(p.text) > LINK_PASTES_OVER and pastes:
            key = normal(p.text)
            score, path = max((similarity(key, k), v) for k, v in pastes.items())
            if score > 0.95:
                text = f"[PASTED]({path.relative_to(file.parent).as_posix()})"
        out += ("\n\n--- <!-- steering -->\n\n" if p.steering else "\n\n---\n\n") * bool(n) + text
    return out


def when(ts: str) -> dt.datetime | None:
    parsed = A.parse_iso8601(ts)
    return parsed.astimezone() if parsed else None


def title(s: Session) -> str:
    if s.title:
        return s.title
    first = re.sub(r"[`*_#]|<!--.*?-->", "", s.prompts[0].text).strip()
    sentence = re.split(r"(?<=[^.\d])[.:?!](?:\s|$)|\n", first)[0]
    return sentence if len(sentence) <= 60 else sentence[:60].rsplit(" ", 1)[0]


def render(s: Session, file: Path) -> str:
    date = when(s.start)
    header = f"## {title(s)}" + (f", {date:%d %b %Y}" if date else "")
    synced = f" # synced {s.prompts[-1].ts}"
    if s.tool == "chat":
        return f"{header}\n\n<!-- {s.footer}{synced} -->\n\n{body(s.prompts, file)}\n\n"
    return f"{header}\n\n<!--\ncd {s.cwd}\n{s.command}\n-->\n\n{body(s.prompts, file)}\n\n<!-- {s.footer}{synced} -->\n\n"


GENERIC = {"agents", "improvements", "prompt", "prompts", "scripts", "setup", "tests", "usage"}  # words, not just script names


# --- Decide where a session belongs


def prompts_files(folder: Path) -> list[Path]:
    skip = {"node_modules", ".git", ".venv"}
    found = [p for p in folder.rglob("prompts.md") if not skip & set(p.parts)]
    shared = folder / "prompts"  # one file per script, as in ~/code/scripts
    return found + (sorted(shared.glob("*.md")) if shared.is_dir() and not (folder / "prompts.md").exists() else [])


def route(s: Session, files: list[Path]) -> Path | None:
    """The prompts file this session was about: what my prompts name, then what the agent touched, then the folder's own."""
    folder = {tilde(str(f.parent)): f for f in files if f.name == "prompts.md"}
    below = [f for f in files if tilde(str(f)).startswith(s.cwd + "/") and tilde(str(f.parent)) != s.cwd]
    up = s.cwd
    while up not in folder and "/" in up:
        up = up.rsplit("/", 1)[0]
    own = folder.get(up)
    if not below:
        # A new project gets its own file, as does a new folder whose siblings each have one (e.g. datastories/*/)
        parent = s.cwd.rsplit("/", 1)[0]
        siblings = sum(f.rsplit("/", 1)[0] == parent for f in folder)
        return own if own and (up == s.cwd or siblings < 2) else (Path(s.cwd).expanduser() / "prompts.md").resolve()
    first, rest = s.prompts[0].text, "\n".join(p.text for p in s.prompts[1:])
    with open_log(s.path) as log:
        raw = log.read()

    def score(f: Path) -> float:
        if f.name != "prompts.md":  # prompts/NAME.md is about the script NAME
            name = re.escape(f.stem)
            asked = re.compile(rf"(?:scripts/|prompts/|\./|[`/]){name}(?![\w-])|(?<![\w-]){name}\.(?:py|sh|md|service)\b")
            touched = [] if f.stem in GENERIC else [f"prompts/{f.stem}.md", f"scripts/{f.stem}", f"{f.stem}.py"]
        else:
            relative = tilde(str(f.parent))[len(s.cwd) + 1 :]
            tail = r"(?![\w-])" if re.search(r"[-\d/]", relative) else "/"  # "analysis" is a word; "analysis/" is a folder
            asked, touched = re.compile(r"(?<![\w-])" + re.escape(relative) + tail), [f"{relative}/"]
        return 20 * len(asked.findall(first)) + 5 * len(asked.findall(rest)) + min(sum(map(raw.count, touched)) / 20, 15)

    best = max(below, key=score)
    # The folder's own file is the default, so a passing mention isn't enough to move a session out of it
    return best if score(best) >= (15 if own else 1) else own


# --- Commands


def since_date(text: str) -> dt.datetime:
    if match := re.fullmatch(r"(\d+)d", text):
        return dt.datetime.now().astimezone() - dt.timedelta(days=int(match[1]))
    return dt.datetime.fromisoformat(text).astimezone()


def frozen(text: str) -> bool:
    return "<!-- prompts: keep -->" in text


def continue_sections(text: str, known: dict[str, Session], file: Path, after: dt.datetime, backfill: bool) -> tuple[str, list[str]]:
    """Append prompts typed after the last sync. Sections without a sync mark are mine: only report those."""
    notes = []
    for section in reversed(split_sections(text)[1]):  # bottom up, so offsets stay valid
        if frozen(section.text) or len(section.ids) != 1 or section.ids[0] not in known:
            continue
        s = known[section.ids[0]]
        mark = SYNCED.search(section.text)
        # Reading logs is slow, so skip those that haven't changed since the sync (or, without a mark, since --since)
        changed = dt.datetime.fromtimestamp(s.path.stat().st_mtime).astimezone()
        if not backfill and changed <= ((when(mark[1]) if mark else None) or after):
            continue
        load(s)
        if mark:
            last = mark[1]
        else:
            pairs = align(section.prompts, [p.text for p in s.prompts])
            matched = [j for i, j, _ in pairs if i is not None and j is not None]
            if not matched:
                continue
            last = s.prompts[matched[-1]].ts
        new = [p for p in s.prompts if p.ts > last]
        heading = section.text.split("\n")[0].lstrip("# ")
        if s.tool == "chat" and not mark:
            continue  # one chat often feeds several prompts files; I pick the parts by hand
        if new and not mark and not backfill:
            notes.append(f"🟡 {heading}: {len(new)} later prompts not in the file. Add with --backfill")
            continue
        if not new:
            continue
        added = body(new, file)
        footer = f"<!-- {s.footer} # synced {new[-1].ts} -->"
        old = re.search(rf"<!--[^>]*?{s.id}[^>]*?-->\s*\Z", section.text)
        kept = section.text[: old.start()] if old else section.text
        separator = "--- <!-- steering -->" if new[0].steering else "---"
        updated = f"{kept.rstrip()}\n\n{separator}\n\n{added}\n\n{footer}\n\n"
        text = text[: section.start] + updated + text[section.start + len(section.text) :]
        notes.append(f"🟢 {heading}: +{len(new)} prompts")
    return text, notes


def heading_date(section: str) -> dt.date | None:
    match = re.search(DATE, section.split("\n")[0])
    try:
        return dt.datetime.strptime(match[0], "%d %b %Y").date() if match else None
    except ValueError:
        return None  # "4 April 2026": leave it out of the ordering


def insert(text: str, new: list[Session], file: Path) -> str:
    """Slot new sections in by date: newest first, unless this file runs oldest first."""
    intro, old = split_sections(text or "# Prompts\n\n")
    blocks = [s.text for s in old]
    dates = [d for b in blocks if (d := heading_date(b))]
    oldest_first = len(dates) > 1 and dates[0] < dates[-1]
    for s in sorted(new, key=lambda s: s.start):
        day = when(s.start).date() if when(s.start) else dt.date.today()
        later = [i for i, b in enumerate(blocks) if (d := heading_date(b)) and (d > day if oldest_first else d <= day)]
        fallback = len(blocks) if oldest_first or dates else 0
        at = later[0] if later else fallback
        if at:
            blocks[at - 1] = blocks[at - 1].rstrip() + "\n\n"
        blocks.insert(at, render(s, file))
    return ((intro.rstrip() + "\n\n").lstrip() + "".join(blocks)).rstrip() + "\n"


@app.command()
def update(
    paths: list[Path] = typer.Argument(None, help="Repos or prompts files. Default: this folder."),
    since: str = typer.Option("7d", help="Add sessions started since: 30d or 2026-12-01."),
    session: list[str] = typer.Option([], help="Add this session ID or chat URL to the prompts file given."),
    backfill: bool = typer.Option(False, help="Also append later prompts to sections you wrote by hand."),
    dry_run: bool = typer.Option(False, help="Show the diff. Write nothing."),
) -> None:
    """Add new sessions and continued prompts to prompts.md (the default command)."""
    known, chats = sessions(), chat_files()
    everything = known | {i: Session(i, "chat", p) for i, p in chats.items()}
    elsewhere = [p.read_text(encoding="utf8", errors="replace") for g in ("*/prompts.md", "*/*/prompts.md", "*/prompts/*.md") for p in CODE.glob(g)]
    skip, after = set(config().get("skip", [])), since_date(since)
    for path in [p.expanduser().resolve() for p in paths or [Path(".")]]:
        # Given one file, still weigh it against the repo's others, but write only to it
        only = path if path.suffix == ".md" else None
        repo = next((p for p in path.parents if (p / ".git").exists()), path.parent) if only else path
        if not repo.is_dir():  # a mistyped folder must never fall back to its parent
            raise typer.BadParameter(f"No such folder: {repo}")
        files = prompts_files(repo)
        files += [only] if only and only not in files else []
        texts = {f: f.read_text(encoding="utf8") if f.exists() else "" for f in files}
        # An ID in any repo's prompts file counts as done: that covers skip comments and sections I moved
        seen = set(re.findall(UUID, "\n".join([*texts.values(), *elsewhere]))) | skip
        new: dict[Path, list[Session]] = {}
        written = [normal(p) for text in texts.values() for s in split_sections(text)[1] for p in s.prompts]
        for ref in session:
            sid = (CHAT_ID.search(ref) or AGENT_ID.search(ref) or re.search(rf"({UUID})", ref) or [ref, ref])[1]
            if path.suffix != ".md" or sid not in everything:
                raise typer.BadParameter(f"{ref}: " + ("give one prompts file with --session" if path.suffix != ".md" else "no log or saved chat found"))
            new.setdefault(path, []).append(load(everything[sid]))
        if not session:
            here = tilde(str(repo))
            for s in known.values():
                started = when(s.start)
                if s.id in seen or not s.interactive or not started or started < after or not (s.cwd + "/").startswith(here + "/"):
                    continue
                if sum(len(p.text) for p in load(s).prompts) < THROWAWAY_UNDER:
                    continue
                target = route(s, files or [repo / "prompts.md"])
                if only and target != only:
                    continue
                if target:
                    new.setdefault(target, []).append(s)
                else:
                    print(f"🟡 {title(s)}: can't tell which prompts file. Add with: updateprompts.py FILE --session {s.id}", file=sys.stderr)
            # I often paste one prompt into several agents and keep one. Keep the longest; the rest aren't sections.
            for file, found in new.items() if not session else ():
                kept = []
                for s in sorted(found, key=lambda s: (len(s.prompts), s.start), reverse=True):
                    first = normal(s.prompts[0].text)
                    if any(similarity(first, w) > 0.95 for w in [*written, *(normal(k.prompts[0].text) for k in kept)]):
                        print(f"🟡 {title(s)}: starts like another section. Skipped {s.footer}", file=sys.stderr)
                    else:
                        kept.append(s)
                new[file] = kept
            new = {file: found for file, found in new.items() if found}
        for file in [only] if only else dict.fromkeys([*files, *new]):
            before = texts.get(file, "")
            if frozen(split_sections(before)[0]):
                continue
            after_text, notes = continue_sections(before, everything, file, after, backfill)
            if file in new:
                after_text = insert(after_text, new[file], file)
                notes += [f"🟢 {title(s)}: new, {len(s.prompts)} prompts" for s in new[file]]
            for note in notes:
                print(f"{tilde(str(file))}\t{note}", file=sys.stderr if dry_run else sys.stdout)
            if after_text == before:
                continue
            if dry_run:
                print("".join(unified_diff(before.splitlines(True), after_text.splitlines(True), str(file), str(file))))
            else:
                file.parent.mkdir(parents=True, exist_ok=True)
                windows = file.exists() and b"\r\n" in file.read_bytes()
                file.write_text(after_text, encoding="utf8", newline="\r\n" if windows else "\n")


@app.command()
def compare(paths: list[Path] = typer.Argument(..., help="Repos or prompts files.")) -> None:
    """Compare hand-written sections with what this script would write. JSONL, one row per section."""
    everything = sessions() | {i: Session(i, "chat", p) for i, p in chat_files().items()}
    for path in paths:
        for file in [path] if path.suffix == ".md" else prompts_files(path.expanduser().resolve()):
            for section in split_sections(file.read_text(encoding="utf8", errors="replace"))[1]:
                found = [load(everything[i]) for i in section.ids if i in everything]
                row = {"file": tilde(str(file)), "heading": section.text.split("\n")[0], "ids": section.ids, "tools": [s.tool for s in found]}
                logged = [p for s in found for p in s.prompts]
                mine = section.prompts
                row["rows"] = [
                    {"mine": None if i is None else mine[i], "log": None if j is None else logged[j].text, "ts": None if j is None else logged[j].ts, "similarity": round(sim, 3)}
                    for i, j, sim in align(mine, [p.text for p in logged])
                ] if logged else []
                if found:
                    row |= {"mine": section.text, "script": "".join(render(s, file) for s in found if s.prompts), "title": found[0].title, "start": found[0].start}
                print(json.dumps(row, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    # `updateprompts.py PATH` is what I type; let it mean `update PATH`
    if len(sys.argv) < 2 or sys.argv[1] not in {"update", "compare", "--help"}:
        sys.argv.insert(1, "update")
    sys.stdout.reconfigure(encoding="utf8")
    sys.stderr.reconfigure(encoding="utf8")
    app()
