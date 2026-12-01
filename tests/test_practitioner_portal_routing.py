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
    assert "Do not send a practitioner to https://truly.vip/help or to portal.e4l.com" in line


def test_the_routing_line_sits_in_the_current_routing_list():
    base = app._SYSTEM_BASE
    help_at = base.index("Personalized help or matching")
    assert 0 < base.index(_line()) - help_at < 400


def test_it_names_the_client_login_as_the_wrong_place():
    assert "portal.e4l.com is the E4L scan account login" in _line()


def test_it_invents_no_steps_without_a_source():
    assert "If no retrieved source gives the steps, give the link alone and invent none." in _line()
