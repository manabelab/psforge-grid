"""Transformer records of a RAW file, in all the units PSS/E may state them in.

The reference values are worked out by hand from the rating plate of one
transformer, or from the circuit the record describes: two ideal transformers
with the impedance between them.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from psforge_grid import System
from psforge_grid.io.errors import ParseWarning

BASE_MVA = 100.0
BUSES = """\
 1,'HV',154.0,3,1,1,1,1.0,0.0,1.1,0.9
 2,'LV',66.0,1,1,1,1,1.0,0.0,1.1,0.9
 3,'TV',22.0,1,1,1,1,1.0,0.0,1.1,0.9
"""


def _read(tmp_path: Path, *records: str) -> System:
    text = (
        f" 0, {BASE_MVA}, 33, 0, 0, 50.0 /\nCASE\n\n{BUSES}"
        "0 / END OF BUS DATA, BEGIN TRANSFORMER DATA\n"
        + "\n".join(records)
        + "\n0 / END OF TRANSFORMER DATA\nQ\n"
    )
    path = tmp_path / "t.raw"
    path.write_text(text, encoding="utf-8")
    return System.from_raw(path)


def _two_winding(
    *,
    codes: str = "1,1,1",
    mag: str = "0.0,0.0",
    impedance: str = "0.006,0.2,50.0",
    winding1: str = "1.0,154.0",
    winding2: str = "1.0,66.0",
) -> str:
    return (
        f" 1,2,0,'1 ',{codes},{mag},2,'T1',1\n {impedance}\n {winding1},0.0,60.0,0,0\n {winding2}"
    )


def _admittance(r: float, x: float, ratio1: float, ratio2: float) -> list[complex]:
    """Y11, Y12 and Y22 of: ideal transformer, series impedance, ideal transformer."""
    y = 1 / complex(r, x)
    return [y / ratio1**2, -y / (ratio1 * ratio2), y / ratio2**2]


class TestWindingVoltage:
    @pytest.mark.parametrize(
        ("code", "windv1", "windv2"),
        [
            (1, 157.0 / 154.0, 69.0 / 66.0),  # p.u. of the bus base voltage
            (2, 157.0, 69.0),  # kV
            (3, 157.0 / 160.0, 69.0 / 65.0),  # p.u. of the nominal voltage below
        ],
    )
    def test_every_code_gives_the_same_circuit(
        self, tmp_path: Path, code: int, windv1: float, windv2: float
    ) -> None:
        record = _two_winding(
            codes=f"{code},1,1", winding1=f"{windv1!r},160.0", winding2=f"{windv2!r},65.0"
        )
        system = _read(tmp_path, record)
        (branch,) = system.branches
        assert branch.tap_ratio == pytest.approx((157.0 / 69.0) / (154.0 / 66.0))
        circuit = _admittance(branch.r_pu, branch.x_pu, branch.tap_ratio, 1.0)
        assert circuit == pytest.approx(_admittance(0.006, 0.2, 157.0 / 154.0, 69.0 / 66.0))
        assert (branch.nomv_from, branch.nomv_to) == (160.0, 65.0)
        assert system.parse_report is not None
        assert system.parse_report.is_clean

    def test_a_nominal_voltage_of_zero_means_the_bus_base_voltage(self, tmp_path: Path) -> None:
        record = _two_winding(codes="3,1,1", winding1="1.02,0.0", winding2="1.0,0.0")
        (branch,) = _read(tmp_path, record).branches
        assert branch.tap_ratio == pytest.approx(1.02)
        assert branch.nomv_from is None


class TestImpedance:
    @pytest.mark.parametrize(
        ("code", "impedance"),
        [
            (1, "0.006,0.2,50.0"),
            (2, "0.003,0.1,50.0"),  # twice as large on 100 MVA as on 50 MVA
            (3, f"150000.0,{math.hypot(0.003, 0.1)!r},50.0"),  # 150 kW of 50 MVA = 0.003
        ],
    )
    def test_every_code_gives_the_same_impedance(
        self, tmp_path: Path, code: int, impedance: str
    ) -> None:
        system = _read(tmp_path, _two_winding(codes=f"1,{code},1", impedance=impedance))
        (branch,) = system.branches
        assert branch.r_pu == pytest.approx(0.006)
        assert branch.x_pu == pytest.approx(0.2)
        assert system.parse_report is not None
        assert system.parse_report.is_clean

    def test_a_nominal_voltage_off_the_bus_base_is_announced(self, tmp_path: Path) -> None:
        """Open-source readers disagree on the voltage base here, so it is said out loud."""
        record = _two_winding(codes="1,2,1", impedance="0.003,0.1,50.0", winding1="1.0,160.0")
        with pytest.warns(ParseWarning, match="converted on the bus base voltage"):
            (branch,) = _read(tmp_path, record).branches
        assert branch.x_pu == pytest.approx(0.2)


class TestMagnetizing:
    def test_loss_and_exciting_current(self, tmp_path: Path) -> None:
        # 50 kW and 1 % of 50 MVA at 154 kV: |Y| = 0.5 MVA, so 0.0005 and 0.005 pu.
        record = _two_winding(codes="1,1,2", mag="50000.0,0.01")
        (branch,) = _read(tmp_path, record).branches
        assert branch.mag_g == pytest.approx(0.0005)
        assert branch.mag_b == pytest.approx(-math.sqrt(0.005**2 - 0.0005**2))

    def test_measured_at_the_nominal_voltage(self, tmp_path: Path) -> None:
        record = _two_winding(codes="1,1,2", mag="50000.0,0.01", winding1="1.0,160.0")
        (branch,) = _read(tmp_path, record).branches
        assert branch.mag_g == pytest.approx(0.0005 * (154.0 / 160.0) ** 2)  # at 1.0 pu = 154 kV

    def test_the_code_is_irrelevant_without_data(self, tmp_path: Path) -> None:
        (branch,) = _read(tmp_path, _two_winding(codes="1,1,2")).branches
        assert (branch.mag_g, branch.mag_b) == (None, None)

    def test_a_current_too_small_for_the_loss(self, tmp_path: Path) -> None:
        record = _two_winding(codes="1,1,2", mag="50000.0,0.0001")
        with pytest.warns(ParseWarning, match="mag_b was set to 0"):
            (branch,) = _read(tmp_path, record).branches
        assert branch.mag_g == pytest.approx(0.0005)
        assert branch.mag_b is None


@pytest.mark.parametrize(
    ("record", "reason"),
    [
        (_two_winding(codes="4,1,1"), "CW=4 is not a known unit code"),
        (_two_winding(codes="1,4,1"), "CZ=4 is not a known unit code"),
        (_two_winding(codes="1,1,3", mag="0.1,0.1"), "CM=3 is not a known unit code"),
        (_two_winding(codes="1,2,1", impedance="0.0,0.1,0.0"), "needs the winding MVA base"),
        (_two_winding(codes="1,3,1", impedance="9e6,0.1,50.0"), "load loss gives R=0.18"),
        (_two_winding(winding2="0.0,66.0"), "the winding voltage is 0"),
        (_two_winding(codes="2,1,1").replace(" 1,2,0", " 1,9,0"), "needs the base voltage"),
    ],
)
def test_what_cannot_be_converted_is_skipped_with_the_reason(
    tmp_path: Path, record: str, reason: str
) -> None:
    """A transformer with a guessed impedance would look like a real one."""
    with pytest.warns(ParseWarning):
        system = _read(tmp_path, record)
    assert system.branches == ()
    assert system.parse_report is not None
    assert reason in system.parse_report.skipped[0].reason
