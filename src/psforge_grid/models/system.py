"""System data model for power system analysis.

This module defines the System class as the central container for all power system components.

Factory Methods (import):
    - from_raw(), from_matpower(), from_dss(), from_json(): Create from specific formats
    - from_file(): Create from any supported format (auto-detect)

Export Methods (write):
    - to_raw(), to_matpower(), to_dss(), to_json(): Write to specific formats
    - to_file(): Write to any supported format (auto-detect)
"""

from __future__ import annotations

import inspect
import math
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar, overload

from psforge_grid.models import _system_checks, _system_text
from psforge_grid.models.branch import Branch
from psforge_grid.models.bus import Bus
from psforge_grid.models.diagram import DiagramData
from psforge_grid.models.errors import UpdateError
from psforge_grid.models.generator import Generator
from psforge_grid.models.generator_cost import GeneratorCost
from psforge_grid.models.load import Load
from psforge_grid.models.shunt import Shunt

if TYPE_CHECKING:
    # Imported lazily: psforge_grid.io imports the models, so a runtime import
    # here would close the cycle.
    from psforge_grid.io.parse_report import ParseReport

    Element = Bus | Branch | Generator | Load | Shunt | GeneratorCost
    _Place = tuple[str, int]  # a field of the System, and the index in it
    _E = TypeVar("_E", Bus, Branch, Generator, Load, Shunt, GeneratorCost)


def _reference_fields(element: Element) -> tuple[str, ...]:
    """Return the names of the fields that hold the id of another element."""
    if isinstance(element, Bus):
        return ()
    if isinstance(element, Branch):
        return ("from_bus_id", "to_bus_id")
    if isinstance(element, Generator):
        return ("bus_id", "unit_transformer_id")
    return ("generator_id",) if isinstance(element, GeneratorCost) else ("bus_id",)


def _references(element: Element) -> list[str]:
    """Return the ids of the elements this one refers to."""
    ids = (getattr(element, name) for name in _reference_fields(element))
    return [id_ for id_ in ids if id_ is not None]


#: What to call an element of each field in a message.
_KINDS = {
    "buses": "Bus",
    "branches": "Branch",
    "generators": "Generator",
    "loads": "Load",
    "shunts": "Shunt",
    "generator_costs": "GeneratorCost",
}


def _not_one(id_: str, found: Sequence[_Place]) -> str:
    """Say why an id that names no element, or several, cannot be used."""
    if not found:
        return f"No element with id {id_!r} in this system"
    kinds = " and ".join(_KINDS[name] for name, _ in found)
    return (
        f"Id {id_!r} is used by {kinds}, so it is not clear which one to "
        "change. Correct the data this system was made from"
    )


def _changed(
    old: Element, changes: Mapping[str, Any], known_ids: Mapping[str, set[str]], errors: list[str]
) -> Element:
    """Return a checked copy of ``old`` with the new values, for System.update_many().

    Args:
        old: Element to start from.
        changes: New values by field name.
        known_ids: For each reference field, the ids it may name.
        errors: Every mistake found is appended here. If there is one, the
            returned element must not be used.
    """
    kind = type(old).__name__
    names = [f.name for f in fields(old) if f.name != "id"]
    if "id" in changes:
        errors.append(
            f"{kind} {old.id}: update() cannot change an id, because other "
            "elements refer to it. Use change_id()"
        )
    unknown = [name for name in changes if name != "id" and name not in names]
    if unknown:
        errors.append(
            f"{kind} {old.id}: no such field: {', '.join(unknown)}. "
            f"Fields of {kind}: {', '.join(names)}"
        )
    errors += [
        f"{kind} {old.id}: {name} {changes[name]!r} not in system"
        for name, ids in known_ids.items()
        if name in changes
        and changes[name] not in ids
        and not (name == "unit_transformer_id" and changes[name] is None)
    ]
    try:
        return replace(old, **{name: changes[name] for name in names if name in changes})
    except (TypeError, ValueError) as exc:
        errors.append(f"{kind} {old.id}: {exc}")
        return old


def _sorted(elements: Iterable[Any]) -> tuple[Any, ...]:
    """Sort elements by ``order``; those without one stay last, as they were."""
    return tuple(sorted(elements, key=lambda e: math.inf if e.order is None else e.order))


#: The fields of System that hold elements, in the order of System.elements().
_ELEMENT_FIELDS = ("buses", "branches", "generators", "loads", "shunts", "generator_costs")


@dataclass(repr=False)
class System:
    """Power system container class.

    Central data structure containing all power system components including
    buses, branches, generators, loads, and shunts. Serves as the hub of the
    Hub & Spoke architecture for psforge ecosystem.

    Attributes:
        buses: Bus objects representing network nodes
        branches: Branch objects representing transmission lines/transformers
        generators: Generator objects representing generation units
        loads: Load objects representing electrical consumption
        shunts: Shunt objects representing capacitors/reactors
        generator_costs: GeneratorCost objects for OPF/UC formulations
        base_mva: System base MVA for per-unit conversion (default: 100.0)
        frequency_hz: System frequency [Hz] (default: None).
            50 Hz for Japan/Europe, 60 Hz for North America.
            None means the source format did not provide this information.
        name: System name (optional, default: empty string)
        id: Case identifier (default: None). Same character set as element
            ids (``[A-Za-z0-9_]+``); a natural primary key when systems are
            stored in a database. Never auto-generated — case identity is
            the user's decision.
        order: Sort order within a collection of cases (default: None).
        tags: Attribute/grouping tags. Hierarchies use the ``"key:value"``
            convention, e.g. ``["area:west", "study:2030peak"]``.
        case_time: Point in time this network data represents (default: None).
            ISO-8601 with partial precision allowed: ``"2026"``, ``"2026-08"``,
            ``"2026-08-20"``, ``"2026-08-20T15:00"``, or with the UTC offset
            ``"2026-08-20T15:00+09:00"`` (``+00:00`` for UTC). A string rather
            than a datetime because "the August 2026 snapshot" has no meaningful
            day or hour. Without an offset the value is local time of the
            system. That is enough while all cases are in one time zone. Write
            the offset when cases from several time zones are compared, or for
            the hour that is repeated when daylight saving time ends.
            To sort cases that all have a time of day, compare
            ``datetime.fromisoformat(case_time)``, not the strings:
            ``"2026-08-20T15:00+09:00"`` is earlier than
            ``"2026-08-20T10:00+00:00"``. Give all of them an offset or none:
            Python raises ``TypeError`` when it orders one with and one without.
        description: Free-text description providing context about the system.
            For LLM-friendly output.
        diagram_schematic: Schematic single-line diagram layout data.
            Coordinates use the psforge schematic system (right/up positive,
            integer pixels, short edge normalized to 1920 by default).
            None if the source format does not provide layout data.
        diagram_geographic: Geographic coordinate data for GIS visualization.
            Coordinates use latitude/longitude in degrees (CRS required).
            None if the source format does not provide geographic data.

    Note:
        - The element fields (``buses`` ... ``generator_costs``) are stored as
          tuples and cannot be assigned to afterwards. Change them with
          ``add_*()``, :meth:`update`, :meth:`change_id` and :meth:`remove`,
          which check the ids and references. Lists are accepted here, and are
          not checked against each other: see :meth:`validate`
        - The elements of each type are always sorted by ``order``; there is no
          second order to keep track of. Lists shown, rows written to a file and
          the bus rows of a calculation all follow it. Elements with the same
          ``order``, or with none, keep the order they were given in, and those
          with none come last. To move an element, change its ``order``:
          ``system.update("B9", order=2.5)``
        - ``dataclasses.replace(system, loads=[...])`` makes a changed copy. The
          copy shares the diagrams, and starts without the recorded
          :meth:`assumptions`
        - All per-unit values in components are based on base_mva
        - This class serves as the primary interface between I/O parsers and analysis algorithms
        - Every element carries a unified ``id`` (unique string across the
          whole system); use helper methods to query components by id

    Example:
        >>> from psforge_grid.models import System, Bus, Branch, Generator, Load
        >>> system = System(
        ...     buses=[Bus("B1", bus_type=3), Bus("B2", bus_type=1)],
        ...     branches=[Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1)],
        ...     generators=[Generator("G1", bus_id="B1", p_gen=1.0)],
        ...     loads=[Load("LD1", bus_id="B2", p_load=0.8, q_load=0.2)],
        ...     case_time="2026-08",
        ... )
    """

    buses: Sequence[Bus] = ()
    branches: Sequence[Branch] = ()
    generators: Sequence[Generator] = ()
    loads: Sequence[Load] = ()
    shunts: Sequence[Shunt] = ()
    generator_costs: Sequence[GeneratorCost] = ()
    base_mva: float = 100.0
    frequency_hz: float | None = None
    name: str = ""
    id: str | None = None
    order: float | None = None
    tags: list[str] = field(default_factory=list)
    case_time: str | None = None
    description: str | None = None
    diagram_schematic: DiagramData | None = None
    diagram_geographic: DiagramData | None = None
    #: What the parser could not read, when this System came from a file.
    #: ``None`` for a System built in memory. See
    #: :class:`~psforge_grid.io.parse_report.ParseReport`.
    parse_report: ParseReport | None = None

    def __setattr__(self, name: str, value: Any) -> None:
        """Store elements as sorted tuples, and refuse to exchange them afterwards.

        Appending to ``system.loads`` or assigning a new list to it would skip
        the checks on ids and references.
        """
        if name in _ELEMENT_FIELDS:
            if name in self.__dict__:
                raise AttributeError(
                    f"System.{name} cannot be assigned to. Use the add_*(), update(), change_id() "
                    f"and remove() methods, or make a new system with "
                    f"dataclasses.replace(system, {name}=[...])."
                )
            value = _sorted(value)
        super().__setattr__(name, value)

    def _set_elements(self, name: str, elements: Iterable[Any]) -> None:
        """Exchange the elements of one type. The caller has checked them."""
        self.__dict__[name] = _sorted(elements)

    def __repr__(self) -> str:
        """Return a one-line summary instead of dumping every component.

        The dataclass-generated repr recursively expands every bus, branch,
        generator, load and shunt, which reaches several megabytes on a system
        the size of IEEE 300. That is unusable in a REPL and expensive for an
        LLM reading the output, so this returns counts only. Use
        ``to_description()`` or ``to_llm_context()`` for detailed output.

        Example:
            >>> from psforge_grid.models import System, Bus
            >>> System(buses=[Bus("B1", bus_type=3), Bus("B2", bus_type=1)], name="demo")
            <System 'demo' buses=2 branches=0 generators=0 loads=0 shunts=0 base_mva=100.0>
            >>> System()
            <System buses=0 branches=0 generators=0 loads=0 shunts=0 base_mva=100.0>
        """
        name = f" {self.name!r}" if self.name else ""
        return (
            f"<System{name} "
            f"buses={self.num_buses} "
            f"branches={self.num_branches} "
            f"generators={self.num_generators} "
            f"loads={self.num_loads} "
            f"shunts={self.num_shunts} "
            f"base_mva={self.base_mva}>"
        )

    # =========================================================================
    # Factory methods
    # =========================================================================

    @classmethod
    def from_raw(cls, filepath: str | Path, *, strict: bool = False) -> System:
        """Create a System from a PSS/E RAW file.

        Factory method for creating System instances from PSS/E RAW format
        files (v33/v34). This is the recommended way to load power system
        data from RAW files.

        Records that cannot be read are skipped and listed in
        :attr:`parse_report`; they are never filled in with defaults.

        Args:
            filepath: Path to the .raw file
            strict: Raise instead of skipping when any record cannot be read.

        Returns:
            System object containing all parsed power system data

        Raises:
            FileNotFoundError: If the specified file does not exist
            FileFormatError: If the file cannot be read as a RAW case at all
            UnsupportedVersionError: If the file declares an unsupported revision
            MalformedRecordError: If ``strict`` is set and a record is unreadable

        Example:
            >>> system = System.from_raw("ieee14.raw")  # doctest: +SKIP
            >>> print(f"Loaded {system.num_buses} buses")  # doctest: +SKIP

        See Also:
            - from_file(): Auto-detect format from extension
            - parse_raw(): Standalone function alternative
        """
        return _read(filepath, strict=strict, format_type="raw")

    @classmethod
    def from_matpower(cls, filepath: str | Path, *, strict: bool = False) -> System:
        """Create a System from a MATPOWER .m file.

        Factory method for creating System instances from MATPOWER format
        files (.m). Supports standard MATPOWER case files including
        pglib-opf benchmark cases.

        Args:
            filepath: Path to the .m file
            strict: Raise instead of skipping when any row cannot be read.

        Returns:
            System object containing all parsed power system data

        Raises:
            FileNotFoundError: If the specified file does not exist
            ValueError: If the file format is invalid or cannot be parsed

        Example:
            >>> system = System.from_matpower("case14.m")  # doctest: +SKIP
            >>> print(f"Loaded {system.num_buses} buses")  # doctest: +SKIP

        See Also:
            - from_raw(): Load PSS/E RAW format
            - from_file(): Auto-detect format from extension
            - parse_matpower(): Standalone function alternative
        """
        return _read(filepath, strict=strict, format_type="matpower")

    @classmethod
    def from_dss(cls, filepath: str | Path, *, strict: bool = False) -> System:
        """Create a System from an OpenDSS .dss file.

        Factory method for creating System instances from OpenDSS script
        format files (.dss). Uses opendssdirect.py to compile and extract data.

        Args:
            filepath: Path to the .dss file
            strict: Raise instead of skipping when any element cannot be read.

        Returns:
            System object containing all parsed power system data

        Raises:
            FileNotFoundError: If the specified file does not exist
            FileFormatError: If the file cannot be compiled by OpenDSS
            MalformedRecordError: If ``strict`` is set and an element is unreadable

        Example:
            >>> system = System.from_dss("network.dss")  # doctest: +SKIP
            >>> print(f"Loaded {system.num_buses} buses")  # doctest: +SKIP

        See Also:
            - from_file(): Auto-detect format from extension
            - parse_dss(): Standalone function alternative
        """
        return _read(filepath, strict=strict, format_type="dss")

    @classmethod
    def from_json(cls, filepath: str | Path, *, strict: bool = False) -> System:
        """Create a System from a psforge-grid JSON file.

        Factory method for loading System from psforge-grid native JSON
        format (.psfg.json). Validates the format metadata to prevent
        loading pglib-uc or other JSON files.

        Args:
            filepath: Path to the .psfg.json file
            strict: Raise instead of skipping when any element cannot be read.

        Returns:
            System object containing all parsed power system data

        Raises:
            FileNotFoundError: If the specified file does not exist
            ValueError: If the file is not a valid psforge-grid JSON file

        Example:
            >>> system = System.from_json("ieee14.psfg.json")  # doctest: +SKIP

        See Also:
            - from_file(): Auto-detect format from extension
            - parse_json(): Standalone function alternative
        """
        return _read(filepath, strict=strict, format_type="json")

    # =========================================================================
    # Export methods (write to file)
    # =========================================================================

    def to_raw(self, filepath: str | Path) -> None:
        """Export this System to a PSS/E RAW file.

        Args:
            filepath: Output file path (.raw)

        Example:
            >>> system.to_raw(tmp_path / "output.raw")

        See Also:
            - to_file(): Auto-detect format from extension
            - write_raw(): Standalone function alternative
        """
        from psforge_grid.io.factories import WriterFactory

        WriterFactory.create("raw").write(self, filepath)

    def to_matpower(self, filepath: str | Path) -> None:
        """Export this System to a MATPOWER .m file.

        Args:
            filepath: Output file path (.m)

        Example:
            >>> system.to_matpower(tmp_path / "output.m")

        See Also:
            - to_file(): Auto-detect format from extension
            - write_matpower(): Standalone function alternative
        """
        from psforge_grid.io.factories import WriterFactory

        WriterFactory.create("matpower").write(self, filepath)

    def to_dss(self, filepath: str | Path) -> None:
        """Export this System to an OpenDSS .dss file.

        Args:
            filepath: Output file path (.dss)

        Example:
            >>> system.to_dss(tmp_path / "output.dss")

        See Also:
            - to_file(): Auto-detect format from extension
            - write_dss(): Standalone function alternative
        """
        from psforge_grid.io.factories import WriterFactory

        WriterFactory.create("dss").write(self, filepath)

    def to_json(
        self,
        filepath: str | Path,
        *,
        omit_none: bool = True,
    ) -> None:
        """Export this System to a psforge-grid JSON file.

        Args:
            filepath: Output file path (recommended: .psfg.json)
            omit_none: If True, omit fields with None values (default: True)

        Example:
            >>> system.to_json(tmp_path / "output.psfg.json")

        See Also:
            - to_file(): Auto-detect format from extension
            - write_json(): Standalone function alternative
        """
        from psforge_grid.io.factories import WriterFactory

        WriterFactory.create("json", omit_none=omit_none).write(self, filepath)

    def to_file(self, filepath: str | Path) -> None:
        """Export this System to a file, auto-detecting format from extension.

        Args:
            filepath: Output file path (extension determines format)

        Raises:
            ValueError: If the file extension is not recognized

        Example:
            >>> system.to_file(tmp_path / "output.raw")   # PSS/E format
            >>> system.to_file(tmp_path / "output.m")     # MATPOWER format

        See Also:
            - to_raw(), to_matpower(), to_dss(): Explicit format
            - WriterFactory: Direct writer access
        """
        from psforge_grid.io.factories import WriterFactory

        writer = WriterFactory.from_path(filepath)
        writer.write(self, filepath)

    # =========================================================================
    # Factory methods (class methods - read from file)
    # =========================================================================

    @classmethod
    def from_file(cls, filepath: str | Path, *, strict: bool = False) -> System:
        """Create a System from a power system data file.

        Factory method that auto-detects the file format based on extension
        and uses the appropriate parser, including formats added by plugins.

        Args:
            filepath: Path to the data file (extension determines format)
            strict: Raise instead of skipping when any record cannot be read.

        Returns:
            System object containing all parsed power system data

        Raises:
            FileNotFoundError: If the specified file does not exist
            ValueError: If the file format is not recognized or invalid, or if
                ``strict`` is set for a plugin format that does not support it
            MalformedRecordError: If ``strict`` is set and a record is unreadable

        Example:
            >>> system = System.from_file("ieee14.raw")  # doctest: +SKIP
            >>> system = System.from_file("case9.m")    # doctest: +SKIP

        See Also:
            - from_raw(): Explicit PSS/E format loading
            - ParserFactory: Direct parser access
        """
        return _read(filepath, strict=strict)

    # =========================================================================
    # Modification methods (validated)
    # =========================================================================

    def _check_new_id(self, id_: str) -> None:
        """Reject an element id that is already used anywhere in this system.

        Ids are unique across the whole system, all element types combined,
        so a Bus and a Generator can never share an id either.
        """
        if id_ in self.used_ids():
            raise ValueError(
                f"Element id {id_!r} already exists in this system. "
                "Ids are unique across all element types; choose another id."
            )

    def _check_bus_exists(self, bus_id: str) -> None:
        """Reject a reference to a bus that is not in this system."""
        if not any(bus.id == bus_id for bus in self.buses):
            raise ValueError(
                f"Bus {bus_id!r} not found in system. Add the bus first with add_bus()."
            )

    def add_bus(self, bus: Bus) -> None:
        """Add a bus with validation.

        Validates that the bus id is not already used anywhere in the
        system before adding.

        Args:
            bus: Bus to add

        Raises:
            ValueError: If the id already exists in the system.

        Example:
            >>> system.add_bus(Bus("B15", bus_type=1, base_kv=33.0))
        """
        self._check_new_id(bus.id)
        self._set_elements("buses", (*self.buses, bus))

    def add_branch(self, branch: Branch) -> None:
        """Add a branch with validation.

        Validates that the branch id is unused and that both terminal buses
        exist in the system before adding.

        Args:
            branch: Branch to add

        Raises:
            ValueError: If the id already exists, or if from_bus_id or
                to_bus_id is not found in the system.

        Example:
            >>> system.add_branch(Branch("BR9", "B1", "B2", r_pu=0.01, x_pu=0.05))
        """
        self._check_new_id(branch.id)
        bus_ids = {b.id for b in self.buses}
        if branch.from_bus_id not in bus_ids:
            raise ValueError(
                f"from_bus_id {branch.from_bus_id!r} not found in system. "
                f"Available bus ids: {sorted(bus_ids)}"
            )
        if branch.to_bus_id not in bus_ids:
            raise ValueError(
                f"to_bus_id {branch.to_bus_id!r} not found in system. "
                f"Available bus ids: {sorted(bus_ids)}"
            )
        self._set_elements("branches", (*self.branches, branch))

    def add_generator(self, generator: Generator) -> None:
        """Add a generator with validation.

        Validates that the generator id is unused and that its bus exists
        in the system.

        Args:
            generator: Generator to add

        Raises:
            ValueError: If the id already exists, if bus_id is not
                found in the system, or if unit_transformer_id is not a
                branch at that bus.

        Example:
            >>> system.add_generator(Generator("G9", bus_id="B2", p_gen=0.5))
        """
        self._check_new_id(generator.id)
        self._check_bus_exists(generator.bus_id)
        error = _system_checks.unit_transformer_error(generator, {b.id: b for b in self.branches})
        if error:
            raise ValueError(error)
        self._set_elements("generators", (*self.generators, generator))

    def add_shunt(self, shunt: Shunt) -> None:
        """Add a shunt device with validation.

        Validates that the shunt id is unused and that its bus exists in
        the system.

        Args:
            shunt: Shunt to add

        Raises:
            ValueError: If the id already exists, or if bus_id is not
                found in the system.

        Example:
            >>> system.add_shunt(Shunt("SH9", bus_id="B2", b_pu=0.05))
        """
        self._check_new_id(shunt.id)
        self._check_bus_exists(shunt.bus_id)
        self._set_elements("shunts", (*self.shunts, shunt))

    def add_load(self, load: Load) -> None:
        """Add a load with validation.

        Validates that the load id is unused and that its bus exists in
        the system.

        Args:
            load: Load to add

        Raises:
            ValueError: If the id already exists, or if bus_id is not
                found in the system.

        Example:
            >>> system.add_load(Load("LD9", bus_id="B2", p_load=0.3, q_load=0.1))
        """
        self._check_new_id(load.id)
        self._check_bus_exists(load.bus_id)
        self._set_elements("loads", (*self.loads, load))

    def add_generator_cost(self, cost: GeneratorCost) -> None:
        """Add a generator cost with validation.

        Validates that the id is unused and that the generator exists in the
        system before adding.

        Args:
            cost: GeneratorCost to add

        Raises:
            ValueError: If the id already exists, or if generator_id is not
                found in the system.

        Example:
            >>> system.add_generator_cost(
            ...     GeneratorCost("GC9", generator_id="G1", model=2, coefficients=[20.0, 0.0])
            ... )
        """
        self._check_new_id(cost.id)
        if not any(gen.id == cost.generator_id for gen in self.generators):
            raise ValueError(
                f"Generator {cost.generator_id!r} not found in system. "
                "Add the generator first with add_generator()."
            )
        self._set_elements("generator_costs", (*self.generator_costs, cost))

    def remove(self, *element_ids: str) -> tuple[Element, ...]:
        """Remove elements by id, all of them or none.

        An element that others refer to can only be removed together with them:
        a bus with its branches, generators, loads and shunts, a generator with
        its costs, a step-up transformer with the generator whose
        ``unit_transformer_id`` names it. Positions and labels in the diagrams are removed too.

        To take an element out of service instead, use
        ``system.update(id, status=0)``.

        Args:
            *element_ids: Ids of the elements to remove.

        Returns:
            The removed elements, in the order of the ids.

        Raises:
            UpdateError: If an id is unknown or used twice, or if an element
                that stays refers to one that would go.

        Example:
            >>> from psforge_grid.models import System, Bus, Load
            >>> system = System(
            ...     buses=[Bus("B1", bus_type=3), Bus("B2", bus_type=1)],
            ...     loads=[Load("LD1", bus_id="B2", p_load=0.3)],
            ... )
            >>> system.remove("B2")
            Traceback (most recent call last):
            ...
            psforge_grid.models.errors.UpdateError: Load LD1 refers to 'B2'. Remove it too, or connect it elsewhere first
            >>> [element.id for element in system.remove("B2", "LD1")]
            ['B2', 'LD1']
        """
        places = self._places(element_ids)
        gone = set(places)
        errors = [_not_one(id_, found) for id_, found in places.items() if len(found) != 1]
        errors += [
            f"{type(element).__name__} {element.id} refers to {target!r}. "
            "Remove it too, or connect it elsewhere first"
            for element in self.elements()
            if element.id not in gone
            for target in dict.fromkeys(_references(element))
            if target in gone
        ]
        if errors:
            raise UpdateError(errors)

        removed = tuple(getattr(self, name)[i] for ((name, i),) in places.values())
        for name in {name for ((name, _),) in places.values()}:
            self._set_elements(name, (e for e in getattr(self, name) if e.id not in gone))
        for diagram in (self.diagram_schematic, self.diagram_geographic):
            if diagram is None:
                continue
            for keyed in (diagram.bus_positions, diagram.branch_routes):
                for id_ in gone & keyed.keys():
                    del keyed[id_]
            diagram.labels[:] = [label for label in diagram.labels if label.element_id not in gone]
        return removed

    def update(self, element_id: str, /, **changes: Any) -> Element:
        """Change fields of one element, found by its id.

        Elements cannot be assigned to directly: ``load.p_load = 0.5`` raises.
        This builds a new element from the old one and puts it in the same
        place (another one if ``order`` changes), so the element's own checks run
        on the new values. One method serves every element type because ids are
        unique across all of them.

        Nothing is changed if any check fails. An element fetched earlier keeps
        its old values; use the returned one.

        Args:
            element_id: Id of the element to change.
            **changes: New values by field name. ``id`` cannot be changed here,
                because other elements refer to it (see :meth:`change_id`).

        Returns:
            The new element.

        Raises:
            UpdateError: If no element or more than one has this id, if the
                element has no such field, if the element rejects a value, or if
                a bus or generator reference names something not in the system.

        Example:
            >>> from psforge_grid.models import System, Bus, Load
            >>> system = System(
            ...     buses=[Bus("B1", bus_type=3)], loads=[Load("LD1", bus_id="B1", p_load=0.3)]
            ... )
            >>> system.update("LD1", p_load=0.5, q_load=0.1).p_load
            0.5
            >>> system.get_element("LD1").q_load
            0.1
        """
        return self.update_many({element_id: changes})[element_id]

    def update_many(self, changes: Mapping[str, Mapping[str, Any]]) -> dict[str, Element]:
        """Change fields of several elements at once, all of them or none.

        Works like :meth:`update` for each id. Element types can be mixed. Every
        new element is built and checked before the first one is put in place,
        so a mistake in one leaves the whole system as it was.

        Each element gets its own new values. In some database libraries a
        method of this name applies one change to everything that matches a
        filter; to do that here, build the mapping with a comprehension, as in
        the last example.

        Args:
            changes: New values by field name, for each element id.

        Returns:
            The new elements by id.

        Raises:
            UpdateError: As for :meth:`update`. All changes are checked first:
                the message shows the first few mistakes, and ``errors`` lists
                every one. It is a ``ValueError``.

        Example:
            >>> from psforge_grid.models import System, Bus, Load, Generator
            >>> system = System(
            ...     buses=[Bus("B1", bus_type=3)],
            ...     generators=[Generator("G1", bus_id="B1", p_gen=0.3)],
            ...     loads=[Load("LD1", bus_id="B1", p_load=0.3)],
            ... )
            >>> new = system.update_many({"LD1": {"p_load": 0.5}, "G1": {"p_gen": 0.5}})
            >>> new["LD1"].p_load, system.generators[0].p_gen
            (0.5, 0.5)

            One change for every element that matches a condition:

            >>> large = [load for load in system.loads if load.p_load > 0.4]
            >>> new = system.update_many({load.id: {"status": 0} for load in large})
        """
        places = self._places(changes)
        bus_ids = {bus.id for bus in self.buses}
        known_ids = {
            "bus_id": bus_ids,
            "from_bus_id": bus_ids,
            "to_bus_id": bus_ids,
            "generator_id": {gen.id for gen in self.generators},
            "unit_transformer_id": {branch.id for branch in self.branches},
        }

        errors: list[str] = []
        new: dict[str, Element] = {}
        for id_, found in places.items():
            if len(found) != 1:
                errors.append(_not_one(id_, found))
            else:
                name, position = found[0]
                old = getattr(self, name)[position]
                new[id_] = _changed(old, changes[id_], known_ids, errors)
        if errors:
            raise UpdateError(errors)

        self._exchange({places[id_][0]: element for id_, element in new.items()})
        return new

    def add_tags(self, element_id: str, /, *tags: str) -> Element:
        """Add tags to one element, keeping the ones it has.

        ``update(id, tags=[...])`` replaces every tag, so a tag left out of the
        list is lost. A tag the element already has is not added twice.

        Args:
            element_id: Id of the element.
            *tags: Tags to add, by the ``"key:value"`` convention.

        Returns:
            The new element.

        Raises:
            UpdateError: If no element or more than one has this id, or if a
                tag is not a string.

        Example:
            >>> from psforge_grid.models import System, Bus
            >>> system = System(buses=[Bus("B1", bus_type=3, tags=["area:west"])])
            >>> system.add_tags("B1", "kv:66").tags
            ('area:west', 'kv:66')
        """
        old = self._only(element_id)
        wrong = [tag for tag in tags if not isinstance(tag, str)]
        if wrong:
            raise UpdateError(
                [f"{type(old).__name__} {old.id}: tag {tag!r} is not a string" for tag in wrong]
            )
        new = [tag for tag in dict.fromkeys(tags) if tag not in old.tags]
        return self.update(element_id, tags=(*old.tags, *new))

    def remove_tags(self, element_id: str, /, *tags: str) -> Element:
        """Remove tags from one element, keeping the others.

        Args:
            element_id: Id of the element.
            *tags: Tags to remove, exactly as they are written.

        Returns:
            The new element.

        Raises:
            UpdateError: If no element or more than one has this id, or if the
                element does not have one of the tags. Nothing is changed then,
                so a misspelt tag does not go unnoticed.

        Example:
            >>> from psforge_grid.models import System, Bus
            >>> system = System(buses=[Bus("B1", bus_type=3, tags=["area:west", "kv:66"])])
            >>> system.remove_tags("B1", "area:west").tags
            ('kv:66',)
        """
        old = self._only(element_id)
        missing = [tag for tag in tags if tag not in old.tags]
        if missing:
            raise UpdateError(
                [
                    f"{type(old).__name__} {old.id} has no tag {tag!r}. Its tags: {list(old.tags)}"
                    for tag in missing
                ]
            )
        return self.update(element_id, tags=[tag for tag in old.tags if tag not in tags])

    def change_id(self, old_id: str, new_id: str) -> Element:
        """Change the id of one element, and every reference to it.

        A bus is referred to by branches, generators, loads and shunts, a
        generator by its costs, a step-up transformer by its generator, and buses
        and branches by the diagrams. All of
        them are updated together, so nothing is left pointing at the old id.
        Other elements keep their ids; :meth:`assign_ids` renumbers all.

        References outside this system, such as those in a ``ScenarioSet`` or a
        saved result, are not changed.

        Args:
            old_id: Id of the element to change.
            new_id: Its new id.

        Returns:
            The element with its new id.

        Raises:
            UpdateError: If no element or more than one has ``old_id``, or if
                ``new_id`` is in use or not a valid id. Nothing is changed then.

        Example:
            >>> from psforge_grid.models import System, Bus, Load
            >>> system = System(
            ...     buses=[Bus("B1", bus_type=3)], loads=[Load("LD1", bus_id="B1", p_load=0.3)]
            ... )
            >>> system.change_id("B1", "Sapporo").id
            'Sapporo'
            >>> system.loads[0].bus_id
            'Sapporo'
        """
        old = self._only(old_id)
        if new_id == old_id:
            return old
        if new_id in self.used_ids():
            raise UpdateError([f"{type(old).__name__} {old_id}: id {new_id!r} is already in use"])
        try:
            new: Element = replace(old, id=new_id)
        except ValueError as exc:
            raise UpdateError([f"{type(old).__name__} {old_id}: {exc}"]) from exc
        self._exchange({self._places([old_id])[old_id][0]: new})
        self._change_references({old_id: new_id})
        return new

    def _only(self, element_id: str) -> Element:
        """Return the one element with this id, or raise UpdateError."""
        found = self._places([element_id])[element_id]
        if len(found) != 1:
            raise UpdateError([_not_one(element_id, found)])
        name, position = found[0]
        element: Element = getattr(self, name)[position]
        return element

    def _places(self, ids: Iterable[str]) -> dict[str, list[_Place]]:
        """Find where the elements with these ids are, in one pass over the system."""
        places: dict[str, list[_Place]] = {id_: [] for id_ in ids}
        for name in _ELEMENT_FIELDS:
            for position, element in enumerate(getattr(self, name)):
                if element.id in places:
                    places[element.id].append((name, position))
        return places

    def _exchange(self, new: Mapping[_Place, Element]) -> None:
        """Put new elements in these places. The caller has checked them."""
        for name in dict.fromkeys(name for name, _ in new):
            old = getattr(self, name)
            self._set_elements(name, (new.get((name, i), e) for i, e in enumerate(old)))

    def _change_references(self, new_ids: Mapping[str, str]) -> None:
        """Point every reference to an old id at the new one."""

        def new(id_: str) -> str:
            return new_ids.get(id_, id_)  # None, an optional reference, stays None

        for name in _ELEMENT_FIELDS[1:]:
            self._set_elements(
                name,
                (
                    replace(e, **{f: new(getattr(e, f)) for f in _reference_fields(e)})
                    for e in getattr(self, name)
                ),
            )
        for diagram in (self.diagram_schematic, self.diagram_geographic):
            if diagram is None:
                continue
            diagram.bus_positions = {new(k): v for k, v in diagram.bus_positions.items()}
            diagram.branch_routes = {new(k): v for k, v in diagram.branch_routes.items()}
            for label in diagram.labels:
                label.element_id = new(label.element_id)

    # =========================================================================
    # Validation
    # =========================================================================

    def validate(self) -> list[str]:
        """Check for clear mistakes in the system data.

        Checks structural integrity of the system data:
        - Element id syntax ([A-Za-z0-9_]+; catches elements made around
          __post_init__, e.g. by unpickling)
        - Duplicate ids across ALL element types (system-wide uniqueness)
        - Branch bus references (from_bus_id, to_bus_id)
        - Generator, load, and shunt bus references
        - GeneratorCost generator references (generator_id)
        - case_time format (ISO-8601, partial precision allowed, UTC offset
          optional) and that the date exists

        These are mistakes in any system, whatever it is used for. What only
        one kind of analysis needs is checked by the package that runs it: a
        power flow needs a slack bus, for example, and a short-circuit study
        does not.

        Reading a file runs this once and issues a ``ValidationWarning`` for
        what it finds, without refusing the file. Duplicate ids are the
        exception: a file that has them is refused with a ``DuplicateIdError``,
        because its references are ambiguous. Call this again after changing
        the system. The analysis packages call it before they calculate and
        treat the findings as errors.

        Returns:
            List of validation error messages. Empty list means valid.

        Example:
            >>> errors = system.validate()
            >>> if errors:
            ...     for e in errors:
            ...         print(f"ERROR: {e}")
            ... else:
            ...     print("System is valid")
            System is valid

            >>> from psforge_grid.models import Bus, System
            >>> twice = System(buses=[Bus("B1", bus_type=3), Bus("B1", bus_type=1)])
            >>> twice.validate()
            ["Duplicate id 'B1': used by Bus and Bus"]
        """
        return _system_checks.structural_errors(self)

    def validate_detailed(self, strict: bool = False) -> list[dict[str, str]]:
        """Run detailed validation checks on the system.

        Performs comprehensive validation including everything validate()
        checks (as errors), slack bus existence (a warning), voltage magnitude ranges, PV
        bus generator presence, and branch impedance sign checks. In strict
        mode, additional checks such as isolated bus detection are enabled,
        and some warnings are elevated to errors.

        This method extends validate() with power-system-specific heuristic
        checks useful for data quality assurance and pre-analysis screening.

        Args:
            strict: If True, enable strict validation mode. This elevates
                certain warnings to errors and enables additional checks
                (e.g., isolated bus detection).

        Returns:
            List of issue dictionaries, each containing:
                - "level": "error" or "warning"
                - "message": Human-readable description of the issue

            An empty list means no issues were detected.

        Example:
            >>> issues = system.validate_detailed()
            >>> errors = [i for i in issues if i["level"] == "error"]
            >>> warnings = [i for i in issues if i["level"] == "warning"]
            >>> if not errors:
            ...     print("System is ready for analysis")
            System is ready for analysis
        """
        return _system_checks.detailed_issues(self, strict)

    def check_data_completeness(self) -> list[dict[str, str]]:
        """Report inputs that downstream analyses need but this system lacks.

        RAW and MATPOWER files routinely arrive without branch ratings or
        machine reactances. Nothing rejects such a system: a thermal screening
        simply has no limit to compare against, and a fault study silently
        treats a generator with no reactance as absent, which understates fault
        current instead of failing. This surfaces the gap so the omission is a
        decision rather than an accident.

        Returns:
            List of dicts with 'level' and 'message', matching
            validate_detailed(). Always 'warning': missing data is not an
            error, since a power flow needs none of it.

        Example:
            >>> from psforge_grid.models import System, Branch
            >>> system = System(branches=[Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1)])
            >>> for issue in system.check_data_completeness():
            ...     print(issue["message"])
            Branch ratings: rate_a missing on 1/1 branches. Thermal loading cannot be assessed; loading status will be NOT_CLASSIFIED. Use assign_default_ratings() to apply documented defaults.

        See Also:
            - assign_default_ratings(): opt-in defaults for missing ratings
            - assign_default_reactances(): opt-in defaults for missing reactances
        """
        return _system_checks.completeness_issues(self)

    # =========================================================================
    # Opt-in defaults for missing data
    # =========================================================================

    def assign_default_ratings(
        self,
        rule: dict[float, float] | None = None,
        overwrite: bool = False,
    ) -> int:
        """Assign branch thermal ratings by voltage class. Opt-in.

        This invents data. It is deliberately not automatic: the package's
        stated position is that unspecified limits yield NOT_CLASSIFIED rather
        than an arbitrary default (see VoltageStatus/LoadingStatus). Calling
        this is you choosing an assumption, and the choice is recorded so
        to_llm_context() can declare it alongside the results.

        Ratings are set from the higher-voltage terminal of each branch. Note
        this is a crude rule: a real rating depends on conductor, ambient
        conditions and the circuit's actual duty, none of which are in a RAW
        file. Prefer real ratings whenever you have them.

        Args:
            rule: Mapping of minimum base_kv to rating [MVA], applied as
                'highest floor at or below the branch voltage wins'. Defaults
                to a transmission-scale table (500kV:2000, 300kV:1200,
                200kV:800, 100kV:400, 50kV:150, 0kV:50).
            overwrite: If True, replace ratings that are already set. Defaults
                to False, so real data is never clobbered.

        Returns:
            Number of branches whose rate_a was assigned.

        Raises:
            ValueError: If a branch terminal has a non-positive base_kv, which
                cannot be classified at all.

        Note:
            Bus.base_kv defaults to 1.0, so a bus left at exactly 1.0 may be an
            unset voltage rather than a real 1 kV bus. Those branches are still
            rated, but the count is called out in the recorded assumption, since
            their voltage class is unverified. Genuine low voltages are fine:
            IEEE 300 has real 0.6 kV buses.

        Example:
            >>> from psforge_grid.models import System, Bus, Branch
            >>> system = System(
            ...     buses=[
            ...         Bus("B1", bus_type=3, base_kv=345.0),
            ...         Bus("B2", bus_type=1, base_kv=345.0),
            ...     ],
            ...     branches=[Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1)],
            ... )
            >>> system.assign_default_ratings()
            1
            >>> system.branches[0].rate_a
            1200.0
        """
        table = (
            rule
            if rule is not None
            else {
                500.0: 2000.0,
                300.0: 1200.0,
                200.0: 800.0,
                100.0: 400.0,
                50.0: 150.0,
                0.0: 50.0,
            }
        )
        floors = sorted(table.keys(), reverse=True)
        kv = {bus.id: bus.base_kv for bus in self.buses}

        targets = [b for b in self.branches if overwrite or b.rate_a is None]
        invalid = {
            bus_id
            for b in targets
            for bus_id in (b.from_bus_id, b.to_bus_id)
            if kv.get(bus_id, 1.0) <= 0.0
        }
        if invalid:
            raise ValueError(
                f"Cannot assign ratings: {len(invalid)} bus(es) have a non-positive base_kv, "
                f"which has no voltage class: {sorted(invalid)[:10]}. Set Bus.base_kv on these "
                f"buses first."
            )

        unverified = 0
        rated: dict[int, Branch] = {}  # keyed by identity: ids may be duplicated
        for branch in targets:
            v = max(kv[branch.from_bus_id], kv[branch.to_bus_id])
            # 1.0 is the field's default, so it may mean 'nobody set this'.
            # Rate it anyway, but say so rather than let it pass as known.
            if kv[branch.from_bus_id] == 1.0 or kv[branch.to_bus_id] == 1.0:
                unverified += 1
            rate = next(table[f] for f in floors if v >= f)
            rated[id(branch)] = replace(branch, rate_a=rate, rate_b=rate * 1.1, rate_c=rate * 1.2)
        self._set_elements("branches", (rated.get(id(b), b) for b in self.branches))
        assigned = len(rated)

        if assigned:
            note = (
                f"Branch ratings: {assigned} branch(es) rated by voltage class, "
                f"not from real equipment data. Thermal results depend on this assumption."
            )
            if unverified:
                note += (
                    f" {unverified} of them touch a bus left at the 1.0 kV default, so their "
                    f"voltage class is unverified."
                )
            self._record_assumption(note)
        return assigned

    def assign_default_reactances(self, xdpp_pu: float = 0.2, overwrite: bool = False) -> int:
        """Assign a sub-transient reactance to machines that lack one. Opt-in.

        Like assign_default_ratings(), this invents data and is not automatic.
        It exists because the alternative is worse: a fault study silently drops
        a machine with no reactance, so the network loses a source and the
        computed fault level comes out too LOW. An understated fault level is
        the dangerous direction — it is the one that reads as safe.

        A generator with a ``short_circuit_current`` stands for a network and
        is left as it is.

        Args:
            xdpp_pu: Sub-transient reactance [pu on the machine's own mbase].
                Defaults to 0.2, a conventional round figure for synchronous
                machines. Real values vary widely with machine design.
            overwrite: If True, replace reactances that are already set.
                Defaults to False, so real data is never clobbered.

        Returns:
            Number of generators whose xdpp_pu was assigned.

        Example:
            >>> from psforge_grid.models import System, Generator
            >>> system = System(generators=[Generator("G1", bus_id="B1", p_gen=1.0)])
            >>> system.assign_default_reactances()
            1
            >>> system.generators[0].xdpp_pu
            0.2
        """
        if xdpp_pu <= 0:
            raise ValueError(
                f"xdpp_pu must be positive, got {xdpp_pu}. A zero or negative "
                "reactance makes the machine an infinite source."
            )

        targets = [
            not gen.is_external_network and (overwrite or gen.xdpp_pu is None)
            for gen in self.generators
        ]
        assigned = sum(targets)
        self._set_elements(
            "generators",
            (
                replace(gen, xdpp_pu=xdpp_pu) if target else gen
                for gen, target in zip(self.generators, targets, strict=True)
            ),
        )

        if assigned:
            self._record_assumption(
                f"Machine reactances: {assigned} generator(s) assigned Xd''={xdpp_pu} pu, "
                f"not from real machine data. Fault levels depend on this assumption."
            )
        return assigned

    def _record_assumption(self, note: str) -> None:
        """Remember an invented-data decision for to_llm_context()/to_description().

        Kept off the dataclass fields on purpose: the JSON writer serialises
        fields(), so a new field would change the on-disk schema and the
        round-trip. Assumptions describe an in-memory analysis session, not the
        network, so they are intentionally not persisted. Writing this system to
        a file bakes the invented values in and drops this note with it.
        """
        if not hasattr(self, "_assumptions"):
            self._assumptions: list[str] = []
        self._assumptions.append(note)

    @property
    def assumptions(self) -> list[str]:
        """Invented-data decisions applied to this system, newest last.

        Empty unless assign_default_ratings() or assign_default_reactances()
        was called. Not persisted by the writers.

        Example:
            >>> from psforge_grid.models import System, Generator
            >>> system = System(generators=[Generator("G1", bus_id="B1", p_gen=1.0)])
            >>> system.assumptions
            []
            >>> _ = system.assign_default_reactances()
            >>> len(system.assumptions)
            1
        """
        return list(getattr(self, "_assumptions", []))

    # =========================================================================
    # Count properties
    # =========================================================================

    @property
    def num_buses(self) -> int:
        """Number of buses in the system.

        Example:
            >>> from psforge_grid.models import System, Bus
            >>> system = System(buses=[Bus("B1", bus_type=3), Bus("B2", bus_type=1)])
            >>> system.num_buses
            2
        """
        return len(self.buses)

    @property
    def num_branches(self) -> int:
        """Number of branches (lines and transformers) in the system.

        Example:
            >>> from psforge_grid.models import System, Branch
            >>> system = System(branches=[Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1)])
            >>> system.num_branches
            1
        """
        return len(self.branches)

    @property
    def num_generators(self) -> int:
        """Number of generators in the system.

        Example:
            >>> from psforge_grid.models import System, Generator
            >>> system = System(generators=[Generator("G1", bus_id="B1", p_gen=1.0)])
            >>> system.num_generators
            1
        """
        return len(self.generators)

    @property
    def num_loads(self) -> int:
        """Number of loads in the system.

        Example:
            >>> from psforge_grid.models import System, Load
            >>> system = System(loads=[Load("LD1", bus_id="B2", p_load=0.8, q_load=0.2)])
            >>> system.num_loads
            1
        """
        return len(self.loads)

    @property
    def num_shunts(self) -> int:
        """Number of shunt devices (capacitors and reactors) in the system.

        Example:
            >>> from psforge_grid.models import System, Shunt
            >>> system = System(shunts=[Shunt("SH1", bus_id="B3", b_pu=0.19)])
            >>> system.num_shunts
            1
        """
        return len(self.shunts)

    @property
    def num_generator_costs(self) -> int:
        """Number of generator cost functions in the system.

        Example:
            >>> from psforge_grid.models import System, GeneratorCost
            >>> system = System(generator_costs=[GeneratorCost("GC1", generator_id="G1", model=2)])
            >>> system.num_generator_costs
            1
        """
        return len(self.generator_costs)

    # =========================================================================
    # Bus lookup methods
    # =========================================================================

    def get_bus(self, bus_id: str) -> Bus | None:
        """Get a bus by its id.

        Args:
            bus_id: ``Bus.id`` to search for

        Returns:
            Bus object if found, None otherwise

        Example:
            >>> from psforge_grid.models import System, Bus
            >>> system = System(buses=[Bus("B1", bus_type=3), Bus("B2", bus_type=1, base_kv=230.0)])
            >>> system.get_bus("B2").base_kv
            230.0
            >>> system.get_bus("B99") is None  # missing bus returns None
            True
        """
        for bus in self.buses:
            if bus.id == bus_id:
                return bus
        return None

    def get_bus_index(self, bus_id: str) -> int:
        """Get the index of a bus in the buses list.

        Args:
            bus_id: ``Bus.id`` to search for

        Returns:
            Index in buses list (0-based)

        Raises:
            ValueError: If the bus id is not found

        Example:
            >>> from psforge_grid.models import System, Bus
            >>> system = System(buses=[Bus("B1", bus_type=3), Bus("B2", bus_type=1)])
            >>> system.get_bus_index("B2")  # bus "B2" is at list index 1
            1
        """
        for i, bus in enumerate(self.buses):
            if bus.id == bus_id:
                return i
        raise ValueError(f"Bus {bus_id!r} not found in system")

    def get_bus_ids(self) -> list[str]:
        """Get all bus ids in the system.

        Returns:
            List of bus ids

        Example:
            >>> from psforge_grid.models import System, Bus
            >>> system = System(buses=[Bus("B1", bus_type=3), Bus("B4", bus_type=1)])
            >>> system.get_bus_ids()
            ['B1', 'B4']
        """
        return [bus.id for bus in self.buses]

    def elements(self) -> Iterator[Element]:
        """Iterate over every element of every type.

        Order: buses, branches, generators, loads, shunts, generator costs.

        Example:
            >>> [element.id for element in system.elements()]
            ['B1', 'B2', 'BR1', 'G1', 'LD1']
        """
        yield from self.buses
        yield from self.branches
        yield from self.generators
        yield from self.loads
        yield from self.shunts
        yield from self.generator_costs

    def used_ids(self) -> set[str]:
        """Get every element id used in this system, all element types combined.

        The unified identity contract makes ids unique across the whole
        system; this is the set the uniqueness checks and id generators
        test against.

        Returns:
            Set of all element ids (buses, branches, generators, loads,
            shunts, generator costs). The System's own ``id`` is a case
            identifier, not an element id, and is not included.

        Example:
            >>> from psforge_grid.models import System, Bus, Generator
            >>> system = System(
            ...     buses=[Bus("B1", bus_type=3)],
            ...     generators=[Generator("G1", bus_id="B1", p_gen=1.0)],
            ... )
            >>> sorted(system.used_ids())
            ['B1', 'G1']
        """
        return {element.id for element in self.elements()}

    def get_element(self, element_id: str) -> Element | None:
        """Get any element by its id, searching across all element types.

        Because ids are unique system-wide, an id alone identifies the
        element without knowing its type.

        Args:
            element_id: Element id to search for

        Returns:
            The matching element, or None if no element has this id.

        Example:
            >>> from psforge_grid.models import System, Bus, Generator
            >>> system = System(
            ...     buses=[Bus("B1", bus_type=3)],
            ...     generators=[Generator("G1", bus_id="B1", p_gen=1.0)],
            ... )
            >>> system.get_element("G1").p_gen
            1.0
            >>> system.get_element("X99") is None
            True
        """
        return next((e for e in self.elements() if e.id == element_id), None)

    @overload
    def find_by_tags(self, *tags: str, kind: None = None) -> list[Element]: ...

    @overload
    def find_by_tags(self, *tags: str, kind: type[_E]) -> list[_E]: ...

    def find_by_tags(self, *tags: str, kind: type[Any] | None = None) -> list[Any]:
        """Find the elements that have all of the given tags.

        A tag counts if the element itself has it, or a bus the element is
        connected to. So with ``"area:..."`` tags on the buses only, this finds
        the loads, generators, shunts and branches of an area as well. A
        generator cost has the tags of its generator and of that generator's bus.

        Args:
            *tags: Tags to look for, compared as whole strings:
                ``"area:kansai"`` does not find ``"area:kansai2"``.
            kind: Element class to return, such as ``Load``. All types if None.

        Returns:
            The elements found, in the order of :meth:`elements`. An empty list
            if there are none. Elements that are out of service are included.

        Raises:
            ValueError: If no tag is given.
            TypeError: If a tag is not a string, or ``kind`` is not an element
                class.

        Note:
            A branch is connected to two buses, and either one is enough. A tie
            line between two areas is therefore found for both of them, and
            adding up a branch quantity area by area counts it twice. Giving
            both area tags finds only the tie lines between those two areas.

        Example:
            >>> from psforge_grid.models import System, Branch, Bus, Load
            >>> system = System(
            ...     buses=[
            ...         Bus("B1", bus_type=3, tags=["area:kansai"]),
            ...         Bus("B2", bus_type=1, tags=["area:kyushu"]),
            ...         Bus("B3", bus_type=1, tags=["area:kyushu"]),
            ...     ],
            ...     branches=[
            ...         Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1),
            ...         Branch("BR2", "B2", "B3", r_pu=0.01, x_pu=0.1),
            ...     ],
            ...     loads=[Load("LD1", bus_id="B1", p_load=0.8)],
            ... )
            >>> [load.id for load in system.find_by_tags("area:kansai", kind=Load)]
            ['LD1']
            >>> [e.id for e in system.find_by_tags("area:kansai", "area:kyushu")]  # tie lines
            ['BR1']
        """
        if not tags:
            raise ValueError("find_by_tags() needs at least one tag")
        for tag in tags:
            if not isinstance(tag, str):
                raise TypeError(f"Tag {tag!r} is not a string")
        kinds = (Bus, Branch, Generator, Load, Shunt, GeneratorCost)
        if kind is not None and kind not in kinds:
            names = ", ".join(k.__name__ for k in kinds)
            raise TypeError(f"kind {kind!r} is not an element class. Use one of: {names}")

        wanted = set(tags)
        found: list[Element] = []
        # elements() yields buses first and generators before their costs, so
        # what an element refers to is already here when the element comes up.
        known: dict[str, set[str]] = {}
        for element in self.elements():
            # A generator is not in the areas that its step-up transformer reaches.
            at = [
                i
                for i in _references(element)
                if i != getattr(element, "unit_transformer_id", None)
            ]
            has = set(element.tags).union(*(known.get(id_, ()) for id_ in at))
            known.setdefault(element.id, has)
            if wanted <= has and (kind is None or isinstance(element, kind)):
                found.append(element)
        return found

    def assign_ids(self) -> dict[str, str]:
        """Regenerate every element id using the standard deterministic rules.

        Rewrites all element ids with the same rules the parsers use —
        ``B{number}`` for buses (list position when ``number`` is None) and
        type prefix + 1-based list position for everything else (``BR1``,
        ``G1``, ``LD1``, ``SH1``, ``GC1``) — and updates every reference
        (``from_bus_id``/``to_bus_id``/``bus_id``/``generator_id`` and
        diagram keys) consistently. Opt-in, like assign_default_ratings():
        renaming identifiers is a decision, not a side effect.

        Returns:
            Mapping from old id to new id for every renamed element
            (identity mappings are omitted).

        Example:
            >>> from psforge_grid.models import System, Bus
            >>> system = System(buses=[Bus("node_a", bus_type=3, number=1)])
            >>> system.assign_ids()
            {'node_a': 'B1'}
            >>> system.buses[0].id
            'B1'
        """
        from psforge_grid.models.identity import make_unique

        mapping: dict[str, str] = {}
        used: set[str] = set()

        def rename(old: str, candidate: str) -> str:
            new = make_unique(candidate, used)
            used.add(new)
            if new != old:
                mapping[old] = new
            return new

        prefixes = ("B", "BR", "G", "LD", "SH", "GC")
        for name, prefix in zip(_ELEMENT_FIELDS, prefixes, strict=True):
            renamed = []
            for i, element in enumerate(getattr(self, name), start=1):
                number = getattr(element, "number", None)  # buses only
                key = i if number is None else number
                renamed.append(replace(element, id=rename(element.id, f"{prefix}{key}")))
            self._set_elements(name, renamed)
        self._change_references(mapping)
        return mapping

    # =========================================================================
    # Component lookup by bus
    # =========================================================================

    def get_bus_generators(self, bus_id: str, in_service_only: bool = True) -> list[Generator]:
        """Get all generators connected to a specific bus.

        Args:
            bus_id: ``Bus.id`` to search for
            in_service_only: If True, return only in-service generators

        Returns:
            List of Generator objects connected to the bus

        Example:
            >>> from psforge_grid.models import System, Generator
            >>> system = System(generators=[
            ...     Generator("G1", bus_id="B1", p_gen=1.0),
            ...     Generator("G2", bus_id="B1", p_gen=0.5, status=0),  # out of service
            ... ])
            >>> len(system.get_bus_generators("B1"))
            1
            >>> len(system.get_bus_generators("B1", in_service_only=False))
            2
        """
        gens = [g for g in self.generators if g.bus_id == bus_id]
        if in_service_only:
            gens = [g for g in gens if g.is_in_service]
        return gens

    def get_bus_loads(self, bus_id: str, in_service_only: bool = True) -> list[Load]:
        """Get all loads connected to a specific bus.

        Args:
            bus_id: ``Bus.id`` to search for
            in_service_only: If True, return only in-service loads

        Returns:
            List of Load objects connected to the bus

        Example:
            >>> from psforge_grid.models import System, Load
            >>> system = System(loads=[Load("LD1", bus_id="B2", p_load=0.8, q_load=0.2)])
            >>> system.get_bus_loads("B2")[0].p_load
            0.8
            >>> system.get_bus_loads("B3")  # no loads at bus B3
            []
        """
        loads = [load for load in self.loads if load.bus_id == bus_id]
        if in_service_only:
            loads = [load for load in loads if load.is_in_service]
        return loads

    def get_bus_shunts(self, bus_id: str, in_service_only: bool = True) -> list[Shunt]:
        """Get all shunts connected to a specific bus.

        Args:
            bus_id: ``Bus.id`` to search for
            in_service_only: If True, return only in-service shunts

        Returns:
            List of Shunt objects connected to the bus

        Example:
            >>> from psforge_grid.models import System, Shunt
            >>> system = System(shunts=[
            ...     Shunt("SH1", bus_id="B3", b_pu=0.19),
            ...     Shunt("SH2", bus_id="B3", b_pu=-0.2, status=0),  # out of service
            ... ])
            >>> len(system.get_bus_shunts("B3"))
            1
            >>> len(system.get_bus_shunts("B3", in_service_only=False))
            2
        """
        shunts = [s for s in self.shunts if s.bus_id == bus_id]
        if in_service_only:
            shunts = [s for s in shunts if s.status == 1]
        return shunts

    def get_branches_at_bus(self, bus_id: str, in_service_only: bool = True) -> list[Branch]:
        """Get all branches connected to a specific bus.

        Args:
            bus_id: ``Bus.id`` to search for
            in_service_only: If True, return only in-service branches

        Returns:
            List of Branch objects connected to the bus (either terminal)

        Example:
            >>> from psforge_grid.models import System, Branch
            >>> system = System(branches=[
            ...     Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1),
            ...     Branch("BR2", "B2", "B3", r_pu=0.02, x_pu=0.2),
            ... ])
            >>> len(system.get_branches_at_bus("B2"))  # matches either terminal
            2
            >>> len(system.get_branches_at_bus("B1"))
            1
        """
        branches = [b for b in self.branches if bus_id in (b.from_bus_id, b.to_bus_id)]
        if in_service_only:
            branches = [b for b in branches if b.is_in_service]
        return branches

    # =========================================================================
    # Power injection calculations
    # =========================================================================

    def get_bus_p_injection(self, bus_id: str) -> float:
        """Calculate net active power injection at a bus [p.u.].

        P_injection = sum(P_gen) - sum(P_load)

        Args:
            bus_id: ``Bus.id``

        Returns:
            Net active power injection (generation - load) [p.u.]

        Example:
            >>> from psforge_grid.models import System, Generator, Load
            >>> system = System(
            ...     generators=[Generator("G1", bus_id="B1", p_gen=1.0)],
            ...     loads=[Load("LD1", bus_id="B1", p_load=0.25)],
            ... )
            >>> system.get_bus_p_injection("B1")  # 1.0 generated - 0.25 consumed
            0.75
        """
        p_gen = sum(g.p_gen for g in self.get_bus_generators(bus_id))
        p_load = sum(load.p_load for load in self.get_bus_loads(bus_id))
        return p_gen - p_load

    def get_bus_q_injection(self, bus_id: str) -> float:
        """Calculate net reactive power injection at a bus [p.u.].

        Q_injection = sum(Q_gen) - sum(Q_load)

        Note:
            Shunts are NOT included. Their contribution is voltage-dependent
            (V^2 * B_shunt) and this method has no voltage solution to apply,
            so it would have to assume a nominal V = 1.0. Use
            get_bus_shunt_admittance() and combine it with a solved voltage if
            you need the shunt term.

        Args:
            bus_id: ``Bus.id``

        Returns:
            Net reactive power injection [p.u.], excluding shunts

        Example:
            >>> from psforge_grid.models import System, Generator, Load
            >>> system = System(
            ...     generators=[Generator("G1", bus_id="B1", p_gen=1.0, q_gen=0.5)],
            ...     loads=[Load("LD1", bus_id="B1", p_load=0.25, q_load=0.25)],
            ... )
            >>> system.get_bus_q_injection("B1")  # 0.5 generated - 0.25 consumed
            0.25
        """
        q_gen = sum(g.q_gen for g in self.get_bus_generators(bus_id))
        q_load = sum(load.q_load for load in self.get_bus_loads(bus_id))
        return q_gen - q_load

    def get_bus_shunt_admittance(self, bus_id: str) -> tuple[float, float]:
        """Get total shunt admittance at a bus.

        Args:
            bus_id: ``Bus.id``

        Returns:
            Tuple of (G_total, B_total) [p.u.]

        Example:
            >>> from psforge_grid.models import System, Shunt
            >>> system = System(shunts=[
            ...     Shunt("SH1", bus_id="B3", g_pu=0.5, b_pu=0.25),
            ...     Shunt("SH2", bus_id="B3", b_pu=0.25),
            ... ])
            >>> system.get_bus_shunt_admittance("B3")  # summed over both shunts
            (0.5, 0.5)
        """
        g_total = sum(s.g_pu for s in self.get_bus_shunts(bus_id))
        b_total = sum(s.b_pu for s in self.get_bus_shunts(bus_id))
        return g_total, b_total

    # =========================================================================
    # System-wide queries
    # =========================================================================

    def get_slack_buses(self) -> list[Bus]:
        """Get all slack (swing) buses in the system.

        Returns:
            List of Bus objects with bus_type == 3

        Example:
            >>> from psforge_grid.models import System, Bus
            >>> system = System(
            ...     buses=[Bus("B1", bus_type=3), Bus("B2", bus_type=2), Bus("B3", bus_type=1)]
            ... )
            >>> [bus.id for bus in system.get_slack_buses()]
            ['B1']
        """
        return [bus for bus in self.buses if bus.is_slack]

    def get_pv_buses(self) -> list[Bus]:
        """Get all PV (generator) buses in the system.

        Returns:
            List of Bus objects with bus_type == 2

        Example:
            >>> from psforge_grid.models import System, Bus
            >>> system = System(
            ...     buses=[Bus("B1", bus_type=3), Bus("B2", bus_type=2), Bus("B3", bus_type=1)]
            ... )
            >>> [bus.id for bus in system.get_pv_buses()]
            ['B2']
        """
        return [bus for bus in self.buses if bus.is_pv]

    def get_pq_buses(self) -> list[Bus]:
        """Get all PQ (load) buses in the system.

        Returns:
            List of Bus objects with bus_type == 1

        Example:
            >>> from psforge_grid.models import System, Bus
            >>> system = System(
            ...     buses=[Bus("B1", bus_type=3), Bus("B2", bus_type=2), Bus("B3", bus_type=1)]
            ... )
            >>> [bus.id for bus in system.get_pq_buses()]
            ['B3']
        """
        return [bus for bus in self.buses if bus.is_pq]

    def get_in_service_branches(self) -> list[Branch]:
        """Get all in-service branches.

        Returns:
            List of Branch objects with status == 1

        Example:
            >>> from psforge_grid.models import System, Branch
            >>> system = System(branches=[
            ...     Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1),
            ...     Branch("BR2", "B2", "B3", r_pu=0.02, x_pu=0.2, status=0),  # out of service
            ... ])
            >>> len(system.get_in_service_branches())
            1
        """
        return [b for b in self.branches if b.is_in_service]

    def total_generation(self, in_service_only: bool = True) -> tuple[float, float]:
        """Calculate total system generation.

        Args:
            in_service_only: If True, count only in-service generators

        Returns:
            Tuple of (total_P, total_Q) [p.u.]

        Example:
            >>> from psforge_grid.models import System, Generator
            >>> system = System(generators=[
            ...     Generator("G1", bus_id="B1", p_gen=1.0, q_gen=0.25),
            ...     Generator("G2", bus_id="B2", p_gen=0.5, q_gen=0.25, status=0),  # out of service
            ... ])
            >>> system.total_generation()
            (1.0, 0.25)
            >>> system.total_generation(in_service_only=False)
            (1.5, 0.5)
        """
        gens = self.generators
        if in_service_only:
            gens = [g for g in gens if g.is_in_service]
        total_p = sum(g.p_gen for g in gens)
        total_q = sum(g.q_gen for g in gens)
        return total_p, total_q

    def total_load(self, in_service_only: bool = True) -> tuple[float, float]:
        """Calculate total system load.

        Args:
            in_service_only: If True, count only in-service loads

        Returns:
            Tuple of (total_P, total_Q) [p.u.]

        Example:
            >>> from psforge_grid.models import System, Load
            >>> system = System(loads=[
            ...     Load("LD2", bus_id="B2", p_load=0.8, q_load=0.25),
            ...     Load("LD3", bus_id="B3", p_load=0.5, q_load=0.25, status=0),  # out of service
            ... ])
            >>> system.total_load()
            (0.8, 0.25)
            >>> system.total_load(in_service_only=False)
            (1.3, 0.5)
        """
        loads = self.loads
        if in_service_only:
            loads = [load for load in loads if load.is_in_service]
        total_p = sum(load.p_load for load in loads)
        total_q = sum(load.q_load for load in loads)
        return total_p, total_q

    # =========================================================================
    # LLM-friendly output methods
    # =========================================================================

    def to_description(self) -> str:
        """Generate human/LLM-readable description of this system.

        Returns:
            Multi-line string describing the system for LLM context.

        Example:
            >>> print(system.to_description())
            Power System: Doctest
              Base MVA: 100.0
              Components: 2 buses, 1 branches, 1 generators, 1 loads, 0 shunts
              Total Generation: 1.00 pu P, 0.00 pu Q
              Total Load: 0.80 pu P, 0.20 pu Q
        """
        return _system_text.describe(self)

    def to_llm_context(
        self,
        max_buses: int = 20,  # noqa: ARG002
        max_branches: int = 20,  # noqa: ARG002
        include_components: bool = True,
        format: str = "markdown",
    ) -> str:
        """Generate context string optimized for LLM prompts.

        Creates a compact, token-efficient representation of the system
        suitable for embedding in LLM prompts.

        Args:
            max_buses: Maximum number of buses to include in detail
            max_branches: Maximum number of branches to include in detail
            include_components: Whether to include component lists
            format: Output format ("markdown" or "text")

        Returns:
            LLM-friendly context string

        Example:
            >>> context = system.to_llm_context(max_buses=10)
            >>> context.startswith("## Power System: Doctest")
            True
            >>> response = llm.ask(f"Analyze this system: {context}")  # doctest: +SKIP
        """
        return _system_text.llm_context(
            self, include_components=include_components, markdown=format == "markdown"
        )

    def get_all_descriptions(self) -> str:
        """Get descriptions of all components with custom notes.

        Returns only components that have a description field set.

        Returns:
            Multi-line string with all component descriptions

        Example:
            >>> from psforge_grid.models import System, Bus
            >>> system = System(buses=[
            ...     Bus("B1", bus_type=3, name="Main", description="Utility interconnection"),
            ...     Bus("B2", bus_type=1),  # no description -> omitted
            ... ])
            >>> print(system.get_all_descriptions())
            Bus B1 (Main): Utility interconnection
        """
        return _system_text.described_elements(self)


def _read(filepath: str | Path, *, strict: bool, format_type: str | None = None) -> System:
    """Read a file through :class:`~psforge_grid.io.factories.ParserFactory`.

    Every ``System.from_*`` method comes through here, so a parser registered
    under a format's name is used whichever method the caller picked.

    Args:
        filepath: Path to the data file.
        strict: Raise instead of skipping when any record cannot be read.
        format_type: Format name, or ``None`` to go by the file extension.

    Returns:
        The parsed System.

    Raises:
        ValueError: If ``strict`` is set and the parser does not support it.
            Reading leniently instead would break the promise ``strict`` makes.
    """
    # Lazy import to avoid circular dependency
    from psforge_grid.io.factories import ParserFactory

    if format_type is None:
        parser = ParserFactory.from_path(filepath)
    else:
        parser = ParserFactory.create(format_type)

    if not strict:
        # Not passed on: a plugin parser may predate the argument.
        return parser.parse(filepath)

    parameters = inspect.signature(parser.parse).parameters.values()
    if not any(p.name == "strict" or p.kind is p.VAR_KEYWORD for p in parameters):
        raise ValueError(f"The parser for {parser.format_name} does not support strict=True")
    return parser.parse(filepath, strict=True)
