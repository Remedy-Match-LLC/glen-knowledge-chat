"""Practitioner pages say "client" to a coach and "patient" to a licensed practitioner.

Glen, 2026-12-01: "If the practitioner is licensed it can say patients. If they are a
coach use clients."
"""
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGES = ("practitioner-portal.html", "practitioner-dropship.html", "practitioner-settings.html")


def test_the_word_swap_script_behaves():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    out = subprocess.run([node, str(ROOT / "tests" / "test_practitioner_words.js")],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert "ok test_practitioner_words" in out.stdout


@pytest.mark.parametrize("page", PAGES)
def test_each_page_loads_the_script_and_sets_the_role(page):
    html = (ROOT / "static" / page).read_text()
    assert '<script src="/static/js/practitioner-words.js"></script>' in html
    assert "PW.setRole(" in html and ".portal_role)" in html


def test_the_settings_api_returns_the_role():
    import app as appmod
    src = pathlib.Path(appmod.__file__).read_text()
    body = src.split('@app.route("/api/practitioner/settings", methods=["GET"])')[1]
    body = body.split("@app.route(")[0]
    assert "SELECT show_contact, portal_role FROM practitioners" in body
    assert '"portal_role": portal_role' in body
