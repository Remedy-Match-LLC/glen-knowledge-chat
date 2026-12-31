"""Entries hidden from every search and every email, never deleted (card #1364, Glen,
2026-12-18). One person's case each. Read by app.query_ns, the scoped-answer list and the
personal-email pool, so all three hide the same entries.

An id is hidden on its own and with any numeric chunk "<id>:n". HIDDEN_ENTRY_COUNT is how
many passages that is, asked for beyond top_k so hidden ones never crowd it out."""

HIDDEN_ENTRIES = {"clinical-qa": ("qa-toxoplasmosis-retinal-scarring-2026-03",      # 12 Mar 2026
                                  "qa-client-protocol-review-2026-04-t2d-vision"),  # 12 Apr 2026
                  # Card 1830 (Glen, 2026-12-30): seven stored copies of his own Rife article
                  # plus the "just say no" passage. Ids only, no phrase filter. Keyed "" because
                  # NAMESPACES passes "" (Pinecone's default) to query_ns, never "__default__".
                  "": ("doc_id:15827-chunk:4",                             # card 1830
                       "doc_id:15827-chunk:5",                             # card 1830
                       "doc_id:15827-chunk:6"),                            # card 1830
                  "glen-authored-works": ("wiz:rife-html:1",),                              # card 1830
                  # Not mentor:gunther-enderlein:4: Glen's lineage rule keeps it searchable.
                  "mentors": ("mentor:royal-raymond-rife:2",                                # card 1830
                              "research:royal-raymond-rife-mentorshipu:chunk:0001"),        # card 1830
                  "websites": ("website:mentorshipu_com_20167ade:1",                        # card 1830
                               "website:mentorshipu_com_20167ade:2")}                       # card 1830
# Passages, read live: each entry is one, unchunked (clinical-qa 2026-12-18; card 1830's eight
# fetched by id 2026-12-30, none has a ":n" chunk). Over-fetch covers every hidden passage.
HIDDEN_ENTRY_COUNT = 10


def is_hidden(ns, passage_id) -> bool:
    pid = str(passage_id or "")
    return any(pid == h or (pid.startswith(h + ":") and pid[len(h) + 1:].isdigit())
               for h in HIDDEN_ENTRIES.get(ns, ()))
