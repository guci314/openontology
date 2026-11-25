"""External system scouting, entity resolution, and Popperian differential falsification (Pure M2).

Retained Code-First assets for read-only discovery, entity resolution, and falsification:
* ``phenomenon.py`` —— Read-only external database scouting & zero-exec ``AdapterMappingSpec`` projection
* ``resolution.py`` —— Multi-source entity disambiguation & canonical ``CrosswalkTable``
* ``falsifier.py``  —— Coverage-guided & red-team Popperian ``DifferentialFalsifier`` (OntologySpec-native)
"""

from __future__ import annotations

from .falsifier import (
    AdversarialProbe,
    DifferentialFalsificationReport,
    DifferentialFalsifier,
    ExternalSandboxAdapter,
    FalsificationCase,
    FalsificationCounterexample,
    VerdictKind,
)
from .phenomenon import (
    ActionExecutionBinding,
    AdapterMappingSpec,
    EntityMappingSpec,
    ExternalEntityProfile,
    ExternalFieldProfile,
    ExternalPhenomenonProfile,
    FieldTransformSpec,
    merge_projected_phenomena,
    project_external_phenomenon,
    project_single_record,
    toposort_entity_mappings,
)
from .resolution import (
    BlockedPairRecord,
    CrosswalkEntry,
    CrosswalkTable,
    EntityMatchCandidate,
    EntityResolutionDecision,
    EntityResolutionReport,
    EntityResolutionSpec,
    SourceEntityBatch,
    SourceRef,
    apply_resolution_decisions,
    build_resolution_task_intent,
    inject_crosswalk_into_mapping,
    resolve_entities,
)

__all__ = [
    # phenomenon
    "ExternalFieldProfile",
    "ExternalEntityProfile",
    "ExternalPhenomenonProfile",
    "FieldTransformSpec",
    "EntityMappingSpec",
    "ActionExecutionBinding",
    "AdapterMappingSpec",
    "toposort_entity_mappings",
    "project_single_record",
    "project_external_phenomenon",
    "merge_projected_phenomena",
    # resolution
    "EntityResolutionSpec",
    "SourceRef",
    "SourceEntityBatch",
    "CrosswalkEntry",
    "EntityMatchCandidate",
    "BlockedPairRecord",
    "EntityResolutionDecision",
    "CrosswalkTable",
    "EntityResolutionReport",
    "resolve_entities",
    "apply_resolution_decisions",
    "build_resolution_task_intent",
    "inject_crosswalk_into_mapping",
    # falsifier
    "VerdictKind",
    "ExternalSandboxAdapter",
    "AdversarialProbe",
    "FalsificationCase",
    "FalsificationCounterexample",
    "DifferentialFalsificationReport",
    "DifferentialFalsifier",
]
