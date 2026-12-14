"""Phone receipts folder (Dropbox) pickup."""
import os
import time

import pytest

from igloo_app import phone_inbox

EXTS = {".jpg", ".png", ".pdf"}


def _file(path, data=b"x", age=60):
    path.write_bytes(data)
    t = time.time() - age
    os.utime(path, (t, t))
    return path


def test_dropbox_roots_from_info_json(tmp_path):
    import json
    biz, personal = tmp_path / "Dropbox (Igloo)", tmp_path / "Dropbox"
    biz.mkdir(), personal.mkdir()
    local = tmp_path / "Local"
    (local / "Dropbox").mkdir(parents=True)
    (local / "Dropbox" / "info.json").write_text(json.dumps(
        {"personal": {"path": str(personal)}, "business": {"path": str(biz)}}))
    env = {"LOCALAPPDATA": str(local), "USERPROFILE": str(tmp_path / "home")}
    assert phone_inbox.dropbox_roots(env) == [biz, personal]
    assert phone_inbox.default_folder(env) is None          # appears once the phone app connects
    (personal / "Apps" / "Igloo Receipts").mkdir(parents=True)
    assert phone_inbox.default_folder(env) == personal / "Apps" / "Igloo Receipts"


def test_dropbox_roots_fallback_to_home(tmp_path):
    (tmp_path / "Dropbox").mkdir()
    assert phone_inbox.dropbox_roots({"USERPROFILE": str(tmp_path)}) == [tmp_path / "Dropbox"]
    assert phone_inbox.dropbox_roots({"USERPROFILE": str(tmp_path / "none")}) == []


def test_scan_top_level_new_settled_receipts_only(tmp_path):
    a = _file(tmp_path / "receipt-20261211-090000.jpg", age=120)
    b = _file(tmp_path / "receipt-20261211-100000.jpg", age=60)
    _file(tmp_path / "syncing.jpg", age=1)                  # Dropbox still writing
    _file(tmp_path / "empty.jpg", data=b"", age=60)
    _file(tmp_path / "notes.txt", age=60)
    _file(tmp_path / ".hidden.jpg", age=60)
    (tmp_path / "IGV-1127 Monash").mkdir()
    _file(tmp_path / "IGV-1127 Monash" / "filed.jpg", age=60)   # filed into a project: never re-imported
    found = phone_inbox.scan(tmp_path, set(), EXTS)
    assert [p for p, _ in found] == [a, b]
    seen = {k for _, k in found}
    assert phone_inbox.scan(tmp_path, seen, EXTS) == []


def test_scan_missing_folder(tmp_path):
    assert phone_inbox.scan(tmp_path / "gone", set(), EXTS) == []


def test_main_window_imports_from_phone_folder(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtGui import QColor, QImage

    from igloo_app import company
    from igloo_app.models import Participant
    from igloo_app.store import Store
    from igloo_app.ui.main_window import MainWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    class Svc:
        def recent_open_draft_id(self):
            return None

    inbox = tmp_path / "Dropbox" / "Apps" / "Igloo Receipts"
    inbox.mkdir(parents=True)
    img = QImage(60, 90, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    img.save(str(inbox / "receipt-1.jpg"))
    t = time.time() - 60
    os.utime(inbox / "receipt-1.jpg", (t, t))
    for k in ("LOCALAPPDATA", "APPDATA"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("USERPROFILE", str(tmp_path))   # Dropbox\Apps\Igloo Receipts is found by itself
    store = Store.for_user(tmp_path, "u1")
    w = MainWindow(Svc(), store, company.load(tmp_path), Participant(email="me@x.com", name="Me"), "Me", lambda: None)
    w.check_phone_folder()
    assert [os.path.basename(i.path) for i in w.items] == ["receipt-1.jpg"]
    # A file that can't be read yet is retried on the next scan.
    import igloo_app.ui.main_window as mw
    late = inbox / "receipt-2.jpg"
    img.fill(QColor("gray"))
    img.save(str(late))
    os.utime(late, (t, t))
    real = mw.sha256_file
    mw.sha256_file = lambda f: (_ for _ in ()).throw(OSError("locked")) if f.endswith("receipt-2.jpg") else real(f)
    try:
        w.check_phone_folder()
    finally:
        mw.sha256_file = real
    assert len(w.items) == 1
    w.check_phone_folder()
    assert sorted(os.path.basename(i.path) for i in w.items) == ["receipt-1.jpg", "receipt-2.jpg"]
    # Removed by the user: stays removed on the next scan.
    w.items.clear()
    w.check_phone_folder()
    assert w.items == []
    w.close()
    app.processEvents()


def test_phone_folder_found_once_it_appears(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from igloo_app import company
    from igloo_app.models import Participant
    from igloo_app.store import Store
    from igloo_app.ui.main_window import MainWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    class Svc:
        def recent_open_draft_id(self):
            return None

    od = tmp_path / "Dropbox"
    od.mkdir()
    for k in ("LOCALAPPDATA", "APPDATA"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    w = MainWindow(Svc(), Store.for_user(tmp_path, "u1"), company.load(tmp_path),
                   Participant(email="me@x.com", name="Me"), "Me", lambda: None)
    assert w.phone_folder is None
    said = []
    monkeypatch.setattr(w, "_phone_notice", lambda text: said.append(text) or False)
    w._say_if_no_phone_folder()   # a clear pop-up, not a setting to fill in
    assert len(said) == 1 and "Apps › Igloo Receipts" in said[0]
    assert not [a for a in w.menuBar().findChildren(type(w.menuBar().actions()[0])) if "Phone receipts" in a.text()]
    (od / "Apps" / "Igloo Receipts").mkdir(parents=True)   # the phone app connects, Dropbox syncs
    w.check_phone_folder()
    assert w.phone_folder == od / "Apps" / "Igloo Receipts"
    assert w._phone_watch.directories() == [str(od / "Apps" / "Igloo Receipts")]
    w._say_if_no_phone_folder()
    assert len(said) == 1   # found: nothing to say
    w.close()
    app.processEvents()


def test_iphone_user_can_turn_off_phone_reminder(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets
    from igloo_app import company
    from igloo_app.models import Participant
    from igloo_app.store import Store
    from igloo_app.ui.main_window import MainWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    class Svc:
        def recent_open_draft_id(self):
            return None

    for k in ("LOCALAPPDATA", "APPDATA"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    store = Store.for_user(tmp_path, "u1")
    w = MainWindow(Svc(), store, company.load(tmp_path), Participant(email="me@x.com", name="Me"), "Me", lambda: None)
    said = []
    monkeypatch.setattr(w, "_phone_notice", lambda text: said.append(text) or True)   # "I don't use the Android app"
    w._say_if_no_phone_folder()
    w._say_if_no_phone_folder()
    assert len(said) == 1 and "Dropbox isn't set up" in said[0]
    w.close()
    app.processEvents()
    app.processEvents()


def test_delete_phone_receipts_both_ways(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QMessageBox

    from igloo_app import company
    from igloo_app.models import Participant
    from igloo_app.store import Store
    from igloo_app.ui.main_window import MainWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    class Svc:
        def recent_open_draft_id(self):
            return None

    inbox = tmp_path / "Dropbox" / "Apps" / "Igloo Receipts"
    inbox.mkdir(parents=True)
    img = QImage(60, 90, QImage.Format.Format_RGB32)
    t = time.time() - 60
    for i, colour in enumerate(("white", "gray", "black")):
        img.fill(QColor(colour))
        img.save(str(inbox / f"r{i}.jpg"))
        os.utime(inbox / f"r{i}.jpg", (t, t))
    for k in ("LOCALAPPDATA", "APPDATA"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    store = Store.for_user(tmp_path, "u1")
    w = MainWindow(Svc(), store, company.load(tmp_path), Participant(email="me@x.com", name="Me"), "Me", lambda: None)
    w.check_phone_folder()
    assert len(w.items) == 3

    # Deleted on the laptop: gone from the list and from Dropbox.
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.Yes)
    target = next(i for i in w.items if i.path.endswith("r0.jpg"))
    monkeypatch.setattr(w, "target_items", lambda: [target])
    w.remove_selected()
    assert "can't be undone" in asked[0]
    assert not (inbox / "r0.jpg").exists() and len(w.items) == 2

    # Sent to Perk: removing keeps the file.
    sent = next(i for i in w.items if i.path.endswith("r1.jpg"))
    sent.perk_expense_id = "exp1"
    monkeypatch.setattr(w, "target_items", lambda: [sent])
    w.remove_selected()
    assert (inbox / "r1.jpg").exists() and len(w.items) == 1

    # Deleted on the phone: the next scan drops it.
    (inbox / "r2.jpg").unlink()
    w.check_phone_folder()
    assert w.items == []
    w.close()
    app.processEvents()
