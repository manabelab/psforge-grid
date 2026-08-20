# Test Fixtures

This directory contains test files for the psforge-grid parsers (PSS/E RAW, MATPOWER, OpenDSS).

## Data Sources

### ieee14.raw - IEEE 14-Bus System (v33 format)

- **Source**: written by psforge's own `RawWriter` from `pglib_opf_case14_ieee.m`
  (**CC BY 4.0**, Copyright (c) 1999 Richard D. Christie, University of Washington).
  Regenerate by re-running that conversion; see `NOTICE.md`, which records exactly
  what the conversion changes.
- **Format**: PSS/E v33
- **Description**: Classic IEEE 14-bus test system with 5 generators, 11 loads,
  17 transmission lines, 3 transformers, and 1 shunt capacitor

| Component | Count |
|-----------|-------|
| Buses | 14 (1 slack / 4 PV / 9 PQ) |
| Generators | 5 |
| Loads | 11 |
| Branches | 20 (17 lines + 3 transformers) |
| Shunts | 1 (19 MVAr capacitor at bus 9) |
| Total Generation | 199.5 MW |
| Total Load | 259.0 MW |

Two things about this file are inherited from pglib and are **not** parsing
artefacts. Generation does **not** cover load: the pglib cases are OPF inputs,
so the dispatch is a starting point, not a solved power flow, and bus voltages
are flat at 1.0 pu. And every bus declares `BASKV = 1.0`, because pglib's 14-bus
file normalises base voltages away. Neither was filled in from another source.
Tests needing a solved operating point use `39bus.raw`.

### ieee118.raw - IEEE 118-Bus System (v33 format)

- **Source**: written by psforge's own `RawWriter` from `pglib_opf_case118_ieee.m`
  (**CC BY 4.0**, same copyright holder as above).
- **Format**: PSS/E v33
- **Description**: The multi-voltage-level fixture. Unlike pglib's 14-bus case,
  its 118-bus case carries real base voltages, taken by pglib from the PSAP
  format file on the same University of Washington site.

| Component | Count |
|-----------|-------|
| Buses | 118 (1 slack / 53 PV / 64 PQ) |
| Generators | 54 |
| Loads | 99 |
| Branches | 186 (177 lines + 9 transformers) |
| Shunts | 14 |
| Voltage Levels | 138, 161, 345 kV |
| Total Generation | 3257.5 MW |
| Total Load | 4242.0 MW |

As with the 14-bus case, the dispatch is pglib's unsolved starting point.

### 39bus.raw - New England 39-Bus System (PSS/E v34 format)

- **Source**: https://github.com/NatLabRockies/ParaEMT_public `models/39bus_psse/39bus.raw`
- **Terms**: BSD 3-Clause. See `NOTICE.md` in this directory -- the notice must travel with the file.
- **Format**: PSS/E v34, written by `PSS(R)E-34.8` on 2022-12-09
- **Description**: The only v34 fixture, and the only one written by PSS/E itself. Tests that read
  only files psforge wrote cannot show that psforge reads what other tools produce. It also carries
  a v34 `SYSTEM-WIDE DATA` block (GENERAL / GAUSS / NEWTON / ADJUST / TYSL / RATING), which no other
  fixture has.

| Component | Count |
|-----------|-------|
| Buses | 39 (1 slack / 9 PV / 29 PQ) |
| Generators | 10 |
| Loads | 19 |
| Branches | 46 (34 lines + 12 transformers) |
| Shunts | 2 |
| Base MVA | 100.0 |
| Total Load | ~6150 MW |

Note: every bus declares `BASKV = 1.0`; the model is expressed in per-unit. That is what the file
says, not a parsing artefact.
### ACTIVSg2000.raw - Synthetic Texas 2000-Bus System (v33 format)

- **Source**: Texas A&M University Electric Grid Test Case Repository
- **URL**: https://electricgrids.engr.tamu.edu/electric-grid-test-cases/activsg2000/
- **Format**: PSS/E v33
- **Terms**: "This power system dataset is synthetic and does not represent any actual grid.
  It is provided by Texas A&M University researchers free for commercial or non-commercial use."
  The repository asks users to cite the corresponding papers; developed with support of the
  U.S. DOE ARPA-E GRID DATA program, and contains no CEII.
- **Description**: Synthetic 2000-bus model geographically sited on the footprint of the Texas
  grid. Used by `test_large_case.py` to exercise the RAW parser and writer at a scale the IEEE
  fixtures cannot reach: eight areas, ten voltage levels, and a mix of in-service and
  out-of-service generators.

| Component | Count |
|-----------|-------|
| Buses | 2000 (1 slack / 484 PV / 1515 PQ) |
| Generators | 544 (432 in service) |
| Loads | 1350 |
| Branches | 3206 (2345 lines + 861 transformers) |
| Shunts | 4 |
| Base MVA | 100.0 |
| Total Load | ~67109 MW / ~19014 MVAr |
| Voltage Levels | 13.2, 13.8, 18, 20, 22, 24, 115, 161, 230, 500 kV |

### psforge-grid JSON Files (.psfg.json)

The following `.psfg.json` files are generated from the source fixtures above and serve as reference data for the psforge-grid native JSON format.

#### ieee14.psfg.json - IEEE 14-Bus System

- **Source**: Generated from `ieee14.raw` (and so CC BY 4.0 data; see `NOTICE.md`)
- **Format**: psforge-grid JSON v1.0. Kept at 1.0 on purpose: it is the fixture that
  shows 1.x files still load and are migrated to the 2.0 identity schema.
- **Description**: JSON representation of the IEEE 14-bus system with all buses, branches, generators, loads, and shunts

| Component | Count |
|-----------|-------|
| Buses | 14 |
| Generators | 5 |
| Loads | 11 |
| Branches | 20 |
| Shunts | 1 |

#### ieee14_contingencies.psfg.json - N-1 Contingency Scenarios

- **Source**: Scenario definitions referencing `ieee14.psfg.json` as base case
- **Format**: psforge-grid-scenario v1.0
- **Description**: Example scenario file for base case + differential modification pattern

| Scenario | Description |
|----------|-------------|
| N-1_Line_1-5 | Line 1-5 outage (branch status=0) |
| N-1_Line_2-3 | Line 2-3 outage (branch status=0) |
| heavy_load_bus14 | Double load at bus 14 |

#### ieee14_contingencies_v2.psfg.json - The Same Scenarios, Matched by Element ID

- **Source**: Same scenarios as `ieee14_contingencies.psfg.json`
- **Format**: psforge-grid-scenario v1.0 (the scenario format itself is unchanged)
- **Description**: Matches elements by the unified ids (`from_bus_id: "B1"`) instead of
  integer bus numbers

## Format Notes

The PSS/E parser supports both v33 and v34 formats:

- **v33 format**: Bus data starts immediately after the 3-line case identification header, without an explicit "BEGIN BUS DATA" marker
- **v34 format**: Uses explicit section markers like "0 / END OF SYSTEM-WIDE DATA, BEGIN BUS DATA"

Both formats use similar data field layouts within each section, with v34 adding some additional fields (e.g., NAME field in branch data).



The psforge-grid `.psfg.json` format uses JSON with explicit metadata:
- `"format": "psforge-grid"` identifies the file format (prevents confusion with pglib-uc JSON)
- `"version": "2.0"` for schema versioning; 1.x files are migrated on load
- `None` fields are omitted by default for compact output
- Field names are the dataclass field names of `psforge_grid.models`

The scenario format (`"format": "psforge-grid-scenario"`) references a base case `.psfg.json` file and defines differential modifications (target + match + set) to generate multiple System variants.

## Licensing

Every file here is covered by `NOTICE.md`, which records both the terms each file
was obtained under and who created the model it holds. **Nothing may be added to
this directory until its entry there is written.** Three fixtures were removed in
the 0.10.0 cycle because their provenance could not be established; `NOTICE.md`
names them and why, so they do not get restored by accident.

## References

- pglib-opf: https://github.com/power-grid-lib/pglib-opf
- Texas A&M Electric Grid Test Case Repository: https://electricgrids.engr.tamu.edu/electric-grid-test-cases/

The Siemens PTI PSS/E Program Operation Manual is deliberately **not** listed:
it was not used, and neither was a PSS/E licence. How the parser was in fact
derived is recorded in the module docstring of `psforge_grid/io/raw_parser.py`.
