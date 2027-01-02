"""Transformer records of a RAW file, in all the units PSS/E may state them in.

The reference values are worked out by hand from the rating plate of one
transformer, or from the circuit the record describes: two ideal transformers
with the impedance between them.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from psforge_grid import Branch, System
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


def _regulated(
    control: str,
    *,
    codes: str = "1,1,1",
    windv: str = "1.0,154.0",
    windv2: str = "1.0,66.0",
    ratings: int = 3,
) -> str:
    """A transformer whose first winding ends in COD, CONT, RMA, RMI, VMA, VMI, NTP."""
    rates = ",".join(["60.0"] * ratings)
    winding1 = f"{windv},0.0,{rates},{control}"
    return f" 1,2,0,'1 ',{codes},0.0,0.0,2,'T1',1\n 0.0,0.2,50.0\n {winding1}\n {windv2}"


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


class TestTapChanger:
    def test_range_positions_and_band(self, tmp_path: Path) -> None:
        branch = _read(tmp_path, _regulated("1,2,1.1,0.9,1.02,0.99,33")).branches[0]
        assert (branch.tap_min, branch.tap_max, branch.tap_positions) == (0.9, 1.1, 33)
        assert branch.tap_step == pytest.approx(0.00625)
        assert branch.reg_control_mode == "secondary"
        assert (branch.reg_voltage_min, branch.reg_voltage_max) == (0.99, 1.02)
        # The file states no target, so none is made up.
        assert branch.reg_target_voltage_pu is None

    @pytest.mark.parametrize(
        ("code", "windv1", "windv2", "limits"),
        [
            (1, "1.0,0.0", "1.1,0.0", "1.1,0.88"),
            (2, "154.0,0.0", "72.6,0.0", "169.4,135.52"),
            (3, "1.0,140.0", "1.1,66.0", "1.21,0.968"),  # p.u. of 140 kV
        ],
    )
    def test_the_range_has_the_unit_of_the_ratio(
        self, tmp_path: Path, code: int, windv1: str, windv2: str, limits: str
    ) -> None:
        record = _regulated(
            f"1,2,{limits},1.02,0.99,33", codes=f"{code},1,1", windv=windv1, windv2=windv2
        )
        branch = _read(tmp_path, record).branches[0]
        # Both are relative to the ratio of winding 2, like tap_ratio.
        assert branch.tap_max == pytest.approx(1.0)
        assert branch.tap_min == pytest.approx(0.8)

    @pytest.mark.parametrize("bus", ["1", "-1"])
    def test_control_of_the_bus_of_winding_1(self, tmp_path: Path, bus: str) -> None:
        branch = _read(tmp_path, _regulated(f"1,{bus},1.1,0.9,1.02,0.99,33")).branches[0]
        assert branch.reg_control_mode == "primary"

    def test_control_that_is_switched_off(self, tmp_path: Path) -> None:
        system = _read(tmp_path, _regulated("-1,2,1.1,0.9,1.02,0.99,33"))
        branch = system.branches[0]
        assert branch.reg_control_mode is None and branch.reg_voltage_max is None
        assert branch.tap_positions == 33
        assert system.parse_report.warnings == ()

    @pytest.mark.parametrize("control", ["1,3,1.1,0.9,1.02,0.99,33", "1,0,1.1,0.9,1.02,0.99,33"])
    def test_control_of_another_bus_is_announced(self, tmp_path: Path, control: str) -> None:
        with pytest.warns(ParseWarning, match="CONT"):
            branch = _read(tmp_path, _regulated(control)).branches[0]
        assert branch.reg_control_mode is None

    def test_control_of_a_power_flow_is_announced(self, tmp_path: Path) -> None:
        with pytest.warns(ParseWarning, match="COD other than 1"):
            branch = _read(tmp_path, _regulated("3,0,30.0,-30.0,50.0,40.0,33")).branches[0]
        # These limits are angles, not ratios.
        assert branch.tap_max is None and branch.tap_positions is None

    def test_omitted_fields_take_the_defaults_of_the_format(self, tmp_path: Path) -> None:
        branch = _read(tmp_path, _regulated("1,2")).branches[0]
        assert (branch.tap_min, branch.tap_max, branch.tap_positions) == (0.9, 1.1, 33)
        assert (branch.reg_voltage_min, branch.reg_voltage_max) == (0.9, 1.1)

    def test_twelve_ratings_of_v34(self, fixtures_dir: Path) -> None:
        system = System.from_raw(fixtures_dir / "39bus.raw")
        (branch,) = [br for br in system.branches if br.reg_control_mode is not None]
        assert system.get_bus(branch.to_bus_id).number == 6
        assert branch.reg_control_mode == "secondary"
        assert (branch.tap_min, branch.tap_max, branch.tap_positions) == (0.8, 1.2, 8)
        assert (branch.reg_voltage_min, branch.reg_voltage_max) == (0.98, 1.17)

    @pytest.mark.parametrize("bus", ["1", "2"])
    def test_written_and_read_back(self, tmp_path: Path, bus: str) -> None:
        system = _read(tmp_path, _regulated(f"1,{bus},1.08,0.92,1.02,0.99,17"))
        for name in ("back.raw", "back.psfg.json"):
            system.to_file(tmp_path / name)
            back = System.from_file(tmp_path / name).branches[0]
            for field in (
                "tap_min",
                "tap_max",
                "tap_positions",
                "reg_control_mode",
                "reg_voltage_min",
                "reg_voltage_max",
            ):
                assert getattr(back, field) == getattr(system.branches[0], field)

    def test_no_band_is_invented_when_writing_a_target(self, tmp_path: Path) -> None:
        system = _read(tmp_path, _regulated("0,0,1.1,0.9,1.1,0.9,0"))
        assert system.branches[0].tap_max is None  # placeholders
        system.update(
            system.branches[0].id, reg_control_mode="secondary", reg_target_voltage_pu=1.0
        )
        system.to_raw(tmp_path / "back.raw")
        assert System.from_raw(tmp_path / "back.raw").branches[0].reg_control_mode is None

    def test_description(self, tmp_path: Path) -> None:
        text = _read(tmp_path, _regulated("1,2,1.1,0.9,1.02,0.99,33")).branches[0].to_description()
        assert "Tap range: 0.9000 to 1.1000, 33 positions, step 0.00625" in text
        assert "Regulates: voltage of B2, band 0.9900 to 1.0200 pu" in text

    @pytest.mark.parametrize("positions", [1, 2.0, True])
    def test_impossible_number_of_positions(self, positions: object) -> None:
        with pytest.raises(ValueError, match="tap_positions"):
            Branch("BR1", "B1", "B2", 0.0, 0.1, tap_positions=positions)  # type: ignore[arg-type]


def _three_winding(
    *,
    codes: str = "1,1,1",
    mag: str = "0.0,0.0",
    status: int = 1,
    impedance: str = "0.002,0.20,100.0,0.003,0.12,100.0,0.005,0.30,100.0",
    windings: tuple[str, str, str] = ("1.02,154.0", "1.0,66.0", "0.98,22.0"),
) -> str:
    lines = [
        f" 1,2,3,'1 ',{codes},{mag},2,'T3W',{status}",
        f" {impedance},1.01,-3.0",
        *(f" {w},0.0,{rate},0,0" for w, rate in zip(windings, (300, 300, 90), strict=True)),
    ]
    return "\n".join(lines)


class TestThreeWindings:
    def test_star_equivalent(self, tmp_path: Path) -> None:
        system = _read(tmp_path, _three_winding())
        star = system.buses[-1]
        assert [(b.from_bus_id, b.to_bus_id) for b in system.branches] == [
            ("B1", "STAR1"),
            ("B2", "STAR1"),
            ("B3", "STAR1"),
        ]
        z1, z2, z3 = (branch.impedance_pu for branch in system.branches)
        # Each pair in series is the impedance measured between those windings.
        assert z1 + z2 == pytest.approx(0.002 + 0.20j)
        assert z2 + z3 == pytest.approx(0.003 + 0.12j)
        assert z3 + z1 == pytest.approx(0.005 + 0.30j)
        assert [b.tap_ratio for b in system.branches] == [1.02, 1.0, 0.98]
        assert [b.rate_a for b in system.branches] == [300.0, 300.0, 90.0]
        assert all(b.is_transformer for b in system.branches)

        assert (star.id, star.number, star.name) == ("STAR1", None, "T3W")
        assert (star.bus_type, star.base_kv) == (1, 154.0)
        assert star.v_magnitude == 1.01
        assert star.v_angle == pytest.approx(math.radians(-3.0))
        assert system.validate() == []
        assert system.parse_report is not None
        assert system.parse_report.is_clean

    def test_the_star_point_can_be_told_from_a_real_bus(self, tmp_path: Path) -> None:
        system = _read(tmp_path, _three_winding())
        assert system.find_by_tags("type:star_point") == [system.buses[-1], *system.branches]

    def test_numbering_continues_after_it(self, tmp_path: Path) -> None:
        system = _read(tmp_path, _three_winding(), _two_winding(), _three_winding())
        assert [b.id for b in system.branches] == [f"BR{n}" for n in range(1, 8)]
        assert [b.order for b in system.branches] == [float(n) for n in range(1, 8)]
        assert [(b.id, b.order) for b in system.buses[-2:]] == [("STAR1", 4.0), ("STAR2", 5.0)]

    @pytest.mark.parametrize(
        ("status", "in_service", "bus_type"),
        [
            (1, [1, 1, 1], 1),
            (2, [1, 0, 1], 1),
            (3, [1, 1, 0], 1),
            (4, [0, 1, 1], 1),
            (0, [0] * 3, 4),
        ],
    )
    def test_one_winding_out_of_service(
        self, tmp_path: Path, status: int, in_service: list[int], bus_type: int
    ) -> None:
        system = _read(tmp_path, _three_winding(status=status))
        assert [b.status for b in system.branches] == in_service
        assert system.buses[-1].bus_type == bus_type

    def test_unit_codes_apply_to_every_winding(self, tmp_path: Path) -> None:
        plain = _read(tmp_path, _three_winding(mag="0.0005,-0.004")).branches
        # The same transformer in kV, and in p.u. on 50, 25 and 20 MVA.
        other = _read(
            tmp_path,
            _three_winding(
                codes="2,2,1",
                mag="0.0005,-0.004",
                impedance="0.001,0.10,50.0,0.00075,0.03,25.0,0.001,0.06,20.0",
                windings=("157.08,154.0", "66.0,66.0", "21.56,22.0"),
            ),
        ).branches
        for a, b in zip(plain, other, strict=True):
            assert b.impedance_pu == pytest.approx(a.impedance_pu)
            assert b.tap_ratio == pytest.approx(a.tap_ratio)
            assert (b.mag_g, b.mag_b) == (a.mag_g, a.mag_b)
        assert [b.mag_b for b in plain] == [-0.004, None, None]

    def test_a_winding_without_impedance_is_announced(self, tmp_path: Path) -> None:
        record = _three_winding(impedance="0.0,0.2,100.0,0.0,0.1,100.0,0.0,0.3,100.0")
        with pytest.warns(ParseWarning, match="no impedance in the equivalent circuit"):
            branches = _read(tmp_path, record).branches
        assert branches[1].x_pu == pytest.approx(0.0, abs=1e-12)

    def test_a_record_that_cannot_be_read_leaves_nothing_behind(self, tmp_path: Path) -> None:
        with pytest.warns(ParseWarning, match="STAT=7 is not a known status"):
            system = _read(tmp_path, _three_winding(status=7), _three_winding())
        assert len(system.branches) == 3
        assert [b.id for b in system.buses] == ["B1", "B2", "B3", "STAR2"]
        assert system.validate() == []

    @pytest.mark.parametrize("name", ["out.raw", "out.m", "out.psfg.json"])
    def test_written_and_read_back(self, tmp_path: Path, name: str) -> None:
        """RAW and MATPOWER number the star point; the circuit stays the same."""
        system = _read(tmp_path, _three_winding())
        system.to_file(tmp_path / name)
        again = System.from_file(tmp_path / name)
        assert len(again.buses) == 4
        assert [b.impedance_pu for b in again.branches] == pytest.approx(
            [b.impedance_pu for b in system.branches]
        )
        assert [b.tap_ratio for b in again.branches] == pytest.approx([1.02, 1.0, 0.98])
