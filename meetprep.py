#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["typer>=0.12", "ruamel.yaml"]
# ///
"""Build a small, cited context pack for a recurring 1:1 so the model spends tokens on judgement, not search. Read-only.

`pack` prints Markdown (~7-10k tokens): the shared prep procedure and this person's playbook (if any), next meeting,
their recent profile, last meetings (their questions, what I missed, my notes to self), open loops, messages since we last met,
their upcoming meetings, my recent work, demos they have / haven't seen.
`live` prints the tail of the latest Meet captions with them, for "what should I say now?".

\b
Per-person settings and playbooks are private Markdown files in $MEETPREP_NOTES (default ~/code/notes/meeting-prep/):
  README.md   shared procedure, printed first
  <who>.md    YAML frontmatter overrides how to find them, then a playbook printed into the pack. All keys optional:
              file: regex for transcript filenames    name: regex for mentions in text
              sender: regex for their messages        email: substring of their address    about: About-file glob
Without <who>.md, every rule defaults to the whole word <who>.

\b
Examples (NAME = the person, e.g. a first name; one word):
  uv run meetprep.py pack --who NAME                # before the next meeting with NAME
  uv run meetprep.py pack --who NAME --asof 2026-12-14T21:00   # as it looked then (backtest; demos.md and the
                                                    # About file are today's versions, filtered by date)
  uv run meetprep.py live --who NAME                # last 40 caption turns of the latest call with NAME
  uv run meetprep.py live --who NAME --turns 80 --file ~/Documents/data/anand-chrome-tools/meetcaptions/gmeet-x.md
  uv run meetprep.py pack --help                    # all options

\b
Prompt for ChatGPT, with the person's name in place of NAME:
  On $localmcp2 run `uv run ~/code/scripts/meetprep.py pack --who NAME` and follow the instructions at its top.
"""

import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import typer
from ruamel.yaml import YAML, YAMLError

SAFE_YAML = YAML(typ="safe")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import weekly as w  # reuse ledger(): normalised mail/chat/WhatsApp/transcripts/AI turns across accounts, with refs

app = typer.Typer(help=__doc__, add_completion=False, no_args_is_help=True, rich_markup_mode=None)
NOTES, TZ = w.NOTES, w.TZ
CAPTIONS = w.DATA / "anand-chrome-tools/meetcaptions"
# Names live in private notes, not in this public script
PEOPLE = Path(os.environ.get("MEETPREP_NOTES", "~/code/notes/meeting-prep")).expanduser()
# Calendar notices and bulk updates mention them but say nothing; drop them
NOISE = re.compile(r"^Subject: (Invitation|Updated invitation|Accepted|Declined|Tentative|Canceled|Cancelled)[: ]|^Subject: .*(Updates|Summary View) \(", re.I)
SHORT = {"~/Dropbox/notes/transcripts/": "T/", "~/Documents/data/": "D/", "~/Documents/chatgpt/": "G/", "~/Documents/claude/": "C/"}
LEGEND = "Paths: " + ", ".join(f"{v} = {k}" for k, v in SHORT.items()) + ". Deep-read a path only if it changes the advice."


def short(s: str) -> str:
    for k, v in SHORT.items():
        s = s.replace(k, v)
    return s


def clip(s, n: int) -> str:
    s = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(s or ""))).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def split(p: Path) -> tuple[dict, str]:
    """(frontmatter, body) of a Markdown file; ({}, "") if missing."""
    text = p.read_text(errors="ignore") if p.exists() else ""
    m = re.match(r"---\n(.*?)\n---\n?(.*)", text, re.S)
    return (SAFE_YAML.load(m[1]) or {}, m[2].strip()) if m else ({}, text.strip())


def person(who: str) -> dict:
    """Matching rules for `who`: whole-word defaults, overridden by $MEETPREP_NOTES/<who>.md frontmatter."""
    if not re.fullmatch(r"[\w.-]+", who):
        raise typer.BadParameter(f"--who {who!r}: use one word, e.g. a first name")
    word = rf"\b{re.escape(who)}\b"
    meta, body = split(PEOPLE / f"{who.lower()}.md")
    cfg = dict(file=word, name=word, sender=word, email=who.lower(), about=f"{who}*")
    return cfg | {k: str(v) for k, v in meta.items() if k in cfg} | dict(playbook=body)


def front(p: Path) -> dict:
    """Transcript frontmatter from summarize.py (summary, questions, noticed, what-i-missed, actions, shown, notes-to-self...)."""
    lines = p.read_text(errors="ignore").splitlines()
    if not (lines and lines[0] == "---" and "---" in lines[1:]):
        return {}
    try:
        return SAFE_YAML.load("\n".join(lines[1 : lines.index("---", 1)])) or {}
    except YAMLError:
        return {}


def items(m: dict, key: str, who_re: re.Pattern | None = None, field: str = "", by: str = "") -> list[str]:
    """Frontmatter list items as strings; dict items filtered to `who_re` on `by` and reduced to `field`."""
    out = []
    for x in m.get(key) or []:
        if isinstance(x, dict):
            if who_re and not who_re.search(str(x.get(by, ""))):
                continue
            x = x.get(field) or json.dumps(x, ensure_ascii=False)
        out.append(str(x))
    return out


def profile(cfg: dict, asof: datetime, full: int) -> list[str]:
    """Newest `full` dated sections of the About file verbatim; older ones as headings (the arc, cheaply)."""
    paths = sorted((NOTES / "about").glob(cfg["about"] + ".md"))
    if not paths:
        return [f"(no About file matching {cfg['about']}.md)"]
    secs = re.split(r"(?m)^(?=## )", paths[0].read_text(errors="ignore"))
    dated = [(m[0], s) for s in secs if (m := re.search(r"20\d\d-\d\d-\d\d", s.split("\n", 1)[0]))]
    dated = sorted((d for d in dated if d[0] < asof.date().isoformat()), reverse=True)
    out = [short(s.replace("**", "").strip()) for _, s in dated[:full]]
    older = [s.split("\n", 1)[0].replace("## ", "").replace("**", "").strip() for _, s in dated[full:]]
    return out + (["Older themes: " + " | ".join(older)] if older else [])


def calendar(start: datetime, end: datetime, email: str) -> list[dict]:
    """Events with `email` in [start, end). The archive holds only past events, so the future comes live from gws."""
    rows, real_now = [], datetime.now(TZ)
    for acct in w.ACCOUNTS:
        for m in sorted(w.months(start, end)):
            p = w.DATA / acct / f"calendar-{m}.jsonl"
            rows += [r for _, r in (w.jsonl(p) if p.exists() else []) if r.get("time") and start <= w.when(r["time"]) < min(end, real_now)]
    if end > real_now:
        import backupgoogle  # sibling script: same gws calls and row shape as the archive

        for acct in w.ACCOUNTS[:2]:  # shortcut: work + personal calendars; the IITM one rarely has 1:1s
            cfg = "" if acct == w.ACCOUNTS[0] else str(w.H / f".config/gws-{acct}")
            try:
                rows += backupgoogle.collect_calendar(max(start, real_now), end, acct, config_dir=cfg)
            except Exception as e:  # a lapsed gws login shouldn't block the rest of the pack
                typer.echo(f"🟡 Live calendar for {acct} failed: {str(e)[:200]}", err=True)
    rows = [r for r in rows if email in json.dumps(r).lower() and r.get("status") != "cancelled"]
    return sorted({r["time"] + r.get("title", ""): r for r in rows}.values(), key=lambda r: r["time"])


def demos(name: re.Pattern, start: str, asof: str) -> tuple[list[str], list[str]]:
    """Split demos.md entries into seen-with-them (title, last date) and recent-not-with-them (title, url, point)."""
    seen, fresh = [], []
    for block in re.split(r"(?m)^(?=- \[)", (NOTES / "demos.md").read_text(errors="ignore"))[1:]:
        title = re.match(r"- \[([^\]]+)\]\(([^)]*)\)", block)
        if not title:
            continue
        dated = ((re.match(r"\s+- (20\d\d-\d\d-\d\d)", line), line) for line in block.splitlines())
        hist = [(d[1], line) for d, line in dated if d and d[1] < asof]
        point, audience = re.search(r"\*\*Point:\*\* (.+)", block), re.search(r"\*\*For:\*\* (.+)", block)
        with_them = [d for d, line in hist if name.search(line)]
        if with_them:
            seen.append(f"{title[1]} ({max(with_them)})")
        elif any(d >= start for d, _ in hist):
            fresh.append(f"[{title[1]}]({title[2]}): {clip(point[1] if point else '', 160)} For: {clip(audience[1] if audience else '?', 80)}")
    return seen, fresh


def preps(name: re.Pattern, today: str, n: int) -> list[str]:
    """Latest AI-chat preps about them: title, date, and the first line of the first answer (its headline advice)."""
    out = []
    for p in [*(w.H / "Documents/chatgpt").glob("*.md"), *(w.H / "Documents/claude").glob("*.md")]:
        if not (name.search(p.stem) and re.search(r"prep", p.stem, re.I)):
            continue
        text = p.read_text(errors="ignore")
        d = re.search(r"(20\d\d)[- ](\d\d)[- ](\d\d)", p.stem) or re.search(r"^date: \"?(20\d\d)-(\d\d)-(\d\d)", text, re.M)
        day = "-".join(d.groups()) if d else ""
        if not day or day >= today:
            continue
        answer = re.split(r"(?m)^#{1,3} (?:ChatGPT|Assistant)\s*$", text, maxsplit=1)
        lines = [l for l in (answer[1] if len(answer) > 1 else "").splitlines() if l.strip() and not l.lstrip().startswith(("_20", "#", "|", "<"))]
        lines = [l for l in lines if l.startswith("**")][:1] or lines  # the bold opener is usually the headline advice
        out.append((day, f"- {day} {short(w.tilde(p))}: {clip(lines[0] if lines else '', 260)}"))
    return [line for _, line in sorted(out)[-n:]]


@app.command()
def pack(
    who: str = typer.Option(..., help="Person as one word: reads $MEETPREP_NOTES/NAME.md if present"),
    asof: str = typer.Option("", help="Pretend it is this SGT time, e.g. 2026-12-14T21:00 (backtest). Default: now"),
    meetings: int = typer.Option(3, help="Past meetings with them to summarise"),
    profile_sections: int = typer.Option(4, help="Newest About-file sections to include in full"),
    loop_days: int = typer.Option(60, help="Look back this many days for open actions"),
    work_lines: int = typer.Option(35, help="Max one-line summaries of my other meetings since we last met"),
) -> None:
    """Print the prep pack as Markdown. Sizes go to stderr."""
    cfg = person(who)
    name, sender = re.compile(cfg["name"], re.IGNORECASE), re.compile(cfg["sender"], re.IGNORECASE)
    now = w.when(asof) if asof else datetime.now(TZ)
    today = now.date().isoformat()
    # shortcut: "with them" = `file` regex matches the transcript filename; misses group calls named after the client (caught below via ledger)
    files = re.compile(cfg["file"], re.IGNORECASE)
    mine = sorted(p for p in (NOTES / "transcripts").glob("20*.md") if files.search(p.stem) and p.name[:10] < today)
    if not mine:
        raise typer.BadParameter(f"No transcript before {today} matches {cfg['file']!r}. Set `file:` in {PEOPLE / (who.lower() + '.md')}.")
    last = mine[-1].name[:10]
    start = datetime.fromisoformat(last).replace(tzinfo=TZ)
    print(f"# Prep pack: {who}, as of {now:%a %d %b %Y %H:%M} SGT\n\n{LEGEND}\n")
    for body in (split(PEOPLE / "README.md")[1], cfg["playbook"]):  # shared procedure, then this person's playbook
        if body:
            print(re.sub(r"(?m)^#", "##", body) + "\n")  # demote so the pack keeps one H1
    if not cfg["playbook"]:
        typer.echo(f"No playbook at {PEOPLE / (who.lower() + '.md')}; using whole-word defaults.", err=True)

    typer.echo(f"Reading calendar for {who}…", err=True)
    upcoming = calendar(now - timedelta(hours=2), now + timedelta(days=14), cfg["email"])
    print("## Next meeting and their upcoming meetings (14 days)")
    if not upcoming:
        print("- None on my calendars. Ask what they want to cover; check for a reschedule message.")
    for r in upcoming[:12]:
        n = len(re.findall(r"@", str(r.get("attendees", ""))))
        if n > 15:  # all-hands and sales calls say little about this person
            continue
        print(f"- {w.when(r['time']):%a %d %b %H:%M}: {r.get('title')} ({n} invited, organiser {r.get('organizer')}). {clip(r.get('body'), 220)}")
    print(f"\nLast recorded meeting: {last}. Meetings recorded with them: {len(mine)} (since {mine[0].name[:10]}).\n")

    print("## Who they are now (newest About-file notes; each bullet cites its source)\n")
    print("\n\n".join(profile(cfg, now, profile_sections)) + "\n")

    print(f"## Last {meetings} meetings with them (summariser output: their questions, what I missed, what I told myself)")
    loops = []
    for p in mine[-meetings:][::-1]:
        m = front(p)
        print(f"\n### {p.stem} (T/{p.name})")
        for label, vals in (
            ("Summary", items(m, "summary")[:3]),
            ("They asked", items(m, "questions", name, "question", "asker")[:7]),
            ("They noticed", items(m, "noticed", name, "what", "person")[:3]),
            ("I missed", items(m, "what-i-missed")[:2]),
            ("Shown", items(m, "shown", None, "artifact")[:4]),
            ("I told myself", [f"{n['kind']}: {n['note']}" for n in m.get("notes-to-self") or []][:8]),
        ):
            if vals:
                print(f"- {label}: " + " | ".join(clip(v, 300) for v in vals))
    for p in mine:
        if p.name[:10] >= (now - timedelta(days=loop_days)).date().isoformat():
            loops += [(p.name[:10], a) for a in items(front(p), "actions") if not re.match(r"\s*\[x\]", a, re.I)]
    todo = [clip(t, 220) for t in (NOTES / "@todo.md").read_text(errors="ignore").splitlines() if name.search(t) and not re.search(r"\[x\]|#SKIP", t)]
    print(f"\n## Open loops (transcript actions, last {loop_days} days, not ticked; status unknown, check before claiming)")
    for d, a in dict.fromkeys(loops):
        print(f"- {d}: {clip(a, 220)}")
    for t in todo[:10]:
        print(f"- @todo: {t.lstrip('- ')}")

    print("\n## My last preps for them (headline advice; compare with what happened above)")
    print("\n".join(preps(name, today, 3)))

    typer.echo(f"Collecting mail, chat, WhatsApp, transcripts and AI chats since {last}…", err=True)
    rows = list(w.ledger(start, now, w.Counter()))
    spaces = {r["ctx"] for r in rows if r["src"] == "chat" and sender.search(str(r.get("who")))}
    # Topics of the last two meetings (their `keywords`), minus words common to most meetings, find related news
    # in meetings without them, e.g. how a client call they care about went
    metas = [json.loads(r["text"]) for r in rows if r["src"] == "meta"]
    common = lambda k: sum(k.lower() in json.dumps(m).lower() for m in metas) > max(3, len(metas) // 4)
    # Names, not phrases: "UPMC Community Health dataset" -> UPMC; keep one-word proper nouns like client names whole
    kws = [str(k) for p in mine[-2:] for k in front(p).get("keywords") or [] if not re.search(r"\d", str(k))]
    keys = {t for k in kws for t in re.findall(r"\b[A-Z][\w-]*[A-Z][\w-]*\b", k)} | {k for k in kws if re.fullmatch(r"[A-Z][\w-]+", k)}
    topics = sorted(k for k in keys if len(k) > 2 and not common(k))
    topic = re.compile("|".join(rf"\b{re.escape(k)}\b" for k in topics), re.IGNORECASE) if topics else name
    msgs, mentions, work, chats = [], [], [], {}
    for r in rows:
        src, text, who_ = r["src"], str(r.get("text", "")), str(r.get("who") or "")
        if src == "mail" and not r.get("auto") and not NOISE.search(text) and (sender.search(who_) or cfg["email"] in who_.lower() or cfg["email"] in text.lower().split("\n", 2)[1]):
            msgs.append(r)
        elif src == "chat" and (sender.search(who_) or (r["ctx"] in spaces and str(r["ctx"]).startswith("spaces/"))):  # his posts + my replies in unnamed DMs
            msgs.append(r)
        elif src == "whatsapp" and (sender.search(str(r.get("ctx"))) or sender.search(who_)):
            msgs.append(r)
        elif src == "meta" and not files.search(r["ctx"]):
            m = json.loads(text)
            (mentions if name.search(text) or topic.search(text) else work).append((r, m))
        elif src in ("chatgpt", "claude") and not r.get("pasted"):
            chats[r["ctx"]] = max(chats.get(r["ctx"], ""), r["time"][:10])
    print(f"\n## Messages with them since {last} (newest last)")
    for r in sorted(msgs, key=lambda r: r["time"])[-25:]:
        print(f"- {r['time'][:16]} {r['src']} {'me' if r.get('me') else clip(r.get('who'), 30)}: {clip(r['text'], 500)} ({short(r['ref'])})")
    print(f"\n## Other meetings since then about them or last meetings' topics ({', '.join(topics) or 'none'})")
    for r, m in mentions[:15]:
        hits = [s for s in items(m, "summary") + items(m, "ideas") + items(m, "notes-to-self", None, "note") if name.search(s) or topic.search(s)] or items(m, "summary")[:1]
        print(f"- {r['ctx']}: {' | '.join(clip(s, 260) for s in hits[:3])}")
    print("\n## My other meetings since then (first summary line; candidates for 'what's new')")
    for r, m in work[-work_lines:]:
        print(f"- {r['ctx']}: {clip((items(m, 'summary') or ['?'])[0], 200)}")
    print("\n## My AI chats since then (titles; open one only if relevant)")
    print("; ".join(f"{t} ({d})" for t, d in sorted(sorted(chats.items(), key=lambda kv: kv[1], reverse=True), key=lambda kv: not name.search(kv[0]))[:45]))

    seen, fresh = demos(name, (start - timedelta(days=21)).date().isoformat(), today)
    print("\n## Demos they have seen or discussed (don't re-show as new)\n" + "; ".join(seen[-30:]))
    print("\n## Demos used elsewhere recently, not with them (from ~/Dropbox/notes/demos.md)")
    for d in fresh[:12]:
        print(f"- {d}")
    print("\n## Source freshness (an old date means a gap, not a quiet week)\n" + ", ".join(f"{k} {v[:16]}" for k, v in w.freshness().items()))
    typer.echo(f"Done: {len(rows)} ledger rows read; {len(msgs)} messages, {len(mentions)} mentions, {len(work)} other meetings.", err=True)


@app.command()
def live(
    who: str = typer.Option(..., help="Pick the newest captions file whose header names this person"),
    turns: int = typer.Option(40, help="Caption turns to print from the end"),
    file: Path = typer.Option(None, help="Captions file to read instead of searching"),
) -> None:
    """Print the header and last turns of the live Meet captions (they contain phonetic errors)."""
    name = re.compile(person(who)["name"], re.IGNORECASE)
    files = sorted(CAPTIONS.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    if file is None:
        file = next((p for p in files[:30] if name.search("\n".join(p.read_text(errors="ignore").splitlines()[:8]))), None)
        if file is None:
            raise typer.BadParameter(f"No recent captions in {CAPTIONS} name '{who}'. Pass --file.")
    text = file.read_text(errors="ignore")
    head, _, body = text.partition("\n---\n")
    parts = re.split(r"(?m)^(?=## )", body)
    print(f"{short(w.tilde(file))}\n{head.strip()}\n\n(last {min(turns, len(parts))} of {len(parts)} turns; captions mishear names and terms)\n")
    print("".join(parts[-turns:]).strip())


if __name__ == "__main__":
    app()
