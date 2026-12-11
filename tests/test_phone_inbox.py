"""Phone receipts folder (OneDrive) pickup."""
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


def test_onedrive_roots_prefers_work_account(tmp_path):
    work, personal = tmp_path / "OneDrive - Igloo", tmp_path / "OneDrive"
    work.mkdir(), personal.mkdir()
    env = {"OneDrive": str(personal), "OneDriveCommercial": str(work), "OneDriveConsumer": str(tmp_path / "missing")}
    assert phone_inbox.onedrive_roots(env) == [work, personal]
    assert phone_inbox.default_folder(env) is None          # folder appears after the phone's first upload
    (personal / "Igloo Receipts").mkdir()
    assert phone_inbox.default_folder(env) == personal / "Igloo Receipts"


def test_scan_top_level_new_settled_receipts_only(tmp_path):
    a = _file(tmp_path / "receipt-20261211-090000.jpg", age=120)
    b = _file(tmp_path / "receipt-20261211-100000.jpg", age=60)
    _file(tmp_path / "syncing.jpg", age=1)                  # OneDrive still writing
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


def test_main_window_imports_from_phone_folder(tmp_path):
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

    inbox = tmp_path / "OneDrive" / "Igloo Receipts"
    inbox.mkdir(parents=True)
    img = QImage(60, 90, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    img.save(str(inbox / "receipt-1.jpg"))
    t = time.time() - 60
    os.utime(inbox / "receipt-1.jpg", (t, t))
    store = Store.for_user(tmp_path, "u1")
    store.put(phone_inbox.PREF_FOLDER, str(inbox))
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

    od = tmp_path / "OneDrive"
    od.mkdir()
    monkeypatch.setenv("OneDriveCommercial", str(od))
    w = MainWindow(Svc(), Store.for_user(tmp_path, "u1"), company.load(tmp_path),
                   Participant(email="me@x.com", name="Me"), "Me", lambda: None)
    assert w.phone_folder is None
    (od / "Igloo Receipts").mkdir()                     # the phone's first upload syncs
    w.check_phone_folder()
    assert w.phone_folder == od / "Igloo Receipts"
    assert w._phone_watch.directories() == [str(od / "Igloo Receipts")]
    w.close()
    app.processEvents()
