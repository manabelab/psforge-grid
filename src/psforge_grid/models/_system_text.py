"""Text renderings of a System for people and language models.

:class:`~psforge_grid.models.system.System` exposes these as methods; the
rendering lives here so that the container class stays about the data.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from psforge_grid.models.system import System


def describe(system: System) -> str:
    """Render :meth:`System.to_description`."""
    name_str = system.name if system.name else "Unnamed System"
    p_gen, q_gen = system.total_generation()
    p_load, q_load = system.total_load()

    lines = [
        f"Power System: {name_str}",
        f"  Base MVA: {system.base_mva:.1f}",
    ]

    if system.case_time:
        lines.append(f"  Case time: {system.case_time}")

    lines += [
        f"  Components: {system.num_buses} buses, {system.num_branches} branches, "
        f"{system.num_generators} generators, {system.num_loads} loads, "
        f"{system.num_shunts} shunts",
        f"  Total Generation: {p_gen:.2f} pu P, {q_gen:.2f} pu Q",
        f"  Total Load: {p_load:.2f} pu P, {q_load:.2f} pu Q",
    ]

    if system.generator_costs:
        lines.append(f"  Generator Costs: {system.num_generator_costs} cost functions")

    if system.description:
        lines.append(f"  Note: {system.description}")

    for note in system.assumptions:
        lines.append(f"  ASSUMPTION: {note}")

    return "\n".join(lines)


def llm_context(system: System, *, include_components: bool, markdown: bool) -> str:
    """Render :meth:`System.to_llm_context`."""
    p_gen, q_gen = system.total_generation()
    p_load, q_load = system.total_load()

    if markdown:
        lines = [
            f"## Power System: {system.name or 'Unnamed'}",
            "",
            "| Property | Value |",
            "|----------|-------|",
            f"| Base MVA | {system.base_mva:.1f} |",
            f"| Buses | {system.num_buses} |",
            f"| Branches | {system.num_branches} |",
            f"| Generators | {system.num_generators} |",
            f"| Loads | {system.num_loads} |",
            f"| Total Gen (P) | {p_gen * system.base_mva:.1f} MW |",
            f"| Total Load (P) | {p_load * system.base_mva:.1f} MW |",
        ]
    else:
        lines = [
            f"Power System: {system.name or 'Unnamed'}",
            f"Base MVA: {system.base_mva:.1f}",
            f"Buses: {system.num_buses}, Branches: {system.num_branches}",
            f"Generators: {system.num_generators}, Loads: {system.num_loads}",
            f"Total Gen: {p_gen * system.base_mva:.1f} MW, Load: {p_load * system.base_mva:.1f} MW",
        ]

    if system.description:
        lines.append("")
        lines.append(f"Description: {system.description}")

    if include_components:
        lines.append("")
        lines.append("### Bus Types:")
        slack = [b for b in system.buses if b.is_slack]
        pv = [b for b in system.buses if b.is_pv]
        pq = [b for b in system.buses if b.is_pq]
        lines.append(f"- Slack: {len(slack)} ({', '.join(b.id for b in slack)})")
        lines.append(f"- PV: {len(pv)}")
        lines.append(f"- PQ: {len(pq)}")

    # Anything reading this context to interpret results has to be told when
    # the inputs were invented, otherwise it will report assumed numbers as
    # measured ones.
    if system.assumptions:
        lines.append("")
        lines.append("### Data Assumptions:")
        lines.append("Some inputs were not in the source data and were assigned defaults.")
        lines.append("Results that depend on them are only as good as these assumptions.")
        for note in system.assumptions:
            lines.append(f"- {note}")

    missing = system.check_data_completeness()
    if missing:
        lines.append("")
        lines.append("### Missing Data:")
        for issue in missing:
            lines.append(f"- {issue['message']}")

    # Records the parser could not read. Without this the model below looks
    # complete, and whatever reads it next analyses a grid that is missing
    # pieces without knowing it.
    if system.parse_report is not None and system.parse_report.skipped:
        lines.append("")
        lines.append("### Records Not Read:")
        lines.append(
            f"{system.parse_report.skipped_count} record(s) in the source file could not be "
            "read and are absent from this model."
        )
        for record in system.parse_report.skipped[:10]:
            lines.append(f"- {record.to_description()}")
        if system.parse_report.skipped_count > 10:
            lines.append(f"- ... and {system.parse_report.skipped_count - 10} more")

    if system.parse_report is not None and system.parse_report.warnings:
        lines.append("")
        lines.append("### Source File Warnings:")
        for warning in system.parse_report.warnings:
            lines.append(f"- {warning}")

    return "\n".join(lines)


def described_elements(system: System) -> str:
    """Render :meth:`System.get_all_descriptions`."""
    lines = [f"System: {system.description}"] if system.description else []

    def add(kind: str, id_: str, name: str, note: str | None) -> None:
        if note:
            lines.append(f"{kind} {id_} ({name}): {note}")

    for bus in system.buses:
        add("Bus", bus.id, bus.name or f"Bus {bus.id}", bus.description)
    for br in system.branches:
        add("Branch", br.id, br.name or f"{br.from_bus_id}-{br.to_bus_id}", br.description)
    for gen in system.generators:
        add("Generator", gen.id, gen.name or f"at Bus {gen.bus_id}", gen.description)
    for load in system.loads:
        add("Load", load.id, load.name or f"at Bus {load.bus_id}", load.description)
    for shunt in system.shunts:
        add("Shunt", shunt.id, shunt.name or f"at Bus {shunt.bus_id}", shunt.description)

    return "\n".join(lines) if lines else "No descriptions available."
