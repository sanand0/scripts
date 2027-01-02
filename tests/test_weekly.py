"""
Run with:

cd ~/code/scripts
uv run --no-project --with pytest --with typer --with ruamel.yaml pytest -q tests/test_weekly.py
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
         text=json.dumps({"summary": ["s"], "questions": [{"asker": "Ravi", "question": "Q?", "answer": "A.", "quote": "q"}], "notes-to-self": [{"kind": "todo", "note": "Learn squats.", "quote": "n"}]})),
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


def test_notes_to_self_reach_the_weekly_pack(tmp_path, monkeypatch):
    monkeypatch.setattr(weekly, "H", tmp_path)
    p = tmp_path / "2026-12-23 Call.md"
    p.write_text("---\nnotes-to-self:\n  - {kind: todo, note: Learn squats., quote: n}\n---\n\n**You**: I should learn squats.\n\n**Ravi**: Yes.\n")
    rows = list(weekly.transcript(p, "2026-12-23"))
    assert json.loads(rows[0]["text"])["notes-to-self"][0]["note"] == "Learn squats."
    assert [r["me"] for r in rows[1:]] == [True, False]  # some recorders label me "You"
    (row,) = run(tmp_path, monkeypatch, "meta", "--field", "notes-to-self")
    assert (row["ref"], row["kind"], row["note"]) == (T, "todo", "Learn squats.")


def test_unknown_view_is_rejected(tmp_path, monkeypatch):
    (tmp_path / "ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in ROWS))
    monkeypatch.setattr(weekly, "build", lambda week, refresh=False: tmp_path)
    assert CliRunner().invoke(weekly.app, ["view", "bogus"]).exit_code != 0


def test_meta_field_of_plain_strings_is_wrapped(tmp_path, monkeypatch):
    (row,) = run(tmp_path, monkeypatch, "meta", "--field", "summary")
    assert row == {"ref": T, "time": "2026-12-07", "ctx": "Demo", "summary": "s"}


def test_finished_week_is_reused_until_one_of_its_transcripts_changes(tmp_path, monkeypatch):
    import os
    from datetime import datetime, timedelta

    start = datetime(2026, 12, 13, tzinfo=weekly.TZ)
    end = start + timedelta(days=7)
    notes, out = tmp_path / "notes", tmp_path / "week"
    (notes / "transcripts").mkdir(parents=True)
    out.mkdir()
    monkeypatch.setattr(weekly, "NOTES", notes)
    t = notes / "transcripts" / "2026-12-15 Call.md"
    t.write_text("x")
    os.utime(t, (start.timestamp() + 3600,) * 2)
    assert not weekly.fresh(out, start, end)  # nothing collected yet
    (out / "manifest.json").write_text(json.dumps({"collected": (start + timedelta(days=3)).isoformat()}))
    assert not weekly.fresh(out, start, end)  # collected mid-week
    (out / "manifest.json").write_text(json.dumps({"collected": (end + timedelta(hours=1)).isoformat()}))
    assert weekly.fresh(out, start, end)
    os.utime(t, (end.timestamp() + 7200,) * 2)  # summarize.py added fields after collection
    assert not weekly.fresh(out, start, end)


def test_shipped_groups_commits_by_part_and_skips_worktree_copies(tmp_path, monkeypatch):
    def commit(repo, h, day, subject, files):
        return dict(ref=f"{repo}@{h}", src="git", time=f"2026-12-{day}T10:00:00+08:00", files=[f"{repo}/{f}" for f in files],
                    text=f"{subject} ({len(files)} files: x)")

    rows = [
        commit("~/code/scripts", "a1", "15", "music-intro: first cut", ["music-intro", "tests/test_music_intro.py"]),
        commit("~/code/scripts", "a2", "16", "music-intro: log cost", ["music-intro"]),
        commit("~/code/scripts-wt", "a1", "15", "music-intro: first cut", ["music-intro"]),
        dict(ref="~/code/til/til.md:5-5", src="til", time="15 Dec 2026", text="- 15 Dec 2026. Learnt X"),
    ]
    (tmp_path / "artifacts.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    monkeypatch.setattr(weekly, "build", lambda week, refresh=False: tmp_path)
    out = CliRunner().invoke(weekly.app, ["shipped"]).stdout
    assert "~/code/scripts: 2 commits, 2026-12-15..2026-12-16. Parts: music-intro 2. Recent: music-intro: log cost; music-intro: first cut" in out
    assert "scripts-wt" not in out and "Learnt X" in out
