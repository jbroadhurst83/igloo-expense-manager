"""Uber receipt emails: reading, business/personal filter, and import into the main window."""
import os
import time
from email.message import EmailMessage
from pathlib import Path

import pytest

from igloo_app import company, outlook_mail, uber_mail
from igloo_app.uber_mail import BUSINESS, NOT_RECEIPT, PERSONAL, UNSURE, UberRules

BUSINESS_HTML = """<html><head><style>.x{color:red}</style></head><body>
<h1>Thanks for riding, Jesse</h1><p>We hope you enjoyed your ride this morning.</p>
<table><tr><td>Total</td><td>A$34.27</td></tr><tr><td>Trip fare</td><td>A$29.80</td></tr>
<tr><td>Subtotal</td><td>A$31.20</td></tr></table>
<p>Payments</p><p>Uber for Business &bull; Igloo Vision</p><p>Expense code: IGV1146</p>
<p>Business profile</p><p>3:02 pm 112 Collins St, Melbourne VIC</p></body></html>"""

# Shaped like real Igloo receipts (Dec 2026, details changed): business ones are prefixed with the
# profile name and say "Trip type Business"; personal ones say "[Personal]" and have no trip type.
REAL_BUSINESS_HTML = """<html><body><p>External Message. Take care with attachments or links.</p>
<p>17 Sept, 2026</p><p>2:01 pm</p><h1>Thanks for riding, Sam</h1><p>Total</p><p>$36.72</p>
<p>$1.84 Uber One credits earned</p><p>Trip fare</p><p>$34.35</p><p>Payments</p><p>Acme Pty Ltd</p><p>$36.72</p>
<p>Trip details</p><p>Business Comfort</p><p>Trip type</p><p>Business</p><p>GST</p><p>$3.34</p></body></html>"""
REAL_EATS_HTML = """<html><body><p>17 Sept, 2026</p><h1>Thanks for ordering, Sam</h1><p>Total</p><p>$51.77</p>
<p>Item Subtotal</p><p>$51.80</p><p>Payments</p><p>Acme Pty Ltd</p><p>Order type</p><p>Business</p></body></html>"""
REAL_PERSONAL_HTML = """<html><body><p>24 Sept, 2026</p><h1>Thanks for riding, Sam</h1><p>Total</p><p>$26.77</p>
<p>Payments</p><p>Visa ••••0150</p><p>Trip details</p><p>UberX</p></body></html>"""

PERSONAL_HTML = """<html><body><h1>Thanks for riding, Jesse</h1>
<table><tr><td>Total</td><td>$18.40</td></tr></table><p>Personal profile</p><p>Visa ••••4242</p>
<p>Try Uber for Business: one account for all your work travel.</p></body></html>"""

UNSURE_HTML = """<html><body><h1>Thanks for riding</h1><p>Total A$12.00</p><p>Visa ••••4242</p>
<p>Learn more about Uber for Business</p></body></html>"""

EATS_HTML = """<html><body><h1>Thanks for ordering, Jesse</h1><p>Uber Eats</p><p>Total A$56.10</p>
<p>Charged to Business profile - Igloo Vision</p></body></html>"""

PROMO_HTML = "<html><body><p>Get 50% off your next 3 rides</p></body></html>"


def eml(html, subject="Your Thursday morning trip with Uber", sender="Uber Receipts <noreply@uber.com>",
        date="Thu, 10 Dec 2026 08:15:00 +1100", mid="<abc123@uber.com>"):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"], m["Message-ID"] = sender, "jesse@igloovision.com", subject, date, mid
    m.set_content("See the HTML version.")
    m.add_alternative(html, subtype="html")
    return m


def mail(html, **kw):
    return uber_mail.from_eml(bytes(eml(html, **kw)))


def test_reads_eml_html_date_and_id():
    m = mail(BUSINESS_HTML)
    assert m.sender == "noreply@uber.com" and "Thanks for riding" in m.html
    assert m.received.year == 2026 and m.received.day == 10
    assert m.key == mail(BUSINESS_HTML).key            # stable
    assert "color:red" not in m.plain and "Expense code" in m.plain


def test_classify_business_personal_unsure_and_non_receipts():
    v = uber_mail.classify(mail(BUSINESS_HTML))
    assert v.status == BUSINESS and v.kind == "trip" and v.amount == 34.27 and v.currency == "AUD"
    assert uber_mail.classify(mail(PERSONAL_HTML)).status == PERSONAL     # footer ad ignored
    assert uber_mail.classify(mail(UNSURE_HTML)).status == UNSURE
    eats = uber_mail.classify(mail(EATS_HTML, subject="Your Uber Eats order with Grill'd"))
    assert eats.status == BUSINESS and eats.kind == "eats" and eats.amount == 56.10
    assert uber_mail.classify(mail(PROMO_HTML, subject="50% off your next 3 rides")).status == NOT_RECEIPT
    assert uber_mail.classify(mail(BUSINESS_HTML, sender="x@ubernot.com")).status == NOT_RECEIPT


def test_real_receipt_shapes_and_trip_date():
    resent = "Sat, 12 Dec 2026 15:01:00 +1100"          # resent from the app months after the trip
    biz = mail(REAL_BUSINESS_HTML, subject="[Acme Pty Ltd] Your Thursday afternoon trip with Uber", date=resent)
    v = uber_mail.classify(biz)
    assert v.status == BUSINESS and v.amount == 36.72 and v.currency == "AUD"
    assert uber_mail.receipt_name(biz, v) == "Uber trip 2026-09-17 AUD 36.72"
    assert "Date" not in uber_mail.print_html(biz).split("Thanks")[0]   # Perk must read the trip date
    eats = mail(REAL_EATS_HTML, subject="[Acme Pty Ltd] Your Thursday evening order with Uber Eats")
    ve = uber_mail.classify(eats)
    assert ve.status == BUSINESS and ve.kind == "eats" and ve.amount == 51.77
    pers = mail(REAL_PERSONAL_HTML, subject="[Personal] Your Thursday evening trip with Uber")
    assert uber_mail.classify(pers).status == PERSONAL
    # Body alone is enough if a subject has no profile prefix.
    assert uber_mail.classify(mail(REAL_BUSINESS_HTML, subject="Your Thursday trip")).status == BUSINESS


def test_rules_from_company_json(tmp_path):
    (tmp_path / "company.json").write_text('{"uber": {"business_markers": ["Charged to Acme"]}}')
    cfg = company.load(tmp_path)
    assert cfg.uber.business_markers == ["charged to acme"] and cfg.tag_fields   # tag fields kept
    assert uber_mail.classify(mail(BUSINESS_HTML), cfg.uber).status == UNSURE


def test_forwarded_as_attachment_uses_inner_uber_email():
    outer = EmailMessage()
    outer["From"], outer["To"], outer["Subject"] = "jesse@igloovision.com", "x@dropbox.com", "FW: trip"
    outer.set_content("fyi")
    outer.add_attachment(eml(BUSINESS_HTML))
    m = uber_mail.from_eml(bytes(outer))
    assert m.sender == "noreply@uber.com" and uber_mail.classify(m).status == BUSINESS


def test_name_and_print_html():
    m = mail(BUSINESS_HTML)
    v = uber_mail.classify(m)
    assert uber_mail.receipt_name(m, v) == "Uber trip 2026-12-10 AUD 34.27"
    page = uber_mail.print_html(m)
    assert page.index("Subject") < page.index("Thanks for riding") and "noreply@uber.com" in page
    assert uber_mail.find_total("Total $1,234.50 Subtotal $1,100.00") == (1234.5, "AUD")
    assert uber_mail.find_total("Total US$20.00", "AUD") == (20.0, "USD")


def test_outlook_filter_and_unavailable_off_windows():
    from datetime import datetime, timezone
    f = outlook_mail.dasl_filter(datetime(2026, 12, 1, tzinfo=timezone.utc), ["uber.com"])
    assert "LIKE '%uber.com'" in f and "'2026-12-01 00:00'" in f
    if os.name != "nt":
        assert not outlook_mail.available()
        with pytest.raises(outlook_mail.OutlookUnavailable):
            outlook_mail.fetch()


# ---------------------------------------------------------------------- in the app
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def pump(app, cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end and not cond():
        app.processEvents()
        time.sleep(0.02)
    return cond()


class FakeRenderer:
    """Stands in for the browser engine: writes a tiny PDF straight away."""
    busy = False

    def render(self, html, out, done):
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"%PDF-1.4\n" + html[:40].encode())
        done(out, True)


def _window(tmp_path):
    from igloo_app.models import Participant
    from igloo_app.store import Store
    from igloo_app.ui.main_window import MainWindow

    class Svc:
        def recent_open_draft_id(self):
            return None

    store = Store.for_user(tmp_path, "u1")
    w = MainWindow(Svc(), store, company.load(tmp_path), Participant(email="me@x.com"), "Me", lambda: None)
    w.uber.renderer = FakeRenderer()
    return w, store


def _write(folder: Path, name: str, msg, age=60):
    p = folder / name
    p.write_bytes(bytes(msg))
    t = time.time() - age
    os.utime(p, (t, t))
    return p


def test_dropbox_folder_imports_business_and_drops_personal(app, tmp_path):
    from igloo_app.ui import uber_inbox
    w, store = _window(tmp_path)
    folder = tmp_path / "Dropbox" / "Uber receipts"
    folder.mkdir(parents=True)
    _write(folder, "a.eml", eml(BUSINESS_HTML, mid="<a@uber.com>"))
    _write(folder, "b.eml", eml(PERSONAL_HTML, mid="<b@uber.com>"))
    _write(folder, "c.eml", eml(UNSURE_HTML, mid="<c@uber.com>"))
    _write(folder, "d.eml", eml(PROMO_HTML, subject="50% off", mid="<d@uber.com>"))
    w.uber.configure(True, str(folder), False, 60)
    w.uber.check_folder()
    assert pump(app, lambda: len(w.items) == 2)
    biz = next(i for i in w.items if "34.27" in i.file_name)
    assert biz.tag_names == {"card_used": "Uber Business Account"} and biz.source_key and not biz.perk_warnings
    unsure = next(i for i in w.items if "12.00" in i.file_name)
    assert unsure.perk_warnings == [uber_inbox.UNSURE_WARNING]
    left = sorted(p.name for p in folder.iterdir())
    assert left == ["Imported"]                                  # personal + promo copies deleted
    assert sorted(p.name for p in (folder / "Imported").iterdir()) == ["a.eml", "c.eml"]
    # Same email again (e.g. the flow re-ran): not imported twice.
    _write(folder, "a2.eml", eml(BUSINESS_HTML, mid="<a@uber.com>"))
    w.uber.check_folder()
    app.processEvents()
    assert len(w.items) == 2
    w.close()


def test_dragged_email_file_and_payment_tag_applied_after_perk_reads(app, tmp_path):
    from igloo_app.models import FormOptions, Option
    w, store = _window(tmp_path)
    f = tmp_path / "trip.eml"
    f.write_bytes(bytes(eml(BUSINESS_HTML)))
    w.add_paths([str(f)])
    assert pump(app, lambda: len(w.items) == 1)
    it = w.items[0]
    assert it.file_name.endswith(".pdf")
    dim = w.cfg.field("card_used").dimension
    fo = FormOptions(tags={dim: [Option("o1", "Company Credit Card"), Option("o2", "Uber Business Account")]})
    w.wf.apply_defaults(it, fo)
    assert it.tags[dim] == "o2"
    w.add_paths([str(f)])                                        # already in the list
    app.processEvents()
    assert len(w.items) == 1
    w.close()


def test_real_pdf_render(app, tmp_path):
    pytest.importorskip("PySide6.QtWebEngineCore")
    from igloo_app.ui.mail_render import MailRenderer
    r = MailRenderer()
    out, res = tmp_path / "r.pdf", []
    r.render(uber_mail.print_html(mail(BUSINESS_HTML)), out, lambda p, ok: res.append(ok))
    assert pump(app, lambda: res, timeout=40)
    assert res == [True] and out.read_bytes().startswith(b"%PDF")


class DeferredRenderer:
    """Holds renders until flush(), like the real engine that finishes later."""
    busy = False

    def __init__(self):
        self.queue = []

    def render(self, html, out, done):
        self.queue.append((html, out, done))

    def flush(self):
        for html, out, done in self.queue:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"%PDF-1.4\n" + html.encode() + str(len(self.queue)).encode() + out.name.encode())
            done(out, True)
        self.queue.clear()


def test_same_named_receipts_in_one_batch_get_their_own_files(app, tmp_path):
    w, _ = _window(tmp_path)
    w.uber.renderer = r = DeferredRenderer()
    a, b = tmp_path / "a.eml", tmp_path / "b.eml"
    a.write_bytes(bytes(eml(BUSINESS_HTML, mid="<1@uber.com>")))
    b.write_bytes(bytes(eml(BUSINESS_HTML, mid="<2@uber.com>")))   # same day, same amount
    w.add_paths([str(a), str(b)])
    r.flush()
    assert len(w.items) == 2 and len({i.path for i in w.items}) == 2 and len({i.sha256 for i in w.items}) == 2
    w.close()


def test_folder_import_includes_emails_and_check_now_keeps_dedupe(app, tmp_path):
    w, store = _window(tmp_path)
    d = tmp_path / "saved"
    d.mkdir()
    (d / "trip.eml").write_bytes(bytes(eml(BUSINESS_HTML)))
    w.add_paths([str(d)])
    assert pump(app, lambda: len(w.items) == 1)
    w.items.clear()                                              # user removed it from the list
    w.uber.handle([(mail(BUSINESS_HTML), None)], source="Outlook", manual=True)
    app.processEvents()
    assert len(w.items) == 0                                     # a mailbox check doesn't bring it back
    w.add_paths([str(d / "trip.eml")])                           # picking the file itself does
    assert pump(app, lambda: len(w.items) == 1)
    w.close()


def test_outlook_skip_key_matches_mail_key():
    m = mail(BUSINESS_HTML, mid="<Abc@Uber.com>")
    assert uber_mail.UberMail.key_for("<Abc@Uber.com>") == m.key


def test_gateway_subject_labels_are_not_profiles():
    pers = mail(REAL_PERSONAL_HTML, subject="[EXTERNAL] [Personal] Your Thursday evening trip with Uber")
    assert uber_mail.classify(pers).status == PERSONAL
    assert uber_mail.subject_profile("[External] Your trip") == ""
    assert uber_mail.subject_profile("[EXT] [Acme Pty Ltd] Your trip") == "Acme Pty Ltd"
    assert uber_mail.classify(mail(UNSURE_HTML, subject="[EXTERNAL] Your Thursday trip")).status == UNSURE


def test_folder_receipt_interrupted_mid_render_is_retried(app, tmp_path):
    w, store = _window(tmp_path)
    w.uber.renderer = DeferredRenderer()                         # app "closes" before the render finishes
    folder = tmp_path / "Uber receipts"
    folder.mkdir()
    _write(folder, "a.eml", eml(BUSINESS_HTML, mid="<z@uber.com>"))
    w.uber.configure(True, str(folder), False, 60)
    w.uber.check_folder()
    assert len(w.items) == 0
    w.close()
    w2, _ = _window(tmp_path)                                    # next start
    w2.uber.configure(True, str(folder), False, 60)
    w2.uber.check_folder()
    assert pump(app, lambda: len(w2.items) == 1)
    w2.close()


def test_decimal_comma_totals_and_business_without_total():
    assert uber_mail.find_total("Total €34,27", "AUD") == (34.27, "EUR")
    assert uber_mail.find_total("Total €1.234,50") == (1234.5, "EUR")
    assert uber_mail.find_total("Total $1,234.50") == (1234.5, "AUD")
    v = uber_mail.classify(mail("<p>Trip type</p><p>Business</p><p>Amount due: see app</p>",
                                subject="Your Thursday trip"))
    assert v.status == BUSINESS and v.amount is None


def test_closed_window_imports_nothing_more(app, tmp_path):
    w, _ = _window(tmp_path)
    w.uber.renderer = r = DeferredRenderer()
    folder = tmp_path / "Uber receipts"
    folder.mkdir()
    _write(folder, "a.eml", eml(BUSINESS_HTML, mid="<q@uber.com>"))
    w.uber.configure(True, str(folder), False, 60)
    w.uber.check_folder()
    w.close()                                                    # sign out while rendering
    r.flush()
    assert w.items == [] and (folder / "a.eml").exists()
    w.uber.check_folder()
    assert not r.queue


def test_uber_receipts_file_into_project_folders_next_to_phone_receipts(app, tmp_path, monkeypatch):
    from igloo_app import phone_inbox as pi
    from igloo_app.models import Stage
    from igloo_app.projects import Project
    from igloo_app.store import Store
    store = Store.for_user(tmp_path, "u1")
    phone = tmp_path / "Dropbox" / "Apps" / "Igloo Receipts"
    phone.mkdir(parents=True)
    monkeypatch.setattr(pi, "default_folder", lambda *a, **k: phone)
    store.save_project(Project("IGV-1127 Monash", "2026-12-08", "2026-12-12"))
    w, _ = _window(tmp_path)
    f = tmp_path / "trip.eml"
    f.write_bytes(bytes(eml(BUSINESS_HTML)))
    w.add_paths([str(f)])
    assert pump(app, lambda: len(w.items) == 1)
    it = w.items[0]
    assert it.base_dir == str(phone)
    it.stage, it.expense_date = Stage.READ_BY_PERK, "2026-12-10"     # as if Perk had read it
    w._auto_project(it)
    assert Path(it.path).parent == phone / "IGV-1127 Monash" and Path(it.path).exists()
    w.close()


def test_earlier_uber_receipts_move_out_of_app_data_on_start(app, tmp_path, monkeypatch):
    from igloo_app import phone_inbox as pi
    from igloo_app.models import Stage
    from igloo_app.projects import Project
    from igloo_app.store import Store
    store = Store.for_user(tmp_path, "u1")
    w, _ = _window(tmp_path)                                         # no Dropbox yet: PDF in app data
    f = tmp_path / "trip.eml"
    f.write_bytes(bytes(eml(BUSINESS_HTML)))
    w.add_paths([str(f)])
    assert pump(app, lambda: len(w.items) == 1)
    it = w.items[0]
    p = Project("IGV-1127 Monash", "2026-12-08", "2026-12-12")
    store.save_project(p)
    it.stage, it.expense_date, it.project_id = Stage.READ_BY_PERK, "2026-12-10", p.id
    store.save_item(it)
    assert pi.is_inside(it.path, w.uber.out_dir)
    w.close()
    phone = tmp_path / "Dropbox" / "Apps" / "Igloo Receipts"
    phone.mkdir(parents=True)
    monkeypatch.setattr(pi, "default_folder", lambda *a, **k: phone)
    w2, _ = _window(tmp_path)
    moved = w2.items[0]
    assert Path(moved.path).parent == phone / "IGV-1127 Monash" and Path(moved.path).exists()
    w2.close()
