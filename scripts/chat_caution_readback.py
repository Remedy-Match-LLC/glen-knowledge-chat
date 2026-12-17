"""Ask the real model a visitor's question the way chat() does, N times, and count what the
answers name (cards #1311 and #1312). No web route, so it uses none of the live chat's daily
limit. Writes nothing and sends no mail.

    bash "$HOME/AI-Training/00 System/scripts/chat-caution-readback.sh" <worktree> <runs> "<question>" ...
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest  # noqa: E402,F401 - keeps app.py from starting its jobs
import app  # noqa: E402
from dashboard import caution_match as cm  # noqa: E402


def ask(q):
    matches = app._drop_caution_subject_snippets(app.query_all_namespaces(app.embed(q)), q, [])
    ctx, sources = app.build_context(matches)
    directive = app.build_product_directive(snippets_text=ctx, query_text=q)
    content = (f"USER QUESTION: {q}\n\nRETRIEVED SNIPPETS:\n{ctx}\n\n" + (f"{directive}\n\n" if directive else "")
               + app._chat_synth_instr(q, [], "brief", False, member=True, sources_list=sources)
               + app.named_product_facts_block(q, prior_user_turns=[], member=True) + app._approved_wording_reminder(ctx))
    a = "".join(app._client_tokens(q, [], model="claude-haiku-4-5-20251001", max_tokens=1024,
                                   system=app.get_system_prompt("self-healing"),
                                   messages=[{"role": "user", "content": content}]))
    return app._store_links_text(a)


if __name__ == "__main__":
    runs, questions = int(sys.argv[1]), sys.argv[2:]
    P = app._PRODUCTS["products"]
    for q in questions:
        for n in range(runs):
            a = ask(q)
            tail = app._closing_lines(q, a)
            named = app._suggested_product_slugs(a)
            linked = sorted(set(app._PRODUCT_LINK_IN_ANSWER.findall(a)) | {s for s, p in P.items() if " " in (p.get("name") or "") and p["name"].lower() in a.lower()})
            print(f"\n=== {q} | run {n + 1}\nproducts with a caution named: {named}"
                  f"\nnot for children named: {[s for s in app._not_for_children(q) if app._names_one_of(a, {s: [P[s]['name']]})]}"
                  f"\nany product named: {linked}\nsays why: {cm.WHY in a}\ncautions shown: {tail.count('The caution on the product page for')} ({len(tail)} characters)"
                  f"\n{a if n < 2 else ''}")
