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


def test_accepted_rework_counts_toward_the_plan_but_not_first_pass_good():
    """SLT report 2026-12-16: the cockpit card said 33 good, the audit line 28.

    36 processed, 3 first-pass scrap, 5 rework accepted, 28 first-pass good.
    Parts accepted after rework are saleable and were processed once, so they
    complete the plan: the card counts 33. The quality ledger counts first-pass
    good only: 28, and 28 + 3 scrap + 5 rework = 36 processed. Both are right
    about different things; the gap is the rework count by construction.
    """

    counts = Counts(
        processed=36,
        first_pass_good=28,
        first_pass_scrap=3,
        rework_required=5,
        rework_accepted=5,
    )
    assert order_fulfillment_quantity(
        counts, quality_definition=GOOD_BY_DEFAULT_VERSION) == 33
    assert order_fulfillment_quantity(counts, quality_definition="FPY_V1") == 33
    first_pass_good = 28
    assert first_pass_good + counts.first_pass_scrap + counts.rework_required == counts.processed
    assert (
        order_fulfillment_quantity(counts, quality_definition=GOOD_BY_DEFAULT_VERSION)
        - first_pass_good
    ) == counts.rework_required


def test_rework_still_waiting_counts_toward_good_by_default_plan_but_not_first_pass():
    """Under Good by Default a part is good until it is scrapped.

    Reopen rework stays inside plan progress, while the quality ledger already
    withholds it from first-pass good. The two figures therefore also differ
    before the rework outcome is recorded.
    """

    counts = Counts(
        processed=10,
        first_pass_good=7,
        first_pass_scrap=1,
        rework_required=2,
    )
    assert order_fulfillment_quantity(
        counts, quality_definition=GOOD_BY_DEFAULT_VERSION) == 9
    assert order_fulfillment_quantity(counts, quality_definition="FPY_V1") == 7


def test_explicit_rework_waits_for_its_outcome_before_it_completes_the_plan():
    counts = Counts(processed=10, first_pass_good=8, rework_required=2)
    assert order_fulfillment_quantity(counts, quality_definition="FPY_V1") == 8

    accepted = Counts(processed=10, first_pass_good=8, rework_required=2, rework_accepted=2)
    assert order_fulfillment_quantity(accepted, quality_definition="FPY_V1") == 10


def test_scrapping_a_reworked_part_takes_it_out_of_the_plan():
    counts = Counts(
        processed=36,
        first_pass_good=28,
        first_pass_scrap=3,
        rework_required=5,
        rework_accepted=3,
        rework_scrap=2,
    )
    assert order_fulfillment_quantity(
        counts, quality_definition=GOOD_BY_DEFAULT_VERSION) == 31
    assert order_fulfillment_quantity(counts, quality_definition="FPY_V1") == 31
