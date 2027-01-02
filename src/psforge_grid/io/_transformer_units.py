"""Unit codes of PSS/E transformer records, converted to per unit on the system base.

A RAW file states the same transformer in several ways, and the codes ``CW``,
``CZ`` and ``CM`` say which one was used:

======  ====  ==========================================================
Code    Value Meaning
======  ====  ==========================================================
``CW``  1     winding voltage in p.u. of the bus base voltage
        2     winding voltage in kV
        3     winding voltage in p.u. of the nominal winding voltage
``CZ``  1     R and X in p.u. on the system MVA base
        2     R and X in p.u. on the winding MVA base
        3     R as load loss [W], X as \\|Z\\| in p.u. on the winding MVA base
``CM``  1     magnetizing G and B in p.u. on the system MVA base
        2     G as no-load loss [W], B as exciting current in p.u. on the
              winding MVA base, both at the nominal winding voltage
======  ====  ==========================================================

The rules were taken from two open-source readers, not from PSS/E documentation:
MATPOWER's ``psse_convert_xfmr.m`` (BSD 3-Clause) and powsybl-core's
``TransformerConverter.java`` (MPL 2.0). No code was copied. They agree except
on the voltage base of ``CZ`` 2 and 3: MATPOWER uses the nominal winding
voltage and notes that PSS/E itself uses the bus base voltage; powsybl uses the
bus base voltage. This module follows the bus base voltage.
"""

from __future__ import annotations

import math


def turns_ratio(windv: float, code: int, nominal_kv: float, base_kv: float) -> float:
    """Convert a winding voltage to p.u. of the bus base voltage.

    Args:
        windv: ``WINDV`` as written.
        code: ``CW``.
        nominal_kv: Nominal winding voltage ``NOMV`` [kV].
        base_kv: Base voltage of the bus the winding is connected to [kV].

    Raises:
        ValueError: If the code is unknown, the base voltage is needed but not
            positive, or the result is zero.

    Example:
        >>> round(turns_ratio(157.0, 2, 0.0, 154.0), 4)  # kV
        1.0195
        >>> round(turns_ratio(1.02, 3, 157.0, 154.0), 4)  # p.u. of 157 kV
        1.0399
    """
    if code not in (1, 2, 3):
        raise ValueError(f"CW={code} is not a known unit code")
    if windv == 0.0:
        raise ValueError("the winding voltage is 0")
    if code == 1:
        return windv
    if base_kv <= 0.0:
        raise ValueError(f"CW={code} needs the base voltage of the bus, which is {base_kv} kV")
    return windv / base_kv if code == 2 else windv * nominal_kv / base_kv


def series_impedance(
    r: float, x: float, code: int, winding_mva: float, base_mva: float
) -> tuple[float, float]:
    """Convert R and X between two windings to p.u. on the system MVA base.

    Args:
        r: ``R`` as written.
        x: ``X`` as written.
        code: ``CZ``.
        winding_mva: ``SBASE`` of this pair of windings [MVA].
        base_mva: System MVA base.

    Raises:
        ValueError: If the code is unknown, the winding MVA base is needed but
            not positive, or the load loss is too large for the impedance.

    Example:
        >>> series_impedance(0.0, 0.1, 2, 50.0, 100.0)
        (0.0, 0.2)
        >>> r, x = series_impedance(150_000.0, 0.1, 3, 50.0, 100.0)  # 150 kW
        >>> round(r, 6), round(x, 6)
        (0.006, 0.19991)
    """
    if code == 1:
        return r, x
    if code not in (2, 3):
        raise ValueError(f"CZ={code} is not a known unit code")
    if winding_mva <= 0.0:
        raise ValueError(f"CZ={code} needs the winding MVA base, which is {winding_mva} MVA")
    if code == 3:
        r = r / (winding_mva * 1e6)
        if abs(x) < abs(r):
            raise ValueError(f"CZ=3: the load loss gives R={r:.6g} pu, more than |Z|={x:.6g} pu")
        x = math.copysign(math.sqrt(x * x - r * r), x)
    scale = base_mva / winding_mva
    return r * scale, x * scale


def magnetizing_admittance(
    mag1: float,
    mag2: float,
    code: int,
    winding_mva: float,
    base_mva: float,
    nominal_kv: float,
    base_kv: float,
) -> tuple[float, float]:
    """Convert the magnetizing admittance to p.u. on the system base.

    Args:
        mag1: ``MAG1`` as written.
        mag2: ``MAG2`` as written.
        code: ``CM``.
        winding_mva: ``SBASE1-2`` [MVA].
        base_mva: System MVA base.
        nominal_kv: Nominal voltage of winding 1 [kV].
        base_kv: Base voltage of the bus of winding 1 [kV].

    Returns:
        ``(g, b)``; ``b`` is negative for an inductive magnetizing branch. With
        ``CM`` 2 it is 0 if the exciting current is smaller than the loss alone
        requires.

    Raises:
        ValueError: If the code is unknown, or a base needed for the conversion
            is not positive.

    Example:
        >>> g, b = magnetizing_admittance(50_000.0, 0.01, 2, 50.0, 100.0, 154.0, 154.0)
        >>> round(g, 6), round(b, 6)  # 50 kW and 1 % of 50 MVA
        (0.0005, -0.004975)
    """
    if mag1 == 0.0 and mag2 == 0.0:
        return 0.0, 0.0
    if code == 1:
        return mag1, mag2
    if code != 2:
        raise ValueError(f"CM={code} is not a known unit code")
    if winding_mva <= 0.0 or nominal_kv <= 0.0 or base_kv <= 0.0:
        raise ValueError(
            f"CM=2 needs the winding MVA base and voltages, which are {winding_mva} MVA, "
            f"{nominal_kv} kV (winding) and {base_kv} kV (bus)"
        )
    # Stated at the nominal winding voltage; an admittance in p.u. grows with
    # the square of the voltage base.
    to_bus_base = (base_kv / nominal_kv) ** 2
    g = mag1 / (base_mva * 1e6) * to_bus_base
    y = mag2 * winding_mva / base_mva * to_bus_base
    return g, -math.sqrt(max(y * y - g * g, 0.0))
