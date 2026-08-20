"""Tests for diagram data models and normalization.

Diagram dictionaries are keyed by the unified string identifiers:
``bus_positions`` by ``Bus.id`` (e.g. ``"B1"``) and ``branch_routes`` by
``Branch.id`` (e.g. ``"BR1"``).
"""

import pytest

from psforge_grid.models.diagram import (
    BranchRoute,
    BusPosition,
    DiagramData,
    DiagramLabel,
    ImportMeta,
    normalize_coordinates,
)
from psforge_grid.models.system import System

# =========================================================================
# BusPosition tests
# =========================================================================


class TestBusPosition:
    def test_basic_creation(self):
        bp = BusPosition(x=100, y=200)
        assert bp.x == 100
        assert bp.y == 200
        assert bp.points is None

    def test_with_points(self):
        bp = BusPosition(x=150, y=250, points=[(100, 250), (200, 250)])
        assert bp.points == [(100, 250), (200, 250)]


# =========================================================================
# BranchRoute tests
# =========================================================================


class TestBranchRoute:
    def test_basic_creation(self):
        br = BranchRoute(waypoints=[(0, 0), (100, 50), (200, 100)])
        assert len(br.waypoints) == 3

    def test_empty_waypoints(self):
        br = BranchRoute()
        assert br.waypoints == []


# =========================================================================
# DiagramLabel tests
# =========================================================================


class TestDiagramLabel:
    def test_bus_label(self):
        lbl = DiagramLabel(
            element_type="bus",
            element_id="B1",
            text_type="name",
            offset_x=10,
            offset_y=20,
        )
        assert lbl.element_type == "bus"
        assert lbl.element_id == "B1"
        assert lbl.visible is True
        assert lbl.angle == 0.0

    def test_branch_label(self):
        lbl = DiagramLabel(
            element_type="branch",
            element_id="BR1",
            text_type="code",
            visible=False,
        )
        assert lbl.element_id == "BR1"
        assert lbl.visible is False


# =========================================================================
# DiagramData tests
# =========================================================================


class TestDiagramData:
    def test_default_schematic(self):
        dd = DiagramData()
        assert dd.coordinate_system == "schematic"
        assert dd.crs is None
        assert dd.normalization_ref == 1920
        assert dd.bus_positions == {}
        assert dd.branch_routes == {}
        assert dd.labels == []
        assert dd.import_meta is None

    def test_geographic(self):
        dd = DiagramData(
            coordinate_system="geographic",
            crs="EPSG:4326",
            bus_positions={"B1": BusPosition(x=141, y=43)},
        )
        assert dd.coordinate_system == "geographic"
        assert dd.crs == "EPSG:4326"
        assert dd.bus_positions["B1"].x == 141

    def test_string_keyed_dicts(self):
        """bus_positions and branch_routes are keyed by element id strings."""
        dd = DiagramData(
            bus_positions={"B1": BusPosition(x=0, y=0), "B2": BusPosition(x=100, y=0)},
            branch_routes={"BR1": BranchRoute(waypoints=[(0, 0), (100, 0)])},
        )
        assert set(dd.bus_positions) == {"B1", "B2"}
        assert set(dd.branch_routes) == {"BR1"}
        assert dd.branch_routes["BR1"].waypoints == [(0, 0), (100, 0)]

    def test_system_fields(self):
        system = System()
        assert system.diagram_schematic is None
        assert system.diagram_geographic is None

        system.diagram_schematic = DiagramData(bus_positions={"B1": BusPosition(x=100, y=200)})
        assert system.diagram_schematic is not None
        assert system.diagram_schematic.bus_positions["B1"].x == 100


# =========================================================================
# normalize_coordinates tests
# =========================================================================


class TestNormalizeCoordinates:
    def test_basic_normalization(self):
        """Short edge should map to normalization_ref."""
        # 100x50 rectangle → short edge (50) maps to 1920
        raw = [(0.0, 0.0), (100.0, 0.0), (100.0, 50.0), (0.0, 50.0)]
        normalized, meta = normalize_coordinates(raw, normalization_ref=1920)

        assert meta.y_flipped is False
        assert meta.source_bbox == (0.0, 0.0, 100.0, 50.0)

        # Check short edge spans usable area (1920 * 0.9 = 1728)
        ys = [p[1] for p in normalized]
        assert min(ys) == round(1920 * 0.05)  # padding = 96
        assert max(ys) == round(1920 * 0.05 + 1920 * 0.9)  # 96 + 1728 = 1824

    def test_y_flip(self):
        """Y-flip should invert Y coordinates."""
        raw = [(0.0, 0.0), (100.0, 100.0)]
        norm_no_flip, _ = normalize_coordinates(raw, normalization_ref=1000, y_flip=False)
        norm_flipped, _ = normalize_coordinates(raw, normalization_ref=1000, y_flip=True)

        # Without flip: (0,0) → bottom-left, (100,100) → top-right
        # With flip: (0,0) → top-right (y inverted), (100,100) → bottom-left
        assert norm_no_flip[0][1] < norm_no_flip[1][1]  # y increases
        assert norm_flipped[0][1] > norm_flipped[1][1]  # y decreases (flipped)

    def test_custom_normalization_ref(self):
        """Custom normalization_ref should be respected."""
        raw = [(0.0, 0.0), (100.0, 100.0)]
        norm, _ = normalize_coordinates(raw, normalization_ref=3840)

        ys = [p[1] for p in norm]
        # Short edge should use usable area of 3840
        assert max(ys) - min(ys) == round(3840 * 0.9)

    def test_empty_raises(self):
        with pytest.raises(ValueError):
            normalize_coordinates([])

    def test_single_point(self):
        """Single point should be placed at center."""
        norm, _ = normalize_coordinates([(500.0, 500.0)], normalization_ref=1920)
        assert len(norm) == 1
        assert norm[0] == (960, 960)  # center of 1920

    def test_integer_output(self):
        """All output coordinates should be integers."""
        raw = [(0.0, 0.0), (333.0, 777.0)]
        norm, _ = normalize_coordinates(raw)
        for x, y in norm:
            assert isinstance(x, int)
            assert isinstance(y, int)

    def test_aspect_ratio_preserved(self):
        """Aspect ratio should be preserved."""
        # 200x100 rectangle → 2:1 ratio
        raw = [(0.0, 0.0), (200.0, 0.0), (200.0, 100.0), (0.0, 100.0)]
        norm, _ = normalize_coordinates(raw, normalization_ref=1000, padding_ratio=0.0)

        xs = [p[0] for p in norm]
        ys = [p[1] for p in norm]
        x_range = max(xs) - min(xs)
        y_range = max(ys) - min(ys)

        # Short edge = 1000, long edge = 2000
        assert y_range == 1000
        assert x_range == 2000


# =========================================================================
# JSON round-trip tests
# =========================================================================


class TestJsonDiagramRoundTrip:
    """Diagram data survives JSON, attached to a real network's ids.

    No supported source format carries drawing data, so the layout is built
    here: one position per bus and one route per branch of IEEE 14-bus.
    """

    @pytest.fixture
    def system_with_diagram(self, fixtures_dir):
        system = System.from_raw(fixtures_dir / "ieee14.raw")
        positions = {
            bus.id: BusPosition(x=100 * i, y=1000 - 50 * i) for i, bus in enumerate(system.buses)
        }
        positions["B1"].points = [(0, 1000), (40, 1000)]
        system.diagram_schematic = DiagramData(
            coordinate_system="schematic",
            bus_positions=positions,
            branch_routes={
                br.id: BranchRoute(
                    waypoints=[
                        (positions[br.from_bus_id].x, positions[br.from_bus_id].y),
                        (positions[br.to_bus_id].x, positions[br.to_bus_id].y),
                    ]
                )
                for br in system.branches
            },
            import_meta=ImportMeta(
                source_format="dss",
                scale=2.5,
                offset_x=10.0,
                offset_y=-20.0,
                y_flipped=True,
                source_bbox=(0.0, 0.0, 640.0, 480.0),
            ),
        )
        return system

    def test_keys_are_element_ids(self, system_with_diagram):
        """Diagram keys resolve to elements of the system through their ids."""
        diagram = system_with_diagram.diagram_schematic
        assert set(diagram.bus_positions) == set(system_with_diagram.get_bus_ids())
        assert set(diagram.branch_routes) == {br.id for br in system_with_diagram.branches}
        assert len(diagram.bus_positions) == 14
        assert len(diagram.branch_routes) == 20

    def test_round_trip(self, system_with_diagram, tmp_path):
        """Every position, route and import parameter survives write -> read."""
        path = tmp_path / "diagram.psfg.json"
        system_with_diagram.to_json(path)
        loaded = System.from_json(path)

        assert loaded.diagram_geographic is None
        assert loaded.diagram_schematic == system_with_diagram.diagram_schematic

    def test_no_diagram_round_trip(self, tmp_path):
        """System without diagram should round-trip cleanly."""
        path = tmp_path / "plain.psfg.json"
        System(name="test").to_json(path)
        loaded = System.from_json(path)
        assert loaded.diagram_schematic is None
        assert loaded.diagram_geographic is None
