# psforge-grid

[![PyPI version](https://badge.fury.io/py/psforge-grid.svg)](https://badge.fury.io/py/psforge-grid)
[![Python versions](https://img.shields.io/pypi/pyversions/psforge-grid.svg)](https://pypi.org/project/psforge-grid/)
[![Tests](https://github.com/manabelab/psforge-grid/actions/workflows/test.yml/badge.svg)](https://github.com/manabelab/psforge-grid/actions/workflows/test.yml)
[![License: Dual](https://img.shields.io/badge/License-Dual%20(MIT%20%2B%20Commercial)-blue.svg)](LICENSE)

> **Hub data model for the psforge power system analysis ecosystem**

Core data models and I/O for power system analysis with LLM-friendly design.

## Quick Start

```bash
pip install psforge-grid
```

```python
from psforge_grid import System

# Load from any supported format
system = System.from_raw("ieee14.raw")              # PSS/E RAW
system = System.from_matpower("case14.m")            # MATPOWER
system = System.from_dss("network.dss")              # OpenDSS
system = System.from_json("ieee14.psfg.json")        # psforge JSON
system = System.from_file("case14.m")                # Auto-detect

# Export to any format
system.to_raw("output.raw")
system.to_matpower("output.m")
system.to_json("output.psfg.json")                   # Human/LLM-friendly
system.to_file("output.m")                           # Auto-detect

# Explore the system
print(f"Buses: {len(system.buses)}, Branches: {len(system.branches)}")
print(system.to_description())
```

```bash
# Or use the CLI
psforge-grid info ieee14.raw
psforge-grid show case14.m buses -f json
```

## Why psforge-grid?

| Feature | psforge-grid | Others |
|---------|--------------|--------|
| **LLM-friendly output** | Built-in JSON/summary formats | Manual formatting |
| **Educational design** | Rich docstrings, clear naming | Varies |
| **Type hints** | Complete type annotations | Often missing |
| **CLI included** | Yes, with multiple output formats | Usually separate |
| **Multi-format I/O** | 4 formats: RAW (v33/v34), MATPOWER, OpenDSS, psforge JSON | Usually single format |

## Overview

psforge-grid serves as the **Hub** of the psforge ecosystem, providing:

- Common data classes (`System`, `Bus`, `Branch`, `Generator`, `GeneratorCost`, `Load`, `Shunt`)
- **Diagram data** (`DiagramData`, `BusPosition`, `BranchRoute`) for single-line diagram layouts and GIS coordinates
- **Parsers & Writers** for 4 formats and scenario files (see [Supported Formats](#supported-formats))
- **Factory pattern**: `ParserFactory` / `WriterFactory` for format-agnostic I/O
- **Scenario loading**: Base case + differential modifications for N-1 / parametric studies
- OPF data support (`GeneratorCost` with polynomial and piecewise-linear cost models)
- Zero-sequence impedance and generator machine parameters for fault/stability analysis

## Supported Formats

| Format | Parse | Write | Extension | Round-trip |
|--------|-------|-------|-----------|------------|
| PSS/E RAW (v33/v34) | Yes | Yes (v33) | `.raw` | Yes |
| MATPOWER | Yes | Yes | `.m` | Yes |
| OpenDSS | Yes | Yes | `.dss` | Yes |
| **psforge JSON** | Yes | Yes | `.psfg.json` | Yes |
| psforge Scenario | Yes | Yes | `.psfg.json` | - |

<details>
<summary>PSS/E RAW format details</summary>

### PSS/E RAW

The parser supports **core power flow data** for AC power flow analysis:

| Section | v33 | v34 | Notes |
|---------|-----|-----|-------|
| Case Identification | Yes | Yes | Base MVA, system info |
| Bus Data | Yes | Yes | All bus types (PQ, PV, Slack, Isolated) |
| Load Data | Yes | Yes | Constant power loads |
| Fixed Shunt Data | Yes | Yes | Capacitors and reactors |
| Switched Shunt Data | Yes | Yes | Fixed at `BINIT`, the saved value; automatic switching is not modelled |
| Generator Data | Yes | Yes | P, Q, voltage setpoint, Q limits |
| Branch Data | Yes | Yes | Transmission lines |
| Transformer Data | Yes | Yes | Two-winding; three-winding as three branches and an added star-point bus; all unit codes (`CW`, `CZ`, `CM`), magnetizing admittance, `is_xfmr` flag; tap range, number of positions and voltage band of a tap changer that regulates the voltage of one of its own buses |

**Not yet supported:** Area/Zone/Owner Data, DC lines, FACTS, voltage-dependent loads, distributed generation at loads, remote voltage control and machine impedance of generators, transformers that regulate the voltage of another bus or a power flow, shunts at line ends. Where these affect the network, the parser issues a `ParseWarning` and lists it in `System.parse_report.warnings`. The exception is the machine impedance (`ZR`, `ZX`): most files state one and a power flow does not use it, so there is no warning.

**Test data sources** (terms for each are recorded in [`tests/fixtures/NOTICE.md`](tests/fixtures/NOTICE.md)):
- New England 39-bus (v34): [NatLabRockies/ParaEMT_public](https://github.com/NatLabRockies/ParaEMT_public) — BSD 3-Clause, written by PSS/E 34.8 itself
- Synthetic 2000-bus (v33): [Texas A&M Electric Grid Test Case Repository](https://electricgrids.engr.tamu.edu/electric-grid-test-cases/activsg2000/)
- IEEE 14-bus and 118-bus (v33): written by psforge's own `RawWriter` from [pglib-opf](https://github.com/power-grid-lib/pglib-opf) cases (CC BY 4.0)

</details>

<details>
<summary>MATPOWER format details</summary>

### MATPOWER

Supports [MATPOWER](https://matpower.app/) `.m` files, including [pglib-opf](https://github.com/power-grid-lib/pglib-opf) benchmark cases.

| Section | Notes |
|---------|-------|
| Bus Data (13 columns) | All bus types, Vmin/Vmax for OPF |
| Generator Data (10 columns) | Pmin/Pmax, Qmin/Qmax |
| Branch Data (13 columns) | Including angmin/angmax for OPF |
| Generator Cost Data | Polynomial (model=2) and piecewise-linear (model=1) |

```python
system = System.from_matpower("pglib_opf_case14_ieee.m")
for cost in system.generator_costs:
    print(cost.to_description())

# Generator Cost GC1 for generator G1: Polynomial
#   Coefficients: [0.0, 7.920951, 0.0]
#   Cost function: 0.0000*P^2 + 7.9210*P + 0.0000
#   Startup: $0.00, Shutdown: $0.00
# ...
```

</details>

<details>
<summary>OpenDSS format details</summary>

### OpenDSS

Supports [OpenDSS](https://opendss.epri.com/) `.dss` script files via [opendssdirect.py](https://pypi.org/project/opendssdirect.py/).

**DSSWriter** converts per-unit → physical units:

| System Element | OpenDSS Element |
|---------------|-----------------|
| Swing bus | `New Circuit` (Vsource) |
| Branch (line) | `New Line` |
| Branch (transformer) | `New Transformer` |
| Generator | `New Generator` |
| Load / Shunt | `New Load` / `New Capacitor` / `New Reactor` |

**Fault study mode** (`write_fault_study()`): generators become voltage sources with their positive-, negative- and zero-sequence impedance, loads are left out, and lines carry zero-sequence data. Both neutrals of a wye-wye transformer are solidly grounded; a delta tertiary or a neutral impedance is not modeled.

**DSSParser** compiles `.dss` files with OpenDSS and extracts data via API.

</details>

<details>
<summary>psforge JSON format details (.psfg.json)</summary>

### psforge JSON

Human/LLM-friendly native format with explicit metadata, distinct from pglib-uc JSON.

- **Extension**: `.psfg.json`
- **Metadata**: `"format": "psforge-grid"`, `"version": "2.0"` (1.x files are read and migrated on load)
- **Field names**: the same as in Python, e.g. `r_pu`, `p_gen`. Not every name has its unit; [`field_units()`](#units) lists them
- **Compact output**: `None` fields omitted by default

```python
# Export / Import
system.to_json("ieee14.psfg.json")
system = System.from_json("ieee14.psfg.json")

# Include all fields (with null values)
system.to_json("full.psfg.json", omit_none=False)
```

#### Scenario loading (base case + modifications)

Define N-1 contingencies or parametric studies with minimal data:

```python
from psforge_grid import System
from psforge_grid.models.scenario import Modification, ScenarioDefinition, ScenarioSet

# Define scenarios
scenario_set = ScenarioSet(
    base=System.from_raw("ieee14.raw"),
    scenarios=[
        ScenarioDefinition(
            name="N-1_Line_1-5",
            modifications=[
                Modification(
                    target="branches",
                    match={"from_bus_id": "B1", "to_bus_id": "B5"},
                    set_values={"status": 0},
                )
            ],
        ),
    ],
)

# The base case is stored as a path, in any format System.from_file() reads
scenario_set.to_json("contingencies.psfg.json", base_case_path="ieee14.raw")

# Load, then build every case: {"base": System, "N-1_Line_1-5": System}
systems = ScenarioSet.from_json("contingencies.psfg.json").resolve()
```

</details>

## Reading and Validation

Apart from duplicate ids, which are refused at once, a mistake is a warning when you read a file and an error when you calculate with it. Unfinished data can be opened and repaired, but not turned into a result.

| Step | What is checked | If something is wrong |
|------|-----------------|-----------------------|
| **Read** (psforge-grid) | How the file was read: records skipped, data not interpreted | `ParseWarning`, details in `System.parse_report`. `strict=True` raises if a record was skipped |
| **Read** (psforge-grid) | Duplicate ids, or two buses with the same number | `DuplicateIdError`. References to them are ambiguous, so correct the file |
| **Read** (psforge-grid) | `System.validate()`: broken references and other clear mistakes | `ValidationWarning`. The system is returned as the file states it |
| **Calculate** (psforge-flow, psforge-fault) | `System.validate()` again, plus what that analysis needs | `ValueError`, and nothing is calculated |

```python
system = System.from_raw("ieee14.raw")  # warns about clear mistakes
system.update("LD1", p_load=0.5)        # change an element by its id
errors = system.validate()  # [] when nothing is wrong
```

Elements cannot be assigned to: `load.p_load = 0.5` raises. `System.update(id, **fields)` works for every element type, because ids are unique across the system. To change several elements at once, use `system.update_many({"LD1": {"p_load": 0.5}, "BR3": {"status": 0}})`. Both check the new values as if the elements were newly made, and change nothing at all if one is wrong. The `UpdateError` they raise shows the first few mistakes, and its `errors` lists every one. `update(id, tags=[...])` replaces every tag, so use `system.add_tags("LD1", "kv:66")` and `system.remove_tags("LD1", "area:west")` to change some of them. To change an id, use `system.change_id("B2", "Sapporo")`, which also changes every reference to it. `system.loads` and the other element fields are tuples, so `system.loads.append(...)` and `system.loads = [...]` raise too. Add elements with `add_load()` and the other `add_*` methods, which check the id and the bus first, and remove them with `system.remove("LD1", "SH2")`. `remove()` refuses while another element refers to one that would go, so a bus is removed together with what is connected to it. `system.loads` is always sorted by the `order` of its elements, which is 1.0, 2.0, ... in a file that was read; `system.update("LD9", order=1.5)` moves a load between the first two, and elements without an `order` come last. To make a changed copy instead, use `dataclasses.replace(system, loads=[...])`; `validate()` finds ids and references that do not fit.

To find elements by tag, use `system.find_by_tags("area:kansai", "kv:500")`, or `system.find_by_tags("area:kansai", kind=Load)` for one type. It returns the elements that have every tag, either themselves or on a bus they are connected to, so an area only has to be written on the buses. A tie line between two areas is found for both of them.

psforge-grid checks only what is wrong in any system. What one kind of analysis needs belongs to the package that runs it: psforge-flow checks for a slack bus, and psforge-fault does not need one. Each of those packages has a `validate_system=False` setting that turns its call to `System.validate()` off. With any other tool, call `validate()` yourself before you calculate.

### Units

Values are plain floats. `field_units()` tells what they mean, including the base of a per-unit value:

```python
from psforge_grid import Generator, field_units

for name, unit in field_units(Generator).items():
    print(name, unit.symbol, unit.base)
# p_gen pu system MVA
# ...
# mbase MVA None
# xd_pu pu machine MVA
```

An element refuses a value that is impossible in its unit, such as NaN, text or a negative voltage. It cannot notice 100 MW given as `p_gen=100`, which is a possible per-unit value.

### Results as Rows

Results of a calculation belong to the package that makes them. psforge-grid has the rules by which they can be stored and joined to the system, whichever package they come from:

- A result is a dict from table name to rows: `<analysis>_run` with one `RunRow` (case, time, settings, versions, convergence), and tables such as `<analysis>_bus`.
- A row is a frozen dataclass of strings, finite numbers, booleans and `None`.
- `bus_id`, `branch_id`, `generator_id`, `load_id` and `shunt_id` are ids of elements in the system.
- A `float` field has a unit type such as `SystemPu`, and its name ends with the unit. `psforge_grid.models.units` has the common ones, including `PowerMW`, `PowerMvar`, `CurrentKA`, `AngleDeg`, `Percent` and `Milliseconds`; define your own with `Annotated[float, Unit(...)]`.

```python
from dataclasses import dataclass

from psforge_grid import Bus, RunRow, System, validate_result_tables
from psforge_grid.models.units import VoltagePu

@dataclass(frozen=True)
class MyBusRow:
    bus_id: str
    v_magnitude_pu: VoltagePu

system = System(buses=[Bus("B1", bus_type=3)])
run = RunRow(converged=True, package="my-solver", package_version="1.0", grid_version="0.12.0")
validate_result_tables({"my_run": [run], "my_bus": [MyBusRow("B1", 1.02)]}, system)  # []
```

## LLM Affinity Design

> **"Pickaxe in the Gold Rush"** - psforge is designed for seamless LLM integration.

| Feature | Description |
|---------|-------------|
| **Explicit Units** | [`field_units()`](#units) gives the unit and base of the element fields |
| **Semantic Status** | Enum-based status annotations (`VoltageStatus.LOW`) |
| **Self-Documenting** | Rich docstrings explaining physical meaning |
| **to_description()** | Human/LLM-readable output methods |

```python
bus = system.get_bus("B14")
print(bus.to_description())
# Bus B14 [#14]: PQ (Load) at 1.0 kV
#   Voltage: 1.0000 pu @ 0.00°
#   Limits: 0.94 - 1.06 pu
```

### CLI for LLM Integration

```bash
psforge-grid info ieee14.raw              # Table format
psforge-grid info ieee14.raw -f json      # JSON for API/LLM
psforge-grid info ieee14.raw -f summary   # Compact for tokens
psforge-grid show ieee14.raw buses -f json
psforge-grid show grid.psfg.json loads --tag area:kansai   # Also finds the tag on the bus
psforge-grid diff base.psfg.json modified.psfg.json        # Every field of every element
psforge-grid validate ieee14.raw --strict
```

**Output Formats:** `table` (default), `json`, `summary`, `csv`

See [CLAUDE.md](CLAUDE.md) for detailed AI development guidelines.

## Installation

```bash
pip install psforge-grid

# Or install from source
pip install -e .
```

## Development

See [docs/development.md](docs/development.md) for full setup instructions (pre-commit hooks, editor config, etc.).

```bash
pip install -e ".[dev]"     # Install dev dependencies
pytest tests/ -v            # Run tests
ruff check src/ tests/      # Lint
mypy src/                   # Type check
```

## psforge Ecosystem (Hub & Spoke Architecture)

```
                    ┌──────────────────────┐
                    │    psforge-grid      │
                    │   (Hub: Data & I/O)  │
                    └──────────┬───────────┘
                               │
     ┌─────────────┬───────────┼───────────┬─────────────┐
     │             │           │           │             │
┌────▼────┐  ┌────▼────┐ ┌────▼─────┐ ┌───▼────┐  ┌────▼────┐
│ psforge │  │ psforge │ │ psforge- │ │psforge-│  │ psforge │
│  -flow  │  │ -fault  │ │stability │ │schedule│  │ -turbo  │
│ (Power  │  │ (Fault  │ │(Transient│ │ (Unit  │  │  (C++   │
│  Flow)  │  │Analysis)│ │Stability)│ │Commit.)│  │ Engine) │
└─────────┘  └─────────┘ └──────────┘ └────────┘  └─────────┘
```

| Package | Description | Status |
|---------|-------------|--------|
| **psforge-grid** (this) | Core data models, parsers, and CLI | Active |
| **psforge-flow** | AC power flow (Newton-Raphson) | Active |
| **psforge-fault** | Short-circuit fault analysis | Active |
| **psforge-stability** | Transient stability analysis | Planned |
| **psforge-schedule** | Unit commitment optimization | Planned |
| **psforge-turbo** | High-performance C++ engine (Phase 2) | Frozen |

All packages are developed and maintained by [Manabe Lab LLC](https://github.com/manabelab).

## Contributing

To maintain the ability to offer commercial licenses and ensure the long-term sustainability of this project, we do not accept external code contributions (Pull Requests) at this time.

We still highly value your feedback — please feel free to open [Issues](https://github.com/manabelab/psforge-grid/issues) for bug reports and feature suggestions.

## License

This software is provided under a **dual-licensing model**:

- **Individual & Educational Use**: MIT License (students, researchers, non-commercial educational purposes)
- **Commercial & Business Use**: Requires a Commercial License

This covers the software — `src/`, the test code, and this documentation — which is
what the published package contains. It does **not** cover the third-party test data
in `tests/fixtures/`, which is other people's copyright and carries its own terms
(CC BY 4.0, BSD 3-Clause, and the Texas A&M repository's terms). Those licences already
permit commercial use and each requires its attribution to stay with the file; the terms
are recorded file by file in [`tests/fixtures/NOTICE.md`](tests/fixtures/NOTICE.md).

See [LICENSE](LICENSE) for details.

---

**Developed by [Manabe Lab LLC](https://github.com/manabelab)**
