# psforge-grid - Claude AI Development Guidelines

## Repository Role

**psforge-grid** is the **Hub** of the psforge ecosystem, serving as the "dictionary" of power system data structures.

### Responsibilities

- Common data classes (`System`, `Bus`, `Branch`, `Generator`, `GeneratorCost`, `Load`, `Shunt`)
- PSS/E RAW file parser and writer (v33/v34)
- MATPOWER .m file parser and writer (pglib-opf compatible)
- OpenDSS .dss file parser and writer (via opendssdirect.py)
- Shared utilities for power system analysis
- **Foundation for LLM-friendly output structures**

---

## Interface & Factory Architecture

> **This repository implements the Interface-Factory pattern** for pluggable file format parsers and writers.

### Architecture Diagram

```
┌─────────────────────────────────────────────────────────────┐
│                    User Code                                │
│  Read:  system = System.from_raw("ieee14.raw")              │
│         system = System.from_file("data.raw")  # auto-detect│
│  Write: system.to_raw("output.raw")                         │
│         system.to_file("output.m")             # auto-detect│
├─────────────────────────────────────────────────────────────┤
│              Facade: System (models/system.py)              │
│  Read:  from_raw, from_matpower, from_dss, from_json         │
│  Write: to_raw, to_matpower, to_dss, to_json, to_file        │
├─────────────────────────────────────────────────────────────┤
│              Factories (io/factories.py)                    │
│  ParserFactory.create("raw") → RawParser                    │
│  WriterFactory.create("raw") → RawWriter                    │
│  *.from_path(...) → auto-detect by extension                │
├─────────────────────────────────────────────────────────────┤
│              Interfaces (io/protocols.py)                   │
│  IParser: parse(filepath) → System                          │
│  IWriter: write(system, filepath) → None                    │
├─────────────────────────────────────────────────────────────┤
│              Implementations: io/                           │
│  Parsers: RawParser, MatpowerParser, DSSParser, JsonParser   │
│  Writers: RawWriter, MatpowerWriter, DSSWriter, JsonWriter   │
└─────────────────────────────────────────────────────────────┘
```

### Module Structure

```
psforge_grid/
├── __init__.py          # Public API exports
├── models/              # Dataclass definitions
│   ├── __init__.py
│   ├── system.py        # System (with facade: from_*/to_* methods)
│   ├── bus.py
│   ├── branch.py
│   ├── generator.py
│   ├── generator_cost.py  # OPF/UC cost functions
│   ├── load.py
│   ├── shunt.py
│   ├── result_tables.py # Rules for results stored as rows (RunRow, check)
│   └── units.py         # Unit of every element field, and the value check
└── io/                  # File I/O (Interface-Factory pattern)
    ├── __init__.py      # Public exports
    ├── protocols.py     # IParser, IWriter interfaces
    ├── factories.py     # ParserFactory, WriterFactory
    ├── raw_parser.py    # RawParser implementation
    ├── raw_writer.py    # RawWriter implementation
    ├── matpower_parser.py # MatpowerParser implementation
    ├── matpower_writer.py # MatpowerWriter implementation
    ├── dss_parser.py    # DSSParser implementation (opendssdirect.py)
    └── dss_writer.py    # DSSWriter implementation
```

### VSCode Navigation

- **F12 on System.from_raw()** or **System.to_raw()**: Goes to facade method
- **Ctrl+F12 on IParser.parse()** or **IWriter.write()**: Lists all implementations
- Docstrings include "See Also" cross-references

---

## LLM Affinity Design Principles

> **This repository is critical for LLM affinity** - all data models defined here must support LLM-friendly output.

### Core Principles for psforge-grid

| Principle | Application in psforge-grid |
|-----------|----------------------------|
| **Explicit over Implicit** | Every number states its unit: in the field type on the elements (`p_gen: SystemPu`), in the name of a result or output field (`voltage_pu`, `power_mw`) |
| **Semantic Annotation** | Status enums (`BusStatus.NORMAL`, `BusStatus.LOW_VOLTAGE`) for all entities |
| **Self-Documenting** | Rich docstrings explaining physical meaning, not just data types |

### Required Patterns

#### 1. Explicit Units

**Elements** (`Bus`, `Branch`, `Generator`, ...): the type of the field states the unit, using the types in `models/units.py`. The value stays a plain `float`, `field_units()` lists the units, and `validate_units()` checks the value.

```python
# GOOD: The type states the unit and the base
@dataclass(frozen=True)
class Generator:
    p_gen: SystemPu                     # p.u. on the system MVA base
    xdpp_pu: MachinePu | None = None    # p.u. on the machine MVA base

# BAD: Nothing but the docstring knows the unit
@dataclass(frozen=True)
class Generator:
    p_gen: float
```

A unit in the name is optional there. Do not rename existing fields (`r_pu`, `base_kv`): that breaks the calculation packages and the JSON format. Do not add a unit to the name of a new field.

**Units of results**: `models/units.py` also has the common units that only results need (`PowerMW`, `CurrentKA`, `AngleDeg`, `Percent`, ...). A unit that only one calculation package would use belongs in that package, as an `Annotated[float, Unit(...)]` of its own; `field_units()` and `validate_result_tables()` accept it.

**Results, CLI and other output**: put the unit in the name. The reader of a table or a JSON file does not see the type.

```python
# GOOD: Unit is explicit
@dataclass
class BusResult:
    voltage_magnitude_pu: float
    voltage_magnitude_kv: float
    voltage_angle_deg: float

# BAD: Unit is ambiguous
@dataclass
class BusResult:
    v: float  # pu? kV? Which one?
    theta: float  # degrees? radians?
```

#### 2. Semantic Status Fields

```python
from enum import Enum

class VoltageStatus(Enum):
    NORMAL = "NORMAL"
    LOW = "LOW"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"

@dataclass
class BusResult:
    voltage_magnitude_pu: float
    voltage_status: VoltageStatus  # LLM can immediately understand state
```

#### 3. to_description() Methods

All data classes should have a `to_description()` method for LLM-readable output:

```python
@dataclass
class Bus:
    id: str
    name: str
    base_kv: float

    def to_description(self) -> str:
        """Human/LLM-readable description of this bus."""
        return f"Bus {self.id} ({self.name}): {self.base_kv} kV"
```

---

## Data Model Design: "Optional + None = Source Not Provided"

> **Core Principle**: Use `Optional[T] = None` to represent data that the source format does not provide, rather than using sentinel values or raising errors.

psforge-grid's data models serve as a **universal interchange format** across multiple file formats (PSS/E RAW, MATPOWER, OpenDSS). Each format provides different subsets of information. The "Optional + None = Source Not Provided" principle ensures lossless cross-format conversion.

### Rules

1. **Format-specific fields use `T | None = None`**: Fields that only some formats provide (e.g., `winding_connection`, `kv`, `frequency_hz`) default to `None`
2. **Core fields use concrete types with defaults**: Fields present in all formats (e.g., `r_pu`, `x_pu`, `id`) use non-optional types
3. **None means "not provided by the source"**, not "zero" or "unknown". Writers must handle `None` by using format-appropriate defaults
4. **Parsers set only what the format provides**: Do not infer or calculate values that the source format does not explicitly contain
5. **Writers fall back gracefully**: When a field is `None`, use the target format's default or omit the element

### Example

```python
@dataclass
class Branch:
    # Core fields (all formats provide these)
    id: str
    from_bus_id: str                        # Bus.id reference
    to_bus_id: str
    r_pu: SystemPu = 0.0
    x_pu: SystemPu = 0.01

    # Format-specific fields (Optional + None = source not provided)
    winding_connection: str | None = None   # "wye-wye", "delta-wye", etc.
    nomv_from: VoltageKV | None = None      # Winding rated voltage
    sbase_mva: PowerMVA | None = None       # Transformer rated capacity
```

### When Adding New Fields

- If the field is only available in some formats: use `T | None = None`
- If the field is universally available: use a concrete type with a sensible default
- Document which formats populate the field in the docstring

---

## Instructions for AI Agents

### When Modifying Data Classes

1. **Always state the unit**: element fields by their type (`models/units.py`), result and output fields by a suffix (`_pu`, `_mw`, `_mvar`, `_kv`, `_deg`, `_rad`)
2. **Use `T | None = None` for format-specific fields** (follow "Optional + None = Source Not Provided" principle)
3. **Add status enums** for values that can be evaluated (voltage, loading, etc.)
4. **Write educational docstrings** explaining physical meaning
5. **Implement `to_description()`** for all public data classes
6. **Consider both education and business use cases**

### Type Hints

All public APIs must have complete type hints:

```python
def parse_raw(filepath: str | Path) -> System:
    """Parse a PSS/E RAW file and return a System object.

    Args:
        filepath: Path to the RAW file

    Returns:
        System object containing all parsed data

    Raises:
        FileNotFoundError: If the file does not exist
        ParseError: If the file format is invalid
    """
```

### Educational Value

Remember that psforge serves both education and professional markets. Code should be:

- **Readable**: Prioritize clarity over cleverness
- **Well-documented**: Explain the "why" not just the "what"
- **Progressive**: Support learners from beginner to expert
