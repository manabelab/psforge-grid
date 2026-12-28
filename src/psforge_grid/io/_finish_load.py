"""The last step every built-in parser shares.

Reading ends the same way whatever the format: check that the elements refer to
buses that exist, attach the report, stop if the caller asked for ``strict``,
and say out loud what the report holds. Keeping it in one place is what makes
the formats behave alike.
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

from psforge_grid.io.errors import MalformedRecordError, ParseWarning
from psforge_grid.io.parse_report import ParseReportBuilder
from psforge_grid.models._system_checks import reference_errors
from psforge_grid.models.system import System

_PACKAGE = __name__.partition(".")[0]

#: How many broken references a warning spells out. One lost bus can break
#: hundreds of them, and ``System.validate()`` lists them all.
_EXAMPLES = 3


def finish_load(
    system: System,
    builder: ParseReportBuilder,
    filepath: str | Path,
    *,
    strict: bool,
    noun: str = "record",
) -> System:
    """Check references, attach the parse report, and announce its warnings.

    A reference to a missing bus is reported, not repaired: the element stays
    in the system as the file states it, because guessing another bus or
    dropping the element would hide the fault in the file.

    Args:
        system: The system the parser built.
        builder: What the parser recorded while reading.
        filepath: The file that was read, for messages.
        strict: Raise when any record was skipped. Warnings do not raise.
        noun: What the format calls one record, for the error message.

    Returns:
        The same system, with ``parse_report`` set.

    Raises:
        MalformedRecordError: If ``strict`` is set and a record was skipped.
    """
    broken = reference_errors(system)
    if broken:
        shown = "; ".join(broken[:_EXAMPLES])
        more = f"; and {len(broken) - _EXAMPLES} more" if len(broken) > _EXAMPLES else ""
        builder.warn(
            f"{len(broken)} reference(s) name an element that was not read: {shown}{more}. "
            "The elements are kept as the file states them; System.validate() lists every one"
        )

    report = builder.build()
    system.parse_report = report

    if strict and report.skipped:
        first = report.skipped[0]
        # Formats without line numbers identify the record by its section.
        where = "" if first.line_no else f"{first.section}: "
        raise MalformedRecordError(
            f"{report.skipped_count} {noun}(s) could not be read; first: {where}{first.reason}",
            filepath=str(filepath),
            line_no=first.line_no or None,
        )

    # The report alone is easy to overlook, and the values look plausible.
    stacklevel = _caller_stacklevel()
    for message in report.warnings:
        warnings.warn(f"{Path(filepath).name}: {message}", ParseWarning, stacklevel=stacklevel)
    return system


def _caller_stacklevel() -> int:
    """Return the ``stacklevel`` at which :func:`finish_load` blames the user's line.

    The number of psforge frames in between depends on the way in (``from_raw``,
    ``from_file``, ``ScenarioSet.from_json``, ...), so it is counted, not fixed.
    """
    level = 1
    frame = sys._getframe(1)
    while frame.f_back is not None:
        if frame.f_globals.get("__name__", "").partition(".")[0] != _PACKAGE:
            break
        frame = frame.f_back
        level += 1
    return level
