# Architecture

## Hub & Spoke Ecosystem

psforge is organized as a **Hub & Spoke** architecture where `psforge-grid` is the central Hub providing shared data models, and domain-specific packages (Spokes) depend on it.

```
                    ┌──────────────────────┐
                    │    psforge-grid      │
                    │   (Hub: Data & I/O)  │
                    └──────────┬───────────┘
                               │
                 ┌─────────────┴─────────────┐
                 │                           │
         ┌───────▼───────┐           ┌───────▼───────┐
         │ psforge-flow  │           │ psforge-fault │
         │ (Power Flow)  │           │(Fault Calc.)  │
         └───────────────┘           └───────────────┘
```

### Package Roles

| Package | Role | Status |
|---------|------|--------|
| **psforge-grid** (Hub) | Core data models, multi-format I/O, CLI | Active |
| **psforge-flow** | AC power flow (Newton-Raphson) | Active |
| **psforge-fault** | Short-circuit fault analysis (symmetrical components) | Active |

### Dependency Direction

All Spokes depend on the Hub. Spokes never depend on each other:

```python
# pyproject.toml of a package that uses psforge-grid
[project]
dependencies = [
    "psforge-grid>=0.11,<0.12",
]
```

While psforge-grid is at 0.x, a minor release may change the data model in an incompatible way, so the requirement needs an upper limit.

### Benefits

- **Single source of truth**: Data models defined once in `psforge-grid`
- **Independent releases**: Each Spoke can release on its own schedule
- **Selective installation**: Users install only the analysis packages they need
- **Clear boundaries**: Each package has a well-defined responsibility

---

## Interface-Factory Pattern

psforge-grid uses **interfaces** (abstract base classes) and **factories** for pluggable file format support. A new format can be added without modifying psforge-grid, even from another package.

### Architecture Diagram

```
┌─────────────────────────────────────────────────────────────┐
│                    User Code (High Level)                   │
│    system = System.from_raw("ieee14.raw")                   │
│    system.to_file("output.m")              # auto-detect    │
├─────────────────────────────────────────────────────────────┤
│                    Facade: System                           │
│    from_raw, from_matpower, from_file, to_raw, to_file      │
├─────────────────────────────────────────────────────────────┤
│                    Factory Layer                            │
│    ParserFactory.create("raw") → RawParser                  │
│    WriterFactory.from_path("out.m") → MatpowerWriter        │
├─────────────────────────────────────────────────────────────┤
│                    Interface Layer                          │
│    IParser: parse(filepath, *, strict) → System             │
│    IWriter: write(system, filepath) → None                  │
├─────────────────────────────────────────────────────────────┤
│                    Implementation Layer                     │
│    RawParser, MatpowerParser, DSSParser, JsonParser         │
│    RawWriter, MatpowerWriter, DSSWriter, JsonWriter         │
│    + formats registered by other packages                   │
└─────────────────────────────────────────────────────────────┘
```

### Interfaces

```python
# io/protocols.py
class IParser(ABC):
    @abstractmethod
    def parse(self, filepath: str | Path, *, strict: bool = False) -> System:
        """Parse a file and return a System object."""

    @property
    @abstractmethod
    def supported_extensions(self) -> list[str]: ...

    @property
    @abstractmethod
    def format_name(self) -> str: ...

class IWriter(ABC):
    @abstractmethod
    def write(self, system: System, filepath: str | Path) -> None:
        """Write a System to a file."""

    # supported_extensions and format_name, as in IParser
```

### Factories

`ParserFactory` and `WriterFactory` have the same methods, each with its own registry: a format may be readable without being writable.

| Method | Description |
|--------|-------------|
| `create(format_type)` | Create a parser or writer by format name (`"raw"`, `"matpower"`, `"dss"`, `"json"`, or a registered one) |
| `from_path(filepath)` | Choose the format from the extension of a path |
| `from_extension(extension)` | Choose the format from an extension. Case does not matter |
| `available_formats()` | List the registered format names |
| `supported_extensions()` | List the registered extensions, in lowercase |
| `register(name, target, extensions)` | Add a format, or replace the one with that name |
| `plugin_errors()` | List the plugins that failed to load |

`System.from_raw()`, `to_raw()` and the other facade methods go through the same factories, so a parser registered in place of a built-in one is used everywhere.

### Adding a New Format

A format does not have to live in psforge-grid. Implement `IParser`, `IWriter` or both in your own package, then register them in one of two ways.

**From code**, for a script or a notebook:

```python
import csv
from pathlib import Path

from psforge_grid import Bus, System
from psforge_grid.io import IParser, ParserFactory


class BusListParser(IParser):
    """Reads a list of buses: one "number,type" row per bus."""

    supported_extensions = ["buslist"]
    format_name = "Bus list"

    def parse(self, filepath, *, strict=False):
        with Path(filepath).open() as f:
            buses = [
                Bus(f"B{number}", bus_type=int(bus_type), number=int(number), order=float(i))
                for i, (number, bus_type) in enumerate(csv.reader(f), start=1)
            ]
        return System(buses=buses, name=Path(filepath).name)


ParserFactory.register("buslist", BusListParser, ["buslist"])

Path("demo.buslist").write_text("1,3\n2,1\n")
system = System.from_file("demo.buslist")   # the extension is now known
print(system.get_bus_ids())                 # ['B1', 'B2']
```

**From an installed package**, through the `psforge_grid.formats` entry-point group. The entry point names a function without arguments that calls `register()`. It runs the first time a factory is used, and can run more than once:

```toml
# pyproject.toml of the package that provides the format
[project.entry-points."psforge_grid.formats"]
myfmt = "mypkg.plugin:register_formats"
```

```python
# mypkg/plugin.py
from psforge_grid.io import ParserFactory, WriterFactory

def register_formats() -> None:
    # A dotted path is imported only when the format is first used
    ParserFactory.register("myfmt", "mypkg.my_parser.MyParser", ["myfmt"])
    WriterFactory.register("myfmt", "mypkg.my_writer.MyWriter", ["myfmt"])
```

After that, `System.from_file("data.myfmt")` and the CLI read the format. A plugin that fails to load does not stop psforge-grid: it issues a `FormatPluginWarning`, and `ParserFactory.plugin_errors()` gives the reason.

---

## Module Structure

```
psforge_grid/
├── __init__.py              # Public API exports
├── models/                  # Dataclass definitions
│   ├── system.py            # System (facade: from_*/to_*, update(), validate(), ...)
│   ├── bus.py               # Bus
│   ├── branch.py            # Branch (line + transformer)
│   ├── generator.py         # Generator
│   ├── generator_cost.py    # GeneratorCost (OPF/UC)
│   ├── load.py              # Load
│   ├── shunt.py             # Shunt
│   ├── identity.py          # Rules for id, order and tags
│   ├── errors.py            # UpdateError
│   ├── scenario.py          # Modification, ScenarioDefinition, ScenarioSet
│   ├── diagram.py           # DiagramData, BusPosition, BranchRoute, ...
│   ├── limits.py            # LimitsConfig
│   └── enums.py             # VoltageStatus, LoadingStatus, Severity, ...
├── io/                      # File I/O (Interface-Factory pattern)
│   ├── protocols.py         # IParser, IWriter interfaces
│   ├── factories.py         # ParserFactory, WriterFactory
│   ├── errors.py            # ParseError and its subclasses, ParseWarning, ValidationWarning
│   ├── parse_report.py      # ParseReport (System.parse_report)
│   ├── raw_parser.py        # PSS/E RAW parser
│   ├── raw_writer.py        # PSS/E RAW writer
│   ├── matpower_parser.py   # MATPOWER parser
│   ├── matpower_writer.py   # MATPOWER writer
│   ├── dss_parser.py        # OpenDSS parser
│   ├── dss_writer.py        # OpenDSS writer
│   ├── json_parser.py       # psforge JSON parser
│   ├── json_writer.py       # psforge JSON writer
│   └── numbering.py         # Bus numbers for formats that need integers
└── cli/                     # Command-line interface
    ├── app.py               # Typer CLI commands
    └── formatters.py        # Output formatters (table/json/summary/csv)
```

### Navigation Tips (VSCode/Cursor)

- **F12 on `System.from_raw()`**: Jumps to facade method in `system.py`
- **Ctrl+F12 on `IParser.parse()`**: Lists all parser implementations
- **Ctrl+F12 on `IWriter.write()`**: Lists all writer implementations
- Docstrings include "See Also" cross-references to implementations

---

## CLI Architecture

The CLI uses [Typer](https://typer.tiangolo.com/) with a formatter abstraction:

```
┌──────────────────────────┐
│  Typer Commands          │
│  info, show, validate,   │
│  convert, describe, diff,│
│  scenario list           │
├──────────────────────────┤
│  IFormatter Interface    │
│  format_system_info()    │
│  format_buses()          │
│  format_branches()       │
│  format_generators()     │
│  format_loads()          │
│  format_shunts()         │
│  format_generator_costs()│
│  format_all()            │
├──────────────────────────┤
│  Implementations         │
│  TableFormatter (Rich)   │
│  JsonFormatter           │
│  SummaryFormatter        │
│  CsvFormatter            │
└──────────────────────────┘
```

`info` and `show` use these formatters, and `--format` selects one. The other commands write their own output, because their formats differ (see [CLI Reference](CLI-Reference#output-formats)).
