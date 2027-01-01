# Data Model

psforge-grid provides a set of Python dataclasses representing power system components. These serve as the universal interchange format across all [supported file formats](Supported-Formats).

## Overview

```
System
├── buses: tuple[Bus]             # Network nodes
├── branches: tuple[Branch]       # Transmission lines and transformers
├── generators: tuple[Generator]  # Generation units
├── loads: tuple[Load]            # Electrical demand
├── shunts: tuple[Shunt]          # Capacitors and reactors
├── generator_costs: tuple[GeneratorCost]  # OPF/UC cost functions
├── base_mva: float               # System base (default: 100.0)
├── frequency_hz: float | None    # System frequency [Hz]
├── name: str                     # System name
├── id: str | None                # Case identifier
├── order: float | None           # Sort order within a collection of cases
├── tags: list[str]               # Tags of the case
├── case_time: str | None         # Point in time the data represents
├── description: str | None       # Free-text description
├── diagram_schematic: DiagramData | None  # Single-line diagram layout
├── diagram_geographic: DiagramData | None # Geographic (GIS) coordinates
└── parse_report: ParseReport | None       # What the parser could not read
```

All element classes have a `to_description()` method that returns a human/LLM-readable string.

---

## Identity of Elements

Every `Bus`, `Branch`, `Generator`, `Load`, `Shunt` and `GeneratorCost` has the same four fields:

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `id` | `str` | *required* | Letters `A-Z a-z`, digits and `_` only. Unique across the whole system, all element types combined |
| `order` | `float \| None` | `None` | Position among the elements of the same type |
| `name` | `str \| None` | `None` | Free-text name |
| `tags` | `tuple[str, ...]` | `()` | Labels for grouping, by convention `"key:value"`, e.g. `"area:kansai"` |

**References use ids.** A branch has `from_bus_id` and `to_bus_id`, a load has `bus_id`, and a generator cost has `generator_id`.

**Parsers generate ids** by fixed rules, so reading the same file again gives the same ids:

| Element | Id | Example |
|---------|----|---------|
| Bus | `B` + bus number (position in the file, if the format has no numbers) | `B14` |
| Branch | `BR` + position in the file, from 1 | `BR1` |
| Generator | `G` + position | `G1` |
| Load | `LD` + position | `LD1` |
| Shunt | `SH` + position | `SH1` |
| GeneratorCost | `GC` + position | `GC1` |

An id says nothing about what an element is connected to, so it stays true when the element is reconnected. The identifiers of the source file are kept in their own fields: `Bus.number`, `Branch.circuit_id`, `Generator.machine_id`, `Load.load_id` and `Shunt.shunt_id`.

**Elements are always sorted by `order`.** Parsers set it to the position in the file (1.0, 2.0, ...). `system.loads`, written files and calculation rows all follow it, and elements without an `order` come last. To move an element between two others, give it a value in between: `system.update("LD9", order=1.5)`.

---

## Design Principle: "Optional + None = Source Not Provided"

Fields that only some file formats provide use `T | None = None`:

- **`None` means "the source format did not provide this value"** — not "zero" or "unknown"
- Core fields present in all formats use concrete types with defaults (e.g., `r_pu: float`)
- Format-specific fields default to `None` (e.g., `winding_connection: str | None = None`)

This enables lossless cross-format conversion. See [psforge JSON Format - None Handling](psforge-JSON-Format#none-handling) for details.

---

## System

Container for all power system components.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `buses` | `tuple[Bus, ...]` | `()` | Network nodes |
| `branches` | `tuple[Branch, ...]` | `()` | Transmission lines and transformers |
| `generators` | `tuple[Generator, ...]` | `()` | Generation units |
| `loads` | `tuple[Load, ...]` | `()` | Electrical demand |
| `shunts` | `tuple[Shunt, ...]` | `()` | Capacitors and reactors |
| `generator_costs` | `tuple[GeneratorCost, ...]` | `()` | Cost functions for OPF/UC |
| `base_mva` | `float` | `100.0` | System base MVA for per-unit conversion |
| `frequency_hz` | `float \| None` | `None` | System frequency [Hz] (50 or 60) |
| `name` | `str` | `""` | System name |
| `id` | `str \| None` | `None` | Case identifier, e.g. a database key. Same characters as element ids. Never generated |
| `order` | `float \| None` | `None` | Sort order within a collection of cases |
| `tags` | `list[str]` | `[]` | Tags of the case, e.g. `["study:2030peak"]` |
| `case_time` | `str \| None` | `None` | Point in time the data represents. See [Case Time](#case-time) |
| `description` | `str \| None` | `None` | Free-text description |
| `diagram_schematic` | `DiagramData \| None` | `None` | Single-line diagram layout. See [Diagram Data Models](#diagram-data-models) |
| `diagram_geographic` | `DiagramData \| None` | `None` | Geographic coordinates |
| `parse_report` | `ParseReport \| None` | `None` | What the parser could not read; `None` if built in memory |

The element fields accept lists when a system is made, and store them as tuples:

```python
from psforge_grid import Branch, Bus, Generator, Load, System

system = System(
    name="two-bus example",
    buses=[
        Bus("B1", bus_type=3, base_kv=275.0, tags=["area:kansai"]),
        Bus("B2", bus_type=1, base_kv=275.0, tags=["area:chubu"]),
    ],
    branches=[Branch("BR1", "B1", "B2", r_pu=0.01, x_pu=0.1)],
    generators=[Generator("G1", bus_id="B1", p_gen=1.0)],
    loads=[Load("LD1", bus_id="B2", p_load=0.8, q_load=0.2)],
    case_time="2026-08",
)
assert system.validate() == []
```

### Facade Methods

**Parsing (class methods):**

| Method | Format |
|--------|--------|
| `System.from_raw(path)` | PSS/E RAW |
| `System.from_matpower(path)` | MATPOWER .m |
| `System.from_dss(path)` | OpenDSS .dss |
| `System.from_json(path)` | psforge JSON |
| `System.from_file(path)` | Auto-detect by extension |

**Writing (instance methods):**

| Method | Format |
|--------|--------|
| `system.to_raw(path)` | PSS/E RAW (v33) |
| `system.to_matpower(path)` | MATPOWER .m |
| `system.to_dss(path)` | OpenDSS .dss |
| `system.to_json(path)` | psforge JSON |
| `system.to_file(path)` | Auto-detect by extension |

**Lookup methods:**

| Method | Returns |
|--------|---------|
| `system.get_bus("B14")` | The bus with this id, or `None` |
| `system.get_element("LD1")` | The element of any type with this id, or `None` |
| `system.find_by_tags("area:kansai", kind=Load)` | The elements with these tags. See [Finding Elements by Tag](#finding-elements-by-tag) |
| `system.elements()` | Iterator over every element of every type |
| `system.get_bus_loads(bus_id)`, `get_bus_generators`, `get_bus_shunts`, `get_branches_at_bus` | The in-service elements at a bus. `in_service_only=False` includes the others |
| `system.get_slack_buses()`, `get_pv_buses()`, `get_pq_buses()` | The buses of one type |
| `system.total_generation()`, `total_load()` | `(P, Q)` in per unit, in-service elements only |

**Text output:**

| Method | Description |
|--------|-------------|
| `system.to_description()` | Compact text summary |
| `system.to_llm_context()` | Markdown context for an LLM, including missing data and records that were not read |

### Changing a System

Elements are read-only: `load.p_load = 0.5`, `system.loads.append(...)` and `system.loads = [...]` all raise an error. Change a system with its methods, which check ids, references and values first:

| Method | Description |
|--------|-------------|
| `update(id, **fields)` | Change fields of one element of any type |
| `update_many({id: {field: value}})` | Change several elements at once, of any mix of types |
| `add_bus(bus)`, `add_branch`, `add_generator`, `add_load`, `add_shunt`, `add_generator_cost` | Add an element. Its id must be unused, and what it refers to must exist |
| `remove(*ids)` | Remove elements. Refused while an element that stays refers to one that would go |
| `add_tags(id, *tags)`, `remove_tags(id, *tags)` | Change some tags and keep the others |
| `change_id(old, new)` | Change an id and every reference to it |
| `assign_ids()` | Generate all ids again by the rules of the parsers |

```python
from psforge_grid import Load, System
from psforge_grid.models import UpdateError

system = System.from_raw("ieee14.raw")

system.update("LD1", p_load=0.5)
system.update_many({"LD2": {"p_load": 0.9}, "BR3": {"status": 0}})

system.add_load(Load("LD_new", bus_id="B4", p_load=0.1, q_load=0.02))
system.remove("LD_new")
system.change_id("B14", "Sapporo")          # loads and branches follow

try:
    system.update_many({"LD1": {"status": 7}, "LD2": {"bus_id": "B99"}})
except UpdateError as exc:
    for message in exc.errors:              # every mistake, not only the first
        print(message)
    # Load LD1: Invalid status: 7. Must be 0 (out-of-service) or 1 (in-service).
    # Load LD2: bus_id 'B99' not in system
```

`update()`, `update_many()` and `remove()` do everything or nothing: if one value is wrong, the system stays as it was.

To keep the original and get a changed copy, use `dataclasses.replace()`. It does not check references, so call `validate()` afterwards:

```python
from dataclasses import replace

half = replace(system, loads=[replace(load, p_load=load.p_load / 2) for load in system.loads])
assert half.validate() == []
```

### Finding Elements by Tag

`find_by_tags()` returns the elements that have **all** of the given tags. A tag counts if it is on the element itself or on a bus the element is connected to, so an area only has to be written on the buses:

```python
from psforge_grid import Load, System

system = System.from_raw("ieee14.raw")
for bus_id in ("B1", "B2", "B3", "B4", "B5"):
    system.add_tags(bus_id, "area:south")
for bus in system.buses[5:]:
    system.add_tags(bus.id, "area:north")

loads = system.find_by_tags("area:south", kind=Load)
print([load.id for load in loads])          # ['LD1', 'LD2', 'LD3', 'LD4']

ties = system.find_by_tags("area:south", "area:north")
print([branch.id for branch in ties])       # the branches between the two areas
```

- Tags are compared as whole strings: `"area:kansai"` does not find `"area:kansai2"`.
- A tie line is found for both of its areas. Adding up a branch quantity area by area counts it twice.
- Elements that are out of service are included.

### Case Time

`case_time` is the point in time the network data represents. It is an ISO 8601 string, written only as precisely as it is known:

| Value | Meaning |
|-------|---------|
| `"2026"` | The year 2026 |
| `"2026-08"` | August 2026 |
| `"2026-08-20"` | One day |
| `"2026-08-20T15:00"` | A time of day, local time of the system |
| `"2026-08-20T15:00+09:00"` | The same, with its UTC offset (`+00:00` for UTC) |

The offset is optional. Write it when you compare cases from different time zones. To sort cases that have a time of day, compare `datetime.fromisoformat(case_time)` and not the strings, and give either all of them an offset or none.

### Validation

| Method | Returns |
|--------|---------|
| `system.validate()` | `list[str]`: mistakes that are wrong in any system. Empty when there are none |
| `system.validate_detailed(strict=False)` | `list[dict]` with `level` and `message`: the above, plus implausible values and missing data |

`validate()` checks the syntax and uniqueness of ids, that every reference names an element of the system, and the format of `case_time`. It runs when a file is read, and a mistake is announced as a `ValidationWarning`. See [Supported Formats](Supported-Formats#when-a-file-cannot-be-read).

psforge-grid does not check what only one kind of analysis needs. A power flow needs a slack bus, for example, so psforge-flow checks for it; `validate_detailed()` mentions a missing one as a warning.

---

## Bus

A network node (substation, junction).

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `id` | `str` | *required* | Unique id. See [Identity of Elements](#identity-of-elements) |
| `bus_type` | `int` | *required* | 1=PQ, 2=PV, 3=Slack, 4=Isolated |
| `v_magnitude` | `float` | `1.0` | Voltage magnitude [p.u.] |
| `v_angle` | `float` | `0.0` | Voltage angle [rad] |
| `base_kv` | `float` | `1.0` | Base voltage [kV] |
| `area` | `int` | `1` | Area number |
| `zone` | `int` | `1` | Zone number |
| `v_max` | `float` | `1.1` | Maximum voltage limit [p.u.] |
| `v_min` | `float` | `0.9` | Minimum voltage limit [p.u.] |
| `number` | `int \| None` | `None` | Bus number of the source file. Writers that need numbers use it, and assign unused ones where it is absent |
| `order` | `float \| None` | `None` | Position among the buses |
| `name` | `str \| None` | `None` | Bus name |
| `tags` | `tuple[str, ...]` | `()` | Tags |
| `description` | `str \| None` | `None` | Free-text description |

**Bus type codes:**

| Code | Name | V specified | P specified | Q specified | Angle specified |
|------|------|:-----------:|:-----------:|:-----------:|:---------------:|
| 1 | PQ (Load) | — | Yes | Yes | — |
| 2 | PV (Generator) | Yes | Yes | — | — |
| 3 | Slack (Swing) | Yes | — | — | Yes (reference) |
| 4 | Isolated | — | — | — | — |

---

## Branch

A transmission line or transformer, modeled using the pi-equivalent circuit.

### Core Fields

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `id` | `str` | *required* | Unique id. See [Identity of Elements](#identity-of-elements) |
| `from_bus_id` | `str` | *required* | `id` of the sending-end bus |
| `to_bus_id` | `str` | *required* | `id` of the receiving-end bus |
| `r_pu` | `float` | *required* | Positive-sequence series resistance [p.u.] |
| `x_pu` | `float` | *required* | Positive-sequence series reactance [p.u.] |
| `b_pu` | `float` | `0.0` | Total line charging susceptance [p.u.] |
| `tap_ratio` | `float` | `1.0` | Off-nominal tap ratio. Cannot be 0 |
| `shift_angle` | `float` | `0.0` | Phase shift angle [rad] |
| `rate_a` | `float \| None` | `None` | Continuous thermal rating [MVA] |
| `rate_b` | `float \| None` | `None` | Short-term thermal rating [MVA] |
| `rate_c` | `float \| None` | `None` | Emergency thermal rating [MVA] |
| `angmin` | `float \| None` | `None` | Minimum angle difference [rad] |
| `angmax` | `float \| None` | `None` | Maximum angle difference [rad] |
| `status` | `int` | `1` | 1=in-service, 0=out-of-service |
| `circuit_id` | `str \| None` | `None` | Circuit identifier of the source file |
| `order` | `float \| None` | `None` | Position among the branches |
| `name` | `str \| None` | `None` | Branch name |
| `tags` | `tuple[str, ...]` | `()` | Tags |
| `description` | `str \| None` | `None` | Free-text description |

### Transformer Fields

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `is_xfmr` | `bool \| None` | `None` | Explicit transformer flag from source format |
| `winding_connection` | `str \| None` | `None` | `"wye-wye"`, `"delta-wye"`, `"wye-delta"`, `"delta-delta"` |
| `nomv_from` | `float \| None` | `None` | From-side winding nominal voltage [kV] |
| `nomv_to` | `float \| None` | `None` | To-side winding nominal voltage [kV] |
| `sbase_mva` | `float \| None` | `None` | Transformer rated capacity [MVA] |
| `mag_g` | `float \| None` | `None` | Magnetizing conductance [p.u.] |
| `mag_b` | `float \| None` | `None` | Magnetizing susceptance [p.u.] |
| `reg_control_mode` | `str \| None` | `None` | Regulation mode: `"secondary"` or `"primary"` |
| `reg_target_voltage_pu` | `float \| None` | `None` | Target voltage [p.u.] |
| `tap_max` | `float \| None` | `None` | Maximum tap ratio |
| `tap_min` | `float \| None` | `None` | Minimum tap ratio |

### Zero-Sequence Fields (Fault Analysis)

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `r0_pu` | `float \| None` | `None` | Zero-sequence series resistance [p.u.] |
| `x0_pu` | `float \| None` | `None` | Zero-sequence series reactance [p.u.] |
| `b0_pu` | `float \| None` | `None` | Zero-sequence charging susceptance [p.u.] |

### Properties

| Property | Type | Description |
|----------|------|-------------|
| `is_transformer` | `bool` | `True` if `is_xfmr=True` or `tap_ratio != 1.0` or `shift_angle != 0.0` |

---

## Generator

A generation unit connected to a bus.

### Core Fields

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `id` | `str` | *required* | Unique id. See [Identity of Elements](#identity-of-elements) |
| `bus_id` | `str` | *required* | `id` of the bus it is connected to |
| `p_gen` | `float` | *required* | Active power output [p.u. on system base] |
| `q_gen` | `float` | `0.0` | Reactive power output [p.u. on system base] |
| `v_setpoint` | `float` | `1.0` | Voltage setpoint [p.u.] (PV bus control) |
| `p_max` | `float \| None` | `None` | Maximum active power [p.u.] |
| `p_min` | `float \| None` | `None` | Minimum active power [p.u.] |
| `q_max` | `float \| None` | `None` | Maximum reactive power [p.u.] |
| `q_min` | `float \| None` | `None` | Minimum reactive power [p.u.] |
| `mbase` | `float` | `100.0` | Machine base MVA |
| `status` | `int` | `1` | 1=in-service, 0=out-of-service |
| `machine_id` | `str \| None` | `None` | Machine identifier of the source file |
| `order` | `float \| None` | `None` | Position among the generators |
| `name` | `str \| None` | `None` | Generator name |
| `tags` | `tuple[str, ...]` | `()` | Tags |
| `description` | `str \| None` | `None` | Free-text description |

### Machine Dynamics Fields (Stability/Fault Analysis)

All impedance values are in **p.u. on `mbase`**, not system base.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `xd_pu` | `float \| None` | `None` | Synchronous reactance Xd |
| `xdp_pu` | `float \| None` | `None` | Transient reactance Xd' |
| `xdpp_pu` | `float \| None` | `None` | Sub-transient reactance Xd'' |
| `xqpp_pu` | `float \| None` | `None` | Q-axis sub-transient reactance Xq'' |
| `x2_pu` | `float \| None` | `None` | Negative-sequence reactance X2 |
| `x0_pu` | `float \| None` | `None` | Zero-sequence reactance X0 |
| `ra_pu` | `float \| None` | `None` | Armature resistance Ra |
| `ta_s` | `float \| None` | `None` | Armature time constant Ta [seconds] |

### OpenDSS-Specific Fields

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `kv` | `float \| None` | `None` | Rated voltage [kV] |
| `connection` | `str \| None` | `None` | `"wye"` or `"delta"` |
| `model_type` | `int \| None` | `None` | Model code (1=const PQ, 3=const V behind Z) |
| `rneut` | `float \| None` | `None` | Grounding resistance [ohm] |
| `xneut` | `float \| None` | `None` | Grounding reactance [ohm] |

### Methods

| Method | Description |
|--------|-------------|
| `get_fault_reactance(xtype="xdqpp")` | Returns reactance for fault calculation. Types: `"xdqpp"` ((Xd''+Xq'')/2), `"xdpp"`, `"xdp"`, `"xd"` |
| `get_armature_resistance(frequency_hz=60.0)` | Returns Ra, or computes it from Xd'' and Ta. Pass `frequency_hz=50.0` for a 50 Hz system |

---

## Load

Electrical demand connected to a bus.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `id` | `str` | *required* | Unique id. See [Identity of Elements](#identity-of-elements) |
| `bus_id` | `str` | *required* | `id` of the bus it is connected to |
| `p_load` | `float` | *required* | Active power demand [p.u. on system base] |
| `q_load` | `float` | `0.0` | Reactive power demand [p.u. on system base] |
| `status` | `int` | `1` | 1=in-service, 0=out-of-service |
| `load_id` | `str \| None` | `None` | Load identifier of the source file |
| `kv` | `float \| None` | `None` | Rated voltage [kV] |
| `connection` | `str \| None` | `None` | `"wye"` or `"delta"` |
| `model_type` | `int \| None` | `None` | Load model code (1=const PQ, 2=const Z, 5=ZIP) |
| `order` | `float \| None` | `None` | Position among the loads |
| `name` | `str \| None` | `None` | Load name |
| `tags` | `tuple[str, ...]` | `()` | Tags |
| `description` | `str \| None` | `None` | Free-text description |

---

## Shunt

Shunt capacitor or reactor connected to a bus.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `id` | `str` | *required* | Unique id. See [Identity of Elements](#identity-of-elements) |
| `bus_id` | `str` | *required* | `id` of the bus it is connected to |
| `g_pu` | `float` | `0.0` | Shunt conductance [p.u.] |
| `b_pu` | `float` | `0.0` | Shunt susceptance [p.u.] (positive=capacitor, negative=reactor) |
| `status` | `int` | `1` | 1=in-service, 0=out-of-service |
| `shunt_id` | `str \| None` | `None` | Shunt identifier of the source file |
| `kv` | `float \| None` | `None` | Rated voltage [kV] |
| `connection` | `str \| None` | `None` | `"wye"` or `"delta"` |
| `num_steps` | `int \| None` | `None` | Switchable steps (absent for fixed shunts) |
| `order` | `float \| None` | `None` | Position among the shunts |
| `name` | `str \| None` | `None` | Shunt name |
| `tags` | `tuple[str, ...]` | `()` | Tags |
| `description` | `str \| None` | `None` | Free-text description |

---

## GeneratorCost

Cost functions for Optimal Power Flow (OPF) and Unit Commitment (UC).

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `id` | `str` | *required* | Unique id. See [Identity of Elements](#identity-of-elements) |
| `generator_id` | `str` | *required* | `id` of the generator |
| `model` | `int` | *required* | 1=piecewise linear, 2=polynomial |
| `startup` | `float` | `0.0` | Startup cost [$] |
| `shutdown` | `float` | `0.0` | Shutdown cost [$] |
| `coefficients` | `tuple[float, ...]` | `()` | Cost function parameters |
| `order` | `float \| None` | `None` | Position among the generator costs |
| `name` | `str \| None` | `None` | Name |
| `tags` | `tuple[str, ...]` | `()` | Tags |
| `description` | `str \| None` | `None` | Free-text description |

**Polynomial model (model=2):**

Coefficients are `[c_n, ..., c_1, c_0]` (highest degree first). Power in **MW**, cost in **$/hr**.

```
cost = c_n * P^n + ... + c_1 * P + c_0
```

**Piecewise linear model (model=1):**

Coefficients are break-point pairs: `[p_1, f_1, p_2, f_2, ...]` where (p_i, f_i) = (MW, $/hr).

---

## Status Enums

### VoltageStatus

Semantic classification of bus voltage levels.

| Value | Meaning | Condition (default thresholds) |
|-------|---------|-------------------------------|
| `CRITICAL_LOW` | Critically low voltage | V < 0.90 p.u. |
| `LOW` | Low voltage | 0.90 <= V < 0.95 p.u. |
| `NORMAL` | Normal voltage | 0.95 <= V <= 1.05 p.u. |
| `HIGH` | High voltage | 1.05 < V <= 1.10 p.u. |
| `CRITICAL_HIGH` | Critically high voltage | V > 1.10 p.u. |
| `NOT_CLASSIFIED` | No threshold judgment made | Limits not specified |

### LoadingStatus

Semantic classification of branch loading levels.

| Value | Meaning | Condition (default thresholds) |
|-------|---------|-------------------------------|
| `LIGHT` | Lightly loaded | Loading < 50% |
| `NORMAL` | Normal loading | 50% <= Loading < 80% |
| `HEAVY` | Heavily loaded | 80% <= Loading < 100% |
| `OVERLOAD` | Overloaded | Loading >= 100% |
| `NOT_CLASSIFIED` | No threshold judgment made | Rating not available |

**Properties of both enums:** `is_classified` (bool), `is_normal` (bool), `severity` (Severity enum). `VoltageStatus` also has `is_violation` and `is_critical`, and `LoadingStatus` has `is_overload` and `is_heavy_or_overload`.

---

## Scenario Data Models

These dataclasses represent power system scenarios — modifications to a base case that produce variant System objects. Used for N-1 contingency analysis, sensitivity studies, and parametric sweeps.

### Modification

A single modification to apply to power system elements.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `target` | `str` | *required* | Element collection: `"buses"`, `"branches"`, `"generators"`, `"loads"`, `"shunts"` |
| `match` | `dict[str, Any]` | *required* | Criteria to identify target elements (AND logic) |
| `set_values` | `dict[str, Any]` | *required* | Values to apply to matched elements |
| `description` | `str \| None` | `None` | Human-readable description |

> **JSON mapping:** `set_values` is serialized as `"set"` in JSON to avoid Python's built-in `set` keyword collision.

### ScenarioDefinition

A named scenario with a list of modifications.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `name` | `str` | *required* | Unique scenario name (used as dictionary key) |
| `modifications` | `list[Modification]` | `[]` | Ordered list of modifications to apply |
| `description` | `str \| None` | `None` | Human-readable description |

### ScenarioSet

A collection of scenarios built from a common base case.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `base` | `System` | *required* | Base case System |
| `scenarios` | `list[ScenarioDefinition]` | `[]` | List of scenario definitions |
| `base_case_path` | `str \| None` | `None` | Original file path (for JSON round-trip) |
| `name` | `str` | `""` | Optional name for this set |
| `description` | `str \| None` | `None` | Optional description |

**Properties:**

| Property | Type | Description |
|----------|------|-------------|
| `scenario_names` | `list[str]` | List of scenario names |
| `num_scenarios` | `int` | Number of scenarios (excluding base) |

**Methods:**

| Method | Returns | Description |
|--------|---------|-------------|
| `resolve()` | `dict[str, System]` | Produce independent System objects (includes `"base"` key). A value the element would not accept, such as `status=7`, raises `ValueError` with the name of the scenario |
| `from_json(path)` | `ScenarioSet` | Load from scenario `.psfg.json` file |
| `to_json(path)` | `None` | Write scenario definitions to file |
| `to_description()` | `str` | LLM-readable summary |

**Example:**

```python
from psforge_grid import ScenarioSet

# Load and resolve
scenario_set = ScenarioSet.from_json("contingencies.psfg.json")
systems = scenario_set.resolve()

for name, system in systems.items():
    print(f"{name}: {len(system.branches)} branches")

# Programmatic construction
from psforge_grid import Modification, ScenarioDefinition

mod = Modification(
    target="branches",
    match={"from_bus_id": "B1", "to_bus_id": "B5"},
    set_values={"status": 0},
)
scenario = ScenarioDefinition(name="N-1_Line_1-5", modifications=[mod])
scenario_set = ScenarioSet(base=systems["base"], scenarios=[scenario])
scenario_set.to_json("output.psfg.json", base_case_path="ieee14.psfg.json")
```

See [psforge JSON Format - Scenario Format](psforge-JSON-Format#scenario-format) for the file format specification.

---

## Diagram Data Models

These dataclasses store graphical layout information for single-line diagrams (schematic) and geographic coordinates (GIS). Both are optional — formats without layout data (e.g., PSS/E RAW, MATPOWER) leave these as `None`.

### Coordinate Systems

| Type | `"schematic"` | `"geographic"` |
|------|---------------|----------------|
| **Use** | Single-line diagram layout | Map / GIS visualization |
| **X axis** | Right is positive | East is positive (longitude) |
| **Y axis** | **Up is positive** (math convention) | **North is positive** (latitude) |
| **Units** | Integer (pixel-equivalent, Full HD aligned) | Degrees |
| **CRS** | Not applicable | Required (default: `EPSG:4326`) |

Schematic coordinates are normalized on import so that the short edge of the bounding box maps to 1920 (configurable), with 5% padding on each side. This aligns with Full HD resolution (1:1 at 1920×1080, 2× at 4K). Coordinates have no upper/lower bounds — the canvas expands in all directions when elements are added.

### DiagramData

Container for diagram layout information.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `coordinate_system` | `str` | `"schematic"` | `"schematic"` or `"geographic"` |
| `crs` | `str \| None` | `None` | CRS identifier (geographic only, e.g., `"EPSG:4326"`) |
| `normalization_ref` | `int` | `1920` | Short-edge reference size for schematic normalization |
| `bus_positions` | `dict[str, BusPosition]` | `{}` | `Bus.id` → position |
| `branch_routes` | `dict[str, BranchRoute]` | `{}` | `Branch.id` → route |
| `labels` | `list[DiagramLabel]` | `[]` | Text labels (parser support planned) |
| `import_meta` | `ImportMeta \| None` | `None` | Metadata for reverse normalization on export |

### BusPosition

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `x` | `int` | *required* | X coordinate |
| `y` | `int` | *required* | Y coordinate |
| `points` | `list[tuple[int,int]] \| None` | `None` | Multiple points for busbar rendering |

### BranchRoute

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `waypoints` | `list[tuple[int,int]]` | `[]` | Ordered (x, y) points from source to destination |

### DiagramLabel

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `element_type` | `str` | *required* | `"bus"`, `"branch"`, `"generator"`, or `"load"` |
| `element_id` | `str` | *required* | `id` of the parent element |
| `text_type` | `str` | *required* | `"name"`, `"code"`, `"voltage"`, or `"result"` |
| `offset_x` | `int` | `0` | Horizontal offset from parent |
| `offset_y` | `int` | `0` | Vertical offset from parent |
| `angle` | `float` | `0.0` | Counter-clockwise rotation [deg] |
| `visible` | `bool` | `True` | Display visibility |

> **Note:** No parser fills in labels yet. psforge JSON keeps them.

### Format Support

psforge JSON stores both diagrams. The other built-in formats do not read or write layout data: a system read from them has `None` in both fields.

**Example:**

```python
from psforge_grid import BranchRoute, BusPosition, DiagramData, System

system = System.from_raw("ieee14.raw")
system.diagram_schematic = DiagramData(
    bus_positions={"B1": BusPosition(x=200, y=900), "B2": BusPosition(x=600, y=900)},
    branch_routes={"BR1": BranchRoute(waypoints=[(200, 900), (600, 900)])},
)

# Round-trip via JSON
system.to_json("with_diagram.psfg.json")
loaded = System.from_json("with_diagram.psfg.json")
assert loaded.diagram_schematic.bus_positions["B1"].x == 200
```
