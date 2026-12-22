import base64
import json
import sys
from datetime import date, timedelta
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest
from typer.testing import CliRunner

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
loader = SourceFileLoader("concur_cli", str(ROOT / "concur"))
spec = spec_from_loader(loader.name, loader)
assert spec is not None
cc = module_from_spec(spec)
sys.modules[loader.name] = cc
loader.exec_module(cc)


def expense(id="E1AA", vendor="WEAVIATE, LLC", amount=12.50, currency="USD", day="2026-12-16", purpose="", **kw):
    base = {"type": "Office Supplies / Software", "card": True, "receipt": False, "declared": False, "problems": [], "claim": "X"}
    return {"id": id, "vendor": vendor, "amount": amount, "currency": currency, "date": day, "purpose": purpose} | base | kw


def claim(number="ABC123", name="December Expenses (01/12/2026)", state="draft", start="2026-12-01", expenses=(), **kw):
    c = {"id": number * 2, "number": number, "name": name, "state": state, "start": start, "end": None, "submitted": None, "paid": None, "approver": "Pat",
         "payment": "Not Paid", "comment": "", "problems": [], "expenses": list(expenses), "total": 1, "currency": "INR", "url": "u", "status": state} | kw
    cc.finish(c)
    return c


def receipt(name):
    r = cc.parse_receipt(Path(name))
    assert r, name
    return r


def test_receipt_names():
    got = [(r["date"], r["vendor"], r["currency"], r["amount"]) for r in map(receipt, [
        "2026-12-17 Weaviate $12.50 Card-1234.pdf", "2026-10-09 Grab S$20.00 Card-1234.pdf", "2026-12-16 OpenAI Asha INR1999.pdf", "2026-08-13 Corner Cafe ₹500.00.webp"])]
    assert got == [("2026-12-17", "Weaviate", "USD", 12.50), ("2026-10-09", "Grab", "SGD", 20.00), ("2026-12-16", "OpenAI Asha", "INR", 1999), ("2026-08-13", "Corner Cafe", "INR", 500)]
    assert cc.parse_receipt(Path("IMG_1.webp")) is None and cc.parse_receipt(Path("2026-12-17 A $1.00.txt")) is None


def test_local_receipts_skip_synthetic_folder(tmp_path):
    (tmp_path / "synthetic").mkdir()
    (tmp_path / "synthetic/2026-04-25 Cinnabon $18.99.avif").touch()
    (tmp_path / "2026-12-17 Weaviate $12.50.pdf").touch()
    assert [r["vendor"] for r in cc.local_receipts(tmp_path)] == ["Weaviate"]


@pytest.mark.parametrize("service,vendor,same", [
    ("OpenAI", "CHATGPT", True), ("WHSmith", "W H SMITH BOOKS", True), ("Gift Corner", "AB12 - AIRPORT GIFT CORNER", True),
    ("Anthropic Asha", "ANTHROPIC, PBC", True), ("Uber", "LYFT", False), ("Github", "GOOGLE SERVICES", False)])
def test_same_vendor(service, vendor, same):
    assert cc.same_vendor(service, vendor) is same


def test_match_uses_each_receipt_once_nearest_first_and_prefers_originals():
    exps = [expense("A", "GITHUB", 100, day="2026-11-07"), expense("B", "GITHUB", 100, day="2026-11-10"), expense("C", "CLOUDFLARE PD", 8.00, day="2026-12-08")]
    files = [receipt(n) for n in ["2026-11-08 Github $100.00.pdf", "2026-12-08 Cloudflare $8.00 Email Purchase Confirmation.pdf", "2026-12-08 Cloudflare $8.00.pdf"]]
    assert {k: r["path"].name for k, r in cc.match_receipts(exps, files, 5).items()} == {"A": "2026-11-08 Github $100.00.pdf", "C": "2026-12-08 Cloudflare $8.00.pdf"}
    assert cc.match_receipts([expense(amount=12.51)], [receipt("2026-12-17 Weaviate $12.50.pdf")], 5) == {}
    assert cc.match_receipts([expense(day="2026-12-01")], [receipt("2026-12-17 Weaviate $12.50.pdf")], 5) == {}


def test_purpose_prefilled_from_another_vendor_or_glued():
    openai = expense("O", "OpenAI", purpose="ChatGPT Plus for innovation team", receipt=True)
    old = expense("W", purpose="Weaviate vector database hosting", receipt=True, day="2026-11-30")
    new = expense(purpose="ChatGPT Plus for innovation team")
    pool = [openai, old, new]
    assert "another vendor" in cc.purpose_problem(new, pool)
    assert cc.purpose_problem(openai, pool) is None
    assert cc.precedent(new, pool) is old
    assert "joined" in cc.purpose_problem(expense(purpose="ChatGPT Plus for innovation teamWeaviate DB", receipt=True), pool)
    assert cc.purpose_problem(expense(purpose="ChatGPT Plus for innovation team and DB", receipt=True), pool) is None


def test_precedent_ignores_truncated_text_and_other_types():
    cut = expense("T", purpose="x" * cc.PURPOSE_MAX, day="2026-12-01")
    food, ride = expense("F", "GRAB FOOD", type="Lunch", purpose="Team lunch"), expense("R", "GRAB SG", type="Taxi", purpose="Airport taxi")
    assert cc.precedent(expense(), [cut]) is None
    assert cc.precedent(expense("N", "GRAB SG", type="Taxi"), [food, ride]) is ride


def test_receipt_required_counts_although_concur_calls_it_non_blocking():
    flags = [{"exceptionCode": "RECEIPT_REQUIRED", "isBlocking": False, "message": "m"}, {"exceptionCode": "NORECPT", "isBlocking": True, "message": "m"},
             {"exceptionCode": "MISSREQFLD", "isBlocking": True, "message": "Missing required field: Transport Type. "}, {"exceptionCode": "PERSONAL", "isBlocking": False, "message": "m"}]
    assert cc.expense_problems(False, flags) == ["No receipt", "Missing required field: Transport Type"]


def test_pick_claim_ignores_same_month_of_a_paid_year_and_refuses_ambiguity():
    paid, open_ = claim("XYZ789", "December Expenses (01/12/2025)", "paid", "2025-12-01"), claim()
    assert cc.pick_claim([open_, paid], "december") is open_
    assert cc.handle(open_, [open_, paid]) == "December"
    with pytest.raises(cc.ConcurError, match="matches 2"):
        cc.pick_claim([open_, claim("OTHER1")], "december")
    with pytest.raises(cc.ConcurError, match="No unsubmitted claim"):
        cc.pick_claim([paid], "december")


def test_next_steps_name_the_command_for_each_problem():
    exps = [expense("AAAAAA1", problems=["No receipt"]), expense("BBBBBB1", "TFL", 3.0, "GBP", problems=["No receipt", "Missing required field: Transport Type"])]
    c = claim(expenses=exps)
    cmds = [cmd for cmd, _ in cc.next_steps(c, [c], [receipt("2026-12-17 Weaviate $12.50.pdf")], exps)]
    assert cmds == ["concur fill December", "concur set BBBBBB --receipt FILE", "concur set BBBBBB --field 'Transport Type=VALUE'"]
    done = claim(expenses=[expense(receipt=True)])
    assert [cmd for cmd, _ in cc.next_steps(done, [done], [], [])] == ["concur submit December"]


def test_unclaimed_receipts():
    recent = (date.today() - timedelta(days=9)).isoformat()
    files = [receipt(f"{recent} Bistro €7.00.webp"), receipt(f"{recent} Uber $5.00.pdf"), receipt("2020-01-01 Old $1.00.pdf")]
    assert [r["vendor"] for r in cc.unclaimed(files, [expense("U", "UBER", 5.0, day=recent)])] == ["Bistro"]


def test_api_error_reports_the_real_message():
    err = cc.api_error([{"message": "An error occurred", "path": ["submit"], "extensions": {"exception": {"data": {"errorId": "review", "errorMessage": "Review approvers"}}}}])
    assert (str(err), err.key) == ("Review approvers", "review")
    assert "createReport" in str(cc.api_error([{"message": "An error occurred", "path": ["createReport"]}]))


class Fake:
    """Concur double: records writes, and asks for an approver review as the real one does."""

    def __init__(self, c):
        self.claim, self.pool, self.writes = c, c["expenses"], []

    def load(self):
        return [self.claim], []

    def gql(self, query, **v):
        if query is cc.APPROVERS:
            return {"timelineWorkflow": {"stepInstances": [{"stepName": "Manager", "approverName": "Pat", "isVisible": True}]}}
        assert query is cc.SUBMIT
        self.writes.append((v["v"], v["a"]))
        if not v["v"] and not v["a"]:
            raise cc.ConcurError("Review approvers", "review_approval_flow_approver")
        if v["a"]:
            self.claim["state"] = "submitted"
            cc.finish(self.claim)
        return {}


def run_submit(monkeypatch, c, *args):
    fake = Fake(c)
    monkeypatch.setattr(cc, "Concur", lambda: fake)
    monkeypatch.setattr(cc, "local_receipts", lambda _: [])
    return fake, CliRunner().invoke(cc.app, ["submit", "December", *args])


def test_submit_checks_then_reviews_approvers_then_confirms(monkeypatch):
    fake, res = run_submit(monkeypatch, claim(expenses=[expense(receipt=True)]))
    assert res.exit_code == 0 and fake.writes == [(True, False), (False, False), (False, True)]
    fake, res = run_submit(monkeypatch, claim(expenses=[expense(receipt=True)]), "--dry-run")
    assert res.exit_code == 0 and fake.writes == [(True, False)]


@pytest.mark.parametrize("exps", [[], [expense(problems=["No receipt"])], [expense(receipt=True, problems=["Purpose belongs to another vendor: 'x'"])]])
def test_submit_sends_nothing_when_work_remains(monkeypatch, exps):
    fake, res = run_submit(monkeypatch, claim(expenses=exps))
    assert isinstance(res.exception, cc.ConcurError) and fake.writes == []


def test_submit_again_is_harmless(monkeypatch):
    fake, res = run_submit(monkeypatch, claim(state="submitted", expenses=[expense()]))
    assert res.exit_code == 0 and fake.writes == []


def test_describe_lists_commands():
    out = json.loads(CliRunner().invoke(cc.app, ["--describe"]).stdout)
    assert set(out) == {"ls", "fill", "set", "add", "new", "submit", "recall", "rm", "mail"}


def test_gmail_id_reads_web_addresses_and_api_ids():
    assert cc.gmail_id("FMfcgxJFkKXjHFwZQDkLhqPlhNlLWGrW") == "112210f47de98115"
    assert cc.gmail_id("https://mail.google.com/mail/u/0/#inbox/FMfcgwxPnbGFKkwfKdfzCZwBJKGRTmxC") == "f6b75ab2bc471c7"
    assert cc.gmail_id("112210f47de98115") == "112210f47de98115"
    for bad in ("", "hello", "FMfcg", "1a2b"):
        with pytest.raises(cc.ConcurError, match="Not a Gmail ID"):
            cc.gmail_id(bad)


INVOICE = """Invoice
Invoice number {number}
Date due December 12, 2026
Anthropic, PBC
548 Market Street
Bill to
Asha Rao
₹2,399.00 due December 12, 2026
Description
Qty
Unit price
Tax
Amount
Claude Pro
1
"""


def mail_thread(*replies, number="ABCD1234-0006", attach=("Invoice.pdf",)):
    def message(i, sender, text, files=()):
        return {"id": f"m{i}", "labelIds": ["SENT"] if sender == "Me" else [], "snippet": text, "internalDate": str(1_797_000_000_000 + i * 86_400_000), "payload": {
            "headers": [{"name": "From", "value": f"{sender} <x@example.com>"}, {"name": "Subject", "value": "Reimbursement"}],
            "parts": [{"filename": f, "body": {"attachmentId": f}} for f in files]}}
    return {"id": "t1", "messages": [message(0, "Asha Rao", "I paid", attach)] + [message(i, who, text) for i, (who, text) in enumerate(replies, 1)]}


@pytest.fixture
def pdf_mail(monkeypatch):
    import pymupdf

    def attachment(*_, id, **__):
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_htmlbox(page.rect, "".join(f"<p>{line}</p>" for line in INVOICE.format(number="ABCD1234-0006").splitlines()))
        return {"data": base64.urlsafe_b64encode(doc.tobytes()).decode()}
    monkeypatch.setattr(cc, "gmail", attachment)


def test_parse_invoice():
    got = cc.parse_invoice(INVOICE.format(number="ABCD1234-0006"))
    assert got == {"invoice": "ABCD1234-0006", "currency": "INR", "amount": 2399, "vendor": "Anthropic", "date": "2026-12-12", "item": "Claude Pro", "card": False}
    assert cc.parse_invoice("Lunch menu") is None


def test_mail_needs_my_reply_that_i_paid(pdf_mail):
    [r] = cc.mail_requests(mail_thread(("Me", "Transferred. On Tue, 15 Dec 2026 Asha wrote: I paid"), ("Asha Rao", "Thanks, I have received it")))
    assert (r["who"], bool(r["repaid"]), r["confirmed"]) == ("Asha Rao", True, True)
    for reply in ("I have not paid this yet", "Will do. On Tue, 15 Dec 2026 Asha wrote: I paid"):
        [r] = cc.mail_requests(mail_thread(("Me", reply)))
        assert r["repaid"] is None and not r["confirmed"]


def test_invoice_and_its_receipt_are_one_request(pdf_mail):
    [r] = cc.mail_requests(mail_thread(attach=("Receipt-1.pdf", "Invoice-1.pdf")))
    assert r["file"] == "Receipt-1.pdf"


def test_evidence_has_the_emails_and_is_not_saved_twice(pdf_mail, tmp_path):
    import pymupdf

    [r] = cc.mail_requests(mail_thread(("Me", "Transferred")))
    name = "2026-12-12 Anthropic Asha INR2399"
    (tmp_path / f"{name}.pdf").write_bytes(r["data"])  # The plain invoice, as fetch_receipts.py saves it
    path = cc.save_evidence(r, tmp_path)
    assert path.name == f"{name} Invoice and Reimbursement Evidence.pdf" and cc.save_evidence(r, tmp_path) == path
    assert "Transferred" in pymupdf.open(path)[-1].get_text()
    assert cc.save_evidence(r | {"invoice": "ZZZZ9999-0001"}, tmp_path, dry_run=True).name == f"{path.stem} ZZZZ9999-0001.pdf"


def test_same_amount_and_day_from_two_colleagues_is_told_apart_by_invoice():
    notes = {"A": "Invoice ABCD1234-0006", "B": "Invoice WXYZ9876-0001", "C": ""}

    class Notes:
        def gql(self, _, r, e):
            return {"employee": {"expenseReport": {"entry": {"entryComments": [{"comment": notes[e]}]}}}}
    exps = {k: expense(k, "Anthropic", 2399, "INR", "2026-12-12", card=False) for k in notes}
    req = cc.parse_invoice(INVOICE.format(number="ABCD1234-0006"))
    find = lambda keys, used=(): cc.find_claimed(Notes(), req, [claim(expenses=[exps[k] for k in keys])], set(used))
    assert find("CBA")[1:] == (exps["A"], "invoice number")
    assert find("B") is None
    assert find("BC")[1:] == (exps["C"], "vendor, date and amount")
    assert find("C", used="C") is None
