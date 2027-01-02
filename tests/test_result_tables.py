"""Rules for calculation results stored as rows."""

from dataclasses import FrozenInstanceError, dataclass, fields, replace
from typing import Annotated, Any

import pytest

from psforge_grid import RunRow, validate_result_tables
from psforge_grid.models import Branch, Bus, System
from psforge_grid.models.units import (
    AngleDeg,
    CostUSD,
    CurrentKA,
    Milliseconds,
    Percent,
    PowerMvar,
    PowerMW,
    Ratio,
    SystemPu,
    Unit,
    VoltagePu,
    field_units,
)


@dataclass(frozen=True, kw_only=True)
class MyRunRow(RunRow):
    iterations: int
    max_mismatch_pu: SystemPu | None = None


@dataclass(frozen=True)
class BusRow:
    bus_id: str
    v_magnitude_pu: VoltagePu | None
    limit: str | None = None


@dataclass(frozen=True)
class BranchRow:
    branch_id: str
    p_from_pu: SystemPu
    tap_ratio: Ratio
    tap_position: int | None = None


class LibraryFloat(float):
    """Stands for numpy.float64, which is a float to isinstance() too."""


RUN = MyRunRow(
    case_id="c1",
    converged=True,
    package="my-solver",
    package_version="1.0",
    grid_version="0.12.0",
    iterations=4,
)


@pytest.fixture
def system() -> System:
    return System(
        id="c1",
        buses=[Bus("B1", bus_type=3), Bus("B2", bus_type=1)],
        branches=[Branch("BR1", "B1", "B2", r_pu=0.0, x_pu=0.1)],
    )


def tables(**changes: Any) -> dict[str, list[Any]]:
    return {
        "my_run": [RUN],
        "my_bus": [BusRow("B1", 1.0), BusRow("B2", None, "max")],
        "my_branch": [BranchRow("BR1", 0.5, 1.0)],
        **changes,
    }


def test_result_that_follows_the_rules(system: System) -> None:
    assert validate_result_tables(tables(), system) == []


def test_run_row_is_frozen_and_keeps_common_fields_first() -> None:
    with pytest.raises(FrozenInstanceError):
        RUN.run_id = "r1"  # type: ignore[misc]
    assert replace(RUN, run_id="r1").run_id == "r1"
    names = [f.name for f in fields(MyRunRow)]
    assert names[:2] == ["run_id", "case_id"]
    assert names[-2:] == ["iterations", "max_mismatch_pu"]


class TestTables:
    def test_run_table_is_required(self, system: System) -> None:
        result = tables()
        del result["my_run"]
        assert validate_result_tables(result, system) == [
            "Expected one table named <analysis>_run, got 0"
        ]

    @pytest.mark.parametrize("rows", [[], [RUN, RUN], [BusRow("B1", 1.0)]])
    def test_run_table_has_one_run_row(self, system: System, rows: list) -> None:
        errors = validate_result_tables(tables(my_run=rows), system)
        assert errors[0] == "my_run: expected one row, of RunRow or a subclass"

    @pytest.mark.parametrize("name", ["other_bus", "my_Bus", "my_bus;"])
    def test_table_name(self, system: System, name: str) -> None:
        errors = validate_result_tables(tables(**{name: []}), system)
        assert errors == [f"{name}: expected a lower-case name that starts with 'my_'"]

    def test_run_of_another_case(self, system: System) -> None:
        errors = validate_result_tables(tables(my_run=[replace(RUN, case_id="c2")]), system)
        assert errors == ["my_run.case_id: 'c2' is not the id of the system, 'c1'"]

    def test_mixed_rows(self, system: System) -> None:
        mixed = [BusRow("B1", 1.0), BranchRow("BR1", 0.5, 1.0)]
        assert validate_result_tables(tables(my_bus=mixed), system) == [
            "my_bus: has rows of 2 classes, expected one",
            "my_bus.bus_id: is missing in BranchRow",
        ]


class TestReferences:
    def test_unknown_id(self, system: System) -> None:
        rows = [BusRow("B1", 1.0), BusRow("BR1", 1.0)]  # an id, but of a branch
        assert validate_result_tables(tables(my_bus=rows), system) == [
            "my_bus.bus_id: 'BR1' is not in the system"
        ]

    def test_field_with_a_word_before(self, system: System) -> None:
        @dataclass(frozen=True)
        class Row:
            bus_id: str
            faulted_bus_id: str | None
            omnibus_id: str  # refers to nothing

        rows = [Row("B1", None, "x"), Row("B2", "B9", "x")]
        assert validate_result_tables(tables(my_bus=rows), system) == [
            "my_bus.faulted_bus_id: 'B9' is not in the system"
        ]


class TestRowClasses:
    def test_row_that_can_change(self, system: System) -> None:
        @dataclass
        class Row:
            bus_id: str

        for rows in ([Row("B1")], [{"bus_id": "B1"}]):
            (error,) = validate_result_tables(tables(my_bus=rows), system)
            assert error.endswith("is not a frozen dataclass")

    def test_units(self, system: System) -> None:
        @dataclass(frozen=True)
        class Row:
            bus_id: str
            v_magnitude: VoltagePu
            p_mw: float | None
            i_ka: Annotated[float, Unit("kA")]
            cost_usd: CostUSD

        assert validate_result_tables(tables(my_bus=[Row("B1", 1.0, 2.0, 3.0, 4.0)]), system) == [
            "my_bus.v_magnitude: the name must end with '_pu', the unit",
            "my_bus.p_mw: a float needs a type of psforge_grid.models.units",
        ]


class TestValues:
    @pytest.mark.parametrize(
        ("value", "message"),
        [
            (float("nan"), "nan is not a finite number"),
            (float("inf"), "inf is not a finite number"),
            (LibraryFloat(1.0), "is a LibraryFloat, not a str"),
            ([1.0], "is a list, not a str"),
        ],
    )
    def test_value_that_cannot_be_stored(self, system: System, value: Any, message: str) -> None:
        (error,) = validate_result_tables(tables(my_bus=[BusRow("B1", value)]), system)
        assert error.startswith("my_bus.v_magnitude_pu: ")
        assert message in error


def test_common_units_of_results_are_accepted_with_their_name_ending(system: System) -> None:
    @dataclass(frozen=True)
    class BranchRow:
        branch_id: str
        p_from_mw: PowerMW
        q_from_mvar: PowerMvar
        i_from_ka: CurrentKA
        angle_deg: AngleDeg
        loading_percent: Percent
        computation_time_ms: Milliseconds

    row = BranchRow("BR1", -50.0, -3.0, 0.2, -30.0, 41.0, 1.5)
    assert validate_result_tables({"my_run": [RUN], "my_branch": [row]}, system) == []
    symbols = [unit.symbol for unit in field_units(BranchRow).values()]
    assert symbols == ["MW", "Mvar", "kA", "deg", "percent", "ms"]
