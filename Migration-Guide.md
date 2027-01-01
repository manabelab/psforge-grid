# Migrating to 0.11

psforge-grid 0.11 identifies every element by a string `id`, and elements can no longer be assigned to. Code written for 0.10 or earlier has to be changed. This page lists what to replace; [Data Model](Data-Model) explains the new fields and methods.

To stay on the old data model for now, limit the requirement: `psforge-grid<0.11`.

## Renamed Fields

| Element | 0.10 and earlier | 0.11 |
|---------|------------------|------|
| Bus | `bus_id` (`int`) | `id` (`str`), and `number` for the bus number of the file |
| Branch | `from_bus`, `to_bus` (`int`) | `from_bus_id`, `to_bus_id` (`str`) |
| Generator | `bus_id` (`int`), `gen_id` | `bus_id` (`str`), `machine_id` |
| Load, Shunt | `bus_id` (`int`) | `bus_id` (`str`) |
| GeneratorCost | `gen_index` (list position) | `generator_id` (`str`) |
| DiagramData | keys: bus number, `(from, to, circuit)` | keys: `Bus.id`, `Branch.id` |

Every element also has a required `id`, which is the first argument: `Load("LD1", bus_id="B2", p_load=0.8)`. `circuit_id`, `load_id` and `shunt_id` are now `None` instead of `"1"` when the source has none.

Bus 14 of a RAW or MATPOWER file has the id `"B14"`.

> **Watch for lookups by number.** Most old code fails with an error, but `system.get_bus(14)` returns `None`. Use `system.get_bus("B14")`. Comparisons such as `load.bus_id == 14` are false without an error, too.

## Changing Elements

| 0.10 and earlier | 0.11 |
|------------------|------|
| `load.p_load = 0.5` | `system.update("LD1", p_load=0.5)` |
| `system.loads.append(load)` | `system.add_load(load)` |
| `system.loads.remove(load)` | `system.remove("LD1")` |
| `system.loads = [...]` | `system = dataclasses.replace(system, loads=[...])` |
| `system.loads == []` | `system.loads == ()`, or `not system.loads` |

An element you fetched earlier does not change with the system. Fetch it again after an update:

```python
from psforge_grid import System

system = System.from_raw("ieee14.raw")
load = system.get_element("LD1")
system.update("LD1", p_load=0.5)

print(load.p_load)                          # 0.217, the element as it was
print(system.get_element("LD1").p_load)     # 0.5
```

`assign_default_ratings()` and `assign_default_reactances()` put new elements in the system in the same way.

## Reading Files

- A file with a duplicate id, or with two buses of the same number, now raises `DuplicateIdError`. The second bus used to be renamed.
- Skipped records and broken references are announced with a `ParseWarning` or a `ValidationWarning`. See [Supported Formats](Supported-Formats#when-a-file-cannot-be-read).
- `System.validate()` no longer reports a missing slack bus. `validate_detailed()` and `psforge-grid validate` mention it as a warning.
- Lines with a blank `NAME` in PSS/E RAW v34 files are read correctly. 0.10.0 read them as out of service, so read such files again.

## psforge JSON Files

Version 1.x files can still be read, and are written back as version 2.0. See [Reading Version 1.x Files](psforge-JSON-Format#reading-version-1x-files). Convert them only when every program that reads them is on 0.11: 0.10.0 does not refuse a 2.0 file, but skips every element and returns an empty system.

## Scenario Files

Scenario files are **not** converted, because `match` and `set` contain field names. An old file loads, but `resolve()` raises `No branches matched criteria: {'from_bus': 1, 'to_bus': 5}`. Replace the names and the bus numbers:

```json
{"target": "branches", "match": {"from_bus": 1, "to_bus": 5}, "set": {"status": 0}}
```

becomes

```json
{"target": "branches", "match": {"from_bus_id": "B1", "to_bus_id": "B5"}, "set": {"status": 0}}
```

## Custom Parsers

- `IParser.parse()` has a keyword argument `strict`. A parser without it still works, but `System.from_file(path, strict=True)` raises for its format.
- A parser builds elements with ids, as described in [Identity of Elements](Data-Model#identity-of-elements).
- It can be registered from outside psforge-grid. See [Adding a New Format](Architecture#adding-a-new-format).
