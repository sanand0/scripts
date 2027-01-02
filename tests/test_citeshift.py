"""
Run with:

cd ~/code/scripts
uv run --no-project --with pytest --with typer pytest -q tests/test_citeshift.py
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location("citeshift", Path(__file__).resolve().parents[1] / "citeshift.py")
citeshift = importlib.util.module_from_spec(spec)
spec.loader.exec_module(citeshift)


def setup(tmp_path, monkeypatch, fm_lines=2):
    tr = tmp_path / "Dropbox/notes/transcripts"
    tr.mkdir(parents=True)
    monkeypatch.setattr(citeshift, "H", tmp_path)
    monkeypatch.setattr(citeshift, "TRANSCRIPTS", tr)
    monkeypatch.setattr(citeshift, "STATE", tmp_path / "baseline.json")
    monkeypatch.setattr(citeshift, "TARGETS", ["notes.md"])
    t = tr / "2026-12-15 Call.md"
    t.write_text("---\n" + "a: 1\n" * fm_lines + "---\nbody\n")
    return t


def test_baseline_new_records_unknown_transcripts_without_shifting(tmp_path, monkeypatch):
    t = setup(tmp_path, monkeypatch)
    (tmp_path / "notes.md").write_text("see 2026-12-15 Call.md:5\n")
    assert citeshift.baseline_new() == 1
    assert citeshift.baseline_new() == 0
    assert json.loads((tmp_path / "baseline.json").read_text()) == {t.name: 4}
    assert (tmp_path / "notes.md").read_text() == "see 2026-12-15 Call.md:5\n"


def test_shift_moves_body_citations_by_frontmatter_growth_and_rebaselines(tmp_path, monkeypatch):
    t = setup(tmp_path, monkeypatch)
    (tmp_path / "notes.md").write_text("q 2026-12-15 Call.md:5-7 and fm 2026-12-15 Call.md:2, `x/2026-12-15 Call.md#L5-L7`\n")
    citeshift.baseline_new()
    t.write_text("---\n" + "a: 1\n" * 5 + "---\nbody\n")  # summarize added 3 lines
    delta, files, total = citeshift.shift()
    assert delta == {t.name: 3} and total["shifted"] == 2 and total["frontmatter, left"] == 1
    assert (tmp_path / "notes.md").read_text() == "q 2026-12-15 Call.md:8-10 and fm 2026-12-15 Call.md:2, `x/2026-12-15 Call.md#L8-L10`\n"
    assert citeshift.shift()[0] == {}  # re-baselined: a second run moves nothing
