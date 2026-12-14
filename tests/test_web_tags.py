"""The Project Name reader against a local stand-in for Perk's virtualised dropdown (no Perk account used)."""
import json
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from igloo_perk.web_tags import match_ids, pairs, read_options

NAMES = [f"IGV{1180 + i} Project {i}" for i in range(40)] + ["IGV1216 Shell"]


def test_pairs_and_match_ids():
    doc = {"data": {"items": [{"id": "t1", "label": "IGV1216 Shell"}, {"tagId": "t2", "name": "IGV1211  RMIT"}],
                    "meta": {"id": "x", "name": "Project Name"}}}
    assert ("t1", "IGV1216 Shell") in list(pairs(doc))
    ids, eps = match_ids(["IGV1216 Shell", "IGV1211 RMIT", "Missing"], [("/api/tags", doc), ("/api/other", {"a": 1})])
    assert ids == {"IGV1216 Shell": "t1", "IGV1211 RMIT": "t2"} and eps == ["/api/tags"]
    # The same name with two different ids is ambiguous: left out rather than guessed.
    ids, _ = match_ids(["A"], [("/1", [{"id": "1", "name": "A"}]), ("/2", [{"id": "2", "name": "A"}])])
    assert ids == {}


@pytest.fixture(params=["perk_tag_form.html", "perk_tag_form_wrapped.html"])
def site(tmp_path, request):
    root = tmp_path / "site"
    (root / "api" / "spend" / "tags").mkdir(parents=True)
    (root / "index.html").write_text((Path(__file__).parent / "fixtures" / request.param).read_text())
    items = [{"id": f"opt-{i}", "label": n} for i, n in enumerate(NAMES)]
    (root / "api" / "spend" / "tags" / "options.json").write_text(json.dumps({"data": {"items": items}}))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/index.html"
    srv.shutdown()


def test_reads_every_option_of_a_virtualised_dropdown(site):
    sync_api = pytest.importorskip("playwright.sync_api")
    candidates = sorted(Path("/opt/pw-browsers").glob("chromium-*/chrome-linux*/chrome"))
    if not candidates:
        pytest.skip("no local Chromium")
    docs = []
    with sync_api.sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=str(candidates[0]))
        page = b.new_page()
        page.on("response", lambda r: "json" in (r.headers.get("content-type") or "") and docs.append(
            (r.url, r.json())))
        page.goto(site)
        names = read_options(page, "Project Name")
        page.wait_for_timeout(200)
        assert page.get_by_role("listbox").count() == 0   # closed again with Escape, nothing selected
        b.close()
    assert names == NAMES   # all 41, though only 8 render at a time
    ids, eps = match_ids(names, docs)
    assert ids["IGV1216 Shell"] == "opt-40" and len(ids) == len(NAMES)


def test_search_like_a_person_types(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    from igloo_perk.web_tags import search_options
    candidates = sorted(Path("/opt/pw-browsers").glob("chromium-*/chrome-linux*/chrome"))
    if not candidates:
        pytest.skip("no local Chromium")
    root = tmp_path / "s"
    (root / "api" / "spend" / "tags").mkdir(parents=True)
    (root / "index.html").write_text((Path(__file__).parent / "fixtures" / "perk_tag_search.html").read_text())
    items = [{"id": f"opt-{i}", "label": n} for i, n in enumerate(NAMES)]
    (root / "api" / "spend" / "tags" / "options.json").write_text(json.dumps({"data": {"items": items}}))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    docs = []
    try:
        with sync_api.sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=str(candidates[0]))
            page = b.new_page()
            page.on("response", lambda r: "json" in (r.headers.get("content-type") or "") and docs.append((r.url, r.json())))
            page.goto(f"http://127.0.0.1:{srv.server_port}/index.html")
            names = search_options(page, "Project Name", "shell")
            many = search_options(page, "Project Name", "IGV")   # more matches than fit on screen
            b.close()
    finally:
        srv.shutdown()
    assert names == ["IGV1216 Shell"]
    assert many == NAMES   # all 41, though only 8 render at a time
    ids, _ = match_ids(names, docs)
    assert ids == {"IGV1216 Shell": "opt-40"}


def test_only_results_containing_the_keyword():
    from igloo_perk.web_tags import matching
    shown = ["MK153 Integrate 2026", "IGV1146 Mount Gambier Tech College", "IGV1216 Shell"]   # recent ones pinned on top
    assert matching(shown, "1216") == ["IGV1216 Shell"]
    assert matching(shown, "IGV-1216") == ["IGV1216 Shell"]
    assert matching(shown, "shell") == ["IGV1216 Shell"]
    assert matching(["IGV1216 Shell"], "Royal Dutch") == ["IGV1216 Shell"]   # Perk matched something else: keep it


def test_only_the_search_answer_ends_the_wait():
    from types import SimpleNamespace as NS
    from igloo_perk.web_tags import is_search_response

    def resp(url, method="GET", body=None, ctype="application/json"):
        return NS(url=url, headers={"content-type": ctype}, request=NS(method=method, post_data=body))

    assert is_search_response(resp("https://app.perk.com/api/tags?search=IGV%201216"), "igv 1216")
    assert is_search_response(resp("https://app.perk.com/api/tags", "POST", '{"query":"Shell"}'), "shell")
    assert not is_search_response(resp("https://app.perk.com/api/notifications"), "shell")   # unrelated JSON
    assert not is_search_response(resp("https://app.perk.com/x?search=shell", ctype="text/html"), "shell")
