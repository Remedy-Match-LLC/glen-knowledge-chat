"""Glen's approved stop-before-surgery wording, card #1452 (2026-12-23).

Two sentences change in each of seven product warnings, no more. Source:
marketing/04 Copy/stop-sentence-2026-12-23/after.json. Tests that pin the older
text pass it through card_1452() so they keep checking every other word.
"""

OLD = ("Stop 1 to 2 weeks before surgery or dental work. Resume only when your surgeon approves.")
NEW = ("Stop taking this formula 1 to 2 weeks before surgery or dental work. "
       "Resume it only when the surgeon or dentist for the procedure approves.")


def card_1452(text):
    assert text.count(OLD) == 1, "the pinned text no longer holds the old stop sentence"
    return text.replace(OLD, NEW)
