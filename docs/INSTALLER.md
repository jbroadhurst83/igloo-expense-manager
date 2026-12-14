# Windows installer

Staff setup (install, Perk sign-in, phone app and Dropbox, Uber flow) is in the
**Igloo Expense Manager setup guide** doc. This page is for whoever builds the installer.

## What gets built

`IglooExpenseManager-Setup-<version>.exe` (Inno Setup), wrapping a PyInstaller one-folder build of
`igloo_app`. It installs per user into `%LOCALAPPDATA%\Programs\Igloo Expense Manager` (no admin
rights), adds a Start menu entry and an optional desktop shortcut, and shows a **Get the phone app**
page with a QR code for the Android app. Upgrades install over the old version; user data in
`%LOCALAPPDATA%\IglooExpenseManager` and the Perk sign-in are kept. Nothing secret is packaged.

The version is `CLIENT_VERSION` in `igloo_perk/config.py`.

## Android app link

Set the repository variable `ANDROID_APP_URL` (Settings › Secrets and variables › Actions ›
Variables) to a permanent public `https://` download link for the APK, for example a Dropbox shared
link ending `dl=1`. The build writes it to `igloo_app/assets/phone-app.json` (committed empty) and
makes the installer's QR code from it. If the variable is unset, the workflow uses the default link written in it. Without it the installer and **Help › Get the phone app** say
the link hasn't been set up. An admin can override it per PC with `company.json`:
`{"phone_app": {"android_url": "https://..."}}`.

## Building

- **GitHub Actions** (`.github/workflows/windows-installer.yml`): every push to `main` or a
  `claude/*` branch, or **Run workflow**. Tests, PyInstaller, `--self-test` of the packaged exe
  (Qt, browser engine PDF render, Playwright driver, assets), Inno Setup. The installer replaces the
  one on the **Installer preview** pre-release; a `v*` tag publishes a normal release instead.
- **On a Windows PC**: Python 3.12 + [Inno Setup 6](https://jrsoftware.org/isdl.php), then
  `set ANDROID_APP_URL=https://...` (optional) and `packaging\build-installer.bat`.
  Output: `packaging\dist\`.

| File | Role |
|---|---|
| `packaging/make_assets.py` | Icon, installer header image, QR bitmap, version resource |
| `packaging/igloo-expense-manager.spec` | PyInstaller build (drops Qt QML and non-English translations) |
| `packaging/launch.py` | Entry point; `--self-test REPORT.txt` checks the packaged app |
| `packaging/installer.iss` | Inno Setup script, including the phone app page |

The installer is not code-signed, so Windows SmartScreen shows "Windows protected your PC" until a
code-signing certificate is added (`SignTool` in `installer.iss` and signing the exe).
