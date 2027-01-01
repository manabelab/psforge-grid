"""Tests for System modification methods (add_bus, add_branch, etc.).

Tests the validated add methods for safe system modification,
supporting the grid access demo workflow, plus System.validate() under
the unified string-identifier scheme (system-wide unique ids, GeneratorCost
references, case_time format).
"""

import pickle
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta

import pytest

from psforge_grid.models.branch import Branch
from psforge_grid.models.bus import Bus
from psforge_grid.models.diagram import BranchRoute, BusPosition, DiagramData, DiagramLabel
from psforge_grid.models.errors import UpdateError
from psforge_grid.models.generator import Generator
from psforge_grid.models.generator_cost import GeneratorCost
from psforge_grid.models.load import Load
from psforge_grid.models.shunt import Shunt
from psforge_grid.models.system import System


@pytest.fixture
def ieee14_system(fixtures_dir) -> System:
    """Load IEEE 14-bus system from RAW file.

    Note: Function-scoped (not module-scoped) because tests mutate the system.
    The ``fixtures_dir`` fixture comes from conftest.py.
    """
    return System.from_raw(fixtures_dir / "ieee14.raw")


@pytest.fixture
def small_system() -> System:
    """Create a minimal 2-bus system for unit tests."""
    return System(
        buses=[
            Bus("B1", bus_type=3, v_magnitude=1.06, base_kv=138.0),
            Bus("B2", bus_type=1, v_magnitude=1.0, base_kv=138.0),
        ],
        branches=[
            Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1),
        ],
        generators=[
            Generator("G1", bus_id="B1", p_gen=1.0),
        ],
        loads=[
            Load("LD1", bus_id="B2", p_load=0.8, q_load=0.2),
        ],
    )


class TestAddBus:
    """Tests for System.add_bus()."""

    def test_add_bus_success(self, small_system: System) -> None:
        """New bus with unique id is added successfully."""
        original_count = small_system.num_buses
        new_bus = Bus("B3", bus_type=1, base_kv=33.0)
        small_system.add_bus(new_bus)
        assert small_system.num_buses == original_count + 1
        assert small_system.get_bus("B3") is new_bus

    def test_add_bus_duplicate_raises(self, small_system: System) -> None:
        """Duplicate bus id raises ValueError with informative message."""
        dup_bus = Bus("B1", bus_type=1)
        with pytest.raises(ValueError, match="already exists"):
            small_system.add_bus(dup_bus)

    def test_add_bus_rejects_id_used_by_other_element_type(self, small_system: System) -> None:
        """Uniqueness is system-wide: a bus cannot reuse a generator's id."""
        dup_bus = Bus("G1", bus_type=1)  # id already used by the generator
        with pytest.raises(ValueError, match="already exists"):
            small_system.add_bus(dup_bus)
        # The system is unchanged
        assert small_system.get_bus("G1") is None
        assert small_system.num_buses == 2

    def test_add_bus_ieee14(self, ieee14_system: System) -> None:
        """Add bus to IEEE 14-bus system."""
        original_count = ieee14_system.num_buses
        ieee14_system.add_bus(Bus("B15", bus_type=1, base_kv=33.0))
        assert ieee14_system.num_buses == original_count + 1


class TestAddBranch:
    """Tests for System.add_branch()."""

    def test_add_branch_success(self, small_system: System) -> None:
        """Branch with valid bus references is added."""
        small_system.add_bus(Bus("B3", bus_type=1))
        original_count = small_system.num_branches
        new_branch = Branch("BR2", "B2", "B3", r_pu=0.01, x_pu=0.05)
        small_system.add_branch(new_branch)
        assert small_system.num_branches == original_count + 1

    def test_add_branch_invalid_from_bus_raises(self, small_system: System) -> None:
        """from_bus_id not in system raises ValueError."""
        bad_branch = Branch("BR99", "B99", "B2", r_pu=0.01, x_pu=0.05)
        with pytest.raises(ValueError, match="from_bus_id 'B99' not found"):
            small_system.add_branch(bad_branch)

    def test_add_branch_invalid_to_bus_raises(self, small_system: System) -> None:
        """to_bus_id not in system raises ValueError."""
        bad_branch = Branch("BR99", "B1", "B99", r_pu=0.01, x_pu=0.05)
        with pytest.raises(ValueError, match="to_bus_id 'B99' not found"):
            small_system.add_branch(bad_branch)

    def test_add_branch_error_shows_available_ids(self, small_system: System) -> None:
        """Error message includes available bus ids."""
        bad_branch = Branch("BR99", "B1", "B99", r_pu=0.01, x_pu=0.05)
        with pytest.raises(ValueError, match="Available bus ids"):
            small_system.add_branch(bad_branch)

    def test_add_branch_duplicate_id_raises(self, small_system: System) -> None:
        """A branch id already used anywhere in the system is rejected."""
        dup_branch = Branch("BR1", "B1", "B2", r_pu=0.02, x_pu=0.2)
        with pytest.raises(ValueError, match="already exists"):
            small_system.add_branch(dup_branch)


class TestAddGenerator:
    """Tests for System.add_generator()."""

    def test_add_generator_success(self, small_system: System) -> None:
        """Generator with valid bus_id is added."""
        original_count = small_system.num_generators
        gen = Generator("G2", bus_id="B2", p_gen=0.5)
        small_system.add_generator(gen)
        assert small_system.num_generators == original_count + 1

    def test_add_generator_invalid_bus_raises(self, small_system: System) -> None:
        """Generator with non-existent bus_id raises ValueError."""
        gen = Generator("G99", bus_id="B99", p_gen=0.5)
        with pytest.raises(ValueError, match="Bus 'B99' not found"):
            small_system.add_generator(gen)

    def test_add_generator_error_suggests_add_bus(self, small_system: System) -> None:
        """Error message suggests using add_bus() first."""
        gen = Generator("G99", bus_id="B99", p_gen=0.5)
        with pytest.raises(ValueError, match="add_bus"):
            small_system.add_generator(gen)

    def test_add_generator_rejects_id_used_by_bus(self, small_system: System) -> None:
        """Uniqueness is system-wide: a generator cannot reuse a bus's id."""
        gen = Generator("B2", bus_id="B2", p_gen=0.5)  # id already used by bus B2
        with pytest.raises(ValueError, match="already exists"):
            small_system.add_generator(gen)
        assert small_system.num_generators == 1


class TestAddShunt:
    """Tests for System.add_shunt()."""

    def test_add_shunt_success(self, small_system: System) -> None:
        """Shunt with valid bus_id is added."""
        original_count = small_system.num_shunts
        shunt = Shunt("SH1", bus_id="B2", b_pu=0.05)
        small_system.add_shunt(shunt)
        assert small_system.num_shunts == original_count + 1

    def test_add_shunt_invalid_bus_raises(self, small_system: System) -> None:
        """Shunt with non-existent bus_id raises ValueError."""
        shunt = Shunt("SH99", bus_id="B99", b_pu=0.05)
        with pytest.raises(ValueError, match="Bus 'B99' not found"):
            small_system.add_shunt(shunt)


class TestAddLoad:
    """Tests for System.add_load()."""

    def test_add_load_success(self, small_system: System) -> None:
        """Load with valid bus_id is added."""
        original_count = small_system.num_loads
        load = Load("LD2", bus_id="B1", p_load=0.3, q_load=0.1)
        small_system.add_load(load)
        assert small_system.num_loads == original_count + 1

    def test_add_load_invalid_bus_raises(self, small_system: System) -> None:
        """Load with non-existent bus_id raises ValueError."""
        load = Load("LD99", bus_id="B99", p_load=0.3)
        with pytest.raises(ValueError, match="Bus 'B99' not found"):
            small_system.add_load(load)


class TestElementsAreFrozen:
    """A direct assignment would skip the element's checks."""

    @pytest.mark.parametrize(
        ("element", "field"),
        [
            (Bus("B1", bus_type=1), "bus_type"),
            (Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1), "status"),
            (Generator("G1", bus_id="B1", p_gen=1.0), "status"),
            (Load("LD1", bus_id="B1", p_load=1.0), "status"),
            (Shunt("SH1", bus_id="B1"), "status"),
            (GeneratorCost("GC1", generator_id="G1", model=2, coefficients=[1.0]), "model"),
        ],
    )
    def test_assignment_raises(self, element: object, field: str) -> None:
        with pytest.raises(FrozenInstanceError):
            setattr(element, field, 1)


class TestElementListsAreFixed:
    """Appending or assigning would skip the checks on ids and references."""

    @pytest.mark.parametrize(
        "name", ["buses", "branches", "generators", "loads", "shunts", "generator_costs"]
    )
    def test_no_way_around_the_methods(self, small_system: System, name: str) -> None:
        elements = getattr(small_system, name)
        with pytest.raises(AttributeError):
            elements.append(elements)
        with pytest.raises(AttributeError, match=f"System.{name} cannot be assigned to"):
            setattr(small_system, name, [])
        assert getattr(small_system, name) is elements

    def test_the_list_passed_in_is_copied(self) -> None:
        buses = [Bus("B1", bus_type=3)]
        system = System(buses=buses)
        buses.append(Bus("B1", bus_type=1))
        assert system.num_buses == 1

    def test_replace_makes_a_new_system(self, small_system: System) -> None:
        new = replace(small_system, loads=[])
        assert new.num_loads == 0
        assert small_system.num_loads == 1

    def test_copies_can_be_changed_separately(self, small_system: System) -> None:
        for other in (deepcopy(small_system), pickle.loads(pickle.dumps(small_system))):
            other.update("LD1", p_load=0.5)
            other.add_bus(Bus("B3", bus_type=1))
            assert small_system.loads[0].p_load == 0.8
            assert small_system.num_buses == 2


class TestOrder:
    """The elements of a system are always sorted by their order."""

    @staticmethod
    def make(*orders: float | None) -> System:
        loads = [Load(f"LD{n}", bus_id="B1", p_load=0.1, order=o) for n, o in enumerate(orders, 1)]
        return System(buses=[Bus("B1", bus_type=3)], loads=loads)

    @staticmethod
    def ids(system: System) -> list[str]:
        return [load.id for load in system.loads]

    def test_sorted_when_made(self) -> None:
        assert self.ids(self.make(3.0, None, 1, 2.0, None)) == ["LD3", "LD4", "LD1", "LD2", "LD5"]

    def test_equal_or_missing_orders_keep_their_place(self) -> None:
        assert self.ids(self.make(1.0, 1.0, 1.0)) == ["LD1", "LD2", "LD3"]
        assert self.ids(self.make(None, None)) == ["LD1", "LD2"]

    def test_added_between_two(self) -> None:
        system = self.make(1.0, 2.0)
        system.add_load(Load("LD9", bus_id="B1", p_load=0.1, order=1.5))
        system.add_load(Load("LD10", bus_id="B1", p_load=0.1))
        assert self.ids(system) == ["LD1", "LD9", "LD2", "LD10"]

    def test_update_moves_elements(self) -> None:
        system = self.make(1.0, 2.0, 3.0)
        system.update("LD3", order=0.5)
        assert self.ids(system) == ["LD3", "LD1", "LD2"]
        system.update_many({"LD1": {"order": 9.0, "p_load": 0.7}, "LD3": {"order": 8.0}})
        assert self.ids(system) == ["LD2", "LD3", "LD1"]
        assert [load.p_load for load in system.loads] == [0.1, 0.1, 0.7]

    @pytest.mark.parametrize("order", ["first", float("nan"), [1]])
    def test_unusable_order_is_rejected(self, order: object) -> None:
        with pytest.raises(UpdateError, match="Load LD1: Invalid order"):
            self.make(1.0).update("LD1", order=order)


class TestAddGeneratorCost:
    """Tests for System.add_generator_cost()."""

    def test_added(self, small_system: System) -> None:
        cost = GeneratorCost("GC1", generator_id="G1", model=2, coefficients=[1.0])
        small_system.add_generator_cost(cost)
        assert small_system.generator_costs == (cost,)

    @pytest.mark.parametrize(
        ("id_", "generator_id", "message"),
        [("GC1", "G9", "Generator 'G9' not found"), ("LD1", "G1", "'LD1' already exists")],
    )
    def test_refused(self, small_system: System, id_: str, generator_id: str, message: str) -> None:
        with pytest.raises(ValueError, match=message):
            small_system.add_generator_cost(GeneratorCost(id_, generator_id=generator_id, model=2))
        assert small_system.generator_costs == ()


class TestTags:
    """Tests for System.add_tags() and System.remove_tags()."""

    def test_added_to_the_ones_it_has(self, small_system: System) -> None:
        small_system.update("LD1", tags=["area:west"])
        new = small_system.add_tags("LD1", "kv:66", "area:west", "kv:66")
        assert new.tags == ("area:west", "kv:66")
        assert small_system.loads == (new,)

    @pytest.mark.parametrize("id_", ["B1", "BR1", "G1", "LD1"])
    def test_every_element_type(self, small_system: System, id_: str) -> None:
        assert small_system.add_tags(id_, "a:1", "b:2").tags == ("a:1", "b:2")
        assert small_system.remove_tags(id_, "a:1").tags == ("b:2",)

    def test_a_list_is_refused(self, small_system: System) -> None:
        with pytest.raises(UpdateError, match=r"Load LD1: tag \['kv:66'\] is not a string"):
            small_system.add_tags("LD1", ["kv:66"])  # type: ignore[arg-type]
        assert small_system.loads[0].tags == ()

    def test_removing_a_tag_it_does_not_have_changes_nothing(self, small_system: System) -> None:
        small_system.add_tags("LD1", "area:west", "kv:66")
        with pytest.raises(UpdateError) as caught:
            small_system.remove_tags("LD1", "kv:66", "area:wset", "x")
        assert len(caught.value.errors) == 2
        assert "Load LD1 has no tag 'area:wset'" in caught.value.errors[0]
        assert small_system.loads[0].tags == ("area:west", "kv:66")

    def test_unknown_id(self, small_system: System) -> None:
        for method in (small_system.add_tags, small_system.remove_tags):
            with pytest.raises(UpdateError, match="No element with id 'LD9'"):
                method("LD9", "a:1")


class TestRemove:
    """Tests for System.remove()."""

    def test_removes_and_returns_the_element(self, small_system: System) -> None:
        load = small_system.loads[0]
        assert small_system.remove("LD1") == (load,)
        assert small_system.loads == ()

    def test_nothing_is_removed_while_something_refers_to_it(self, small_system: System) -> None:
        before = list(small_system.elements())
        with pytest.raises(UpdateError) as caught:
            small_system.remove("B2", "B9")
        assert len(caught.value.errors) == 3
        assert "No element with id 'B9'" in caught.value.errors[0]
        assert caught.value.errors[1].startswith("Branch BR1 refers to 'B2'")
        assert caught.value.errors[2].startswith("Load LD1 refers to 'B2'")
        assert list(small_system.elements()) == before

    def test_a_bus_goes_together_with_what_is_connected(self, small_system: System) -> None:
        small_system.diagram_schematic = DiagramData(
            bus_positions={"B1": BusPosition(x=0, y=0), "B2": BusPosition(x=1, y=0)},
            branch_routes={"BR1": BranchRoute()},
            labels=[DiagramLabel(element_type="bus", element_id="B2", text_type="name")],
        )
        removed = small_system.remove("B2", "BR1", "LD1")
        assert [element.id for element in removed] == ["B2", "BR1", "LD1"]
        assert [element.id for element in small_system.elements()] == ["B1", "G1"]
        assert list(small_system.diagram_schematic.bus_positions) == ["B1"]
        assert small_system.diagram_schematic.branch_routes == {}
        assert small_system.diagram_schematic.labels == []
        assert small_system.validate() == []


class TestUpdate:
    """Tests for System.update()."""

    def test_replaces_the_element_in_place(self, small_system: System) -> None:
        small_system.add_load(Load("LD2", bus_id="B1", p_load=0.3))
        before = small_system.loads[0]
        after = small_system.update("LD1", p_load=0.5)
        assert small_system.loads[0] is after
        assert (after.p_load, after.q_load, after.bus_id) == (0.5, 0.2, "B2")
        assert [load.id for load in small_system.loads] == ["LD1", "LD2"]
        assert before.p_load == 0.8

    @pytest.mark.parametrize(
        ("element_id", "changes"),
        [
            ("B2", {"base_kv": 66.0}),
            ("BR1", {"x_pu": 0.2, "status": 0}),
            ("G1", {"p_gen": 0.4}),
            ("SH1", {"b_pu": 0.3}),
            ("GC1", {"coefficients": (0.0, 5.0)}),
        ],
    )
    def test_works_for_every_element_type(
        self, small_system: System, element_id: str, changes: dict[str, object]
    ) -> None:
        small_system.add_shunt(Shunt("SH1", bus_id="B2", b_pu=0.1))
        small_system.add_generator_cost(
            GeneratorCost("GC1", generator_id="G1", model=2, coefficients=[0.0, 1.0])
        )
        small_system.update(element_id, **changes)
        element = small_system.get_element(element_id)
        assert {name: getattr(element, name) for name in changes} == changes

    @pytest.mark.parametrize(
        ("element_id", "changes", "message"),
        [
            ("LD9", {"p_load": 0.5}, "No element with id 'LD9'"),
            ("LD1", {"p_laod": 0.5}, "Load LD1: no such field: p_laod.*p_load"),
            ("LD1", {"id": "LD2"}, "cannot change an id"),
            ("BR1", {"status": 7}, "Branch BR1: .*status"),
            ("LD1", {"bus_id": "B9"}, "Load LD1: bus_id 'B9' not in system"),
            ("BR1", {"to_bus_id": "B9"}, "Branch BR1: to_bus_id 'B9' not in system"),
        ],
    )
    def test_a_wrong_request_changes_nothing(
        self, small_system: System, element_id: str, changes: dict[str, object], message: str
    ) -> None:
        before = list(small_system.elements())
        with pytest.raises(ValueError, match=message):
            small_system.update(element_id, **changes)
        assert list(small_system.elements()) == before

    def test_unknown_generator_reference_is_refused(self, small_system: System) -> None:
        small_system.add_generator_cost(
            GeneratorCost("GC1", generator_id="G1", model=2, coefficients=[0.0, 1.0])
        )
        with pytest.raises(ValueError, match="generator_id 'G9' not in system"):
            small_system.update("GC1", generator_id="G9")

    def test_a_duplicate_id_is_refused(self, small_system: System) -> None:
        """A system built from lists can hold one; changing either would be a guess."""
        double = Generator("LD1", bus_id="B1", p_gen=0.1)
        small_system = replace(small_system, generators=[*small_system.generators, double])
        with pytest.raises(ValueError, match="'LD1' is used by Generator and Load"):
            small_system.update("LD1", status=0)


class TestUpdateMany:
    """Tests for System.update_many()."""

    def test_changes_elements_of_different_types(self, small_system: System) -> None:
        new = small_system.update_many(
            {"LD1": {"p_load": 0.5, "q_load": 0.0}, "BR1": {"status": 0}, "B1": {}}
        )
        assert (small_system.loads[0].p_load, small_system.loads[0].q_load) == (0.5, 0.0)
        assert small_system.branches[0].status == 0
        assert list(new) == ["LD1", "BR1", "B1"]
        assert all(small_system.get_element(id_) is element for id_, element in new.items())

    @pytest.mark.parametrize(
        ("bad", "message"),
        [
            ({"LD9": {"p_load": 0.5}}, "'LD9'"),
            ({"G1": {"status": 7}}, "Generator G1"),
            ({"BR1": {"to_bus_id": "B9"}}, "Branch BR1"),
        ],
    )
    def test_one_mistake_changes_nothing(
        self, small_system: System, bad: dict[str, dict[str, object]], message: str
    ) -> None:
        before = list(small_system.elements())
        with pytest.raises(ValueError, match=message):
            small_system.update_many({"LD1": {"p_load": 0.5}, **bad, "B2": {"base_kv": 66.0}})
        assert list(small_system.elements()) == before

    def test_every_mistake_is_listed(self, small_system: System) -> None:
        with pytest.raises(UpdateError) as caught:
            small_system.update_many(
                {
                    "LD9": {"p_load": 0.5},
                    "BR1": {"to_bus_id": "B9", "status": 7, "x": 1},
                    "G1": {"p_gen": 0.5},
                }
            )
        errors = caught.value.errors
        assert len(errors) == 4
        assert "LD9" in errors[0]
        assert all(error.startswith("Branch BR1: ") for error in errors[1:])

    def test_the_message_stays_short(self, small_system: System) -> None:
        """One wrong name in a comprehension repeats for every element."""
        loads = [Load(f"LD{n}", bus_id="B1", p_load=0.1) for n in range(1, 1001)]
        small_system = replace(small_system, loads=loads)
        with pytest.raises(UpdateError) as caught:
            small_system.update_many({load.id: {"status": 7} for load in small_system.loads})
        assert len(caught.value.errors) == 1000
        message = str(caught.value)
        assert message.startswith("1000 mistakes, nothing was changed: Load LD1: ")
        assert "Load LD3" in message
        assert "Load LD4" not in message
        assert "and 997 more" in message

    def test_nothing_to_change(self, small_system: System) -> None:
        assert small_system.update_many({}) == {}


class TestChangeId:
    """Tests for System.change_id()."""

    @pytest.fixture
    def system(self, small_system: System) -> System:
        small_system.add_shunt(Shunt("SH1", bus_id="B2", b_pu=0.1))
        small_system.add_generator_cost(
            GeneratorCost("GC1", generator_id="G1", model=2, coefficients=[0.0, 1.0])
        )
        small_system.diagram_schematic = DiagramData(
            bus_positions={"B1": BusPosition(x=0, y=0), "B2": BusPosition(x=1, y=0)},
            branch_routes={"BR1": BranchRoute()},
            labels=[DiagramLabel(element_type="bus", element_id="B2", text_type="name")],
        )
        return small_system

    def test_every_reference_to_a_bus_follows(self, system: System) -> None:
        new = system.change_id("B2", "Sapporo")
        assert system.buses[1] is new
        assert new.id == "Sapporo"
        assert system.branches[0].to_bus_id == "Sapporo"
        assert system.branches[0].from_bus_id == "B1"
        assert system.loads[0].bus_id == "Sapporo"
        assert system.shunts[0].bus_id == "Sapporo"
        assert system.diagram_schematic is not None
        assert list(system.diagram_schematic.bus_positions) == ["B1", "Sapporo"]
        assert system.diagram_schematic.labels[0].element_id == "Sapporo"
        assert system.validate() == []

    def test_generator_and_branch_references_follow(self, system: System) -> None:
        system.change_id("G1", "Unit_1")
        system.change_id("BR1", "Line_1")
        assert system.generator_costs[0].generator_id == "Unit_1"
        assert system.diagram_schematic is not None
        assert list(system.diagram_schematic.branch_routes) == ["Line_1"]
        assert [e.id for e in system.elements()][:3] == ["B1", "B2", "Line_1"]
        assert system.validate() == []

    @pytest.mark.parametrize(
        ("old", "new", "message"),
        [
            ("B9", "B10", "No element with id 'B9'"),
            ("B2", "G1", "Bus B2: id 'G1' is already in use"),
            ("B2", "B-2", "Bus B2: Invalid Bus id"),
        ],
    )
    def test_a_wrong_request_changes_nothing(
        self, system: System, old: str, new: str, message: str
    ) -> None:
        before = list(system.elements())
        with pytest.raises(UpdateError, match=message):
            system.change_id(old, new)
        assert list(system.elements()) == before


class TestSystemValidation:
    """Tests for System.validate()."""

    def test_validate_valid_system(self, ieee14_system: System) -> None:
        """IEEE 14-bus system passes validation."""
        errors = ieee14_system.validate()
        assert errors == []

    def test_validate_small_system(self, small_system: System) -> None:
        """Small valid system passes validation."""
        errors = small_system.validate()
        assert errors == []

    def test_validate_does_not_ask_for_a_slack_bus(self) -> None:
        """Only a power flow needs one. The detailed screening mentions it as a warning."""
        system = System(buses=[Bus("B1", bus_type=1)])
        assert system.validate() == []
        slack = [i for i in system.validate_detailed() if "slack" in i["message"]]
        assert [i["level"] for i in slack] == ["warning"]

    def test_validate_detailed_reports_structural_errors(self) -> None:
        """validate_detailed() includes what validate() finds, as errors."""
        system = System(buses=[Bus("B1", bus_type=3), Bus("B1", bus_type=1)])
        errors = [i["message"] for i in system.validate_detailed() if i["level"] == "error"]
        assert errors == ["Duplicate id 'B1': used by Bus and Bus"]

    def test_validate_duplicate_bus(self, ieee14_system: System) -> None:
        """Duplicate bus id is detected."""
        broken = replace(ieee14_system, buses=[*ieee14_system.buses, Bus("B1", bus_type=1)])
        errors = broken.validate()
        assert any("Duplicate id 'B1'" in e for e in errors)

    def test_validate_duplicate_id_across_element_types(self) -> None:
        """A Bus and a Generator sharing an id is detected (system-wide uniqueness)."""
        system = System(
            buses=[Bus("X", bus_type=3)],
            generators=[Generator("X", bus_id="X", p_gen=1.0)],
        )
        errors = system.validate()
        duplicate_errors = [e for e in errors if "Duplicate id 'X'" in e]
        assert len(duplicate_errors) == 1
        # The message names both element types involved
        assert "Bus" in duplicate_errors[0]
        assert "Generator" in duplicate_errors[0]

    def test_validate_invalid_id_syntax(self) -> None:
        """An id violating [A-Za-z0-9_]+ is caught by validate().

        Construction rejects such ids and fields cannot be assigned, so this
        goes around both, as unpickling would.
        """
        bus = Bus("B1", bus_type=3)
        object.__setattr__(bus, "id", "B 1")
        system = System(buses=[bus])
        errors = system.validate()
        assert any("Bus id 'B 1' is invalid" in e for e in errors)

    def test_validate_dangling_branch(self, ieee14_system: System) -> None:
        """Branch referencing non-existent bus is detected."""
        broken = replace(
            ieee14_system,
            branches=[*ieee14_system.branches, Branch("BR99", "B1", "B99", r_pu=0.01, x_pu=0.05)],
        )
        errors = broken.validate()
        assert any("to_bus_id 'B99' not in system" in e for e in errors)

    def test_validate_dangling_generator(self, ieee14_system: System) -> None:
        """Generator at non-existent bus is detected."""
        broken = replace(
            ieee14_system,
            generators=[*ieee14_system.generators, Generator("G99", bus_id="B99", p_gen=0.5)],
        )
        errors = broken.validate()
        assert any("bus_id 'B99' not in system" in e for e in errors)

    def test_validate_dangling_load(self, ieee14_system: System) -> None:
        """Load at non-existent bus is detected."""
        broken = replace(
            ieee14_system, loads=[*ieee14_system.loads, Load("LD99", bus_id="B99", p_load=0.3)]
        )
        errors = broken.validate()
        assert any("Load LD99" in e and "'B99'" in e for e in errors)

    def test_validate_dangling_shunt(self, ieee14_system: System) -> None:
        """Shunt at non-existent bus is detected."""
        broken = replace(
            ieee14_system, shunts=[*ieee14_system.shunts, Shunt("SH99", bus_id="B99", b_pu=0.05)]
        )
        errors = broken.validate()
        assert any("Shunt SH99" in e and "'B99'" in e for e in errors)

    def test_validate_dangling_generator_cost(self) -> None:
        """GeneratorCost referencing a non-existent generator is detected."""
        system = System(
            buses=[Bus("B1", bus_type=3)],
            generators=[Generator("G1", bus_id="B1", p_gen=1.0)],
            generator_costs=[
                GeneratorCost("GC9", generator_id="G9", model=2, coefficients=[0.0, 1.0])
            ],
        )
        errors = system.validate()
        assert any(
            "GeneratorCost GC9" in e and "generator_id 'G9' not in system" in e for e in errors
        )

    def test_validate_generator_cost_reference_ok(self) -> None:
        """A GeneratorCost pointing at an existing generator raises no error."""
        system = System(
            buses=[Bus("B1", bus_type=3)],
            generators=[Generator("G1", bus_id="B1", p_gen=1.0)],
            generator_costs=[
                GeneratorCost("GC1", generator_id="G1", model=2, coefficients=[0.0, 1.0])
            ],
        )
        assert system.validate() == []

    def test_validate_case_time_bad_format_is_error(self) -> None:
        """A non-ISO-8601 case_time such as '2026/08' is an error."""
        system = System(buses=[Bus("B1", bus_type=3)], case_time="2026/08")
        errors = system.validate()
        assert any("case_time '2026/08'" in e and "ISO-8601" in e for e in errors)

    @pytest.mark.parametrize(
        "case_time",
        [
            "2026",
            "2026-08",
            "2026-08-20",
            "2028-02-29",
            "2026-08-20T15:00",
            "2026-08-20T15:00:30",
            "2026-08-20T15:00+09:00",
            "2026-08-20T15:00:30+09:00",
            "2026-08-20T06:00+00:00",
            "2026-08-20T01:30-04:00",
            "2026-08-20T11:45+05:45",
        ],
    )
    def test_validate_case_time_accepted_forms(self, case_time: str) -> None:
        """Year, month, day, or a time of day with or without its UTC offset all pass."""
        system = System(buses=[Bus("B1", bus_type=3)], case_time=case_time)
        assert system.validate() == []

    @pytest.mark.parametrize(
        "case_time",
        [
            "2026-08-20 15:00",  # space instead of T
            "2026-08-20 15:00+09:00",
            "2026-08-20T06:00Z",  # UTC is written +00:00
            "2026-08-20T15:00+0900",
            "2026-08-20T15:00+09",
            "2026-08-20T25:00+09:00",
            "2026-08-20T24:00+09:00",
            "2026-08-20T15:60+09:00",
            "2026-08-20T15:00+09:60",
            "2026-08-20T15:00+24:00",
            "2026-08+09:00",  # only a time of day has an offset
            "2026-08-20T15:00+09:00\n",
            "２０２６",
            "",
        ],
    )
    def test_validate_case_time_other_forms_are_errors(self, case_time: str) -> None:
        """The message shows the form to use."""
        errors = System(buses=[Bus("B1", bus_type=3)], case_time=case_time).validate()
        assert len(errors) == 1
        assert repr(case_time) in errors[0]
        assert "2026-08-20T15:00+09:00" in errors[0]

    @pytest.mark.parametrize(
        "case_time", ["0000", "2026-13", "2026-00", "2026-02-29", "2026-02-30T12:00+09:00"]
    )
    def test_validate_case_time_date_that_does_not_exist_is_error(self, case_time: str) -> None:
        """The form is right, but there is no such date."""
        errors = System(buses=[Bus("B1", bus_type=3)], case_time=case_time).validate()
        assert len(errors) == 1
        assert "is not a real date" in errors[0]

    def test_case_time_orders_cases_across_time_zones_and_dst(self) -> None:
        """Parsed values sort by instant, including the hour repeated when DST ends."""
        in_order = [
            "2026-08-20T15:00+09:00",  # 06:00 UTC
            "2026-08-20T10:00+00:00",
            "2026-11-01T01:30-04:00",  # New York, before the clock goes back
            "2026-11-01T01:30-05:00",  # the same clock time, one hour later
        ]
        for case_time in in_order:
            assert System(case_time=case_time).validate() == []
        shuffled = [in_order[i] for i in (3, 1, 0, 2)]
        assert sorted(shuffled, key=datetime.fromisoformat) == in_order
        first, second = (datetime.fromisoformat(t) for t in in_order[2:])
        assert second - first == timedelta(hours=1)

    def test_case_times_with_and_without_offset_cannot_be_ordered(self) -> None:
        """Both are valid, but ordering them raises instead of guessing a time zone."""
        mixed = ["2026-08-20T15:00+09:00", "2026-08-20T10:00"]
        for case_time in mixed:
            assert System(case_time=case_time).validate() == []
        with pytest.raises(TypeError):
            sorted(mixed, key=datetime.fromisoformat)

    def test_validate_modified_system_valid(self, ieee14_system: System) -> None:
        """System modified via add_* methods passes validation."""
        ieee14_system.add_bus(Bus("B15", bus_type=1, base_kv=33.0))
        ieee14_system.add_branch(Branch("BR21", "B14", "B15", r_pu=0.01, x_pu=0.05))
        ieee14_system.add_generator(Generator("G6", bus_id="B15", p_gen=0.5))
        errors = ieee14_system.validate()
        assert errors == []

    def test_validate_multiple_errors(self) -> None:
        """Multiple validation errors are all reported."""
        system = System(
            buses=[Bus("B1", bus_type=1)],
            branches=[Branch("BR99", "B1", "B99", r_pu=0.01, x_pu=0.05)],  # dangling
            generators=[Generator("G88", bus_id="B88", p_gen=0.5)],  # dangling
        )
        errors = system.validate()
        assert len(errors) == 2  # branch to_bus + generator bus


class TestGridAccessWorkflow:
    """Integration tests simulating the grid access demo workflow."""

    def test_add_solar_plant_to_ieee14(self, ieee14_system: System) -> None:
        """Simulate adding a solar plant with POI substation to IEEE 14-bus."""
        original_buses = ieee14_system.num_buses
        original_branches = ieee14_system.num_branches
        original_gens = ieee14_system.num_generators

        # Step 1: Add POI substation bus
        ieee14_system.add_bus(
            Bus(
                "B15",
                bus_type=1,
                v_magnitude=1.0,
                base_kv=33.0,
                name="Solar_POI",
            )
        )

        # Step 2: Add source line (connection point -> POI)
        ieee14_system.add_branch(
            Branch(
                "BR21",
                "B14",
                "B15",
                r_pu=0.01,
                x_pu=0.05,
                b_pu=0.02,
                rate_a=100.0,
            )
        )

        # Step 3: Add solar generator
        ieee14_system.add_generator(
            Generator(
                "G6",
                bus_id="B15",
                p_gen=0.5,
                q_gen=0.0,
                v_setpoint=1.0,
                machine_id="PV1",
            )
        )

        # Verify
        assert ieee14_system.num_buses == original_buses + 1
        assert ieee14_system.num_branches == original_branches + 1
        assert ieee14_system.num_generators == original_gens + 1

    def test_add_svc_to_poi(self, ieee14_system: System) -> None:
        """Simulate adding SVC at POI for voltage support."""
        ieee14_system.add_bus(Bus("B15", bus_type=1, base_kv=33.0))
        ieee14_system.add_shunt(
            Shunt(
                "SH2",
                bus_id="B15",
                g_pu=0.0,
                b_pu=0.05,
                shunt_id="SVC1",
            )
        )
        assert ieee14_system.get_bus_shunts("B15")[0].b_pu == 0.05

    def test_validation_order_matters(self, small_system: System) -> None:
        """Adding branch before bus raises, but bus-then-branch succeeds."""
        # Branch to non-existent bus B3 should fail
        with pytest.raises(ValueError):
            small_system.add_branch(Branch("BR2", "B2", "B3", r_pu=0.01, x_pu=0.05))

        # After adding bus B3, branch should succeed
        small_system.add_bus(Bus("B3", bus_type=1))
        small_system.add_branch(Branch("BR2", "B2", "B3", r_pu=0.01, x_pu=0.05))
        assert small_system.get_element("BR2") is small_system.branches[-1]


class TestDataCompleteness:
    """Tests for System.check_data_completeness() and the opt-in defaults."""

    def test_missing_ratings_are_reported(self) -> None:
        """A branch with no rate_a is reported, with its count."""
        system = System(
            buses=[Bus("B1", bus_type=3, base_kv=345.0), Bus("B2", bus_type=1, base_kv=345.0)],
            branches=[Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1)],
        )
        issues = system.check_data_completeness()
        assert any("rate_a missing on 1/1" in i["message"] for i in issues)
        assert all(i["level"] == "warning" for i in issues)

    def test_missing_reactances_are_reported(self) -> None:
        """An in-service generator with no reactance is reported."""
        system = System(generators=[Generator("G1", bus_id="B1", p_gen=1.0)])
        issues = system.check_data_completeness()
        msg = next(i["message"] for i in issues if "reactance" in i["message"])
        assert "1/1 in-service generators" in msg
        # The direction of the error is the whole point: it reads as safe.
        assert "UNDERSTATES" in msg

    def test_out_of_service_generators_are_not_reported(self) -> None:
        """A generator that is out of service cannot understate fault current."""
        system = System(generators=[Generator("G1", bus_id="B1", p_gen=1.0, status=0)])
        assert not any("reactance" in i["message"] for i in system.check_data_completeness())

    def test_complete_system_reports_nothing(self) -> None:
        """Data that is present is not reported as missing."""
        system = System(
            buses=[Bus("B1", bus_type=3, base_kv=345.0), Bus("B2", bus_type=1, base_kv=345.0)],
            branches=[Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1, rate_a=500.0)],
            generators=[Generator("G1", bus_id="B1", p_gen=1.0, xdpp_pu=0.2, xqpp_pu=0.2)],
        )
        assert system.check_data_completeness() == []

    def test_completeness_warnings_reach_validate_detailed(self) -> None:
        """validate_detailed() surfaces the same gaps."""
        system = System(
            buses=[Bus("B1", bus_type=3, base_kv=345.0), Bus("B2", bus_type=1, base_kv=345.0)],
            branches=[Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1)],
        )
        assert any("rate_a missing" in i["message"] for i in system.validate_detailed())

    def test_missing_data_does_not_make_a_system_invalid(self) -> None:
        """Missing ratings are a warning, never an error: a power flow needs none."""
        system = System(
            buses=[Bus("B1", bus_type=3, base_kv=345.0), Bus("B2", bus_type=1, base_kv=345.0)],
            branches=[Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1)],
        )
        assert system.validate() == []
        assert not [i for i in system.validate_detailed() if i["level"] == "error"]

    def test_assign_default_ratings_by_voltage_class(self) -> None:
        """Ratings follow the voltage class of the higher-voltage terminal."""
        system = System(
            buses=[Bus("B1", bus_type=3, base_kv=345.0), Bus("B2", bus_type=1, base_kv=138.0)],
            branches=[Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1)],
        )
        assert system.assign_default_ratings() == 1
        assert system.branches[0].rate_a == 1200.0
        assert system.branches[0].rate_b == pytest.approx(1320.0)
        assert system.check_data_completeness() == []

    def test_assign_default_ratings_does_not_clobber_real_data(self) -> None:
        """Real ratings survive; only the missing one is filled."""
        system = System(
            buses=[Bus("B1", bus_type=3, base_kv=345.0), Bus("B2", bus_type=1, base_kv=345.0)],
            branches=[
                Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1, rate_a=77.0),
                Branch("BR2", "B1", "B2", r_pu=0.01, x_pu=0.1),
            ],
        )
        assert system.assign_default_ratings() == 1
        assert system.branches[0].rate_a == 77.0
        assert system.branches[1].rate_a == 1200.0

    def test_assign_default_ratings_accepts_real_low_voltage_buses(self) -> None:
        """Regression: a genuine 0.6 kV bus is ratable, not an error.

        IEEE 300 has real 0.6 kV buses. An earlier guard rejected any base_kv
        at or below 1.0 as 'unset' and refused to rate the whole system.
        """
        system = System(
            buses=[Bus("B1", bus_type=3, base_kv=0.6), Bus("B2", bus_type=1, base_kv=0.6)],
            branches=[Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1)],
        )
        assert system.assign_default_ratings() == 1
        assert system.branches[0].rate_a == 50.0

    def test_assign_default_ratings_rejects_non_positive_voltage(self) -> None:
        """A base_kv of 0 has no voltage class and cannot be guessed."""
        system = System(
            buses=[Bus("B1", bus_type=3, base_kv=0.0), Bus("B2", bus_type=1, base_kv=345.0)],
            branches=[Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1)],
        )
        with pytest.raises(ValueError, match="non-positive base_kv"):
            system.assign_default_ratings()

    def test_default_base_kv_is_flagged_as_unverified(self) -> None:
        """A bus left at the 1.0 default is rated but called out as unverified."""
        system = System(
            buses=[Bus("B1", bus_type=3), Bus("B2", bus_type=1)],
            branches=[Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1)],
        )
        assert system.assign_default_ratings() == 1
        assert "unverified" in system.assumptions[0]

    def test_assign_default_reactances(self) -> None:
        """Machines without a reactance get the documented default."""
        system = System(
            generators=[
                Generator("G1", bus_id="B1", p_gen=1.0),
                Generator("G2", bus_id="B2", p_gen=1.0, xdpp_pu=0.15),
            ]
        )
        assert system.assign_default_reactances() == 1
        assert system.generators[0].xdpp_pu == 0.2
        assert system.generators[1].xdpp_pu == 0.15

    def test_assign_default_reactances_rejects_zero(self) -> None:
        """A zero reactance would make the machine an infinite source."""
        system = System(generators=[Generator("G1", bus_id="B1", p_gen=1.0)])
        with pytest.raises(ValueError, match="must be positive"):
            system.assign_default_reactances(xdpp_pu=0.0)

    def test_assumptions_are_declared_to_llm_context(self) -> None:
        """An LLM reading the context is told the inputs were invented."""
        system = System(
            buses=[Bus("B1", bus_type=3, base_kv=345.0), Bus("B2", bus_type=1, base_kv=345.0)],
            branches=[Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1)],
        )
        assert "### Data Assumptions" not in system.to_llm_context()
        system.assign_default_ratings()
        ctx = system.to_llm_context()
        assert "### Data Assumptions" in ctx
        assert "rated by voltage class" in ctx

    def test_missing_data_is_declared_to_llm_context(self) -> None:
        """Gaps are surfaced even when no defaults were applied."""
        system = System(
            buses=[Bus("B1", bus_type=3, base_kv=345.0), Bus("B2", bus_type=1, base_kv=345.0)],
            branches=[Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1)],
        )
        assert "### Missing Data" in system.to_llm_context()

    def test_assumptions_do_not_leak_between_systems(self) -> None:
        """The note is per-instance, not shared class state."""
        a = System(generators=[Generator("G1", bus_id="B1", p_gen=1.0)])
        b = System(generators=[Generator("G1", bus_id="B1", p_gen=1.0)])
        a.assign_default_reactances()
        assert len(a.assumptions) == 1
        assert b.assumptions == []
