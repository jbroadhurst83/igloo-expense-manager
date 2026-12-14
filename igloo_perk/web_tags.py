"""Read every option of a Perk tag dropdown (e.g. "Project Name") from the Perk web form.

Perk's MCP form options can return a shorter Project Name list than the web form shows.
This opens one draft in the same persistent Edge profile as the participants step,
opens the dropdown, scrolls it to the end and reads every option. The option ids come
from the JSON the page itself loaded for the dropdown. It is READ-ONLY: it presses
Escape and closes; it never selects an option and never clicks Save, Submit or Delete.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator
from urllib.parse import urlparse

from .web_probe import LOGIN_WAIT_SECONDS, PROFILE_LOCK, browser_profile_dir

ID_KEYS = ("id", "optionId", "tagId", "value", "key", "uuid")
NAME_KEYS = ("name", "label", "displayName", "title", "text", "value")
MAX_SCROLLS = 400


@dataclass
class WebTagResult:
    names: list[str] = field(default_factory=list)            # every option the dropdown showed, in order
    ids: dict[str, str] = field(default_factory=dict)          # name -> option id, from the page's own data
    endpoints: list[str] = field(default_factory=list)         # request paths that carried options (for diagnosis)
    notes: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return bool(self.names) and all(n in self.ids for n in self.names)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s)).strip()


def pairs(obj: Any) -> Iterator[tuple[str, str]]:
    """Every (id, name) a JSON document holds, at any depth."""
    if isinstance(obj, dict):
        name = next((obj[k] for k in NAME_KEYS if isinstance(obj.get(k), str) and obj.get(k).strip()), None)
        oid = next((obj[k] for k in ID_KEYS if isinstance(obj.get(k), (str, int)) and str(obj.get(k)).strip()
                    and obj.get(k) != name), None)
        if name is not None and oid is not None:
            yield str(oid), _norm(name)
        for v in obj.values():
            yield from pairs(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from pairs(v)


def match_ids(names: Iterable[str], docs: Iterable[tuple[str, Any]]) -> tuple[dict[str, str], list[str]]:
    """Name -> id for the dropdown's names, from captured JSON. Ambiguous names are left out."""
    wanted = {_norm(n) for n in names}
    found: dict[str, set[str]] = {}
    endpoints: list[str] = []
    for path, doc in docs:
        hit = False
        for oid, name in pairs(doc):
            if name in wanted:
                found.setdefault(name, set()).add(oid)
                hit = True
        if hit and path not in endpoints:
            endpoints.append(path)
    return {n: next(iter(ids)) for n, ids in found.items() if len(ids) == 1}, endpoints


def _combobox(page, label: str):
    return page.get_by_role("combobox", name=re.compile(r"^\s*" + re.escape(label)))


def _wait_for_field(page, url: str, label: str, wait_for_login: bool = True) -> bool:
    from playwright.sync_api import TimeoutError as PwTimeout

    box = _combobox(page, label)
    try:
        box.first.wait_for(timeout=15_000)
        return True
    except PwTimeout:
        if not wait_for_login:   # hidden window: nobody can sign in there
            return False
        print(f"Sign in to Perk in the browser window ({LOGIN_WAIT_SECONDS // 60} minutes).")
    deadline = time.time() + LOGIN_WAIT_SECONDS
    while time.time() < deadline:
        try:
            box.first.wait_for(timeout=5_000)
            return True
        except PwTimeout:
            if "/expenses/" in page.url and "login" not in page.url.lower():
                page.goto(url)
    return False


def collect(page, listbox, seen: list[str] | None = None) -> list[str]:
    """Every option in an open dropdown, scrolling through it: virtualised lists only render what's in view."""
    seen = list(seen or [])
    still = 0
    for _ in range(MAX_SCROLLS):
        texts = [_norm(t) for t in listbox.get_by_role("option").all_inner_texts()]
        new = [t for t in texts if t and t not in seen]
        seen.extend(new)
        # Scroll a little under one screen at a time: a virtualised list only renders what's in view,
        # so jumping straight to the end would skip the middle.
        at_end = listbox.evaluate(
            "el => { if (el.scrollHeight <= el.clientHeight + 1) return null;"
            " const before = el.scrollTop; el.scrollTop = before + Math.max(el.clientHeight * 0.7, 20);"
            " return el.scrollTop === before; }")
        if at_end is None:   # the list scrolls inside another element: use the mouse wheel over it
            opts = listbox.get_by_role("option")
            if opts.count():
                opts.last.hover()
                page.mouse.wheel(0, 180)
            at_end = True
        page.wait_for_timeout(120)
        still = still + 1 if (at_end and not new) else 0
        if still >= 3:
            break
    return seen


def read_options(page, label: str) -> list[str]:
    """Open the dropdown and scroll it to the end; every option's text, in order."""
    box = _combobox(page, label).first
    box.click()
    listbox = page.get_by_role("listbox").last
    listbox.wait_for(timeout=10_000)
    seen = collect(page, listbox)
    page.keyboard.press("Escape")
    return seen


def is_search_response(response, query: str) -> bool:
    """A JSON answer to this search: its request carries the typed text (in the address or the body).
    Any other JSON arriving while typing (notifications, autosave) must not count as the search result."""
    from urllib.parse import unquote_plus

    if "json" not in (response.headers.get("content-type") or "") or response.request.method not in ("GET", "POST"):
        return False
    q = query.strip().lower()
    if not q:
        return True
    try:
        body = response.request.post_data or ""
    except Exception:   # noqa: BLE001  (binary body)
        body = ""
    return q in unquote_plus(response.url).lower() or q in unquote_plus(body).lower()


def search_options(page, label: str, query: str, settle_ms: int = 900, response_ms: int = 10_000) -> list[str]:
    """Type into the dropdown like a person would and read what Perk offers for it."""
    from playwright.sync_api import TimeoutError as PwTimeout

    box = _combobox(page, label).first
    box.click()
    page.keyboard.press("Control+A")
    # Perk searches the server after a pause in typing: wait for that answer before reading the list,
    # or a slow search would look like "no matches".
    try:
        with page.expect_response(lambda r: is_search_response(r, query), timeout=response_ms):
            page.keyboard.type(query, delay=60)
    except PwTimeout:
        pass   # the list may filter without asking the server; the settle wait below covers that
    listbox = page.get_by_role("listbox").last
    listbox.wait_for(timeout=10_000)
    last: list[str] = []
    stable = 0
    for _ in range(60):   # then wait until the results stop changing
        page.wait_for_timeout(250)
        now = [_norm(t) for t in listbox.get_by_role("option").all_inner_texts() if _norm(t)]
        stable = stable + 1 if now == last else 0
        last = now
        if stable * 250 >= settle_ms:
            break
    found = collect(page, listbox, last)   # matches beyond the first screenful
    page.keyboard.press("Escape")
    return found


def matching(names: list[str], query: str) -> list[str]:
    """Only the options that contain the keyword. Perk's dropdown also keeps recently used options at the top
    whatever you type, so those are dropped. Dashes and spaces are ignored: "IGV-1216" finds "IGV1216 Shell".
    If nothing contains it (Perk matched on something else), Perk's own results are kept."""
    squash = lambda t: re.sub(r"[\s\-_./]", "", t.lower())
    q = squash(query)
    hits = [n for n in names if q and q in squash(n)]
    return hits or names


def search_tag_options(expense_url: str, query: str, label: str = "Project Name", channel: str = "msedge") -> WebTagResult:
    """Perk's own search in the dropdown: every option matching query, with ids. Read-only.
    Runs hidden first; opens a window only if Perk wants you to sign in."""
    res = _run(expense_url, label, lambda page: search_options(page, label, query), headless=True, channel=channel)
    if res.notes and "sign-in" in res.notes[0]:
        res = _run(expense_url, label, lambda page: search_options(page, label, query), headless=False, channel=channel)
    res.names = matching(res.names, query)
    res.ids = {n: i for n, i in res.ids.items() if n in res.names}
    return res


def load_tag_options(expense_url: str, label: str = "Project Name", headless: bool = False,
                     channel: str = "msedge") -> WebTagResult:
    return _run(expense_url, label, lambda page: read_options(page, label), headless=headless, channel=channel)


def _run(expense_url: str, label: str, action, headless: bool, channel: str) -> WebTagResult:
    from playwright.sync_api import TimeoutError as PwTimeout
    from playwright.sync_api import sync_playwright

    res = WebTagResult()
    docs: list[tuple[str, Any]] = []
    host = urlparse(expense_url).hostname or ""

    def on_response(r):
        try:
            if len(docs) > 300 or "json" not in (r.headers.get("content-type") or ""):
                return
            rh = urlparse(r.url).hostname or ""
            if host and not (rh == host or rh.endswith("perk.com")):
                return
            docs.append((urlparse(r.url).path, json.loads(r.body())))
        except Exception:   # noqa: BLE001  (bodies of redirects, aborted requests)
            pass

    with PROFILE_LOCK, sync_playwright() as pw:
        try:
            ctx = pw.chromium.launch_persistent_context(str(browser_profile_dir()), channel=channel, headless=headless)
        except Exception:
            ctx = pw.chromium.launch_persistent_context(str(browser_profile_dir()), headless=headless)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.on("response", on_response)
        try:
            page.goto(expense_url)
            if not _wait_for_field(page, expense_url, label, wait_for_login=not headless):
                res.notes.append("Timed out waiting for Perk sign-in.")
                return res
            res.names = action(page)
            page.wait_for_timeout(500)   # late responses
        except PwTimeout as e:
            res.notes.append(f"Timed out: {e}")
        finally:
            ctx.close()
    res.ids, res.endpoints = match_ids(res.names, docs)
    missing = [n for n in res.names if n not in res.ids]
    if missing:
        res.notes.append(f"No option id found for {len(missing)} of {len(res.names)} names.")
    return res
