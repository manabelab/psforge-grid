"""Units of the numeric element fields, stated once and checked on creation.

A field stays a plain ``float``. Its type says what the number means::

    p_gen: SystemPu            # per unit on the system MVA base
    rate_a: PowerMVA | None    # MVA, never negative

Calculations, JSON and databases see ordinary numbers, and no name has to carry
a suffix for the unit to be known: :func:`field_units` lists it, for example for
the comments on the columns of a database table.

The check catches what is wrong whatever the study: a value that is not a number,
or one below the smallest value its unit allows. It cannot tell 100 MW from
100 p.u., or degrees from radians, because both are possible numbers.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, fields
from functools import cache
from numbers import Real
from types import MappingProxyType
from typing import Annotated, Any, get_args, get_type_hints


@dataclass(frozen=True)
class Unit:
    """What the number in a field means.

    Attributes:
        symbol: Unit symbol, e.g. ``"pu"``, ``"kV"``; ``"1"`` for a plain ratio.
        base: What a per-unit value is relative to. None for every other unit.
        minimum: Smallest value allowed, or None if there is no limit.
    """

    symbol: str
    base: str | None = None
    minimum: float | None = None


SystemPu = Annotated[float, Unit("pu", base="system MVA")]
MachinePu = Annotated[float, Unit("pu", base="machine MVA")]
VoltagePu = Annotated[float, Unit("pu", base="bus kV", minimum=0.0)]
VoltageKV = Annotated[float, Unit("kV", minimum=0.0)]
PowerMVA = Annotated[float, Unit("MVA", minimum=0.0)]
AngleRad = Annotated[float, Unit("rad")]
ResistanceOhm = Annotated[float, Unit("ohm")]
Seconds = Annotated[float, Unit("s", minimum=0.0)]
Ratio = Annotated[float, Unit("1")]
CostUSD = Annotated[float, Unit("$")]

# Units used mostly by calculation results. They are here so that the packages
# that calculate do not each define their own.
PowerMW = Annotated[float, Unit("MW")]
PowerMvar = Annotated[float, Unit("Mvar")]
CurrentKA = Annotated[float, Unit("kA", minimum=0.0)]
AngleDeg = Annotated[float, Unit("deg")]
Percent = Annotated[float, Unit("percent")]
Milliseconds = Annotated[float, Unit("ms", minimum=0.0)]


def field_units(element_type: type) -> Mapping[str, Unit]:
    """Return the unit of every field of an element class that has one.

    Args:
        element_type: ``Bus``, ``Branch``, ``Generator``, ``Load``, ``Shunt`` or
            ``GeneratorCost``.

    Returns:
        Read-only mapping of field name to :class:`Unit`, in field order.
        ``GeneratorCost.coefficients`` is absent: its numbers have different units.

    Example:
        >>> from psforge_grid.models import Generator, field_units
        >>> units = field_units(Generator)
        >>> units["p_gen"].symbol, units["p_gen"].base
        ('pu', 'system MVA')
        >>> units["xdpp_pu"].base
        'machine MVA'
    """
    return _field_units(element_type)


@cache
def _field_units(element_type: Any) -> Mapping[str, Unit]:
    hints = get_type_hints(element_type, include_extras=True)
    units: dict[str, Unit] = {}
    for field in fields(element_type):
        hint = hints[field.name]
        # "SystemPu | None" holds the annotated type as one of its arguments.
        for part in (hint, *get_args(hint)):
            for note in getattr(part, "__metadata__", ()):
                if isinstance(note, Unit):
                    units[field.name] = note
    return MappingProxyType(units)


def validate_units(element: object) -> None:
    """Check every field that has a unit. Called from ``__post_init__``.

    None is accepted, as "the source did not provide it", and so is infinity,
    which files use for "no limit".

    Args:
        element: Element being initialised.

    Raises:
        ValueError: If a value is not a number, or is below the minimum.

    Example:
        >>> from psforge_grid.models import Load
        >>> Load("LD1", bus_id="B1", p_load="0.5")
        Traceback (most recent call last):
        ...
        ValueError: Invalid p_load: '0.5'. Must be a number [pu].
    """
    element_type: Any = type(element)
    for name, unit in _field_units(element_type).items():
        value = getattr(element, name)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, Real) or math.isnan(value):
            raise ValueError(f"Invalid {name}: {value!r}. Must be a number [{unit.symbol}].")
        if unit.minimum is not None and value < unit.minimum:
            raise ValueError(
                f"Invalid {name}: {value!r}. Must be at least {unit.minimum:g} [{unit.symbol}]."
            )


def validate_range(
    name: str,
    value: float | None,
    *,
    minimum: float | None = None,
    above: float | None = None,
    maximum: float | None = None,
) -> None:
    """Check a limit that belongs to one field and not to its unit.

    Args:
        name: Field name, for the message.
        value: Value of the field. None is accepted.
        minimum: Smallest value allowed.
        above: Value that the field must exceed.
        maximum: Largest value allowed.

    Raises:
        ValueError: If the value is outside the range, or infinite.
    """
    if value is None:
        return
    limits = []
    if minimum is not None:
        limits.append((value >= minimum, f"at least {minimum:g}"))
    if above is not None:
        limits.append((value > above, f"above {above:g}"))
    if maximum is not None:
        limits.append((value <= maximum, f"at most {maximum:g}"))
    if math.isinf(value) or not all(ok for ok, _ in limits):
        raise ValueError(
            f"Invalid {name}: {value!r}. Must be finite, "
            f"{' and '.join(text for _, text in limits)}."
        )


def validate_fraction(name: str, value: float | None) -> None:
    """Check a power factor or an efficiency: above 0 and at most 1."""
    validate_range(name, value, above=0.0, maximum=1.0)
