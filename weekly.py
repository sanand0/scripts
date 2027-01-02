#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["typer>=0.12", "ruamel.yaml"]
# ///
"""Collect one Sun–Sat week (SGT) of evidence ONCE for the weekly prompts. Read-only except the output folder.

Writes ~/Documents/data/weekly/YYYY-MM-DD/ (the week's Sunday):
  ledger.jsonl     one row per transcript turn, mail, chat, WhatsApp message, event or AI-chat user turn
  artifacts.jsonl  commits, new TIL / deeds lines, Swipe events, agent sessions
  manifest.json    window, counts, sizes, freshness
Every row keeps an exact `ref` (~/path:line or :start-end) that the prompts cite.
Examples:
  uv run weekly.py collect                       # last completed week
  uv run weekly.py collect --week 2026-12-06
  uv run weekly.py bench --weeks 8               # recall of accepted entries' sources
  uv run weekly.py view qa --src mail,chat,whatsapp   # question -> my reply pairs
  uv run weekly.py view meta --field questions    # transcript frontmatter items, one per line
  uv run weekly.py shipped                       # commits grouped by repo, talks, TIL, deeds
  jaq -c 'select(.me)' ~/Documents/data/weekly/2026-12-06/ledger.jsonl | moor
"""

import json
import re
import subprocess
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import typer
from ruamel.yaml import YAML, YAMLError

SAFE_YAML = YAML(typ="safe")

app = typer.Typer(help=__doc__, add_completion=False)
H = Path.home()
TZ = ZoneInfo("Asia/Singapore")
DATA, NOTES = H / "Documents/data", H / "Dropbox/notes"
OUT = DATA / "weekly"
ACCOUNTS = ["s.anand@straive.com", "root.node@gmail.com", "anand@study.iitm.ac.in"]
ME_MAIL = re.compile(r"s\.anand@straive|root\.node@gmail|anand@study\.iitm|s\.anand@gramener|sanand@s-anand", re.IGNORECASE)
ME_NAME = re.compile(r"^(anand|s\.? ?anand)( subramanian| s)?$|^you$", re.IGNORECASE)
ME_WA, ME_JID = {"Anand S", "S Anand"}, {"6590914609", "919741552552"}
ME_CHAT = "users/105685292426632572114"
BOT_SPACES = {"Daily Gen AI News Update to Chat"}  # my bot, not my words
AUTO = re.compile(r"no-?reply|notifications?@|newsletter|digest|mailer|updates@|alerts?@|info@|news@|hello@|team@|support@|calendar-notification", re.IGNORECASE)
QUOTED = re.compile(r"\n\s*(On .{0,300}?wrote:|-{3,} ?Original Message|From: .{0,200}\n\s*Sent: ).*", re.DOTALL)


def tilde(p: Path) -> str:
    return "~/" + str(p.relative_to(H))


def when(s: str) -> datetime:
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d.astimezone(TZ) if d.tzinfo else d.replace(tzinfo=TZ)


def week_of(d: date) -> date:
    return d - timedelta(days=(d.weekday() + 1) % 7)


def last_week() -> date:
    return week_of(datetime.now(TZ).date()) - timedelta(days=7)


def jsonl(p: Path):
    with p.open() as f:
        for i, line in enumerate(f, 1):
            if line.strip():
                yield i, json.loads(line)


def months(start: datetime, end: datetime) -> set[str]:
    return {start.strftime("%Y-%m"), (end - timedelta(seconds=1)).strftime("%Y-%m")}


def transcript(p: Path, day: str):
    """Frontmatter as one meta row; then one row per speaker turn with its line span."""
    lines = p.read_text(errors="ignore").splitlines()
    body = 0
    if lines and lines[0] == "---" and "---" in lines[1:]:
        body = lines.index("---", 1) + 1
        try:
            meta = SAFE_YAML.load("\n".join(lines[1 : body - 1])) or {}
        except YAMLError as error:
            detail = getattr(error, "problem", None) or str(error)
            print(f"🟡 Skipped malformed frontmatter in {p}: {detail}", file=sys.stderr)
            meta = {}
        if not isinstance(meta, dict):
            meta = {}
        keep = {k: meta[k] for k in ("summary", "actions", "people", "what-i-missed", "questions", "claims", "shown", "noticed", "notes-to-self") if meta.get(k)}
        if keep:
            yield dict(ref=f"{tilde(p)}:1-{body}", src="meta", time=day, who="summarizer", me=False, ctx=p.stem, text=json.dumps(keep, ensure_ascii=False, default=str))
    starts = [(i, m[1]) for i in range(body, len(lines)) if (m := re.match(r"^\*\*(.+?)\*\*:", lines[i]))]
    if not starts:  # some transcripts use plain "Anand Subramanian: ..." lines
        starts = [(i, m[1]) for i in range(body, len(lines)) if (m := re.match(r"^([A-Z][\w.'’-]*(?: [A-Z][\w.'’-]*){0,3}): \S", lines[i]))]
    if not starts or starts[0][0] > body:
        starts.insert(0, (body, "?"))
    for (i, who), (j, _) in zip(starts, starts[1:] + [(len(lines), "")]):
        text = "\n".join(lines[i:j]).strip()
        if text:
            name = re.sub(r"\s*[\[(].*$", "", who).strip()  # "Anand S [63:55]" -> "Anand S"
            yield dict(ref=f"{tilde(p)}:{i + 1}-{j}", src="transcript", time=day, who=name, me=bool(ME_NAME.match(name)), ctx=p.stem, text=text)


def ledger(start: datetime, end: datetime, stats: Counter):
    d0, d1 = start.date().isoformat(), (end - timedelta(days=1)).date().isoformat()
    inside = lambda t: start <= when(t) < end
    for p in sorted((NOTES / "transcripts").glob("20*.md")):
        if d0 <= p.name[:10] <= d1:
            yield from transcript(p, p.name[:10])
    for p in sorted((H / "code/talks").glob("20*/transcript*.md")):
        if d0 <= p.parent.name[:10] <= d1:
            yield from ({**r, "src": "talk" if r["src"] == "transcript" else r["src"]} for r in transcript(p, p.parent.name[:10]))
    seen = Counter()
    for acct in ACCOUNTS:
        for m in sorted(months(start, end)):
            for kind in ("mail", "chat", "calendar"):
                p = DATA / acct / f"{kind}-{m}.jsonl"
                if not p.exists():
                    continue
                for i, r in jsonl(p):
                    if not r.get("time") or not inside(r["time"]):
                        continue
                    if kind == "chat" and r.get("space_name") in BOT_SPACES:
                        stats["skipped bot chat"] += 1
                        continue
                    if kind == "mail":
                        who = r.get("from") or ""
                        bulk = (who, re.sub(r"\d+", "#", r.get("subject") or ""))
                        seen[bulk] += 1
                        if seen[bulk] > 3:  # mass mails, e.g. TDS game notifications sent as me
                            stats["skipped repeated mail"] += 1
                            continue
                        body = QUOTED.sub("", r.get("body") or r.get("snippet") or "")
                        text, ctx = f"Subject: {r.get('subject')}\nTo: {r.get('to')}\n{body.strip()}", r.get("thread_id")
                        me = bool(ME_MAIL.search(who)) and bool(re.match(r'"?(s\.? ?)?anand', who, re.IGNORECASE))
                        auto = bool(AUTO.search(who))
                    elif kind == "chat":
                        text, who, ctx = r.get("body") or r.get("text") or "", r.get("sender_name"), r.get("space_name") or r.get("space_id")
                        me = r.get("sender_id") == ME_CHAT
                    else:
                        people = [a.get("email", a) if isinstance(a, dict) else a for a in r.get("attendees") or []]
                        text, who, ctx = f"{r.get('title')} | {r.get('status')} | {len(people)} attendees: {', '.join(map(str, people[:8]))}", r.get("organizer"), "calendar"
                        me = bool(ME_MAIL.search(json.dumps(r.get("organizer"))))
                    yield dict(ref=f"{tilde(p)}:{i}", id=r.get("id"), src=kind, time=r["time"], who=who, me=me, ctx=ctx, text=text, **({"auto": True} if kind == "mail" and auto else {}))
    days = tuple(f'"time":"{(start + timedelta(days=k)).astimezone(ZoneInfo("UTC")):%Y-%m-%d}' for k in range(-1, 8))
    for p in sorted((DATA / "whatsapp").glob("*.jsonl")):
        if p.stat().st_mtime < start.timestamp():
            continue
        with p.open() as f:  # skip json.loads on the 99% of lines outside the week
            hits = [(i, json.loads(line)) for i, line in enumerate(f, 1) if any(d in line for d in days)]
        for i, r in hits:
            if not inside(r["time"]):
                continue
            w = r.get("wacli") or {}
            text = r.get("text") or w.get("Text") or w.get("MediaCaption") or ""
            if text.strip():
                # FromMe and isOutgoing each miss some of my messages; my author name and phone JIDs catch the rest
                me = bool(w.get("FromMe")) or (r.get("author") or "") in ME_WA or (w.get("SenderJID") or "").split("@")[0] in ME_JID or (not r.get("author") and r.get("isOutgoing"))
                yield dict(ref=f"{tilde(p)}:{i}", id=r.get("messageId"), src="whatsapp", time=r["time"], who=r.get("author") or ("Anand" if me else None), me=bool(me), ctx=r.get("conversationTitle"), text=text)
    yield from ai_turns(start, end)


def ai_turns(start: datetime, end: datetime):
    """User turns from ChatGPT/Claude exports. Pasted prompts are flagged, not dropped."""
    for folder in ("chatgpt", "claude"):
        for p in sorted((H / "Documents" / folder).glob("*.md")):
            mtime = datetime.fromtimestamp(p.stat().st_mtime, TZ)
            if mtime < start:
                continue
            lines = p.read_text(errors="ignore").splitlines()
            heads = [(i, m[1].lower()) for i, l in enumerate(lines) if (m := re.match(r"^#{1,3} (User|Human|ChatGPT|Assistant|System)\s*$", l))]
            for (i, role), (j, _) in zip(heads, heads[1:] + [(len(lines), "")]):
                if role not in ("user", "human"):
                    continue
                block = lines[i + 1 : j]
                ts = next((m[1] for l in block[:3] if (m := re.match(r"^_(20\d\d-[\d\-T:.]+Z?)_$", l.strip()))), None)
                t = when(ts) if ts else mtime
                if not start <= t < end:
                    continue
                text = "\n".join(l for l in block if not re.match(r"^_20\d\d-", l.strip())).strip()
                pasted = len(text) > 2500 and ("```" in text or text.count("\n- ") > 15)
                yield dict(ref=f"{tilde(p)}:{i + 1}-{j}", src=folder, time=t.isoformat(), who="Anand", me=True, ctx=p.stem, text=text, **({"pasted": True} if pasted else {}))


def artifacts(start: datetime, end: datetime, agents: list | None = None):
    since, until = start.isoformat(), end.isoformat()
    for repo in sorted(H.glob("code/*/.git")):
        out = subprocess.run(["git", "-C", str(repo.parent), "log", "--all", f"--since={since}", f"--until={until}", "--format=%h%x09%aI%x09%s", "--name-only"], capture_output=True, text=True).stdout
        for block in re.split(r"\n(?=[0-9a-f]{7,}\t)", out.strip()):
            if block:
                head, _, names = block.partition("\n")
                h, t, subject = head.split("\t", 2)
                files = [f"{tilde(repo.parent)}/{n}" for n in names.split() if n]
                yield dict(ref=f"{tilde(repo.parent)}@{h}", src="git", time=t, files=files[:50], text=f"{subject} ({len(files)} files: {', '.join(f.rsplit('/', 1)[-1] for f in files[:8])})")
    for folder in sorted(H.glob("code/talks/20*")):  # demo notes, links, activities: what was planned or shown
        if start.date().isoformat() <= folder.name[:10] < end.date().isoformat():
            for p in sorted(folder.glob("*.md")):
                if not p.name.startswith(("transcript", "prompts")):
                    text = p.read_text(errors="ignore")
                    yield dict(ref=f"{tilde(p)}:1-{text.count(chr(10)) + 1}", src="talk-notes", time=folder.name[:10], text=text[:20000])
    for p, pat, fmt in ((H / "code/til/til.md", r"^- (\d\d \w{3} 20\d\d)\.", "%d %b %Y"), (NOTES / "daily-deeds.md", r"^- (20\d\d-\d\d-\d\d)", "%Y-%m-%d")):
        lines = p.read_text().splitlines()
        for i, line in enumerate(lines):
            if (m := re.match(pat, line)) and start.date() <= datetime.strptime(m[1], fmt).date() < end.date():
                j = i + 1
                while j < len(lines) and lines[j].startswith((" ", "\t")):
                    j += 1
                yield dict(ref=f"{tilde(p)}:{i + 1}-{j}", src=p.stem, time=m[1], text="\n".join(lines[i:j]))
    for p in sorted((H / "Dropbox/Apps/swipe").glob("decisions-*.jsonl")):
        for i, e in jsonl(p):
            if start <= when(e.get("accepted") or e["time"]) < end:
                s = e.get("snapshot") or {}
                text = " | ".join(str(x) for x in (e.get("question") or s.get("question"), e["op"], e.get("answer") or e.get("option"), e.get("comment")) if x)
                yield dict(ref=f"{tilde(p)}:{i}", src="swipe", time=e["time"], card=e.get("card"), text=text)
    if agents is not None:
        yield from agents
        return
    for agent in ("codex", "claude"):
        out = subprocess.run(["uv", "run", str(H / "code/scripts/agentlog.py"), agent, "ls", "--since", since, "--until", until, "--limit", "500", "--width", "300"], capture_output=True, text=True).stdout
        for m in re.finditer(r"^# (\S+) \[\w+\] (\S+)\n\s+(.*)\n\s+(.*)$", out, re.MULTILINE):
            yield dict(ref=f"{agent}:{m[1]}", src=f"{agent}-session", time=m[2], ctx=m[3], text=m[4])


def freshness() -> dict:
    """Latest file time per source, so a stale export never looks like a quiet week."""
    sources = {"transcripts": NOTES / "transcripts", "whatsapp": DATA / "whatsapp", "chatgpt": H / "Documents/chatgpt", "claude": H / "Documents/claude"}
    sources |= {f"{a.split('@')[0]}": DATA / a for a in ACCOUNTS}
    return {k: datetime.fromtimestamp(max((f.stat().st_mtime for f in p.iterdir() if f.is_file()), default=0), TZ).isoformat(timespec="minutes") for k, p in sources.items() if p.exists()}


def window(week: str) -> tuple[datetime, datetime]:
    d = date.fromisoformat(week) if week else last_week()
    if d.weekday() != 6:
        raise typer.BadParameter(f"{d} is not a Sunday. Try --week {week_of(d)}")
    start = datetime(d.year, d.month, d.day, tzinfo=TZ)
    return start, start + timedelta(days=7)


def fresh(out: Path, start: datetime, end: datetime) -> bool:
    """Reuse a week collected after it ended, unless one of its transcripts changed since (e.g. summarize.py added fields).
    Rebuilding costs ~1-2 minutes; prompts call `view` many times, so rebuilding on every call made them time out."""
    if not (out / "manifest.json").exists():
        return False
    collected = datetime.fromisoformat(json.loads((out / "manifest.json").read_text())["collected"])
    if collected < end:
        return False
    days = {(start + timedelta(days=i)).date().isoformat() for i in range(7)}
    return all(p.stat().st_mtime <= collected.timestamp() for p in (NOTES / "transcripts").glob("20*.md") if p.name[:10] in days)


def build(week: str, refresh: bool = False, refresh_artifacts: bool = True) -> Path:
    start, end = window(week)
    out = OUT / start.date().isoformat()
    if not refresh and fresh(out, start, end):
        return out
    out.mkdir(parents=True, exist_ok=True)
    stats, sizes, me = Counter(), Counter(), Counter()
    typer.echo(f"Collecting {start:%d %b} – {end - timedelta(days=1):%d %b %Y} into {out}", err=True)
    old = out / "artifacts.jsonl"
    # agentlog costs ~1 min a week; reuse its rows while tuning everything else
    agents = [r for r in map(json.loads, old.open()) if r["src"].endswith("-session")] if old.exists() and not refresh_artifacts else None
    for name, rows in (("ledger", ledger(start, end, stats)), ("artifacts", artifacts(start, end, agents))):
        with (out / f"{name}.jsonl.tmp").open("w") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
                stats[r["src"]] += 1
                sizes[r["src"]] += len(r.get("text", ""))
                me[r["src"]] += bool(r.get("me"))
        (out / f"{name}.jsonl.tmp").rename(out / f"{name}.jsonl")
    manifest = dict(week=start.date().isoformat(), since=start.isoformat(), until=end.isoformat(), collected=datetime.now(TZ).isoformat(timespec="seconds"), rows=stats, mine=me, chars=sizes, freshness=freshness())
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str))
    for src, n in stats.most_common():
        typer.echo(f"  {src:<18}{n:>7} rows {me[src]:>6} mine {sizes[src] // 4000:>6}k tokens", err=True)
    stale = [k for k, t in manifest["freshness"].items() if datetime.fromisoformat(t) < end - timedelta(hours=12)]
    typer.echo(f"🟡 Stale before week end: {', '.join(stale)}" if stale else "🟢 All sources fresh", err=True)
    return out


@app.command()
def collect(week: str = typer.Option("", help="Sunday YYYY-MM-DD. Default: last completed week"), refresh: bool = False) -> None:
    """Build the week folder. Re-runs reuse a finished week unless --refresh."""
    print(build(week, refresh))


LOC = re.compile(r"(~/[^\n;<>`*\"(){}|]+?\.(?:md|jsonl))(?::(\d+)(?:[-–](\d+))?)?")


def gold(first: date, last: date):
    """Accepted entries whose source comments point at the exact evidence. Your notes are the answer key."""
    lines = {}

    def rotted(f: str, a: int, d: date) -> bool:
        """Citations rot: Google exports are newest-first and transcripts get rewritten, so old line numbers drift."""
        if f not in lines:
            p = H / f[2:]
            lines[f] = p.read_text(errors="ignore").splitlines() if p.exists() else []
        if a > len(lines[f]):
            return True
        if f.endswith(".jsonl"):
            row = lines[f][a - 1].strip()
            t = row.startswith("{") and json.loads(row).get("time")
            return not t or not -7 <= (when(t).date() - d).days <= 2
        return False

    def dated(prompt, p, line, d):
        if first <= d < last + timedelta(days=7):
            for f, a, b in LOC.findall(line):  # a file without a line number counts as a hit anywhere in that file
                a, b = int(a or 0), int(b or a or 10**9)
                yield dict(prompt=prompt, week=week_of(d), path=f, a=a, b=b, rotted=rotted(f, a, d) if a else not (H / f[2:]).exists(), entry=f"{tilde(p)}: {line.strip()[:120]}")
    for prompt, name in (("questions", "questions-i-am-asked.md"), ("mistakes", "mistakes-i-made.md")):
        p = NOTES / name
        for line in p.read_text().splitlines():
            if m := re.match(r"^- (\d\d \w{3} 20\d\d)\.", line):
                yield from dated(prompt, p, line, datetime.strptime(m[1], "%d %b %Y").date())
    p = NOTES / "demos.md"
    for line in p.read_text().splitlines():
        if m := re.match(r"^\s+- (20\d\d-\d\d-\d\d):", line):
            yield from dated("demos", p, line, date.fromisoformat(m[1]))
    for p in sorted((NOTES / "about").glob("*.md")):
        if p.name.startswith("week-"):
            continue
        d = None
        for line in p.read_text(errors="ignore").splitlines():
            if m := re.match(r"^##+ (20\d\d-\d\d-\d\d)", line):
                d = date.fromisoformat(m[1])
            elif line.startswith("#"):
                d = None
            elif d and line.lstrip().startswith("- "):
                yield from dated("about", p, line, d)


COMMON = set(["about", "after", "again", "agent", "agents", "also", "because", "before", "being", "could", "every", "first", "from", "have", "into", "just", "like", "made", "make", "more", "much", "need", "only", "other", "over", "really", "same", "should", "since", "some", "still", "such", "than", "that", "their", "them", "then", "there", "these", "they", "thing", "think", "this", "those", "through", "very", "want", "week", "were", "what", "when", "which", "while", "will", "with", "would", "your"])


def fuzzy(first: date, last: date):
    """Deeds and #NOTICE lines have no locators. Proxy: do their distinctive words appear in the week's collection?"""
    for line in (NOTES / "daily-deeds.md").read_text().splitlines():
        if (m := re.match(r"^- (20\d\d-\d\d-\d\d) \w{3}\. (.*)", line)) and first <= (d := date.fromisoformat(m[1])) < last + timedelta(days=7):
            terms = {w.lower() for w in re.findall(r"[A-Za-z][\w\-]{3,}", m[2]) if w.lower() not in COMMON and (w[0].isupper() or "-" in w or w.isupper())}
            yield dict(prompt="deeds", week=week_of(d), terms=terms, entry=line[:120])
    for line in (NOTES / "unreasonable-gestures.md").read_text().splitlines():
        if (m := re.match(r"^- (\d\d \w{3} 20\d\d)\. #NOTICE ([^:]+):", line)) and first <= (d := datetime.strptime(m[1], "%d %b %Y").date()) < last + timedelta(days=7):
            yield dict(prompt="gestures", week=week_of(d) - timedelta(days=7) if d.weekday() == 6 else week_of(d), terms={w.lower() for w in m[2].split()[:2]}, entry=line[:120])


def views(rows: list[dict]) -> dict[str, set[int]]:
    """Cheap deterministic cuts of the ledger. `near` = my rows plus the row before and after in the same conversation."""
    by = defaultdict(list)
    for i, r in enumerate(rows):
        by[(r["ref"].rsplit(":", 1)[0], r.get("ctx"))].append(i)
    near, qa = set(), set()
    for idx in by.values():
        for k, i in enumerate(idx):
            if rows[i]["me"]:
                near.update(idx[max(0, k - 1) : k + 2])
                if k and not rows[idx[k - 1]]["me"] and ASKS.search(rows[idx[k - 1]]["text"]):
                    qa.update((idx[k - 1], i))
    me = {i for i, r in enumerate(rows) if r["me"]}
    claims = {i for i in me if CLAIMS.search(rows[i]["text"])}
    return {"all": set(range(len(rows))), "near_me": near, "me": me, "qa": qa, "claims": claims}


ASKS = re.compile(r"\?|\b(how|what|why|when|which|should|could|would|can|do|does|is|are) (we|you|i|it|they|this|there)\b", re.IGNORECASE)
CLAIMS = re.compile(r"\d|\b(best|worst|first|only|never|always|most|least|every|nobody|everyone|cheaper|faster|better|more than|less than|percent|times)\b", re.IGNORECASE)


@app.command()
def bench(weeks: int = 8, misses: int = 5, refresh: bool = False) -> None:
    """Recall of the sources behind your accepted entries, per prompt and per ledger view. JSONL on stdout."""
    last = last_week()
    first = last - timedelta(days=7 * (weeks - 1))
    golds, fuzzies = list(gold(first, last)), list(fuzzy(first, last))
    total = defaultdict(Counter)
    missed = defaultdict(list)
    for w in sorted({g["week"] for g in golds + fuzzies}):
        folder = build(w.isoformat(), refresh, refresh_artifacts=False)
        rows = [json.loads(l) for l in (folder / "ledger.jsonl").open()]
        extra = [json.loads(l) for l in (folder / "artifacts.jsonl").open()]
        v = views(rows)
        for name, s in (("all", v["all"]), ("near_me", v["near_me"])):
            text = "\n".join([rows[i]["text"] + " " + str(rows[i].get("who")) for i in s] + [r["text"] for r in extra]).lower()
            for f in (f for f in fuzzies if f["week"] == w and f["terms"]):
                found = sum(t in text for t in f["terms"]) / len(f["terms"])
                total[f["prompt"]]["gold"] += name == "all"
                total[f["prompt"]][name] += found >= 0.8
                if name == "near_me" and found < 0.8:
                    missed[f["prompt"]].append(dict(week=str(w), why=f"{found:.0%} of terms", path="", a=0, entry=f["entry"]))
        spans = defaultdict(list)
        for i, r in enumerate(rows):
            path, _, span = r["ref"].rpartition(":")
            a, _, b = span.partition("-")
            spans[path].append((int(a), int(b or a), i))
        tokens = {k: sum(len(rows[i]["text"]) for i in s) // 4 for k, s in v.items()}
        touched = {f for r in extra for f in r.get("files", [])} | {r["ref"].rsplit(":", 1)[0] for r in extra}
        for g in (g for g in golds if g["week"] == w):
            if g["rotted"]:
                total[g["prompt"]]["rotted"] += 1
                continue
            slack = 0 if g["path"].endswith(".jsonl") else 5
            hit = {i for a, b, i in spans.get(g["path"], []) if a - slack <= g["b"] and g["a"] <= b + slack}
            t = total[g["prompt"]]
            t["gold"] += 1
            if not g["a"] and g["path"] in touched:  # a whole file changed or noted this week (git, talk notes)
                hit, t["artifact"] = {-1}, t["artifact"] + 1
            for k, s in v.items():
                t[k] += bool(hit & (s | {-1}))
            if not hit & (v["near_me"] | {-1}):
                missed[g["prompt"]].append({**g, "week": str(w), "why": "in ledger, not near me" if hit else "not in ledger"})
        print(json.dumps(dict(week=str(w), rows=len(rows), tokens=tokens)))
    for prompt, t in total.items():
        if not t["gold"]:
            continue
        print(json.dumps(dict(prompt=prompt, gold=t["gold"], rotted=t["rotted"], **{k: round(t[k] / t["gold"], 3) for k in ("all", "near_me", "me", "qa", "claims")})))
        for m in missed[prompt][:misses]:
            print(json.dumps(dict(miss=prompt, week=m["week"], why=m["why"], at=f"{m['path']}:{m['a']}", entry=m["entry"]), ensure_ascii=False))
        whys = Counter(m["why"] for m in missed[prompt])
        typer.echo(f"{prompt:<10} gold {t['gold']:>4} (+{t['rotted']} rotted)  all {t['all'] / t['gold']:.0%}  near_me {t['near_me'] / t['gold']:.0%}  me {t['me'] / t['gold']:.0%}  qa {t['qa'] / t['gold']:.0%}  claims {t['claims'] / t['gold']:.0%}  misses {dict(whys)}", err=True)


@app.command()
def view(
    name: str = typer.Argument(..., help="qa | near_me | me | claims | all | meta"),
    week: str = typer.Option("", help="Sunday YYYY-MM-DD. Default: last completed week"),
    src: str = typer.Option("", help="Comma-separated sources, e.g. transcript,mail,chat,whatsapp"),
    field: str = typer.Option("", help="With meta: one row per item of this frontmatter field, e.g. questions"),
) -> None:
    """Print one cut of the week's ledger as JSONL, so prompts read candidates, not raw archives. Pasted prompts are dropped."""
    rows = [r for _, r in jsonl(build(week) / "ledger.jsonl")]
    keep = {s for s in src.split(",") if s}
    if name == "meta":
        picked = [i for i, r in enumerate(rows) if r["src"] == "meta"]
    else:
        v = views(rows)
        if name not in v:
            raise typer.BadParameter(f"{name}: use one of {', '.join([*v, 'meta'])}")
        picked = sorted(v[name])
    for i in picked:
        r = rows[i]
        if r.get("pasted") or (keep and r["src"] not in keep):
            continue
        if field:
            for item in json.loads(r["text"]).get(field) or []:
                item = item if isinstance(item, dict) else {field: item}  # summary, people, actions are plain strings
                print(json.dumps(dict(ref=r["ref"].rsplit(":", 1)[0], time=r["time"], ctx=r["ctx"], **item), ensure_ascii=False))
        else:
            print(json.dumps(r, ensure_ascii=False))


@app.command()
def shipped(week: str = typer.Option("", help="Sunday YYYY-MM-DD. Default: last completed week"), subjects: int = 6) -> None:
    """One short line per repo, talk, TIL and deeds entry: what changed this week, for daily deeds and the CIO newsletter.
    artifacts.jsonl holds every commit (~250 KB); a model skims it and misses things, so group it first."""
    rows = [r for _, r in jsonl(build(week) / "artifacts.jsonl")]
    repos, agents = defaultdict(list), Counter()
    for r in rows:
        if r["src"] == "git":
            repos[r["ref"].split("@")[0]].append(r)
        elif r["src"].endswith("-session"):
            agents[r.get("ctx") or "?"] += 1
    print("# Commits by repo, most active first: the parts touched, with commit counts, then recent subjects")
    seen_hashes: set[str] = set()
    generic = {"tests", "test", "prompts", "docs", "README.md", "AGENTS.md", "CLAUDE.md", "justfile", "uv.lock", "package.json", ".github"}
    for repo, rs in sorted(repos.items(), key=lambda kv: -len(kv[1])):
        hashes = {r["ref"].split("@")[1] for r in rs}
        if hashes <= seen_hashes:  # a worktree of a repo already listed
            continue
        seen_hashes |= hashes
        parts = Counter()
        for r in rs:
            parts.update({f[len(repo) + 1:].split("/")[0] for f in r.get("files", []) if f.startswith(repo + "/")} - generic)
        recent = list(dict.fromkeys(re.sub(r" \(\d+ files?:.*$", "", r["text"])[:80] for r in sorted(rs, key=lambda r: r["time"], reverse=True)))
        days = sorted({r["time"][:10] for r in rs})
        touched = ", ".join(f"{k} {n}" for k, n in parts.most_common(subjects + 2))
        print(f"- {repo}: {len(rs)} commits, {days[0]}..{days[-1]}. Parts: {touched or '-'}. Recent: {'; '.join(recent[:3])}")
    for src, title in (("talk-notes", "Talk notes"), ("til", "TIL entries"), ("daily-deeds", "Daily deeds already recorded")):
        picked = [r for r in rows if r["src"] == src]
        if picked:
            print(f"\n# {title}")
            for r in picked:
                print(f"- {r['ref']}: {r['text'].splitlines()[0][:160]}")
    if agents:
        print("\n# Coding-agent sessions by folder")
        print("; ".join(f"{ctx} {n}" for ctx, n in agents.most_common(15)))


if __name__ == "__main__":
    app()
