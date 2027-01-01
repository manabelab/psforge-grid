# Quick Start

## Installation

```bash
pip install psforge-grid
```

Or install from source:

```bash
git clone https://github.com/manabelab/psforge-grid.git
cd psforge-grid
pip install -e .
```

## Python API

### Loading a Power System

```python
from psforge_grid import System

# Load from any supported format
system = System.from_raw("ieee14.raw")              # PSS/E RAW
system = System.from_matpower("case14.m")            # MATPOWER
system = System.from_dss("network.dss")              # OpenDSS
system = System.from_json("ieee14.psfg.json")        # psforge JSON

# Auto-detect format by extension
system = System.from_file("case14.m")
```

### Exploring the System

```python
# Basic statistics
print(f"Buses: {len(system.buses)}, Branches: {len(system.branches)}")
print(f"Generators: {len(system.generators)}, Loads: {len(system.loads)}")

# Structured summary
print(system.to_description())

# Individual element descriptions
for bus in system.buses[:3]:
    print(bus.to_description())

# Every element has a string id, unique across the whole system
print(system.get_bus("B14").to_description())
print(system.get_element("LD1").p_load)   # any element type, per unit on base_mva
```

Files that number their buses give ids such as `B14` for bus 14. Everything else is numbered by its position in the file: `BR1`, `G1`, `LD1`, `SH1`, `GC1`.

### Changing the System

Elements are read-only. Change them through the system, which checks the new values first:

```python
system.update("LD1", p_load=0.5)          # change one element
system.update("BR3", status=0)            # take a branch out of service
errors = system.validate()                # [] when nothing is wrong
```

See [Data Model - Changing a System](Data-Model#changing-a-system) for adding, removing and tagging elements.

### Exporting

```python
# Export to specific format
system.to_raw("output.raw")
system.to_matpower("output.m")
system.to_json("output.psfg.json")

# Auto-detect format by extension
system.to_file("output.m")
```

### Format Conversion

```python
# PSS/E RAW -> MATPOWER (one-liner)
System.from_raw("ieee14.raw").to_matpower("ieee14.m")

# PSS/E RAW -> psforge JSON
System.from_raw("ieee14.raw").to_json("ieee14.psfg.json")

# PSS/E -> OpenDSS
System.from_raw("ieee14.raw").to_dss("ieee14.dss")
```

## CLI

The `psforge-grid` CLI provides system inspection without writing Python code:

```bash
# System overview
psforge-grid info ieee14.raw

# Show specific elements
psforge-grid show ieee14.raw buses
psforge-grid show ieee14.raw generators -f json

# Convert between formats
psforge-grid convert ieee14.raw ieee14.psfg.json

# Validate system data
psforge-grid validate ieee14.raw

# Natural language description (for LLM context)
psforge-grid describe ieee14.raw

# Compare two files
psforge-grid diff ieee14.raw modified.raw
```

See [CLI Reference](CLI-Reference) for full documentation.

## Next Steps

- **[Data Model](Data-Model)** - Understand the data structures
- **[Migrating to 0.11](Migration-Guide)** - Update code written for 0.10 or earlier
- **[Supported Formats](Supported-Formats)** - Format-specific details and limitations
- **[psforge JSON Format](psforge-JSON-Format)** - Native interchange format specification
- **[LLM Integration](LLM-Integration)** - Using psforge-grid with LLMs
