"""Units of the element fields: what they say, and which values they refuse."""

from __future__ import annotations

import math
import sqlite3
import warnings
from dataclasses import fields
from pathlib import Path

import pytest

from psforge_grid import System
from psforge_grid.io.errors import ParseWarning
from psforge_grid.models import (
    Branch,
    Bus,
    Generator,
    GeneratorCost,
    Load,
    Shunt,
    Unit,
    UpdateError,
    field_units,
)

FIXTURES = Path(__file__).parent / "fixtures"
ELEMENT_TYPES = [Bus, Branch, Generator, Load, Shunt, GeneratorCost]


def _generator(**values: object) -> Generator:
    return Generator("G1", bus_id="B1", **{"p_gen": 1.0, **values})  # type: ignore[arg-type]


def _load_skipping(path: Path) -> System:
    with pytest.warns(ParseWarning):
        system = System.from_file(path)
    assert system.parse_report is not None
    return system


class TestFieldUnits:
    @pytest.mark.parametrize(
        ("element_type", "field", "unit"),
        [
            (Bus, "v_magnitude", Unit("pu", base="bus kV", minimum=0.0)),
            (Bus, "v_angle", Unit("rad")),
            (Bus, "base_kv", Unit("kV", minimum=0.0)),
            (Branch, "x_pu", Unit("pu", base="system MVA")),
            (Branch, "rate_a", Unit("MVA", minimum=0.0)),
            (Generator, "p_gen", Unit("pu", base="system MVA")),
            (Generator, "xdpp_pu", Unit("pu", base="machine MVA")),
            (Generator, "xneut", Unit("ohm")),
            (GeneratorCost, "startup", Unit("$")),
        ],
    )
    def test_says_what_the_docstring_says(self, element_type: type, field: str, unit: Unit) -> None:
        assert field_units(element_type)[field] == unit

    @pytest.mark.parametrize("element_type", ELEMENT_TYPES)
    def test_every_float_field_has_a_unit(self, element_type: type) -> None:
        # A plain "float" is a field somebody forgot to give a unit.
        plain = {f.name for f in fields(element_type) if f.type in ("float", "float | None")}
        assert plain == {"order"}

    def test_cannot_be_changed_by_a_caller(self) -> None:
        with pytest.raises(TypeError):
            field_units(Bus)["v_angle"] = Unit("deg")  # type: ignore[index]


class TestValuesStayPlainNumbers:
    def test_value_is_the_float_that_was_given(self) -> None:
        assert type(_generator(p_gen=0.5).p_gen) is float

    def test_values_go_into_a_database_as_they_are(self) -> None:
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE branch (id TEXT, x_pu REAL)")
        branches = System.from_raw(FIXTURES / "ieee14.raw").branches
        db.executemany("INSERT INTO branch VALUES (?, ?)", [(b.id, b.x_pu) for b in branches])
        assert db.execute("SELECT x_pu FROM branch WHERE id = 'BR1'").fetchone() == (0.05917,)
        db.close()


class TestImpossibleValuesAreRefused:
    @pytest.mark.parametrize("value", [math.nan, "0.5", True, [1.0]])
    def test_not_a_number(self, value: object) -> None:
        with pytest.raises(ValueError, match=r"Invalid p_gen: .* Must be a number \[pu\]"):
            _generator(p_gen=value)

    @pytest.mark.parametrize("field", ["v_setpoint", "mbase", "ta_s", "kv"])
    def test_below_the_minimum(self, field: str) -> None:
        with pytest.raises(ValueError, match=rf"Invalid {field}: -0.1. Must be at least 0 "):
            _generator(**{field: -0.1})

    @pytest.mark.parametrize("field", ["v_setpoint", "mbase", "ta_s", "kv"])
    def test_the_minimum_itself_is_accepted(self, field: str) -> None:
        # PSS/E writes BASKV = 0 for "not specified", so zero has to stay readable.
        assert getattr(_generator(**{field: 0.0}), field) == 0.0

    def test_negative_power_reactance_and_angle_are_accepted(self) -> None:
        assert _generator(p_gen=-0.4).p_gen == -0.4
        branch = Branch("BR1", "B1", "B2", r_pu=0.0, x_pu=-0.02, shift_angle=-0.5)
        assert (branch.x_pu, branch.shift_angle) == (-0.02, -0.5)

    def test_none_infinity_and_int_are_accepted(self) -> None:
        generator = _generator(p_gen=1, p_max=math.inf, p_min=None)
        assert (generator.p_gen, generator.p_max, generator.p_min) == (1, math.inf, None)

    def test_update_refuses_and_leaves_the_system_unchanged(self) -> None:
        system = System(buses=[Bus("B1", bus_type=3)])
        with pytest.raises(UpdateError, match="Bus B1: Invalid v_magnitude: -1.0"):
            system.update("B1", v_magnitude=-1.0)
        assert system.buses[0].v_magnitude == 1.0


class TestFilesWithImpossibleValues:
    """The record is skipped and reported; the rest of the file is still read."""

    def test_raw_generator(self, tmp_path: Path) -> None:
        source = (FIXTURES / "ieee14.raw").read_text().splitlines()
        original = System.from_raw(FIXTURES / "ieee14.raw")
        start = next(i for i, text in enumerate(source) if "BEGIN GENERATOR" in text.upper())
        values = source[start + 1].split(",")
        values[6] = "-1.06"  # VS
        source[start + 1] = ",".join(values)
        path = tmp_path / "negative.raw"
        path.write_text("\n".join(source) + "\n")

        system = _load_skipping(path)

        assert system.parse_report is not None
        (skipped,) = system.parse_report.skipped
        assert (skipped.line_no, skipped.section) == (start + 2, "GENERATOR DATA")
        assert skipped.reason == "Invalid v_setpoint: -1.06. Must be at least 0 [pu]."
        # The generators after it keep the ids they have in the intact file.
        assert system.generators == original.generators[1:]

    def test_raw_status_that_no_element_accepts(self, tmp_path: Path) -> None:
        # It used to stop the whole file with a bare ValueError.
        source = (FIXTURES / "ieee14.raw").read_text().splitlines()
        start = next(i for i, text in enumerate(source) if "BEGIN LOAD" in text.upper())
        values = source[start + 1].split(",")
        values[2] = "7"  # STATUS
        source[start + 1] = ",".join(values)
        path = tmp_path / "status.raw"
        path.write_text("\n".join(source) + "\n")

        system = _load_skipping(path)

        assert system.parse_report is not None
        assert system.parse_report.skipped[0].section == "LOAD DATA"
        assert system.loads == System.from_raw(FIXTURES / "ieee14.raw").loads[1:]

    def test_matpower_generator_takes_its_cost_with_it(self, tmp_path: Path) -> None:
        name = "pglib_opf_case5_pjm.m"
        original = System.from_matpower(FIXTURES / name)
        text = (FIXTURES / name).read_text()
        head, tail = text.split("mpc.gen = [\n")
        row, rest = tail.split("\n", 1)
        columns = row.split()
        columns[6] = "-100.0"  # mBase
        path = tmp_path / name
        path.write_text(f"{head}mpc.gen = [\n{' '.join(columns)}\n{rest}")

        system = _load_skipping(path)

        assert system.parse_report is not None
        reasons = [record.reason for record in system.parse_report.skipped]
        assert reasons[0] == "Invalid mbase: -100.0. Must be at least 0 [MVA]."
        assert "gen row 1" in reasons[1]
        assert system.generators == original.generators[1:]
        assert [c.generator_id for c in system.generator_costs] == [
            c.generator_id for c in original.generator_costs[1:]
        ]

    def test_json_text_instead_of_a_number(self, tmp_path: Path) -> None:
        path = tmp_path / "text.psfg.json"
        System(
            buses=[Bus("B1", bus_type=3)], loads=[Load("LD1", bus_id="B1", p_load=0.25)]
        ).to_json(path)
        path.write_text(path.read_text().replace("0.25", '"0.25"'))

        system = _load_skipping(path)

        assert system.loads == ()
        assert system.parse_report is not None
        assert system.parse_report.skipped[0].reason == (
            "Invalid p_load: '0.25'. Must be a number [pu]."
        )

    def test_matpower_infinite_limit_is_still_read(self, tmp_path: Path) -> None:
        name = "pglib_opf_case5_pjm.m"
        text = (FIXTURES / name).read_text()
        head, tail = text.split("mpc.gen = [\n")
        row, rest = tail.split("\n", 1)
        columns = row.split()
        columns[3] = "Inf"  # Qmax
        path = tmp_path / name
        path.write_text(f"{head}mpc.gen = [\n{' '.join(columns)}\n{rest}")

        with warnings.catch_warnings():
            warnings.simplefilter("error", ParseWarning)
            system = System.from_matpower(path)

        assert system.generators[0].q_max == math.inf
