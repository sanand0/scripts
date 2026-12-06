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

if __name__ == "__main__":
    unittest.main()

