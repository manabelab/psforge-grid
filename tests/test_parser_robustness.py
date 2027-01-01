"""Tests for what the parsers do with input they cannot read.

A parser that quietly returns an empty or partial ``System`` is worse than one
that fails: the caller -- an LLM above all -- analyses the result as if it were
the real grid. These tests pin the behaviour that replaced it.

The RAW files here are written inline rather than committed as fixtures: each
one is a few lines long and exists to exercise one specific defect.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from psforge_grid.io.errors import (
    FileFormatError,
    MalformedRecordError,
    ParseError,
    ParseWarning,
    UnsupportedVersionError,
)
from psforge_grid.io.parse_report import ParseReport, SkippedRecord
from psforge_grid.io.raw_parser import _split_fields
from psforge_grid.models.system import System

FIXTURES = Path(__file__).parent / "fixtures"

# A minimal but complete v33 case: two buses, one load, one generator, one line.
# Fields are separated by blanks, which PSS/E permits and which used to make the
# parser return an empty System without raising.
BLANK_DELIMITED_RAW = """\
0    100.00 33      0      0        60.000000000 / BLANK DELIMITED CASE
Title line one
Title line two
     1 'Bus 1'      230.00      3      1      1      1         1.06000000  0.0  1.1  0.9
     2 'Bus 2'      230.00      1      1      1      1         1.00000000  0.0  1.1  0.9
0 / END OF BUS DATA
     2 '1'      1      1      1        21.700000000        12.700000000
0 / END OF LOAD DATA
0 / END OF FIXED SHUNT DATA
     1 '1'    40.000    10.000   50.0  -50.0  1.06000  0  100.0 0 0 0 0 1.0 1
0 / END OF GENERATOR DATA
     1      2 '1'   0.01938   0.05917   0.05280  100.0  0.0  0.0  0.0 0.0 0.0 0.0 1
0 / END OF BRANCH DATA
"""


def _write(tmp_path: Path, name: str, content: str) -> Path:
    """Write ``content`` to ``tmp_path/name`` and return the path."""
    path = tmp_path / name
    path.write_text(content)
    return path


class TestFieldSplitting:
    """PSS/E separates fields by commas, blanks, or a mix of the two."""

    def test_comma_delimited(self) -> None:
        assert _split_fields("1,'Bus 1  ', 138.0,3") == ["1", "Bus 1", "138.0", "3"]

    def test_blank_delimited(self) -> None:
        assert _split_fields("  1 'Bus 1'  230.00  3") == ["1", "Bus 1", "230.00", "3"]

    def test_mixed_delimiters(self) -> None:
        """The case header of a real file: blanks and commas in one record."""
        assert _split_fields("0     100.00  33 , 0, 0, 60.00") == [
            "0",
            "100.00",
            "33",
            "0",
            "0",
            "60.00",
        ]

    def test_consecutive_commas_mark_an_omitted_field(self) -> None:
        assert _split_fields("1,,3") == ["1", "", "3"]

    def test_quoted_text_keeps_its_commas_and_blanks(self) -> None:
        assert _split_fields("1,'Bus, two  ',3") == ["1", "Bus, two", "3"]


class TestRefusedFiles:
    """Files that cannot be read at all raise instead of returning an empty System."""

    def test_empty_file(self, tmp_path: Path) -> None:
        with pytest.raises(FileFormatError):
            System.from_raw(_write(tmp_path, "empty.raw", ""))

    def test_content_of_another_format(self, tmp_path: Path) -> None:
        with pytest.raises(FileFormatError):
            System.from_raw(_write(tmp_path, "alien.raw", "function mpc = case14\nmpc.bus = [\n"))

    def test_change_case_is_refused_by_name(self, tmp_path: Path) -> None:
        """IC=1 means 'apply to an existing case', not 'here is a base case'."""
        content = BLANK_DELIMITED_RAW.replace("0    100.00 33", "1    100.00 33", 1)
        with pytest.raises(FileFormatError, match="IC=1"):
            System.from_raw(_write(tmp_path, "change.raw", content))

    def test_unsupported_revision_is_refused_rather_than_half_read(self, tmp_path: Path) -> None:
        content = BLANK_DELIMITED_RAW.replace("0    100.00 33", "0    100.00 35", 1)
        with pytest.raises(UnsupportedVersionError, match="35"):
            System.from_raw(_write(tmp_path, "rev35.raw", content))

    def test_zero_base_mva_is_refused(self, tmp_path: Path) -> None:
        """A zero system base used to surface as ZeroDivisionError from inside."""
        content = BLANK_DELIMITED_RAW.replace("0    100.00 33", "0      0.00 33", 1)
        with pytest.raises(FileFormatError, match="SBASE"):
            System.from_raw(_write(tmp_path, "zerobase.raw", content))

    def test_every_refusal_is_a_parse_error(self, tmp_path: Path) -> None:
        """Callers can catch one family regardless of what was wrong."""
        with pytest.raises(ParseError):
            System.from_raw(_write(tmp_path, "empty.raw", ""))


class TestBlankDelimitedFiles:
    """Blank-separated records used to yield an empty System with no exception."""

    def test_all_blocks_are_read(self, tmp_path: Path) -> None:
        system = System.from_raw(_write(tmp_path, "blank.raw", BLANK_DELIMITED_RAW))
        assert len(system.buses) == 2
        assert len(system.loads) == 1
        assert len(system.generators) == 1
        assert len(system.branches) == 1

    def test_values_survive_blank_delimiting(self, tmp_path: Path) -> None:
        system = System.from_raw(_write(tmp_path, "blank.raw", BLANK_DELIMITED_RAW))
        slack = next(bus for bus in system.buses if bus.number == 1)
        assert slack.bus_type == 3
        assert slack.base_kv == pytest.approx(230.0)
        assert slack.v_magnitude == pytest.approx(1.06)
        assert system.loads[0].p_load == pytest.approx(21.7 / 100.0)

    def test_report_is_clean(self, tmp_path: Path) -> None:
        system = System.from_raw(_write(tmp_path, "blank.raw", BLANK_DELIMITED_RAW))
        assert system.parse_report is not None
        assert system.parse_report.is_clean
        assert system.parse_report.records_read == 5


class TestTruncatedRecords:
    """A record missing the fields that define the element is not invented."""

    @staticmethod
    def _ieee14_with_truncated_bus2(tmp_path: Path) -> Path:
        lines = (FIXTURES / "ieee14.raw").read_text().splitlines()
        index = next(i for i, line in enumerate(lines) if line.strip().startswith("2,"))
        lines[index] = ",".join(lines[index].split(",")[:3])
        return _write(tmp_path, "truncated.raw", "\n".join(lines) + "\n")

    def test_truncated_bus_is_not_fabricated(self, tmp_path: Path) -> None:
        """Bus 2 of ieee14 is a PV bus (IDE=2).

        Truncating its record before IDE used to produce a PQ bus -- a
        different element, created without a word. It must be skipped instead.
        """
        system = System.from_raw(self._ieee14_with_truncated_bus2(tmp_path))
        assert not any(bus.number == 2 for bus in system.buses)
        assert system.get_bus("B2") is None
        assert len(system.buses) == 13

    def test_truncated_bus_is_reported_with_line_and_reason(self, tmp_path: Path) -> None:
        system = System.from_raw(self._ieee14_with_truncated_bus2(tmp_path))
        assert system.parse_report is not None
        assert system.parse_report.skipped_count == 1
        skipped = system.parse_report.skipped[0]
        assert skipped.section == "BUS DATA"
        assert "IDE" in skipped.reason
        assert skipped.line_no == 5

    def test_strict_mode_raises_on_the_same_file(self, tmp_path: Path) -> None:
        path = self._ieee14_with_truncated_bus2(tmp_path)
        with pytest.raises(MalformedRecordError, match="IDE"):
            System.from_raw(path, strict=True)


class TestReportOnGoodFiles:
    """A file that reads cleanly still carries a report."""

    def test_ieee14_reports_no_skips(self) -> None:
        system = System.from_raw(FIXTURES / "ieee14.raw")
        assert system.parse_report is not None
        assert system.parse_report.is_clean
        assert (
            system.parse_report.records_read == 51
        )  # 14 buses + 11 loads + 1 shunt + 5 gens + 20 branches

    def test_system_built_in_memory_has_no_report(self) -> None:
        assert System().parse_report is None


class TestParseReport:
    """The report renders for a reader who sees only its headline."""

    def test_totals_come_first(self) -> None:
        report = ParseReport(
            format="raw",
            records_read=10,
            skipped=(SkippedRecord(7, "BUS DATA", "missing required field IDE", "2,'Bus 2'"),),
        )
        assert report.to_description().splitlines()[0] == "raw: 10 records read, 1 skipped"
        assert not report.is_clean

    def test_long_source_lines_are_truncated(self) -> None:
        record = SkippedRecord(1, "BUS DATA", "reason", "x" * 500)
        assert len(record.raw_line) == 203
        assert record.raw_line.endswith("...")


# A minimal MATPOWER case, used to corrupt one row at a time.
MATPOWER_CASE = """\
function mpc = tiny
mpc.version = '2';
mpc.baseMVA = 100.0;
mpc.bus = [
\t1\t3\t0.0\t0.0\t0.0\t0.0\t1\t1.0\t0.0\t230.0\t1\t1.1\t0.9;
\t2\t1\t21.7\t12.7\t0.0\t0.0\t1\t1.0\t0.0\t230.0\t1\t1.1\t0.9;
];
mpc.gen = [
\t1\t40.0\t10.0\t50.0\t-50.0\t1.0\t100.0\t1\t100.0\t0.0;
];
mpc.branch = [
\t1\t2\t0.01938\t0.05917\t0.0528\t100.0\t0.0\t0.0\t0.0\t0.0\t1\t-360.0\t360.0;
];
"""

PSFG_JSON = """\
{
  "metadata": {"format": "psforge-grid", "version": "1.0"},
  "system": {"name": "tiny", "base_mva": 100.0},
  "buses": [
    {"bus_id": 1, "bus_type": 3, "base_kv": 230.0},
    {"bus_id": 2, "bus_type": 1, "base_kv": 230.0, "no_such_field": 1}
  ]
}
"""


class TestOtherFormatsRefuseBadFiles:
    """Every format reports failure the same way, whatever the format."""

    @pytest.mark.parametrize(
        ("suffix", "loader"),
        [
            (".raw", System.from_raw),
            (".m", System.from_matpower),
            (".psfg.json", System.from_json),
        ],
    )
    def test_empty_file(self, tmp_path: Path, suffix: str, loader) -> None:  # noqa: ANN001
        with pytest.raises(ParseError):
            loader(_write(tmp_path, f"empty{suffix}", ""))

    @pytest.mark.parametrize(
        ("suffix", "loader"),
        [
            (".raw", System.from_raw),
            (".m", System.from_matpower),
            (".psfg.json", System.from_json),
        ],
    )
    def test_content_of_another_format(self, tmp_path: Path, suffix: str, loader) -> None:  # noqa: ANN001
        content = (FIXTURES / "ieee14.raw").read_text() if suffix != ".raw" else MATPOWER_CASE
        with pytest.raises(ParseError):
            loader(_write(tmp_path, f"alien{suffix}", content))


class TestMatpowerRowsAreReported:
    """A short MATPOWER row used to disappear between two element counts."""

    def test_short_row_is_skipped_and_reported(self, tmp_path: Path) -> None:
        broken = MATPOWER_CASE.replace(
            "\t2\t1\t21.7\t12.7\t0.0\t0.0\t1\t1.0\t0.0\t230.0\t1\t1.1\t0.9;", "\t2\t1\t21.7;"
        )
        system = System.from_matpower(_write(tmp_path, "broken.m", broken))
        assert len(system.buses) == 1
        assert system.parse_report is not None
        assert system.parse_report.skipped_count == 1
        assert system.parse_report.skipped[0].section == "bus"
        assert "13 columns" in system.parse_report.skipped[0].reason

    def test_non_numeric_column_is_skipped_and_reported(self, tmp_path: Path) -> None:
        broken = MATPOWER_CASE.replace("\t2\t1\t21.7\t", "\t2\tBROKEN\t21.7\t")
        system = System.from_matpower(_write(tmp_path, "broken.m", broken))
        assert len(system.buses) == 1
        report = system.parse_report
        assert report is not None
        assert "not a number" in report.skipped[0].reason

    def test_clean_case_reports_clean(self, tmp_path: Path) -> None:
        system = System.from_matpower(_write(tmp_path, "tiny.m", MATPOWER_CASE))
        assert system.parse_report is not None
        assert system.parse_report.is_clean
        assert system.parse_report.records_read == 4  # 2 buses + 1 gen + 1 branch

    def test_strict_raises(self, tmp_path: Path) -> None:
        broken = MATPOWER_CASE.replace("\t2\t1\t21.7\t", "\t2\tBROKEN\t21.7\t")
        with pytest.raises(MalformedRecordError):
            System.from_matpower(_write(tmp_path, "broken.m", broken), strict=True)


class TestJsonElementsAreReported:
    """A JSON element whose fields do not match the model is named, not dropped."""

    def test_unknown_field_is_reported_by_position(self, tmp_path: Path) -> None:
        system = System.from_json(_write(tmp_path, "tiny.psfg.json", PSFG_JSON))
        assert len(system.buses) == 1
        assert system.parse_report is not None
        assert system.parse_report.skipped[0].section == "buses[1]"

    def test_invalid_json_names_the_line(self, tmp_path: Path) -> None:
        with pytest.raises(FileFormatError, match="not valid JSON"):
            System.from_json(_write(tmp_path, "bad.psfg.json", "{\n  'not': json,\n}"))


class TestOpenDssLeavesTheWorkingDirectoryAlone:
    """OpenDSS's Compile changes the process working directory; the parser restores it."""

    def test_working_directory_is_preserved(self, tmp_path: Path) -> None:
        import os

        dss_path = tmp_path / "ieee14.dss"
        System.from_raw(FIXTURES / "ieee14.raw").to_dss(dss_path)

        before = os.getcwd()
        System.from_dss(dss_path)
        assert os.getcwd() == before


class TestSkippedRecordsReachTheLlmContext:
    """What the parser could not read must survive into the LLM-facing output."""

    def test_context_names_the_missing_records(self, tmp_path: Path) -> None:
        lines = (FIXTURES / "ieee14.raw").read_text().splitlines()
        index = next(i for i, line in enumerate(lines) if line.strip().startswith("2,"))
        lines[index] = ",".join(lines[index].split(",")[:3])
        system = System.from_raw(_write(tmp_path, "t.raw", "\n".join(lines) + "\n"))

        context = system.to_llm_context()
        assert "Records Not Read:" in context
        assert "1 record(s)" in context
        assert "BUS DATA" in context

    def test_clean_file_adds_no_section(self) -> None:
        context = System.from_raw(FIXTURES / "ieee14.raw").to_llm_context()
        assert "Records Not Read" not in context


class TestThirdPartyRawIsReadable:
    """psforge must read RAW files other tools wrote, not only its own output.

    ``39bus.raw`` was written by PSS/E 34.8 itself and is the only v34 file in
    the fixtures. Generating a file with psforge's own writer cannot stand in
    for it: the writer produces none of the dialect variations that real files
    carry, so a suite built only on generated input proves nothing about them.
    See ``tests/fixtures/NOTICE.md`` for its terms.
    """

    THIRD_PARTY_V34 = FIXTURES / "39bus.raw"

    def test_reads_without_skipping_anything(self) -> None:
        system = System.from_raw(self.THIRD_PARTY_V34)
        assert system.parse_report is not None
        assert system.parse_report.is_clean, system.parse_report.to_description()
        assert system.parse_report.records_read == 116

    def test_element_counts(self) -> None:
        system = System.from_raw(self.THIRD_PARTY_V34)
        assert len(system.buses) == 39
        assert len(system.generators) == 10
        assert len(system.loads) == 19
        assert len(system.branches) == 46
        assert len(system.shunts) == 2

    def test_lines_with_blank_names_are_in_service(self) -> None:
        """Every line here has STAT=1 and a blank NAME.

        The blank used to pass for a v33 record, whose STAT column holds a
        rating in v34: all 34 lines came back out of service, with a clean
        report.
        """
        system = System.from_raw(self.THIRD_PARTY_V34)
        assert [branch.status for branch in system.branches] == [1] * 46
        # RATE1..RATE3 are 0, 0, 1 on every line; 0 means "no rating given"
        lines = [branch for branch in system.branches if not branch.is_xfmr]
        assert {(ln.rate_a, ln.rate_b, ln.rate_c) for ln in lines} == {(None, None, 1.0)}

    @pytest.mark.parametrize("header_rev", [" 34,", "   ,"])
    @pytest.mark.parametrize("name", ["", "L1", "101"])
    def test_v34_status_is_read_whatever_the_name(
        self, tmp_path: Path, header_rev: str, name: str
    ) -> None:
        """STAT comes from the v34 column for a blank, textual or numeric NAME."""
        lines = self.THIRD_PARTY_V34.read_text().splitlines()
        header = next(i for i, line in enumerate(lines) if line.startswith("0,"))
        lines[header] = lines[header].replace(" 34,", header_rev, 1)
        first = next(i for i, line in enumerate(lines) if "BEGIN BRANCH DATA" in line) + 2
        for offset, stat in enumerate(("0", "1")):
            parts = lines[first + offset].split(",")
            parts[6], parts[23] = f"'{name}'", stat
            # Owner fields are optional in v33 and v34; real files often carry them
            parts += ["1", "1.0"]
            lines[first + offset] = ",".join(parts)
        system = System.from_raw(_write(tmp_path, "named.raw", "\n".join(lines) + "\n"))
        assert [branch.status for branch in system.branches[:2]] == [0, 1]

    def test_bus_types(self) -> None:
        system = System.from_raw(self.THIRD_PARTY_V34)
        assert [bus.number for bus in system.get_slack_buses()] == [39]
        assert len(system.get_pv_buses()) == 9
        assert len(system.get_pq_buses()) == 29

    def test_transformers_are_separated_from_lines(self) -> None:
        system = System.from_raw(self.THIRD_PARTY_V34)
        transformers = [branch for branch in system.branches if branch.is_transformer]
        assert len(transformers) == 12
        assert len(system.branches) - len(transformers) == 34

    def test_system_wide_block_is_not_read_as_buses(self) -> None:
        """v34 puts a SYSTEM-WIDE DATA block between the header and the buses.

        Those records (GENERAL, GAUSS, NEWTON, ADJUST, TYSL, RATING x12) used to
        land in the bus block, where they were dropped without trace. Reading
        them as buses would also inflate the bus count.
        """
        system = System.from_raw(self.THIRD_PARTY_V34)
        assert len(system.buses) == 39
        report = system.parse_report
        assert report is not None
        assert not any("GENERAL" in record.raw_line for record in report.skipped)

    def test_generation_covers_load(self) -> None:
        """A sanity check on magnitudes: ~6.15 GW of load in this model."""
        system = System.from_raw(self.THIRD_PARTY_V34)
        p_load = sum(load.p_load for load in system.loads) * system.base_mva
        p_gen = sum(gen.p_gen for gen in system.generators) * system.base_mva
        assert p_load == pytest.approx(6150.5, rel=1e-4)
        assert p_gen > p_load


class TestUnsupportedRawContentWarns:
    """Data that is read past must be named, because the result looks plausible."""

    @staticmethod
    def _ieee14() -> tuple[list[str], int]:
        """Lines of ieee14.raw, and the index of its first transformer record."""
        lines = (FIXTURES / "ieee14.raw").read_text().splitlines()
        return lines, next(i for i, x in enumerate(lines) if "BEGIN TRANSFORMER" in x) + 1

    @staticmethod
    def _set(lines: list[str], index: int, field: int, value: str) -> None:
        fields = lines[index].split(",")
        fields[field] = value
        lines[index] = ",".join(fields)

    @staticmethod
    def _read(tmp_path: Path, lines: list[str]) -> tuple[System, str]:
        """Read ``lines``, expecting exactly one warning, and return its text."""
        path = _write(tmp_path, "t.raw", "\n".join(lines) + "\n")
        with pytest.warns(ParseWarning) as caught:
            system = System.from_raw(path)
        assert system.parse_report is not None
        (message,) = system.parse_report.warnings
        assert [str(w.message) for w in caught] == [f"t.raw: {message}"]
        return system, message

    @pytest.mark.parametrize(
        ("block", "values", "text"),
        [
            ("LOAD", {7: "25.0"}, "constant-current or constant-admittance part"),
            ("LOAD", {10: "-3.0"}, "constant-current or constant-admittance part"),
            ("GENERATOR", {7: "5"}, "control the voltage of another bus (IREG)"),
            ("BRANCH", {12: "0.02"}, "shunt at a line end (GI, BI, GJ, BJ)"),
        ],
    )
    def test_ignored_fields(
        self, tmp_path: Path, block: str, values: dict[int, str], text: str
    ) -> None:
        lines, _ = self._ieee14()
        first = next(i for i, x in enumerate(lines) if f"BEGIN {block} DATA" in x) + 1
        for index in (first, first + 1):
            for field, value in values.items():
                self._set(lines, index, field, value)
        message = self._read(tmp_path, lines)[1]
        assert message.startswith(f"{block} DATA: 2 record(s), first at line {first + 1}, ")
        assert text in message

    def test_distributed_generation_at_a_load(self, tmp_path: Path) -> None:
        lines, _ = self._ieee14()
        first = next(i for i, x in enumerate(lines) if "BEGIN LOAD DATA" in x) + 1
        lines[first] += ",5.0,0.0,1"
        assert "distributed generation (DGENP, DGENQ)" in self._read(tmp_path, lines)[1]

    def test_values_that_mean_nothing_is_there_do_not_warn(self, tmp_path: Path) -> None:
        lines, _ = self._ieee14()
        first = next(i for i, x in enumerate(lines) if "BEGIN GENERATOR DATA" in x) + 1
        self._set(lines, first, 7, lines[first].split(",")[0].strip())  # its own bus
        self._set(lines, first + 1, 10, "0.25")  # machine impedance: stated by most files
        system = System.from_raw(_write(tmp_path, "t.raw", "\n".join(lines) + "\n"))
        assert system.parse_report is not None
        assert system.parse_report.is_clean

    @pytest.mark.parametrize(("field", "code"), [(4, "CW"), (5, "CZ")])
    def test_unit_codes(self, tmp_path: Path, field: int, code: str) -> None:
        lines, first = self._ieee14()
        self._set(lines, first, field, "2")
        self._set(lines, first + 4, field, "2")
        system, message = self._read(tmp_path, lines)
        assert f"2 transformer(s), first at line {first + 1}, have {code} other than 1" in message
        assert len(system.branches) == 20

    def test_magnetizing_code_matters_only_with_magnetizing_data(self, tmp_path: Path) -> None:
        lines, first = self._ieee14()
        self._set(lines, first, 6, "2")
        system = System.from_raw(_write(tmp_path, "zero.raw", "\n".join(lines) + "\n"))
        assert system.parse_report is not None
        assert system.parse_report.is_clean
        self._set(lines, first, 7, "1000.0")
        assert "CM other than 1" in self._read(tmp_path, lines)[1]

    def test_three_winding_transformer(self, tmp_path: Path) -> None:
        lines, first = self._ieee14()
        self._set(lines, first, 2, "8")
        lines.insert(first + 4, " 1.0,0.0,0.0")
        system, message = self._read(tmp_path, lines)
        assert "1 transformer(s)" in message
        assert "third winding is absent" in message
        assert len(system.branches) == 20

    def test_switching_devices_are_not_read_as_transformers(self, tmp_path: Path) -> None:
        lines, first = self._ieee14()
        lines[first - 1 : first] = [
            "0 / END OF BRANCH DATA, BEGIN SYSTEM SWITCHING DEVICE DATA",
            " 1,2,'1',0.0001,0,0,0,0,0,0,0,0,0,0,0,0,1,1,1,2,''",
            "0 / END OF SYSTEM SWITCHING DEVICE DATA, BEGIN TRANSFORMER DATA",
        ]
        system, message = self._read(tmp_path, lines)
        assert message.startswith("SYSTEM SWITCHING DEVICE DATA: not supported; 1 line(s)")
        assert system.parse_report is not None
        assert system.parse_report.skipped == ()
        assert len(system.branches) == 20

    def test_warning_reaches_validation_and_llm_context(self, tmp_path: Path) -> None:
        lines, first = self._ieee14()
        self._set(lines, first, 5, "2")
        system, message = self._read(tmp_path, lines)
        assert {"level": "warning", "message": message} in system.validate_detailed()
        assert f"### Source File Warnings:\n- {message}" in system.to_llm_context()


class TestSwitchedShunts:
    @staticmethod
    def _read(tmp_path: Path, *records: str) -> System:
        text = (FIXTURES / "ieee14.raw").read_text()
        block = "\n".join(
            [
                "0 / END OF TRANSFORMER DATA, BEGIN SWITCHED SHUNT DATA",
                *records,
                "0 / END OF SWITCHED SHUNT DATA",
            ]
        )
        assert text.count("0 / END OF TRANSFORMER DATA") == 1
        text = text.replace("0 / END OF TRANSFORMER DATA", block)
        return System.from_raw(_write(tmp_path, "t.raw", text))

    def test_read_as_a_shunt_fixed_at_binit(self, tmp_path: Path) -> None:
        record = " 4,2,0,1,1.05,0.95, 0,100.0,'   ', -12.5, 2,-25.0, 1, 30.0"
        with pytest.warns(ParseWarning, match=r"1 record\(s\).*switch by themselves"):
            system = self._read(tmp_path, record)
        fixed, switched = system.shunts  # ieee14 has one fixed shunt, at bus 9
        assert fixed.bus_id == "B9"
        assert (switched.id, switched.order, switched.bus_id) == ("SH2", 2.0, "B4")
        assert switched.b_pu == pytest.approx(-0.125)  # Mvar at 1.0 pu on 100 MVA
        assert switched.g_pu == 0.0
        assert switched.num_steps == 3
        assert switched.shunt_id is None
        assert system.find_by_tags("type:switched_shunt") == [switched]

    def test_a_locked_or_open_shunt(self, tmp_path: Path) -> None:
        system = self._read(
            tmp_path,
            " 4,0,0,1,1.05,0.95, 0,100.0,'', 10.0, 1, 10.0",
            " 5,0,0,0,1.05,0.95, 0,100.0,'', 20.0, 1, 20.0",
        )
        assert [s.is_in_service for s in system.shunts] == [True, True, False]
        assert system.parse_report is not None
        assert system.parse_report.is_clean  # locked at BINIT: nothing is lost

    def test_a_record_without_binit_is_skipped(self, tmp_path: Path) -> None:
        with pytest.warns(ParseWarning, match="missing required field BINIT"):
            assert len(self._read(tmp_path, " 4,2,0,1,1.05,0.95").shunts) == 1

    def test_raw_round_trip_keeps_shunts_of_one_bus_apart(self, tmp_path: Path) -> None:
        system = self._read(tmp_path, " 9,0,0,1,1.05,0.95, 0,100.0,'', 10.0, 1, 10.0")
        system.to_raw(tmp_path / "out.raw")
        again = System.from_raw(tmp_path / "out.raw")
        assert [(s.bus_id, s.shunt_id) for s in again.shunts] == [("B9", "1"), ("B9", "2")]
        assert [s.b_pu for s in again.shunts] == pytest.approx([s.b_pu for s in system.shunts])
