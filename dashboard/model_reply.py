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
_WRITE = (r"(?:write|writing|create|creating|provide|produce|offer|describe|generate|proceed|fulfil+"
          r"|responsibly write|ethically create)")
_REPLY = re.compile(
    r"\bI(?:'m| am) (?:unable|not able|not permitted|not comfortable)\b[^.\n]{0,30}\b" + _WRITE + r"\b"
    r"|\bI (?:cannot|can't|can not|won't) (?:\w+ ){0,3}?" + _WRITE + r"\b[^.\n]{0,80}"
    r"\b(?:copy|content|text|piece|explainer|description|product|supplement|formula|page|format)\b"
    r"|\bI (?:cannot|can't) (?:assist|help) with (?:this|that)\b"
    r"|\b(?:page copy|copy|material|materials|text|information)(?: that)? you(?:'ve| have) (?:provided|supplied|shared)\b"
    r"|\b(?:page copy|copy|material|request)(?: you)? (?:provided|supplied) (?:contains|doesn't|does not|lists|describes|is|appears)\b"
    r"|\bthe page copy (?:appears incomplete|(?:does not|doesn't) (?:include|contain))\b"
    r"|\bno (?:product )?(?:description|page copy|ingredient list) was (?:provided|supplied)\b"
    r"|\bI (?:don't|do not) (?:have|see) (?:\w+ ){0,3}(?:product|page copy|ingredient list|description)\b"
    r"|\bI(?:'d| would)? need (?:you to\b|(?:the|more|a) (?:\w+ ){0,3}(?:description|copy|information|details)\b)"
    r"|\b(?:please|could you(?: please)?) (?:provide|share|supply) (?:me |the |a |more )*"
    r"(?:details|information|product|full|complete|page copy|ingredient list|description|following)\b"
    r"(?![^.\n]{0,60}\bwith (?:your|a|us)\b)"
    r"|\bI(?:'m| am) sorry,? but I (?:can't|cannot|am unable|'m unable)\b|\bI apologi[sz]e,? but\b"
    r"|\b(?:outside|beyond) (?:of )?(?:my|the) (?:scope|framework) (?:I|of what I)\b|\boutside my scope\b"
    r"|\bI (?:need to|must) (?:respectfully )?(?:decline|pause here|flag)\b"
    r"|\A(?:I appreciate you|Thank you for sharing)[^\n]{0,250}\bI (?:need|want|have) to "
    r"(?:be (?:direct|straightforward|transparent)|let you know)\b"
    r"|\bcannot be described using\b", re.I)


def opening(text):
    """The part that is checked. A leading blank line, markdown or a curly apostrophe
    makes no difference."""
    return str(text or "").lstrip(" \r\n\t*#_")[:OPENING].replace("\u2019", "'")


def is_model_reply(text):
    return bool(_REPLY.search(opening(text)))
