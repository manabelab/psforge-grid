# psforge JSON Format (.psfg.json)

The **psforge JSON format** (`.psfg.json`) is a human-readable, LLM-friendly file format for representing power system network data. It serves as psforge-grid's native interchange format, designed for transparent data exchange between tools, scripts, and AI-powered analysis workflows.

## Table of Contents

- [Design Goals](#design-goals)
- [Quick Example](#quick-example)
- [File Structure](#file-structure)
  - [Metadata](#metadata)
  - [Identity Fields](#identity-fields)
  - [System](#system)
  - [Buses](#buses)
  - [Branches](#branches)
  - [Generators](#generators)
  - [Loads](#loads)
  - [Shunts](#shunts)
  - [Generator Costs](#generator-costs)
  - [Diagrams](#diagrams)
- [Reading Version 1.x Files](#reading-version-1x-files)
- [Field Naming Conventions](#field-naming-conventions)
- [None Handling: "Optional + None = Source Not Provided"](#none-handling)
- [Writer Options](#writer-options)
- [Scenario Format](#scenario-format)
- [Usage with Python API](#usage-with-python-api)
- [Usage with CLI](#usage-with-cli)
- [Comparison with Other Formats](#comparison-with-other-formats)
- [Format Validation](#format-validation)

---

## Design Goals

The `.psfg.json` format is built on psforge's [LLM Affinity Design Principles](https://github.com/manabelab/psforge-grid#llm-affinity-design):

| Principle | How `.psfg.json` Achieves It |
|-----------|------------------------------|
| **Explicit over Implicit** | Unit suffixes in many field names (`_pu`, `_kv`, `_mva`), explicit `bus_type` codes, references by readable ids |
| **Compact Representation** | `omit_none=True` by default — omits fields the source format did not provide |
| **Semantic Annotation** | `bus_type` (1=PQ, 2=PV, 3=Slack), `status` (1=in-service, 0=out-of-service) |
| **Self-Documenting** | `metadata` block identifies format and version; `description` fields for context |
| **Progressive Disclosure** | Core fields always present; advanced fields (zero-sequence, dynamics) appear only when source data provides them |

---

## Quick Example

A minimal 3-bus system in `.psfg.json`:

```json
{
  "metadata": {
    "format": "psforge-grid",
    "version": "2.0",
    "created": "2027-01-15T12:00:00+00:00"
  },
  "system": {
    "name": "3-bus example",
    "base_mva": 100.0,
    "case_time": "2026-08"
  },
  "buses": [
    {"id": "B1", "bus_type": 3, "v_magnitude": 1.04, "v_angle": 0.0, "base_kv": 230.0, "area": 1, "zone": 1, "v_max": 1.1, "v_min": 0.9},
    {"id": "B2", "bus_type": 2, "v_magnitude": 1.025, "v_angle": -0.087, "base_kv": 230.0, "area": 1, "zone": 1, "v_max": 1.1, "v_min": 0.9},
    {"id": "B3", "bus_type": 1, "v_magnitude": 0.985, "v_angle": -0.12, "base_kv": 230.0, "area": 1, "zone": 1, "v_max": 1.1, "v_min": 0.9, "tags": ["area:west"]}
  ],
  "branches": [
    {"id": "BR1", "from_bus_id": "B1", "to_bus_id": "B2", "r_pu": 0.01, "x_pu": 0.085, "b_pu": 0.176, "tap_ratio": 1.0, "shift_angle": 0.0, "rate_a": 250.0, "status": 1},
    {"id": "BR2", "from_bus_id": "B2", "to_bus_id": "B3", "r_pu": 0.017, "x_pu": 0.092, "b_pu": 0.158, "tap_ratio": 1.0, "shift_angle": 0.0, "rate_a": 250.0, "status": 1}
  ],
  "generators": [
    {"id": "G1", "bus_id": "B1", "p_gen": 0.5, "q_gen": 0.3, "v_setpoint": 1.04, "mbase": 200.0, "status": 1},
    {"id": "G2", "bus_id": "B2", "p_gen": 0.75, "q_gen": 0.2, "v_setpoint": 1.025, "mbase": 100.0, "status": 1}
  ],
  "loads": [
    {"id": "LD1", "bus_id": "B3", "p_load": 1.25, "q_load": 0.5, "status": 1}
  ],
  "shunts": []
}
```

---

## File Structure

A `.psfg.json` file is a single JSON object with the following top-level keys:

```
{
  "metadata":           { ... },    // Required — format identification
  "system":             { ... },    // System-level parameters
  "buses":              [ ... ],    // Network nodes
  "branches":           [ ... ],    // Transmission lines and transformers
  "generators":         [ ... ],    // Generation units
  "loads":              [ ... ],    // Electrical demand
  "shunts":             [ ... ],    // Shunt capacitors and reactors
  "generator_costs":    [ ... ],    // Optional — OPF/UC cost functions
  "diagram_schematic":  { ... },    // Optional — single-line diagram layout
  "diagram_geographic": { ... }     // Optional — geographic coordinates
}
```

The writer always writes the keys down to `shunts`, as empty arrays (`[]`) if there is nothing in them, and omits the optional ones. When a file is read, a missing array counts as empty, without a warning. Write all of them if you create files by hand or with another tool, so that a forgotten one is easier to see.

---

### Metadata

The `metadata` object identifies the file format and prevents accidental loading of other JSON files (e.g., pglib-uc datasets).

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `format` | string | Yes | Must be `"psforge-grid"` |
| `version` | string | Yes | Format version. Currently `"2.0"`. A file without it is read as 1.0 |
| `created` | string | No | ISO 8601 UTC timestamp of file creation |

```json
{
  "metadata": {
    "format": "psforge-grid",
    "version": "2.0",
    "created": "2027-01-15T03:23:45.332892+00:00"
  }
}
```

**Validation**: The `JsonParser` checks that `metadata.format` is `"psforge-grid"` to ensure the file is in psforge's native format. Other JSON-based power system formats (pglib-uc, PowerModels, pandapower, etc.) will be supported through dedicated parsers in future releases.

---

### Identity Fields

Every element of every type has these fields:

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `id` | string | — | **Required.** Letters `A-Z a-z`, digits and `_` only. Unique across the whole file, all element types combined |
| `order` | float | — | Position among the elements of the same type. Elements are sorted by it on load; those without one come last |
| `name` | string | — | Free-text name |
| `tags` | array of strings | — | Labels for grouping, by convention `"key:value"`, e.g. `["area:west", "kv:500"]`. Omitted when empty |
| `description` | string | — | Free-text description |

Elements refer to each other by `id`. The tables below list only the other fields of each type.

---

### System

System-level parameters that apply to the entire network.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `name` | string | `""` | System name |
| `id` | string | — | Case identifier, same characters as element ids |
| `order` | float | — | Sort order within a collection of cases |
| `tags` | array of strings | — | Tags of the case |
| `case_time` | string | — | Point in time the data represents, e.g. `"2026-08"`. See [Data Model](Data-Model#case-time) |
| `base_mva` | float | `100.0` | System base MVA for per-unit conversion |
| `frequency_hz` | float | — | System frequency [Hz] (50 or 60). Omitted if source did not provide |
| `description` | string | — | Free-text description for LLM context |

```json
{
  "system": {
    "name": "ieee14.raw",
    "base_mva": 100.0,
    "frequency_hz": 60.0,
    "description": "IEEE 14 Bus Test Case"
  }
}
```

---

### Buses

Network nodes (substations, junctions).

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `bus_type` | int | — | **Required.** Bus type code (see table below) |
| `v_magnitude` | float | `1.0` | Voltage magnitude [p.u.] |
| `v_angle` | float | `0.0` | Voltage angle [rad] |
| `base_kv` | float | `1.0` | Base voltage [kV] |
| `area` | int | `1` | Area number (interchange control) |
| `zone` | int | `1` | Zone number (administrative grouping) |
| `v_max` | float | `1.1` | Maximum voltage limit [p.u.] |
| `v_min` | float | `0.9` | Minimum voltage limit [p.u.] |
| `number` | int | — | Bus number, for formats that identify buses by number. Unique if given |

**Bus Type Codes:**

| Code | Name | Description |
|------|------|-------------|
| `1` | PQ | Load bus — P and Q are specified |
| `2` | PV | Generator bus — P and V magnitude are specified |
| `3` | Slack (Swing) | Reference bus — V magnitude and angle are specified |
| `4` | Isolated | Disconnected from the network |

> **Note:** Voltage angles are stored in **radians**, not degrees. This matches the internal representation used by power flow solvers. Use `math.degrees()` for display.

---

### Branches

Transmission lines and transformers. Represented using the standard pi-model.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `from_bus_id` | string | — | **Required.** `id` of the sending-end bus |
| `to_bus_id` | string | — | **Required.** `id` of the receiving-end bus |
| `r_pu` | float | — | **Required.** Positive-sequence series resistance [p.u. on system base] |
| `x_pu` | float | — | **Required.** Positive-sequence series reactance [p.u. on system base] |
| `b_pu` | float | `0.0` | Total line charging susceptance [p.u.] (full B, split as B/2 at each end in pi-model) |
| `tap_ratio` | float | `1.0` | Off-nominal tap ratio. For transformers: V_from / V_to |
| `shift_angle` | float | `0.0` | Phase shift angle [rad] (phase-shifting transformers) |
| `rate_a` | float | — | Continuous (normal) thermal rating [MVA] |
| `rate_b` | float | — | Short-term thermal rating [MVA] |
| `rate_c` | float | — | Emergency thermal rating [MVA] |
| `angmin` | float | — | Minimum angle difference [rad] |
| `angmax` | float | — | Maximum angle difference [rad] |
| `status` | int | `1` | 1 = in-service, 0 = out-of-service |
| `circuit_id` | string | — | Circuit identifier of the source file |
| `is_xfmr` | bool | — | Explicit transformer flag from source format. `true` if source explicitly identified this as a transformer |

**Transformer-Specific Fields** (present only for transformers or when source format provides):

| Field | Type | Description |
|-------|------|-------------|
| `winding_connection` | string | `"wye-wye"`, `"delta-wye"`, `"wye-delta"`, or `"delta-delta"` |
| `nomv_from` | float | From-side winding nominal voltage [kV] |
| `nomv_to` | float | To-side winding nominal voltage [kV] |
| `sbase_mva` | float | Transformer rated capacity [MVA] |
| `mag_g` | float | Magnetizing conductance [p.u. on system base] |
| `mag_b` | float | Magnetizing susceptance [p.u. on system base] |
| `reg_control_mode` | string | Voltage regulation mode: `"secondary"` or `"primary"` |
| `reg_target_voltage_pu` | float | Target voltage for regulation [p.u.] |
| `tap_max` | float | Maximum tap ratio limit |
| `tap_min` | float | Minimum tap ratio limit |

**Zero-Sequence Fields** (for unbalanced fault analysis):

| Field | Type | Description |
|-------|------|-------------|
| `r0_pu` | float | Zero-sequence series resistance [p.u.] |
| `x0_pu` | float | Zero-sequence series reactance [p.u.] |
| `b0_pu` | float | Zero-sequence total charging susceptance [p.u.] |

**Transformer Identification:**

A branch is identified as a transformer when any of the following is true:
1. `is_xfmr` is `true` (explicit flag from source format)
2. `tap_ratio` is not `1.0`
3. `shift_angle` is not `0.0`

**Example — Transmission Line:**

```json
{
  "id": "BR7",
  "from_bus_id": "B4", "to_bus_id": "B5",
  "r_pu": 0.01, "x_pu": 0.085, "b_pu": 0.176,
  "tap_ratio": 1.0, "shift_angle": 0.0,
  "rate_a": 250.0, "rate_b": 250.0, "rate_c": 250.0,
  "status": 1, "circuit_id": "1"
}
```

**Example — Transformer:**

```json
{
  "id": "BR18",
  "from_bus_id": "B1", "to_bus_id": "B4",
  "r_pu": 0.0, "x_pu": 0.0576, "b_pu": 0.0,
  "tap_ratio": 1.0, "shift_angle": 0.0,
  "status": 1, "circuit_id": "1",
  "sbase_mva": 100.0, "is_xfmr": true
}
```

---

### Generators

Generation units connected to buses.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `bus_id` | string | — | **Required.** `id` of the bus it is connected to |
| `p_gen` | float | — | **Required.** Active power output [p.u. on system base] |
| `q_gen` | float | `0.0` | Reactive power output [p.u. on system base] |
| `v_setpoint` | float | `1.0` | Voltage magnitude setpoint [p.u.] for PV bus control |
| `p_max` | float | — | Maximum active power [p.u.] |
| `p_min` | float | — | Minimum active power [p.u.] |
| `q_max` | float | — | Maximum reactive power [p.u.] |
| `q_min` | float | — | Minimum reactive power [p.u.] |
| `mbase` | float | `100.0` | Machine base MVA. Machine-specific impedances (xd, xdp, etc.) are in p.u. on this base |
| `status` | int | `1` | 1 = in-service, 0 = out-of-service |
| `machine_id` | string | — | Machine identifier of the source file |

**Machine Dynamics Fields** (for transient stability / fault analysis):

| Field | Type | Unit | Description |
|-------|------|------|-------------|
| `xd_pu` | float | p.u. on mbase | Synchronous reactance Xd |
| `xdp_pu` | float | p.u. on mbase | Transient reactance Xd' |
| `xdpp_pu` | float | p.u. on mbase | Sub-transient reactance Xd'' |
| `xqpp_pu` | float | p.u. on mbase | Q-axis sub-transient reactance Xq'' |
| `x2_pu` | float | p.u. on mbase | Negative-sequence reactance X2 |
| `x0_pu` | float | p.u. on mbase | Zero-sequence reactance X0 |
| `ra_pu` | float | p.u. on mbase | Armature resistance Ra |
| `ta_s` | float | seconds | Armature time constant Ta |

**OpenDSS-Specific Fields** (present when imported from OpenDSS):

| Field | Type | Description |
|-------|------|-------------|
| `kv` | float | Rated voltage [kV] |
| `connection` | string | `"wye"` or `"delta"` |
| `model_type` | int | OpenDSS model code (1=constant PQ, 3=constant V behind Z, etc.) |
| `rneut` | float | Grounding resistance [ohm] |
| `xneut` | float | Grounding reactance [ohm] |

**Example:**

```json
{
  "id": "G1",
  "bus_id": "B1",
  "p_gen": 0.719,
  "q_gen": 0.240,
  "v_setpoint": 1.0,
  "q_max": 3.0, "q_min": -3.0,
  "mbase": 260.0,
  "status": 1,
  "machine_id": "1"
}
```

---

### Loads

Electrical demand connected to buses.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `bus_id` | string | — | **Required.** `id` of the bus it is connected to |
| `p_load` | float | — | **Required.** Active power demand [p.u. on system base] |
| `q_load` | float | `0.0` | Reactive power demand [p.u. on system base] |
| `status` | int | `1` | 1 = in-service, 0 = out-of-service |
| `load_id` | string | — | Load identifier of the source file |
| `kv` | float | — | Rated voltage [kV] |
| `connection` | string | — | `"wye"` or `"delta"` |
| `model_type` | int | — | Load model code (OpenDSS: 1=constant PQ, 2=constant Z, 5=ZIP, etc.) |

**Example:**

```json
{
  "id": "LD4",
  "bus_id": "B5",
  "p_load": 1.25,
  "q_load": 0.5,
  "status": 1,
  "load_id": "1"
}
```

---

### Shunts

Shunt capacitors and reactors connected to buses.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `bus_id` | string | — | **Required.** `id` of the bus it is connected to |
| `g_pu` | float | `0.0` | Shunt conductance [p.u. on system base] |
| `b_pu` | float | `0.0` | Shunt susceptance [p.u. on system base]. Positive = capacitor, negative = reactor |
| `status` | int | `1` | 1 = in-service, 0 = out-of-service |
| `shunt_id` | string | — | Shunt identifier of the source file |
| `kv` | float | — | Rated voltage [kV] |
| `connection` | string | — | `"wye"` or `"delta"` |
| `num_steps` | int | — | Number of switchable steps (absent for fixed shunts) |

**Example:**

```json
{
  "id": "SH1",
  "bus_id": "B9",
  "g_pu": 0.0,
  "b_pu": 0.19,
  "status": 1,
  "shunt_id": "1"
}
```

> **Note:** Reactive power injection at nominal voltage: Q = V^2 x B. For `b_pu = 0.19` at 1.0 p.u. voltage, the shunt injects 19 Mvar (on 100 MVA base).

---

### Generator Costs

Cost functions for Optimal Power Flow (OPF) and Unit Commitment (UC) formulations.

This array is **optional** — it is omitted entirely when no cost data is available.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `generator_id` | string | — | **Required.** `id` of the generator |
| `model` | int | — | **Required.** Cost model type: `1` = piecewise linear, `2` = polynomial |
| `startup` | float | `0.0` | Startup cost [$] |
| `shutdown` | float | `0.0` | Shutdown cost [$] |
| `coefficients` | array | `[]` | Cost function parameters (see below) |

**Polynomial Model (model = 2):**

Coefficients are ordered highest-degree first: `[c_n, c_{n-1}, ..., c_1, c_0]`

Cost = c_n * P^n + c_{n-1} * P^{n-1} + ... + c_1 * P + c_0

where P is in **MW** (not per-unit) and cost is in **$/hr**.

```json
{
  "id": "GC1",
  "generator_id": "G1",
  "model": 2,
  "startup": 500.0,
  "shutdown": 0.0,
  "coefficients": [0.04, 20.0, 100.0]
}
```

This represents: cost = 0.04 * P^2 + 20 * P + 100 $/hr

**Piecewise Linear Model (model = 1):**

Coefficients are (MW, $/hr) break-point pairs: `[p_1, f_1, p_2, f_2, ...]`

```json
{
  "id": "GC2",
  "generator_id": "G2",
  "model": 1,
  "coefficients": [0.0, 0.0, 100.0, 2000.0, 200.0, 4500.0]
}
```

---

### Diagrams

`diagram_schematic` and `diagram_geographic` hold layout data, keyed by element `id`. Both are omitted when there is none. The fields are described in [Data Model](Data-Model#diagram-data-models).

```json
{
  "diagram_schematic": {
    "coordinate_system": "schematic",
    "normalization_ref": 1920,
    "bus_positions": {"B1": {"x": 200, "y": 900}, "B2": {"x": 600, "y": 900}},
    "branch_routes": {"BR1": {"waypoints": [[200, 900], [600, 900]]}}
  }
}
```

---

## Reading Version 1.x Files

psforge-grid 0.10 and earlier wrote version 1.0, which identified buses by an integer `bus_id`. Those files can still be read. They are converted in memory, and writing the system makes a 2.0 file:

```bash
psforge-grid convert old.psfg.json new.psfg.json
```

| Version 1.x | Version 2.0 |
|-------------|-------------|
| bus `bus_id: 14` | `id: "B14"`, `number: 14` |
| branch `from_bus: 1`, `to_bus: 5` | `id: "BR{position}"`, `from_bus_id: "B1"`, `to_bus_id: "B5"` |
| generator `bus_id: 1`, `gen_id: "1"` | `id: "G{position}"`, `bus_id: "B1"`, `machine_id: "1"` |
| load, shunt `bus_id: 5` | `id: "LD{position}"` or `"SH{position}"`, `bus_id: "B5"` |
| generator cost `gen_index: 0` | `id: "GC{position}"`, `generator_id: "G1"` |

> **psforge-grid 0.10.0 does not refuse a 2.0 file.** It skips every element and returns an empty system, which only `parse_report` shows. Convert files when every program that reads them is on 0.11.

**Scenario files are not converted.** Their `match` and `set` use field names, so replace the old ones by hand. See [Migrating to 0.11](Migration-Guide#scenario-files).

---

## Field Naming Conventions

Field names use **snake_case**, and are the same as in the Python classes. Many have a unit suffix:

| Suffix | Unit | Examples |
|--------|------|----------|
| `_pu` | Per-unit (on system base unless noted otherwise) | `r_pu`, `x_pu`, `xdpp_pu` (on `mbase`) |
| `_kv` | Kilovolts | `base_kv` |
| `_mva` | Megavolt-amperes | `sbase_mva`, `base_mva` |
| `_hz` | Hertz | `frequency_hz` |
| `_s` | Seconds | `ta_s` |
| *(none)* | See the table of the element | `v_magnitude` [p.u.], `p_gen` [p.u.], `rate_a` [MVA], `nomv_from` [kV], `status` (code) |

> **Note on power fields:** `p_gen`, `q_gen`, `p_load`, `q_load` are in per-unit on `base_mva`, even though the field name does not include `_pu`. This follows the convention that power values in system data are always on the system base. Generator cost `coefficients`, however, use **MW** (as is standard in OPF formulations).

> **Note on angles:** Voltage angles (`v_angle`, `shift_angle`, `angmin`, `angmax`) are in **radians**. This matches the internal representation used by Newton-Raphson power flow solvers.

---

## None Handling

### "Optional + None = Source Not Provided"

psforge-grid's data models serve as a **universal interchange format** across multiple file formats (PSS/E RAW, MATPOWER, OpenDSS .dss). Each format provides different subsets of information.

The key principle:

- **`None` means "the source format did not provide this value"** — not "zero", not "unknown", not "use default"
- Fields with concrete defaults (e.g., `v_magnitude = 1.0`) are always present
- Fields with `None` defaults are **omitted from JSON** when `omit_none=True` (the default)

**Example — PSS/E RAW does not provide winding connection type:**

```json
{
  "id": "BR8",
  "from_bus_id": "B4", "to_bus_id": "B7",
  "r_pu": 0.0, "x_pu": 0.20912, "b_pu": 0.0,
  "tap_ratio": 0.978, "shift_angle": 0.0,
  "status": 1, "is_xfmr": true
}
```

The absence of `winding_connection` tells consumers that the source data did not specify it — as opposed to `"winding_connection": null` which carries the same semantic meaning but is more verbose.

**Example — a source that provides the winding connection:**

```json
{
  "id": "BR8",
  "from_bus_id": "B4", "to_bus_id": "B7",
  "r_pu": 0.0, "x_pu": 0.20912, "b_pu": 0.0,
  "tap_ratio": 0.978, "shift_angle": 0.0,
  "status": 1, "is_xfmr": true,
  "winding_connection": "wye-wye",
  "nomv_from": 500.0, "nomv_to": 230.0,
  "sbase_mva": 300.0
}
```

This enables **lossless cross-format conversion**: a round trip through `.psfg.json` preserves whatever the source format provided, and nothing is invented for what it did not.

---

## Writer Options

The `JsonWriter` and `write_json()` function accept these parameters:

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `omit_none` | bool | `True` | Omit fields with `None` values for compact output |
| `indent` | int | `2` | JSON indentation level (spaces) |

```python
from psforge_grid import System
from psforge_grid.io import write_json

system = System.from_raw("ieee14.raw")

# Compact (default) — recommended for most use cases
write_json(system, "output.psfg.json")

# Verbose — shows all fields explicitly (useful for schema exploration)
write_json(system, "output.psfg.json", omit_none=False)

# Minimal indentation — smaller file size
write_json(system, "output.psfg.json", indent=1)
```

---

## Scenario Format

The **scenario format** defines a base case plus differential modifications, enabling efficient representation of N-1 contingencies, parametric studies, and sensitivity analyses.

Scenario files use the same `.psfg.json` extension but are distinguished by the `format` field in metadata.

### Structure

```json
{
  "metadata": {
    "format": "psforge-grid-scenario",
    "version": "1.0"
  },
  "base_case": "ieee14.psfg.json",
  "scenarios": [
    {
      "name": "scenario_name",
      "description": "Human-readable description",
      "modifications": [
        {
          "target": "branches",
          "match": {"from_bus_id": "B1", "to_bus_id": "B5"},
          "set": {"status": 0}
        }
      ]
    }
  ]
}
```

### Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `metadata.format` | string | Yes | Must be `"psforge-grid-scenario"` |
| `metadata.version` | string | Yes | Currently `"1.0"` |
| `base_case` | string | Yes | Path to the base case, relative to the scenario file. Any format `System.from_file()` reads |
| `scenarios` | array | Yes | List of scenario definitions |

### Scenario Definition

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `name` | string | Yes | Scenario name (used as dictionary key when loading) |
| `description` | string | No | Human-readable description |
| `modifications` | array | Yes | List of modifications to apply to the base case |

### Modification Object

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `target` | string | Yes | Component type: `"buses"`, `"branches"`, `"generators"`, `"loads"`, or `"shunts"` |
| `match` | object | Yes | Field-value pairs that identify which elements to modify (AND logic) |
| `set` | object | Yes | Field-value pairs to apply to matched elements |

### Example: N-1 Contingency Analysis

```json
{
  "metadata": {
    "format": "psforge-grid-scenario",
    "version": "1.0"
  },
  "base_case": "ieee14.psfg.json",
  "scenarios": [
    {
      "name": "N-1_Line_1-5",
      "description": "Line 1-5 outage",
      "modifications": [
        {
          "target": "branches",
          "match": {"from_bus_id": "B1", "to_bus_id": "B5"},
          "set": {"status": 0}
        }
      ]
    },
    {
      "name": "N-1_Line_2-3",
      "description": "Line 2-3 outage",
      "modifications": [
        {
          "target": "branches",
          "match": {"from_bus_id": "B2", "to_bus_id": "B3"},
          "set": {"status": 0}
        }
      ]
    },
    {
      "name": "heavy_load_bus14",
      "description": "Double load at bus 14",
      "modifications": [
        {
          "target": "loads",
          "match": {"bus_id": "B14"},
          "set": {"p_load": 0.298, "q_load": 0.1}
        }
      ]
    }
  ]
}
```

### Loading Scenarios in Python

```python
from psforge_grid.io import ScenarioSet

# Returns dict: {"base": System, "N-1_Line_1-5": System, ...}
scenarios = ScenarioSet.from_json("ieee14_contingencies.psfg.json").resolve()

base = scenarios["base"]           # Unmodified base case
n1 = scenarios["N-1_Line_1-5"]    # Line 1-5 tripped (status=0)
heavy = scenarios["heavy_load_bus14"]  # Load doubled at bus 14
```

`resolve()` builds one independent `System` per scenario, plus `"base"`. The base case can be in any format `System.from_file()` reads, e.g. `"base_case": "ieee14.raw"`. Parsers generate the same ids for the same file, so `match` can also name an element directly: `"match": {"id": "BR2"}`.

### Validation Rules

| Error Condition | Error Type |
|----------------|------------|
| `format` is not `"psforge-grid-scenario"` | `ValueError` |
| Base case file not found | `FileNotFoundError` |
| Invalid `target` (not buses/branches/generators/loads/shunts) | `ValueError` |
| No elements matched the `match` criteria | `ValueError` from `resolve()` |
| Invalid field name in `set` | `ValueError` from `resolve()` |
| A value in `set` that the element does not accept, such as `"status": 7` | `ValueError` from `resolve()` |

---

## Usage with Python API

### Writing

```python
from psforge_grid import System

# Load from any format, export to .psfg.json
system = System.from_raw("ieee14.raw")
system.to_json("ieee14.psfg.json")

# Or using the io module directly
from psforge_grid.io import write_json
write_json(system, "ieee14.psfg.json", omit_none=True, indent=2)
```

### Reading

```python
from psforge_grid import System

# Direct method
system = System.from_json("ieee14.psfg.json")

# Auto-detection by extension
system = System.from_file("ieee14.psfg.json")

# Or using the io module directly
from psforge_grid.io import parse_json
system = parse_json("ieee14.psfg.json")
```

### Format Conversion

```python
# PSS/E RAW → psforge JSON
system = System.from_raw("ieee14.raw")
system.to_json("ieee14.psfg.json")

# MATPOWER → psforge JSON
system = System.from_matpower("case14.m")
system.to_json("case14.psfg.json")

# psforge JSON → any format
system = System.from_json("data.psfg.json")
system.to_raw("output.raw")
system.to_matpower("output.m")
```

---

## Usage with CLI

```bash
# Convert any format to .psfg.json
psforge-grid convert ieee14.raw ieee14.psfg.json

# View system info from .psfg.json
psforge-grid info ieee14.psfg.json

# Show buses with filtering
psforge-grid show ieee14.psfg.json buses --where "v_magnitude<0.95"

# Compare two files
psforge-grid diff ieee14.psfg.json modified.psfg.json

# Generate natural language description
psforge-grid describe ieee14.psfg.json --detail full
```

---

## Comparison with Other Formats

| Feature | .psfg.json | PSS/E RAW | MATPOWER .m | pandapower JSON |
|---------|-----------|-----------|-------------|-----------------|
| **Human-readable** | Yes | Partially (fixed-column) | Partially (MATLAB) | Yes |
| **LLM-friendly** | Yes (designed for) | No (positional parsing) | No (MATLAB syntax) | Partially |
| **Field names** | snake_case with units | Positional columns | MATLAB variable names | snake_case |
| **Cross-format fields** | All formats supported | PSS/E only | MATPOWER only | pandapower only |
| **None = not provided** | Yes (core design) | N/A | N/A | No |
| **Scenario support** | Built-in | No | No | No |
| **Format validation** | `"format": "psforge-grid"` | Header parsing | Function name | No |
| **Zero-sequence data** | Optional fields | Separate section | Not supported | Separate table |
| **Generator dynamics** | Optional fields | Not in RAW | Not supported | Not supported |

---

## Format Validation

| Problem in the file | What happens |
|---------------------|--------------|
| Not valid JSON, or `metadata.format` is not `"psforge-grid"` | `FileFormatError` |
| Two elements with the same `id` (in a 1.x file, two buses with the same number) | `DuplicateIdError` |
| An element without a required field, with an unknown field, or with a value that is not allowed | The element is skipped, with a `ParseWarning`. With `strict=True`, `MalformedRecordError` |
| A reference to an element that does not exist, or a wrong `case_time` | `ValidationWarning`. The data is kept as it is |

An unknown field is a reason to skip an element because it is most likely a misspelled one. See [Supported Formats](Supported-Formats#when-a-file-cannot-be-read) for how to handle these errors and warnings.
