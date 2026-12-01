"""The chat routes practitioner-portal setup questions to the register page.

Glen, 2026-12-01: the bot should walk a practitioner through portal setup. In 12
test asks it sent them to truly.vip/help and to portal.e4l.com, the client login.
"""
import app


def _line():
    lines = [l for l in app._SYSTEM_BASE.splitlines() if "Practitioner portal" in l]
    assert len(lines) == 1
    return lines[0]


def test_the_routing_line_sends_practitioners_to_register():
    line = _line()
    # The arrow points at the register page: "<need> → <destination>".
    head, dest = line.split("→", 1)
    assert dest.strip().startswith("https://illtowell.com/practitioner/register")
    assert "practitioner" in head.lower() and "client" not in head.lower()
    assert "for their practice" in head        # implicit practitioner asks count
    assert "Do not send a practitioner to https://truly.vip/help or to portal.e4l.com" in line


def test_the_routing_line_sits_in_the_current_routing_list():
    lines = app._SYSTEM_BASE.splitlines()
    i = next(n for n, l in enumerate(lines) if "Personalized help or matching" in l)
    # help line, then the client line, then the practitioner line.
    assert lines[i + 1] == _client_line() and lines[i + 2] == _line()


def test_it_names_the_client_login_as_the_wrong_place():
    assert "portal.e4l.com is the E4L scan account login" in _line()


def test_it_invents_no_steps_without_a_source():
    assert "If no retrieved source gives the steps, give the link alone and invent none." in _line()



def _client_line():
    lines = [l for l in app._SYSTEM_BASE.splitlines() if "client portal" in l and "→" in l]
    assert len(lines) == 1
    return lines[0]


def test_a_client_asking_for_their_portal_goes_to_the_client_login():
    """2026-12-01 read-back: "Where is my client portal?" went to the practitioner
    portal 6 of 6 times once the practitioner line shipped."""
    head, dest = _client_line().split("→", 1)
    assert dest.strip().startswith("https://myhealingoasis.com/portal/login")
    assert "never get the practitioner register" in dest
    assert "a client who wants to become a practitioner follows the practitioner line" in dest


def test_the_client_line_comes_before_the_practitioner_line():
    base = app._SYSTEM_BASE
    assert base.index(_client_line()) < base.index(_line())



def test_e4l_scan_results_stay_with_the_e4l_login():
    assert "E4L scan results are the exception" in _client_line()
    assert "https://portal.e4l.com" in _client_line()


def test_reordering_keeps_its_own_route():
    assert "Ordering again still goes to https://illtowell.com/reorder" in _client_line()


def test_a_client_with_no_account_is_not_promised_an_email():
    assert "If the email they use is on file there" in _client_line()
