"""Build-time assets for the Windows app and installer.

    python packaging/make_assets.py [--android-url URL]

Writes:
- igloo_app/assets/phone-app.json  the Android download link the app shows (only when --android-url is given)
- packaging/build/app.ico          window/taskbar/installer icon (white Igloo mark on navy)
- packaging/build/phone-qr.bmp     QR code for the installer's "Get the phone app" page
- packaging/build/wizard-small.bmp Igloo mark for the installer header
- packaging/build/version.txt      app version, read by the installer script
- packaging/build/file-version.txt Windows file properties for the .exe
Nothing secret goes into any of these.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from igloo_app import phone_app  # noqa: E402
from igloo_perk.config import CLIENT_VERSION  # noqa: E402

NAVY = (0, 32, 50, 255)
OUT = ROOT / "packaging" / "build"

# Windows file properties for IglooExpenseManager.exe (PyInstaller version resource).
FILE_VERSION = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=({nums}), prodvers=({nums})),
  kids=[StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Igloo Vision'),
      StringStruct('FileDescription', 'Igloo Expense Manager'),
      StringStruct('FileVersion', '{ver}'),
      StringStruct('ProductName', 'Igloo Expense Manager'),
      StringStruct('ProductVersion', '{ver}'),
      StringStruct('OriginalFilename', 'IglooExpenseManager.exe')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
"""


def icon_image(size: int) -> Image.Image:
    logo = Image.open(ROOT / "igloo_app" / "assets" / "igloo-logo-white.png").convert("RGBA")
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((0, 0, size - 1, size - 1), radius=size * 48 // 256, fill=NAVY)
    inner = size * 200 // 256
    logo.thumbnail((inner, inner), Image.LANCZOS)
    im.alpha_composite(logo, ((size - logo.width) // 2, (size - logo.height) // 2))
    return im


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--android-url", default=None, help="public download link for the Android APK")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    if args.android_url is not None:
        url = args.android_url.strip()
        if url and not url.lower().startswith("https://"):
            ap.error("--android-url must be an https:// link")
        if any(c in url for c in "'\"<> "):
            ap.error("--android-url must not contain quotes, spaces or angle brackets")
        phone_app.BUNDLED.write_text(json.dumps({"android_url": url}) + "\n", encoding="utf-8")
    url = phone_app.android_url()

    icon_image(256).save(OUT / "app.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    small = Image.new("RGB", (110, 110), (255, 255, 255))
    small.paste(icon_image(96), (7, 7), icon_image(96))
    small.save(OUT / "wizard-small.bmp")

    qr_path = OUT / "phone-qr.bmp"
    if url:
        import io

        import segno
        # Keep the code crisp (whole pixels per module) and under ~190 px so it fits the wizard page.
        modules = segno.make(url, error="m").symbol_size(scale=1, border=4)[0]
        qr = Image.open(io.BytesIO(phone_app.qr_png(url, scale=max(3, 190 // modules)))).convert("RGB")
        qr.save(qr_path)
        print(f"Phone app QR code for {url}")
    else:
        qr_path.unlink(missing_ok=True)
        print("No Android download link set: the installer will say the link isn't set up yet.")
    (OUT / "version.txt").write_text(CLIENT_VERSION, encoding="utf-8")
    (OUT / "file-version.txt").write_text(FILE_VERSION.format(
        nums=", ".join((CLIENT_VERSION.split(".") + ["0"] * 4)[:4]), ver=CLIENT_VERSION), encoding="utf-8")
    (OUT / "android-url.txt").write_text(url, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
