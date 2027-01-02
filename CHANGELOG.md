# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.12.0] - Unreleased

### Added

- **Shared rules for calculation results stored as rows**: `RunRow`, the base class
  for the record of one calculation, and `validate_result_tables()`, which checks
  that rows refer to elements of the system, state their units and can be stored.
  The result fields themselves stay in the packages that calculate.
- Unit types for results: `PowerMW`, `PowerMvar`, `CurrentKA`, `AngleDeg`,
  `Percent` and `Milliseconds` in `psforge_grid.models.units`.
- `field_units(Generator)` — the unit of every numeric element field, and the base
  of a per-unit value: `p_gen` is on the system MVA base, `xdpp_pu` on the machine
  MVA base. Useful for the column comments of a database table. The values
  themselves are still plain floats, and no field was renamed.
- **Data that short-circuit standards such as IEC 60909 need.** No parser fills these
  fields, and only the JSON format stores them:
  - `Generator`: `rated_power_factor`, `voltage_range` and `unit_transformer_id`, the
    step-up transformer that forms one power station unit with the generator.
    `validate()`, `change_id()` and `remove()` know this reference.
  - `Generator`: `short_circuit_current` and `short_circuit_rx`, for a generator that
    stands for an external network. It has no Xd'', so `check_data_completeness()` and
    `assign_default_reactances()` leave it out.
  - `Load`: `motor_rated_power` and five more `motor_` fields, for a load that is an
    asynchronous motor. `p_load` and `q_load` stay the power it draws.
  - `Branch`: `has_oltc`, whether a transformer has an on-load tap changer.
- **The tap changer of a RAW transformer is read**: the range (`tap_min`, `tap_max`),
  the number of positions (new field `tap_positions`), the bus whose voltage it
  regulates (`reg_control_mode`) and the voltage band (new fields `reg_voltage_min`,
  `reg_voltage_max`). They were ignored, and the RAW writer replaced them with fixed
  values; it now writes them. `Branch.tap_step` is the change of the ratio per
  position. RAW states no target voltage, so `reg_target_voltage_pu` stays None. A
  transformer that regulates another bus or a power flow gives a warning.

### Changed

- **psforge-grid 0.11.0 and older skip an element that has a field added in this
  version**, with a `ParseWarning`. In a psforge JSON file written from a RAW case, a
  transformer with `tap_positions` is then missing from the system. Update every
  program that reads such a file before you write it with this version. The format
  version is still 2.0, and files of older versions are read as before.
- New optional fields of `Branch`, `Generator` and `Load` stand between the older ones.
  Code that passes optional fields by position has to pass them by name.
- **An element refuses a value that is impossible in its unit**: NaN, text such as
  `"0.5"`, and a negative voltage, MVA rating or time constant. They were stored
  without a word. Zero, infinity and None are still accepted. A mix-up of units
  (100 MW given as 100 p.u.) is a possible number and is not noticed.
- A record with such a value is skipped when a file is read, and announced like any
  other skipped record. RAW and MATPOWER records with a `status` or cost model the
  element refuses are now skipped too; they used to stop the whole file.
- **Reading a RAW file warns about more of what is left out.** These fields were
  ignored without a word: the constant-current and constant-admittance part of a
  load (`IP`, `IQ`, `YP`, `YQ`), distributed generation at a load (`DGENP`,
  `DGENQ`), remote voltage control of a generator (`IREG`), and the shunts at line
  ends (`GI`, `BI`, `GJ`, `BJ`). The values themselves are still not read.
- **Switched shunts of a RAW file are read**, as shunts fixed at `BINIT`, the value
  the case was saved with. They were left out, so bus voltages of a case that
  depends on them were wrong. They carry the tag `type:switched_shunt`. Automatic
  switching is not modelled, and a warning says so.
- **The unit codes of RAW transformers are applied.** `CW`, `CZ` and `CM` other than
  1 gave a warning and values in the wrong unit: with `CZ=2`, a 50 MVA transformer on
  a 100 MVA base came out at half its impedance. A record that cannot be converted
  (unknown code, missing MVA base or bus voltage) is skipped and announced.
- A RAW transformer with a winding 2 ratio (`WINDV2`) other than 1.0 pu has its
  impedance multiplied by the square of that ratio, because a branch has its only
  ratio at the other end. It used to be off by that factor. A winding voltage of 0
  is no longer read as 1.0; the record is skipped.
- **Three-winding transformers of a RAW file are read whole**, as three branches that
  meet at an added bus (`STAR1`, tag `type:star_point`, no `number`). Only windings 1
  and 2 were read before, so whatever was behind the third one was cut off. The
  system has one bus more than the file for each of them.
- The RAW writer gives shunts without a `shunt_id` different identifiers at one bus.
  All of them used to be written as `'1'`.

### Fixed

- **The OpenDSS fault study export writes the negative-sequence impedance of
  generators** (#50). `to_fault_study_string()` and `write_fault_study()` read `x2_pu`
  and dropped it, so OpenDSS used Z2 = Z1. Currents of unbalanced faults change for
  every machine whose X2 differs from the reactance used for Z1. Without `x2_pu`, a
  comment in the script says what was used instead. The reason given in 0.5.0, that
  leaving Z2 out is more accurate, does not hold.
- **The same export no longer adds a zero-sequence path to ground at both ends of a
  transformer** whose `winding_connection` is `"wye-grounded/wye-grounded"`. The
  currents of ground faults behind such a transformer were too high: by 15% (single
  line-to-ground) and 56% (double) in a case with a closed-form solution. It is now
  exported like `"wye-wye"`, which matches that solution.

## [0.11.0] - 2027-01-01

### Changed (BREAKING)

Every element is now identified by a unified string `id` (`^[A-Za-z0-9_]+$`,
unique across the whole system, all element types combined) and carries a
common identity layer: `id` / `order` (sort order, `float | None`) / `name` /
`tags` (`"key:value"` convention for region/voltage/facility grouping).
Identifier roles moved to `id`; the source-format keys remain as optional
round-trip data. Parsers generate ids deterministically: `B{number}` for
buses (file position where the format has no bus numbers) and type prefix +
1-based file position for everything else (`BR1`, `G1`, `LD1`, `SH1`,
`GC1`). Connection and source-key information deliberately stay out of the
id — an id that embeds `from`/`to` starts lying the moment the branch is
rewired — and `order` carries the same file position as a float.

| Element | Before | After |
|---------|--------|-------|
| Bus | `bus_id: int` | `id: str` + `number: int \| None` (source bus number) |
| Branch | `from_bus: int` / `to_bus: int` | `from_bus_id: str` / `to_bus_id: str` (Bus.id refs) |
| Branch | `circuit_id: str = "1"` | `circuit_id: str \| None = None` (source data) |
| Generator | `bus_id: int` / `gen_id: str = "1"` | `bus_id: str` / `machine_id: str \| None` |
| Load | `bus_id: int` / `load_id: str = "1"` | `bus_id: str` / `load_id: str \| None` |
| Shunt | `bus_id: int` / `shunt_id: str = "1"` | `bus_id: str` / `shunt_id: str \| None` |
| GeneratorCost | `gen_index: int` (list position) | `generator_id: str` (survives reordering) |
| DiagramData | `dict[int, ...]` / `dict[tuple, ...]` keys | keyed by element `id` strings |

- `System.get_bus()` / `get_bus_index()` / `get_bus_ids()` /
  `get_bus_generators()` and friends take/return string ids.
- psforge-grid JSON format version is now **2.0**. Version 1.x files are
  still read: elements are migrated to the identity schema on load
  (ids generated, `gen_index` resolved to `generator_id`), and writing the
  System back produces a 2.0 file.
- Writers that need integer bus numbers (RAW, MATPOWER) use
  `Bus.number` and assign unused numbers in list order when it is absent.

### Added

- `System.id` / `System.order` / `System.tags`, and `System.case_time` —
  the point in time the network data represents, as ISO-8601 with partial
  precision (`"2026"`, `"2026-08"`, `"2026-08-20T15:00+09:00"`), so a monthly
  snapshot does not need a fabricated day. A time of day can have its UTC offset, so
  cases from different time zones can be put in order; without one it is local time.
- `System.get_element(id)` — cross-type lookup by unified id.
- `System.update(id, **fields)` — change an element of any type by its id. The new
  values are checked, and nothing changes if one is wrong.
- `System.update_many({id: {field: value}})` — the same for several elements, of
  any mix of types. One mistake leaves the whole system as it was.
  Both raise `UpdateError`, a `ValueError` whose `errors` lists every mistake.
- `System.change_id(old, new)` — change one id and every reference to it.
- `System.add_tags(id, *tags)` and `System.remove_tags(id, *tags)` — change some
  tags of an element and keep the others.
- `System.find_by_tags(*tags, kind=None)` — the elements that have all of the tags,
  on themselves or on a bus they are connected to.
- `System.remove(*ids)` — remove elements of any type, all of them or none. It
  refuses while an element that stays refers to one that would go.
- `System.add_generator_cost(cost)` — checks the id and the generator first.
- `System.elements()` — iterate over every element of every type.
- `System.used_ids()` — every element id in the system.
- `System.assign_ids()` — opt-in regeneration of all ids by the standard
  rules, updating references and diagram keys consistently.
- `System.validate()` now checks id syntax, system-wide id uniqueness,
  GeneratorCost generator references, and the format and date of `case_time`.
- **A file format no longer has to live in this package.** `ParserFactory.register()`
  and `WriterFactory.register()` add one at runtime, and any installed distribution
  advertising the `psforge_grid.formats` entry-point group is registered the first
  time anything asks the factory a question. `available_formats()`,
  `supported_extensions()` and `System.from_file()` all see what was registered.
- `ParserFactory.plugin_errors()` / `WriterFactory.plugin_errors()` report entry
  points that advertised a format and failed to load. A broken plugin does not stop
  psforge working, but it is not swallowed either: the failure is kept and warned
  about (`FormatPluginWarning`), so a missing format has a stated cause rather than
  presenting as "unsupported file type".
- Docstring examples run in CI (`pytest --doctest-modules src/`, #15) with a
  root `conftest.py` injecting a small `system` into the doctest namespace.

- `System.from_file()` and `System.from_dss()` take `strict=True`. A plugin
  parser without the argument still works; asking it for `strict=True` raises.
- OpenDSS: `System.parse_report` is filled. It lists elements that were skipped,
  and warns about windings beyond the second, additional Vsources, and power
  elements that are not read (PVSystem, Storage, and others).
- Records that could not be read are announced with a `ParseWarning` when a file
  is loaded, in every format. They were only in `parse_report.skipped`, and a
  missing load or generator leaves nothing else to notice.
- `System.validate()` runs when a file is loaded, and what it finds is announced
  with a `ValidationWarning` (`psforge_grid.io.errors`). Apart from duplicate ids
  (see Changed), the file is not refused and the data is kept as the file states it, also with `strict=True`.
- The base case of a scenario file can be in any format `System.from_file()`
  reads. Only psforge-grid JSON was accepted before.
- `psforge-grid show` has the element types `shunts` and `generator_costs`, which
  `all` now includes, and `--tag`, which finds elements as `System.find_by_tags()`
  does.

### Changed

- **Elements are frozen.** Assigning to a field of a `Bus`, `Branch`, `Generator`,
  `Load`, `Shunt` or `GeneratorCost` raises `dataclasses.FrozenInstanceError`. Use
  `system.update("LD1", p_load=0.5)`, or `dataclasses.replace()` for an element
  that is not in a system. An assignment used to skip every check, so `status=7`
  or a broken id went unnoticed. `assign_ids()`, `assign_default_ratings()` and
  `assign_default_reactances()` now put new elements in the system; an element
  fetched before the call keeps its old values.
- **The elements of a `System` are stored as tuples.** `system.loads.append(...)`,
  `system.loads[0] = ...` and `system.loads = [...]` raise, because they skipped
  the checks on ids and references. Use the `add_*()`, `update()`, `change_id()` and
  `remove()` methods, or `dataclasses.replace(system, loads=[...])` for a changed
  copy. `System(loads=[...])` still accepts lists; a list changed afterwards no
  longer changes the system. Compare with a tuple: `system.loads == ()`.
- **The elements of a `System` are always sorted by their `order`.** The field was
  stored but never used, so `system.loads` and `order` could disagree. Lists,
  written files and calculation rows now follow `order`; elements without one come
  last, as they were given. Files that are read keep their order, because parsers
  set `order` to the position in the file. An `order` that is not a number is
  rejected.
- `tags` of an element and `GeneratorCost.coefficients` are stored as tuples, so
  their contents cannot be changed in place either. Lists are still accepted.
  Compare with a tuple: `load.tags == ("area:west",)`.
- **A file with a duplicate id, or two buses with the same number, is refused**
  with a `DuplicateIdError` that names both places. References to such an id are
  ambiguous. RAW and MATPOWER used to rename the second bus (`B5_2`) and attach
  every reference to the first, without a word.
- **`System.validate()` no longer reports a missing slack bus.** Only a power flow
  needs one, so psforge-flow checks for it. `validate_detailed()` and
  `psforge-grid validate` still mention it, as a warning instead of an error.
- `ScenarioSet.resolve()` rejects values the element itself would reject, such
  as `status=7` or `tap_ratio=0`, and names the scenario. They were applied
  without a check, and `System.validate()` did not notice them either.
- `ParseWarning` is issued for every built-in format, not only PSS/E RAW, and
  points at the calling line.
- `System.from_raw()`, `to_raw()` and the other per-format methods go through
  `ParserFactory` / `WriterFactory`, as `from_file()` and `to_file()` do. A parser
  registered in place of a built-in is therefore used by both.
- Format selection reads from one registry instead of an `if/elif` chain. The list
  of formats had been written out in three places -- the chain, a `_FORMATS` dict
  the chain ignored, and a hardcoded list in `available_formats()` -- which could
  disagree with each other.
- **Extension matching is now case-insensitive.** `.RAW` and `.DSS` used to need
  their own registry entries; one entry per format now covers every casing.
  `supported_extensions()` therefore returns each extension once, lowercased,
  rather than listing `raw` and `RAW` separately.

- PSS/E RAW: `ParseWarning` (`psforge_grid.io.errors`) when part of a file is
  ignored or not interpreted: transformer unit codes `CW`, `CZ` and `CM` other than
  1, three-winding transformers, and blocks that are not read (switched shunts, DC
  lines, FACTS, impedance correction, GNE, induction machines, switching devices).
  The values read are unchanged. The same messages are in
  `System.parse_report.warnings`, `System.validate_detailed()` and
  `System.to_llm_context()`.

### Fixed

- **`psforge-grid diff` reported "No differences found" for files that differ.** It
  compared a few fields of buses, branches and loads only. It now compares every
  field of every element type and of the system itself. Values are no longer
  rounded in the output, and differences under 1e-6 are no longer hidden. Files of
  different formats show more changes than before, because a format that does not
  store a field leaves it empty.
- `psforge-grid show all -f json` prints one JSON object. It printed one per element
  type, which no JSON parser reads.
- `psforge-grid validate` exits with code 1 when it finds an error in every output
  format. With `-f json` and `-f summary` it reported `FAILED` and exited with 0.
- JSON and CSV output of the CLI is no longer broken at the terminal width, and
  names with square brackets are printed as they are.
- **PSS/E RAW v34: lines with a blank `NAME` were read as out of service**, with
  a clean parse report. The record was taken for the v33 layout, so the status
  came from a rating column. Affects 0.10.0 only; the layout now follows the
  `REV` stated in the header.
- `System.validate_detailed()`, and `psforge-grid validate` which uses it, did not
  report what `System.validate()` finds: a file with broken references passed. These
  are now errors.
- `System.validate_detailed()` never reported a voltage above 1.2 pu as "very
  high": the 1.1 pu check caught it first. It is now an error in strict mode.

- PSS/E RAW v34: records under `SYSTEM SWITCHING DEVICE DATA` were taken for
  transformer records.

### Migration notes

- Packages that depend on psforge-grid's data model must either migrate or cap
  their requirement below 0.11.
- Renames are deliberately loud: code using `branch.from_bus` or
  `Bus(bus_id=1, ...)` fails with `AttributeError`/`TypeError` instead of
  silently comparing an int to a string. Lookups are the exception:
  `system.get_bus(14)` returns `None`, and has to become `system.get_bus("B14")`.
- Scenario files are not migrated. One whose `match` names old fields or integer
  buses still loads, but `ScenarioSet.resolve()` raises "No branches matched
  criteria". Replace `{"from_bus": 1, "to_bus": 5}` with
  `{"from_bus_id": "B1", "to_bus_id": "B5"}`, and `{"bus_id": 14}` with
  `{"bus_id": "B14"}`.
- Do not give a format 2.0 `.psfg.json` file to psforge-grid 0.10.0. It does not
  refuse the file: it skips every element and returns an empty system, which only
  `System.parse_report` shows. Convert shared files once every reader is on 0.11.

## [0.10.0] - 2026-09-16

### Added

- `psforge_grid.io.errors`: `ParseError` and, under it, `FileFormatError`,
  `UnsupportedVersionError` and `MalformedRecordError`. `ParseError` derives from
  `ValueError`, so code that catches `ValueError` around a parser still works.
- `psforge_grid.io.parse_report`: `ParseReport` lists every record a parser could not
  read, with its line number, data block and reason. `System.parse_report` carries it,
  and `System.to_llm_context()` reports it under "Records Not Read".
- Every parser takes `strict=True` to raise instead of skipping.

### Removed

- Support for the `.pop` and `.dyna` file formats: their parsers and writers, the
  matching `System` facade methods, and their factory entries.
  `ParserFactory.available_formats()` now returns `["raw", "matpower", "dss", "json"]`.
- The test fixtures for those two formats.
- Three RAW test fixtures whose provenance could not be established:
  `ieee9.raw`, the previous `ieee14.raw`, and `ieee118_powsybl.raw`. Each was a
  byte-for-byte copy taken from a repository with no `LICENSE` file, and each
  held University of Washington data that the repository redistributed without
  holding. `tests/fixtures/NOTICE.md` records which file came from where and why
  it went, so they do not get restored by accident. This affects the test suite
  only -- no fixture has ever been included in the sdist or wheel.

### Changed

- **Parsers no longer fill in missing fields.** A record that omits a field deciding
  what the element *is* (PSS/E `IDE`, `VM`, `VA`, `PL`, `QL`, `GL`, `BL`, `PG`, `QG`,
  `VS`, `R`, `X`) is skipped and reported. Previously a bus record truncated before
  `IDE` became a PQ bus at 1.0 pu -- a different element from the PV bus the file
  described.
- **A file that yields no elements raises `FileFormatError`** instead of returning an
  empty `System`.
- PSS/E RAW: fields may be separated by commas, blanks, or a mix, as the format allows.
- PSS/E RAW: the header is checked. `IC` other than 0 (a change case) and revisions
  outside 32/33/34 are refused by name rather than read in part; `SBASE` must be positive.
- PSS/E RAW: terminators that name only the block that ended (`0 / END OF BUS DATA`)
  now advance to the next block. Files written that way previously lost every block
  after the first.
- Undecodable bytes are replaced and noted in the report, rather than dropped silently.
- `System.from_dss()` restores the working directory. OpenDSS's `Compile` changes it.

### Fixed

- A RAW file with mixed delimiters raised `ZeroDivisionError` from inside the parser.
- **PSS/E RAW writer: the generator record omitted `RMPCT`**, so `PT` and `PB` were
  written one field early. Every generator record psforge has ever written declares
  the machine's rated output where a percentage belongs. A round trip could not catch
  it, because the parser does not read `PT` or `PB` back; a regression test now checks
  the field positions against the order `tests/fixtures/39bus.raw` states in its own
  header.

### Changed (test data)

- `ieee14.raw` and the new `ieee118.raw` are written by psforge's own `RawWriter`
  from the pglib-opf MATPOWER cases, which carry the University of Washington data
  under **CC BY 4.0**. They inherit pglib's unsolved starting point: bus voltages are
  flat and generation does not cover load. `39bus.raw` (BSD 3-Clause, written by
  PSS/E 34.8 itself) is the fixture for anything needing a solved operating point,
  and is what shows the parser reads files other tools produce.
- `tests/fixtures/NOTICE.md` now covers every file in that directory, recording both
  the terms it was obtained under and who created the model it holds.
- **`LICENSE` now states its scope.** It claimed no limit, so read against the
  repository it purported to place third-party test data under this project's dual
  licence -- the same fault this release removes fixtures for. It cannot: the MIT tier
  would let a user strip attribution that BSD 3-Clause and CC BY 4.0 require be kept,
  and the Commercial tier would charge for use those licences already grant free. The
  policy now says it covers the software, which is the whole of what the published
  package contains, and points at `NOTICE.md` for the fixtures. No licence granted over
  psforge's own code changed.
- The `raw_parser` module docstring records how the parser was in fact derived, and
  states plainly that neither the Siemens PSS/E Program Operation Manual nor a PSS/E
  licence was used. The manual has been dropped from the fixture README's references,
  where it was listed as a source it never was.

## [0.9.1] - 2026-07-16

### Fixed

- `__version__` is read from installed package metadata instead of being
  hardcoded, so `pyproject.toml` is the single source of truth and the two
  cannot drift apart. The literal is why 0.7.0 shipped reporting `"0.6.0"`:
  the bump touched `pyproject.toml` and nothing cross-checked the other copy.
  0.9.0's value was correct only because it was corrected by hand.

  Verified against a built wheel rather than an editable install, since
  `importlib.metadata` reads install-time metadata: `psforge_grid-0.9.1` reports
  `0.9.1`.

## [0.9.0] - 2026-07-16

### Added

- `System.check_data_completeness()` reports inputs that downstream analyses
  need but the source file lacks (#9). RAW and MATPOWER data routinely arrives
  without branch ratings or machine reactances, and nothing rejected it: a
  thermal screening simply had no limit to compare against, and a fault study
  silently treated a reactance-less generator as absent, **understating** fault
  current rather than failing. IEEE 300 has `rate_a` missing on 411/411
  branches and reactances missing on 69/69 generators, and said nothing.

  The warnings are also surfaced by `validate_detailed()` and by
  `to_llm_context()`, which grows a `### Missing Data` section.

- `System.assign_default_ratings()` and `System.assign_default_reactances()`
  apply documented defaults for the two gaps above (#9). Both are **opt-in**:
  the package's stated position is that unspecified limits yield
  `NOT_CLASSIFIED` rather than an arbitrary default, so inventing data stays a
  decision the caller makes. Neither overwrites real data unless asked.

- `System.assumptions` records those invented-data decisions, and
  `to_llm_context()` / `to_description()` declare them. An LLM interpreting the
  results is told which numbers rest on assumptions instead of reporting them
  as measured. Not persisted by the writers: writing the system to a file bakes
  the invented values in and drops the note with them.

### Fixed

- `psforge validate -f json` reported `FAILED` for a system whose only issues
  were warnings, while `-f summary` reported `PASSED` for the very same system.
  The JSON branch keyed off all issues rather than errors alone.
- `psforge validate -f json` emitted unparseable JSON when a message was long
  enough for rich to line-wrap it, inserting newlines mid-string.

## [0.8.0] - 2026-07-16

### Changed

- **BREAKING**: `System` count accessors are now properties instead of methods (#8).
  `num_buses`, `num_branches`, `num_generators`, `num_loads`, `num_shunts` and
  `num_generator_costs` must be accessed without parentheses:

  ```python
  system.num_buses()  # before
  system.num_buses  # after
  ```

  This aligns `System` with every other model in the package (`Bus.is_pq`,
  `Branch.is_transformer`, `ScenarioSet.num_scenarios`, ...), which already
  expose derived scalars as properties. `System` was the sole outlier, and the
  inconsistency forced callers to guess which form applied.

- `System.__repr__` now returns a one-line summary instead of the
  dataclass-generated dump of every component (#8). The old repr expanded every
  bus, branch, generator, load and shunt recursively, reaching ~1.4 MB on
  IEEE 300; it is now 94 characters. Use `to_description()` or
  `to_llm_context()` for detailed output.

  ```text
  <System 'case300.raw' buses=300 branches=411 generators=69 loads=201 shunts=29 base_mva=100.0>
  ```

### Added

- Runnable usage examples in the docstrings of all six `System` count
  properties and `__repr__` (#10).

### Fixed

- `__version__` reported `0.6.0` while `pyproject.toml` declared `0.7.0`, so the
  released 0.7.0 package identified itself as 0.6.0 at runtime. Both now report
  `0.8.0`.
- The package docstring example called `system.to_summary()`, which does not
  exist. It now calls `to_description()` (#10).

## [0.7.0] - 2026-05-06

Released 2026-05-06 but never recorded here; reconstructed from the history.

### Added

- `DiagramData` model for GUI layout support, with schematic and geographic
  coordinate data on `System` (`diagram_schematic`, `diagram_geographic`).

### Known issues

- The package reports `__version__ == "0.6.0"` at runtime; `pyproject.toml`
  declares `0.7.0`. Fixed in 0.8.0.

## [0.6.0] - 2026-03-15

### Added

- `Modification`, `ScenarioDefinition`, `ScenarioSet` typed dataclasses (`models/scenario.py`)
  - Replaces dict-based `load_scenarios()` / `write_scenario()` functions
  - Type-safe scenario definitions with validation at construction time
  - `ScenarioSet.from_json()` / `to_json()` for file I/O
  - `ScenarioSet.resolve()` produces independent System objects per scenario
  - `to_description()` methods for LLM-friendly output on all 3 classes
- `psforge scenario list` CLI subcommand with `--format table|json|summary` output

### Changed

- `psforge_grid.io.scenario_loader` now re-exports `ScenarioSet` only (backward-compatible import path)

### Removed

- `load_scenarios()` and `write_scenario()` functions (use `ScenarioSet.from_json()` / `to_json()`)

## [0.5.0] - 2026-03-15

### Added

- `Branch.is_xfmr` field: Explicit transformer flag set by source format parsers
  - `True` when parsed from PSS/E TRANSFORMER DATA section
  - `None` (default) when the source format does not distinguish transformers
  - `is_transformer` property checks `is_xfmr` first, then falls back to tap_ratio/shift_angle heuristics
  - Fixes IEEE 9-bus DSSWriter misclassification (step-up transformers with tap_ratio=1.0 were exported as Lines)
- `IWriter` abstract interface (`io/protocols.py`) — symmetric counterpart of `IParser`
- `WriterFactory` (`io/factories.py`) with `create()`, `from_extension()`, `from_path()`, `available_formats()`, `supported_extensions()`
- `RawWriter` — exports System to PSS/E RAW v33 format
- `MatpowerWriter` — exports System to MATPOWER .m format (including gencost)
- `DSSWriter` — exports System to OpenDSS .dss script format (per-unit → physical unit conversion)
- `DSSParser` — imports OpenDSS .dss files via `opendssdirect.py` API (compile-then-extract approach)
- `DSSWriter.write_fault_study()` — fault study mode with Y-circuit transformer model
  - Converts Yg-Yg transformers to Y-circuit equivalent (near-ideal transformer + series reactor + Yg-Delta grounding)
  - Outputs generator Vsource with Z1 (gen reactance) and Z0 (zero-sequence impedance)
  - Outputs line Z0 with configurable estimation factor when explicit zero-sequence data is unavailable
  - Z2 defaults to Z1 in OpenDSS (not explicitly output) for better 1LG/2LG accuracy
- `System.to_raw()`, `to_matpower()`, `to_dss()` facade methods
- `System.from_dss()` facade method for OpenDSS import
- `System.to_file()` — auto-detect format by file extension
- `write_raw()`, `write_matpower()`, `write_dss()` convenience functions
- Cross-format model fields: `Branch.winding_connection`, `nomv_from`, `nomv_to`, `sbase_mva`, `mag_g`, `mag_b`; `Generator.kv`, `connection`, `model_type`, `rneut`, `xneut`; `Load.kv`, `connection`, `model_type`; `Shunt.kv`, `connection`, `num_steps`; `System.frequency_hz`
- `Branch.reg_control_mode`, `reg_target_voltage_pu`, `tap_max`, `tap_min` — voltage regulation fields
- `opendssdirect.py` as core dependency for OpenDSS interoperability
- `JsonWriter` — exports System to psforge-grid JSON format (`.psfg.json`)
  - Human/LLM-friendly format with metadata (`"format": "psforge-grid"`, `"version": "1.0"`)
  - `None` fields omitted by default for compact output (`omit_none=True`)
  - Snake_case field names with unit suffixes (`_pu`, `_mw`, `_kv`)
- `JsonParser` — imports `.psfg.json` files with format validation (rejects pglib-uc and other JSON)
- `System.from_json()` and `System.to_json()` facade methods
- `load_scenarios()` — load base case + differential modifications for N-1 / parametric studies
- `write_scenario()` — write scenario definition files (`"format": "psforge-grid-scenario"`)
- Compound extension support in `ParserFactory.from_path()` and `WriterFactory.from_path()` for `.psfg.json`
- JSON fixture files: `ieee14.psfg.json`, `ieee9.psfg.json`, `ieee14_contingencies.psfg.json`
- 41 JSON I/O tests (writer, parser, factory, fixture validation, scenario loading)
- `docs/development.md` — development setup guide (moved from README)
- 28 DSS writer/parser tests (factory, output, compilation, round-trip with bus/gen count verification)
- 25 writer tests including round-trip verification for all 4 formats
- CLI: Multi-format support — all commands (`info`, `show`, `validate`) accept any supported format via auto-detection (`from_file()`)
- CLI: `convert` command — format conversion between any supported formats (e.g., `.raw` → `.psfg.json`)
- CLI: `describe` command — natural language system description with detail levels (`brief`/`normal`/`full`)
- CLI: `diff` command — element-level comparison of two power system files (bus/branch/load changes)
- CLI: `show --where` filter — field expression filtering (e.g., `v_magnitude<0.95`)
- CLI: `show` element_id filtering — display specific element by ID (e.g., `show buses 1`)
- `System.validate_detailed()` — structured validation method (moved from CLI internal)
- `tests/conftest.py` — shared test fixtures (`fixtures_dir`, `ieee14_system`, `ieee9_system`)
- 32 new CLI tests (multi-format: 7, convert: 8, describe: 6, where: 6, diff: 5)

### Changed

- CLI: Renamed `raw_file` argument to `input_file` to reflect multi-format support
- `IFormatter`: Added `format_loads()` to the interface and all 4 implementations
- Refactored `_compute_diff()` into `_diff_buses()`, `_diff_branches()`, `_diff_loads()` helpers

### Fixed

- `VoltageStatus` duplicate definition removed from `formatters.py` (now imported from `models.enums`)
- Hardcoded π values replaced with `math.pi`/`math.degrees()` in `bus.py` and `generator.py`
- Version mismatch in `__init__.py` corrected (`0.3.0` → `0.4.0`)
- `show` element_id filter used shallow copy instead of `deepcopy` (could mutate original data)
- DSSWriter: Include R component in Y-circuit series reactor (previously X-only)
- DSSParser: Internal buses created by OpenDSS transformer modeling are now filtered out
- DSSParser: Swing bus generator (Circuit Vsource) is now recovered as a Generator with bus_type=3
- DSSParser: Bus types (swing/PV/PQ) are correctly assigned based on connected elements
- DSSWriter: Bus naming is now consistent across all element types (Circuit, Line, Transformer, Generator, Load, Shunt)

## [0.4.0] - 2026-03-12

### Added

- Zero-sequence impedance fields on `Branch`: `r0_pu`, `x0_pu`, `b0_pu`
- Fault analysis fields on `Generator`: `xd_pu`, `xdp_pu`, `xdpp_pu`, `xqpp_pu`, `x2_pu`, `x0_pu`, `ra_pu`, `ta_s`
  - `get_fault_reactance()` method for selecting reactance by mode (xdqpp, xdpp, xdp, xd)
  - `get_armature_resistance()` method for computing Ra from Xd'' and Ta
- `NOT_CLASSIFIED` status to `VoltageStatus` and `LoadingStatus` enums
  - Indicates that no threshold judgment has been made
  - Used when `limits` parameter is not specified
- `is_classified` property to `VoltageStatus` and `LoadingStatus`
  - Returns `True` if status is classified (not `NOT_CLASSIFIED`)

### Changed

- `VoltageStatus.is_violation` returns `False` for `NOT_CLASSIFIED`
- `LoadingStatus.is_heavy_or_overload` returns `False` for `NOT_CLASSIFIED`
- `severity` property returns `Severity.INFO` for `NOT_CLASSIFIED`

## [0.1.0] - 2025-12-31

### Added

- Initial release
- Core data models: `System`, `Bus`, `Branch`, `Generator`, `Load`, `Shunt`
- PSS/E RAW file parser (v33/v34 partial support)
- `VoltageStatus` and `LoadingStatus` enums with semantic classification
- `LimitsConfig` for configurable threshold values
- CLI tools for system information display
