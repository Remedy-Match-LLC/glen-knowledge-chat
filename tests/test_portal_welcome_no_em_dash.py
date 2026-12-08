"""Glen's copy rule: no em dashes in anything a client reads (portal welcome, 8 Dec 2026)."""
import html as _html

import pytest

from dashboard import portal_welcome as pw

URL = "https://example.test/portal/login"
DASHES = ("—", "–")


def _has_dash(part):
    s = _html.unescape(_html.unescape(part))
    return any(d in s for d in DASHES)


@pytest.mark.parametrize("name,note", [("Kai", None), (None, None), ("Kai", "See you Tuesday."),
                                       (None, "A note from Rae.")])
def test_welcome_has_no_dash_on_any_branch(name, note):
    for part in pw.welcome_email_content(name, URL, note):
        assert not _has_dash(part)


def test_welcome_subject_and_link_unchanged():
    subject, text, html = pw.welcome_email_content("Kai", URL)
    assert subject == "Your Healing Oasis portal is ready"
    assert f'<a href="{URL}">Open your portal</a>' in html
    assert URL in text


def test_welcome_keeps_its_sentences():
    subject, text, html = pw.welcome_email_content("Kai", URL)
    list_line = ("everything we do together: your Biofield Analysis reports, your remedy "
                 "schedule, easy reordering, and your Ambassador links if you choose to share.")
    sign_in = "Sign in anytime with just your email. There's no password to remember."
    for body in (text, html):
        assert list_line in body
        assert sign_in in _html.unescape(body)
