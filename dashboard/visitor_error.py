"""What a visitor sees when a chat answer cannot be made, and nothing more.

On 2026-12-30 the OpenAI credit ran out and every chat visitor was shown the provider's own
text: "Embedding failed: Error code: 429 - You have no credits remaining ... platform.openai.com".
A provider's error says nothing a visitor can use, and it names our suppliers and our billing.

Every chat route now shows the approved sentence below, then the contact lines the chat
already uses (card #1643, dashboard/fixed_answers.CONTACT). The full error goes to the server
log only. The coordinator authorised the sentence on 2026-12-30.

A practitioner, client-code or invoice chat names no Remedy Match address (fixed_answers.py
`scoped`), so those get SCOPED, with no contact lines (the coordinator, 2026-12-30).
"""
import logging

from dashboard.fixed_answers import CONTACT

APPROVED = "I can't answer questions right now. Please email or call us and we will help."
SCOPED = "I can't answer questions right now. Please try again shortly."

STEPS = ("embedding", "pinecone", "model")

logger = logging.getLogger("visitor_error")


def text(scoped: bool = False) -> str:
    """The visitor's whole message: the approved sentence, then the contact lines. A scoped
    chat gets SCOPED alone."""
    if scoped:
        return SCOPED
    return APPROVED + "\n\n" + "\n".join(CONTACT)


_STEP_ATTR = "_visitor_error_step"


def mark(exc: BaseException, step: str) -> None:
    """Note which step raised `exc`, so a caller further up can record it. The exception
    itself is re-raised unchanged."""
    try:
        setattr(exc, _STEP_ATTR, step)
    except Exception:  # noqa: BLE001 - some exceptions refuse attributes
        pass


def step_of(exc: BaseException) -> str:
    return getattr(exc, _STEP_ATTR, "") or "unknown"


class PineconeUnavailable(Exception):
    """Every namespace query failed, so there is nothing to answer from."""


def log(route: str, step: str, exc: BaseException) -> None:
    """The full error, for the server log only. Never raises."""
    try:
        logger.error("[visitor-error] route=%s step=%s %s: %r",
                     route, step, type(exc).__name__, exc)
    except Exception:  # noqa: BLE001 - logging must never break the reply
        pass
