"""
Run with:

cd ~/code/scripts
uv run --no-project --with pytest --with typer --with pyyaml pytest -q tests/test_weekly.py
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from typer.testing import CliRunner

spec = importlib.util.spec_from_file_location("weekly", Path(__file__).resolve().parents[1] / "weekly.py")
weekly = importlib.util.module_from_spec(spec)
spec.loader.exec_module(weekly)

T = "~/Dropbox/notes/transcripts/2026-12-07 Demo.md"
ROWS = [
    dict(ref=f"{T}:1-9", src="meta", time="2026-12-07", who="summarizer", me=False, ctx="Demo",
         text=json.dumps({"summary": ["s"], "questions": [{"asker": "Ravi", "question": "Q?", "answer": "A.", "quote": "q"}]})),
    dict(ref=f"{T}:10", src="transcript", time="2026-12-07", who="Ravi", me=False, ctx="Demo", text="Should we fine-tune a model?"),
    dict(ref=f"{T}:11", src="transcript", time="2026-12-07", who="Anand", me=True, ctx="Demo", text="No. Put it in a skill file."),
    dict(ref=f"{T}:12", src="transcript", time="2026-12-07", who="Ravi", me=False, ctx="Demo", text="Thanks."),
    dict(ref="~/Documents/chatgpt/x.md:3-9", src="chatgpt", time="2026-12-08", who="Anand", me=True, ctx="x", text="long prompt 3 times", pasted=True),
    dict(ref="~/Documents/data/whatsapp/w.jsonl:5", src="whatsapp", time="2026-12-08", who="Anand", me=True, ctx="w", text="It costs 2x more."),
]


def run(tmp_path, monkeypatch, *args):
    (tmp_path / "ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in ROWS))
    monkeypatch.setattr(weekly, "build", lambda week, refresh=False: tmp_path)
    res = CliRunner().invoke(weekly.app, ["view", *args])
    assert res.exit_code == 0, res.output
    return [json.loads(line) for line in res.stdout.splitlines()]


def test_qa_pairs_question_with_my_reply(tmp_path, monkeypatch):
    assert [r["ref"].rsplit(":", 1)[1] for r in run(tmp_path, monkeypatch, "qa")] == ["10", "11"]


def test_pasted_prompts_and_other_sources_are_dropped(tmp_path, monkeypatch):
    assert [r["src"] for r in run(tmp_path, monkeypatch, "claims")] == ["whatsapp"]
    assert run(tmp_path, monkeypatch, "me", "--src", "chatgpt") == []


def test_meta_field_gives_one_row_per_item_with_its_transcript(tmp_path, monkeypatch):
    (row,) = run(tmp_path, monkeypatch, "meta", "--field", "questions")
    assert row["ref"] == T and row["asker"] == "Ravi" and row["quote"] == "q"


def test_unknown_view_is_rejected(tmp_path, monkeypatch):
    (tmp_path / "ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in ROWS))
    monkeypatch.setattr(weekly, "build", lambda week, refresh=False: tmp_path)
    assert CliRunner().invoke(weekly.app, ["view", "bogus"]).exit_code != 0


def test_meta_field_of_plain_strings_is_wrapped(tmp_path, monkeypatch):
    (row,) = run(tmp_path, monkeypatch, "meta", "--field", "summary")
    assert row == {"ref": T, "time": "2026-12-07", "ctx": "Demo", "summary": "s"}
