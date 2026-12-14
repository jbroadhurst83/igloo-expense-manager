"""Add participants to a Perk DRAFT expense through the Perk web form.

Perk MCP cannot set participants, so this drives only the Participants picker
on the expense page (accessible combobox "Participants*"), then clicks
"Save draft". It never clicks Submit or Delete. Success is verified separately
through the official MCP query, not by trusting the page.

Selectors come from the live accessibility tree captured by participants-probe:
  combobox "Participants*" -> listbox -> option "<initial> <Name> <email> · <company>"
  chips expose button "Remove <Name>"; footer has buttons "Save draft" / "Submit".
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from .web_probe import LOGIN_WAIT_SECONDS, PROFILE_LOCK, browser_profile_dir

PICKER = re.compile(r"^Participants")


@dataclass
class ParticipantResult:
    added: list[str] = field(default_factory=list)
    already_present: list[str] = field(default_factory=list)
    not_found: list[str] = field(default_factory=list)
    saved: bool = False
    save_status: int | None = None
    notes: list[str] = field(default_factory=list)


def _option_name(text: str) -> str:
    """'P\\n\\nPeter Smith\\npeter.smith@x · Co' -> 'Peter Smith'."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if len(lines) >= 2 and len(lines[0]) <= 2:
        lines = lines[1:]
    return lines[0] if lines else text.strip()


def _wait_for_form(page, expense_url: str) -> bool:
    from playwright.sync_api import TimeoutError as PwTimeout

    picker = page.get_by_role("combobox", name=PICKER)
    try:
        picker.wait_for(timeout=15_000)
        return True
    except PwTimeout:
        print(f"Sign in to Perk in the browser window ({LOGIN_WAIT_SECONDS // 60} minutes).")
    deadline = time.time() + LOGIN_WAIT_SECONDS
    while time.time() < deadline:
        try:
            picker.wait_for(timeout=5_000)
            return True
        except PwTimeout:
            if "/expenses/" in page.url and "login" not in page.url.lower():
                page.goto(expense_url)
    return False


def add_participants(expense_url: str, emails: list[str], headless: bool = False, channel: str = "msedge") -> ParticipantResult:
    from playwright.sync_api import TimeoutError as PwTimeout
    from playwright.sync_api import sync_playwright

    res = ParticipantResult()
    with PROFILE_LOCK, sync_playwright() as pw:
        try:
            ctx = pw.chromium.launch_persistent_context(str(browser_profile_dir()), channel=channel, headless=headless)
        except Exception:
            ctx = pw.chromium.launch_persistent_context(str(browser_profile_dir()), headless=headless)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            page.goto(expense_url)
            if not _wait_for_form(page, expense_url):
                res.notes.append("Timed out waiting for Perk sign-in.")
                return res
            if page.get_by_role("button", name="Save draft").count() == 0:
                res.notes.append("No 'Save draft' button: the expense is probably not a draft. Nothing changed.")
                return res

            picker = page.get_by_role("combobox", name=PICKER)
            changed = False
            for email in emails:
                picker.click()
                page.keyboard.press("Control+A")
                page.keyboard.type(email, delay=40)
                option = page.get_by_role("listbox").get_by_role("option").filter(has_text=email)
                try:
                    option.first.wait_for(timeout=10_000)
                except PwTimeout:
                    res.not_found.append(email)
                    page.keyboard.press("Escape")
                    continue
                name = _option_name(option.first.inner_text())
                if page.get_by_role("button", name=f"Remove {name}").count():
                    res.already_present.append(email)
                    page.keyboard.press("Escape")
                    continue
                option.first.click()
                try:
                    page.get_by_role("button", name=f"Remove {name}").wait_for(timeout=5_000)
                    res.added.append(email)
                    changed = True
                except PwTimeout:
                    res.notes.append(f"Clicked {email} but no chip appeared.")
                page.keyboard.press("Escape")

            if changed:
                with page.expect_response(
                    lambda r: "expense-service" in r.url and r.request.method in ("PUT", "PATCH", "POST")
                    and "/expenses/" in r.url and "query" not in r.url and "notifications" not in r.url
                    and "compute-flags" not in r.url,
                    timeout=20_000,
                ) as resp_info:
                    page.get_by_role("button", name="Save draft").click()
                resp = resp_info.value
                res.save_status = resp.status
                res.saved = resp.status < 400
                page.wait_for_timeout(1500)
        except PwTimeout as e:
            res.notes.append(f"Timed out: {e}")
        finally:
            ctx.close()
    return res
