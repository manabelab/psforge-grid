# CLI Reference

The `psforge-grid` CLI provides tools for inspecting, converting, validating, and comparing power system data files.

## Global Options

| Option | Description |
|--------|-------------|
| `--version`, `-V` | Show version and exit |
| `--help` | Show help message and exit |

## Commands

- [`info`](#info) - Display system summary
- [`show`](#show) - Display element details, filtered by id, tag or value
- [`validate`](#validate) - Check data consistency
- [`convert`](#convert) - Convert between formats
- [`describe`](#describe) - Generate natural language description
- [`diff`](#diff) - Compare two power system files
- [`scenario list`](#scenario-list) - List scenarios in a scenario file

All commands accept any [supported format](Supported-Formats) as input (auto-detected by file extension).

---

## info

Display summary information about a power system.

```
psforge-grid info [OPTIONS] INPUT_FILE
```

**Arguments:**

| Argument | Description |
|----------|-------------|
| `INPUT_FILE` | Path to power system file (`.raw`, `.m`, `.dss`, `.psfg.json`) |

**Options:**

| Option | Default | Description |
|--------|---------|-------------|
| `--format`, `-f` | `table` | Output format: `table`, `json`, `summary`, `csv` |
| `--output`, `-o` | stdout | Write output to file |
| `--verbose`, `-v` | 0 | Increase verbosity (stackable: `-v`, `-vv`, `-vvv`) |

**Examples:**

```bash
# Default table format
psforge-grid info ieee14.raw

# JSON for LLM/API consumption
psforge-grid info ieee14.raw -f json

# Compact summary (token-efficient for LLMs)
psforge-grid info ieee14.raw -f summary

# Save to file
psforge-grid info ieee14.raw -f json -o system_info.json
```

---

## show

Display detailed element information with optional filtering.

```
psforge-grid show [OPTIONS] INPUT_FILE ELEMENT [ELEMENT_ID]
```

**Arguments:**

| Argument | Description |
|----------|-------------|
| `INPUT_FILE` | Path to power system file |
| `ELEMENT` | Element type: `buses`, `branches`, `generators`, `loads`, `shunts`, `generator_costs`, `all` |
| `ELEMENT_ID` | (Optional) Show only the element with this [id](Data-Model#identity-of-elements), e.g. `B14`, `BR3`, `G1`. For generators, loads and shunts, the id of a bus shows everything of that type at the bus; for generator costs, the id of a generator works as well |

**Options:**

| Option | Default | Description |
|--------|---------|-------------|
| `--where`, `-w` | — | Filter expression (see [Filter Syntax](#filter-syntax)) |
| `--tag`, `-t` | — | Show only elements with this tag, on the element itself or on a bus it is connected to. Repeat the option to require several tags |
| `--format`, `-f` | `table` | Output format: `table`, `json`, `summary`, `csv` |
| `--output`, `-o` | stdout | Write output to file |
| `--verbose`, `-v` | 0 | Increase verbosity |

**Examples:**

```bash
# Show all buses
psforge-grid show ieee14.raw buses

# Show one bus
psforge-grid show ieee14.raw buses B14

# Show the loads at bus B5
psforge-grid show ieee14.raw loads B5

# Show all generators in JSON
psforge-grid show ieee14.raw generators -f json

# Show the loads of an area. The tag can be on the buses
psforge-grid show areas.psfg.json loads --tag area:south

# Show the tie lines between two areas
psforge-grid show areas.psfg.json branches --tag area:south --tag area:north

# Show every element type. With -f json, this is one JSON object
psforge-grid show ieee14.raw all -f json
```

Output of `psforge-grid show ieee14.raw branches BR3 -f json`:

```json
{
  "branches": [
    {
      "id": "BR3",
      "from_bus_id": "B2",
      "to_bus_id": "B3",
      "r_pu": 0.04699,
      "x_pu": 0.19797,
      "b_pu": 0.0438,
      "rate_a_mva": 145.0,
      "in_service": true
    }
  ]
}
```

### Filter Syntax

The `--where` option filters elements by field expressions:

```
--where "field_name<operator>value"
```

`field_name` is a field of the element as listed in [Data Model](Data-Model), not a column heading of the output: `v_magnitude`, not `v_pu`. Values are compared in the unit of that field, so powers are in per unit.

**Supported operators:** `<`, `>`, `<=`, `>=`, `==`, `!=`

An element without a value in that field is never shown, also with `!=`. A field name that does not exist therefore gives an empty result, not an error.

**Examples:**

```bash
# Low voltage buses (voltage < 0.95 pu)
psforge-grid show ieee14.raw buses --where "v_magnitude<0.95"

# Find slack bus
psforge-grid show ieee14.raw buses --where "bus_type==3"

# Out-of-service elements
psforge-grid show ieee14.raw branches --where "status!=1"

# Branches connected to bus B1 at the sending end
psforge-grid show ieee14.raw branches -w "from_bus_id==B1"

# Large generators (more than 0.5 pu)
psforge-grid show ieee14.raw generators -w "p_gen>0.5"
```

---

## validate

Validate power system data for consistency.

```
psforge-grid validate [OPTIONS] INPUT_FILE
```

**Arguments:**

| Argument | Description |
|----------|-------------|
| `INPUT_FILE` | Path to power system file |

**Options:**

| Option | Default | Description |
|--------|---------|-------------|
| `--strict` | off | Report voltages below 0.8 pu or above 1.2 pu as errors, and buses that nothing refers to as warnings. Other warnings stay warnings |
| `--format`, `-f` | `table` | Output format: `table`, `json`, `summary` |
| `--verbose`, `-v` | 0 | Increase verbosity |

**Checks performed:**

| Check | Severity | Description |
|-------|----------|-------------|
| References | Error | A branch, generator, load, shunt or generator cost refers to an element that does not exist |
| `case_time` | Error | Not in the [accepted form](Data-Model#case-time), or not a real date |
| PV bus generators | Error | A PV bus (`bus_type=2`) has no generator in service |
| Negative reactance | Error | A branch has `x_pu` below 0 |
| Negative resistance | Warning | A branch has `r_pu` below 0 |
| Slack bus | Warning | There is no slack bus (`bus_type=3`), or more than one. Only a power flow needs one |
| Voltage range | Warning | A voltage magnitude is outside 0.9 to 1.1 pu. With `--strict`, outside 0.8 to 1.2 pu is an error |
| Unused buses | Warning | Only with `--strict`: no branch, generator or load refers to the bus |
| File contents | Warning | Records that were not read, or data that was not interpreted |
| Missing data | Warning | Branches without a rating, or generators without a sub-transient reactance |

A file with a duplicate id, or with two buses of the same number, cannot be read at all. Every command then prints the error and exits with code 1.

**Examples:**

```bash
# Basic validation
psforge-grid validate ieee14.raw

# Strict mode
psforge-grid validate ieee14.raw --strict

# JSON output for automated checks
psforge-grid validate ieee14.raw -f json
```

The exit code is 1 if an error is found, in every output format. Warnings alone give 0.

---

## convert

Convert a power system file between formats. The output format is auto-detected from the file extension.

```
psforge-grid convert [OPTIONS] INPUT_FILE OUTPUT_FILE
```

**Arguments:**

| Argument | Description |
|----------|-------------|
| `INPUT_FILE` | Source file path |
| `OUTPUT_FILE` | Destination file path (format detected from extension) |

**Options:**

| Option | Default | Description |
|--------|---------|-------------|
| `--verbose`, `-v` | 0 | Increase verbosity |

**Supported conversions:**

Any combination of supported formats is valid. The output format is determined by the file extension:

| Extension | Format |
|-----------|--------|
| `.raw` | PSS/E RAW (v33) |
| `.m` | MATPOWER |
| `.dss` | OpenDSS |
| `.psfg.json` | psforge JSON |

**Examples:**

```bash
# PSS/E RAW -> psforge JSON
psforge-grid convert ieee14.raw ieee14.psfg.json

# MATPOWER -> PSS/E RAW
psforge-grid convert case14.m case14.raw

# PSS/E -> OpenDSS
psforge-grid convert ieee14.raw ieee14.dss

# Any to MATPOWER
psforge-grid convert system.psfg.json system.m
```

---

## describe

Generate a natural language description of a power system. Designed for LLM context injection.

```
psforge-grid describe [OPTIONS] INPUT_FILE
```

**Arguments:**

| Argument | Description |
|----------|-------------|
| `INPUT_FILE` | Path to power system file |

**Options:**

| Option | Default | Description |
|--------|---------|-------------|
| `--detail`, `-d` | `normal` | Detail level: `brief`, `normal`, `full` |
| `--format`, `-f` | `markdown` | Output format: `text`, `markdown` |

**Detail levels:**

| Level | Content |
|-------|---------|
| `brief` | Base MVA, element counts, total generation and load |
| `normal` | The same as a table, plus bus types, missing data, and records that were not read |
| `full` | Normal, plus voltage range and the number of lines and transformers |

**Examples:**

```bash
# Default description
psforge-grid describe ieee14.raw

# Brief summary
psforge-grid describe ieee14.raw -d brief

# Full detailed report
psforge-grid describe ieee14.raw -d full

# Plain text (no markdown)
psforge-grid describe ieee14.raw -f text
```

**Use case — LLM context injection:**

```bash
# Pipe system description into an LLM prompt
CONTEXT=$(psforge-grid describe ieee14.raw -d full)
echo "Given this power system: $CONTEXT. What are the potential voltage issues?"
```

---

## diff

Compare two power system files and show element-level differences. Useful for N-1 contingency analysis, scenario comparison, and change verification.

```
psforge-grid diff [OPTIONS] FILE_A FILE_B
```

**Arguments:**

| Argument | Description |
|----------|-------------|
| `FILE_A` | Base file (reference) |
| `FILE_B` | Modified file (comparison target) |

**Options:**

| Option | Default | Description |
|--------|---------|-------------|
| `--format`, `-f` | `text` | Output format: `text`, `json` |

Elements are matched by `id`. Every field of every element type is compared, and so are the fields of the system itself, such as `base_mva` and `case_time`. Only floating-point rounding is ignored.

Parsers number branches, generators, loads and shunts by their position in the file. If a record was inserted or deleted in the middle of a RAW or MATPOWER file, the ones after it have different ids and are reported as changed.

**Examples:**

```bash
# Compare base case with contingency
psforge-grid diff ieee14.psfg.json modified.psfg.json

# JSON output for programmatic use
psforge-grid diff base.raw scenario.raw -f json

# Cross-format comparison
psforge-grid diff original.raw converted.m
```

Text output:

```
Comparing: ieee14.psfg.json vs modified.psfg.json

2 change(s) detected:

  ~ branch BR3: status: 1 → 0
  ~ load LD1: p_load: 0.217 → 0.5
```

Files of different formats usually differ in many fields, because a format that does not store a field leaves it empty.

---

## scenario list

List scenarios defined in a scenario `.psfg.json` file.

```
psforge-grid scenario list [OPTIONS] SCENARIO_FILE
```

**Arguments:**

| Argument | Description |
|----------|-------------|
| `SCENARIO_FILE` | Path to scenario `.psfg.json` file |

**Options:**

| Option | Default | Description |
|--------|---------|-------------|
| `--format`, `-f` | `table` | Output format: `table`, `json`, `summary` |

**Examples:**

```bash
# Table format (default)
psforge-grid scenario list contingencies.psfg.json

# JSON for programmatic use
psforge-grid scenario list contingencies.psfg.json -f json

# Compact summary for LLM context
psforge-grid scenario list contingencies.psfg.json -f summary
```

The output has the base case, and the name and description of each scenario. The `table` and `json` formats also have the number of modifications.

> `scenario list` does not apply the modifications, so it does not notice one that matches no element. `ScenarioSet.resolve()` does.

---

## Output Formats

All commands that support `--format` accept the following output modes:

| Format | Description | Best For |
|--------|-------------|----------|
| `table` | Rich formatted tables (default) | Human reading in terminal |
| `json` | Structured JSON | LLM/API consumption, programmatic processing |
| `summary` | Compact text | Token-efficient LLM context, quick overview |
| `csv` | Comma-separated values | Spreadsheet import, data analysis |

> **Note:** Not all formats are available for all commands. `validate` and `scenario list` have no `csv`, `describe` uses `text`/`markdown`, and `diff` uses `text`/`json`.

Warnings about the file go to standard error, so they do not mix with JSON or CSV on standard output.

---

## Exit Codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 1 | The file could not be read, the validation found an error, or another error occurred |
| 2 | Invalid arguments, or the input file does not exist (1 for `scenario list`) |
