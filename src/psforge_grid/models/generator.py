"""Generator data model for power system analysis.

This module defines the Generator class representing power generation units.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from psforge_grid.models.identity import freeze_sequence, validate_id, validate_order
from psforge_grid.models.units import (
    CurrentKA,
    MachinePu,
    PowerMVA,
    Ratio,
    ResistanceOhm,
    Seconds,
    SystemPu,
    VoltageKV,
    VoltagePu,
    validate_fraction,
    validate_range,
    validate_units,
)


@dataclass(frozen=True)
class Generator:
    """Generator data class for power generation units.

    Represents power generation equipment connected to a bus, including
    output limits and voltage control capabilities.

    Attributes:
        id: Unique string identifier (``[A-Za-z0-9_]+``). Unique across the
            whole system, all element types combined. Parsers generate it
            deterministically as ``G{n}`` (type prefix + 1-based position
            in the source file); the bus and machine ID live in ``bus_id``
            and ``machine_id``, not in the id.
        bus_id: ``Bus.id`` of the bus where the generator is connected
        p_gen: Active power output [p.u.] on system base
        q_gen: Reactive power output [p.u.] on system base (default: 0.0)
        v_setpoint: Voltage setpoint [p.u.] (default: 1.0)
            Used for PV buses to control voltage magnitude
        p_max: Maximum active power [p.u.] (default: None, unlimited)
        p_min: Minimum active power [p.u.] (default: None, unlimited)
        q_max: Maximum reactive power [p.u.] (default: None, unlimited)
        q_min: Minimum reactive power [p.u.] (default: None, unlimited)
        mbase: Machine base MVA (default: 100.0)
            Used for converting machine-specific parameters
        status: Operating status (1: in-service, 0: out-of-service)
        machine_id: Machine identifier in the source format (default: None).
            PSS/E RAW provides this (e.g. "1"); None means the source format
            did not provide one. Kept for lossless round-trip; the generator
            itself is identified by ``id``.
        xd_pu: Synchronous reactance Xd [p.u. on mbase] (default: None)
        xdp_pu: Transient reactance Xd' [p.u. on mbase] (default: None)
        xdpp_pu: Sub-transient reactance Xd'' [p.u. on mbase] (default: None)
        xqpp_pu: q-axis sub-transient reactance Xq'' [p.u. on mbase] (default: None)
        x2_pu: Negative-sequence reactance X2 [p.u. on mbase] (default: None)
        x0_pu: Zero-sequence reactance X0 [p.u. on mbase] (default: None)
        ra_pu: Armature resistance Ra [p.u. on mbase] (default: None)
        ta_s: Armature time constant Ta [seconds] (default: None)
            If ra_pu is None but ta_s and xdpp_pu are given,
            Ra can be computed as Xd'' / (omega * Ta).
        kv: Rated voltage [kV] (default: None).
            None means the source format did not provide this information.
            Writers may infer from the connected bus base_kv if None.
        connection: Winding connection type (default: None).
            Values: "wye" or "delta".
            None means the source format did not provide this information.
        model_type: Generator model type (default: None).
            OpenDSS convention: 1=constant PQ, 3=constant V behind Z, etc.
            None means the source format did not provide this information.
        rneut: Grounding resistance [ohm] (default: None).
            None means the source format did not provide this information.
        xneut: Grounding reactance [ohm] (default: None).
            None means the source format did not provide this information.
        rated_power_factor: Rated power factor cos(phi), above 0 and up to 1
            (default: None). With Xd'' it gives the impedance correction of
            IEC 60909.
        voltage_range: How far the terminal voltage may stay above ``kv`` in
            continuous operation, as a fraction: 0.05 for +5% (default: None).
        unit_transformer_id: ``Branch.id`` of the step-up transformer that forms
            one power station unit with this generator (default: None). It must
            be connected to the bus of the generator. None means that the
            generator is not known to be part of a unit.
        short_circuit_current: Largest initial symmetrical three-phase
            short-circuit current [kA] that the network behind this generator
            feeds into its bus (default: None). Set it on a generator that stands
            for an external network, usually the one at the slack bus. Such a
            generator has no Xd''; its impedance follows from this current.
        short_circuit_rx: R/X ratio of the impedance of that network
            (default: None).
        order: Position among the elements of this type in a System, smallest
            first; None (default) comes last. Parsers assign the
            position within the source file (1.0, 2.0, ...).
        name: Generator name (optional, free text)
        tags: Attribute/grouping tags. Hierarchies use the ``"key:value"``
            convention, e.g. ``["facility:shin_osaka"]``.
        description: Free-text description providing context not captured
            in numerical parameters. For LLM-friendly output.

    Note:
        - All power values are in per-unit on system base MVA
        - v_setpoint is used for PV (generator) buses to control voltage magnitude
        - During power flow, if Q limits are violated, the bus may switch from PV to PQ
        - mbase is the machine's own MVA rating (for impedance conversion)

    Example:
        >>> # 100 MW generator with Q limits
        >>> gen = Generator(
        ...     "G1",
        ...     bus_id="B1",
        ...     p_gen=1.0,  # 100 MW on 100 MVA base
        ...     v_setpoint=1.02,
        ...     q_max=0.5,  # 50 MVAr
        ...     q_min=-0.3  # -30 MVAr
        ... )
    """

    id: str
    bus_id: str
    p_gen: SystemPu
    q_gen: SystemPu = 0.0
    v_setpoint: VoltagePu = 1.0
    p_max: SystemPu | None = None
    p_min: SystemPu | None = None
    q_max: SystemPu | None = None
    q_min: SystemPu | None = None
    mbase: PowerMVA = 100.0
    status: int = 1
    machine_id: str | None = None
    xd_pu: MachinePu | None = None
    xdp_pu: MachinePu | None = None
    xdpp_pu: MachinePu | None = None
    xqpp_pu: MachinePu | None = None
    x2_pu: MachinePu | None = None
    x0_pu: MachinePu | None = None
    ra_pu: MachinePu | None = None
    ta_s: Seconds | None = None
    kv: VoltageKV | None = None
    connection: str | None = None
    model_type: int | None = None
    rneut: ResistanceOhm | None = None
    xneut: ResistanceOhm | None = None
    rated_power_factor: Ratio | None = None
    voltage_range: Ratio | None = None
    unit_transformer_id: str | None = None
    short_circuit_current: CurrentKA | None = None
    short_circuit_rx: Ratio | None = None
    order: float | None = None
    name: str | None = None
    tags: Sequence[str] = ()
    description: str | None = None

    def __post_init__(self) -> None:
        """Validate generator data after initialization.

        Raises:
            ValueError: If id violates the identifier character set, if a
                number is not possible in its unit, if
                status is not 0 or 1, or if a value for short-circuit
                studies is outside its range.
        """
        validate_id(self.id, "Generator")
        validate_order(self.order)
        validate_units(self)
        freeze_sequence(self, "tags")
        if self.status not in [0, 1]:
            raise ValueError(
                f"Invalid status: {self.status}. Must be 0 (out-of-service) or 1 (in-service)."
            )
        validate_fraction("rated_power_factor", self.rated_power_factor)
        validate_range("voltage_range", self.voltage_range, minimum=0.0)
        validate_range("short_circuit_rx", self.short_circuit_rx, minimum=0.0)
        validate_range("short_circuit_current", self.short_circuit_current, above=0.0)

    @property
    def is_in_service(self) -> bool:
        """Check if this generator is in service.

        Example:
            >>> from psforge_grid.models import Generator
            >>> Generator("G1", bus_id="B1", p_gen=1.0).is_in_service
            True
            >>> Generator("G1", bus_id="B1", p_gen=1.0, status=0).is_in_service
            False
        """
        return self.status == 1

    @property
    def is_external_network(self) -> bool:
        """Check if this generator stands for a network outside the system.

        Example:
            >>> from psforge_grid.models import Generator
            >>> grid = Generator("G1", bus_id="B1", p_gen=0.0, short_circuit_current=38.0)
            >>> grid.is_external_network
            True
            >>> Generator("G2", bus_id="B1", p_gen=1.0, xdpp_pu=0.2).is_external_network
            False
        """
        return self.short_circuit_current is not None

    def check_q_limits(self, q_value: float) -> tuple[bool, float]:
        """Check if reactive power is within limits.

        Args:
            q_value: Reactive power value to check [p.u.]

        Returns:
            Tuple of (within_limits, limited_value)
            - within_limits: True if q_value is within [q_min, q_max]
            - limited_value: q_value clamped to limits if necessary

        Example:
            >>> from psforge_grid.models import Generator
            >>> gen = Generator("G1", bus_id="B1", p_gen=1.0, q_max=0.5, q_min=-0.3)
            >>> gen.check_q_limits(0.4)  # within limits
            (True, 0.4)
            >>> gen.check_q_limits(0.8)  # clamped to q_max
            (False, 0.5)
        """
        limited = q_value
        within = True

        if self.q_max is not None and q_value > self.q_max:
            limited = self.q_max
            within = False
        elif self.q_min is not None and q_value < self.q_min:
            limited = self.q_min
            within = False

        return within, limited

    def get_fault_reactance(self, xtype: str = "xdqpp") -> float | None:
        """Get generator reactance for fault calculation.

        The T-method supports multiple generator reactance options.
        Default is (Xd'' + Xq'')/2, the usual estimate when the source data
        does not give X2 directly.

        Args:
            xtype: Reactance type to use.
                "xdqpp" (default): (Xd'' + Xq'')/2
                "xdpp": Xd'' (sub-transient)
                "xdp": Xd' (transient)
                "xd": Xd (synchronous)

        Returns:
            Generator reactance in p.u. on mbase, or None if data unavailable.

        Example:
            >>> from psforge_grid.models import Generator
            >>> gen = Generator("G1", bus_id="B1", p_gen=1.0, xdpp_pu=0.2, xqpp_pu=0.3)
            >>> gen.get_fault_reactance()  # (Xd'' + Xq'') / 2
            0.25
            >>> gen.get_fault_reactance("xdpp")
            0.2
        """
        if xtype == "xdqpp":
            if self.xdpp_pu is not None and self.xqpp_pu is not None:
                return (self.xdpp_pu + self.xqpp_pu) / 2.0
            return self.xdpp_pu
        elif xtype == "xdpp":
            return self.xdpp_pu
        elif xtype == "xdp":
            return self.xdp_pu
        elif xtype == "xd":
            return self.xd_pu
        return None

    def get_armature_resistance(self, frequency_hz: float = 60.0) -> float | None:
        """Get armature resistance Ra for DC decay calculation.

        If ra_pu is directly specified, return it.
        Otherwise, compute from Xd'' and Ta: Ra = Xd'' / (omega * Ta).

        Args:
            frequency_hz: System frequency in Hz (default: 60.0)

        Returns:
            Armature resistance in p.u. on mbase, or None if data unavailable.

        Example:
            >>> from psforge_grid.models import Generator
            >>> Generator("G1", bus_id="B1", p_gen=1.0, ra_pu=0.003).get_armature_resistance()
            0.003
            >>> Generator("G2", bus_id="B2", p_gen=0.5).get_armature_resistance() is None
            True
        """
        if self.ra_pu is not None:
            return self.ra_pu
        if self.xdpp_pu is not None and self.ta_s is not None and self.ta_s > 0:
            omega = 2.0 * math.pi * frequency_hz
            return self.xdpp_pu / (omega * self.ta_s)
        return None

    def to_description(self) -> str:
        """Generate human/LLM-readable description of this generator.

        Returns:
            Multi-line string describing the generator for LLM context.

        Example:
            >>> gen = Generator("G1", bus_id="B1", p_gen=1.0, v_setpoint=1.02, name="Gen1")
            >>> print(gen.to_description())
            Generator G1 (Gen1) at Bus B1
              Output: P = 1.0000 pu, Q = 0.0000 pu
              Voltage setpoint: 1.02 pu
              Status: In-service
        """
        name_str = f" ({self.name})" if self.name else ""
        status_str = "In-service" if self.is_in_service else "Out-of-service"

        lines = [
            f"Generator {self.id}{name_str} at Bus {self.bus_id}",
            f"  Output: P = {self.p_gen:.4f} pu, Q = {self.q_gen:.4f} pu",
            f"  Voltage setpoint: {self.v_setpoint:.2f} pu",
        ]

        # P limits
        if self.p_min is not None or self.p_max is not None:
            p_min_str = f"{self.p_min:.2f}" if self.p_min is not None else "-∞"
            p_max_str = f"{self.p_max:.2f}" if self.p_max is not None else "+∞"
            lines.append(f"  P limits: [{p_min_str}, {p_max_str}] pu")

        # Q limits
        if self.q_min is not None or self.q_max is not None:
            q_min_str = f"{self.q_min:.2f}" if self.q_min is not None else "-∞"
            q_max_str = f"{self.q_max:.2f}" if self.q_max is not None else "+∞"
            lines.append(f"  Q limits: [{q_min_str}, {q_max_str}] pu")

        if self.short_circuit_current is not None:
            rx = "" if self.short_circuit_rx is None else f", R/X = {self.short_circuit_rx:g}"
            lines.append(f"  External network: Ik'' = {self.short_circuit_current:g} kA{rx}")
        if self.unit_transformer_id is not None:
            lines.append(f"  Power station unit with transformer {self.unit_transformer_id}")

        lines.append(f"  Status: {status_str}")

        if self.tags:
            lines.append(f"  Tags: {', '.join(self.tags)}")

        if self.description:
            lines.append(f"  Note: {self.description}")

        return "\n".join(lines)
