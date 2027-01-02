"""Fields that short-circuit standards need: what they refuse, and how references behave."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from psforge_grid import System
from psforge_grid.models import Branch, Bus, Generator, Load, UpdateError, field_units


@pytest.fixture
def system() -> System:
    """A power station unit at B1, an external network and a motor at B2."""
    return System(
        buses=[Bus("B1", bus_type=2), Bus("B2", bus_type=3), Bus("B3", bus_type=1)],
        branches=[
            Branch("T1", "B1", "B2", r_pu=0.0, x_pu=0.1, is_xfmr=True, has_oltc=True,
                   tags=["area:west"]),
            Branch("L1", "B2", "B3", r_pu=0.0, x_pu=0.1),
        ],
        generators=[
            Generator("G1", bus_id="B1", p_gen=1.0, xdpp_pu=0.14, rated_power_factor=0.85,
                      voltage_range=0.05, unit_transformer_id="T1"),
            Generator("G2", bus_id="B2", p_gen=0.0, short_circuit_current=38.0,
                      short_circuit_rx=0.1),
        ],
        loads=[
            Load("M1", bus_id="B2", p_load=0.05, kv=10.0, motor_rated_power=5.0,
                 motor_rated_power_factor=0.88, motor_efficiency=0.975, motor_start_current=5.0,
                 motor_pole_pairs=1, motor_rx=0.1),
        ],
    )  # fmt: skip


class TestValues:
    @pytest.mark.parametrize("value", [0.0, -0.85, 1.01, 85])
    def test_a_power_factor_is_a_fraction(self, system: System, value: float) -> None:
        with pytest.raises(ValueError, match="Must be finite, above 0 and at most 1"):
            replace(system.generators[0], rated_power_factor=value)

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("voltage_range", -0.05),
            ("short_circuit_current", 0.0),
            ("short_circuit_current", float("inf")),
            ("short_circuit_rx", -0.1),
        ],
    )
    def test_impossible_generator_values(self, system: System, field: str, value: float) -> None:
        with pytest.raises(ValueError, match=f"Invalid {field}"):
            replace(system.generators[1], **{field: value})  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("motor_rated_power", 0.0),
            ("motor_rated_power_factor", 1.2),
            ("motor_efficiency", 97.5),
            ("motor_start_current", 0.0),
            ("motor_pole_pairs", 0),
            ("motor_pole_pairs", 1.0),
            ("motor_rx", -0.1),
        ],
    )
    def test_impossible_motor_values(self, system: System, field: str, value: float) -> None:
        with pytest.raises(ValueError, match=f"Invalid {field}"):
            replace(system.loads[0], **{field: value})  # type: ignore[arg-type]

    def test_units(self) -> None:
        assert field_units(Generator)["short_circuit_current"].symbol == "kA"
        assert field_units(Load)["motor_rated_power"].symbol == "MW"

    def test_not_given_by_default(self) -> None:
        generator = Generator("G1", bus_id="B1", p_gen=1.0)
        assert not generator.is_external_network and generator.unit_transformer_id is None
        assert not Load("LD1", bus_id="B1", p_load=1.0).is_motor
        assert Branch("BR1", "B1", "B2", r_pu=0.0, x_pu=0.1).has_oltc is None

    def test_descriptions_mention_them(self, system: System) -> None:
        unit, network = (g.to_description() for g in system.generators)
        assert "Power station unit with transformer T1" in unit
        assert "External network: Ik'' = 38 kA, R/X = 0.1" in network
        assert "Asynchronous motor: 5 MW rated" in system.loads[0].to_description()


class TestUnitTransformer:
    def test_a_correct_reference_is_valid(self, system: System) -> None:
        assert system.validate() == []

    @pytest.mark.parametrize(
        ("id_", "message"),
        [
            ("T9", "Generator G1: unit_transformer_id 'T9' not in system"),
            ("G2", "Generator G1: unit_transformer_id 'G2' not in system"),
            ("L1", "Generator G1: unit_transformer_id 'L1' is not connected to its bus 'B1'"),
        ],
    )
    def test_a_wrong_reference_is_reported(self, system: System, id_: str, message: str) -> None:
        unit = replace(system.generators[0], unit_transformer_id=id_)
        assert replace(system, generators=[unit]).validate() == [message]
        empty = replace(system, generators=[])
        with pytest.raises(ValueError, match=message):
            empty.add_generator(unit)

    def test_update_checks_it_and_none_clears_it(self, system: System) -> None:
        with pytest.raises(UpdateError, match="unit_transformer_id 'T9' not in system"):
            system.update("G1", unit_transformer_id="T9")
        system.update("G1", unit_transformer_id=None)
        assert system.generators[0].unit_transformer_id is None

    def test_follows_a_new_id(self, system: System) -> None:
        system.change_id("T1", "StepUp")
        assert system.generators[0].unit_transformer_id == "StepUp"
        assert system.generators[1].unit_transformer_id is None
        system.assign_ids()
        assert system.generators[0].unit_transformer_id == "BR1"
        assert system.validate() == []

    def test_the_transformer_is_not_removed_alone(self, system: System) -> None:
        with pytest.raises(UpdateError, match="Generator G1 refers to 'T1'"):
            system.remove("T1")
        system.remove("T1", "G1")
        assert system.validate() == []

    def test_the_generator_does_not_inherit_its_tags(self, system: System) -> None:
        assert [e.id for e in system.find_by_tags("area:west")] == ["T1"]


class TestExternalNetwork:
    def test_is_not_counted_as_missing_a_reactance(self, system: System) -> None:
        messages = [issue["message"] for issue in system.check_data_completeness()]
        assert not any("reactance" in message for message in messages)

    def test_gets_no_default_reactance(self, system: System) -> None:
        assert system.assign_default_reactances(overwrite=True) == 1
        assert [g.xdpp_pu for g in system.generators] == [0.2, None]


def test_json_round_trip(system: System, tmp_path: Path) -> None:
    path = tmp_path / "case.psfg.json"
    system.to_json(path)
    again = System.from_json(path)
    assert again.generators == system.generators
    assert again.loads == system.loads
    assert again.branches == system.branches
