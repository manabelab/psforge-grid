"""The last step every built-in parser shares.

Reading ends the same way whatever the format: attach the report, stop if the
caller asked for ``strict``, say out loud what the report holds, and warn about
what ``System.validate()`` finds. Keeping it in one place is what makes the
formats behave alike.

The report is about the file: what was skipped or not interpreted. The findings
of ``validate()`` are about the system, which the caller may go on to repair, so
they are announced but not stored in the report.
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

from psforge_grid.io.errors import MalformedRecordError, ParseWarning, ValidationWarning
from psforge_grid.io.parse_report import ParseReportBuilder, SkippedRecord
from psforge_grid.models.system import System

_PACKAGE = __name__.partition(".")[0]

#: How many skipped records or mistakes a warning spells out.
_EXAMPLES = 3


def finish_load(
    system: System,
    builder: ParseReportBuilder,
    filepath: str | Path,
    *,
    strict: bool,
    noun: str = "record",
) -> System:
    """Attach the parse report, and announce its warnings and those of ``validate()``.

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
    report = builder.build()
    if strict and report.skipped:
        first = report.skipped[0]
        # Formats without line numbers identify the record by its section.
        where = "" if first.line_no else f"{first.section}: "
        raise MalformedRecordError(
            f"{report.skipped_count} {noun}(s) could not be read; first: {where}{first.reason}",
            filepath=str(filepath),
            line_no=first.line_no or None,
        )

    if report.skipped:
        # A lost load or generator breaks no reference, so System.validate()
        # cannot notice it. This is the only place that can.
        builder.warn(_describe_skipped(report.skipped, noun))
        report = builder.build()
    system.parse_report = report

    # The report alone is easy to overlook, and the values look plausible.
    stacklevel = _caller_stacklevel()
    for message in report.warnings:
        warnings.warn(f"{Path(filepath).name}: {message}", ParseWarning, stacklevel=stacklevel)
    errors = system.validate()
    if errors:
        message = _describe_mistakes(errors)
        warnings.warn(f"{Path(filepath).name}: {message}", ValidationWarning, stacklevel=stacklevel)
    return system


def _describe_skipped(skipped: tuple[SkippedRecord, ...], noun: str) -> str:
    """Say how many records are missing from the system, with the first few reasons."""
    shown = "; ".join(
        f"{record.section}{f' line {record.line_no}' if record.line_no else ''}: {record.reason}"
        for record in skipped[:_EXAMPLES]
    )
    more = f"; and {len(skipped) - _EXAMPLES} more" if len(skipped) > _EXAMPLES else ""
    return (
        f"{len(skipped)} {noun}(s) could not be read and are missing from the system: "
        f"{shown}{more}. System.parse_report.skipped lists every one"
    )


def _describe_mistakes(errors: list[str]) -> str:
    """Say what ``System.validate()`` found, with the first few messages."""
    shown = "; ".join(errors[:_EXAMPLES])
    more = f"; and {len(errors) - _EXAMPLES} more" if len(errors) > _EXAMPLES else ""
    return (
        f"{len(errors)} mistake(s) in the system: {shown}{more}. "
        "The data is kept as the file states it; System.validate() lists every one"
    )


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
