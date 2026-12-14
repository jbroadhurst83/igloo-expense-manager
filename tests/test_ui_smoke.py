"""Offscreen UI smoke test: main window builds, imports receipts, loads dropdowns via the worker."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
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
