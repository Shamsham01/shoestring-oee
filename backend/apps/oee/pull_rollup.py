"""Finished output and OEE for a serial pull line, not summed machine cycles."""

from dataclasses import replace
from fractions import Fraction

from apps.oee.read_cache import memo
from apps.standards.models import StandardVersion
from engines.oee import (
    NO_APPROVED_STANDARD,
    NO_OPERATING_TIME,
    NO_PROCESSED_QUANTITY,
    Factor,
    official_oee,
    quality_factor,
    rollup,
)
from engines.quality import GOOD_BY_DEFAULT_VERSION, Counts, order_fulfillment_quantity


def pull_cell(station):
    cell = station.production_cell if station.production_cell_id else None
    return cell if cell is not None and cell.flow_mode == "pull_cell" else None


def is_exit(station):
    return pull_cell(station) is None or station.is_output_station


def finished_outputs(part, station, *, individual=False):
    return (
        output for output in part["outputs"]
        if individual or is_exit(station) or output.flow_step is None
    )


def split_parts(pairs):
    ungrouped = []
    cells = {}
    for station, part in pairs:
        cell = pull_cell(station)
        if cell is None:
            ungrouped.append(part)
        else:
            cells.setdefault(cell.id, []).append((station, part))
    return ungrouped, cells


def _rows(station_ids):
    key = ("pull_step_standards", tuple(sorted(map(str, station_ids))))
    return memo(key, lambda: list(StandardVersion.objects.filter(
        station_id__in=station_ids, cycle_milliseconds__gt=0,
    ).order_by("-effective_from", "-id").values_list(
        "station_id", "product_id", "operation_id", "effective_from",
        "cycle_milliseconds", "id")))


def step_targets(stations, product_id, operation_id, at):
    """Return the effective standard for each configured step or nothing."""
    ids = [station.id for station in stations]
    rows = _rows(ids)
    found = {}
    for station_id, product, operation, effective_from, cycle, version_id in rows:
        if (str(product) == str(product_id) and str(operation) == str(operation_id)
                and effective_from <= at):
            found.setdefault(station_id, (cycle, str(version_id)))
    return [found[ident] for ident in ids] if all(ident in found for ident in ids) else []


def _good(part):
    result = part["result"]
    return order_fulfillment_quantity(part["quality"], quality_definition=result.quality_definition)


def _cell_result(pairs):
    exits = [(station, part) for station, part in pairs if station.is_output_station]
    if len(exits) != 1:
        return None
    _exit, final = exits[0]
    exit_result = final["result"]
    stations = [station for station, _ in pairs]
    good = _good(final)
    # Upstream scrap is a finished-unit loss; intermediate good is not a finished unit.
    scrap = sum(part["quality"].first_pass_scrap + part["quality"].rework_scrap
                for _, part in pairs)
    counts = Counts(
        processed=good + scrap,
        # Good-by-default derives accepted good, so recording it explicitly twice
        # also subtracts it twice from the first-pass pool.
        first_pass_good=0 if exit_result.quality_definition == GOOD_BY_DEFAULT_VERSION else good,
        first_pass_scrap=scrap,
    )
    quality = quality_factor(counts, quality_definition=exit_result.quality_definition)
    if any(part.get("quality_problems") for _, part in pairs):
        quality = Factor(False, None, "quality_invalid")

    outputs = [row for row in final["outputs"] if row.quantity > 0]
    operating = exit_result.availability.operating_seconds or 0
    total = sum(row.quantity for row in outputs)
    covered = ideal = 0
    versions = set()
    for row in outputs:
        targets = step_targets(stations, row.product_id, row.operation_id, row.occurred_at)
        if not targets:
            continue
        ideal += row.quantity * max(cycle for cycle, _ in targets)
        covered += row.quantity
        versions.update(ident for _, ident in targets)
    reason = None
    if not exit_result.availability.available:
        reason = exit_result.availability.reason or NO_OPERATING_TIME
    elif not operating:
        reason = NO_OPERATING_TIME
    elif not total:
        reason = NO_PROCESSED_QUANTITY
    elif covered < total:
        reason = NO_APPROVED_STANDARD
    performance = Factor(
        reason is None, None if reason else Fraction(ideal, operating * 1000), reason,
        operating_seconds=operating, ideal_milliseconds=ideal if reason is None else None,
        standard_version_ids=tuple(sorted(versions)),
        coverage_numerator=covered, coverage_denominator=total,
    )
    result = replace(
        exit_result, performance=performance, quality=quality,
        oee=official_oee(exit_result.availability, performance, quality),
    )
    return result, counts


def rolled_result(pairs, *, individual=False):
    if individual:
        ungrouped, cells = [part for _, part in pairs], {}
    else:
        ungrouped, cells = split_parts(pairs)
    combined = [(part["result"], part["quality"]) for part in ungrouped]
    for cell_pairs in cells.values():
        if not any(part.get("flow_active") for _, part in cell_pairs):
            combined.extend((part["result"], part["quality"]) for _, part in cell_pairs)
            continue
        result = _cell_result(cell_pairs)
        if result is None:
            # With no valid exit clock, do not make the cell disappear from OEE.
            part = cell_pairs[0][1]
            missing = Factor(False, None, NO_OPERATING_TIME)
            combined.append((replace(
                part["result"], availability=missing, performance=missing,
                quality=missing, oee=missing), Counts()))
        else:
            combined.append(result)
    return rollup(
        tuple(result for result, _ in combined), tuple(quality for _, quality in combined))


def timing_fields(pairs, at):
    stations = [station for station, _ in pairs]
    products = {
        (row.product_id, row.operation_id) for _, part in pairs for row in part["outputs"]
        if row.flow_step is not None and row.quantity > 0
    }
    timings = []
    for product, operation in sorted(products):
        targets = step_targets(stations, product, operation, at)
        timings.append({
            "product_id": product, "operation_id": operation,
            "cell_cycle_milliseconds": max((cycle for cycle, _ in targets), default=None),
            "total_work_content_milliseconds": sum(cycle for cycle, _ in targets) or None,
        })
    only = timings[0] if len(timings) == 1 else {}
    return {
        "cell_cycle_milliseconds": only.get("cell_cycle_milliseconds"),
        "total_work_content_milliseconds": only.get("total_work_content_milliseconds"),
        "step_targets_by_product": timings,
    }
