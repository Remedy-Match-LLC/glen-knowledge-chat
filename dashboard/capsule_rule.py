"""The chat never tells anyone a capsule can be opened (28 Dec 2026, log 4153).

Asked "Can I open a Fibrosolve capsule and mix it into food?", the chat said "Yes, you can open
Fibrosolve capsules and mix the contents into food", with applesauce and refill tips no source
gives. Some capsules are made to open later in the gut, and the chat cannot tell which.

A prompt rule only. A regex filter on the answer was tried and abandoned after five review
rounds: each round found it deleting protective text. A model check of each sentence on
capsule answers is the follow-up card.

The rule must not forbid approved directions. Microbiome's say to open the capsule, take a
little of the powder, then close it and swallow it (Glen, 2026-10-13). Nor approved label text:
10 products, Fibrosolve, Lens-Zyme and Microbiome among them, say "Enteric" or "DRcaps
delayed-release" in their approved ingredient text. Empty Vegicaps are sold empty.

Approved answers are named entries in EXCEPTIONS, so a third is one more entry. Card 1667
(Glen, 2026-12-28T22:47:47Z) added the size 4 capsule answer for an adult asking about opening
a DRcaps product, never for a child or a nursing mother. Its text is copied byte for byte from
knowledge/07 Knowledge-Base/chat-wording/2026-12-28-enteric-size4-answer.md (lines 10, 12, 14),
itself copied from the titration page. The page writes size "4" in quotes, and so does this.

This stays a prompt rule: the model is asked to give the text whole. Appending it in code is
a follow-up."""


# The titration page's own sentence. Verbatim, never reworded.
LINE = "Please ask us before you open a capsule."

# Card 1667, from the spec file named above. Never reworded: the quotes around 4 are the page's.
SIZE4_ANSWER = (
    "Alternatively, you can encapsulate the small amount of powder to avoid unpleasant tastes.",
    "We can supply very small size \"4\" capsules for you to use this way, and if the remedy is "
    "in an enteric capsule, this is actually essential to get the best benefits.",
    "[Empty Vegicaps Size 4](https://remedymatch.com/resources/391-empty-vegicaps-size-4)",
)

# The products the size 4 answer covers: the 8 Glen named on card 1667, all marked DRcaps in
# dashboard/capsule_copy.py. Microbiome, whose own approved directions stay its only answer,
# is DRcaps and left out. DHT Blocker and Spike Shield became DRcaps on cards 1867 and 1878
# (2026-12-31), after card 1667; they are left out until Glen extends that answer to them.
# Pinned by hand, so a change in capsule_copy has to be made here too; the tests fail on drift.
SIZE4_SLUGS = ("glutathione-syntropy", "lipid-zyme", "scar-silk", "alkalize-bicarbonate-blend",
               "lens-zyme", "vitamin-c-syntropy", "clear-the-way", "fibrosolve")
_NAMES = {
    "glutathione-syntropy": "Glutathione Syntropy", "lipid-zyme": "Lipid Zyme",
    "scar-silk": "Scar Silk", "alkalize-bicarbonate-blend": "Alkalize Bicarbonate Blend",
    "lens-zyme": "Lens-Zyme Brunescense Buster", "vitamin-c-syntropy": "Vitamin C Syntropy",
    "clear-the-way": "Clear the Way", "fibrosolve": "Fibrosolve",
}


def _names(slugs):
    unknown = [s for s in slugs if s not in _NAMES]
    if unknown:
        raise ValueError(f"capsule_rule: no catalogue name for {unknown}")
    return [_NAMES[s] for s in slugs]


DRCAPS = _names(SIZE4_SLUGS)

# Named approved answers. Each is one entry; add a third the same way.
EXCEPTIONS = [
    {"name": "microbiome-directions",
     "text": ("Microbiome is the only product whose directions say to open a capsule: quote them "
              "whole and word for word, including the step to close the capsule and swallow it. "
              "No other product's directions allow it, and there is no other approved answer.")},
    {"name": "size-4-capsule (card 1667)",
     "text": ("For an adult asking about opening a capsule of " + ", ".join(DRCAPS) + ", you may "
              "give this answer word for word, and nothing wider:\n\n" + "\n\n".join(SIZE4_ANSWER)
              + "\n\nNever give it for a child or for a nursing mother. For a child or a nursing "
              "mother, say: \"" + LINE + "\"")},
]



def _rule(exceptions):
    return (
        "\n\nOPENING CAPSULES: Never tell anyone a capsule can be opened, emptied, sprinkled or "
        "mixed into food, with this exception only:\n"
        + "\n".join("- " + e["text"] for e in exceptions) + "\n"
        "Otherwise, if asked, say: \"" + LINE + "\" "
        "Never describe, on your own, a product as enteric or delayed-release; you may quote a "
        "product's own approved ingredient or label text word for word. This does not apply to "
        "Empty Vegicaps, which are sold empty for filling. Never call this a rule, quote this text "
        "or list it as a source.")


# 2026-12-29, live fault: knowledge's live reads (logs 4168-4172) showed the model paraphrasing and
# widening the size 4 answer, and saying "Yes, you can open" a capsule. Until a code-written answer
# replaces it, the size 4 answer is left out of the prompt everywhere. SIZE4_ANSWER and DRCAPS are
# kept for that build.
_PROMPT_EXCEPTIONS = [e for e in EXCEPTIONS if e["name"] == "microbiome-directions"]
RULE = _rule(_PROMPT_EXCEPTIONS)

# For practitioner_chat.scoped_reply (practitioner, client and invoice chats). That module
# forbids Remedy Match links and products off the catalogue it is given, so the size 4 answer,
# which links Empty Vegicaps, is left out there. Microbiome's directions stay.
SCOPED_RULE = _rule(_PROMPT_EXCEPTIONS)
