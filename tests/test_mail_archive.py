"""Regression tests use generated data only."""
import email.message
import importlib.machinery
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
from pypdf import PdfReader, PdfWriter

loader = importlib.machinery.SourceFileLoader("archive", str(Path(__file__).resolve().parent.parent / "mail-archive"))
spec = importlib.util.spec_from_loader(loader.name, loader)
m = importlib.util.module_from_spec(spec)
loader.exec_module(m)

def pdf(password=None):
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    if password:
        writer.encrypt(password, algorithm="AES-256")
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()

def message(data, name="statement.pdf", sender="test@example.com"):
    msg = email.message.EmailMessage()
    msg["From"] = sender
    msg["Subject"] = "Payslip for period 202611"
    msg["Date"] = "Thu, 26 Nov 2026 09:00:00 +0800"
    msg.set_content("Test")
    msg.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    return msg.as_bytes()

class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.rule = dict(senders=["test@example.com"], subject="Payslip", destination="Payslips", filename="{month}.pdf", action="archive")

    def tearDown(self):
        self.tmp.cleanup()

    def test_flat_config_defaults_and_account_filter(self):
        cfg = self.root / "rules.yaml"
        cfg.write_text("""
root: /tmp
accounts:
  a@example.com: {config_dir: a}
  b@example.com: {config_dir: b}
defaults:
  action: keep
  exclude: draft
rules:
  - name: shared
    senders: [test@example.com]
    archive_match: '^manual[.]pdf$'
    destination: shared
  - name: specific
    accounts: [a@example.com]
    senders: [test@example.com]
    action: archive
    destination: specific
    exclude: null
""")
        loaded = m.load_config(cfg)
        a, b = loaded["accounts"].values()
        self.assertEqual([r["name"] for r in a["rules"]], ["shared", "specific"])
        self.assertEqual([r["name"] for r in b["rules"]], ["shared"])
        self.assertEqual(a["rules"][0]["exclude"], "draft")
        self.assertIsNone(a["rules"][1]["exclude"])
        self.assertEqual(a["rules"][1]["action"], "archive")
        (self.root / "manual.pdf").write_bytes(pdf("secret"))
        self.assertEqual(list(m.archive_passwords(self.root, loaded, False))[0]["rule"], "shared")
        cfg.write_text(cfg.read_text().replace("accounts: [a@example.com]", "accounts: [unknown@example.com]"))
        with self.assertRaises(ValueError):
            m.load_config(cfg)

    def test_legacy_config_unchanged(self):
        import yaml
        cfg = self.root / "legacy.yaml"
        original = dict(root=str(self.root), accounts={"a@example.com": dict(config_dir="a", rules=[dict(self.rule, name="legacy")])})
        cfg.write_text(yaml.safe_dump(original))
        self.assertEqual(m.load_config(cfg), original)

    def test_infer_extension_automatically(self):
        raw = message(pdf(), name="agreement")
        rule = dict(self.rule, include=r"^agreement[.]pdf$")
        result = m.process(self.root, raw, 0, rule, {}, True)
        self.assertEqual(result["files"][0]["original"], "agreement.pdf")
        self.assertEqual(m.process(self.root, raw, 0, dict(rule, infer_extension=False), {}, False)["status"], "review")

    def test_indexed_backfill_dry_apply_and_repeat(self):
        import sqlite3
        from argparse import Namespace
        from contextlib import redirect_stdout, redirect_stderr
        from unittest.mock import patch
        archive = self.root / "mail"
        archive.mkdir()
        index = archive / "index.sqlite"
        raw = message(pdf())
        (archive / "test.mbox").write_bytes(raw)
        with sqlite3.connect(index) as db:
            db.execute("CREATE TABLE sources(id,path,status)")
            db.execute("INSERT INTO sources VALUES(1,'test.mbox','complete')")
            db.execute("CREATE TABLE messages(id,source_id,date_utc,sender,subject,byte_offset,byte_length)")
            db.execute("INSERT INTO messages VALUES(1,1,'2026-11-26','test@example.com','Payslip for period 202611',0,?)", (len(raw),))
        cfg = dict(accounts={"a@example.com": dict(archives=["test.mbox"], rules=[dict(self.rule, name="test")])})
        args = Namespace(mail_index=index, account=None, rule=None, apply=False, all=True, days=14,
                         limit=None, quiet=True, passwords_only=False, format="jsonl")
        with patch.object(m, "STATE", self.root / "cache"), redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
            self.assertEqual(m.backfill_index(self.root, cfg, args), 0)
            self.assertIn("would_save", out.getvalue())
            self.assertFalse((self.root / "Payslips").exists())
            args.apply = True
            self.assertEqual(m.backfill_index(self.root, cfg, args), 0)
            self.assertEqual(m.backfill_index(self.root, cfg, args), 0)
            self.assertIn('"cached": 1', out.getvalue())
            (self.root / "Payslips/2026-11.pdf").unlink()
            self.assertEqual(m.backfill_index(self.root, cfg, args), 0)
        self.assertEqual((self.root / "Payslips/2026-11.pdf").read_bytes(), pdf())
        self.assertEqual((archive / "test.mbox").read_bytes(), raw)

    def test_email_dedup_across_transport_headers(self):
        msg = email.message.EmailMessage()
        msg["From"] = "test@example.com"
        msg["Subject"] = "Claim"
        msg["Message-ID"] = "<claim@example.com>"
        msg.set_content("Approved")
        rule = dict(self.rule, subject="Claim", mode="email", filename="{date} {filename}")
        first = m.process(self.root, msg.as_bytes(), 0, rule, {}, True)
        self.assertEqual(first["files"][0]["status"], "saved")
        msg["Received"] = "different transport header"
        second = m.process(self.root, msg.as_bytes(), 0, rule, m.index_files(self.root), True)
        self.assertEqual(second["files"][0]["status"], "duplicate")
        msg.set_content("Rejected")
        third = m.process(self.root, msg.as_bytes(), 0, rule, m.index_files(self.root), True)
        self.assertEqual(third["files"][0]["status"], "saved")

    def test_default_local_match(self):
        self.assertTrue(m.matches(m.local_match({"destination": "Expenses/{year}/Example"}), "Expenses/2026/Example/a.pdf"))
        self.assertIsNone(m.local_match({"destination": "Claims", "mode": "email"}))
        self.assertEqual(m.local_match({"destination": "Folder", "archive_match": "^other$"}), "^other$")

    def test_validate_invalid_rule(self):
        for change in ({"subject": "["}, {"naming": "typo"}, {"typo": 1}, {"senders": "test@example.com"}, {"destination": ""}):
            with self.assertRaises(ValueError):
                m.validate_rule(dict(self.rule, name="test", **change) if not self.rule.keys() & change.keys()
                                else {**self.rule, "name": "test", **change})

    def test_label_uses_exact_custom_name_and_verifies(self):
        from unittest.mock import Mock
        g = object.__new__(m.Gmail)
        g.archived_label = None
        g.call = Mock(side_effect=[
            {"labels": [{"id": "ARCHIVED", "name": "ARCHIVED"}]},
            {"id": "Label_1"},
            {},
            {"messages": [{"id": "a"}]},
        ])
        self.assertEqual(g.label_archived(["a", "b"]), {"a"})
        self.assertEqual(g.call.call_args_list[1].args[2], {"name": "mail-archived"})
        self.assertEqual(g.call.call_args_list[2].args[2], {"ids": ["a", "b"], "addLabelIds": ["Label_1"]})

    def test_label_existing_requires_real_files_and_complete_match(self):
        path = self.root / "saved.pdf"
        path.write_bytes(pdf())
        record = dict(status="duplicate", path=path.name, sha256=m.file_sha(path))
        row = dict(status="planned", files=[record])
        self.assertTrue(m.existing_documents(self.root, row))
        self.assertFalse(m.existing_documents(self.root, dict(row, status="review")))
        self.assertFalse(m.existing_documents(self.root, dict(row, files=[record, dict(record, status="would_save")])))
        path.write_bytes(b"changed")
        self.assertFalse(m.existing_documents(self.root, row))

    def test_aes_zip_success_wrong_password_and_original_retention(self):
        import pyzipper
        buf = io.BytesIO()
        with pyzipper.AESZipFile(buf, "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as z:
            z.setpassword(b"secret")
            z.writestr("certificate.pdf", pdf())
        raw = buf.getvalue()
        self.assertEqual(m.zip_document(raw, ("wrong",))[0], "incorrect_password")
        self.assertEqual(m.zip_document(raw, None)[0], "password_required")
        self.assertEqual(m.zip_document(raw, ("wrong", "secret"))[1], ("certificate.pdf", pdf()))
        rule = dict(self.rule, name="TDS", include=r"\.zip$", filename="{date} {filename}", password="wrong")
        wrong = m.process(self.root, message(raw, name="certificate.zip"), 0, rule, {}, True)
        self.assertEqual(wrong["status"], "review")
        self.assertTrue((self.root / wrong["files"][0]["path"]).is_file())
        result = m.process(self.root, message(raw, name="certificate.zip"), 0,
                           dict(rule, password="secret"), m.index_files(self.root), True)
        self.assertEqual(result["status"], "verified")
        self.assertTrue((self.root / result["files"][0]["path"]).suffix == ".pdf")
        self.assertFalse(list(self.root.rglob("*.zip")))

    def test_zip_multi_and_traversal_are_not_extracted(self):
        import zipfile
        for names in [["a.pdf", "b.pdf"], ["../a.pdf"], ["a.exe"]]:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                for name in names:
                    z.writestr(name, pdf())
            self.assertEqual(m.zip_document(buf.getvalue(), None), ("zip_review", None))

    def test_file_cache_detects_change_and_removal(self):
        from unittest.mock import patch
        path = self.root / "a.pdf"
        path.write_bytes(pdf())
        with patch.object(m, "STATE", self.root / "state"), m.open_state() as db:
            hashes = m.index_files(self.root, db)
            with patch.object(m, "file_sha", side_effect=AssertionError("unchanged file rehashed")):
                self.assertEqual(m.index_files(self.root, db), hashes)
            path.write_bytes(b"different")
            self.assertNotEqual(m.index_files(self.root, db), hashes)
            path.unlink()
            self.assertEqual(m.index_files(self.root, db), {})

    def test_message_cache_requires_files_and_same_policy(self):
        from unittest.mock import patch
        path = self.root / "a.pdf"
        path.write_bytes(pdf())
        with patch.object(m, "STATE", self.root / "state"), m.open_state() as db:
            hashes = m.index_files(self.root, db)
            result = dict(status="verified", files=[dict(sha256=m.file_sha(path))])
            m.remember_message(db, self.root, "a", "123", "v1", result)
            self.assertTrue(m.cached_message(db, self.root, "a", "123", "v1", hashes, {}))
            self.assertFalse(m.cached_message(db, self.root, "a", "123", "v2", hashes, {}))
            path.unlink()
            self.assertFalse(m.cached_message(db, self.root, "a", "123", "v1", m.index_files(self.root, db), {}))

    def test_queue_dedup_and_manual_resolution(self):
        from unittest.mock import patch
        with patch.object(m, "STATE", self.root / "state"), m.open_state() as db:
            key = "mail:a:123"
            self.assertTrue(m.queue_item(db, self.root, key, "notification", {"subject": "Statement ready"}))
            self.assertFalse(m.queue_item(db, self.root, key, "notification", {"subject": "Statement ready"}))
            self.assertEqual(len(list(m.queue_rows(db, self.root))), 1)
            m.resolve_item(db, self.root, key)
            self.assertFalse(m.queue_item(db, self.root, key, "notification", {"subject": "Statement ready"}))
            self.assertEqual(list(m.queue_rows(db, self.root)), [])
            m.resolve_item(db, self.root, key, "open")
            self.assertEqual(len(list(m.queue_rows(db, self.root))), 1)

    def test_completeness_grace_and_reconciliation(self):
        import datetime as dt
        from unittest.mock import patch
        (self.root / "2026-01.pdf").write_bytes(pdf())
        cfg = {"expected": [dict(name="bank", start="2026-01", match=r"(?P<year>20\d{2})-(?P<month>\d{2})[.]pdf", grace_days=7)]}
        with patch.object(m, "STATE", self.root / "state"), m.open_state() as db:
            rows = list(m.completeness(self.root, cfg, db, dt.date(2026, 4, 3)))
            self.assertEqual(rows[0]["missing"], ["2026-02"])
            (self.root / "2026-02.pdf").write_bytes(pdf())
            self.assertEqual(list(m.completeness(self.root, cfg, db, dt.date(2026, 4, 3)))[0]["missing"], [])
            self.assertEqual(list(m.queue_rows(db, self.root)), [])
            self.assertEqual(list(m.queue_rows(db, self.root, True))[0]["state"], "found")

    def test_run_report_is_local_and_private(self):
        from unittest.mock import patch
        with patch.object(m, "STATE", self.root / "cache"):
            first = m.new_run_report()
            second = m.new_run_report()
        self.assertEqual(first.parent, self.root / "cache" / "runs")
        self.assertTrue(first.is_file())
        self.assertNotEqual(first, second)
        self.assertEqual(first.suffix, ".jsonl")

    def test_periods(self):
        self.assertEqual(m.date_fields("Payslip for period 202611", "employee.pdf", "2026-12-01")["month"], "2026-11")
        self.assertEqual(m.date_fields("TDS for period July 1 to September 30, 2026", "tds.pdf", "2026-11-06")["ay"], "IN AY2027-28")
        self.assertEqual(m.date_fields("bank", "Statement_2026MTH11_12345678.pdf", "2026-12-01")["month"], "2026-11")

    def test_canonical_alias_follows_move(self):
        raw = b"old bytes"
        output = b"readable bytes"
        target = self.root / "old.pdf"
        target.write_bytes(raw)
        hashes = m.index_files(self.root)
        aliases = {}
        st, path, digest = m.canonical_save(self.root, target, output, hashes, aliases, True, raw)
        self.assertEqual(path, target)
        self.assertEqual(target.read_bytes(), output)
        self.assertEqual(len(list(self.root.glob("*.pdf"))), 1)
        moved = self.root / "new.pdf"
        target.rename(moved)
        self.assertEqual(m.resolve_alias(m.sha(raw), m.index_files(self.root), m.load_aliases(self.root)), (digest, moved))

    def test_pdf_optimizer_keeps_small_files(self):
        data = pdf()
        self.assertEqual(m.optimize_pdf(data), data)

    def test_statement_names(self):
        for filename, expected in [
            ("Statement_2026MTH11_12345678.pdf", "2026-11.pdf"),
            ("Example-30112026.pdf", "2026-11.pdf"),
            ("Report-Sep-22.pdf", "2022-09.pdf"),
        ]:
            fields = m.date_fields("", filename, "2026-12-05")
            self.assertEqual(m.document_name({"naming": "month"}, "", filename, "2026-12-05", fields), expected)
        filename = "05DEC2026.pdf"
        fields = m.date_fields("", filename, "2026-12-06")
        self.assertEqual(m.document_name({"naming":"report-date","default_label":"Statement"}, "", filename, "2026-12-06", fields), "2026-12-05 Statement.pdf")

    def test_dry_run(self):
        result = m.process(self.root, message(pdf()), 0, self.rule, {}, False)
        self.assertEqual(result["status"], "planned")
        self.assertEqual((result["date"], result["sender"], result["subject"]), ("2026-11-26", "test@example.com", "Payslip for period 202611"))
        self.assertFalse((self.root / "Payslips").exists())

    def test_original_and_dedupe(self):
        original = pdf()
        result = m.process(self.root, message(original), 0, self.rule, {}, True)
        p = self.root / result["files"][0]["path"]
        self.assertEqual(p.read_bytes(), original)
        result2 = m.process(self.root, message(original), 0, self.rule, m.index_files(self.root), True)
        self.assertEqual(result2["files"][0]["status"], "duplicate")

    def test_collision(self):
        p = self.root / "Payslips/2026-11.pdf"
        p.parent.mkdir()
        p.write_bytes(b"existing")
        result = m.process(self.root, message(pdf()), 0, self.rule, m.index_files(self.root), True)
        self.assertEqual(p.read_bytes(), b"existing")
        self.assertNotEqual(result["files"][0]["path"], str(p.relative_to(self.root)))

    def test_decrypt(self):
        source = pdf("test-secret")
        self.assertTrue(PdfReader(io.BytesIO(source)).is_encrypted)
        rule = dict(self.rule, password="test-secret")
        r = m.process(self.root, message(source), 0, rule, {}, True)
        self.assertEqual(r["status"], "verified")
        self.assertEqual(len(r["files"]), 1)
        canonical = self.root / r["files"][0]["path"]
        self.assertFalse(PdfReader(canonical).is_encrypted)
        self.assertEqual(len(PdfReader(canonical).pages), 1)
        self.assertEqual(m.load_aliases(self.root)[m.sha(source)], m.file_sha(canonical))
        retry = m.process(self.root, message(source), 0, dict(rule, password="wrong"), m.index_files(self.root), True)
        self.assertEqual(retry["status"], "verified")
        self.assertEqual(retry["files"][0]["status"], "duplicate")
        self.assertEqual(len(list(self.root.rglob("*.pdf"))), 1)

    def test_bad_password_keeps_message(self):
        r = m.process(self.root, message(pdf("correct")), 0, dict(self.rule, password="wrong"), {}, True)
        self.assertEqual(r["status"], "review")
        self.assertEqual(r["action"], "keep")
        self.assertEqual(len(r["files"]), 1)

    def test_mismatch_and_invalid(self):
        self.assertIsNone(m.process(self.root, message(pdf(), sender="other@example.com"), 0, self.rule, {}, True))
        r = m.process(self.root, message(b"not PDF"), 0, self.rule, {}, True)
        self.assertEqual(r["status"], "review")
        self.assertEqual(r["action"], "keep")

    def test_traversal(self):
        with self.assertRaises(ValueError):
            m.destination(self.root, "../outside", "x.pdf")

    def test_no_attachment_and_explicit_discard(self):
        r = m.process(self.root, message(pdf(), name="logo.pdf"), 0, dict(self.rule, include="statement"), {}, True)
        self.assertEqual(r["action"], "keep")
        r = m.process(self.root, message(pdf()), 0, dict(self.rule, mode="discard", action="trash"), {}, True)
        self.assertEqual(r["status"], "explicit_discard")
        self.assertEqual(r["action"], "trash")

    def test_reports_all_encrypted_pdfs_with_missing_password(self):
        msg = email.message.EmailMessage()
        msg["From"] = "test@example.com"
        msg["Subject"] = "Payslip for period 202611"
        msg.set_content("Test")
        for name in ("first.pdf", "second.pdf"):
            msg.add_attachment(pdf("secret"), maintype="application", subtype="pdf", filename=name)
        r = m.process(self.root, msg.as_bytes(), 0, dict(self.rule, password=None), {}, True)
        self.assertEqual(r["action"], "keep")
        self.assertEqual(r["status"], "review")
        self.assertEqual([p["file"] for p in r["passwords"]], ["first.pdf", "second.pdf"])
        self.assertEqual({p["status"] for p in r["passwords"]}, {"password_required"})
        self.assertEqual(len(r["files"]), 2)

    def test_password_scan_never_writes_and_reports_review_rules(self):
        rule = dict(self.rule, action="review", password=None)
        r = m.process(self.root, message(pdf("secret")), 0, rule, {}, False, True)
        self.assertEqual(r["passwords"][0]["status"], "password_required")
        self.assertFalse(list(self.root.iterdir()))

    def test_permission_only_pdf(self):
        writer = PdfWriter()
        writer.add_blank_page(width=72, height=72)
        writer.encrypt("", owner_password="owner")
        output = io.BytesIO()
        writer.write(output)
        self.assertEqual(m.inspect_pdf(output.getvalue(), None), ("no_password_required", ""))

    def test_local_scan_assigns_rule_and_replaces_original(self):
        original = pdf("secret")
        path = self.root / "manual.pdf"
        path.write_bytes(original)
        cfg = dict(accounts={}, archive_rules=[dict(name="manual", archive_match=r"^manual\.pdf$", password=None)])
        r = list(m.archive_passwords(self.root, cfg, False))
        self.assertEqual(r[0]["rule"], "manual")
        self.assertEqual(r[0]["status"], "password_required")
        cfg["archive_rules"][0]["password"] = "secret"
        r = list(m.archive_passwords(self.root, cfg, True))
        self.assertEqual(r[0]["status"], "decrypted")
        self.assertNotEqual(path.read_bytes(), original)
        self.assertFalse(PdfReader(path).is_encrypted)
        self.assertEqual(len(list(self.root.rglob("*.pdf"))), 1)

    def test_combined_queries_preserve_rule_precedence_and_custom_filter(self):
        rules = [
            dict(name="first", senders=["a@example.com"]),
            dict(name="custom", senders=["a@example.com"], query="subject:special"),
            dict(name="last", senders=["b@example.com"]),
        ]
        class FakeGmail:
            def __init__(self):
                self.calls = []
            def ids(self, q):
                self.calls.append(q)
                return ["common", "default-only"] if "from:" in q else ["common", "custom-only"]
        g = FakeGmail()
        found, errors = m.collect_candidates(g, rules, "in:anywhere ", 2)
        self.assertEqual(len(g.calls), 2)
        self.assertEqual(errors, [])
        self.assertEqual(found["common"], rules)
        self.assertEqual(found["default-only"], [rules[0], rules[2]])
        self.assertEqual(found["custom-only"], [rules[1]])

    def test_human_log_one_password_line(self):
        row = dict(rule="bank", status="review", reason="PDF password/decryption needs attention",
                   files=[dict(status="duplicate", path="bank/test.pdf")],
                   passwords=[dict(status="password_required", path="bank/test.pdf")])
        lines = list(m.text_result(row))
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("🟠 PASSWORD"))
        self.assertIn("bank/test.pdf", lines[0])

    def test_human_log_statuses(self):
        for status, expected in [("duplicate", "🟢 EXISTS"), ("saved", "🟢 SAVED"),
                                 ("would_save", "🟡 PLAN")]:
            row = dict(rule="bank", status="verified", files=[dict(status=status, path="test.pdf")])
            self.assertTrue(next(m.text_result(row)).startswith(expected))
        row = dict(rule="portal", status="review", date="2026-12-05", sender="reports@example.com", subject="Monthly statement")
        line = next(m.text_result(row))
        self.assertTrue(line.startswith("🔵 NOTICE"))
        self.assertTrue(line.endswith("Sat 05 Dec 2026 | reports@example.com | Monthly statement"))
        self.assertNotIn("inspect email", line)
        row.update(reason="no matching document")
        self.assertIn("Sat 05 Dec 2026 | reports@example.com | Monthly statement | no matching document", next(m.text_result(row)))
        row.update(status="error", reason="failed")
        self.assertTrue(next(m.text_result(row)).startswith("🔴 ERROR"))

    def test_alternate_document_password(self):
        source = pdf("second")
        rule = dict(self.rule, password="first", alternate_passwords=["second"])
        r = m.process(self.root, message(source), 0, rule, {}, True)
        self.assertEqual(r["status"], "verified")
        self.assertEqual(len(r["files"]), 1)

    def test_archive_confirmation(self):
        g = object.__new__(m.Gmail)
        g.call = lambda *a: {"labelIds": ["INBOX"]}
        with self.assertRaises(ValueError):
            g.action("id", "archive", ["INBOX"])
        g.call = lambda *a: {"labelIds": ["IMPORTANT"]}
        self.assertEqual(g.action("id", "archive", ["INBOX"]), "archived")
        self.assertEqual(g.action("id", "archive", ["TRASH"]), "unchanged")

    def test_cli_applies_by_default_and_supports_dry_run(self):
        import sqlite3
        import sys
        import yaml
        from contextlib import redirect_stdout, redirect_stderr
        from unittest.mock import patch

        archive = self.root / "mail"
        archive.mkdir()
        index = archive / "index.sqlite"
        raw = message(pdf("secret"))
        (archive / "test.mbox").write_bytes(raw)
        with sqlite3.connect(index) as db:
            db.execute("CREATE TABLE sources(id,path,status)")
            db.execute("INSERT INTO sources VALUES(1,'test.mbox','complete')")
            db.execute("CREATE TABLE messages(id,source_id,date_utc,sender,subject,byte_offset,byte_length)")
            db.execute("INSERT INTO messages VALUES(1,1,'2026-11-26','test@example.com','Payslip for period 202611',0,?)", (len(raw),))
        root_dir = self.root / "out"
        root_dir.mkdir()
        cfg_file = self.root / "rules.yaml"
        cfg = dict(root=str(root_dir), accounts={"a@example.com": dict(config_dir="a", archives=["test.mbox"], rules=[dict(self.rule, name="test", password="secret")])})
        cfg_file.write_text(yaml.safe_dump(cfg))

        def run_cli(*cli_args):
            out, err = io.StringIO(), io.StringIO()
            with patch.object(m, "STATE", self.root / "state"), patch.object(sys, "argv", ["mail-archive", "--config", str(cfg_file), *cli_args]), redirect_stdout(out), redirect_stderr(err):
                return m.main(), out.getvalue(), err.getvalue()

        with self.assertRaises(SystemExit) as exc:
            run_cli("--apply")
        self.assertEqual(exc.exception.code, 2)
        with self.assertRaises(SystemExit) as exc:
            run_cli("--mail-actions", "--dry-run")
        self.assertEqual(exc.exception.code, 2)
        with self.assertRaises(SystemExit) as exc:
            run_cli("--passwords-only", "--mail-actions")
        self.assertEqual(exc.exception.code, 2)

        code, out, _ = run_cli("--mail-index", str(index), "--all", "--passwords-only", "--format", "jsonl")
        self.assertEqual(code, 0)
        self.assertIn("password_valid", out)
        self.assertFalse((root_dir / "Payslips").exists())

        code, out, _ = run_cli("--mail-index", str(index), "--all", "--dry-run", "--format", "jsonl")
        self.assertEqual(code, 0)
        self.assertIn("would_save", out)
        self.assertFalse((root_dir / "Payslips").exists())

        code, out, _ = run_cli("--mail-index", str(index), "--all", "--format", "jsonl")
        self.assertEqual(code, 0)
        self.assertIn('"status": "saved"', out)
        self.assertTrue((root_dir / "Payslips/2026-11.pdf").is_file())

        encrypted = root_dir / "Payslips/2026-11.pdf"
        encrypted.write_bytes(pdf("secret"))
        cfg["archive_rules"] = [dict(name="manual", archive_match=r"^Payslips/.*\.pdf$", password="secret")]
        cfg_file.write_text(yaml.safe_dump(cfg))
        code, out, _ = run_cli("--archived-passwords", "--dry-run", "--format", "jsonl")
        self.assertEqual(code, 0)
        self.assertIn("password_valid", out)
        self.assertTrue(PdfReader(encrypted).is_encrypted)
        code, out, _ = run_cli("--archived-passwords", "--format", "jsonl")
        self.assertEqual(code, 0)
        self.assertIn("decrypted", out)
        self.assertFalse(PdfReader(encrypted).is_encrypted)

if __name__ == "__main__":
    unittest.main()

