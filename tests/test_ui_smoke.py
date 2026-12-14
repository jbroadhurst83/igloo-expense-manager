"""Offscreen UI smoke test: main window builds, imports receipts, loads dropdowns via the worker."""
from pathlib import Path
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6 import QtCore  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402

from igloo_app import company  # noqa: E402
from igloo_app.models import FormOptions, Option, Participant  # noqa: E402
from igloo_app.store import Store  # noqa: E402
from igloo_app.ui import worker  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def pump(app, cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end and not cond():
        app.processEvents()
        time.sleep(0.02)
    return cond()


def test_worker_delivers_on_ui_thread(app):
    import threading
    main, out = threading.get_ident(), []
    worker.run(lambda: 7, on_done=lambda r: out.append((r, threading.get_ident() == main)))
    worker.run(lambda: 1 / 0, on_failed=lambda e: out.append(type(e).__name__))
    assert pump(app, lambda: len(out) == 2)
    assert (7, True) in out and "ZeroDivisionError" in out


def test_main_window_import_and_dropdowns(app, tmp_path):
    from igloo_app.ui.main_window import MainWindow

    class Svc:
        def recent_open_draft_id(self):
            return "e1"

        def form_options(self, eid):
            return FormOptions(categories=[Option("ProjectLunch", "Project - Lunch")],
                               cost_objects=[Option("c1", "Project Delivery")], tags={},
                               currencies=["AUD"], loaded_from_expense=eid)

    rec = tmp_path / "receipts"
    rec.mkdir()
    img = QImage(60, 90, QImage.Format.Format_RGB32)
    for i, colour in enumerate(("white", "gray")):
        img.fill(QColor(colour))
        img.save(str(rec / f"r{i}.png"))
    (rec / "notes.txt").write_text("ignored")
    store = Store.for_user(tmp_path, "u1")
    w = MainWindow(Svc(), store, company.load(tmp_path), Participant(email="me@x.com", name="Me"), "Me", lambda: None)
    w.add_paths([str(rec)])
    w.add_paths([str(rec / "r0.png")])        # same file again is skipped
    assert w.model.rowCount() == 2
    assert pump(app, lambda: w.fo is not None and w.fo.loaded_from_expense == "e1")
    assert [p.email for p in w.items[0].participants] == ["me@x.com"]
    assert len(store.load_items()) == 2
    # Before sending, the form hides what Perk reads and never writes those fields.
    w.table.selectRow(0)
    app.processEvents()
    assert w.form.receipt_box.isHidden() and not w.form.pending.isHidden()
    w.form.comment.setPlainText("Lunch with client")
    it = w.items[0]
    assert it.comment == "Lunch with client" and it.expense_date == "" and it.total_amount is None
    w.close()


def test_reimported_unconfirmed_receipt_needs_check(app, tmp_path):
    from igloo_app.models import ExpenseItem, Stage
    from igloo_app.ui.main_window import MainWindow

    class Svc:
        def recent_open_draft_id(self):
            return None

    f = tmp_path / "r.png"
    img = QImage(10, 10, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    img.save(str(f))
    store = Store.for_user(tmp_path, "u2")
    from igloo_app.models import sha256_file
    store.record(ExpenseItem(path=str(f), sha256=sha256_file(f)), Stage.AMBIGUOUS, "in flight")
    store.delete_item(store.load_items()[0].id)
    w = MainWindow(Svc(), store, company.load(tmp_path), Participant(email="me@x.com"), "Me", lambda: None)
    w.add_paths([str(f)])
    assert w.items[0].stage == Stage.AMBIGUOUS
    w.close()


def test_landscape_receipt_previews_in_portrait(app, tmp_path):
    from igloo_app.ui.preview import ReceiptPreview
    f = tmp_path / "wide.png"
    img = QImage(300, 100, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    img.save(str(f))
    p = ReceiptPreview()
    p.resize(400, 600)
    p.show_file(str(f))
    pm = p.image.pixmap()
    assert pm.height() > pm.width()          # stood up
    p._rotate()                               # user can still turn it
    pm = p.image.pixmap()
    assert pm.width() > pm.height()


def test_projects_assign_and_file_receipts(app, tmp_path):
    from pathlib import Path
    from igloo_app.models import Stage
    from igloo_app.projects import Project
    from igloo_app.ui.main_window import MainWindow
    from igloo_app.ui.projects_dialog import ProjectsDialog

    class Svc:
        def recent_open_draft_id(self):
            return None

    rec = tmp_path / "Receipts"
    rec.mkdir()
    img = QImage(60, 90, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    img.save(str(rec / "taxi.png"))
    store = Store.for_user(tmp_path, "u3")
    w = MainWindow(Svc(), store, company.load(tmp_path), Participant(email="me@x.com"), "Me", lambda: None)
    w.add_paths([str(rec)])
    it = w.items[0]
    it.stage, it.expense_date = Stage.READ_BY_PERK, "2026-11-02"
    store.save_project(Project("IGV-1127 Monash", "2026-11-01", "2026-11-05"))
    w.reload_projects()
    assert it.project_id and Path(it.path).parent == rec / "IGV-1127 Monash"
    assert it.comment.startswith("IGV-1127 Monash")
    assert w.model.item(0, 3).text() == "IGV-1127 Monash"
    d = ProjectsDialog(w.cfg, w.fo, store, w)
    assert d.list.count() == 1
    d.close()
    w.close()


def test_light_theme_survives_windows_dark_mode_and_wheel_scrolls_form(app):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QPalette, QWheelEvent
    from igloo_app.ui import theme
    from pathlib import Path
    from igloo_app.ui.form import ExpenseForm
    dark = QPalette()
    dark.setColor(QPalette.ColorRole.Window, QColor("#1e1e1e"))
    app.setPalette(dark)
    theme.apply(app)
    assert app.palette().color(QPalette.ColorRole.Window).lightness() > 200
    f = ExpenseForm(company.load(Path("/nonexistent")), lambda: None)
    f.resize(400, 300)
    f.show()
    app.processEvents()
    sb = f.verticalScrollBar()
    assert sb.maximum() > 0
    assert not f.body.isEnabled() and f.isEnabled() and sb.isEnabled()   # greyed, but still scrolls
    f.body.setEnabled(True)
    cb = f.category
    cb.addItems(["a", "b", "c"])
    cb.setCurrentIndex(0)
    pos = QPointF(5, 5)
    ev = QWheelEvent(pos, cb.mapToGlobal(pos), QPoint(0, 0), QPoint(0, -120), Qt.MouseButton.NoButton,
                     Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    app.sendEvent(cb, ev)
    assert cb.currentIndex() == 0 and sb.value() > 0   # page scrolled, dropdown untouched
    f.close()


def test_projects_dialog_reguesses_perk_code_while_typing(app, tmp_path):
    from pathlib import Path
    from igloo_app.ui.projects_dialog import ProjectsDialog
    cfg = company.load(Path("/nonexistent"))
    dim = cfg.field("project").dimension
    fo = FormOptions(tags={dim: [Option("short", "IGV112"), Option("exact", "IGV1127")]})
    store = Store.for_user(tmp_path, "u")
    d = ProjectsDialog(cfg, fo, store, None)
    d._new()
    for n in range(1, len("IGV-1127 Monash") + 1):
        d.name.setText("IGV-1127 Monash"[:n])
        d._name_edited(d.name.text())
    assert d.perk.currentData() == "exact"
    d.perk.setCurrentIndex(d.perk.findData("short"))
    d.perk.activated.emit(d.perk.currentIndex())   # user picks one: typing no longer overrides it
    d._name_edited("IGV-1127 Monash!")
    assert d.perk.currentData() == "short"
    d.close()


def test_status_draft_tick_and_submitted_leaves_list(app, tmp_path, monkeypatch):
    """Draft once Perk has read it; green tick once Perk saved it; gone (file in Submitted) once submitted."""
    from igloo_app.models import ExpenseItem, Stage, sha256_file
    from igloo_app.ui.main_window import SAVED, MainWindow

    class Svc:
        def __init__(self):
            self.status = {}

        def recent_open_draft_id(self):
            return None

        def submit_expense(self, eid):
            self.status[eid] = 2 if eid != "E3" else 0   # E3: Perk leaves it in draft
            return {}

        def get_expense(self, eid):
            return {"id": eid, "status": self.status.get(eid, 0)}

    rec = tmp_path / "receipts"
    rec.mkdir()
    store = Store.for_user(tmp_path, "u1")
    img = QImage(60, 90, QImage.Format.Format_RGB32)
    stages = [Stage.READ_BY_PERK, Stage.PARTICIPANTS_SAVED, Stage.PARTICIPANTS_SAVED, Stage.SUBMITTED]
    for i, st in enumerate(stages):
        img.fill(QColor(20 * i, 0, 0))
        f = rec / f"r{i}.png"
        img.save(str(f))
        it = ExpenseItem(path=str(f), sha256=sha256_file(f), stage=st, perk_expense_id=f"E{i}",
                         merchant=f"Shop {i}", dirty=st == Stage.READ_BY_PERK, comment="c")
        store.save_item(it)
    svc = Svc()
    w = MainWindow(svc, store, company.load(tmp_path), Participant(email="me@x.com", name="Me"), "Me", lambda: None)
    # The receipt submitted earlier is not in the main list.
    assert [it.merchant for it in w.items] == ["Shop 0", "Shop 1", "Shop 2"]
    status = lambda r: (w.model.item(r, 4).text(), bool(w.model.item(r, 4).data(SAVED)))
    assert status(0) == ("Draft", False)
    assert status(1) == ("", True) and status(2) == ("", True)   # green tick

    # Editing a saved receipt turns the tick back into Draft until it is saved again.
    w.table.selectRow(1)
    app.processEvents()
    w.form.comment.setPlainText("changed")   # a real edit in the details panel
    assert w.items[1].dirty and status(1) == ("Draft", False)
    w.items[1].dirty = False
    w.items[1].comment = "c"

    warnings = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", lambda *a, **k: QtWidgets.QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *a, **k: warnings.append(a[2]))
    w._refresh_table()
    for r in (1, 2):
        w.model.item(r, 0).setCheckState(QtCore.Qt.CheckState.Checked)
    svc.status = {}
    w.items[2].perk_expense_id = "E3"
    w.submit()
    assert pump(app, lambda: not w.busy and warnings)
    # Confirmed by Perk: removed from the list and moved into Submitted.
    assert [it.merchant for it in w.items] == ["Shop 0", "Shop 2"]
    moved = next(it for it in w.submitted if it.merchant == "Shop 1")
    assert moved.stage == Stage.SUBMITTED and os.path.dirname(moved.path).endswith("Submitted")
    assert os.path.exists(moved.path) and not os.path.exists(rec / "r1.png")
    # Not confirmed: stays, shows the error, file untouched.
    left = w.items[1]
    assert left.stage == Stage.PARTICIPANTS_SAVED and "draft" in left.last_error
    assert os.path.exists(rec / "r2.png") and "Shop 2" not in warnings[0] and "r2.png" in warnings[0]
    w.close()


def test_submitted_receipt_whose_file_is_gone_stays_listed(app, tmp_path, monkeypatch):
    from igloo_app.models import ExpenseItem, Stage
    from igloo_app.ui.main_window import MainWindow

    class Svc:
        def recent_open_draft_id(self):
            return None

        def submit_expense(self, eid):
            return {"status": 2}

    store = Store.for_user(tmp_path, "u1")
    store.save_item(ExpenseItem(path=str(tmp_path / "gone.png"), sha256="x", stage=Stage.PARTICIPANTS_SAVED,
                                perk_expense_id="E1", merchant="Shop", dirty=False, comment="c"))
    w = MainWindow(Svc(), store, company.load(tmp_path), Participant(email="me@x.com", name="Me"), "Me", lambda: None)
    warnings = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", lambda *a, **k: QtWidgets.QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *a, **k: warnings.append(a[2]))
    w.model.item(0, 0).setCheckState(QtCore.Qt.CheckState.Checked)
    w.submit()
    assert pump(app, lambda: not w.busy and warnings)
    assert [it.merchant for it in w.items] == ["Shop"]
    assert w.items[0].stage == Stage.SUBMITTED and "Couldn't find the receipt file" in w.items[0].last_error
    w.close()


def test_busy_indicator_while_perk_works(app, tmp_path, monkeypatch):
    """Spinner + 'n of m' in the bottom bar and on the receipt Perk is working on; gone when done."""
    import threading
    from igloo_app.models import ExpenseItem, Stage
    from igloo_app.ui.main_window import BUSY, MainWindow

    gate = threading.Event()

    class Svc:
        def recent_open_draft_id(self):
            return None

    store = Store.for_user(tmp_path, "u1")
    for i in range(3):
        store.save_item(ExpenseItem(path=str(tmp_path / f"r{i}.png"), sha256=str(i), stage=Stage.READ_BY_PERK,
                                    perk_expense_id=f"E{i}", merchant=f"Shop {i}"))
    w = MainWindow(Svc(), store, company.load(tmp_path), Participant(email="me@x.com", name="Me"), "Me", lambda: None)
    w._run_batch("Save to Perk", list(w.items), lambda it: gate.wait(3))
    busy = lambda r: (w.model.item(r, 4).text(), w.model.item(r, 4).data(BUSY))
    assert pump(app, lambda: busy(0) == ("Saving…", "active"))
    assert busy(1) == ("Waiting…", "queued") and busy(2) == ("Waiting…", "queued")
    assert w.busybar.isVisibleTo(w) and w.busybar.spinner.spinning and not w.summary.isVisibleTo(w)
    assert "Saving to Perk… 1 of 3" in w.busybar.label.text() and "Shop 0" in w.busybar.label.text()
    assert not w.b_save.isEnabled()
    gate.set()
    assert pump(app, lambda: not w.busy)
    assert all(w.model.item(r, 4).data(BUSY) is None for r in range(3))
    assert not w.busybar.isVisibleTo(w) and not w.busybar.spinner.spinning and w.summary.isVisibleTo(w)
    assert QtWidgets.QApplication.overrideCursor() is None
    w.close()


def test_category_only_its_draft_offers_is_not_called_unavailable(app, tmp_path, monkeypatch):
    """Perk gives each draft its own category list. A category Perk picked for one receipt that isn't in the
    cached lists is checked against that draft's lists before Save to Perk calls it unavailable."""
    from igloo_app.models import ExpenseItem, Stage
    from igloo_app.ui.main_window import MainWindow

    base = FormOptions(categories=[Option("ProjectLunch", "Project - Lunch")], cost_objects=[Option("c1", "Project Delivery")],
                       tags={}, currencies=["AUD"])
    asked = []

    class Svc:
        def recent_open_draft_id(self):
            return None

        def form_options(self, eid):
            asked.append(eid)
            return FormOptions(categories=[Option("ProjectSnacks", "Project - Snacks")], cost_objects=[], tags={},
                               currencies=["AUD"], loaded_from_expense=eid)

    store = Store.for_user(tmp_path, "u1")
    store.cache_form_options(base)
    store.save_item(ExpenseItem(path=str(tmp_path / "r.jpg"), sha256="s", stage=Stage.READ_BY_PERK, perk_expense_id="E9",
                                merchant="WHSmith", expense_date="2026-12-13", total_amount=5.5, currency="AUD",
                                category_id="ProjectSnacks", cost_center_id="c1", comment="c"))
    w = MainWindow(Svc(), store, company.load(tmp_path), Participant(email="me@x.com", name="Me"), "Me", lambda: None)
    assert pump(app, lambda: w.fo.name_of("categories", "ProjectSnacks"))   # loaded at start-up for drafts in the list
    warnings, saved = [], []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *a, **k: warnings.append(a[2]))
    monkeypatch.setattr(w.wf, "save_to_perk", lambda it, fo: saved.append(it.merchant))
    # Even if the cached lists lack it at Save time, Perk is asked first.
    w.fo = base
    w.table.selectRow(0)
    w.save_to_perk()
    w.table.selectRow(1)   # browsing elsewhere while Perk is asked must not change what gets saved
    assert pump(app, lambda: saved or warnings)
    assert saved == ["WHSmith"] and not warnings and "E9" in asked
    assert pump(app, lambda: not w.busy)
    w.close()


def test_select_all_and_deselect_all(app, tmp_path):
    from igloo_app.models import ExpenseItem
    from igloo_app.ui.main_window import MainWindow

    class Svc:
        def recent_open_draft_id(self):
            return None

    store = Store.for_user(tmp_path, "u1")
    for i in range(3):
        store.save_item(ExpenseItem(path=str(tmp_path / f"r{i}.png"), sha256=str(i)))
    w = MainWindow(Svc(), store, company.load(tmp_path), Participant(email="me@x.com", name="Me"), "Me", lambda: None)
    hdr = w.table.horizontalHeader()
    assert hdr.state == "off"
    w.model.item(1, 0).setCheckState(QtCore.Qt.CheckState.Checked)
    assert hdr.state == "some" and len(w.checked_items()) == 1
    hdr.sectionClicked.emit(0)            # header tick box: tick all
    assert len(w.checked_items()) == 3 and hdr.state == "on" and "3 ticked" in w.summary.text()
    hdr.sectionClicked.emit(0)            # again: untick all
    assert w.checked_items() == [] and hdr.state == "off"
    w.select_all()                        # Edit › Select all receipts (Ctrl+A)
    assert len(w.checked_items()) == 3
    w.deselect_all()                      # Edit › Deselect all receipts (Ctrl+Shift+A)
    assert w.checked_items() == []
    w.close()



def test_project_name_dropdown_joins_every_expenses_list(app, tmp_path):
    """Perk gives each expense its own Project Name options; the receipt's dropdown shows them all, sorted."""
    from pathlib import Path
    from igloo_app.models import ExpenseItem, Stage
    from igloo_app.ui.main_window import MainWindow
    cfg = company.load(Path("/nonexistent"))
    dim = cfg.field("project").dimension
    lists = {"D": ["MK153"], "E1": ["IGV1146", "E7051"], "R1": ["IGV1004"], "R2": ["E7051", "E7300"]}

    class Svc:
        def recent_open_draft_id(self):
            return "D"

        def recent_expense_ids(self, limit):
            return ["R1", "R2"]

        def form_options(self, eid):
            return FormOptions(tags={dim: [Option(n.lower(), n) for n in lists[eid]]}, loaded_from_expense=eid)

    store = Store.for_user(tmp_path, "u1")
    store.save_item(ExpenseItem(path=str(tmp_path / "r.jpg"), sha256="s", stage=Stage.READ_BY_PERK,
                                perk_expense_id="E1", merchant="Shell"))
    w = MainWindow(Svc(), store, cfg, Participant(email="me@x.com", name="Me"), "Me", lambda: None)
    assert pump(app, lambda: w.fo and len(w.fo.tags.get(dim, [])) == 5)
    w.table.selectRow(0)
    app.processEvents()
    cb = w.form.tag_combos[dim]
    assert [cb.itemText(i) for i in range(1, cb.count())] == ["E7051", "E7300", "IGV1004", "IGV1146", "MK153"]
    assert "5 projects from Perk" in cb.toolTip()
    w.close()


def test_messages_pop_up_in_the_middle(app, tmp_path, _no_modal_info_boxes):
    from igloo_app.ui.main_window import MainWindow

    class Svc:
        def recent_open_draft_id(self):
            return None

    w = MainWindow(Svc(), Store.for_user(tmp_path, "u1"), company.load(tmp_path),
                   Participant(email="me@x.com", name="Me"), "Me", lambda: None)
    w.send_to_perk()
    w.save_to_perk()
    w.submit()
    shown = _no_modal_info_boxes
    assert any("Nothing to send" in m for m in shown)
    assert any("Read Receipts first" in m for m in shown) and any("fully saved" in m for m in shown)
    assert w.status.currentMessage() == ""
    w.close()



def _search_window(tmp_path, searcher, svc_extra=None):
    from igloo_app.models import ExpenseItem, Stage
    from igloo_app.ui.main_window import MainWindow
    cfg = company.load(tmp_path)
    dim = cfg.field("project").dimension

    class Svc:
        def recent_open_draft_id(self):
            return None

    svc = Svc()
    for k, v in (svc_extra or {}).items():
        setattr(svc, k, v)
    store = Store.for_user(tmp_path, "u1")
    store.cache_form_options(FormOptions(tags={dim: [Option("p1146", "IGV1146")]}))
    store.save_item(ExpenseItem(path=str(tmp_path / "r.jpg"), sha256="s", stage=Stage.READ_BY_PERK, perk_expense_id="E1",
                                expense_url="https://app.perk.com/expenses/E1", merchant="Eat House"))
    w = MainWindow(svc, store, cfg, Participant(email="me@x.com", name="Me"), "Me", lambda: None, tag_searcher=searcher)
    w.table.selectRow(0)
    return w, store, dim


def _fake_dialog(monkeypatch, query, pick=0, seen=None):
    """Stands in for the search window: runs the search the user would type and picks a result."""
    from igloo_app.ui import main_window

    class Dlg:
        def __init__(self, label, search, parent=None, initial="", use_label=""):
            self.search, self.chosen, self.initial, self.use_label = search, None, initial, use_label
            Dlg.last = self

        def exec(self):
            rows = self.search(query)
            if seen is not None:
                seen.extend(rows)
            if not rows:
                return QtWidgets.QDialog.DialogCode.Rejected
            self.chosen = rows[pick]
            return QtWidgets.QDialog.DialogCode.Accepted

    monkeypatch.setattr(main_window, "PerkSearchDialog", Dlg)


def test_search_perk_projects_sets_the_receipt(app, tmp_path, monkeypatch, _no_modal_info_boxes):
    """Typing a keyword finds the project in Perk (as in Perk's own dropdown); it's set and kept in the list."""
    from igloo_perk.web_tags import WebTagResult
    calls = []

    def searcher(url, query, label):
        calls.append((url, query, label))
        return WebTagResult(names=["IGV1216 Shell"], ids={"IGV1216 Shell": "p1216"})

    w, store, dim = _search_window(tmp_path, searcher)
    _fake_dialog(monkeypatch, "shell")
    w.search_perk_projects()
    assert calls == [("https://app.perk.com/expenses/E1", "shell", "Project Name")]
    it = w.items[0]
    assert it.tags[dim] == "p1216" and it.dirty
    assert w.form.tag_combos[dim].currentData() == "p1216"
    assert any("IGV1216 Shell" in m and "Save to Perk" in m for m in _no_modal_info_boxes)
    # Stays in the dropdown after a refresh that replaces Perk's lists, and after a restart.
    w._use_options(FormOptions(tags={dim: [Option("p1146", "IGV1146")]}), replace=True)
    assert {o.id for o in w.fo.tags[dim]} == {"p1146", "p1216"}
    w.close()


def test_search_perk_projects_ticked_receipts_or_dropdown_only(app, tmp_path, monkeypatch, _no_modal_info_boxes):
    """Tools › Search Perk projects: ticked receipts all get the project; with none ticked or selected
    the button says "Add to dropdown" and no receipt changes."""
    from igloo_app.models import ExpenseItem, Stage
    from igloo_app.ui import main_window
    from igloo_perk.web_tags import WebTagResult
    w, store, dim = _search_window(
        tmp_path, lambda u, q, l: WebTagResult(names=["IGV1217 Chillicothe"], ids={"IGV1217 Chillicothe": "p1217"}))
    second = ExpenseItem(path=str(tmp_path / "r2.jpg"), sha256="s2", stage=Stage.READ_BY_PERK, perk_expense_id="E2",
                         expense_url="https://app.perk.com/expenses/E2", merchant="Cafe")
    w.items.append(second)
    store.save_item(second)
    w._refresh_table()
    w.set_all_checked(True)
    _fake_dialog(monkeypatch, "1217")
    w.search_perk_projects()
    assert main_window.PerkSearchDialog.last.use_label == "Use on 2 receipts"
    assert [it.tags.get(dim) for it in w.items] == ["p1217", "p1217"]
    assert any("2 receipts" in m for m in _no_modal_info_boxes)

    # The receipt's own "Search Perk" link changes only the receipt being edited, even with others ticked.
    for it in w.items:
        it.tags.pop(dim, None)
    w.table.selectRow(1)
    w.form.search_projects.emit()
    assert main_window.PerkSearchDialog.last.use_label == "Use this project"
    assert [it.tags.get(dim) for it in w.items] == [None, "p1217"]

    # A receipt removed while the search window is open isn't saved back.
    w.items[1].tags.pop(dim, None)
    w.set_all_checked(True)
    gone = w.items[0]
    real_exec = main_window.PerkSearchDialog.exec
    monkeypatch.setattr(main_window.PerkSearchDialog, "exec", lambda self: (w.items.remove(gone), real_exec(self))[1])
    w.search_perk_projects()
    assert gone.tags.get(dim) is None and w.items[0].tags.get(dim) == "p1217"
    w.items.insert(0, gone)
    monkeypatch.setattr(main_window.PerkSearchDialog, "exec", real_exec)

    for it in w.items:
        it.tags.pop(dim, None)
    w.set_all_checked(False)
    w.table.clearSelection()
    w.table.setCurrentIndex(w.model.index(-1, -1))
    w.search_perk_projects()
    assert main_window.PerkSearchDialog.last.use_label == "Add to dropdown"
    assert [it.tags.get(dim) for it in w.items] == [None, None]
    assert any("is now in the Project Name dropdown" in m for m in _no_modal_info_boxes)
    w.close()


def test_search_uses_perk_mcp_search_when_offered(app, tmp_path, monkeypatch):
    web = []
    dimname = {}

    def mcp_search(eid, q):
        return FormOptions(tags={dimname["d"]: [Option("p1211", "IGV1211 RMIT")]})

    w, store, dim = _search_window(tmp_path, lambda *a: web.append(a), {"search_form_options": mcp_search})
    dimname["d"] = dim
    rows = []
    _fake_dialog(monkeypatch, "rmit", seen=rows)
    w.search_perk_projects()
    assert rows == [("p1211", "IGV1211 RMIT")] and web == []   # no browser needed
    assert w.items[0].tags[dim] == "p1211"
    w.close()


def test_search_refuses_web_ids_that_differ_from_perks(app, tmp_path, monkeypatch):
    from igloo_perk.web_tags import WebTagResult
    w, store, dim = _search_window(
        tmp_path, lambda u, q, l: WebTagResult(names=["IGV1146"], ids={"IGV1146": "web-id"}))
    with pytest.raises(RuntimeError, match="don't match"):
        w._search_projects(dim, "Project Name", "u", "E1", "1146")
    w.close()


def test_perk_search_prompts_for_project_number(app):
    from igloo_app.ui.perk_search import PerkSearchDialog, project_number
    assert project_number("IGV-1216 Shell") == "1216" and project_number("Shell") == ""
    d = PerkSearchDialog("Project Name", lambda q: [], initial="1216")
    assert "project number" in d.tip.text() and "1216" in d.query.placeholderText()
    assert d.query.text() == "1216"
    d.close()


def test_perk_search_dialog(app):
    from igloo_app.ui.perk_search import PerkSearchDialog
    d = PerkSearchDialog("Project Name", lambda q: [("p1216", "IGV1216 Shell")] if q == "shell" else [])
    d.query.setText("shell")
    d.run_search()
    assert d.busy and d.spinner.spinning
    assert pump(app, lambda: d.results.count() == 1)
    assert not d.busy and d.b_use.isEnabled() and "1 match" in d.info.text()
    d.use()
    assert d.chosen == ("p1216", "IGV1216 Shell")
    d2 = PerkSearchDialog("Project Name", lambda q: [])
    d2.query.setText("zzz")
    d2.run_search()
    assert pump(app, lambda: not d2.busy) and "Nothing in Perk matches" in d2.info.text()


def test_perk_search_dialog_waits_for_search_before_closing(app):
    import threading
    from igloo_app.ui.perk_search import PerkSearchDialog
    gate = threading.Event()
    d = PerkSearchDialog("Project Name", lambda q: (gate.wait(3), [("p", "IGV1216 Shell")])[1])
    d.show()
    d.query.setText("shell")
    d.run_search()
    d.reject()                                   # Cancel / Esc while searching
    assert d.isVisible() and d.busy and not d.b_cancel.isEnabled()
    gate.set()
    assert pump(app, lambda: not d.busy)
    d.reject()
    assert not d.isVisible()


def test_projects_window_searches_perk_and_passes_project_to_receipts(app, tmp_path, monkeypatch, _no_modal_info_boxes):
    """In the Projects window, Search Perk sets the trip's Perk project; its receipts pick it up."""
    from igloo_app.projects import Project
    from igloo_app.ui import main_window
    from igloo_perk.web_tags import WebTagResult
    w, store, dim = _search_window(
        tmp_path, lambda u, q, l: WebTagResult(names=["IGV1216 Shell"], ids={"IGV1216 Shell": "p1216"}))
    trip = Project(name="IGV-1216 Shell", start="2026-12-13", end="2026-12-17")
    store.save_project(trip)
    it = w.items[0]
    it.project_id = trip.id           # already filed under the trip, no Perk project yet
    store.save_item(it)
    w.projects = store.load_projects()
    _fake_dialog(monkeypatch, "shell")

    class Dialog(main_window.ProjectsDialog):
        def exec(self):
            assert self.find_perk_project is not None
            self.name.setText("IGV-1216 Shell")
            self.search_perk()
            assert main_window.PerkSearchDialog.last.initial == "1216"   # starts from the project number
            assert self.perk.currentData() == "p1216" and self.perk.currentText() == "IGV1216 Shell"
            self._save()
            return 1

    monkeypatch.setattr(main_window, "ProjectsDialog", Dialog)
    w.edit_projects()
    assert store.load_projects()[0].perk_project_id == "p1216"
    assert it.tags[dim] == "p1216" and it.dirty
    assert {o.id for o in w.fo.tags[dim]} >= {"p1216"}   # kept in the receipt dropdown too
    w.close()


def test_presets_are_gone(app, tmp_path):
    """Projects cover what Presets did: no Presets button or menu entry."""
    from PySide6.QtWidgets import QPushButton
    w, store, dim = _search_window(tmp_path, None)
    assert not [b for b in w.findChildren(QPushButton) if "Preset" in b.text()]
    assert not [a for a in w.menuBar().findChildren(type(w.menuBar().actions()[0])) if "Preset" in a.text()]
    w.close()


def test_submit_button_is_green(app, tmp_path):
    from igloo_app.ui import theme
    w, store, dim = _search_window(tmp_path, None)
    assert w.b_submit.objectName() == "Submit" and w.b_save.objectName() == "Primary"
    assert f"QPushButton#Submit {{ background: {theme.OK}" in theme.QSS
    w.close()


def test_open_receipts_folder_menu(app, tmp_path, monkeypatch):
    """File › Open receipts folder lists where receipts are filed (with their project and Submitted folders)."""
    from igloo_app.ui import main_window
    opened = []
    monkeypatch.setattr(main_window.QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()) or True)
    w, store, dim = _search_window(tmp_path, None)
    w.phone_folder = None
    assert w.receipt_folders() == [tmp_path]
    w.form.item = None
    w._fill_folders_menu()
    acts = [a for a in w.folders_menu.actions() if a.text()]
    assert [a.text() for a in acts] == [str(tmp_path)]
    acts[0].trigger()
    assert [Path(o) for o in opened] == [tmp_path]   # Qt gives forward slashes on Windows
    assert "Open receipts folder" in [a.text() for a in w.menuBar().actions()[0].menu().actions()]
    w.close()


def test_edits_save_automatically_without_a_save_button(app, tmp_path):
    """No Save locally button: every change in the form is already stored on this computer."""
    from PySide6.QtWidgets import QPushButton
    w, store, dim = _search_window(tmp_path, None)
    assert not [b for b in w.findChildren(QPushButton) if "locally" in b.text()]
    it = w.items[0]
    w.form.load(it)
    w.form.comment.setPlainText("Client dinner")
    w.form.merchant.setText("Eat House Pty")
    w.form.merchant.textEdited.emit("Eat House Pty")
    back = next(x for x in store.load_items() if x.id == it.id)
    assert back.comment == "Client dinner" and back.merchant == "Eat House Pty"
    w.close()
