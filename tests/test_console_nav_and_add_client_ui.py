"""Glen, 7 Dec 2026: "Not all pages have the navigation bar at the top", and "Is it [Add
client] in the console under people client? If not add one there." These pin both."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text()


def _console_html_pages():
    out = {}
    for m in re.finditer(r'@app\.route\("(/(?:console|admin)[^"<]*)"([^)]*)\)\s*\n'
                         r'(?:@[^\n]*\n)*def (\w+)\(', SRC):
        url, opts, fn = m.groups()
        if "/api/" in url or ("methods" in opts and "GET" not in opts):
            continue
        i = SRC.index(f"def {fn}(")
        j = SRC.find("\n@app.route", i)
        body = SRC[i:j if j > 0 else i + 3000]
        for f in re.findall(r'send_from_directory\(STATIC,\s*"([\w./-]+\.html)"', body):
            out[url] = f
    return out


def test_every_console_page_loads_the_shared_top_bar():
    pages = _console_html_pages()
    assert len(pages) > 40  # the scan found the pages, not nothing
    missing = sorted(u for u, f in pages.items()
                     if (ROOT / "static" / f).exists()
                     and "/static/op-nav.js" not in (ROOT / "static" / f).read_text(errors="replace"))
    assert missing == []


def test_add_client_is_on_people_client_and_portal_links():
    for f in ("console-client.html", "console-portal-links.html"):
        t = (ROOT / "static" / f).read_text()
        assert "data-add-client" in t and "/static/js/console-add-client.js" in t, f


def test_the_shared_form_posts_to_the_add_client_route_and_previews_first():
    js = (ROOT / "static" / "js" / "console-add-client.js").read_text()
    assert "/api/console/clients/add" in js
    assert "Preview the email first." in js and "data-a=\"send\" disabled" in js


def test_search_finds_add_client():
    idx = json.loads((ROOT / "static" / "console-search-index.json").read_text())
    hits = {e["url"] for e in idx if "add client" in [k.lower() for k in e.get("keywords", [])]}
    assert {"/console/client", "/console/portal-links"} <= hits
