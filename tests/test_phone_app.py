"""Phone app download link (installer QR page and Help › Get the phone app)."""
import json

from igloo_app import phone_app


def test_link_from_bundle_and_company_override(tmp_path, monkeypatch):
    bundled = tmp_path / "phone-app.json"
    monkeypatch.setattr(phone_app, "BUNDLED", bundled)
    assert phone_app.android_url(tmp_path) == ""          # nothing set anywhere
    bundled.write_text(json.dumps({"android_url": "https://example.com/a.apk"}))
    assert phone_app.android_url(tmp_path) == "https://example.com/a.apk"
    data = tmp_path / "data"
    data.mkdir()
    (data / "company.json").write_text(json.dumps({"phone_app": {"android_url": "https://example.com/b.apk"}}))
    assert phone_app.android_url(data) == "https://example.com/b.apk"
    (data / "company.json").write_text("not json")
    assert phone_app.android_url(data) == "https://example.com/a.apk"


def test_shipped_bundle_has_no_link_baked_in():
    # The link is written by the build from ANDROID_APP_URL, never committed.
    assert json.loads(phone_app.BUNDLED.read_text()) == {"android_url": ""}


def test_qr_png():
    png = phone_app.qr_png("https://example.com/a.apk")
    assert png.startswith(b"\x89PNG")


def test_dialog_with_and_without_link(tmp_path, monkeypatch):
    from PySide6 import QtWidgets
    from igloo_app.ui.phone_dialog import PhoneAppDialog
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(phone_app, "BUNDLED", tmp_path / "none.json")
    d = PhoneAppDialog(tmp_path)
    assert d.qr.pixmap().isNull()
    (tmp_path / "company.json").write_text(json.dumps({"phone_app": {"android_url": "https://example.com/a.apk"}}))
    d = PhoneAppDialog(tmp_path)
    assert not d.qr.pixmap().isNull()
