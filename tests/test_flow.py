"""flow: registry parsing, host rules, argument passing and locks. Runs real Fish commands."""
import importlib.util
import json
import shutil
import socket
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest
from typer.testing import CliRunner

SOURCE = Path(__file__).resolve().parents[1] / "flow"
SPEC = importlib.util.spec_from_loader("flow", SourceFileLoader("flow", str(SOURCE)))
FLOW = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = FLOW
SPEC.loader.exec_module(FLOW)
needs_fish = pytest.mark.skipif(not shutil.which(FLOW.FISH[0]), reason="Fish is not installed")

ROWS = [
    ("Say title", "terminal", "~", 'printf "%s" "$argv[1]"', "say", "*", "title", "say-lock", ""),
    ("Count", "result", "~", "count $argv", "count", socket.gethostname().upper(), "", "", ""),
    ("Fail", "result", "~", "false", "fail", "*", "", "", ""),
    ("Needs tool", "result", "~", "true", "needs", "*", "", "", "no-such-tool"),
    ("Elsewhere", "result", "~", "true", "elsewhere", "other-laptop", "", "", ""),
    ("Options", "terminal", "~", "tool $argv", "options", "*", "", "", ""),
    ("Meet", "terminal", "~", "meetcall $argv", "meet-transcribe", "*", "meet", "", ""),
]


@pytest.fixture
def run(tmp_path, monkeypatch):
    registry = tmp_path / "commands.tsv"
    registry.write_text("# comment\nLegacy\tterminal\t~\tls\n" + "\n".join("\t".join(row) for row in ROWS), encoding="utf-8")
    monkeypatch.setattr(FLOW, "REGISTRY", registry)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    return lambda *args, **kwargs: CliRunner().invoke(FLOW.app, list(args), **kwargs)


def test_lists_only_what_runs_here(run):
    ids = [row["id"] for row in json.loads(run("ls", "--format", "json").stdout)]
    assert ids == ["say", "count", "fail", "needs", "options", "meet-transcribe"]
    assert "elsewhere" in run("ls", "--all").stdout


def test_never_runs_another_laptops_command(run):
    result = run("run", "elsewhere")
    assert result.exit_code == 2 and "only on other-laptop" in result.output


@needs_fish
@pytest.mark.parametrize("title", ["it's", "*", '"quoted" $HOME; rm x', "தமிழ்", "a\\nb", "@file"])
def test_arguments_arrive_unchanged(run, title, capfdbinary):
    assert run("run", "say", title).exit_code == 0
    assert capfdbinary.readouterr().out.decode("utf-8") == title


@needs_fish
def test_exit_codes_and_missing_tools(run, capfd):
    assert run("run", "fail").exit_code == 1
    assert run("run", "needs").exit_code == 127
    capfd.readouterr()
    run("run", "count")
    assert capfd.readouterr().out.strip() == "0"
    statuses = [json.loads(line)["status"] for line in (FLOW.state_dir() / "usage.jsonl").read_text().splitlines()]
    assert statuses == ["launched", "failed", "launched", "failed", "launched", "failed"]  # Fish's `count` exits 1 for none


@pytest.mark.parametrize("args", [("say",), ("say", "a", "b"), ("say", "a\nb"), ("say", ""), ("needs", "x"), ("meetcall",)])
def test_bad_arguments_are_refused(run, args):
    assert run("run", *args).exit_code == 2
    assert not (FLOW.state_dir() / "usage.jsonl").exists()  # Nothing was launched


def test_suggests_the_entry_for_a_script_name(run):
    assert "flow run meet-transcribe" in run("run", "meetcall").output


def test_a_command_that_asks_for_itself_takes_its_own_options(run):
    result = run("run", "--dry-run", "options", "--", "latest", "--title=It's")
    assert json.loads(result.stdout)["args"] == ["latest", "--title=It's"]
    assert json.loads(run("run", "--dry-run", "options").stdout)["args"] == []


@pytest.mark.parametrize("args,expected", [(["TDS"], ["--", "TDS"]), (["--event-id=1", "--date=2026-12-30"], ["--event-id=1", "--date=2026-12-30"])])
def test_meet_takes_a_title_or_an_exact_event(run, args, expected):
    assert json.loads(run("run", "--dry-run", "meet-transcribe", "--", *args).stdout)["args"] == expected


def test_ignored_meetings_are_left_out(run, monkeypatch):
    rows = [{"label": name, "note": "", "args": [f"--event-id={name}"]} for name in ("keep", "skip")]
    monkeypatch.setattr(FLOW, "script", lambda *a: json.dumps(rows))
    (FLOW.state_dir() / "ignored.json").write_text('["meet:skip"]')
    choices = json.loads(run("choices", "meet-transcribe").stdout)[0]["choices"]
    assert [row["label"] for row in choices] == ["keep"]


def test_asks_which_meeting(run, monkeypatch):
    rows = [{"label": name, "note": "", "args": [f"--event-id={name}"]} for name in ("one", "two")]
    monkeypatch.setattr(FLOW, "script", lambda *a: json.dumps(rows))
    monkeypatch.setattr(FLOW, "interactive", lambda: True)
    result = run("run", "--dry-run", "meet-transcribe", input="3\n2\n")
    assert '"args": ["--event-id=two"]' in result.output and "from 1 to 2" in result.output


def test_a_running_command_blocks_a_second_one(run):
    item = FLOW.find("say")
    with FLOW.locked(item, []):
        result = run("run", "say", "x")
    assert result.exit_code == 1 and "Already running" in result.output


def test_the_real_registry_parses():
    rows = {row.id: row for row in FLOW.commands()}
    assert rows["phone-transcribe"].command == "phonerecordings $argv" and rows["accept-invites"].here
