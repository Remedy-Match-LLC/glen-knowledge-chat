"""Is a generated product text the model's own reply, rather than copy?

Found 2026-12-16 in production: about 60 saved texts opened "I appreciate you sharing this
material, but I'm unable to write compliant copy for this product", or asked for "the full
page copy". The writer had been given too little, or something it would not describe, and
its answer was saved and served as the product's own text.

Such a text is hidden when read and kept in the table. Deleting it would only have the
next page view ask the model again and save another one. The test looks at the opening,
where a reply speaks about the request. Ordinary copy may say "supplied as glycinate",
"the page copy notes", or "I appreciate how frustrating this can feel".
"""
import re

OPENING = 700
_WRITE = r"(?:write|create|provide|produce|offer|describe|generate|responsibly|ethically|fulfil+|assist|help (?:you )?with)"
_REPLY = re.compile(
    r"\bI(?:'m| am) (?:unable|not able|not permitted) to\b"
    r"|\bI (?:cannot|can't|can not|won't)\b[^.\n]{0,60}\b" + _WRITE + r"\b"
    r"|\b(?:page copy|copy|material|materials|text|information)(?: that)? you(?:'ve| have) (?:provided|supplied|shared)\b"
    r"|\b(?:page copy|copy|material|request)(?: you)? (?:provided|supplied) (?:contains|doesn't|does not|lists|describes|is|appears)\b"
    r"|\bthe page copy appears incomplete\b"
    r"|\bI (?:don't|do not) (?:have|see)\b[^.\n]{0,40}\b(?:product|page copy|ingredient list|description)\b"
    r"|\bI(?:'d| would)? need (?:the|you to|more|a)\b[^.\n]{0,60}\b(?:description|copy|information|details|share|provide|complete)\b"
    r"|\b(?:please|could you(?: please)?) (?:provide|share|supply) (?:me |the |a |more )*"
    r"(?:details|information|product|full|complete|page copy|ingredient list|description|following)\b"
    r"|\bI(?:'m| am) sorry,? but I\b"
    r"|\b(?:outside|beyond) (?:of )?(?:my|the) (?:scope|framework) (?:I|of what I)\b|\boutside my scope\b"
    r"|\bI need to (?:respectfully )?(?:decline|pause here|flag)\b"
    r"|\AI appreciate you[^\n]{0,250}\bI (?:need|want|have) to (?:be (?:direct|straightforward|transparent)|let you know)\b"
    r"|\bcannot be described using\b", re.I)


def is_model_reply(text):
    # A curly apostrophe is the same refusal.
    return bool(_REPLY.search(str(text or "")[:OPENING].replace("’", "'")))


def visible(text):
    """`text`, or "" when it is the model's own reply."""
    return "" if is_model_reply(text) else text
