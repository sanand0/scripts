import re
import sys
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest
import typer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
loader = SourceFileLoader("meetprep", str(ROOT / "meetprep.py"))
spec = spec_from_loader(loader.name, loader)
assert spec is not None
mp = module_from_spec(spec)
loader.exec_module(mp)


def test_person_without_notes_uses_whole_word(tmp_path, monkeypatch):
    monkeypatch.setattr(mp, "PEOPLE", tmp_path)
    cfg = mp.person("Alex")
    assert cfg["about"] == "Alex*" and cfg["playbook"] == ""
    assert re.search(cfg["name"], "Alex Doe") and not re.search(cfg["name"], "Alexa")


def test_person_notes_override_rules_and_supply_playbook(tmp_path, monkeypatch):
    (tmp_path / "alex.md").write_text("---\nname: '\\bAl[ei]x\\b'\nsender: '\\bAlex Doe\\b'\nemail: alex.doe@\n---\n# Alex\n\nLead with numbers.\n")
    monkeypatch.setattr(mp, "PEOPLE", tmp_path)
    cfg = mp.person("Alex")
    assert re.search(cfg["name"], "Alix said") and cfg["email"] == "alex.doe@"
    assert not re.search(cfg["sender"], "ALEX KUMAR", re.I) and cfg["file"] == r"\bAlex\b"
    assert cfg["playbook"].endswith("Lead with numbers.")


def test_person_rejects_paths():
    with pytest.raises(typer.BadParameter):
        mp.person("../secrets")


def test_noise_drops_calendar_notices_and_bulk_updates():
    assert mp.NOISE.search("Subject: Updated invitation: Sales Call")
    assert mp.NOISE.search("Subject: Sales & Marketing Updates (19th Nov'26 - 10th Dec'26)")
    assert not mp.NOISE.search("Subject: Deck v2")


def test_clip_strips_html_and_shortens():
    assert mp.clip("<p>Hi   there</p>", 50) == "Hi there"
    assert mp.clip("x" * 20, 5) == "xxxx…"
    assert mp.short("~/Dropbox/notes/transcripts/2026-12-14 Alex.md") == "T/2026-12-14 Alex.md"


def test_pack_shows_what_i_told_myself(tmp_path, monkeypatch, capsys):
    notes = tmp_path / "transcripts"
    notes.mkdir()
    (notes / "2026-12-20 Alex.md").write_text(
        "---\nsummary: [Met Alex.]\nnotes-to-self:\n  - {kind: todo, note: Send Alex the deck., quote: I should send it}\n---\n\n**Anand**: I should send it.\n")
    monkeypatch.setattr(mp, "PEOPLE", tmp_path)
    monkeypatch.setattr(mp, "NOTES", tmp_path)
    with pytest.raises(FileNotFoundError):  # stops at my @todo.md, before the sections that read real archives
        mp.pack(who="Alex", asof="2026-12-21T10:00", meetings=3, profile_sections=1, loop_days=60, work_lines=5)
    assert "- I told myself: todo: Send Alex the deck." in capsys.readouterr().out
