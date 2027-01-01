"""PSS/E RAW file parser.

This module provides functionality to parse PSS/E RAW format files (v33/v34)
and convert them to psforge System objects.

Supported Formats:
    - PSS/E v33: Bus data starts immediately after 3-line case ID header
    - PSS/E v34: Uses explicit "BEGIN XXX DATA" section markers

Architecture:
    The module provides two interfaces:
    - RawParser class: Implements IParser interface for factory pattern
    - parse_raw function: Convenience function for quick usage

    Both use the same parsing logic internally.

Identifier Generation (unified id scheme, grid 0.11.0):
    Every parsed element receives a deterministic string ``id``: a type
    prefix plus the 1-based order of appearance among the records of that
    type that could be read (same input file, same ids):

    - Bus: ``B{number}`` (e.g. ``B1`` from PSS/E bus number 1)
    - Branch: ``BR{n}`` (BRANCH DATA and TRANSFORMER DATA share one sequence)
    - Generator: ``G{n}`` / Load: ``LD{n}`` / Shunt: ``SH{n}``

    Connectivity is deliberately not encoded in the id (it would duplicate
    ``from_bus_id``/``to_bus_id`` and go stale on reconnection). Collisions
    are resolved with :func:`~psforge_grid.models.identity.make_unique`
    (suffix ``_2`` onward) as a safety net. Original source identifiers are
    preserved in ``Bus.number``, ``Branch.circuit_id``,
    ``Generator.machine_id``, ``Load.load_id`` and ``Shunt.shunt_id`` for
    lossless round-trip.

    A record that names a bus number with no BUS DATA record is kept, not
    dropped: its reference is still written as ``B{number}``, and
    :meth:`System.validate` reports it as a reference to a missing bus.

How this parser was derived:
    Neither the Siemens PSS/E Program Operation Manual nor a PSS/E licence was
    used to write it. Nothing here is transcribed from Siemens documentation.

    The v34 support was built by running the parser against published real
    files and correcting what it got wrong, rather than from a specification;
    the primary record of that work is the project note
    ``01_psforge_gridの設計方針/05_追加調査報告書_RAWパーサー動作確認.md``.
    Several record layouts are documented by the fixtures themselves: a v34
    file written by PSS/E carries ``@!`` header comments naming each field, and
    ``tests/fixtures/39bus.raw`` is the reference used here for the generator
    and branch records.

    The origin of the v33 field offsets is no longer recorded and is not
    guessed at here. Checking them against powsybl's public PSS/E
    documentation, and recording that comparison, is outstanding work.

Test Data Sources:
    Terms for every file are recorded in ``tests/fixtures/NOTICE.md``; the
    notices travel with the files.

    - New England 39-bus (v34): NatLabRockies/ParaEMT_public, BSD 3-Clause.
      Written by PSS/E 34.8 itself -- the reference for what a real v34 file
      looks like.
    - Synthetic 2000-bus (v33): Texas A&M Electric Grid Test Case Repository.
    - IEEE 14-bus and 118-bus (v33): written by this package's own RawWriter
      from the pglib-opf MATPOWER cases, which carry the University of
      Washington data under CC BY 4.0. Being psforge's own output, they cannot
      show that the parser reads what other tools produce -- that is what the
      two files above are for.

References:
    - pglib-opf: https://github.com/power-grid-lib/pglib-opf
    - Texas A&M Repository: https://electricgrids.engr.tamu.edu/electric-grid-test-cases/

IDE Navigation Tips:
    - Press F12 on RawParser to see this implementation
    - Press Ctrl+F12 (Mac: Cmd+F12) on IParser to see other implementations
"""

from __future__ import annotations

import contextlib
import math
from pathlib import Path
from typing import Any

from psforge_grid.io._finish_load import finish_load
from psforge_grid.io._id_pool import IdPool
from psforge_grid.io.errors import (
    FileFormatError,
    UnsupportedVersionError,
)
from psforge_grid.io.parse_report import ParseReportBuilder
from psforge_grid.io.protocols import IParser
from psforge_grid.models.branch import Branch
from psforge_grid.models.bus import Bus
from psforge_grid.models.generator import Generator
from psforge_grid.models.load import Load
from psforge_grid.models.shunt import Shunt
from psforge_grid.models.system import System

#: RAW revisions this parser reads. A file declaring anything else is refused
#: rather than parsed partially: a newer revision moves fields, and reading the
#: records that happen to still line up drops the rest without a word.
SUPPORTED_REVISIONS = (32, 33, 34)


class _RecordError(Exception):
    """A single record could not be read. Carries the reason for the report."""


def _split_fields(line: str) -> list[str]:
    """Split one RAW record into fields.

    PSS/E separates fields by commas **or** blanks, and the two are mixed in
    practice -- ``0     100.00  33 , 0, 0, 60.00`` is a real case header. A
    comma always ends a field; a run of blanks ends a field too, but a blank run
    followed by a comma is one separator, not two. Consecutive commas do mark an
    omitted field, so they yield an empty string.

    Quoted text is kept intact, including the blanks and commas inside it.

    Args:
        line: One record from a RAW file, without its trailing newline.

    Returns:
        The fields, stripped of surrounding blanks and of the quotes that
        delimited them.

    Example:
        >>> _split_fields("1,'Bus 1  ', 138.0,3")
        ['1', 'Bus 1', '138.0', '3']
        >>> _split_fields("0     100.00  33 , 0, 0, 60.00")
        ['0', '100.00', '33', '0', '0', '60.00']
        >>> _split_fields("1, ,3")
        ['1', '', '3']
    """
    fields: list[str] = []
    current: list[str] = []
    quote: str | None = None
    pending_separator = False  # a blank run is held until we know what follows

    for char in line:
        if quote is not None:
            if char == quote:
                quote = None
            else:
                current.append(char)
            continue

        if char in "'\"":
            if pending_separator:
                fields.append("".join(current).strip())
                current = []
                pending_separator = False
            quote = char
            continue

        if char == ",":
            fields.append("".join(current).strip())
            current = []
            pending_separator = False
            continue

        if char.isspace():
            if current or quote is not None:
                pending_separator = True
            continue

        if pending_separator:
            fields.append("".join(current).strip())
            current = []
            pending_separator = False
        current.append(char)

    if current or pending_separator or quote is not None:
        fields.append("".join(current).strip())
    return fields


def _required(fields: list[str], index: int, name: str) -> str:
    """Return a field the record cannot be understood without.

    Args:
        fields: Fields of the record.
        index: 0-based position of the field.
        name: Field name as the format spells it, used in the skip reason.

    Returns:
        The field value.

    Raises:
        _RecordError: If the field is missing or empty. The record is then
            skipped and recorded rather than filled with a made-up default:
            a bus record truncated before ``IDE`` would otherwise turn a PV bus
            into a PQ bus without a word.
    """
    if index >= len(fields) or fields[index] == "":
        raise _RecordError(f"missing required field {name} (index {index}, got {len(fields)})")
    return fields[index]


def _required_int(fields: list[str], index: int, name: str) -> int:
    """Return a required field as an int, or raise :class:`_RecordError`."""
    value = _required(fields, index, name)
    try:
        return int(float(value))
    except ValueError as exc:
        raise _RecordError(f"{name}: could not read {value!r} as an integer") from exc


def _required_float(fields: list[str], index: int, name: str) -> float:
    """Return a required field as a float, or raise :class:`_RecordError`."""
    value = _required(fields, index, name)
    try:
        return float(value)
    except ValueError as exc:
        raise _RecordError(f"{name}: could not read {value!r} as a number") from exc


def _optional_float(fields: list[str], index: int, default: float | None) -> float | None:
    """Return an optional numeric field, falling back to ``default``.

    Used only for fields the format itself allows to be absent (limits, owner
    data). Never used for a field that changes what the element *is*.
    """
    if index >= len(fields) or fields[index] == "":
        return default
    try:
        return float(fields[index])
    except ValueError:
        return default


def _optional_number(fields: list[str], index: int, default: float) -> float:
    """Return an optional numeric field that always has a usable value.

    The ``float | None`` variant above is for fields that stay ``None`` when the
    source did not provide them; this one is for fields the model requires and
    the format lets the writer omit, such as the normal voltage limits.
    """
    value = _optional_float(fields, index, default)
    return default if value is None else value


def _optional_int(fields: list[str], index: int, default: int) -> int:
    """Return an optional integer field, falling back to ``default``."""
    if index >= len(fields) or fields[index] == "":
        return default
    try:
        return int(float(fields[index]))
    except ValueError:
        return default


def _any_nonzero(fields: list[str], *indices: int) -> bool:
    """Whether any of these optional fields holds a number other than 0."""
    return any(_optional_number(fields, index, 0.0) != 0.0 for index in indices)


class _IgnoredFields:
    """Counts the records of a block that use a field the parser does not read.

    A value left out of the model changes the result of a calculation while the
    system still looks complete, so each kind is announced once per block.

    Args:
        section: Data block the records belong to.
    """

    def __init__(self, section: str) -> None:
        self._section = section
        self._lines: dict[str, list[int]] = {}

    def note(self, line_no: int, message: str) -> None:
        """Count one record. ``message`` completes "N record(s), first at line L, ..."."""
        self._lines.setdefault(message, []).append(line_no)

    def warn(self, builder: ParseReportBuilder) -> None:
        """Put one warning per message into the report."""
        for message, lines in self._lines.items():
            builder.warn(
                f"{self._section}: {len(lines)} record(s), first at line {lines[0]}, {message}"
            )


def _is_terminator(line: str) -> bool:
    """Whether a line ends a data section rather than holding a record."""
    stripped = line.strip()
    return stripped.startswith("0 /") or stripped.startswith("Q") or stripped in ("0", "0/")


class RawParser(IParser):
    """PSS/E RAW format parser.

    Parses PSS/E RAW files (v33/v34) and constructs System objects.
    This class implements the IParser interface for use with ParserFactory.

    Supported Versions:
        - v33: Traditional format with fixed section order
        - v34: Modern format with explicit "BEGIN XXX DATA" markers

    See IParser.parse() for full documentation of the parse method.

    Example:
        >>> from psforge_grid.io.raw_parser import RawParser
        >>> parser = RawParser()
        >>> system = parser.parse("ieee14.raw")  # doctest: +SKIP
        >>>
        >>> # Or use the convenience function:
        >>> from psforge_grid.io import parse_raw
        >>> system = parse_raw("ieee14.raw")  # doctest: +SKIP
    """

    @property
    def supported_extensions(self) -> list[str]:
        """Return list of supported file extensions."""
        return ["raw", "RAW"]

    @property
    def format_name(self) -> str:
        """Return human-readable format name."""
        return "PSS/E RAW"

    def parse(self, filepath: str | Path, *, strict: bool = False) -> System:
        """Parse PSS/E RAW file and return a System object.

        See IParser.parse() for full documentation.
        """
        return _parse_raw_impl(filepath, strict=strict)


def parse_raw(filepath: str | Path, *, strict: bool = False) -> System:
    """Parse PSS/E RAW file and return a System object.

    Convenience function for parsing PSS/E RAW files. For factory pattern
    usage, see RawParser class or ParserFactory.

    Reads a PSS/E RAW format file (v33 or v34) and constructs a complete
    System object with buses, branches, generators, loads, and shunts.

    Args:
        filepath: Path to .raw file

    Returns:
        System object containing parsed power system data

    Raises:
        FileNotFoundError: If the specified file does not exist
        ValueError: If the file format is invalid or cannot be parsed

    Note:
        - Supports both v33 and v34 PSS/E RAW formats
        - v33: Bus data starts immediately after 3-line case ID
        - v34: Uses explicit "BEGIN XXX DATA" section markers
        - Comments (lines starting with '@') are ignored
        - Empty lines and whitespace are handled automatically
        - Section markers ('0 /' or 'Q') denote end of data sections
        - Power values (MW, MVAr) are converted to per-unit on system base MVA
        - Element ids are generated deterministically: type prefix plus
          appearance order within the type (``B1``, ``BR1``, ``G1``, ...);
          source identifiers are kept in
          ``number``/``circuit_id``/``machine_id``/``load_id``/``shunt_id``

    See Also:
        - RawParser: Class implementing IParser interface
        - ParserFactory: Factory for creating parsers
        - System.from_raw(): Alternative factory method
    """
    return _parse_raw_impl(filepath, strict=strict)


def _parse_raw_impl(filepath: str | Path, *, strict: bool = False) -> System:
    """Internal implementation of RAW file parsing.

    This is the shared implementation used by both parse_raw()
    and RawParser.parse().
    """
    filepath = Path(filepath)
    if not filepath.exists():
        raise FileNotFoundError(f"File not found: {filepath}")

    builder = ParseReportBuilder(format="raw")

    try:
        raw_text = filepath.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        raise FileFormatError(f"could not read the file: {e}", filepath=str(filepath)) from e
    if "�" in raw_text:
        # Previously these bytes were dropped with errors="ignore", which could
        # silently change a bus name or a numeric field.
        builder.warn("file is not valid UTF-8; undecodable bytes were replaced")
    lines = list(enumerate(raw_text.splitlines(), start=1))

    # Split file into sections
    sections = _split_sections(lines)

    # Parse CASE IDENTIFICATION section for base MVA and case title
    base_mva, case_title, revision = _parse_case_id(
        sections.get("CASE_ID", []), builder, str(filepath)
    )
    ids = IdPool(str(filepath))

    # Buses first: every other element references them.
    buses = _parse_bus_data(sections.get("BUS_DATA", []), builder, ids)
    loads = _parse_load_data(sections.get("LOAD_DATA", []), base_mva, builder, ids)
    shunts = _parse_fixed_shunt_data(sections.get("FIXED_SHUNT_DATA", []), base_mva, builder, ids)
    shunts += _parse_switched_shunt_data(
        sections.get("SWITCHED_SHUNT_DATA", []),
        base_mva,
        builder,
        ids,
        start_order=float(len(shunts)) + 1.0,
    )
    generators = _parse_generator_data(sections.get("GENERATOR_DATA", []), base_mva, builder, ids)
    branches = _parse_branch_data(sections.get("BRANCH_DATA", []), builder, ids, revision)
    # Transformers (v34 format) are Branch elements too, so they continue the
    # branch sequence.
    branches += _parse_transformer_data(
        sections.get("TRANSFORMER_DATA", []),
        builder,
        ids,
        start_order=float(len(branches)) + 1.0,
    )

    _warn_unread_blocks(sections, builder)

    if not buses:
        # An empty System is indistinguishable from a genuinely empty grid, and
        # whatever reads it next -- an LLM above all -- will analyse it as real.
        report = builder.build()
        raise FileFormatError(
            f"no bus records could be read; the file does not look like a PSS/E RAW case "
            f"({report.records_read} records read, {report.skipped_count} skipped)",
            filepath=str(filepath),
        )

    system = System(
        buses=buses,
        branches=branches,
        generators=generators,
        loads=loads,
        shunts=shunts,
        base_mva=base_mva,
        name=filepath.name,
        description=case_title or None,
    )
    return finish_load(system, builder, filepath, strict=strict)


#: Placeholder for the block after the header, whose identity is only known
#: once a terminator names it.
_PROVISIONAL = "__AFTER_HEADER__"

#: Data blocks in the order PSS/E writes them. Some of them are not turned into
#: elements (:data:`_UNREAD_NETWORK_BLOCKS`); they are listed so that a terminator naming one of them
#: moves the reader to the right place instead of losing everything after it.
_BLOCK_LABELS: tuple[tuple[str, str], ...] = (
    ("SYSTEM-WIDE DATA", "SYSTEM_WIDE_DATA"),
    ("BUS DATA", "BUS_DATA"),
    ("LOAD DATA", "LOAD_DATA"),
    ("FIXED SHUNT DATA", "FIXED_SHUNT_DATA"),
    ("GENERATOR DATA", "GENERATOR_DATA"),
    ("BRANCH DATA", "BRANCH_DATA"),
    ("TRANSFORMER DATA", "TRANSFORMER_DATA"),
    ("AREA DATA", "AREA_DATA"),
    ("TWO-TERMINAL DC DATA", "TWO_TERMINAL_DC_DATA"),
    ("VSC DC LINE DATA", "VSC_DC_DATA"),
    ("IMPEDANCE CORRECTION DATA", "IMPEDANCE_CORRECTION_DATA"),
    ("MULTI-TERMINAL DC DATA", "MULTI_TERMINAL_DC_DATA"),
    ("MULTI-SECTION LINE DATA", "MULTI_SECTION_LINE_DATA"),
    ("ZONE DATA", "ZONE_DATA"),
    ("INTER-AREA TRANSFER DATA", "INTER_AREA_TRANSFER_DATA"),
    ("OWNER DATA", "OWNER_DATA"),
    ("FACTS DEVICE DATA", "FACTS_DATA"),
    ("SWITCHED SHUNT DATA", "SWITCHED_SHUNT_DATA"),
    ("GNE DEVICE DATA", "GNE_DATA"),
    ("INDUCTION MACHINE DATA", "INDUCTION_MACHINE_DATA"),
)

#: v34 only, between BRANCH DATA and TRANSFORMER DATA. Kept out of
#: :data:`_BLOCK_LABELS` because v33 files, whose blocks may be identified by
#: order alone, do not have it.
_SWITCHING_DEVICE_LABEL = ("SYSTEM SWITCHING DEVICE DATA", "SYSTEM_SWITCHING_DEVICE_DATA")

#: Blocks that change the network solution but are not turned into elements.
#: Area, zone, owner, transfer and line-grouping records do not, so leaving
#: them out needs no warning.
_UNREAD_NETWORK_BLOCKS = (
    _SWITCHING_DEVICE_LABEL,
    ("TWO-TERMINAL DC DATA", "TWO_TERMINAL_DC_DATA"),
    ("VSC DC LINE DATA", "VSC_DC_DATA"),
    ("IMPEDANCE CORRECTION DATA", "IMPEDANCE_CORRECTION_DATA"),
    ("MULTI-TERMINAL DC DATA", "MULTI_TERMINAL_DC_DATA"),
    ("FACTS DEVICE DATA", "FACTS_DATA"),
    ("GNE DEVICE DATA", "GNE_DATA"),
    ("INDUCTION MACHINE DATA", "INDUCTION_MACHINE_DATA"),
)


def _warn_unread_blocks(
    sections: dict[str, list[tuple[int, str]]], builder: ParseReportBuilder
) -> None:
    """Note every block that holds network data this parser does not read.

    Args:
        sections: Data blocks of the file, from :func:`_split_sections`.
        builder: Report being filled for this parse run.
    """
    for label, name in _UNREAD_NETWORK_BLOCKS:
        lines = sections.get(name)
        if lines:
            # Lines, not records: some of these records span several lines.
            builder.warn(
                f"{label}: not supported; {len(lines)} line(s) from line {lines[0][0]} "
                "were ignored and are absent from the model"
            )


def _next_block(ended: str | None) -> str | None:
    """Return the block that follows ``ended``, or ``None`` at the end.

    Files written without the "BEGIN ... DATA" half of the terminator comment
    rely on block order alone. Without this, everything after the first
    terminator is dropped -- and dropped silently, because no record is ever
    even attempted.

    Args:
        ended: Name of the block that just ended, or ``None`` if unknown.

    Returns:
        Name of the next block, or ``None`` if the order is exhausted or the
        block that ended is unknown.
    """
    if ended is None:
        return None
    if ended == _SWITCHING_DEVICE_LABEL[1]:
        return "TRANSFORMER_DATA"
    names = [name for _, name in _BLOCK_LABELS]
    try:
        index = names.index(ended)
    except ValueError:
        return None
    return names[index + 1] if index + 1 < len(names) else None


def _split_sections(lines: list[tuple[int, str]]) -> dict[str, list[tuple[int, str]]]:
    """Split a RAW file into its data blocks, keeping source line numbers.

    Line numbers are carried through so that a record which cannot be read can
    be reported against its place in the original file.

    Args:
        lines: ``(1-based line number, line text)`` for every line of the file.

    Returns:
        Mapping of block name to the numbered lines it contains. The case
        identification header is returned under ``"CASE_ID"``.
    """
    labels = (*_BLOCK_LABELS, _SWITCHING_DEVICE_LABEL)
    markers = tuple((f"BEGIN {label}", name) for label, name in labels)
    end_markers = tuple((f"END OF {label}", name) for label, name in labels)

    sections: dict[str, list[tuple[int, str]]] = {}
    current_section: str | None = None
    current_lines: list[tuple[int, str]] = []
    case_id_lines: list[tuple[int, str]] = []
    header_count = 0

    for line_no, raw in lines:
        line = raw.strip()

        # Skip comments
        if line.startswith("@"):
            continue

        # Case identification header (first three non-comment lines)
        if header_count < 3 and current_section is None:
            case_id_lines.append((line_no, line))
            header_count += 1
            if header_count == 3:
                sections["CASE_ID"] = case_id_lines
                # What follows the header depends on the revision: bus data in
                # v33, system-wide parameters in v34. Rather than guess, hold
                # the lines until a terminator says which block just ended.
                current_section = _PROVISIONAL
            continue

        line_upper = line.upper()

        if _is_terminator(line):
            if current_section:
                sections.setdefault(current_section, []).extend(current_lines)
                current_lines = []
                if current_section == _PROVISIONAL:
                    pass  # renamed just below, once the terminator is read
            ended = current_section
            current_section = None
            # A terminator may name the next block ("BEGIN LOAD DATA"), name the
            # block that just ended ("END OF BUS DATA"), or name nothing at all.
            for marker, name in end_markers:
                if marker in line_upper:
                    ended = name
                    break
            if ended is None or ended == _PROVISIONAL:
                # Nothing named the block that just ended, so fall back to the
                # v33 convention that bus data comes first.
                ended = "BUS_DATA"
            if _PROVISIONAL in sections:
                sections[ended] = sections.pop(_PROVISIONAL) + sections.get(ended, [])
            if not any(marker in line_upper for marker, _ in markers):
                current_section = _next_block(ended)

        started = False
        for marker, name in markers:
            if marker in line_upper:
                current_section = name
                started = True
                break
        if started or _is_terminator(line):
            continue

        if current_section and line:
            current_lines.append((line_no, line))

    if current_section and current_lines:
        sections.setdefault(current_section, []).extend(current_lines)

    if "CASE_ID" not in sections and case_id_lines:
        # Fewer than three lines before the data began. Keep what there is so
        # the header check can report what is actually wrong with the file.
        sections["CASE_ID"] = case_id_lines

    return sections


def _parse_case_id(
    lines: list[tuple[int, str]],
    builder: ParseReportBuilder,
    filepath: str,
) -> tuple[float, str, int | None]:
    """Read the case identification header and check the file is one we can read.

    PSS/E RAW header (v33)::

        Line 1: IC, SBASE, REV, XFRRAT, NXFRAT, BASFRQ / comment
        Line 2: Case title line 1
        Line 3: Case title line 2

    Args:
        lines: Numbered lines of the CASE_ID block.
        builder: Report being filled for this parse run.
        filepath: Path of the file, used in error messages.

    Returns:
        ``(base_mva, case_title, revision)``. ``revision`` is None when the
        header does not state a readable one.

    Raises:
        FileFormatError: If the header is unreadable, if IC is not 0 (the file
            is a change case to be applied to an existing one, not a base case),
            or if SBASE is not a positive number.
        UnsupportedVersionError: If REV names a revision outside
            :data:`SUPPORTED_REVISIONS`.
    """
    base_mva = 100.0
    case_title = ""
    revision: int | None = None

    if not lines:
        raise FileFormatError("the file has no case identification header", filepath=filepath)

    line_no, first_line = lines[0]
    # Everything after the first "/" is a comment, and may contain commas.
    fields = _split_fields(first_line.split("/", 1)[0])

    try:
        ic = int(float(_required(fields, 0, "IC")))
    except (_RecordError, ValueError) as exc:
        raise FileFormatError(
            f"the first line is not a PSS/E case identification record: {first_line[:60]!r}",
            filepath=filepath,
            line_no=line_no,
        ) from exc

    if ic != 0:
        raise FileFormatError(
            f"IC={ic}: this file changes an existing case rather than defining a base case; "
            "only IC=0 files can be read on their own",
            filepath=filepath,
            line_no=line_no,
        )

    try:
        base_mva = float(_required(fields, 1, "SBASE"))
    except (_RecordError, ValueError) as exc:
        raise FileFormatError(
            "SBASE (system base MVA) could not be read from the header",
            filepath=filepath,
            line_no=line_no,
        ) from exc
    if base_mva <= 0:
        raise FileFormatError(
            f"SBASE={base_mva}: the system base MVA must be positive",
            filepath=filepath,
            line_no=line_no,
        )

    if len(fields) > 2 and fields[2] != "":
        try:
            revision = int(float(fields[2]))
        except ValueError:
            builder.warn(f"REV field {fields[2]!r} is not a number; revision not checked")
        else:
            if revision not in SUPPORTED_REVISIONS:
                raise UnsupportedVersionError(
                    f"RAW revision {revision} is not supported "
                    f"(this parser reads {', '.join(str(r) for r in SUPPORTED_REVISIONS)}); "
                    "reading it partially would drop whatever the revision moved",
                    filepath=filepath,
                    line_no=line_no,
                )
    else:
        builder.warn("header does not declare a REV; assuming a supported revision")

    # Lines 2-3 hold the case title
    title_parts = []
    for _, text in lines[1:3]:
        stripped = text.strip()
        if stripped and not stripped.startswith("BEGIN ") and not stripped.startswith("GENERAL,"):
            title_parts.append(stripped)
    case_title = " ".join(title_parts).strip()

    return base_mva, case_title, revision


def _parse_bus_data(
    lines: list[tuple[int, str]], builder: ParseReportBuilder, ids: IdPool
) -> list[Bus]:
    """Parse the BUS DATA block.

    Record layout (v33)::

        I, 'NAME', BASKV, IDE, AREA, ZONE, OWNER, VM, VA, NVHI, NVLO, EVHI, EVLO

    ``IDE`` (bus type) and ``VM``/``VA`` are required rather than defaulted: a
    record truncated before ``IDE`` would otherwise be read as a PQ bus at
    1.0 pu, turning a PV bus into a different element without a word.

    Args:
        lines: Numbered lines of the block.
        builder: Report being filled for this parse run.
        ids: Id pool of this parse run. Each bus gets ``B{number}``, and
            ``ids.bus_map`` is filled for the blocks that reference buses.

    Returns:
        The buses that could be read. Records that could not are recorded in
        the report.
    """
    buses = []
    order = 0.0

    for line_no, line in lines:
        if not line or _is_terminator(line):
            continue

        try:
            fields = _split_fields(line)
            number = _required_int(fields, 0, "I")
            base_kv = _required_float(fields, 2, "BASKV")
            bus_type = _required_int(fields, 3, "IDE")
            v_magnitude = _required_float(fields, 7, "VM")
            v_angle_deg = _required_float(fields, 8, "VA")
        except _RecordError as exc:
            builder.skip(line_no, "BUS DATA", str(exc), line)
            continue

        name = fields[1] if len(fields) > 1 and fields[1] != "" else None
        bus_id = ids.add_bus(number, line_no)
        order += 1.0
        with builder.skip_invalid(line_no, "BUS DATA", line):
            bus = Bus(
                bus_id,
                bus_type=bus_type,
                base_kv=base_kv,
                v_magnitude=v_magnitude,
                v_angle=v_angle_deg * math.pi / 180.0,
                area=_optional_int(fields, 4, 1),
                zone=_optional_int(fields, 5, 1),
                v_max=_optional_number(fields, 9, 1.1),
                v_min=_optional_number(fields, 10, 0.9),
                number=number,
                order=order,
                name=name,
            )
            buses.append(bus)
            builder.record_read()

    return buses


def _parse_load_data(
    lines: list[tuple[int, str]], base_mva: float, builder: ParseReportBuilder, ids: IdPool
) -> list[Load]:
    """Parse the LOAD DATA block.

    Record layout (v33)::

        I, ID, STATUS, AREA, ZONE, PL, QL, IP, IQ, YP, YQ, OWNER, SCALE, INTRPT

    Args:
        lines: Numbered lines of the block.
        base_mva: System base MVA, for the conversion to per-unit.
        builder: Report being filled for this parse run.
        ids: Id pool of this parse run. Each load gets ``LD{n}``.

    Returns:
        The loads that could be read. Only the constant-power part is; the rest
        of a record is announced in the report.
    """
    loads = []
    ignored = _IgnoredFields("LOAD DATA")
    order = 0.0

    for line_no, line in lines:
        if not line or _is_terminator(line):
            continue

        try:
            fields = _split_fields(line)
            bus_num = _required_int(fields, 0, "I")
            p_load_mw = _required_float(fields, 5, "PL")
            q_load_mvar = _required_float(fields, 6, "QL")
        except _RecordError as exc:
            builder.skip(line_no, "LOAD DATA", str(exc), line)
            continue

        order += 1.0
        with builder.skip_invalid(line_no, "LOAD DATA", line):
            loads.append(
                Load(
                    ids.take(f"LD{int(order)}"),
                    bus_id=ids.bus_ref(bus_num),
                    p_load=p_load_mw / base_mva,
                    q_load=q_load_mvar / base_mva,
                    status=_optional_int(fields, 2, 1),
                    load_id=fields[1] if len(fields) > 1 and fields[1] != "" else "1",
                    order=order,
                )
            )
            builder.record_read()
            if _any_nonzero(fields, 7, 8, 9, 10):
                ignored.note(
                    line_no,
                    "have a constant-current or constant-admittance part (IP, IQ, YP, YQ). "
                    "It is not read: p_load and q_load are the constant-power part only",
                )
            if _any_nonzero(fields, 14, 15):
                ignored.note(
                    line_no,
                    "have distributed generation (DGENP, DGENQ). It is not read: p_load and "
                    "q_load do not include it",
                )

    ignored.warn(builder)
    return loads


def _parse_fixed_shunt_data(
    lines: list[tuple[int, str]], base_mva: float, builder: ParseReportBuilder, ids: IdPool
) -> list[Shunt]:
    """Parse the FIXED SHUNT DATA block.

    Record layout (v33)::

        I, ID, STATUS, GL, BL

    Args:
        lines: Numbered lines of the block.
        base_mva: System base MVA, for the conversion to per-unit.
        builder: Report being filled for this parse run.
        ids: Id pool of this parse run. Each shunt gets ``SH{n}``.

    Returns:
        The shunts that could be read.
    """
    shunts = []
    order = 0.0

    for line_no, line in lines:
        if not line or _is_terminator(line):
            continue

        try:
            fields = _split_fields(line)
            bus_num = _required_int(fields, 0, "I")
            g_mw = _required_float(fields, 3, "GL")
            b_mvar = _required_float(fields, 4, "BL")
        except _RecordError as exc:
            builder.skip(line_no, "FIXED SHUNT DATA", str(exc), line)
            continue

        order += 1.0
        with builder.skip_invalid(line_no, "FIXED SHUNT DATA", line):
            shunts.append(
                Shunt(
                    ids.take(f"SH{int(order)}"),
                    bus_id=ids.bus_ref(bus_num),
                    g_pu=g_mw / base_mva,
                    b_pu=b_mvar / base_mva,
                    status=_optional_int(fields, 2, 1),
                    shunt_id=fields[1] if len(fields) > 1 and fields[1] != "" else "1",
                    order=order,
                )
            )
            builder.record_read()

    return shunts


def _parse_switched_shunt_data(
    lines: list[tuple[int, str]],
    base_mva: float,
    builder: ParseReportBuilder,
    ids: IdPool,
    start_order: float = 1.0,
) -> list[Shunt]:
    """Parse the SWITCHED SHUNT DATA block.

    Record layout (v33 and v34)::

        I, MODSW, ADJM, STAT, VSWHI, VSWLO, SWREM, RMPCT, 'RMIDNT', BINIT,
        N1, B1, N2, B2, ... N8, B8

    Each one is read as a shunt fixed at ``BINIT``, the susceptance in the case
    as it was saved. That reproduces the saved power flow. What is lost is the
    reaction to a change: PSS/E would switch steps to hold the voltage, unless
    ``MODSW`` is 0 (locked), and the fixed value does not.

    Args:
        lines: Numbered lines of the block.
        base_mva: System base MVA, for the conversion to per-unit.
        builder: Report being filled for this parse run.
        ids: Id pool of this parse run. Ids continue the ``SH{n}`` of the fixed
            shunts.
        start_order: Order value for the first switched shunt.

    Returns:
        The shunts that could be read, tagged ``type:switched_shunt``.
        ``shunt_id`` stays None, because the record has no such field.
    """
    shunts = []
    ignored = _IgnoredFields("SWITCHED SHUNT DATA")
    order = start_order - 1.0

    for line_no, line in lines:
        if not line or _is_terminator(line):
            continue

        try:
            fields = _split_fields(line)
            bus_num = _required_int(fields, 0, "I")
            b_mvar = _required_float(fields, 9, "BINIT")
        except _RecordError as exc:
            builder.skip(line_no, "SWITCHED SHUNT DATA", str(exc), line)
            continue

        order += 1.0
        with builder.skip_invalid(line_no, "SWITCHED SHUNT DATA", line):
            shunts.append(
                Shunt(
                    ids.take(f"SH{int(order)}"),
                    bus_id=ids.bus_ref(bus_num),
                    b_pu=b_mvar / base_mva,
                    status=_optional_int(fields, 3, 1),
                    num_steps=sum(_optional_int(fields, i, 0) for i in range(10, 26, 2)) or None,
                    order=order,
                    tags=("type:switched_shunt",),
                )
            )
            builder.record_read()
            if _optional_int(fields, 1, 1) != 0:
                ignored.note(
                    line_no,
                    "switch by themselves (MODSW other than 0). They were read as shunts fixed at "
                    "BINIT; the switching is not modelled",
                )

    ignored.warn(builder)
    return shunts


def _parse_generator_data(
    lines: list[tuple[int, str]], base_mva: float, builder: ParseReportBuilder, ids: IdPool
) -> list[Generator]:
    """Parse the GENERATOR DATA block.

    Record layout (v33)::

        I, ID, PG, QG, QT, QB, VS, IREG, MBASE, ZR, ZX, RT, XT, GTAP, STAT, ...

    ``QT``/``QB`` stay optional and become ``None`` when absent, following the
    "Optional + None = source not provided" rule; ``VS`` is required because a
    generator with an invented voltage setpoint is a different machine.

    Args:
        lines: Numbered lines of the block.
        base_mva: System base MVA, for the conversion to per-unit.
        builder: Report being filled for this parse run.
        ids: Id pool of this parse run. Each generator gets ``G{n}``.

    Returns:
        The generators that could be read. Remote voltage control is not;
        records that use it are announced in the report. The machine impedance
        (ZR, ZX) is not either, but almost every file states one and a power
        flow has no use for it, so it is only documented here.
    """
    generators = []
    ignored = _IgnoredFields("GENERATOR DATA")
    order = 0.0

    for line_no, line in lines:
        if not line or _is_terminator(line):
            continue

        try:
            fields = _split_fields(line)
            bus_num = _required_int(fields, 0, "I")
            p_gen_mw = _required_float(fields, 2, "PG")
            q_gen_mvar = _required_float(fields, 3, "QG")
            v_setpoint = _required_float(fields, 6, "VS")
        except _RecordError as exc:
            builder.skip(line_no, "GENERATOR DATA", str(exc), line)
            continue

        q_max_mvar = _optional_float(fields, 4, None)
        q_min_mvar = _optional_float(fields, 5, None)
        mbase = _optional_number(fields, 8, base_mva)

        order += 1.0
        with builder.skip_invalid(line_no, "GENERATOR DATA", line):
            generators.append(
                Generator(
                    ids.take(f"G{int(order)}"),
                    bus_id=ids.bus_ref(bus_num),
                    p_gen=p_gen_mw / base_mva,
                    q_gen=q_gen_mvar / base_mva,
                    v_setpoint=v_setpoint,
                    q_max=q_max_mvar / base_mva if q_max_mvar is not None else None,
                    q_min=q_min_mvar / base_mva if q_min_mvar is not None else None,
                    mbase=mbase,
                    status=_optional_int(fields, 14, 1),
                    machine_id=fields[1] if len(fields) > 1 and fields[1] != "" else "1",
                    order=order,
                )
            )
            builder.record_read()
            if _optional_int(fields, 7, 0) not in (0, bus_num):
                ignored.note(
                    line_no,
                    "control the voltage of another bus (IREG). This is not read: v_setpoint is "
                    "VS as written, but it belongs to that bus, not to the generator's own",
                )

    ignored.warn(builder)
    return generators


def _parse_branch_data(
    lines: list[tuple[int, str]],
    builder: ParseReportBuilder,
    ids: IdPool,
    revision: int | None = None,
) -> list[Branch]:
    """Parse the BRANCH DATA block (v33 and v34 layouts).

    The two layouts differ by one field::

        v33: I, J, CKT, R, X, B, RATEA, RATEB, RATEC, GI, BI, GJ, BJ, ST, ...
        v34: I, J, CKT, R, X, B, NAME, RATE1..RATE12, GI, BI, GJ, BJ, STAT, ...

    v34 inserts ``NAME`` at index 6. The header's REV says which layout applies.
    The fields alone do not: a blank NAME looks like an omitted RATEA, and
    reading a v34 record as v33 takes the status from a rating column, which
    opens every line in the file. Without a REV, a NAME that is not a number or
    a record longer than v33 allows (24 fields) means v34.

    Args:
        lines: Numbered lines of the block.
        builder: Report being filled for this parse run.
        ids: Id pool of this parse run. Each branch gets ``BR{n}``.
        revision: REV from the header, or None if it states none.

    Returns:
        The branches that could be read. Shunts at the line ends (GI, BI, GJ,
        BJ) are not; records that have them are announced in the report.
    """
    branches = []
    ignored = _IgnoredFields("BRANCH DATA")
    order = 0.0

    for line_no, line in lines:
        if not line or _is_terminator(line):
            continue

        try:
            fields = _split_fields(line)
            from_num = _required_int(fields, 0, "I")
            to_num = _required_int(fields, 1, "J")
            r_pu = _required_float(fields, 3, "R")
            x_pu = _required_float(fields, 4, "X")
        except _RecordError as exc:
            builder.skip(line_no, "BRANCH DATA", str(exc), line)
            continue

        b_pu = _optional_number(fields, 5, 0.0)

        is_v34 = revision == 34 or len(fields) > 24
        if not is_v34 and len(fields) > 6 and fields[6] != "":
            try:
                float(fields[6])
            except ValueError:
                is_v34 = True

        rate_base, status_index = (7, 23) if is_v34 else (6, 13)
        rates: list[float | None] = []
        for offset in range(3):
            rate = _optional_float(fields, rate_base + offset, None)
            rates.append(rate if rate is not None and rate > 0 else None)

        order += 1.0
        with builder.skip_invalid(line_no, "BRANCH DATA", line):
            branches.append(
                Branch(
                    ids.take(f"BR{int(order)}"),
                    from_bus_id=ids.bus_ref(from_num),
                    to_bus_id=ids.bus_ref(to_num),
                    r_pu=r_pu,
                    x_pu=x_pu,
                    b_pu=b_pu,
                    rate_a=rates[0],
                    rate_b=rates[1],
                    rate_c=rates[2],
                    status=_optional_int(fields, status_index, 1),
                    circuit_id=fields[2] if len(fields) > 2 and fields[2] != "" else "1",
                    order=order,
                )
            )
            builder.record_read()
            # GI, BI, GJ, BJ come just before the status.
            if _any_nonzero(fields, *range(status_index - 4, status_index)):
                ignored.note(
                    line_no,
                    "have a shunt at a line end (GI, BI, GJ, BJ). It is not read and is absent "
                    "from the model",
                )

    ignored.warn(builder)
    return branches


def _optional_nonzero(fields: list[str], index: int) -> float | None:
    """Read a field where absent, unreadable and 0 all mean "not given"."""
    if len(fields) > index:
        with contextlib.suppress(ValueError):
            return float(fields[index]) or None
    return None


def _optional_positive(fields: list[str], index: int) -> float | None:
    """Like :func:`_optional_nonzero`, with negative values "not given" too."""
    value = _optional_nonzero(fields, index)
    return value if value is not None and value > 0 else None


def _float_or(fields: list[str], index: int, default: float) -> float:
    """Read a field that may be absent. Present but unreadable raises ValueError."""
    return float(fields[index]) if len(fields) > index else default


class _RecordLines:
    """Cursor over the lines of a block whose records span several lines."""

    def __init__(self, lines: list[tuple[int, str]]) -> None:
        self._lines = lines
        self.position = 0

    @property
    def remaining(self) -> int:
        """Number of lines from the current one to the end of the block."""
        return len(self._lines) - self.position

    @property
    def current(self) -> tuple[int, str]:
        """Line number and stripped text of the current line."""
        line_no, text = self._lines[self.position]
        return line_no, text.strip()

    def next_fields(self) -> list[str]:
        """Move to the next line, past one "@" comment, and split it.

        Raises:
            _RecordError: If the block ends first.
        """
        self.position += 1
        if self.remaining > 0 and self.current[1].startswith("@"):
            self.position += 1
        if self.remaining <= 0:
            raise _RecordError("the block ends in the middle of the record")
        return _split_fields(self.current[1])


#: What to report when a transformer uses an option that is read past.
_TRANSFORMER_NOTES = {
    "CW": "have CW other than 1. CW is not applied: tap_ratio is WINDV1/WINDV2 as written, "
    "so it may not be in p.u. of the bus base voltages",
    "CZ": "have CZ other than 1. CZ is not applied: r_pu and x_pu are the values as written, "
    "so they may not be in p.u. on the system MVA base",
    "CM": "have CM other than 1. CM is not applied: mag_g and mag_b are the values as written, "
    "so they may not be in p.u. on the system MVA base",
    "K": "have three windings. Only windings 1 and 2 were read, as a two-winding "
    "transformer; the third winding is absent from the model",
}


def _unapplied_options(header: list[str]) -> list[str]:
    """Return the :data:`_TRANSFORMER_NOTES` keys that apply to one transformer.

    Args:
        header: Fields of the first line of the record.
    """
    options = [
        name
        for name, index in (("CW", 4), ("CZ", 5), ("CM", 6))
        if _optional_int(header, index, 1) != 1
    ]
    # With no magnetizing admittance there is nothing for CM to change.
    if "CM" in options and not any(_optional_nonzero(header, i) for i in (7, 8)):
        options.remove("CM")
    if _optional_int(header, 2, 0) != 0:
        options.append("K")
    return options


def _parse_transformer_data(
    lines: list[tuple[int, str]],
    builder: ParseReportBuilder,
    ids: IdPool,
    start_order: float = 1.0,
) -> list[Branch]:
    """Parse TRANSFORMER DATA section (v34 format).

    In v34, transformer data spans multiple lines per transformer:
    - Line 1: I, J, K, CKT, CW, CZ, CM, MAG1, MAG2, NMETR, NAME, STAT, ...
    - Line 2: R1-2, X1-2, SBASE1-2, ... (impedance data)
    - Line 3: WINDV1, NOMV1, ANG1, RATE1-1, ... (winding 1 data)
    - Line 4: WINDV2, NOMV2, ... (winding 2 data for 2-winding)
    - (Optional Line 5: WINDV3, ... for 3-winding transformers)

    A transformer that runs off the end of the block, or whose records cannot be
    read, is recorded in the report rather than dropped silently. Options that
    are not applied (CW, CZ, CM, a third winding) are noted there too, once per
    option for the whole block.

    Args:
        lines: Numbered lines of the block.
        builder: Report being filled for this parse run.
        ids: Id pool of this parse run. Transformers get ``BR{n}`` like
            branches.
        start_order: Order value for the first transformer; transformers
            continue the branch order sequence.

    Returns:
        The transformers that could be read, as branches.
    """
    cursor = _RecordLines(lines)
    branches: list[Branch] = []
    order = start_order
    unapplied: dict[str, list[int]] = {name: [] for name in _TRANSFORMER_NOTES}

    while cursor.remaining > 0:
        line_no, text = cursor.current
        if text and not text.startswith("@"):
            try:
                values = _read_transformer(cursor, ids)
                # A record the model rejects still uses up its position.
                id_, position, order = ids.take(f"BR{int(order)}"), order, order + 1.0
                branches.append(Branch(id_, order=position, **values))
            except (_RecordError, ValueError) as exc:
                builder.skip(line_no, "TRANSFORMER DATA", str(exc), text)
            else:
                builder.record_read()
                for name in _unapplied_options(_split_fields(text)):
                    unapplied[name].append(line_no)
        cursor.position += 1

    for name, line_nos in unapplied.items():
        if line_nos:
            builder.warn(
                f"TRANSFORMER DATA: {len(line_nos)} transformer(s), first at line "
                f"{line_nos[0]}, {_TRANSFORMER_NOTES[name]}"
            )

    return branches


def _read_transformer(cursor: _RecordLines, ids: IdPool) -> dict[str, Any]:
    """Read one transformer, leaving the cursor on the last line of its record.

    Args:
        cursor: Positioned on the first line of the record.
        ids: Id pool of this parse run.

    Returns:
        The :class:`Branch` fields of the transformer, except ``id`` and ``order``.

    Raises:
        _RecordError: If a required field is missing or the block ends first.
        ValueError: If a field is present but unreadable.
    """
    # Line 1: I, J, K, CKT, CW, CZ, CM, MAG1, MAG2, NMETR, NAME, STAT, ...
    header = _split_fields(cursor.current[1])
    from_num = _required_int(header, 0, "I")
    to_num = _required_int(header, 1, "J")
    is_three_winding = _required_int(header, 2, "K") != 0
    status = 1
    if len(header) > 11:
        with contextlib.suppress(ValueError):
            status = int(header[11])

    line_count = 5 if is_three_winding else 4
    if cursor.remaining < line_count:
        cursor.position += cursor.remaining  # nothing after this can be a whole record
        raise _RecordError(f"record needs {line_count} lines but the block ends first")

    # Line 2: R1-2, X1-2, SBASE1-2, ...
    impedance = cursor.next_fields()
    r_pu = _float_or(impedance, 0, 0.0)
    x_pu = _float_or(impedance, 1, 0.0)

    # Line 3: WINDV1, NOMV1, ANG1, RATE1-1, ...
    winding1 = cursor.next_fields()
    windv1 = _float_or(winding1, 0, 1.0)
    shift_angle = _float_or(winding1, 2, 0.0) * math.pi / 180.0
    rate_a = _float_or(winding1, 3, 0.0)

    # Line 4: WINDV2, NOMV2, ...
    winding2 = cursor.next_fields()
    windv2 = _float_or(winding2, 0, 1.0)

    # Line 5: WINDV3, ... Not modelled; the caller notes it in the report.
    if is_three_winding:
        cursor.next_fields()

    # Wye-wye and delta-delta cannot be told apart from the angle alone.
    winding_connection = None
    if abs(shift_angle) > 0.1:  # ~5.7 degrees
        winding_connection = "delta-wye" if shift_angle > 0 else "wye-delta"

    return {
        "from_bus_id": ids.bus_ref(from_num),
        "to_bus_id": ids.bus_ref(to_num),
        "r_pu": r_pu,
        "x_pu": x_pu,
        "b_pu": 0.0,  # Transformers have no line charging
        "tap_ratio": windv1 / windv2 if windv2 != 0 else windv1,
        "shift_angle": shift_angle,
        "rate_a": rate_a if rate_a > 0 else None,
        "status": status,
        "circuit_id": header[3] if len(header) > 3 and header[3] != "" else "1",
        "winding_connection": winding_connection,
        "nomv_from": _optional_positive(winding1, 1),
        "nomv_to": _optional_positive(winding2, 1),
        "sbase_mva": _optional_positive(impedance, 2),
        "mag_g": _optional_nonzero(header, 7),
        "mag_b": _optional_nonzero(header, 8),
        "is_xfmr": True,
    }
