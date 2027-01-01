"""Exercise scheduled local backups and failure reporting without live jobs."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = (ROOT / "daily-activities").read_text()
FUNCTIONS = WRAPPER[WRAPPER.index("log() {") : WRAPPER.index("refresh_file_index()")]
BACKUPS = {
    "mail-archive": "run --script /home/sanand/code/scripts/mail-archive --mail-actions --quiet",
    "accept-invites": "run --script /home/sanand/code/scripts/accept-invites --fail-on-unprocessed",
    "wabackup": "run --script /home/sanand/code/scripts/wabackup",
    "chatcli-backup": "run --script /home/sanand/code/scripts/chatcli backup",
    "claudecli-backup": "run --script /home/sanand/code/scripts/claudecli backup",
    "geminicli-backup": "run --script /home/sanand/code/scripts/geminicli backup",
}
BACKUP_JOBS = {
    name: next(line for line in WRAPPER.splitlines() if line.strip().startswith(f'run_job "{name}" '))
    for name in BACKUPS
}
FOOTER = WRAPPER[WRAPPER.index('if [[ "$failures" -gt 0 ]]') :]


@pytest.mark.parametrize("name", BACKUPS)
@pytest.mark.parametrize("exit_code", [0, 7])
def test_scheduled_backup_and_failure_reporting(tmp_path, name, exit_code):
    uv = tmp_path / "uv"
    uv.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$JOB_LOG"\nexit "$JOB_EXIT"\n')
    uv.chmod(0o755)
    log = tmp_path / "jobs.log"
    result = subprocess.run(
        ["bash", "-s"],
        input=FUNCTIONS + "\nfailures=0\n" + BACKUP_JOBS[name] + "\n" + FOOTER,
        env=os.environ | {"UV": str(uv), "JOB_LOG": str(log), "JOB_EXIT": str(exit_code)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert log.read_text().splitlines() == [BACKUPS[name]]
    assert result.returncode == bool(exit_code)
    assert (f"failed {name} exit=7" if exit_code else f"ok {name}") in result.stderr


@pytest.mark.parametrize("name", BACKUPS)
def test_backup_precedes_context_rebuild(name):
    assert WRAPPER.index(BACKUP_JOBS[name]) < WRAPPER.index('run_job "context-rebuild"')


def test_usage_inputs_refresh_before_report():
    report = WRAPPER.index('run_job "activities"')
    build = WRAPPER.index('run_job "usage-build"')
    assert WRAPPER.index('run_job "browser-refresh"') < build < report
    assert WRAPPER.index('run_job "google-tasks-snapshot"') < build
    assert WRAPPER.index('run_job "skilluse-refresh"') < build
    assert WRAPPER.index(BACKUP_JOBS["wabackup"]) < report
    assert "--no-browser-sync" in WRAPPER[report:].splitlines()[0]


@pytest.mark.parametrize("content_set", ["blog", "transcript"])
def test_scheduled_summarizers_use_chatgpt_provider_default(content_set):
    line = next(line for line in WRAPPER.splitlines() if f'run_job "summarize-{content_set}"' in line)
    assert f"summarize.py {content_set} --provider chatgpt ||" in line


@pytest.mark.parametrize(
    "recover_after, metering, expected_delays, expected_status",
    [
        (0, "no (guessed)", [], "unmetered"),
        (3, "no", [1, 2, 4], "unmetered"),
        (0, "yes", [], "metered"),
        (11, "no", [1, 2, 4, 8, 16, 32, 64, 128, 256, 512], "unknown"),
    ],
)
def test_network_backoff(recover_after, metering, expected_delays, expected_status):
    result = subprocess.run(
        ["bash", "-s", "--", str(ROOT / "services/network-backoff.sh"), str(recover_after), metering],
        input="""
source "$1"
sleeps=0
recover_after=$2
metering=$3
nmcli() {
  ((sleeps >= recover_after)) || return 0
  if [[ "$*" == *"device status" ]]; then
    echo 'wlan0:wifi:connected'
  else
    echo "$metering"
  fi
}
sleep() { echo "$1"; sleeps=$((sleeps + 1)); }
log() { :; }
wait_for_network unmetered log || :
echo "$network_status"
if [[ "$network_status" == unknown ]]; then
  wait_for_network link log || :
fi
""",
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.splitlines() == [*map(str, expected_delays), expected_status]
