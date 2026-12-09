"""Pure-Python quantity model; no database required."""

from fractions import Fraction

import pytest

from engines.quantities import QuantityCounts, summarise


def test_batch_with_scrap_and_rework_does_not_double_count():
    # 100 processed: 90 good first time, 6 sent to rework, 4 scrapped.
    # Of the 6 reworked: 5 accepted, 1 scrapped.
    s = summarise(QuantityCounts(processed=100, first_pass_good=90, rework_required=6,
                                 first_pass_scrap=4, rework_accepted=5, rework_scrap=1))
    assert s.final_accepted == 95
    assert s.scrapped == 5
    assert s.final_accepted + s.scrapped == s.processed
    assert s.first_pass_yield == Fraction(90, 100)
    assert s.flags == ()


def test_single_unit_reworked_counts_once():
    s = summarise(QuantityCounts(processed=1, rework_required=1, rework_accepted=1))
    assert s.final_accepted == 1
    assert s.first_pass_good == 0
    assert s.first_pass_yield == 0


def test_partial_recording_flags_pending_units():
    s = summarise(QuantityCounts(processed=20, first_pass_good=12, rework_required=3))
    assert s.awaiting_first_disposition == 5
    assert s.awaiting_rework_outcome == 3
    assert set(s.flags) == {"units_awaiting_disposition", "rework_outcome_pending"}


def test_inconsistent_counts_are_flagged_not_hidden():
    s = summarise(QuantityCounts(processed=5, first_pass_good=6, rework_accepted=1))
    assert "dispositions_exceed_processed" in s.flags
    assert "rework_outcomes_exceed_rework_required" in s.flags
    assert s.first_pass_yield is None


def test_no_processed_units_gives_no_yield():
    assert summarise(QuantityCounts()).first_pass_yield is None


def test_counts_add_across_segments():
    total = QuantityCounts(processed=4, first_pass_good=4) + QuantityCounts(
        processed=6, first_pass_good=5, first_pass_scrap=1)
    assert total == QuantityCounts(processed=10, first_pass_good=9, first_pass_scrap=1)


@pytest.mark.parametrize("bad", [-1, 1.5, True, "3"])
def test_counts_must_be_non_negative_integers(bad):
    with pytest.raises(ValueError):
        QuantityCounts(processed=bad)


def test_engine_has_no_django_dependency():
    import ast
    import inspect

    import engines.quantities as module
    tree = ast.parse(inspect.getsource(module))
    imported = {alias.name.split(".")[0] for node in ast.walk(tree)
                if isinstance(node, ast.Import | ast.ImportFrom)
                for alias in (node.names if isinstance(node, ast.Import)
                              else [type("A", (), {"name": node.module or ""})])}
    assert "django" not in imported and "rest_framework" not in imported
