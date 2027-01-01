"""Shared rules for calculation results that are stored as rows.

Packages that calculate with a :class:`~psforge_grid.models.system.System` each
have their own results. What they share is how a result refers to the system, so
that one program can store the results of all of them, next to the system or in
another database, and join them by element id.

This module holds the rules and not the results: a package defines its own row
classes, and a new field in one of them needs no change here.

The rules, which :func:`validate_result_tables` checks:

1. A result is a dict from table name to rows. Names are ``<analysis>_<element>``,
   such as ``acpf_bus``, and ``<analysis>_run`` has one :class:`RunRow`.
2. A row is a frozen dataclass of strings, finite numbers, booleans and ``None``.
   One table has one class of rows.
3. ``bus_id``, ``branch_id``, ``generator_id``, ``load_id`` and ``shunt_id`` are
   ids of elements in the system. A word may come before, as in
   ``faulted_bus_id``. Table ``<analysis>_bus`` has a field ``bus_id``.
4. A ``float`` field has a type of :mod:`psforge_grid.models.units`, and its name
   ends with the unit (``v_magnitude_pu``), because a reader of the stored table
   does not see the type.

Leave out what follows from a row and its element, such as megawatts or loading:
it would have to be updated when a rating changes.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, fields, is_dataclass
from typing import TYPE_CHECKING, Any, get_args, get_type_hints

from psforge_grid.models.units import Unit, field_units

if TYPE_CHECKING:
    from psforge_grid.models.system import System

#: Where the elements that a result field can refer to are in a System.
_ELEMENTS = {
    "bus": "buses",
    "branch": "branches",
    "generator": "generators",
    "load": "loads",
    "shunt": "shunts",
}


@dataclass(frozen=True, kw_only=True)
class RunRow:
    """One calculation: of which system, when, with what, and how it ended.

    A package adds its own fields in a subclass, also a frozen dataclass with
    ``kw_only=True``.

    Attributes:
        run_id: Name of the calculation. None until whoever stores the result
            gives it one.
        case_id: ``System.id``, None if the system has none.
        solved_at: Time of the calculation, ISO 8601 with the offset from UTC.
        converged: Whether a solution was found. If not, the other rows are not a
            state of the system.
        message: Why the calculation failed, empty if it did not.
        settings_json: Settings of the calculation as a JSON object.
        package: Name of the package that calculated, e.g. ``"my-solver"``.
        package_version: Its version.
        grid_version: Version of psforge-grid.
        system_hash: Fingerprint of the data the calculation used, by which the
            package recognises the system again. None if it has no such check.

    Example:
        >>> from dataclasses import dataclass
        >>> @dataclass(frozen=True, kw_only=True)
        ... class MyRunRow(RunRow):
        ...     iterations: int
        >>> MyRunRow(converged=True, package="my-solver", package_version="1.0",
        ...          grid_version="0.12.0", iterations=4).iterations
        4
    """

    run_id: str | None = None
    case_id: str | None = None
    solved_at: str | None = None
    converged: bool
    message: str = ""
    settings_json: str | None = None
    package: str
    package_version: str
    grid_version: str
    system_hash: str | None = None


def validate_result_tables(tables: Mapping[str, Sequence[Any]], system: System) -> list[str]:
    """Check a result against the rules of this module.

    Call it in the tests of a package that makes results, and before storing a
    result that comes from elsewhere. It says nothing about whether the values
    are right.

    Args:
        tables: Rows by table name.
        system: The system that was calculated.

    Returns:
        One message for each mistake, empty if there is none. Mistakes of a row
        class are reported once, and of the values, the first in each field.

    Example:
        >>> from dataclasses import dataclass
        >>> from psforge_grid.models import Bus, System
        >>> @dataclass(frozen=True)
        ... class BusRow:
        ...     bus_id: str
        ...     voltage_status: str
        >>> run = RunRow(converged=True, package="my-solver", package_version="1.0",
        ...              grid_version="0.12.0")
        >>> system = System(buses=[Bus("B1", bus_type=3)])
        >>> validate_result_tables({"my_run": [run], "my_bus": [BusRow("B1", "LOW")]}, system)
        []
        >>> validate_result_tables({"my_run": [run], "my_bus": [BusRow("B2", "LOW")]}, system)
        ["my_bus.bus_id: 'B2' is not in the system"]
    """
    errors = list(_table_errors(tables, system))
    ids = {kind: {e.id for e in getattr(system, name)} for kind, name in _ELEMENTS.items()}
    for name, rows in tables.items():
        classes = list(dict.fromkeys(type(row) for row in rows))
        if len(classes) > 1:
            errors.append(f"{name}: has rows of {len(classes)} classes, expected one")
        for row_class in classes:
            if not is_dataclass(row_class) or not _is_frozen(row_class):
                errors.append(f"{name}: {row_class.__name__} is not a frozen dataclass")
                continue
            errors += [f"{name}.{error}" for error in _class_errors(row_class, name)]
            own = [row for row in rows if type(row) is row_class]
            for field in fields(row_class):
                values = [getattr(row, field.name) for row in own]
                error = _value_error(values, ids.get(_element_kind(field.name) or ""))
                if error:
                    errors.append(f"{name}.{field.name}: {error}")
    return errors


def _table_errors(tables: Mapping[str, Sequence[Any]], system: System) -> Iterator[str]:
    """Mistakes in the names of the tables and in the run table."""
    runs = [name for name in tables if name.endswith("_run")]
    if len(runs) != 1:
        yield f"Expected one table named <analysis>_run, got {len(runs)}"
        return
    analysis = runs[0].removesuffix("run")
    for name in tables:
        if not name.startswith(analysis) or not re.fullmatch(r"[a-z][a-z0-9]*(_[a-z0-9]+)+", name):
            yield f"{name}: expected a lower-case name that starts with {analysis!r}"
    rows = tables[runs[0]]
    if len(rows) != 1 or not isinstance(rows[0], RunRow):
        yield f"{runs[0]}: expected one row, of RunRow or a subclass"
    elif rows[0].case_id != system.id:
        yield f"{runs[0]}.case_id: {rows[0].case_id!r} is not the id of the system, {system.id!r}"


def _is_frozen(row_class: Any) -> bool:
    return bool(row_class.__dataclass_params__.frozen)


def _element_kind(field_name: str) -> str | None:
    """Element type a field refers to: "bus" for bus_id and faulted_bus_id."""
    *_, kind, last = ["", *field_name.split("_")]
    return kind if last == "id" and kind in _ELEMENTS else None


def _class_errors(row_class: Any, table: str) -> Iterator[str]:
    """Mistakes in the fields of a row class."""
    names = [field.name for field in fields(row_class)]
    kind = table.rsplit("_", 1)[-1]
    if kind in _ELEMENTS and f"{kind}_id" not in names:
        yield f"{kind}_id: is missing in {row_class.__name__}"
    units, hints = field_units(row_class), get_type_hints(row_class)
    for name in names:
        unit = units.get(name)
        if unit is None:
            if float in (hints[name], *get_args(hints[name])):
                yield f"{name}: a float needs a type of psforge_grid.models.units"
        elif not name.endswith(_suffix(unit)):
            yield f"{name}: the name must end with {_suffix(unit)!r}, the unit"


def _suffix(unit: Unit) -> str:
    """Ending of the name of a field in this unit, empty for a plain ratio."""
    return {"1": "", "$": "_usd"}.get(unit.symbol, f"_{unit.symbol.lower()}")


def _value_error(values: Sequence[Any], known_ids: set[str] | None) -> str | None:
    """First mistake in the values of one field."""
    for value in values:
        if value is None:
            continue
        # NumPy numbers are refused: JSON and database drivers do not take all of them.
        if type(value) not in (str, int, float, bool):
            return f"{value!r} is a {type(value).__name__}, not a str, int, float, bool or None"
        if isinstance(value, float) and not math.isfinite(value):
            return f"{value!r} is not a finite number"
        if known_ids is not None and value not in known_ids:
            return f"{value!r} is not in the system"
    return None
