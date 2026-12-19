"""Open a conversation from a local Markdown archive."""

from datetime import datetime
import json
from pathlib import Path
import re
import subprocess

import typer


def read_metadata(path: Path) -> tuple[str, str]:
    """Read title and update date from converter frontmatter or a legacy header."""
    with path.open("rb") as stream:
        header = stream.read(8192).decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
    if header.startswith("---\n"):
        frontmatter, separator, _ = header[4:].partition("\n---\n")
        if separator:
            fields = dict(re.findall(r"^(title|date): (.+)$", frontmatter, re.M))
            title = fields.get("title", "")
            if title.startswith('"'):
                try:
                    title = json.loads(title)
                except ValueError:
                    title = ""
            return title or path.stem, fields.get("date", "").strip('"')
        return path.stem, ""
    heading = re.match(r"^# ([^\n]*)", header)
    metadata = re.split(r"\n#{2,} ", header, maxsplit=1)[0]
    updated = re.search(r"^- Updated: (.+)$", metadata, re.M)
    return (heading[1].strip() if heading else "") or path.stem, updated[1] if updated else ""


def updated_at(date: str, path: Path) -> float:
    """Sort by conversation update time, falling back to file mtime."""
    if date:
        try:
            return datetime.fromisoformat(date).timestamp()
        except ValueError:
            try:
                return datetime.strptime(date, "%b %d, %Y, %I:%M %p").timestamp()
            except ValueError:
                pass
    return path.stat().st_mtime


def open_app(directory: Path, prog_name: str, args: list[str]) -> None:
    app = typer.Typer(add_completion=False)

    @app.command()
    def open_conversation(
        text: str = typer.Argument(help="Case-insensitive substring of the title or filename."),
    ) -> None:
        """Open the most recently updated matching Markdown conversation."""
        query = text.strip().casefold().removesuffix(".md").strip()
        if not query:
            raise typer.BadParameter("Enter part of a conversation title.", param_hint="TEXT")
        try:
            matches = []
            for path in directory.glob("*.md"):
                if path.is_file():
                    title, date = read_metadata(path)
                    if query in title.casefold() or query in path.stem.casefold():
                        matches.append((updated_at(date, path), path))
            if not matches:
                typer.echo(f"No conversation title matching {text!r} in {directory}.", err=True)
                raise typer.Exit(1)
            _, path = max(matches)
            subprocess.run(["xdg-open", str(path)], check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            typer.echo(f"{prog_name}: {exc}", err=True)
            raise typer.Exit(1) from exc

    app(args=args, prog_name=prog_name)
