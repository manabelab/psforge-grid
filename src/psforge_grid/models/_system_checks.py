"""Consistency and plausibility checks on a System.

:class:`~psforge_grid.models.system.System` exposes these as methods, whose
docstrings say what each check is for.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from typing import TYPE_CHECKING

from psforge_grid.models.identity import ID_PATTERN

if TYPE_CHECKING:
    from psforge_grid.models.branch import Branch
    from psforge_grid.models.bus import Bus
    from psforge_grid.models.generator import Generator
    from psforge_grid.models.system import System

CASE_TIME_PATTERN = re.compile(
    r"[0-9]{4}(-[0-9]{2}(-[0-9]{2}"
    r"(T([01][0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9])?([+-]([01][0-9]|2[0-3]):[0-5][0-9])?)?)?)?"
)
"""ISO-8601 with partial precision; a time of day can have its UTC offset.

"2026", "2026-08", "2026-08-20", "2026-08-20T15:00", "2026-08-20T15:00+09:00".
"""

Issue = dict[str, str]


def _issue(level: str, message: str) -> Issue:
    return {"level": level, "message": message}


def structural_errors(system: System) -> list[str]:
    """Run the checks of :meth:`System.validate`."""
    errors = _id_errors(system)
    errors += _reference_errors(system)
    errors += _case_time_errors(system.case_time)
    return errors


def _case_time_errors(case_time: str | None) -> list[str]:
    """Check that case_time is written in the one accepted form and is a real date."""
    if case_time is None:
        return []
    # A JSON file can hold a number here, whatever the annotation says.
    if not isinstance(case_time, str) or not CASE_TIME_PATTERN.fullmatch(case_time):
        return [
            f"case_time {case_time!r} is not ISO-8601 as psforge writes it (expected e.g. '2026', "
            "'2026-08', '2026-08-20', '2026-08-20T15:00', '2026-08-20T15:00+09:00'; 'T' goes before "
            "the time of day, and UTC is '+00:00')"
        ]
    year, month, day = (case_time[:10] + "-01-01").split("-")[:3]
    try:
        date(int(year), int(month), int(day))
    except ValueError as exc:
        return [f"case_time {case_time!r} is not a real date: {exc}"]
    return []


def _id_errors(system: System) -> list[str]:
    """Check id syntax, and uniqueness across all element types combined."""
    errors: list[str] = []
    seen: dict[str, str] = {}
    for element in system.elements():
        kind, id_ = type(element).__name__, element.id
        # __post_init__ checks this too, unless something went around it.
        if not ID_PATTERN.match(id_):
            errors.append(f"{kind} id {id_!r} is invalid: ids must match [A-Za-z0-9_]+")
        if id_ in seen:
            errors.append(f"Duplicate id {id_!r}: used by {seen[id_]} and {kind}")
        else:
            seen[id_] = kind
    if system.id is not None and not ID_PATTERN.match(system.id):
        errors.append(f"System id {system.id!r} is invalid: ids must match [A-Za-z0-9_]+")
    return errors


def unit_transformer_error(generator: Generator, branches: Mapping[str, Branch]) -> str | None:
    """Say what is wrong with the step-up transformer a generator names, if anything."""
    id_ = generator.unit_transformer_id
    if id_ is None:
        return None
    if id_ not in branches:
        return f"Generator {generator.id}: unit_transformer_id {id_!r} not in system"
    branch = branches[id_]
    if generator.bus_id not in (branch.from_bus_id, branch.to_bus_id):
        return (
            f"Generator {generator.id}: unit_transformer_id {id_!r} is not connected to "
            f"its bus {generator.bus_id!r}"
        )
    return None


def _reference_errors(system: System) -> list[str]:
    """Check that every reference names an element of this system."""
    bus_ids = {bus.id for bus in system.buses}
    generator_ids = {gen.id for gen in system.generators}
    branches = {branch.id: branch for branch in system.branches}
    errors: list[str] = []

    def check(owner: str, field: str, target: str, known: set[str]) -> None:
        if target not in known:
            errors.append(f"{owner}: {field} {target!r} not in system")

    for br in system.branches:
        check(f"Branch {br.id}", "from_bus_id", br.from_bus_id, bus_ids)
        check(f"Branch {br.id}", "to_bus_id", br.to_bus_id, bus_ids)
    for gen in system.generators:
        check(f"Generator {gen.id}", "bus_id", gen.bus_id, bus_ids)
        unit_error = unit_transformer_error(gen, branches)
        if unit_error:
            errors.append(unit_error)
    for load in system.loads:
        check(f"Load {load.id}", "bus_id", load.bus_id, bus_ids)
    for shunt in system.shunts:
        check(f"Shunt {shunt.id}", "bus_id", shunt.bus_id, bus_ids)
    for cost in system.generator_costs:
        check(f"GeneratorCost {cost.id}", "generator_id", cost.generator_id, generator_ids)
    return errors


def detailed_issues(system: System, strict: bool) -> list[Issue]:
    """Run the checks of :meth:`System.validate_detailed`."""
    issues = [_issue("error", message) for message in structural_errors(system)]
    issues += _slack_issues(system)
    if system.parse_report is not None:
        issues += [_issue("warning", message) for message in system.parse_report.warnings]
    for bus in system.buses:
        issues += _voltage_issues(bus, strict)
    for bus in system.get_pv_buses():
        if not system.get_bus_generators(bus.id):
            issues.append(_issue("error", f"PV bus {bus.id} has no generator"))
    for branch in system.branches:
        if branch.x_pu < 0:
            issues.append(
                _issue("error", f"Branch {branch.id}: Negative reactance X={branch.x_pu:.4f}")
            )
        if branch.r_pu < 0:
            issues.append(
                _issue("warning", f"Branch {branch.id}: Negative resistance R={branch.r_pu:.4f}")
            )
    if strict:
        issues += _unreferenced_bus_issues(system)
    return issues + completeness_issues(system)


def _slack_issues(system: System) -> list[Issue]:
    slack_buses = system.get_slack_buses()
    if not slack_buses:
        return [_issue("warning", "No slack (swing) bus found. A power flow needs one")]
    if len(slack_buses) > 1:
        return [_issue("warning", f"Multiple slack buses found: {[b.id for b in slack_buses]}")]
    return []


def _voltage_issues(bus: Bus, strict: bool) -> list[Issue]:
    severe = "error" if strict else "warning"
    v = bus.v_magnitude
    if v < 0.8:
        return [_issue(severe, f"Bus {bus.id}: Very low voltage {v:.3f} pu")]
    if v < 0.9:
        return [_issue("warning", f"Bus {bus.id}: Low voltage {v:.3f} pu")]
    if v > 1.2:
        return [_issue(severe, f"Bus {bus.id}: Very high voltage {v:.3f} pu")]
    if v > 1.1:
        return [_issue("warning", f"Bus {bus.id}: High voltage {v:.3f} pu")]
    return []


def _unreferenced_bus_issues(system: System) -> list[Issue]:
    referenced = {bus_id for br in system.branches for bus_id in (br.from_bus_id, br.to_bus_id)}
    referenced |= {gen.bus_id for gen in system.generators}
    referenced |= {load.bus_id for load in system.loads}
    return [
        _issue("warning", f"Bus {bus.id}: Not referenced by any branch, generator, or load")
        for bus in system.buses
        if bus.id not in referenced and not bus.is_isolated
    ]


def completeness_issues(system: System) -> list[Issue]:
    """Run the checks of :meth:`System.check_data_completeness`."""
    issues: list[Issue] = []

    missing = sum(1 for b in system.branches if b.rate_a is None)
    if missing:
        issues.append(
            _issue(
                "warning",
                f"Branch ratings: rate_a missing on {missing}/{len(system.branches)} "
                "branches. Thermal loading cannot be assessed; loading status will "
                "be NOT_CLASSIFIED. Use assign_default_ratings() to apply "
                "documented defaults.",
            )
        )

    in_service = [g for g in system.generators if g.is_in_service]
    missing = sum(
        1 for g in in_service if g.get_fault_reactance() is None and not g.is_external_network
    )
    if missing:
        issues.append(
            _issue(
                "warning",
                f"Machine reactances: sub-transient reactance missing on "
                f"{missing}/{len(in_service)} in-service generators. A fault study "
                "treats these machines as absent, which UNDERSTATES fault current. "
                "Use assign_default_reactances() to apply documented defaults.",
            )
        )

    return issues
