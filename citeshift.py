#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["typer>=0.12"]
# ///
"""Keep `transcript.md:LINE` citations in my notes pointing at the same lines after a transcript's frontmatter grows.

summarize.py adds YAML fields above the transcript body, which pushes every body line down. This records each
transcript's frontmatter length (snapshot), then shifts body-line citations by the exact change (apply).
Frontmatter-line citations are left alone and counted.
Examples:
  uv run citeshift.py snapshot                      # before running summarize.py on old transcripts
  uv run citeshift.py apply --dry-run | jaq .       # preview changes per file
  uv run citeshift.py apply                         # rewrite citations, then re-baseline
"""

import json
import re
from collections import Counter
from pathlib import Path

import typer

app = typer.Typer(help=__doc__, add_completion=False)
H = Path.home()
TRANSCRIPTS = H / "Dropbox/notes/transcripts"
STATE = H / ".cache/sanand-scripts/citeshift/baseline.json"
# Notes that cite transcript lines. Chat exports and generated weekly ledgers are records, not notes: never edited.
TARGETS = ["Dropbox/notes/*.md", "Dropbox/notes/about/*.md", "Dropbox/Apps/swipe/deferred.md", "code/notes/preferences/*.md", "Documents/data/memory/MEMORY.md"]
CITE = re.compile(r"(\d{4}-\d\d-\d\d [^:\n<>`|\]\[]*?\.md):(\d+)(?:([-–])(\d+))?")


def fm_end(p: Path) -> int:
    lines = p.read_text(errors="ignore").splitlines()
    return lines.index("---", 1) + 1 if lines and lines[0] == "---" and "---" in lines[1:] else 0


def current() -> dict[str, int]:
    return {p.name: fm_end(p) for p in TRANSCRIPTS.glob("20*.md")}


@app.command()
def snapshot(glob: str = typer.Option("20*.md", help="Transcripts to baseline")) -> None:
    """Record frontmatter lengths. Run before anything rewrites old transcripts' frontmatter."""
    base = json.loads(STATE.read_text()) if STATE.exists() else {}
    base |= {p.name: fm_end(p) for p in TRANSCRIPTS.glob(glob)}
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(base, indent=0))
    typer.echo(f"🟢 Baselined {len(base)} transcripts in {STATE}", err=True)


@app.command()
def apply(dry_run: bool = False) -> None:
    """Shift body-line citations by each transcript's frontmatter growth since the baseline."""
    base, now = json.loads(STATE.read_text()), current()
    delta = {n: now[n] - base[n] for n in base if n in now and now[n] != base[n]}
    typer.echo(f"{len(delta)} transcripts moved: " + ", ".join(f"{n[:30]} {d:+d}" for n, d in list(delta.items())[:5]), err=True)
    total = Counter()
    for pattern in TARGETS:
        for p in sorted(H.glob(pattern)):
            text = p.read_text()
            stats = Counter()

            def shift(m: re.Match) -> str:
                name, a = m[1].rsplit("/", 1)[-1], int(m[2])
                if name not in delta:
                    return m[0]
                if a <= base[name]:
                    stats["frontmatter, left"] += 1
                    return m[0]
                stats["shifted"] += 1
                d = delta[name]
                return f"{m[1]}:{a + d}" + (f"{m[3]}{int(m[4]) + d}" if m[4] else "")

            new = CITE.sub(shift, text)
            if stats:
                print(json.dumps({"file": "~/" + str(p.relative_to(H)), **stats}))
                total.update(stats)
                if not dry_run and new != text:
                    p.write_text(new)
    if not dry_run:
        STATE.write_text(json.dumps(base | now, indent=0))
    typer.echo(f"{'🟡 Dry run: ' if dry_run else '🟢 '}{dict(total)}", err=True)


if __name__ == "__main__":
    app()
