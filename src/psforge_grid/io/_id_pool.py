"""Id bookkeeping shared by the parsers of number-keyed formats.

PSS/E RAW and MATPOWER identify buses by integer number and every other
element by its position in the file. The parsers map both onto the unified
string ``id`` scheme (see :mod:`psforge_grid.models.identity`): a type prefix
plus a sequence number, unique across all element types of one System.
"""

from __future__ import annotations

from psforge_grid.models.identity import make_unique, sanitize_id


class IdPool:
    """Ids generated during one parse run.

    Every element type draws from the same pool, because ids must be unique
    across the whole System. ``bus_map`` turns a source bus number into the
    generated ``Bus.id`` for element references.

    Example:
        >>> from psforge_grid.io._id_pool import IdPool
        >>> ids = IdPool()
        >>> ids.take("B1"), ids.take("B1"), ids.take("B-5")
        ('B1', 'B1_2', 'B_5')
        >>> ids.bus_map[1] = "B1"
        >>> ids.bus_ref(1), ids.bus_ref(99)
        ('B1', 'B99')
    """

    def __init__(self) -> None:
        self.used: set[str] = set()
        self.bus_map: dict[int, str] = {}

    def take(self, candidate: str) -> str:
        """Reserve ``candidate`` (or a ``_2``-suffixed variant) and return it.

        The candidate is sanitized first, so a negative bus number yields
        ``B_5`` rather than an id that the model would reject.

        Args:
            candidate: Id built from the generation rule, e.g. ``"BR3"``.

        Returns:
            The id actually reserved.
        """
        id_ = make_unique(sanitize_id(candidate), self.used)
        self.used.add(id_)
        return id_

    def add_bus(self, number: int) -> str:
        """Reserve the id ``B{number}`` for a bus and record it in ``bus_map``.

        If a bus number is (invalidly) duplicated, the second bus still gets
        a distinct id (``B5_2``), and references keep pointing at the first.

        Args:
            number: Source bus number.

        Returns:
            The generated ``Bus.id``.
        """
        bus_id = self.take(f"B{number}")
        self.bus_map.setdefault(number, bus_id)
        return bus_id

    def bus_ref(self, number: int) -> str:
        """Return the ``Bus.id`` for a source bus number.

        A number with no bus record still maps to ``B{number}``, so the
        referencing element is kept and :meth:`System.validate` reports the
        dangling reference instead of the element disappearing.

        Args:
            number: Source bus number named by a load, branch, etc.

        Returns:
            The referenced ``Bus.id``.
        """
        return self.bus_map.get(number, sanitize_id(f"B{number}"))
