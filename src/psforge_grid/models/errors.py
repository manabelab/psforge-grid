"""Exceptions raised while changing a System."""

from __future__ import annotations

#: How many mistakes the message spells out. One wrong field name can repeat
#: for every element of a large system.
_SHOWN = 3


class UpdateError(ValueError):
    """:meth:`System.update` or :meth:`System.update_many` refused a change.

    Nothing in the system was changed. The message shows the first few mistakes
    and how many there are; ``errors`` holds every one.

    Attributes:
        errors: One message per mistake, naming the element.

    Example:
        >>> from psforge_grid.models import Load, System, UpdateError
        >>> system = System(loads=[Load(f"LD{n}", bus_id="B1", p_load=0.1) for n in range(1, 6)])
        >>> try:
        ...     system.update_many({load.id: {"status": 7} for load in system.loads})
        ... except UpdateError as exc:
        ...     print(len(exc.errors))
        5
    """

    def __init__(self, errors: list[str]) -> None:
        """Initialise the error.

        Args:
            errors: One message per mistake.
        """
        super().__init__(errors)
        self.errors = errors

    def __str__(self) -> str:
        """Return the only mistake, or the count and the first few."""
        if len(self.errors) == 1:
            return self.errors[0]
        shown = "; ".join(self.errors[:_SHOWN])
        more = len(self.errors) - _SHOWN
        rest = f"; and {more} more. UpdateError.errors lists every one" if more > 0 else ""
        return f"{len(self.errors)} mistakes, nothing was changed: {shown}{rest}"
