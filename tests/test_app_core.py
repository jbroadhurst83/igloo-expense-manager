import datetime as dt

import httpx
import pytest

from igloo_app import categorise
from igloo_app.company import DEFAULT
from igloo_app.models import ExpenseItem, FormOptions, Option, Participant, Preset, Stage, sha256_file
from igloo_app.service import PerkToolError, parse_form_options
from igloo_app.store import Store, merchant_key
from igloo_app.validation import validate
from igloo_app.workflow import DuplicateReceipt, Workflow

CARD_DIM = "781667f6-9229-4720-9dd8-6cf4ffe18360"

FORM_PAYLOAD = {"formOptions": {
    "categories": [{"id": "ProjectLunch", "name": "Project - Lunch"}, {"id": "InternalTaxi", "name": "Internal - Taxi"},
                   {"id": "ProjectTaxi", "name": "Project - Taxi"}],
    "costObjects": [{"id": "cc1", "name": "Project Delivery"}, {"id": "cc2", "name": "IT"}],
    "tags": {CARD_DIM: [{"id": "ccard", "name": "Company Credit Card"}, {"id": "pers", "name": "Personal Expense"}]},
    "currencies": ["AUD", "USD"],
}}


class FakeService:
    def __init__(self):
        self.calls = []
        self.expenses = {}
        self.fail_request = None
        self.fail_put = False
        self.n = 0

    def request_receipt_upload(self, name, ct, size, expense_id=""):
        self.calls.append(("request", expense_id))
        if self.fail_request:
            raise self.fail_request
        if not expense_id:
            self.n += 1
            expense_id = f"E{self.n}"
            self.expenses[expense_id] = {"id": expense_id, "isProcessing": True, "participants": []}
        return {"expenseId": expense_id, "signedUrl": "https://storage/x", "requiredHeaders": {"Content-Type": ct},
                "expenseUrl": f"https://app.perk.com/expenses/{expense_id}"}

    def put_signed(self, url, headers, data):
        self.calls.append(("put",))
        if self.fail_put:
            raise PerkToolError("HTTP 403")
        for e in self.expenses.values():
            e.update(isProcessing=False, merchant="MEL T4 Quickshots", expenseDate="2026-09-17", totalAmount=17.75,
                     currency="AUD", taxItems=[{"tax": 1.61}], categoryId="", costCenterItems=[{"id": "cc1"}],
                     notifications=[{"code": 15, "title": "expenseNotification.potentialDuplicate.title"}])

    def get_expense(self, eid):
        return self.expenses.get(eid)

    def update_expense(self, eid, patch):
        self.calls.append(("update", eid, patch))
        return {}

    def submit_expense(self, eid):
        self.calls.append(("submit", eid))
        if not getattr(self, "submit_stays_draft", False):
            self.expenses.setdefault(eid, {"id": eid})["status"] = 2   # Perk: "In approval"
        return {}


@pytest.fixture
def env(tmp_path):
    f = tmp_path / "r.jpg"
    f.write_bytes(b"\xff\xd8fakejpeg")
    store = Store(tmp_path / "db.sqlite")
    svc = FakeService()
    fo = parse_form_options(FORM_PAYLOAD, "E0")
    wf = Workflow(svc, store, DEFAULT, me=Participant(email="me@x.com"), sleep=lambda s: None)
    item = ExpenseItem(path=str(f), sha256=sha256_file(f))
    return wf, svc, store, fo, item


def test_read_with_perk_happy_path(env):
    wf, svc, store, fo, item = env
    wf.read_with_perk(item, fo)
    assert item.stage == Stage.READ_BY_PERK
    assert item.merchant == "MEL T4 Quickshots" and item.total_amount == 17.75 and item.tax == 1.61
    assert item.cost_center_id == "cc1"
    assert item.tags[CARD_DIM] == "ccard"            # default matched by NAME from live options
    assert item.category_id == "ProjectLunch"         # keyword suggestion (cafe/quickshots -> lunch)
    assert "duplicate" in item.perk_warnings[0]
    assert [s["stage"] for s in store.history()][::-1] == ["ambiguous", "upload_requested", "receipt_uploaded", "read_by_perk"]


def test_same_file_never_uploaded_twice(env):
    wf, svc, store, fo, item = env
    wf.read_with_perk(item, fo)
    again = ExpenseItem(path=item.path, sha256=item.sha256)
    with pytest.raises(DuplicateReceipt) as e:
        wf.read_with_perk(again, fo)
    assert e.value.expense_id == "E1"
    assert sum(1 for c in svc.calls if c == ("request", "")) == 1


def test_ambiguous_failure_is_not_retried(env):
    wf, svc, store, fo, item = env
    svc.fail_request = httpx.ReadTimeout("boom")
    with pytest.raises(httpx.ReadTimeout):
        wf.read_with_perk(item, fo)
    assert item.stage == Stage.AMBIGUOUS
    svc.fail_request = None
    with pytest.raises(PerkToolError):
        wf.read_with_perk(item, fo)
    assert svc.calls == [("request", "")]


def test_failed_put_reuses_same_expense(env):
    wf, svc, store, fo, item = env
    svc.fail_put = True
    with pytest.raises(PerkToolError):
        wf.read_with_perk(item, fo)
    assert item.stage == Stage.UPLOAD_REQUESTED and item.perk_expense_id == "E1"
    svc.fail_put = False
    item.__dict__.pop("_signed", None)   # simulate app restart
    wf.read_with_perk(item, fo)
    assert ("request", "E1") in svc.calls and len(svc.expenses) == 1
    assert item.stage == Stage.READ_BY_PERK


def test_save_builds_patch_and_validates(env):
    wf, svc, store, fo, item = env
    wf.read_with_perk(item, fo)
    with pytest.raises(PerkToolError, match="Comments"):
        wf.save_to_perk(item, fo)
    item.comment = "Client install Sydney"
    wf.save_to_perk(item, fo)
    _, eid, patch = [c for c in svc.calls if c[0] == "update"][0]
    assert eid == "E1"
    assert patch["cost_center_items"] == [{"id": "cc1", "pctWeight": 100}]
    assert patch["tags"] == {CARD_DIM: "ccard"} and patch["category_id"] == "ProjectLunch"
    assert item.stage == Stage.PARTICIPANTS_SAVED      # only the submitter
    assert store.preferred_category("MEL T4 QUICKSHOTS #12") == "ProjectLunch"


def test_participants_written_then_verified(env):
    wf, svc, store, fo, item = env
    wf.read_with_perk(item, fo)
    item.comment = "Team lunch"
    item.participants = [Participant(email="me@x.com"), Participant(email="Peter.Smith@x.com", name="Peter Smith")]

    def writer(url, emails):
        svc.expenses["E1"]["participants"] = [{"email": "me@x.com"}, {"email": "peter.smith@x.com"}]
    wf.participants_writer = writer
    wf.save_to_perk(item, fo)
    assert item.stage == Stage.PARTICIPANTS_SAVED
    assert store.colleagues("pete")[0].email == "peter.smith@x.com"


def test_participants_not_verified_stays_unsaved(env):
    wf, svc, store, fo, item = env
    wf.read_with_perk(item, fo)
    item.comment = "x"
    item.participants = [Participant(email="peter@x.com")]
    wf.participants_writer = lambda url, emails: None
    wf.save_to_perk(item, fo)
    assert item.stage == Stage.FIELDS_SAVED and "peter@x.com" in item.last_error
    with pytest.raises(PerkToolError):
        wf.submit(item)


def test_validation_messages():
    fo = parse_form_options(FORM_PAYLOAD)
    item = ExpenseItem(path="nope.gif", sha256="x", merchant="", expense_date="2999-01-01", total_amount=0,
                       currency="XYZ", category_id="Gone", comment="")
    # Before Perk has read the receipt, its details are not the user's job: no errors about them.
    errs = " | ".join(validate(item, fo, DEFAULT))
    for frag in ("PDF, JPG", "no longer available", "Cost object", "Comments"):
        assert frag in errs
    for frag in ("merchant", "future", "amount", "XYZ"):
        assert frag not in errs
    item.stage = Stage.READ_BY_PERK
    errs = " | ".join(validate(item, fo, DEFAULT))
    for frag in ("merchant", "future", "amount", "XYZ"):
        assert frag in errs


def test_store_roundtrip_and_presets(tmp_path):
    s = Store.for_user(tmp_path, "1656781")
    it = ExpenseItem(path="a.pdf", sha256="h", participants=[Participant(email="a@b.c")], stage=Stage.FIELDS_SAVED)
    s.save_item(it)
    back = s.load_items()[0]
    assert back.stage == Stage.FIELDS_SAVED and back.participants[0].email == "a@b.c"
    s.save_preset(Preset(name="Sydney install", tags={CARD_DIM: "ccard"}, participants=[Participant(email="p@x")]))
    assert s.load_presets()[0].participants[0].email == "p@x"
    assert (tmp_path / "users" / "1656781" / "expenses.db").exists()


def test_merchant_key_and_category_suggestions():
    assert merchant_key("UBER *TRIP 1234") == merchant_key("Uber Trip")
    fo = parse_form_options(FORM_PAYLOAD)
    assert categorise.suggest("Uber Trip", fo) in ("InternalTaxi", "ProjectTaxi")
    assert categorise.suggest("Uber Trip", fo, current="ProjectLunch") == "ProjectTaxi"
    assert categorise.suggest("Unknown Ltd", fo) is None


def test_crash_mid_request_restarts_as_check_in_perk(env):
    wf, svc, store, fo, item = env

    def die(*a, **k):
        raise KeyboardInterrupt   # app killed while Perk is answering
    svc.request_receipt_upload = die
    with pytest.raises(KeyboardInterrupt):
        wf.read_with_perk(item, fo)
    back = store.load_items()[0]
    assert back.stage == Stage.AMBIGUOUS
    with pytest.raises(PerkToolError, match="Check it in Perk"):
        wf.read_with_perk(back, fo)


def test_explicit_error_can_be_retried(env):
    wf, svc, store, fo, item = env
    svc.fail_request = PerkToolError("Perk is busy")
    with pytest.raises(PerkToolError):
        wf.read_with_perk(item, fo)
    assert item.stage == Stage.ERROR
    svc.fail_request = None
    wf.allow_retry(item)
    wf.read_with_perk(item, fo)
    assert item.stage == Stage.READ_BY_PERK and item.last_error == ""


def test_failed_put_retry_asks_for_fresh_link(env):
    wf, svc, store, fo, item = env
    svc.fail_put = True
    with pytest.raises(PerkToolError):
        wf.read_with_perk(item, fo)
    assert not hasattr(item, "_signed")
    svc.fail_put = False
    wf.read_with_perk(item, fo)
    assert ("request", "E1") in svc.calls and svc.n == 1   # same draft, new link


def test_edit_during_save_stays_dirty(env):
    wf, svc, store, fo, item = env
    wf.read_with_perk(item, fo)
    item.comment = "first"
    real = svc.update_expense

    def slow_update(eid, patch):
        item.comment = "changed while saving"
        return real(eid, patch)
    svc.update_expense = slow_update
    wf.save_to_perk(item, fo)
    assert item.dirty and item.stage == Stage.FIELDS_SAVED


def test_removed_participant_still_in_perk_blocks_saved(env):
    wf, svc, store, fo, item = env
    wf.read_with_perk(item, fo)
    item.comment = "x"
    item.participants = [Participant(email="me@x.com")]
    svc.expenses["E1"]["participants"] = [{"email": "me@x.com"}, {"email": "old@x.com"}]
    wf.save_to_perk(item, fo)
    assert item.stage == Stage.FIELDS_SAVED and "old@x.com" in item.last_error


def test_clearing_a_saved_tag_is_flagged(env):
    wf, svc, store, fo, item = env
    wf.read_with_perk(item, fo)
    item.comment = "x"
    wf.save_to_perk(item, fo)
    assert item.saved_tags == {CARD_DIM: "ccard"}
    item.tags.clear()
    assert any("can't be cleared" in e for e in validate(item, fo, DEFAULT))


def test_ambiguous_file_stays_quarantined_after_remove(env):
    wf, svc, store, fo, item = env
    svc.fail_request = httpx.ConnectError("dropped")
    with pytest.raises(httpx.ConnectError):
        wf.read_with_perk(item, fo)
    store.delete_item(item.id)
    again = ExpenseItem(path=item.path, sha256=item.sha256)
    svc.fail_request = None
    with pytest.raises(DuplicateReceipt, match="may already be in Perk"):
        wf.read_with_perk(again, fo)
    item.stage = Stage.AMBIGUOUS
    wf.allow_retry(item)            # user checked Perk: no draft
    assert store.uploaded_expense_for(item.sha256) is None


def test_changed_file_is_not_uploaded(env):
    wf, svc, store, fo, item = env
    with open(item.path, "ab") as f:
        f.write(b"edited")
    with pytest.raises(PerkToolError, match="changed after it was imported"):
        wf.read_with_perk(item, fo)
    assert svc.calls == [] and item.stage == Stage.IMPORTED


def test_participants_verified_with_perk_query_shape(env):
    """Shape seen live from expenses_query_expenses: id may be empty, email and userId present."""
    wf, svc, store, fo, item = env
    wf.read_with_perk(item, fo)
    item.comment = "x"
    item.participants = [Participant(email="me@x.com"), Participant(email="peter@x.com", user_id="42")]

    def writer(url, emails):
        svc.expenses["E1"]["participants"] = [
            {"id": "", "firstName": "Me", "email": "me@x.com", "isExternal": False, "userId": "1"},
            {"id": "", "firstName": "Peter", "email": "", "isExternal": False, "userId": "42"}]
    wf.participants_writer = writer
    wf.save_to_perk(item, fo)
    assert item.stage == Stage.PARTICIPANTS_SAVED, item.last_error


def test_clearing_saved_category_is_flagged(env):
    wf, svc, store, fo, item = env
    wf.read_with_perk(item, fo)
    item.comment = "x"
    wf.save_to_perk(item, fo)
    item.category_id = ""
    assert any("Category is already set" in e for e in validate(item, fo, DEFAULT))


def test_store_is_safe_across_threads(tmp_path):
    import threading
    s = Store.for_user(tmp_path, "t")
    items = [ExpenseItem(path=f"{i}.pdf", sha256=str(i)) for i in range(40)]
    errors = []

    def hammer(chunk):
        try:
            for _ in range(20):
                for it in chunk:
                    s.record(it, Stage.READ_BY_PERK, "x")
                    s.save_items(chunk)
        except Exception as e:   # pragma: no cover - the failure we guard against
            errors.append(e)
    ts = [threading.Thread(target=hammer, args=(items[i::4],)) for i in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors and len(s.load_items()) == 40


def test_submit_clears_old_error(env):
    wf, svc, store, fo, item = env
    wf.read_with_perk(item, fo)
    item.comment = "x"
    wf.save_to_perk(item, fo)
    item.last_error = "Perk timed out"
    wf.submit(item)
    assert item.stage == Stage.SUBMITTED and item.last_error == ""


def test_participants_already_in_perk_need_no_browser(env):
    wf, svc, store, fo, item = env
    wf.read_with_perk(item, fo)
    item.comment = "x"
    item.participants = [Participant(email="me@x.com"), Participant(email="peter@x.com")]
    svc.expenses["E1"]["participants"] = [{"email": "me@x.com"}, {"email": "peter@x.com"}]
    wf.participants_writer = None
    wf.save_to_perk(item, fo)
    assert item.stage == Stage.PARTICIPANTS_SAVED and item.last_error == ""


def test_submit_only_counts_once_perk_confirms(env):
    wf, svc, store, fo, item = env
    wf.read_with_perk(item, fo)
    item.comment = "x"
    wf.save_to_perk(item, fo)
    svc.submit_stays_draft = True
    svc.expenses[item.perk_expense_id]["status"] = 0
    with pytest.raises(PerkToolError, match="still shows this expense as a draft"):
        wf.submit(item)
    assert item.stage == Stage.PARTICIPANTS_SAVED and item.last_error
    svc.submit_stays_draft = False
    wf.submit(item)
    assert item.stage == Stage.SUBMITTED and not item.last_error


def test_submitted_status_values():
    from igloo_app.workflow import is_submitted_status
    assert not any(is_submitted_status(s) for s in (None, "", 0, 1, "0", "Draft", "needsRevision"))
    assert all(is_submitted_status(s) for s in (2, 3, "2", "InApproval", "inReview"))


def test_form_options_merge_and_knows():
    a = FormOptions(categories=[Option("ProjectLunch", "Project - Lunch")], cost_objects=[Option("cc1", "Project Delivery")],
                    tags={CARD_DIM: [Option("ccard", "Company Credit Card")]}, currencies=["AUD"])
    b = FormOptions(categories=[Option("ProjectSnacks", "Project - Snacks"), Option("ProjectLunch", "Project - Lunch")],
                    tags={CARD_DIM: [Option("pers", "Personal Expense")], "dim2": [Option("x", "X")]}, currencies=["USD"])
    item = ExpenseItem(path="r.jpg", sha256="s", category_id="ProjectSnacks", cost_center_id="cc1", tags={CARD_DIM: "ccard"})
    assert not a.knows(item)
    m = a.merged(b)
    assert m.knows(item)
    assert [c.id for c in m.categories] == ["ProjectLunch", "ProjectSnacks"]
    assert [o.id for o in m.tags[CARD_DIM]] == ["ccard", "pers"] and "dim2" in m.tags
    assert m.currencies == ["AUD", "USD"]
    assert validate(item, m, DEFAULT) == [e for e in validate(item, m, DEFAULT) if "no longer available" not in e]


def test_form_options_asks_for_every_option_perk_allows():
    from igloo_app.service import PerkService

    class Client:
        def __init__(self):
            self.args = None

        def list_tools(self):
            return [{"name": "expenses_get_expense_form_options", "inputSchema": {"properties": {
                "expense_id": {"type": "string"}, "limit": {"type": "integer", "maximum": 500}}}}]

        def call_tool(self, name, args):
            self.args = args
            return {"structuredContent": {"formOptions": {"tags": {CARD_DIM: [{"id": "a", "name": "A"}]}}}}

    c = Client()
    fo = PerkService(lambda: c).form_options("E1")
    assert c.args["limit"] == 500 and c.args["expense_id"] == "E1" and fo.tags[CARD_DIM][0].name == "A"

    class NoSchema(Client):
        def list_tools(self):
            raise RuntimeError("no")

    c2 = NoSchema()
    PerkService(lambda: c2).form_options("E2")
    assert "limit" not in c2.args   # never send an argument Perk didn't declare
