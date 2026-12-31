from pathlib import Path


HTML = (Path(__file__).resolve().parents[1] / "static" / "client-portal.html").read_text()


def test_portal_refreshes_stale_data_when_member_returns_to_open_tab():
    assert 'window.__portalLastLoadedAt = Date.now();' in HTML
    assert 'document.addEventListener("visibilitychange", refreshPortalWhenReturning);' in HTML
    assert 'window.addEventListener("focus", refreshPortalWhenReturning);' in HTML
    assert 'Date.now() - lastLoadedAt < 30000' in HTML


def test_return_refresh_protects_hidden_tabs_and_active_intake():
    assert 'if(document.visibilityState === "hidden") return;' in HTML
    assert 'load({preserveActiveIntake:true, preserveActivePanel:true, background:true});' in HTML


def test_background_refresh_never_rebuilds_over_a_member_who_is_typing():
    # Behaviour is driven in Chromium by test_portal_return_refresh_behavior.py.
    # These pin the wiring so a refactor cannot drop a guard silently.
    assert "function portalHasActiveEditing()" in HTML
    skip = "if(options.background && portalHasActiveEditing()){ _portalRefreshOwed = true; return false; }"
    assert HTML.count(skip) == 2
    assert "if(portalHasActiveEditing()){ _portalRefreshOwed = true; return; }" in HTML
    assert "window.scrollTo(window.scrollX || 0, keepScrollY);" in HTML
    # Only text she typed counts, marked on a trusted input event.
    assert "if(e.isTrusted && portalFieldIsWritable(e.target)) _portalTypedFields.add(e.target);" in HTML
    assert 'document.addEventListener("focusout", portalSettleOwedRefreshSoon, true);' in HTML
    # Every background caller of load() must mark itself as background.
    for line in HTML.splitlines():
        if "load({preserveActiveIntake" in line:
            assert "background" in line, line


def test_pending_poll_checks_editing_before_spending_a_retry():
    body = HTML[HTML.index("function pollPending(){"):]
    body = body[:body.index("\n}\n")]
    assert body.index("portalHasActiveEditing()") < body.index("_ppPolls++")
