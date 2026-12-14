"""Entry point for the packaged Windows app (PyInstaller).

``IglooExpenseManager.exe --self-test REPORT.txt`` checks that the packaged
app has everything it needs (Qt and its browser engine, Playwright's driver,
the app's images) and writes the result to REPORT.txt instead of opening a
window. The build runs it before making the installer. It reads no Perk data.
"""
import sys


def self_test(report: str) -> int:
    lines, ok = [], True

    def check(name, fn):
        nonlocal ok
        try:
            lines.append(f"ok   {name}: {fn()}")
        except Exception as e:  # noqa: BLE001
            ok = False
            lines.append(f"FAIL {name}: {type(e).__name__}: {e}")

    def qt():
        import PySide6
        from PySide6 import QtWebEngineCore, QtWidgets  # noqa: F401
        return PySide6.__version__

    def assets():
        from igloo_app import phone_app
        from igloo_app.ui import theme
        missing = [p.name for p in (theme.LOGO_WHITE, phone_app.BUNDLED) if not p.exists()]
        if missing:
            raise FileNotFoundError(", ".join(missing))
        return f"phone app link {'set' if phone_app.android_url() else 'not set'}"

    def playwright():
        from playwright._impl._driver import compute_driver_executable
        from pathlib import Path
        node, cli = compute_driver_executable()
        for p in (node, cli):
            if not Path(p).is_file():
                raise FileNotFoundError(p)
        return "driver present"

    def qr():
        from igloo_app import phone_app
        return f"{len(phone_app.qr_png('https://example.com'))} bytes"

    def app_modules():
        import igloo_app.app  # noqa: F401
        import igloo_app.ui.phone_dialog  # noqa: F401
        import igloo_perk.web_participants  # noqa: F401
        import igloo_perk.web_tags  # noqa: F401
        import keyring
        return type(keyring.get_keyring()).__name__

    def email_pdf():
        # Uber emails become PDFs through Qt's browser engine: render a tiny page offline.
        import tempfile
        from pathlib import Path
        from PySide6.QtCore import QEventLoop, QTimer
        from PySide6.QtWidgets import QApplication
        from igloo_app.ui.mail_render import MailRenderer
        app = QApplication.instance() or QApplication([])  # noqa: F841
        out = Path(tempfile.mkdtemp()) / "self-test.pdf"
        loop, result = QEventLoop(), {}
        r = MailRenderer()
        r.render("<html><body><h1>Igloo self-test</h1><p>Total A$1.00</p></body></html>", out,
                 lambda p, ok: (result.update(ok=ok), loop.quit()))
        QTimer.singleShot(60_000, loop.quit)
        loop.exec()
        if not result.get("ok") or not out.is_file() or out.stat().st_size < 500:
            raise RuntimeError("no PDF produced")
        return f"{out.stat().st_size} byte PDF"

    for name, fn in (("Qt", qt), ("app modules", app_modules), ("assets", assets),
                     ("Playwright", playwright), ("QR code", qr)):
        check(name, fn)
    from igloo_app.ui.mail_render import prepare_app
    prepare_app()
    check("Uber email to PDF", email_pdf)
    with open(report, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        sys.exit(self_test(sys.argv[2]))
    from igloo_app.app import main
    sys.exit(main())
