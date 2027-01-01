"""Shared identity validation for psforge-grid data models.

Every element in a :class:`~psforge_grid.models.system.System` (Bus, Branch,
Generator, Load, Shunt, GeneratorCost) carries a common identity layer:

- ``id``: unique string identifier (``^[A-Za-z0-9_]+$``, unique across the
  whole system, all element types combined)
- ``order``: optional float defining the position among elements of one type
- ``name``: optional human-readable name (free text)
- ``tags``: list of attribute/grouping tags

This module holds the pieces of that contract that individual models can
enforce on their own: the identifier character set. Uniqueness can only be
checked where all elements are visible, so it lives in
:meth:`System.validate` and the ``System.add_*`` methods.

Tag convention:
    Hierarchies (region, voltage class, facility) are expressed as
    ``"key:value"`` tags until a dedicated field exists, e.g.
    ``["area:kansai", "voltage:500kV", "facility:shin_osaka"]``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable

ID_PATTERN = re.compile(r"^[A-Za-z0-9_]+\Z")
"""Allowed identifier syntax: ASCII letters, digits and underscore, non-empty."""


def validate_id(id_: str, owner: str) -> None:
    """Validate an element identifier against the psforge-grid ID contract.

    Args:
        id_: Identifier to validate.
        owner: Class name of the element being validated, used in the
            error message (e.g. ``"Bus"``).

    Raises:
        ValueError: If ``id_`` is empty or contains characters outside
            ``[A-Za-z0-9_]``.

    Example:
        >>> from psforge_grid.models.identity import validate_id
        >>> validate_id("B1", "Bus")  # valid: silently returns
        >>> validate_id("B-1", "Bus")
        Traceback (most recent call last):
        ...
        ValueError: Invalid Bus id: 'B-1'. Identifiers must match [A-Za-z0-9_]+ (ASCII letters, digits, underscore; e.g. 'B1', 'BR1').
    """
    if not isinstance(id_, str) or not ID_PATTERN.match(id_):
        raise ValueError(
            f"Invalid {owner} id: {id_!r}. Identifiers must match [A-Za-z0-9_]+ "
            "(ASCII letters, digits, underscore; e.g. 'B1', 'BR1')."
        )


def validate_order(order: object) -> None:
    """Check that an ``order`` value can be sorted by.

    Args:
        order: Value to check. None means "after the elements that have one".

    Raises:
        ValueError: If it is neither None nor a number, or if it is NaN.

    Example:
        >>> from psforge_grid.models.identity import validate_order
        >>> validate_order(1.5)
        >>> validate_order("first")
        Traceback (most recent call last):
        ...
        ValueError: Invalid order: 'first'. Must be a number or None.
    """
    if order is not None and (not isinstance(order, int | float) or math.isnan(order)):
        raise ValueError(f"Invalid order: {order!r}. Must be a number or None.")


def freeze_sequence(element: object, name: str) -> None:
    """Turn a list-valued field of a frozen element into a tuple.

    ``frozen=True`` stops a new list from being assigned, but not a change to
    the list that is there. Called from ``__post_init__``, this also detaches
    the element from the list the caller passed in.

    Args:
        element: Element being initialised.
        name: Field to convert.

    Raises:
        ValueError: If the value is a single string, or is not a sequence.

    Example:
        >>> from psforge_grid.models import Load
        >>> Load("LD1", bus_id="B1", p_load=0.1, tags=["area:west"]).tags
        ('area:west',)
    """
    value = getattr(element, name)
    if isinstance(value, str) or not isinstance(value, Iterable):
        raise ValueError(f"Invalid {name}: {value!r}. Must be a list, e.g. ['a', 'b'].")
    object.__setattr__(element, name, tuple(value))


def sanitize_id(raw: str) -> str:
    """Map an arbitrary source-format key onto the identifier character set.

    Every character outside ``[A-Za-z0-9_]`` becomes an underscore, so the
    result is always a valid identifier fragment and the transformation is
    deterministic (same input, same output). A safety net for the rare
    places that must turn an arbitrary string into an identifier, such as
    migrating keys from a v1 JSON file. Generated element ids never embed
    source keys: they are a type prefix plus a sequence number (``BR1``,
    ``G3``), and source keys such as PSS/E circuit IDs stay in their own
    round-trip fields (``circuit_id``, ``machine_id``, ...).

    Args:
        raw: Source-format key (may contain spaces, hyphens, etc.).

    Returns:
        Sanitized fragment; ``"_"`` if ``raw`` is empty.

    Example:
        >>> from psforge_grid.models.identity import sanitize_id
        >>> sanitize_id("Source Bus-1")
        'Source_Bus_1'
        >>> sanitize_id("")
        '_'
    """
    return re.sub(r"[^A-Za-z0-9_]", "_", raw) or "_"


def make_unique(id_: str, used: set[str]) -> str:
    """Resolve an id collision by appending a numeric suffix.

    Args:
        id_: Candidate id.
        used: Ids already taken. Not modified; the caller records the
            returned id.

    Returns:
        ``id_`` itself if free, otherwise ``id_`` with the first free suffix
        among ``_2``, ``_3``, ... appended (``"B1"`` becomes ``"B1_2"``;
        ``_2`` marks the second occurrence).

    Example:
        >>> from psforge_grid.models.identity import make_unique
        >>> make_unique("B1", set())
        'B1'
        >>> make_unique("B1", {"B1"})
        'B1_2'
    """
    if id_ not in used:
        return id_
    n = 2
    while f"{id_}_{n}" in used:
        n += 1
    return f"{id_}_{n}"
