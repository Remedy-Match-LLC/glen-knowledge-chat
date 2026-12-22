from unittest import mock

import app as appmod


def test_membership_page_lists_individual_household_and_biofield_benefits():
    appmod.app.config["TESTING"] = True
    with mock.patch.object(appmod, "MEMBERSHIP_PRODUCTS_ENABLED", True):
        response = appmod.app.test_client().get("/membership")
    text = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Individual membership" in text
    assert "Household membership" in text
    assert "$1,497/yr" in text
    assert "Remedy Match" in text
    assert "Two levels of personalized guidance" in text
    # Glen 2026-09-16: Remedy Match is the FREE matching of Functional Formulations
    # to the free Energ4Life scan. It is not a paid benefit, so the card says so and
    # the paid benefits list must not sell it back.
    assert "Free with your scan" in text
    assert "Included with membership" not in text
    assert "Remedy Match reports" not in text
    assert "Personal Causal Biofield Analysis" in text
    assert "$200 for paid members" in text
    assert "free-member price is $300" in text
    assert "not a personal consultation or a Causal Biofield Analysis" in text
    assert "apply a $100 credit automatically" in text
    # The page's figure is the credit checkout really applies (card #1428).
    from dashboard import family_plan as fp
    assert f"apply a ${fp.UPGRADE_CREDIT_CENTS // 100} credit automatically" in text
    assert "$99 credit" not in text
    assert "/family-plan/checkout" in text
