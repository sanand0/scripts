"""Offline regression tests for accept-invites (no live Google API calls)."""
from __future__ import annotations

import base64
import importlib.machinery
import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from typer.testing import CliRunner


def load_module():
    path = Path(__file__).resolve().parent.parent / "accept-invites"
    loader = importlib.machinery.SourceFileLoader("accept_invites", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    loader.exec_module(mod)
    return mod


M = load_module()
WORK = M.WORK
ROOT = M.ROOT


def make_mail(subject: str, sender: str, recipient: str, ics: str | None = None) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = f"Anand <{sender}>"
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content("Calendar notification")
    if ics is not None:
        msg.add_attachment(ics.encode("utf-8"), maintype="text", subtype="calendar", filename="invite.ics")
    return msg


def raw_mail(subject: str, sender: str, recipient: str, ics: str | None = None) -> dict:
    raw = base64.urlsafe_b64encode(make_mail(subject, sender, recipient, ics).as_bytes()).decode("ascii")
    return {"raw": raw}


def make_ics(
    uid: str,
    *,
    method: str = "REQUEST",
    status: str = "CONFIRMED",
    recurrence_id: str | None = None,
    alarm_uid: str | None = None,
) -> str:
    lines = [
        "BEGIN:VCALENDAR",
        f"METHOD:{method}",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"STATUS:{status}",
    ]
    if recurrence_id:
        lines.append(recurrence_id)
    if alarm_uid:
        lines.extend(["BEGIN:VALARM", f"UID:{alarm_uid}", "STATUS:CANCELLED", "END:VALARM"])
    lines.extend(["SUMMARY:Test Event", "END:VEVENT", "END:VCALENDAR"])
    return "\r\n".join(lines) + "\r\n"


class FakeGoogle:
    """In-memory stub for gws() and paged() supporting Calendar + Gmail endpoints."""

    def __init__(self) -> None:
        self.events: dict[str, list[dict]] = {"work": [], "root": []}
        self.instances: dict[tuple[str, str], list[dict]] = {}
        self.messages: dict[str, dict[str, dict]] = {"work": {}, "root": {}}
        self.calls: list[tuple[str, tuple[str, ...], dict, dict]] = []
        self.trashed: dict[str, list[str]] = {"work": [], "root": []}
        self.patched: list[tuple[str, str, dict]] = []
        self.imported: list[tuple[str, dict]] = []

    def add_mail(
        self,
        account: str,
        mid: str,
        subject: str,
        sender: str,
        recipient: str,
        ics: str | None = None,
        *,
        internal_date: datetime | None = None,
    ) -> None:
        self.messages[account][mid] = {
            "id": mid,
            "subject": subject,
            "from": f"Anand <{sender}>",
            "to": recipient,
            "raw": raw_mail(subject, sender, recipient, ics)["raw"],
            "internalDate": str(int(internal_date.timestamp() * 1000)) if internal_date else None,
        }

    def _parse_args(self, args: tuple[str, ...]) -> tuple[tuple[str, ...], dict, dict]:
        cmd: list[str] = []
        params, body = {}, {}
        i = 0
        while i < len(args):
            if args[i] == "--params":
                params = json.loads(args[i + 1])
                i += 2
            elif args[i] == "--json":
                body = json.loads(args[i + 1])
                i += 2
            else:
                cmd.append(args[i])
                i += 1
        return tuple(cmd), params, body

    def paged(self, account: str, *args: str) -> list[dict]:
        cmd, params, body = self._parse_args(args)
        self.calls.append((account, cmd, params, body))
        if cmd == ("calendar", "events", "list"):
            items = list(self.events[account])
            if "iCalUID" in params:
                items = [e for e in items if e.get("iCalUID") == params["iCalUID"]]
            if not params.get("showDeleted", False):
                items = [e for e in items if e.get("status") != "cancelled"]
            if not params.get("showHiddenInvitations", False):
                items = [e for e in items if not e.get("_hidden")]
            return items
        if cmd == ("calendar", "events", "instances"):
            return list(self.instances.get((account, params["eventId"]), []))
        if cmd == ("gmail", "users", "messages", "list"):
            q = params.get("q", "")
            ids = []
            for mid, m in self.messages[account].items():
                if mid in self.trashed[account]:
                    continue
                if (
                    'subject:"Accepted"' in q and "accepted" in m["subject"].lower()
                ) or (
                    'subject:"Invitation"' in q
                    and any(k in m["subject"].lower() for k in ("invitation", "cancelled event", "canceled event"))
                ):
                    ids.append({"id": mid})
            return ids
        raise AssertionError(f"Unexpected paged call: {account} {cmd}")

    def gws(self, account: str, *args: str) -> object:
        cmd, params, body = self._parse_args(args)
        self.calls.append((account, cmd, params, body))
        if cmd == ("gmail", "users", "getProfile"):
            return {"emailAddress": M.ACCOUNTS[account][0]}
        if cmd == ("gmail", "users", "messages", "get"):
            m = self.messages[account][params["id"]]
            if params.get("format") == "metadata":
                return {
                    "payload": {
                        "headers": [
                            {"name": "From", "value": m["from"]},
                            {"name": "To", "value": m["to"]},
                            {"name": "Subject", "value": m["subject"]},
                        ]
                    }
                }
            payload = {"raw": m["raw"]}
            if m.get("internalDate"):
                payload["internalDate"] = m["internalDate"]
            return payload
        if cmd == ("gmail", "users", "messages", "batchModify"):
            self.trashed[account].extend(body["ids"])
            return {}
        if cmd == ("calendar", "events", "patch"):
            self.patched.append((account, params["eventId"], params, body))
            for e in self.events[account]:
                if e["id"] == params["eventId"]:
                    for upd in body.get("attendees", []):
                        for att in e.get("attendees", []):
                            if att["email"].lower() == upd["email"].lower():
                                att["responseStatus"] = upd["responseStatus"]
            return {}
        if cmd == ("calendar", "events", "get"):
            for e in self.events[account]:
                if e["id"] == params["eventId"]:
                    return e
            raise RuntimeError("not found")
        if cmd == ("calendar", "events", "import"):
            self.imported.append((account, body))
            copied = {"id": f"imp_{len(self.imported)}", "status": "confirmed", **body}
            self.events[account].append(copied)
            return copied
        raise AssertionError(f"Unexpected gws call: {account} {cmd}")


@pytest.fixture
def env(monkeypatch, tmp_path):
    fake = FakeGoogle()
    monkeypatch.setattr(M, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(M, "gws", fake.gws)
    monkeypatch.setattr(M, "paged", fake.paged)
    return fake


def test_parse_ics_valarm_and_windows_tz():
    ics = make_ics(
        "uid-1@google.com",
        recurrence_id='RECURRENCE-ID;TZID="India Standard Time":20261215T110000',
        alarm_uid="alarm-should-be-ignored",
    )
    info = M.parse_ics(make_mail("Updated invitation: Sync", WORK, ROOT, ics))
    assert info.uid == "uid-1@google.com"
    assert info.cancelled is False
    assert info.error is None
    assert info.instance == datetime(2026, 12, 15, 11, 0, tzinfo=ZoneInfo("Asia/Kolkata"))


def test_parse_ics_unknown_tz_returns_error_not_crash():
    ics = make_ics("uid-2@google.com", recurrence_id="RECURRENCE-ID;TZID=Mars/Olympus:20261215T110000")
    info = M.parse_ics(make_mail("Updated invitation: Mars", WORK, ROOT, ics))
    assert info.uid == "uid-2@google.com"
    assert info.error is not None


def test_parse_ics_method_cancel():
    ics = make_ics("uid-3@google.com", method="CANCEL")
    info = M.parse_ics(make_mail("Updated invitation: Gone", WORK, ROOT, ics))
    assert info.cancelled is True


def test_recurring_series_with_detached_instance_does_not_collide(env):
    """Regression: Dinner updated invitation when one occurrence was moved."""
    uid = "dinner-series@google.com"
    env.events["root"] = [
        {
            "id": "dinner-series",
            "iCalUID": uid,
            "summary": "Dinner",
            "status": "confirmed",
            "organizer": {"email": WORK},
            "attendees": [{"email": WORK, "responseStatus": "accepted"}, {"email": ROOT, "responseStatus": "accepted"}],
        },
        {
            "id": "dinner-series_20270108T110000Z",
            "iCalUID": uid,
            "recurringEventId": "dinner-series",
            "originalStartTime": {"dateTime": "2027-01-08T19:00:00+08:00"},
            "summary": "Dinner",
            "status": "confirmed",
            "organizer": {"email": WORK},
            "attendees": [{"email": WORK, "responseStatus": "accepted"}, {"email": ROOT, "responseStatus": "accepted"}],
        },
    ]
    env.add_mail("root", "m1", "Updated invitation: Dinner @ Daily", WORK, ROOT, make_ics(uid))

    res = M.reconcile(dry_run=False, poll_seconds=0)
    assert res["ok"] is True
    assert res["skipped"] == []
    assert env.trashed["root"] == ["m1"]


def test_stale_updated_invitation_for_cancelled_event_is_trashed(env):
    """Regression: 8 hours sleep updated invitations left behind after event deletion."""
    uid = "sleep-cancelled@google.com"
    cancelled_event = {
        "id": "sleep-cancelled",
        "iCalUID": uid,
        "summary": "8 hours sleep",
        "status": "cancelled",
        "organizer": {"email": WORK},
        "attendees": [{"email": WORK, "responseStatus": "accepted"}, {"email": ROOT, "responseStatus": "accepted"}],
    }
    env.events["root"] = [cancelled_event]
    env.events["work"] = [dict(cancelled_event)]
    env.add_mail("root", "m1", "Updated invitation: 8 hours sleep (1)", WORK, ROOT, make_ics(uid))
    env.add_mail("root", "m2", "Updated invitation: 8 hours sleep (2)", WORK, ROOT, make_ics(uid))

    res = M.reconcile(dry_run=False, poll_seconds=0)
    assert res["ok"] is True
    assert res["obsolete_invites"] == 2
    assert sorted(env.trashed["root"]) == ["m1", "m2"]


def test_with_note_and_truncated_recurring_instance_is_trashed(env):
    """Regression: 'Updated invitation with note:' for an occurrence removed by series split."""
    uid = "innovation-series@google.com"
    master = {
        "id": "innovation-series",
        "iCalUID": uid,
        "summary": "Innovation Team Meeting",
        "status": "confirmed",
        "organizer": {"email": WORK},
        "attendees": [{"email": WORK, "responseStatus": "accepted"}, {"email": ROOT, "responseStatus": "accepted"}],
    }
    env.events["root"] = [master]
    env.events["work"] = [dict(master)]
    env.instances[("root", "innovation-series")] = []
    env.instances[("work", "innovation-series")] = []
    ics = make_ics(uid, recurrence_id="RECURRENCE-ID;TZID=Asia/Kolkata:20261215T110000")
    env.add_mail("root", "m-note", "Updated invitation with note: Innovation Team Meeting", WORK, ROOT, ics)

    res = M.reconcile(dry_run=False, poll_seconds=0)
    assert res["ok"] is True
    assert res["obsolete_invites"] == 1
    assert env.trashed["root"] == ["m-note"]


def test_hidden_invitation_is_found_and_accepted(env):
    """Regression: lookup_uid must pass showHiddenInvitations=True."""
    uid = "hidden-third-party@google.com"
    env.events["root"] = [
        {
            "id": "hidden-1",
            "iCalUID": uid,
            "summary": "External Sync",
            "status": "confirmed",
            "_hidden": True,
            "organizer": {"email": "alice@example.com"},
            "attendees": [{"email": ROOT, "responseStatus": "needsAction"}],
        }
    ]
    env.add_mail("root", "m-hid", "Invitation: External Sync", WORK, ROOT, make_ics(uid))

    res = M.reconcile(dry_run=False, poll_seconds=0)
    assert res["ok"] is True
    assert res["accepted"] == 1
    assert env.imported == []
    assert env.trashed["root"] == ["m-hid"]


def test_restore_deleted_recipient_copy_when_organizer_still_active(env):
    """Deleted recipient copy with live organizer event must restore, NOT treat as cancelled."""
    uid = "restore-me@google.com"
    env.events["root"] = [{"id": "r1", "iCalUID": uid, "status": "cancelled", "organizer": {"email": WORK}, "attendees": []}]
    env.events["work"] = [
        {
            "id": "w1",
            "iCalUID": uid,
            "summary": "1:1",
            "status": "confirmed",
            "start": {"dateTime": "2027-01-10T10:00:00+08:00"},
            "end": {"dateTime": "2027-01-10T10:30:00+08:00"},
            "organizer": {"email": WORK},
            "attendees": [{"email": WORK, "responseStatus": "accepted"}, {"email": ROOT, "responseStatus": "needsAction"}],
        }
    ]
    env.add_mail("root", "m-res1", "Invitation: 1:1", WORK, ROOT, make_ics(uid))
    env.add_mail("root", "m-res2", "Updated invitation: 1:1", WORK, ROOT, make_ics(uid))

    res = M.reconcile(dry_run=False, poll_seconds=0)
    assert res["ok"] is True
    assert res["restored"] == 1
    assert len(env.imported) == 1
    assert sorted(env.trashed["root"]) == ["m-res1", "m-res2"]


def test_unknown_uid_in_both_calendars_stays_unprocessed(env):
    env.add_mail("root", "m-unk", "Invitation: Ghost", WORK, ROOT, make_ics("ghost@google.com"))
    res = M.reconcile(dry_run=False, poll_seconds=0)
    assert res["ok"] is False
    assert len(res["skipped"]) == 1
    assert env.trashed["root"] == []


def test_incremental_cursor_saved_and_used_on_next_run(env):
    res1 = M.reconcile(dry_run=True, poll_seconds=0)
    assert res1["full_scan"] is True
    assert not M.state_path().exists()

    res2 = M.reconcile(dry_run=False, poll_seconds=0)
    assert res2["full_scan"] is True
    assert M.state_path().exists()

    env.calls.clear()
    res3 = M.reconcile(dry_run=False, poll_seconds=0)
    assert res3["full_scan"] is False
    cal_calls = [p for _, cmd, p, _ in env.calls if cmd == ("calendar", "events", "list") and "q" in p]
    assert len(cal_calls) == 2
    assert all("updatedMin" in p for p in cal_calls)

    env.calls.clear()
    res4 = M.reconcile(dry_run=False, poll_seconds=0, full=True)
    assert res4["full_scan"] is True
    cal_calls = [p for _, cmd, p, _ in env.calls if cmd == ("calendar", "events", "list") and "q" in p]
    assert all("updatedMin" not in p for p in cal_calls)


def test_acceptance_emails_use_metadata_and_with_note(env):
    env.add_mail("work", "a1", "Accepted with note: Sync", ROOT, WORK)
    res = M.reconcile(dry_run=False, poll_seconds=0)
    assert res["trashed_acceptances"] == 1
    assert env.trashed["work"] == ["a1"]
    get_calls = [p for _, cmd, p, _ in env.calls if cmd == ("gmail", "users", "messages", "get")]
    assert get_calls and all(p["format"] == "metadata" for p in get_calls)


def test_cli_help_and_json_format(env):
    runner = CliRunner()
    help_res = runner.invoke(M.app, ["--help"])
    assert help_res.exit_code == 0
    assert "Examples:" in help_res.output

    json_res = runner.invoke(M.app, ["--dry-run", "--format", "json"])
    assert json_res.exit_code == 0
    payload = json.loads(json_res.stdout)
    assert payload["ok"] is True and payload["dry_run"] is True


def test_gmail_queries_have_balanced_braces_and_ics_filter(env):
    M.reconcile(dry_run=True, poll_seconds=0)
    queries = [p["q"] for _, cmd, p, _ in env.calls if cmd == ("gmail", "users", "messages", "list")]
    assert len(queries) == 4
    for q in queries:
        assert q.count("{") == 1 and q.count("}") == 1, f"Unbalanced braces in query: {q}"
        assert "filename:ics" in q


def test_send_updates_none_for_own_accounts_and_all_for_third_party(env, monkeypatch):
    sleeps: list[int] = []
    monkeypatch.setattr(M.time, "sleep", sleeps.append)
    env.events["root"] = [
        {
            "id": "own-1",
            "iCalUID": "own-1@google.com",
            "summary": "Own Invite",
            "status": "confirmed",
            "organizer": {"email": WORK},
            "attendees": [{"email": WORK, "responseStatus": "accepted"}, {"email": ROOT, "responseStatus": "needsAction"}],
        }
    ]
    res = M.reconcile(dry_run=False, poll_seconds=3)
    assert res["accepted"] == 1
    assert len(env.patched) == 1
    assert env.patched[0][2]["sendUpdates"] == "none"
    assert sleeps == []  # No acceptance-mail polling when sendUpdates=none

    env.patched.clear()
    env.events["root"] = [
        {
            "id": "ext-1",
            "iCalUID": "ext-1@google.com",
            "summary": "Third Party",
            "status": "confirmed",
            "organizer": {"email": "alice@example.com"},
            "attendees": [{"email": WORK, "responseStatus": "accepted"}, {"email": ROOT, "responseStatus": "needsAction"}],
        }
    ]
    res2 = M.reconcile(dry_run=False, poll_seconds=3, full=True)
    assert res2["accepted"] == 1
    assert env.patched[0][2]["sendUpdates"] == "all"
    assert len(sleeps) == 3


def test_third_party_event_auto_accepted_only_when_other_accepted_and_self_pending(env):
    future_end = {"dateTime": (datetime.now(UTC) + timedelta(days=2)).isoformat()}
    past_end = {"dateTime": (datetime.now(UTC) - timedelta(days=30)).isoformat()}
    env.events["root"] = [
        {
            "id": "tp-accepted-future",
            "summary": "Accepted by Work (future)",
            "status": "confirmed",
            "end": future_end,
            "organizer": {"email": "alice@example.com"},
            "attendees": [{"email": WORK, "responseStatus": "accepted"}, {"email": ROOT, "responseStatus": "needsAction"}],
        },
        {
            "id": "tp-accepted-past",
            "summary": "Accepted by Work (past)",
            "status": "confirmed",
            "end": past_end,
            "organizer": {"email": "alice@example.com"},
            "attendees": [{"email": WORK, "responseStatus": "accepted"}, {"email": ROOT, "responseStatus": "needsAction"}],
        },
        {
            "id": "tp-self-declined",
            "summary": "Explicitly Declined on Root",
            "status": "confirmed",
            "end": future_end,
            "organizer": {"email": "alice@example.com"},
            "attendees": [{"email": WORK, "responseStatus": "accepted"}, {"email": ROOT, "responseStatus": "declined"}],
        },
        {
            "id": "tp-self-tentative",
            "summary": "Explicitly Tentative on Root",
            "status": "confirmed",
            "end": future_end,
            "organizer": {"email": "alice@example.com"},
            "attendees": [{"email": WORK, "responseStatus": "accepted"}, {"email": ROOT, "responseStatus": "tentative"}],
        },
        {
            "id": "own-organized-declined",
            "summary": "Self Organized Declined",
            "status": "confirmed",
            "end": future_end,
            "organizer": {"email": ROOT},
            "attendees": [{"email": WORK, "responseStatus": "accepted"}, {"email": ROOT, "responseStatus": "declined"}],
        },
        {
            "id": "tp-pending",
            "summary": "Pending on Work",
            "status": "confirmed",
            "end": future_end,
            "organizer": {"email": "bob@example.com"},
            "attendees": [{"email": WORK, "responseStatus": "needsAction"}, {"email": ROOT, "responseStatus": "needsAction"}],
        },
        {
            "id": "tp-declined",
            "summary": "Declined by Work",
            "status": "confirmed",
            "end": future_end,
            "organizer": {"email": "carol@example.com"},
            "attendees": [{"email": WORK, "responseStatus": "declined"}, {"email": ROOT, "responseStatus": "needsAction"}],
        },
    ]
    res = M.reconcile(dry_run=False, poll_seconds=0)
    assert res["accepted"] == 2
    by_id = {eid: params["sendUpdates"] for _, eid, params, _ in env.patched}
    assert by_id == {"tp-accepted-future": "all", "tp-accepted-past": "none"}


def test_purged_tombstones_over_30_days_auto_trashed_recent_kept(env):
    now = datetime.now(UTC)
    env.add_mail(
        "root", "m-old", "Updated invitation: Ancient", WORK, ROOT,
        make_ics("ancient@google.com"), internal_date=now - timedelta(days=35),
    )
    env.add_mail(
        "root", "m-recent", "Updated invitation: Recent", WORK, ROOT,
        make_ics("recent@google.com"), internal_date=now - timedelta(days=5),
    )
    # Also ensure Date header fallback works when internalDate is absent
    msg = make_mail("Invitation: Old Header", WORK, ROOT, make_ics("old-hdr@google.com"))
    msg["Date"] = format_datetime(now - timedelta(days=40))
    env.messages["root"]["m-hdr"] = {
        "id": "m-hdr",
        "subject": "Invitation: Old Header",
        "from": f"Anand <{WORK}>",
        "to": ROOT,
        "raw": base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii"),
    }

    res = M.reconcile(dry_run=False, poll_seconds=0)
    assert res["ok"] is False
    assert res["obsolete_invites"] == 2
    assert sorted(env.trashed["root"]) == ["m-hdr", "m-old"]
    assert len(res["skipped"]) == 1 and "m-recent" in res["skipped"][0]


def test_observability_logs_and_fail_on_unprocessed_exit_code(env):
    runner = CliRunner()
    ok_res = runner.invoke(M.app, ["--dry-run", "--fail-on-unprocessed"])
    assert ok_res.exit_code == 0
    latest = json.loads((M.CACHE_DIR / "latest.json").read_text())
    assert latest["status"] == "ok" and latest["script"] == "accept-invites"
    jsonl_files = list(M.CACHE_DIR.glob("*-runs.jsonl"))
    assert len(jsonl_files) == 1
    events = [json.loads(line)["event"] for line in jsonl_files[0].read_text().splitlines()]
    assert {"run_start", "span_start", "span_end", "run_finish"} <= set(events)

    env.add_mail("root", "m-stuck", "Invitation: Stuck", WORK, ROOT, make_ics("stuck@google.com"), internal_date=datetime.now(UTC))
    soft = runner.invoke(M.app, ["--dry-run"])
    assert soft.exit_code == 0
    strict = runner.invoke(M.app, ["--dry-run", "--fail-on-unprocessed"])
    assert strict.exit_code == 2
    latest_warn = json.loads((M.CACHE_DIR / "latest.json").read_text())
    assert latest_warn["status"] == "warn" and len(latest_warn["skipped"]) == 1
