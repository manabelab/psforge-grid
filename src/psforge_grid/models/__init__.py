"""Power system data models.

This module exports all fundamental data classes for power system analysis.
These classes form the core of the Hub & Spoke architecture.

New in LLM Affinity Update:
    - enums: Semantic status enums (VoltageStatus, LoadingStatus, etc.)
    - limits: Configurable limit settings (LimitsConfig)
    - description fields: All data classes now have description field
    - to_description(): All data classes have LLM-friendly description method
"""

from psforge_grid.models.branch import Branch
from psforge_grid.models.bus import Bus
from psforge_grid.models.diagram import (
    BranchRoute,
    BusPosition,
    DiagramData,
    DiagramLabel,
    ImportMeta,
)
from psforge_grid.models.enums import (
    BusType,
    ConvergenceStatus,
    LoadingStatus,
    Severity,
    SystemHealthStatus,
    VoltageStatus,
)
from psforge_grid.models.errors import UpdateError
from psforge_grid.models.generator import Generator
from psforge_grid.models.generator_cost import GeneratorCost
from psforge_grid.models.limits import LimitsConfig
from psforge_grid.models.load import Load
from psforge_grid.models.result_tables import RunRow, validate_result_tables
from psforge_grid.models.scenario import Modification, ScenarioDefinition, ScenarioSet
from psforge_grid.models.shunt import Shunt
from psforge_grid.models.system import System
from psforge_grid.models.units import Unit, field_units

__all__ = [
    # Data classes
    "BranchRoute",
    "Bus",
    "BusPosition",
    "Branch",
    "DiagramData",
    "DiagramLabel",
    "Generator",
    "GeneratorCost",
    "ImportMeta",
    "Load",
    "Modification",
    "ScenarioDefinition",
    "ScenarioSet",
    "Shunt",
    "System",
    # Units
    "Unit",
    "field_units",
    # Rows of calculation results
    "RunRow",
    "validate_result_tables",
    # Enums
    "BusType",
    "ConvergenceStatus",
    "LoadingStatus",
    "Severity",
    "SystemHealthStatus",
    "VoltageStatus",
    # Exceptions
    "UpdateError",
    # Configuration
    "LimitsConfig",
]
