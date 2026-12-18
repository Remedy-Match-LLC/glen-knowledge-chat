"""Entries hidden from every search and every email, never deleted (card #1364, Glen,
2026-12-18). One person's case each. Read by app.query_ns, the scoped-answer list and the
personal-email pool, so all three hide the same entries.

An id is hidden on its own and with any numeric chunk "<id>:n". HIDDEN_ENTRY_COUNT is how
many passages that is, asked for beyond top_k so hidden ones never crowd it out."""

HIDDEN_ENTRIES = {"clinical-qa": ("qa-toxoplasmosis-retinal-scarring-2026-03",      # 12 Mar 2026
                                  "qa-client-protocol-review-2026-04-t2d-vision")}  # 12 Apr 2026
HIDDEN_ENTRY_COUNT = 2           # passages, read live 2026-12-18: each entry is one, unchunked


def is_hidden(ns, passage_id) -> bool:
    pid = str(passage_id or "")
    return any(pid == h or (pid.startswith(h + ":") and pid[len(h) + 1:].isdigit())
               for h in HIDDEN_ENTRIES.get(ns, ()))
