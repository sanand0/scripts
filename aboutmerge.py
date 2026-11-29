#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "markdown-it-py>=3.0.0",
#     "typer>=0.12.3",
# ]
# ///

"""Merge weekly about notes into per-person Markdown files.

Paste the About Updates prompt every Sunday at
https://chatgpt.com/g/g-p-6a40b2ac3dfc8191b48ad8d978d0e8bf-weekly/project

Save output to ~/Dropbox/notes/about/week-YYYY-MM-DD.md, then run this script to merge.

Examples:
  aboutmerge.py --dry-run
  aboutmerge.py --source-glob 'week-2026-06-06.md' --dry-run --format jsonl | jaq .
  aboutmerge.py --target-dir /tmp/about-copy --source-glob 'week-2026-06-06.md'
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated

import typer
from markdown_it import MarkdownIt

app = typer.Typer(add_completion=False, no_args_is_help=False)
MD = MarkdownIt("commonmark")
SKIP_H1 = {"review", "skipped", "checklist"}
DEFAULT_TARGET_DIR = Path("~/Dropbox/notes/about").expanduser()
DEFAULT_SOURCE_GLOB = "week-*.md"


@dataclass
class H2Section:
    title: str
    lines: list[str]


@dataclass
class H1Section:
    title: str
    h2s: list[H2Section]


@dataclass
class Event:
    action: str
    source: str
    target: str
    h2: str = ""
    line: int | None = None
    existing: int | None = None
    dry_run: bool = False


@dataclass
class Heading:
    level: int
    title: str
    start: int


def plain_title(title: str) -> str:
    """Ignore emphasis applied to the entire heading, keeping its inner text."""
    while title[:1] in {"*", "_"} and title[-1:] == title[:1]:
        tokens = [token for token in MD.parseInline(title)[0].children or [] if token.level == 0 and (token.type != "text" or token.content)]
        if len(tokens) != 2 or tokens[0].type not in {"em_open", "strong_open"} or tokens[1].type != tokens[0].type.replace("_open", "_close"):
            break
        width = len(tokens[0].markup)
        title = title[width:-width]
    return title


def read_lines(path: Path) -> list[str]:
    with path.open(encoding="utf-8", newline="") as handle:
        return handle.readlines()


def headings(lines: list[str]) -> list[Heading]:
    tokens = MD.parse("".join(lines))
    result: list[Heading] = []
    for index, token in enumerate(tokens):
        if token.type != "heading_open" or token.level or not token.map:
            continue
        inline = tokens[index + 1] if index + 1 < len(tokens) else None
        title = inline.content.strip() if inline and inline.type == "inline" else ""
        result.append(Heading(int(token.tag[1]), plain_title(title), token.map[0]))
    return result


def parse_source(path: Path) -> list[H1Section]:
    lines = read_lines(path)
    source_headings = headings(lines)
    h1s: list[H1Section] = []
    for h1_index, h1 in enumerate(source_headings):
        if h1.level != 1 or h1.title.casefold() in SKIP_H1:
            continue
        next_h1_start = next(
            (h.start for h in source_headings[h1_index + 1 :] if h.level == 1),
            len(lines),
        )
        h2s: list[H2Section] = []
        section_headings = [
            (offset, h)
            for offset, h in enumerate(source_headings[h1_index + 1 :], h1_index + 1)
            if h.start < next_h1_start
        ]
        for offset, h2 in section_headings:
            if h2.level != 2:
                continue
            next_peer_start = next(
                (h.start for h in source_headings[offset + 1 :] if h.start < next_h1_start and h.level <= 2),
                next_h1_start,
            )
            h2s.append(H2Section(title=h2.title, lines=lines[h2.start : next_peer_start]))
        h1s.append(H1Section(title=h1.title, h2s=h2s))
    return h1s


def find_target(title: str, target_dir: Path, targets: dict[str, Path]) -> Path:
    if not title or any(char in title for char in ("/", "\\", "\0")):
        raise ValueError(f"Person heading must be a filename without path separators: {title!r}")
    return targets.get(title.casefold(), target_dir / f"{title}.md")


def target_h2_titles(lines: list[str]) -> set[str]:
    return {h.title for h in headings(lines) if h.level == 2}


def insertion_index(lines: list[str]) -> int:
    for h in headings(lines):
        if h.level >= 2:
            return h.start
    return len(lines)


def ensure_trailing_newline(lines: list[str], newline: str) -> list[str]:
    if lines and not lines[-1].endswith(("\n", "\r")):
        return [*lines[:-1], lines[-1] + newline]
    return lines


def write_target(path: Path, lines: list[str]) -> None:
    # Keep the old note intact if writing is interrupted or the disk fills.
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.writelines(lines)
            handle.close()
            if path.exists():
                temp.chmod(path.stat().st_mode)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def render_event(event: Event, fmt: str) -> None:
    if fmt == "jsonl":
        print(json.dumps(asdict(event), ensure_ascii=False), flush=True)
        return
    if event.action == "skip":
        print(f"skip source={Path(event.source).name} existing={event.existing}", file=sys.stderr, flush=True)
        return
    print(f"{event.action} target={event.target}:{event.line} h2={event.h2}", file=sys.stderr, flush=True)


def complete_source_count(h1s: list[H1Section], target_dir: Path, targets: dict[str, Path]) -> int | None:
    existing = 0
    for h1 in h1s:
        target = find_target(h1.title, target_dir, targets)
        if not target.is_file():
            return None
        titles = target_h2_titles(read_lines(target))
        if any(h2.title not in titles for h2 in h1.h2s):
            return None
        existing += len(h1.h2s)
    return existing


def select_sources(
    sources: list[Path], target_dir: Path, targets: dict[str, Path], recent_only: bool, fmt: str, dry_run: bool
) -> tuple[list[tuple[Path, list[H1Section]]], int]:
    required: list[tuple[Path, list[H1Section]]] = []
    skipped = 0
    consecutive_skips = 0
    for source in sorted(sources, reverse=True):
        h1s = parse_source(source)
        existing = complete_source_count(h1s, target_dir, targets)
        if existing is not None:
            skipped += 1
            consecutive_skips += 1
            render_event(Event("skip", str(source), "", existing=existing, dry_run=dry_run), fmt)
            if recent_only and consecutive_skips == 2:
                break
            continue
        required.append((source, h1s))
        consecutive_skips = 0
    return list(reversed(required)), skipped


def merge_source(
    source: Path, h1s: list[H1Section], target_dir: Path, targets: dict[str, Path],
    dry_run: bool, fmt: str, state: dict[Path, list[str]],
) -> tuple[int, int]:
    created = 0
    inserted = 0
    for h1 in h1s:
        target = find_target(h1.title, target_dir, targets)
        if target in state:
            lines = state[target]
            target_created = False
        elif target.exists():
            lines = read_lines(target)
            target_created = False
        else:
            lines = [f"# {h1.title}\n", "\n"]
            created += 1
            target_created = True

        existing_h2s = target_h2_titles(lines)
        missing = [h2 for h2 in h1.h2s if h2.title not in existing_h2s]
        if not missing:
            state[target] = lines
            if target_created:
                targets[h1.title.casefold()] = target
                render_event(Event("create", str(source), target.name, line=1, dry_run=dry_run), fmt)
                if not dry_run:
                    write_target(target, lines)
            continue

        index = insertion_index(lines)
        newline = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
        if index == len(lines):
            lines = ensure_trailing_newline(lines, newline)
        block: list[str] = []
        for h2 in missing:
            if h2.title in existing_h2s:
                continue
            previous_line = block[-1] if block else lines[index - 1] if index else ""
            if previous_line.strip():
                block.append(newline)
            h2_lines = ensure_trailing_newline(h2.lines, newline)
            line_no = index + len(block) + 1
            render_event(
                Event("create" if target_created and not existing_h2s else "insert", str(source), target.name, h2.title, line_no, dry_run=dry_run),
                fmt,
            )
            block.extend(h2_lines)
            existing_h2s.add(h2.title)
            inserted += 1

        if index < len(lines) and block[-1].strip():
            block.append(newline)
        updated = [*lines[:index], *block, *lines[index:]]
        if not dry_run:
            write_target(target, updated)
        targets[h1.title.casefold()] = target
        state[target] = updated
    return created, inserted


def describe() -> None:
    schema = {
        "name": "aboutmerge.py",
        "description": "Merge H2 sections from weekly about notes into H1-named target files.",
        "params": {
            "target_dir": "Directory containing week-*.md and target person files.",
            "source_glob": "Glob, relative to target_dir unless absolute.",
            "source_selection": "Default scan stops after two consecutive complete weeks. An explicit source_glob checks all matches.",
            "skip_existing": "Skip a source only when all of its person files and H2 sections are present.",
            "dry_run": "Preview creations and insertions without writing.",
            "format": "text logs to stderr, or jsonl events to stdout.",
        },
        "writes": "Only creates files and inserts missing H2 sections; never deletes or rewrites existing lines.",
    }
    print(json.dumps(schema, indent=2))


@app.command()
def main(
    target_dir: Annotated[Path, typer.Option(help="Directory containing weekly and target files.")] = DEFAULT_TARGET_DIR,
    source_glob: Annotated[str | None, typer.Option(help="Check all matches for this glob. Defaults to recent week-*.md files.")] = None,
    dry_run: Annotated[bool, typer.Option(help="Show planned changes without writing.")] = False,
    format: Annotated[str, typer.Option(help="Output format: text or jsonl.")] = "text",
    describe_cli: Annotated[bool, typer.Option("--describe", help="Print machine-readable CLI schema and exit.")] = False,
) -> None:
    """Merge weekly about notes into per-person Markdown files.

    Examples:
      aboutmerge.py --dry-run
      aboutmerge.py --source-glob 'week-2026-06-06.md' --dry-run --format jsonl | jaq .
      aboutmerge.py --target-dir /tmp/about-copy --source-glob 'week-2026-06-06.md'
    """
    if describe_cli:
        describe()
        raise typer.Exit()
    if format not in {"text", "jsonl"}:
        raise typer.BadParameter("format must be text or jsonl")
    target_dir = target_dir.expanduser()
    if not target_dir.is_dir():
        raise typer.BadParameter(f"target-dir does not exist: {target_dir}")

    pattern = source_glob if source_glob is not None else DEFAULT_SOURCE_GLOB
    source_pattern = Path(pattern).expanduser()
    sources = sorted(source_pattern.parent.glob(source_pattern.name) if source_pattern.is_absolute() else target_dir.glob(pattern))
    if not sources:
        raise typer.BadParameter(f"no sources matched: {pattern}")

    targets: dict[str, Path] = {}
    for path in sorted(target_dir.glob("*.md"), key=lambda p: (p.stem != plain_title(p.stem), p.name)):
        targets.setdefault(plain_title(path.stem).casefold(), path)
    total_created = 0
    total_inserted = 0
    selected_sources, total_skipped = select_sources(sources, target_dir, targets, source_glob is None, format, dry_run)
    archives = {path.resolve() for path in (*sources, *target_dir.glob(DEFAULT_SOURCE_GLOB))}
    for _, h1s in selected_sources:
        for h1 in h1s:
            target = find_target(h1.title, target_dir, targets)
            if target.resolve() in archives or target.match(DEFAULT_SOURCE_GLOB):
                raise typer.BadParameter(f"person heading resolves to a weekly archive: {target.name}")
    state: dict[Path, list[str]] = {}
    for source, h1s in selected_sources:
        created, inserted = merge_source(source, h1s, target_dir, targets, dry_run, format, state)
        total_created += created
        total_inserted += inserted

    summary = {
        "sources": len(sources),
        "selected": len(selected_sources),
        "skipped": total_skipped,
        "created": total_created,
        "inserted": total_inserted,
        "dry_run": dry_run,
    }
    if format == "jsonl":
        print(json.dumps({"action": "summary", **summary}), flush=True)
    else:
        print(
            f"sources={summary['sources']} selected={summary['selected']} skipped={summary['skipped']} created={summary['created']} inserted={summary['inserted']} dry_run={dry_run}",
            file=sys.stderr,
            flush=True,
        )


if __name__ == "__main__":
    app()
