"""Every format is checked the same way when it is loaded.

A caller should not need to know which parser ran to know whether ``strict``
works, or whether a report exists.
"""

from __future__ import annotations

import json
import warnings
from dataclasses import replace
from pathlib import Path

import pytest

from psforge_grid.io import _registry
from psforge_grid.io.errors import (
    DuplicateIdError,
    MalformedRecordError,
    ParseWarning,
    ValidationWarning,
)
from psforge_grid.io.factories import ParserFactory, WriterFactory
from psforge_grid.models import Branch, Bus, Generator, Load, System
from psforge_grid.models.scenario import Modification, ScenarioDefinition, ScenarioSet

FIXTURES = Path(__file__).parent / "fixtures"

MATPOWER = """function mpc = tiny
mpc.baseMVA = 100;
mpc.bus = [
 1 3 0 0 0 0 1 1.0 0 100 1 1.1 0.9;
 2 1 10 5 0 0 1 1.0 0 100 1 1.1 0.9;
];
mpc.gen = [
 1 10 0 100 -100 1.0 100 1 100 0;
];
mpc.branch = [
 1 2 0.01 0.1 0 0 0 0 0 0 1 -360 360;
 1 99 0.01 0.1 0 0 0 0 0 0 1 -360 360;
];
"""

DSS = """Clear
New Circuit.tiny basekv=115 pu=1.0 phases=3 bus1=src
New Line.l1 bus1=src bus2=mid phases=3 r1=0.1 x1=1.0 length=1
New Load.ld1 bus1=mid phases=3 kv=115 kw=1000 kvar=300
{extra}
Set VoltageBases=[115, 13.8]
CalcVoltageBases
Solve
"""


def _system(to_bus: str = "B2") -> System:
    return System(
        buses=[Bus("B1", bus_type=3, number=1), Bus("B2", bus_type=1, number=2)],
        branches=[Branch("BR1", "B1", to_bus, r_pu=0.01, x_pu=0.1)],
        generators=[Generator("G1", bus_id="B1", p_gen=0.1)],
        loads=[Load("LD1", bus_id="B2", p_load=0.1)],
    )


def _dss(tmp_path: Path, extra: str = "") -> Path:
    path = tmp_path / "tiny.dss"
    path.write_text(DSS.format(extra=extra))
    return path


class TestLoadingWarnsAboutMistakes:
    """Loading runs validate() and warns; it does not refuse or repair the data."""

    def test_raw(self, tmp_path: Path) -> None:
        path = tmp_path / "tiny.raw"
        _system().to_raw(path)
        lines = path.read_text().splitlines()
        first_bus = next(i for i, line in enumerate(lines[3:], 3) if line.strip().startswith("1,"))
        del lines[first_bus]
        path.write_text("\n".join(lines))
        with pytest.warns(ValidationWarning, match="tiny.raw: 2 mistake.*'B1' not in system"):
            System.from_raw(path)

    def test_a_missing_slack_bus_is_not_a_mistake_in_the_data(self, tmp_path: Path) -> None:
        """Only a power flow needs one, so psforge-flow checks for it."""
        path = tmp_path / "tiny.psfg.json"
        System(buses=[Bus("B1", bus_type=1)]).to_json(path)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            System.from_json(path)

    def test_matpower_keeps_the_data_even_when_strict(self, tmp_path: Path) -> None:
        path = tmp_path / "tiny.m"
        path.write_text(MATPOWER)
        with pytest.warns(ValidationWarning, match="to_bus_id 'B99' not in system"):
            system = System.from_matpower(path, strict=True)
        assert [b.to_bus_id for b in system.branches] == ["B2", "B99"]

    def test_the_parse_report_is_about_the_file_only(self, tmp_path: Path) -> None:
        """The system can be repaired later; the report would keep the old finding."""
        path = tmp_path / "tiny.psfg.json"
        _system(to_bus="B99").to_json(path)
        with pytest.warns(ValidationWarning):
            system = System.from_json(path)
        assert system.parse_report is not None
        assert system.parse_report.is_clean

    def test_many_mistakes_make_one_short_warning(self, tmp_path: Path) -> None:
        system = _system()
        system = replace(
            system, loads=[Load(f"LD{n}", bus_id="B99", p_load=0.1) for n in range(1, 51)]
        )
        path = tmp_path / "tiny.psfg.json"
        system.to_json(path)
        with pytest.warns(ValidationWarning) as caught:
            System.from_json(path)
        assert len(caught) == 1
        assert "50 mistake(s)" in str(caught[0].message)
        assert "and 47 more" in str(caught[0].message)

    @pytest.mark.parametrize(
        "name", ["ieee14.raw", "39bus.raw", "pglib_opf_case118_ieee.m", "ieee14.psfg.json"]
    )
    def test_sound_files_stay_silent(self, name: str) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            System.from_file(FIXTURES / name)

    @pytest.mark.parametrize("method", ["from_file", "from_raw"])
    def test_a_warning_points_at_the_calling_line(self, tmp_path: Path, method: str) -> None:
        path = tmp_path / "tiny.raw"
        _system().to_raw(path)
        header, rest = path.read_text().split("\n", 1)
        path.write_text(",".join(header.split(",")[:2]) + "\n" + rest)  # no REV: warns
        with pytest.warns(ParseWarning) as caught:
            getattr(System, method)(path)
        assert caught[0].filename == __file__


class TestDuplicatesAreRefused:
    """References to a duplicate are ambiguous, so no System can be returned."""

    def test_raw_bus_number(self, tmp_path: Path) -> None:
        lines = (FIXTURES / "ieee14.raw").read_text().splitlines()
        at = next(i for i, line in enumerate(lines[3:], 3) if line.strip().startswith("2,"))
        lines.insert(at + 1, lines[at])
        path = tmp_path / "twice.raw"
        path.write_text("\n".join(lines))
        expected = f"bus number 2 is used by two bus records, on lines {at + 1} and {at + 2}"
        with pytest.raises(DuplicateIdError, match=expected) as caught:
            System.from_raw(path)
        assert caught.value.filepath == str(path)
        assert caught.value.line_no == at + 2

    def test_matpower_bus_number(self, tmp_path: Path) -> None:
        path = tmp_path / "twice.m"
        path.write_text(MATPOWER.replace(" 2 1 10 5", " 1 1 10 5"))
        with pytest.raises(DuplicateIdError, match="bus number 1 .* on lines 4 and 5"):
            System.from_matpower(path)

    @pytest.mark.parametrize(
        ("extra", "places"),
        [
            (Branch("BR1", "B1", "B2", r_pu=0.0, x_pu=0.2), "branches.0. and branches.1."),
            (Branch("G1", "B1", "B2", r_pu=0.0, x_pu=0.2), "branches.1. and generators.0."),
        ],
    )
    def test_json_id(self, tmp_path: Path, extra: Branch, places: str) -> None:
        path = tmp_path / "twice.psfg.json"
        system = _system()
        system = replace(system, branches=[*system.branches, extra])
        system.to_json(path)
        with pytest.raises(DuplicateIdError, match=f"id '{extra.id}' is used by both {places}"):
            System.from_json(path)

    def test_json_v1_bus_number(self, tmp_path: Path) -> None:
        path = tmp_path / "v1.psfg.json"
        document = {
            "metadata": {"format": "psforge-grid", "version": "1.0"},
            "system": {"base_mva": 100.0},
            "buses": [{"bus_id": 5, "bus_type": 3}, {"bus_id": 5, "bus_type": 1}],
        }
        path.write_text(json.dumps(document))
        with pytest.raises(DuplicateIdError, match=r"bus number 5 .*buses\[0\] and buses\[1\]"):
            System.from_json(path)

    def test_file_with_one_unreadable_copy_still_loads(self, tmp_path: Path) -> None:
        """Only elements that could be read count: the skipped one is announced."""
        path = tmp_path / "tiny.psfg.json"
        _system().to_json(path)
        data = json.loads(path.read_text())
        data["branches"].append({"id": "BR1", "no_such_field": 1})
        path.write_text(json.dumps(data))
        with pytest.warns(ParseWarning, match="no_such_field"):
            system = System.from_json(path)
        assert [b.id for b in system.branches] == ["BR1"]


class TestSkippedRecordsAreAnnounced:
    """A lost load breaks no reference, so only the loader can notice it."""

    def test_raw_load(self, tmp_path: Path) -> None:
        path = tmp_path / "tiny.raw"
        _system().to_raw(path)
        lines = path.read_text().splitlines()
        row = next(i for i, x in enumerate(lines) if "BEGIN LOAD DATA" in x.upper()) + 1
        lines[row] = "oops" + lines[row]
        path.write_text("\n".join(lines) + "\n")

        with pytest.warns(ParseWarning, match=r"1 record\(s\) could not be read.*LOAD DATA"):
            system = System.from_raw(path)
        assert system.loads == ()
        assert system.validate() == []

    def test_matpower(self, tmp_path: Path) -> None:
        path = tmp_path / "tiny.m"
        path.write_text(MATPOWER.replace(" 1 2 0.01", " 1 2 oops"))
        with pytest.warns(ParseWarning, match=r"1 row\(s\) could not be read.*'oops'"):
            System.from_matpower(path)

    def test_many_skipped_records_make_one_short_warning(self, tmp_path: Path) -> None:
        system = _system()
        system = replace(
            system, loads=[Load(f"LD{n}", bus_id="B2", p_load=0.1) for n in range(1, 51)]
        )
        path = tmp_path / "tiny.psfg.json"
        system.to_json(path)
        data = json.loads(path.read_text())
        for load in data["loads"]:
            load["p_load"] = None
            load["bogus"] = 1
        path.write_text(json.dumps(data))
        with pytest.warns(ParseWarning) as caught:
            loaded = System.from_json(path)
        assert loaded.loads == ()
        assert len(caught) == 1
        assert "50 element(s)" in str(caught[0].message)
        assert "and 47 more" in str(caught[0].message)


class TestStrictReachesEveryFormat:
    def test_from_file_passes_strict_on(self, tmp_path: Path) -> None:
        path = tmp_path / "tiny.m"
        path.write_text(MATPOWER.replace(" 1 2 0.01", " 1 2 oops"))
        with pytest.warns(ParseWarning):
            assert len(System.from_file(path).branches) == 1
        with pytest.raises(MalformedRecordError):
            System.from_file(path, strict=True)

    def test_dss_accepts_strict(self, tmp_path: Path) -> None:
        system = System.from_dss(_dss(tmp_path), strict=True)
        assert len(system.buses) == 2

    def test_dss_strict_raises_when_an_element_is_skipped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from psforge_grid.io.dss_parser import DSSParser

        original = DSSParser._get_bus_id

        def lose_mid(self: DSSParser, bus_name: str, known: dict[str, str]) -> str | None:
            return None if bus_name.startswith("mid") else original(self, bus_name, known)

        monkeypatch.setattr(DSSParser, "_get_bus_id", lose_mid)
        report = System.from_dss(_dss(tmp_path)).parse_report
        assert report is not None
        assert [s.section for s in report.skipped] == ["Line.l1", "Load.ld1"]
        with pytest.raises(MalformedRecordError, match=r"Line\.l1"):
            System.from_dss(_dss(tmp_path), strict=True)

    def test_a_plugin_without_strict_works_until_it_is_asked_for(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class OldParser:
            supported_extensions = ["old"]
            format_name = "old"

            def parse(self, filepath: str | Path) -> System:  # noqa: ARG002
                return System(name="old")

        registry = _registry._FormatRegistry("parser")
        registry.register("old", OldParser, ["old"])
        monkeypatch.setattr("psforge_grid.io.factories.PARSERS", registry)

        assert System.from_file(tmp_path / "a.old").name == "old"
        with pytest.raises(ValueError, match="does not support strict"):
            System.from_file(tmp_path / "a.old", strict=True)


class TestDssReport:
    def test_counts_what_was_read(self, tmp_path: Path) -> None:
        report = System.from_dss(_dss(tmp_path)).parse_report
        assert report is not None
        assert report.format == "dss"
        assert report.is_clean
        # 2 buses, 1 line, 1 load, and the source as swing generator
        assert report.records_read == 5

    def test_names_what_is_not_read(self, tmp_path: Path) -> None:
        extra = (
            "New PVSystem.pv1 bus1=mid phases=3 kv=115 kva=500 pmpp=400\n"
            "New Transformer.t3 windings=3 phases=3 buses=(src, lv, tert) "
            "kvs=(115, 13.8, 13.8) kvas=(1000, 1000, 1000)\n"
            "New Vsource.second bus1=mid basekv=115"
        )
        with pytest.warns(ParseWarning):
            report = System.from_dss(_dss(tmp_path, extra)).parse_report
        assert report is not None
        text = "\n".join(report.warnings)
        assert "PVSystem: 1 element(s)" in text
        assert "Transformer.t3 has 3 windings" in text
        assert "only the first of 2" in text


class TestScenarioValuesAreChecked:
    @staticmethod
    def _resolve(target: str, values: dict[str, object]) -> dict[str, System]:
        modification = Modification(target=target, match={}, set_values=values)
        scenario = ScenarioDefinition(name="S1", modifications=[modification])
        return ScenarioSet(base=_system(), scenarios=[scenario]).resolve()

    @pytest.mark.parametrize(
        ("target", "values", "reason"),
        [
            ("branches", {"status": 7}, "Invalid status"),
            ("branches", {"tap_ratio": 0.0}, "tap_ratio cannot be zero"),
            ("buses", {"bus_type": 9}, "Invalid bus_type"),
            ("generators", {"id": "G 1"}, "G 1"),
        ],
    )
    def test_a_value_the_element_rejects_is_rejected(
        self, target: str, values: dict[str, object], reason: str
    ) -> None:
        with pytest.raises(ValueError, match=reason) as caught:
            self._resolve(target, values)
        assert "Scenario 'S1'" in str(caught.value)

    def test_values_are_applied_together(self) -> None:
        systems = self._resolve("branches", {"status": 0, "tap_ratio": 1.05})
        branch = systems["S1"].branches[0]
        assert (branch.status, branch.tap_ratio) == (0, 1.05)
        assert systems["base"].branches[0].status == 1


class TestScenarioBaseCaseFormats:
    @pytest.mark.parametrize("name", ["case.raw", "case.m", "case.dss", "case.psfg.json"])
    def test_any_supported_format(self, tmp_path: Path, name: str) -> None:
        _system().to_file(tmp_path / name)
        assert self._load(tmp_path, name).base.num_buses == 2

    def test_plain_json_still_works(self, tmp_path: Path) -> None:
        _system().to_json(tmp_path / "case.json")
        assert self._load(tmp_path, "case.json").base.num_buses == 2

    @staticmethod
    def _load(folder: Path, base_case: str) -> ScenarioSet:
        path = folder / "scenarios.psfg.json"
        metadata = {"format": "psforge-grid-scenario", "version": "1.0"}
        data = {"metadata": metadata, "base_case": base_case, "scenarios": []}
        path.write_text(json.dumps(data))
        return ScenarioSet.from_json(path)


class TestOneRouteThroughTheFactory:
    @pytest.mark.parametrize("fmt", ["raw", "matpower", "dss", "json"])
    def test_every_method_asks_the_factory(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fmt: str
    ) -> None:
        asked: list[tuple[str, str]] = []
        for factory, side in ((ParserFactory, "read"), (WriterFactory, "write")):
            original = factory.create

            def create(name: str = "raw", _o=original, _s=side, **options: object) -> object:
                asked.append((_s, name))
                return _o(name, **options)

            monkeypatch.setattr(factory, "create", staticmethod(create))
        path = tmp_path / "case.any"
        getattr(_system(), f"to_{fmt}")(path)
        getattr(System, f"from_{fmt}")(path)
        assert asked == [("write", fmt), ("read", fmt)]

    def test_to_json_keeps_its_option(self, tmp_path: Path) -> None:
        path = tmp_path / "full.psfg.json"
        _system().to_json(path, omit_none=False)
        assert json.loads(path.read_text())["buses"][0]["order"] is None
