# LLM Integration

psforge-grid is designed from the ground up for seamless integration with Large Language Models (LLMs). This page explains the design philosophy and practical usage patterns.

## Design Philosophy: "Pickaxe in the Gold Rush"

The evolution of LLMs is like a Gold Rush. psforge aims to be the "pickaxe" — the most effective tool for engineers, researchers, and learners who leverage LLMs for power system analysis.

```
┌───────────────────────────────────────────────────┐
│  Learner / Practitioner  →  "Gold miner"          │
│  LLM (ChatGPT, Claude)  →  "Experienced guide"    │
│  psforge                 →  "High-quality pickaxe" │
└───────────────────────────────────────────────────┘
```

- **Education**: Learners use LLMs as tutors. psforge provides structured, explainable output that LLMs can interpret and teach from.
- **Professional**: Practitioners use LLMs as analysis assistants. psforge provides machine-readable output for automated screening and report generation.

## Six Design Principles

| # | Principle | Description | Example |
|---|-----------|-------------|---------|
| 1 | **Explicit over Implicit** | Express units, directions, and states explicitly | Not `0.943` but `0.943 pu (LOW)` |
| 2 | **Compact Representation** | Compressed essential information for efficient token usage | `to_description()` method, `info -f summary` |
| 3 | **Semantic Annotation** | Attach meaning to numerical values | `VoltageStatus.LOW`, `LoadingStatus.HEAVY` |
| 4 | **Self-Documenting** | Data structures serve as documentation | Many field names include units (`_pu`, `_kv`), and docstrings give the rest |
| 5 | **Progressive Disclosure** | Layered detail from beginner to expert | `describe --detail brief/normal/full` |
| 6 | **Audience Adaptation** | Adjust output for target audience | `--format table/json/summary/csv` |

---

## Practical Usage Patterns

### Pattern 1: System Context Injection

Use `describe` to generate natural language context for LLM prompts:

```bash
# Generate system description
CONTEXT=$(psforge-grid describe ieee14.raw -d full -f text)

# Use as LLM context
echo "Given this power system:
$CONTEXT

Question: Which buses are most vulnerable to voltage collapse under heavy loading?"
```

### Pattern 2: Structured Data for LLM Analysis

Use JSON output for precise data exchange:

```bash
# Export buses as JSON
psforge-grid show ieee14.raw buses -f json > buses.json

# Export system info
psforge-grid info ieee14.raw -f json > system_info.json
```

```python
# In Python — pass structured data to LLM
import json
from psforge_grid import System

system = System.from_raw("ieee14.raw")
system_json = json.dumps({
    "summary": system.to_description(),
    "low_voltage_buses": [
        {"bus_id": b.id, "voltage_pu": b.v_magnitude}
        for b in system.buses if b.v_magnitude < 0.95
    ]
})
# Pass system_json to LLM API as context
```

### Pattern 3: Token-Efficient Summary

Use `summary` format for LLM context windows with limited tokens:

```bash
# Compact output (minimal tokens)
psforge-grid info ieee14.raw -f summary
```

Output:
```
System (ieee14.raw): 14 buses, 20 branches, 5 generators | Base: 100 MVA
Types: 1 slack, 4 PV, 9 PQ | Loads: 11, Shunts: 1
Generation: P=199.5 MW, Q=43.0 Mvar
Load: P=259.0 MW, Q=73.5 Mvar
```

Compare with `table` format which uses more tokens but is easier for humans to read.

### Pattern 4: Scenario Analysis with LLM

Combine scenario loading with LLM-powered analysis:

```python
from psforge_grid.io import ScenarioSet

scenarios = ScenarioSet.from_json("contingencies.psfg.json").resolve()

# Generate comparison for LLM
results = {}
for name, system in scenarios.items():
    v_min = min(b.v_magnitude for b in system.buses)
    v_max = max(b.v_magnitude for b in system.buses)
    results[name] = {
        "v_min": round(v_min, 4),
        "v_max": round(v_max, 4),
        "critical_buses": [
            b.id for b in system.buses if b.v_magnitude < 0.95
        ]
    }

# Pass results dict to LLM for interpretation
```

### Pattern 5: Anomaly Detection

Use `validate` and `show --where` for automated screening:

```bash
# Find voltage violations
psforge-grid show system.psfg.json buses --where "v_magnitude<0.95" -f json

# Find branches that are out of service
psforge-grid show system.psfg.json branches --where "status==0" -f json

# Automated validation
psforge-grid validate system.raw -f json
```

### Pattern 6: Conversion Check and Change Detection

Use `diff` to verify a format conversion or to detect changes. It compares every field of every element:

```bash
# Verify conversion fidelity
psforge-grid convert original.raw converted.psfg.json
psforge-grid convert converted.psfg.json roundtrip.raw
psforge-grid diff original.raw roundtrip.raw -f json
```

---

## Output Format Selection Guide

| Use Case | Recommended Format | Why |
|----------|-------------------|-----|
| Human reading | `table` | Rich formatting, easy to scan |
| LLM context (token-limited) | `summary` | Minimal tokens, key information |
| LLM context (precision needed) | `json` | Structured, unambiguous |
| Data pipeline | `json` or `csv` | Machine-parseable |
| Report generation | `markdown` (describe) | Ready for documentation |
| Spreadsheet analysis | `csv` | Direct import to Excel/Sheets |

---

## to_description() Methods

All data classes provide `to_description()` for human/LLM-readable output:

```python
from psforge_grid import System

system = System.from_raw("ieee14.raw")

# System summary
print(system.to_description())

# Individual elements
bus = system.get_bus("B14")
print(bus.to_description())
# Bus B14 [#14]: PQ (Load) at 1.0 kV
#   Voltage: 1.0000 pu @ 0.00°
#   Limits: 0.94 - 1.06 pu

gen = system.generators[0]
print(gen.to_description())
# Generator G1 at Bus B1
#   Output: P = 1.7000 pu, Q = 0.0500 pu
#   Voltage setpoint: 1.00 pu
#   Q limits: [0.00, 0.10] pu
#   Status: In-service

branch = system.branches[0]
print(branch.to_description())
# Branch BR1 (B1-B2): Transmission Line
#   Impedance: 0.0194 + j0.0592 pu
#   Charging: B = 0.0528 pu
#   Rating: 472.0 MVA
#   Status: In-service
```

`system.to_llm_context()` gives more than `to_description()`: bus types, missing data, records that could not be read, and values that were assumed rather than measured.

### Letting an LLM change a system

An LLM can name an element by its id alone, because ids are unique across all element types. `update_many()` takes a plain dictionary, which an LLM can return as JSON. Nothing changes if one value is wrong, and `UpdateError.errors` lists every mistake to send back:

```python
import json
from psforge_grid import System
from psforge_grid.models import UpdateError

system = System.from_raw("ieee14.raw")
answer = '{"LD1": {"p_load": 0.3}, "BR3": {"state": 0}}'   # from the LLM

try:
    system.update_many(json.loads(answer))
except UpdateError as exc:
    print("\n".join(exc.errors))   # send this back to the LLM
    # Branch BR3: no such field: state. Fields of Branch: from_bus_id, to_bus_id, ...
```

---

## psforge JSON: The LLM-Native Format

The [`.psfg.json` format](psforge-JSON-Format) is specifically designed for LLM consumption:

- **Self-identifying**: `"format": "psforge-grid"` prevents confusion with other JSON data
- **Unit-explicit**: Many field names include units (`_pu`, `_kv`, `_mva`), and the [specification](psforge-JSON-Format) gives the unit of every field
- **Compact by default**: `None` fields omitted — only meaningful data
- **Scenario support**: N-1 contingencies as lightweight diffs, not full system copies

```python
# Write LLM-friendly JSON
system.to_json("system.psfg.json")

# Read back
system = System.from_json("system.psfg.json")
```

See [psforge JSON Format](psforge-JSON-Format) for the complete specification.
