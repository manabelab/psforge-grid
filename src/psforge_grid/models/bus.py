"""Bus data model for power system analysis.

This module defines the Bus class representing electrical buses in a power system.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from psforge_grid.models.identity import freeze_sequence, validate_id, validate_order
from psforge_grid.models.units import AngleRad, VoltageKV, VoltagePu, validate_units


@dataclass(frozen=True)
class Bus:
    """Bus data class for power system analysis.

    Represents an electrical bus (node) with voltage and type information.
    Used as the fundamental node component in power system network analysis.

    Attributes:
        id: Unique string identifier (``[A-Za-z0-9_]+``). Unique across the
            whole system, all element types combined. Parsers generate it
            deterministically as ``B{number}`` (e.g. ``B1`` from PSS/E bus
            number 1); formats without bus numbers use the 1-based position
            in the source file.
        bus_type: Bus type code:
            - 1: PQ bus (load bus) - P and Q are specified
            - 2: PV bus (generator bus) - P and V magnitude are specified
            - 3: Slack/Swing bus - V magnitude and angle are specified
            - 4: Isolated bus - disconnected from the network
        v_magnitude: Voltage magnitude [p.u.] (default: 1.0)
        v_angle: Voltage angle [rad] (default: 0.0)
        base_kv: Base voltage [kV] (default: 1.0)
        area: Area number for interchange control (default: 1)
        zone: Zone number for administrative grouping (default: 1)
        v_max: Maximum voltage limit [p.u.] (default: 1.1)
        v_min: Minimum voltage limit [p.u.] (default: 0.9)
        number: Bus number in the source format (default: None).
            PSS/E RAW and MATPOWER provide this; None means the source
            format did not provide one. Writers that require an integer
            bus number (RAW, MATPOWER) assign one when this is None.
        order: Position among the elements of this type in a System, smallest
            first; None (default) comes last. Parsers assign the
            position within the source file (1.0, 2.0, ...); a float so a
            new element can be inserted between two existing ones (e.g. 1.5).
        name: Bus name (optional, free text)
        tags: Attribute/grouping tags. Hierarchies use the ``"key:value"``
            convention, e.g. ``["area:kansai", "voltage:500kV"]``.
        description: Free-text description providing context not captured
            in numerical parameters. For LLM-friendly output.

    Note:
        - Per-unit (p.u.) values are normalized by system base MVA
        - Voltage angle is in radians, not degrees
        - Load and generation data are stored separately in Load and Generator objects
        - Voltage limits (v_max, v_min) are used for OPF and voltage control studies

    Example:
        >>> # Create a PV (generator) bus at 230 kV
        >>> gen_bus = Bus("B1", bus_type=2, base_kv=230.0, v_magnitude=1.02)
        >>> # Create a PQ (load) bus
        >>> load_bus = Bus("B2", bus_type=1, base_kv=230.0)
    """

    id: str
    bus_type: int  # 1: PQ, 2: PV, 3: Slack, 4: Isolated
    v_magnitude: VoltagePu = 1.0
    v_angle: AngleRad = 0.0
    base_kv: VoltageKV = 1.0
    area: int = 1
    zone: int = 1
    v_max: VoltagePu = 1.1
    v_min: VoltagePu = 0.9
    number: int | None = None
    order: float | None = None
    name: str | None = None
    tags: Sequence[str] = ()
    description: str | None = None

    def __post_init__(self) -> None:
        """Validate bus data after initialization.

        Raises:
            ValueError: If id violates the identifier character set, if a
                number is not possible in its unit, or if
                bus_type is not 1, 2, 3, or 4.
        """
        validate_id(self.id, "Bus")
        validate_order(self.order)
        validate_units(self)
        freeze_sequence(self, "tags")
        if self.bus_type not in [1, 2, 3, 4]:
            raise ValueError(
                f"Invalid bus_type: {self.bus_type}. "
                "Must be 1 (PQ), 2 (PV), 3 (Slack), or 4 (Isolated)."
            )

    @property
    def is_pq(self) -> bool:
        """Check if this is a PQ (load) bus.

        Example:
            >>> from psforge_grid.models import Bus
            >>> Bus("B2", bus_type=1).is_pq
            True
            >>> Bus("B1", bus_type=3).is_pq
            False
        """
        return self.bus_type == 1

    @property
    def is_pv(self) -> bool:
        """Check if this is a PV (generator) bus.

        Example:
            >>> from psforge_grid.models import Bus
            >>> Bus("B1", bus_type=2).is_pv
            True
            >>> Bus("B2", bus_type=1).is_pv
            False
        """
        return self.bus_type == 2

    @property
    def is_slack(self) -> bool:
        """Check if this is a slack (swing) bus.

        Example:
            >>> from psforge_grid.models import Bus
            >>> Bus("B1", bus_type=3).is_slack
            True
            >>> Bus("B2", bus_type=1).is_slack
            False
        """
        return self.bus_type == 3

    @property
    def is_isolated(self) -> bool:
        """Check if this is an isolated bus.

        Example:
            >>> from psforge_grid.models import Bus
            >>> Bus("B9", bus_type=4).is_isolated
            True
            >>> Bus("B2", bus_type=1).is_isolated
            False
        """
        return self.bus_type == 4

    @property
    def bus_type_name(self) -> str:
        """Get human-readable bus type name.

        Example:
            >>> from psforge_grid.models import Bus
            >>> Bus("B1", bus_type=3).bus_type_name
            'Slack'
            >>> Bus("B2", bus_type=1).bus_type_name
            'PQ (Load)'
        """
        type_names = {1: "PQ (Load)", 2: "PV (Generator)", 3: "Slack", 4: "Isolated"}
        return type_names.get(self.bus_type, f"Unknown ({self.bus_type})")

    def to_description(self) -> str:
        """Generate human/LLM-readable description of this bus.

        Returns:
            Multi-line string describing the bus for LLM context.

        Example:
            >>> bus = Bus("B1", bus_type=3, base_kv=500.0, number=1, name="Main")
            >>> print(bus.to_description())
            Bus B1 [#1] (Main): Slack at 500.0 kV
              Voltage: 1.0000 pu @ 0.00°
              Limits: 0.90 - 1.10 pu
        """
        number_str = f" [#{self.number}]" if self.number is not None else ""
        name_str = f" ({self.name})" if self.name else ""
        v_angle_deg = math.degrees(self.v_angle)

        lines = [
            f"Bus {self.id}{number_str}{name_str}: {self.bus_type_name} at {self.base_kv:.1f} kV",
            f"  Voltage: {self.v_magnitude:.4f} pu @ {v_angle_deg:.2f}°",
            f"  Limits: {self.v_min:.2f} - {self.v_max:.2f} pu",
        ]

        if self.tags:
            lines.append(f"  Tags: {', '.join(self.tags)}")

        if self.description:
            lines.append(f"  Note: {self.description}")

        return "\n".join(lines)
