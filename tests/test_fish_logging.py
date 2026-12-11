"""Check Fish command JSON encoding and postexec capture in a fresh shell."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SETUP = (ROOT / "setup.fish").read_text()
LOGGER = SETUP[SETUP.index("# Record interactive command outcomes") :]


@pytest.mark.skipif(not shutil.which("fish"), reason="Fish is unavailable")
def test_json_string_escapes_nasty_commands(tmp_path: Path) -> None:
    logger = tmp_path / "logger.fish"
    logger.write_text(LOGGER)
    value = 'quotes " and slash \\ plus\nnewline\t tab ☺ __FISH_JSON_NL_7f31__"' + "".join(
        chr(code) for code in range(1, 32) if code != 10
    )
    result = subprocess.run(
        ["fish", "--no-config", "-c", 'source "$HOME/logger.fish"; __sanand_json_string "$FISH_TEST_VALUE"'],
        env=os.environ | {"HOME": str(tmp_path), "FISH_TEST_VALUE": value},
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout) == value


@pytest.mark.skipif(
    not shutil.which("fish") or not shutil.which("script"),
    reason="Fish or util-linux script is unavailable",
)
def test_fresh_shell_logs_failures_pipeline_and_redacts_secrets(tmp_path: Path) -> None:
    logger = tmp_path / "logger.fish"
    logger.write_text(LOGGER)
    commands = tmp_path / "commands.fish"
    commands.write_text(
        f"source {logger}\ncd {tmp_path}\ncd /\nfalse\nfalse | true\n"
        "API_TOKEN='hidden value' true\nAPI_TOKEN=\"aa\\\"bb\" true\n"
        "secret hidden | true\ntrue | secret hidden\n echo hidden-spaced\nexit 0\n"
    )
    subprocess.run(
        [
            "script",
            "-q",
            "-e",
            "-c",
            f"env HOME={tmp_path} fish --no-config -i",
            "/dev/null",
        ],
        input=commands.read_text(),
        env=os.environ,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    logs = list((tmp_path / ".local/share/sanand-scripts/shell").glob("*.jsonl"))
    assert len(logs) == 1
    events = [json.loads(line) for line in logs[0].read_text().splitlines()]
    failed = next(event for event in events if event["command"] == "false")
    pipeline = next(event for event in events if event["command"] == "false | true")
    redacted = [event for event in events if event["command"] == "API_TOKEN=[redacted] true"]
    changed = next(event for event in events if event["command"] == "cd /")
    assert changed["cwd"] == str(tmp_path) and changed["cwd_after"] == "/"
    assert failed["cwd"] == "/"
    assert failed["status"] == 1
    assert pipeline["status"] == 0 and pipeline["pipestatus"] == [1, 0]
    assert len(redacted) == 2
    assert not any("hidden" in event["command"] for event in events)
    assert not any("hidden-spaced" in event["command"] for event in events)
    assert (tmp_path / ".local/share/sanand-scripts/shell").stat().st_mode & 0o777 == 0o700
    assert logs[0].stat().st_mode & 0o777 == 0o600


@pytest.mark.skipif(not shutil.which("fish"), reason="Fish is unavailable")
def test_unwritable_log_path_stays_silent_and_shell_continues(tmp_path: Path) -> None:
    logger = tmp_path / "logger.fish"
    logger.write_text(LOGGER)
    blocked_path = tmp_path / ".local/share/sanand-scripts/shell"
    blocked_path.parent.mkdir(parents=True)
    blocked_path.write_text("not a directory")
    result = subprocess.run(
        ["fish", "--no-config", "-c", 'source "$HOME/logger.fish"; __sanand_log_command false; echo survived'],
        env=os.environ | {"HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout == "survived\n"
    assert result.stderr == ""
