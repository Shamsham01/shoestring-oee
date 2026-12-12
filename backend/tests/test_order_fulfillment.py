"""Job progress counts good parts toward the plan, not processed including scrap."""

from engines.quality import GOOD_BY_DEFAULT_VERSION, Counts, order_fulfillment_quantity


def test_order_fulfillment_explicit_policy_uses_final_accepted():
    counts = Counts(
        processed=125,
        first_pass_good=123,
        first_pass_scrap=2,
    )
    assert order_fulfillment_quantity(counts, quality_definition="FPY_V1") == 123


def test_order_fulfillment_good_by_default_subtracts_scrap_only():
    counts = Counts(processed=127, first_pass_scrap=2)
    assert order_fulfillment_quantity(
        counts, quality_definition=GOOD_BY_DEFAULT_VERSION) == 125


def test_order_fulfillment_all_good_at_plan():
    counts = Counts(processed=127, first_pass_scrap=2, first_pass_good=125)
    assert order_fulfillment_quantity(counts, quality_definition="FPY_V1") == 125
