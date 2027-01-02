"""Parsing contracts for servicestatus: job discovery, error picking, transient vs actionable, persistence."""

import datetime as dt
import importlib.machinery
import importlib.util
import sqlite3
import sys
from pathlib import Path

from typer.testing import CliRunner

sys.path.insert(0, str(Path(__file__).parents[1]))
import usage

loader = importlib.machinery.SourceFileLoader("servicestatus", str(Path(__file__).parents[1] / "servicestatus"))
spec = importlib.util.spec_from_loader(loader.name, loader)
ss = sys.modules[loader.name] = importlib.util.module_from_spec(spec)
loader.exec_module(ss)

T0 = dt.datetime(2026, 11, 18, 1, 30, tzinfo=dt.timezone(dt.timedelta(hours=8)))


def records(*lines, result="done", exit_status=None):
    """Journal records for one invocation: process lines, then systemd's end-of-run messages."""
    out = [(T0 + dt.timedelta(seconds=i), {"MESSAGE": line}) for i, line in enumerate(lines)]
    end = T0 + dt.timedelta(seconds=len(lines))
    if result == "failed":
        out.append((end, {"MESSAGE": f"x.service: Main process exited, code=exited, status={exit_status or 1}/FAILURE",
                          "USER_INVOCATION_ID": "i", "EXIT_STATUS": str(exit_status or 1)}))
        out.append((end, {"MESSAGE": "x.service: Failed with result 'exit-code'.", "USER_INVOCATION_ID": "i"}))
    out.append((end, {"MESSAGE": "Finished x.", "USER_INVOCATION_ID": "i", "JOB_RESULT": result}))
    return out


def by_job(runs):
    return {r.job: (r.level, r.message) for r in runs}


def test_service_index_warns_only_after_refresh_misses_journal_runs(monkeypatch, tmp_path):
    path = tmp_path / "usage.sqlite"
    monkeypatch.setenv("USAGE_DB", str(path))
    monkeypatch.setenv("USAGE_CONFIG", str(Path(usage.__file__).with_name("usage.toml")))
    indexed = dt.datetime.fromisoformat("2026-12-11T09:05:55+08:00")
    catchup = dt.datetime.fromisoformat("2026-12-13T09:30:17+08:00")
    with sqlite3.connect(path) as db:
        db.executescript(usage.SCHEMA)
        db.execute("INSERT INTO events (source, time) VALUES ('services', ?)",
                   (indexed.astimezone(dt.UTC).isoformat(timespec="microseconds"),))

    previous = ss.Run("daily-activities", "usage-build", indexed + dt.timedelta(hours=21), "ok")
    runs = [
        ss.Run("servicestatus", "servicestatus", indexed + dt.timedelta(hours=20), "ok"),
        previous,
        ss.Run("servicestatus", "servicestatus", catchup - dt.timedelta(minutes=17), "ok"),
    ]

    def service_rows(now, runs):
        return [row for row in ss.usage_coverage(now, runs) if row["job"] == "services"]

    assert service_rows(catchup - dt.timedelta(minutes=16), runs) == []
    refresh = ss.Run("daily-activities", "usage-build", catchup, "ok")
    now = catchup + dt.timedelta(minutes=1)
    assert service_rows(now, [*runs, ss.dataclasses.replace(refresh, level="fail")]) == []
    (row,) = service_rows(now, [*runs, refresh])
    assert row["level"] == "warn"
    assert next(ss.text_lines([row], 80, False)).endswith(
        "journalctl --user -u daily-activities -g 'usage-build|indexing services'"
    )
    with sqlite3.connect(path) as db:
        db.execute("UPDATE events SET time=?", (catchup.astimezone(dt.UTC).isoformat(timespec="microseconds"),))
    (row,) = service_rows(now, [*runs, refresh])
    assert row["level"] == "ok"


def test_active_timer_with_first_run_ahead_is_not_overdue(monkeypatch):
    now = T0.astimezone()
    started = (now - dt.timedelta(minutes=15)).strftime("%a %F %T %Z")
    next_run = (now + dt.timedelta(minutes=15)).strftime("%a %F %T %Z")
    output = (
        f"Id=phonesync-usage.timer\nLastTriggerUSec=\nActiveState=active\n"
        f"ActiveEnterTimestamp={started}\nNextElapseUSecRealtime={next_run}\n"
    )
    monkeypatch.setattr(ss.subprocess, "run", lambda *args, **kwargs: type("Result", (), {"stdout": output})())
    periods = {"phonesync-usage.service": 3 / 24}
    assert ss.overdue(periods, now) == []
    assert ss.overdue(periods, now + dt.timedelta(hours=1))[0]["message"] == "timer never ran"
    assert ss.discover()[1]["phonesync-usage.service"] == 3 / 24


def test_disconnected_phone_is_journal_only():
    runs = ss.parse_invocation("phonesync-usage", "phonesync-usage.sh", records(
        "phonesync-usage: idle app-usage: configured phone is not visible over USB",
    ))
    assert runs == []
    runs = ss.parse_invocation("phonesync-usage", "phonesync-usage.sh", records(
        "phonesync-usage: skip app-usage: ADB authorization required. Unlock the phone.",
    ))
    assert by_job(runs) == {
        "app-usage": ("warn", "skipped: ADB authorization required. Unlock the phone."),
    }


def test_plutonium_network_wait_does_not_mask_later_error():
    message = "ERROR NTFS-compatibility Unsafe Windows name: example?.docx"
    runs = ss.parse_invocation("sync-plutonium", "sync-plutonium.sh", records(
        "WAIT reason=network-metering-unknown timeout=30s",
        message,
        "END status=failed mode=apply",
        result="failed",
    ))
    assert by_job(runs) == {"sync-plutonium.sh": ("fail", message)}


def test_plutonium_windows_paths_are_all_shown_at_narrow_terminal_width():
    prefix = "ERROR NTFS-compatibility Unsafe Windows name or case collision: "
    folder = "/home/sanand/Documents/" + "deeply nested/" * 15
    details = [
        f"{prefix}{folder + 'Pricing '!r} -> {folder + 'Pricing'!r}",
        f"{prefix}{folder + 'metered?.txt'!r} -> {folder + 'metered_.txt'!r}",
    ]
    runs = ss.parse_invocation("sync-plutonium", "sync-plutonium.sh", records(
        *details,
        "ERROR NTFS-compatibility check failed",
        "END status=failed mode=apply",
        result="failed",
    ))
    assert by_job(runs) == {"sync-plutonium.sh": ("fail", "\n".join(details))}
    lines = list(ss.text_lines(ss.every_run(runs, T0), 80, False))
    assert len(lines) == len(details)
    assert all(line.endswith(detail) for line, detail in zip(lines, details))


def test_plutonium_partial_sync_reports_only_the_skipped_names():
    detail = "ERROR NTFS-compatibility Unsafe Windows name or case collision: 'a?' -> 'a_'"
    runs = ss.parse_invocation("sync-plutonium", "sync-plutonium.sh", records(
        detail,
        "SYNC group=documents status=ok",
        "ERROR Skipped 1 unsafe paths listed above; synced everything else",
        "END status=partial mode=apply",
        result="failed",
    ))
    assert by_job(runs) == {"sync-plutonium.sh": ("fail", detail)}


def test_wrapper_jobs_are_discovered_without_configuration():
    runs = ss.parse_invocation("daily-activities", "daily-activities", records(
        "2026-11-18T01:30:00+08:00 daily-activities: start brand-new-job: uv run new.py",
        "progress 1/2",
        "2026-11-18T01:30:01+08:00 daily-activities: ok brand-new-job (1s)",
        "2026-11-18T01:30:01+08:00 daily-activities: start backupgoogle: uv run backupgoogle.py",
        "chat: scanning 21 recently active spaces",
        "╭──── Traceback (most recent call last) ────╮",
        "│ /home/x.py:12 in main                     │",
        "╰───────────────────────────────────────────╯",
        "JSONDecodeError: Unterminated string starting at: line 1 column 80 (char 79)",
        "2026-11-18T01:30:02+08:00 daily-activities: failed backupgoogle exit=1 (57s)",
        "2026-11-18T01:30:02+08:00 daily-activities: skip hetznerbackup: metered or unknown connection",
        "2026-11-18T01:30:03+08:00 daily-activities: completed with 1 failed job(s)",
        result="failed",
    ))
    assert by_job(runs) == {
        "brand-new-job": ("ok", ""),
        "backupgoogle": ("fail", "JSONDecodeError: Unterminated string starting at: line 1 column 80 (char 79)"
                                 " (after: chat: scanning 21 recently active spaces)"),
        "hetznerbackup": ("warn", "skipped: metered or unknown connection"),
    }


def test_network_errors_are_transient_and_name_the_cause():
    runs = ss.parse_invocation("daily-activities", "daily-activities", records(
        "2026-11-01T03:47:00+08:00 daily-activities: start backupgoogle: x",
        "error[auth]: Authentication failed: Failed to get token: Connection failure: Hyper error: client error "
        "(Connect): dns error: failed to lookup address information",
        "Traceback (most recent call last):",
        '  File "/home/x.py", line 1, in <module>',
        "subprocess.CalledProcessError: Command 'gws' returned non-zero exit status 2.",
        "2026-11-01T03:47:01+08:00 daily-activities: failed backupgoogle exit=1 (1s)",
        "2026-11-01T03:47:01+08:00 daily-activities: start summarize: x",
        "ERROR 2026-11-02 Call.md: Error code: 429 - {'error':",
        "{'message': 'You have no credits remaining.'}}",
        "2026-11-01T03:47:02+08:00 daily-activities: failed summarize exit=1 (1s)",
        result="failed",
    ))
    level, message = by_job(runs)["backupgoogle"]
    assert level == "warn" and message.startswith("dns error · error[auth]: Authentication failed")
    assert by_job(runs)["summarize"] == (
        "fail", "ERROR 2026-11-02 Call.md: Error code: 429 - {'error': {'message': 'You have no credits remaining.'}}")


def test_single_command_service_uses_end_status_and_systemd_exit():
    skipped = ss.parse_invocation("sync", "sync.sh", records(
        "🟠 2026-11-18T12:03:46+08:00 SKIP reason=metered-network (override: X=1)",
        "🟠 2026-11-18T12:03:46+08:00 END status=skipped mode=apply",
    ))
    assert by_job(skipped) == {"sync.sh": ("warn", "skipped: metered-network")}
    silent = ss.parse_invocation("sync", "sync.sh", records("🟢 2026-11-01T06:00:29+05:30 START mode=apply",
                                                            result="failed", exit_status=3))
    assert by_job(silent) == {"sync.sh": ("fail", "code=exited, status=3/FAILURE · last log: START mode=apply")}
    sigterm = ss.parse_invocation("vlc", "vlc.sh", records("Terminated", result="failed", exit_status=143))
    assert by_job(sigterm) == {"vlc.sh": ("ok", "")}


def test_unfinished_invocation_reports_only_finished_jobs():
    recs = records("2026-11-18T01:30:00+08:00 w: start a: x", "2026-11-18T01:30:01+08:00 w: ok a (1s)",
                   "2026-11-18T01:30:01+08:00 w: start b: x")[:-1]  # no systemd end message yet
    assert by_job(ss.parse_invocation("w", "w", recs)) == {"a": ("ok", "")}


def test_same_failure_on_n_days_is_persistent_and_recovery_clears_it():
    def run(day, level="fail", message="JSONDecodeError: char 79"):
        return ss.Run("daily-activities", "backupgoogle", T0 + dt.timedelta(days=day), level, message)

    since = T0 + dt.timedelta(days=4)
    (row,) = ss.summarize([run(2), run(3), run(4)], since, persist_days=3)
    assert row["persistent"] and row["level"] == "fail"
    (row,) = ss.summarize([run(3), run(4, message="JSONDecodeError: char 80")], since, persist_days=3)
    assert not row["persistent"]  # digits are normalized, so this is the same failure on 2 days
    (row,) = ss.summarize([run(1), run(2), run(3, "ok", ""), run(4)], since, persist_days=3)
    assert not row["persistent"]


def test_lines_without_unit_metadata_are_reattached_by_syslog_identifier(monkeypatch):
    """journald can drop a stream's unit fields (e.g. across suspend); `-u` then misses the error lines."""
    t = lambda s: T0 + dt.timedelta(seconds=s)  # noqa: E731
    sd = {"USER_UNIT": "sync.service", "USER_INVOCATION_ID": "i"}
    by_unit = [(t(0), {**sd, "MESSAGE": "Starting sync..."}),
               (t(9), {**sd, "MESSAGE": "sync.service: Main process exited, code=exited, status=30/n/a", "EXIT_STATUS": "30"}),
               (t(9), {**sd, "MESSAGE": "sync.service: Failed with result 'exit-code'."})]
    orphans = [(t(5), {"SYSLOG_IDENTIFIER": "sync.sh", "MESSAGE": "🔴 2026-11-16T12:20:05+08:00 DETAIL rsync error: timeout (code 30)"}),
               (t(6), {"SYSLOG_IDENTIFIER": "sync.sh", "_SYSTEMD_USER_UNIT": "other.service", "MESSAGE": "ERROR unrelated"}),
               (t(99), {"SYSLOG_IDENTIFIER": "sync.sh", "MESSAGE": "ERROR from another run"})]
    queries = []

    def journal(args):
        queries.append(args)
        return iter(sorted(by_unit + orphans, key=lambda record: record[0]))

    monkeypatch.setattr(ss, "journal", journal)
    (run,) = ss.journal_runs({"sync.service": ("sync.sh", "sync.sh")}, T0, T0 + dt.timedelta(days=1))
    assert (run.level, run.message) == ("warn", "DETAIL rsync error: timeout (code 30)")
    (query,) = queries
    assert {"_SYSTEMD_USER_UNIT=sync.service", "USER_UNIT=sync.service", "SYSLOG_IDENTIFIER=sync.sh"} <= set(query)


def test_all_lists_every_run_in_window():
    runs = [ss.Run("s", "j", T0 + dt.timedelta(days=d), level) for d, level in [(0, "ok"), (1, "warn"), (2, "ok")]]
    assert [r["level"] for r in ss.every_run(runs, T0 + dt.timedelta(hours=1))] == ["warn", "ok"]
    (row,) = ss.summarize(runs, T0, persist_days=3)
    assert (row["level"], row["failed"], row["runs"]) == ("ok", 1, 3)  # a recovered failure is still counted


def test_sync_repo_skips_from_run_log(monkeypatch, tmp_path):
    log = tmp_path / "run.log"
    log.write_text(
        "🟢 2026-12-04T09:13:38+08:00 START mode=apply\n"
        "🟠 2026-12-04T09:16:54+08:00 REPO repo=old status=skipped reason=existing-files-differ\n"
        "🟢 2026-12-04T09:22:00+08:00 START mode=apply\n"
        "🟠 2026-12-04T09:25:14+08:00 REPO repo=scripts status=skipped reason=dirty-checkout\n"
        "🟠 2026-12-04T09:25:14+08:00 REPO repo=tools status=skipped reason=different-upstream graphene=origin/main plutonium=origin/xarm\n"
        "🟢 2026-12-04T09:25:14+08:00 PULLED repo=another commit=abc\n"
        "🟢 2026-12-04T09:25:16+08:00 END status=ok mode=apply\n"
        "🟢 2026-12-04T09:27:00+08:00 START mode=apply\n"
        "🟠 2026-12-04T09:28:00+08:00 REPO repo=future status=skipped reason=dirty-checkout\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(ss, "SYNC_LOG", log)
    latest_time = dt.datetime.fromisoformat("2026-12-04T09:25:14+08:00").astimezone()
    monkeypatch.setattr(ss, "journal_runs", lambda *args: [
        ss.Run("daily-activities", "backupgoogle", latest_time, "warn", "skipped: metered"),
    ])
    args = ["--no-ok", "--until", "2026-12-04T09:26:00+08:00"]
    runner = CliRunner()
    last = ss.fmt_time(latest_time)
    earlier = ss.fmt_time(dt.datetime.fromisoformat("2026-12-04T09:16:54+08:00").astimezone())
    expected = [
        f"🟡 {last:<33} daily-activities  backupgoogle  skipped: metered",
        f"🟠 {last:<33} sync-plutonium    repo=scripts  status=skipped reason=dirty-checkout",
        f"🟠 {last:<33} sync-plutonium    repo=tools    status=skipped reason=different-upstream graphene=origin/main plutonium=origin/xarm",
    ]
    latest = runner.invoke(ss.app, args)
    assert latest.exit_code == 0, latest.output
    assert latest.output.splitlines() == expected
    history = runner.invoke(ss.app, [*args, "--all"])
    assert history.exit_code == 0, history.output
    assert history.output.splitlines() == [
        f"🟠 {earlier:<33} sync-plutonium    repo=old      status=skipped reason=existing-files-differ",
        *expected,
    ]


def test_prompt_refresh_keeps_unread_alerts_and_skips_seen_or_ok(monkeypatch, tmp_path):
    monkeypatch.setattr(ss, "STATE_FILE", tmp_path / "seen.json")
    monkeypatch.setattr(ss, "SYNC_LOG", tmp_path / "missing.log")
    end = T0 + dt.timedelta(hours=1)
    runs = [ss.Run("example", "backup", end, "warn", "disk almost full"),
            ss.Run("example", "index", end, "ok")]
    monkeypatch.setattr(ss, "journal_runs", lambda *args: runs)
    runner = CliRunner()
    args = ["--refresh-prompt", "--until", (end + dt.timedelta(seconds=1)).isoformat()]
    reports = tmp_path / "alerts"

    def refresh():
        result = runner.invoke(ss.app, args)
        assert result.exit_code == 0, result.output
        assert not result.output
        return sorted(reports.glob("*.txt"))

    (first,) = refresh()
    assert "disk almost full" in first.read_text()
    assert "index" not in first.read_text()
    assert refresh() == [first]

    runs[0] = ss.Run("example", "backup", end, "fail", "disk full")
    previous, second = refresh()
    assert previous == first
    assert "disk full" in second.read_text()


def test_chatcli_backup_reports_only_actionable_diagnostics_in_job_status():
    runs = ss.parse_invocation("daily-activities", "daily-activities", records(
        "daily-activities: start chatcli-backup: uv run --script chatcli backup",
        "daily-activities: ok chatcli-backup (0s)",
        "daily-activities: start chatcli-backup: uv run --script chatcli backup",
        "warning[elsewhere]: This is outside the job's status protocol.",
        "warning[chatcli-backup]: uuid Check the update date in Undated.md before replacing the Markdown.",
        "daily-activities: ok chatcli-backup (0s)",
        "daily-activities: start chatcli-backup: uv run --script chatcli backup",
        "error[chatcli-backup]: uuid Snapshot identity or sidecar hash mismatch",
        "daily-activities: failed chatcli-backup exit=1 (0s)",
        result="failed",
    ))
    assert [(run.level, run.message) for run in runs] == [
        ("ok", ""),
        ("warn", "uuid Check the update date in Undated.md before replacing the Markdown."),
        ("fail", "error[chatcli-backup]: uuid Snapshot identity or sidecar hash mismatch"),
    ]

def test_mail_archive_password_warning_is_actionable():
    runs = ss.parse_invocation("daily-activities", "daily-activities", records(
        "2026-11-18T01:30:00+08:00 daily-activities: start mail-archive: uv run --script mail-archive",
        "warning[mail-archive]: 3 PDFs need password/decryption; 2 messages need review. See private run log.",
        "2026-11-18T01:30:01+08:00 daily-activities: ok mail-archive (1s)",
    ))
    assert by_job(runs) == {"mail-archive": ("warn", "3 PDFs need password/decryption; 2 messages need review. See private run log.")}


def test_actionable_sync_repo_skips(monkeypatch, tmp_path):
    log = tmp_path / "run.log"
    log.write_text(
        "🟢 2026-12-14T17:00:00+08:00 START mode=apply\n"
        "🟡 2026-12-14T17:00:01+08:00 good                      Syncing\n"
        "🟠 2026-12-14T17:00:02+08:00 scripts                   Graphene: uncommitted changes. git -C ~/code/scripts status\n"
        "🟠 2026-12-14T17:00:03+08:00 NTFS-safe-name from=~/a  b to=C:/a  b\n"
        "🔴 2026-12-14T17:00:04+08:00 ERROR GitHub check failed. Run gh auth status\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(ss, "SYNC_LOG", log)
    start = dt.datetime.fromisoformat("2026-12-14T16:59:00+08:00")
    end = dt.datetime.fromisoformat("2026-12-14T17:01:00+08:00")
    runs = ss.sync_repo_skips(start, end, False)
    assert [(r.job, r.message) for r in runs] == [
        ("scripts", "Graphene: uncommitted changes. git -C ~/code/scripts status")
    ]
