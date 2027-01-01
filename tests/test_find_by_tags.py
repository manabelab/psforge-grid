"""Tests for System.find_by_tags()."""

import pytest

from psforge_grid.models import (
    Branch,
    Bus,
    Generator,
    GeneratorCost,
    Load,
    Shunt,
    System,
)


@pytest.fixture
def system() -> System:
    """Two areas, tagged on the buses only, with one tie line (BR2)."""
    return System(
        buses=[
            Bus("B1", bus_type=3, tags=["area:kansai", "kv:500"]),
            Bus("B2", bus_type=1, tags=["area:kansai", "kv:275"]),
            Bus("B3", bus_type=1, tags=["area:kyushu", "kv:500"]),
            Bus("B4", bus_type=1, tags=["area:kansai2"]),
        ],
        branches=[
            Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1),
            Branch("BR2", "B2", "B3", r_pu=0.01, x_pu=0.1),
            Branch("BR3", "B3", "B4", r_pu=0.01, x_pu=0.1),
        ],
        generators=[
            Generator("G1", bus_id="B1", p_gen=1.0, tags=["fuel:lng"]),
            Generator("G2", bus_id="B3", p_gen=1.0),
        ],
        loads=[
            Load("LD1", bus_id="B1", p_load=0.5),
            Load("LD2", bus_id="B2", p_load=0.25, status=0, tags=["type:factory"]),
            Load("LD3", bus_id="B3", p_load=2.0),
        ],
        shunts=[Shunt("SH1", bus_id="B2", b_pu=0.1)],
        generator_costs=[
            GeneratorCost("GC1", generator_id="G1", model=2, coefficients=[1.0, 0.0]),
            GeneratorCost("GC2", generator_id="G2", model=2, coefficients=[1.0, 0.0]),
        ],
    )


def _ids(elements) -> list[str]:
    return [element.id for element in elements]


def test_finds_every_type_through_the_bus_in_elements_order(system):
    expected = ["B1", "B2", "BR1", "BR2", "G1", "LD1", "LD2", "SH1", "GC1"]
    assert _ids(system.find_by_tags("area:kansai")) == expected


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        (Bus, ["B1", "B2"]),
        (Branch, ["BR1", "BR2"]),
        (Generator, ["G1"]),
        (Load, ["LD1", "LD2"]),
        (Shunt, ["SH1"]),
        (GeneratorCost, ["GC1"]),
    ],
)
def test_kind_selects_one_type(system, kind, expected):
    assert _ids(system.find_by_tags("area:kansai", kind=kind)) == expected


def test_load_of_an_area_adds_up_to_the_known_total(system):
    loads = system.find_by_tags("area:kansai", kind=Load)
    assert sum(load.p_load for load in loads) == pytest.approx(0.75)


def test_all_tags_are_needed(system):
    assert _ids(system.find_by_tags("area:kansai", "kv:500", kind=Bus)) == ["B1"]


def test_own_tags_and_bus_tags_are_combined(system):
    assert _ids(system.find_by_tags("area:kansai", "type:factory")) == ["LD2"]
    assert system.find_by_tags("area:kyushu", "type:factory") == []


def test_tags_of_an_element_do_not_reach_its_bus(system):
    assert _ids(system.find_by_tags("fuel:lng")) == ["G1", "GC1"]


def test_tags_match_as_whole_strings(system):
    assert _ids(system.find_by_tags("area:kansai2")) == ["B4", "BR3"]
    assert system.find_by_tags("area:kan") == []
    assert system.find_by_tags("area:") == []
    assert system.find_by_tags("AREA:kansai") == []


def test_tie_line_is_found_for_both_areas_and_by_both_tags(system):
    assert "BR2" in _ids(system.find_by_tags("area:kansai", kind=Branch))
    assert "BR2" in _ids(system.find_by_tags("area:kyushu", kind=Branch))
    assert _ids(system.find_by_tags("area:kansai", "area:kyushu")) == ["BR2"]


def test_nothing_found_is_an_empty_list(system):
    assert system.find_by_tags("area:tohoku") == []
    assert System().find_by_tags("area:kansai") == []


def test_follows_a_changed_bus_tag(system):
    system.update("B1", tags=["area:kyushu"])
    assert _ids(system.find_by_tags("area:kyushu", kind=Load)) == ["LD1", "LD3"]


def test_reference_to_a_missing_bus_is_ignored():
    system = System(loads=[Load("LD1", bus_id="B9", p_load=0.1, tags=["type:factory"])])
    assert _ids(system.find_by_tags("type:factory")) == ["LD1"]


def test_wrong_arguments_are_refused(system):
    with pytest.raises(ValueError, match="at least one tag"):
        system.find_by_tags()
    with pytest.raises(TypeError, match="not a string"):
        system.find_by_tags(["area:kansai"])
    for kind in ("Load", int):
        with pytest.raises(TypeError, match="not an element class"):
            system.find_by_tags("area:kansai", kind=kind)
