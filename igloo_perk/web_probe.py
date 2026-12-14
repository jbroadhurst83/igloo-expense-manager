"""Read-only look at the Perk web form's Participants field (Option D feasibility).

Opens one expense in Microsoft Edge with a dedicated, persistent profile. The
employee signs in normally (SSO/MFA untouched). The probe records the field's
accessibility tree, opens the participant picker, types a search term, records
the suggestions and the request paths the page made, then presses Escape.
It never selects a participant and never clicks Save.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import urlparse

from .config import app_data_dir

LOGIN_WAIT_SECONDS = 300
# One Perk browser at a time: every web step shares the same persistent Edge profile, which Chromium locks.
PROFILE_LOCK = __import__("threading").Lock()


def browser_profile_dir() -> Path:
    p = app_data_dir() / "perk-browser-profile"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _snap(locator) -> str:
    try:
        return locator.aria_snapshot()
    except Exception as e:  # pragma: no cover - depends on live page
        return f"(aria snapshot failed: {type(e).__name__}: {e})"


def run(expense_url: str, search: str, out: Path, channel: str = "msedge") -> dict:
    from playwright.sync_api import TimeoutError as PwTimeout
    from playwright.sync_api import sync_playwright

    result: dict = {"expense_url": expense_url, "search": search, "steps": []}
    requests: list[dict] = []

    def note(step: str, **kw):
        result["steps"].append({"step": step, **kw})
        print(f"- {step}" + (f": {kw.get('info')}" if kw.get("info") else ""))

    with sync_playwright() as pw:
        try:
            ctx = pw.chromium.launch_persistent_context(
                str(browser_profile_dir()), channel=channel, headless=False, viewport={"width": 1280, "height": 900}
            )
        except Exception:
            ctx = pw.chromium.launch_persistent_context(str(browser_profile_dir()), headless=False)
            note("browser", info="Edge not found; used bundled Chromium")
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        def on_request(req):
            if req.resource_type in ("xhr", "fetch"):
                u = urlparse(req.url)
                requests.append({"method": req.method, "host": u.netloc, "path": u.path, "t": round(time.time(), 1)})

        page.on("request", on_request)
        page.goto(expense_url)
        note("opened", info=expense_url)

        label = page.get_by_text("Participants", exact=False).first
        try:
            label.wait_for(timeout=15_000)
        except PwTimeout:
            print(f"\nSign in to Perk in the browser window (you have {LOGIN_WAIT_SECONDS // 60} minutes).")
            print("The probe continues by itself once the expense is showing.\n")
            deadline = time.time() + LOGIN_WAIT_SECONDS
            while time.time() < deadline:
                if "/expenses/" not in page.url:
                    try:
                        page.wait_for_url("**/expenses/**", timeout=5_000)
                    except PwTimeout:
                        continue
                try:
                    label.wait_for(timeout=5_000)
                    break
                except PwTimeout:
                    if "/expenses/" in page.url and "login" not in page.url:
                        page.goto(expense_url)
            else:
                note("login", info="timed out waiting for sign-in")
                ctx.close()
                return result
        note("form visible")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(out / "01-form.png"), full_page=True)
        (out / "form-aria.yaml").write_text(_snap(page.locator("body")), encoding="utf-8")

        # The participant picker: try accessible roles first, then the placeholder text.
        candidates = [
            page.get_by_role("combobox", name="Participants"),
            page.get_by_label("Participants"),
            page.get_by_placeholder("Select participants"),
            page.get_by_text("Select participants"),
        ]
        picker = None
        for i, c in enumerate(candidates):
            try:
                if c.count() and c.first.is_visible():
                    picker = c.first
                    note("picker found", info=["role combobox", "label", "placeholder", "text"][i])
                    break
            except Exception:
                continue
        if picker is None:
            note("picker not found")
            ctx.close()
            return result

        before = len(requests)
        picker.click()
        page.wait_for_timeout(1000)
        page.screenshot(path=str(out / "02-picker-open.png"))
        if search:
            page.keyboard.type(search, delay=80)
            page.wait_for_timeout(2500)
        page.screenshot(path=str(out / "03-search-results.png"))
        listbox = page.get_by_role("listbox")
        if listbox.count():
            (out / "picker-aria.yaml").write_text(_snap(listbox.first), encoding="utf-8")
            options = listbox.first.get_by_role("option")
            texts = [options.nth(i).inner_text()[:120] for i in range(min(options.count(), 15))]
            note("suggestions", info=f"{len(texts)} shown", options=texts)
        else:
            (out / "picker-aria.yaml").write_text(_snap(page.locator("body")), encoding="utf-8")
            note("no listbox role; saved whole-page tree instead")
        result["requests_during_search"] = requests[before:]

        # Leave without changing anything.
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
        note("closed picker without selecting; nothing saved")
        ctx.close()
    result["all_requests"] = requests
    (out / "participants-probe.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
