"""覆盖率驱动的波普尔差分证伪器（DifferentialFalsifier · 纯 M2，直连 OntologySpec）。

通过「黑盒 BFS 覆盖探索 + 红队对抗探索 + 双世界同态差分（内存 M1 沙盘预测 vs 物理外设独立回读）」
验证外部驱动适配器与原生 Python ``OntologySpec`` 的严格同态性：
1. 零表达式 AST 窥探：所有可达状态跃迁边统一由 ``:memory:`` 4 步黑盒 BFS 推演发现；
2. 双轨自动用例生成：
   - 轨道 1（``coverage``）：多波次状态机探索，追求高动作覆盖率与状态跃迁覆盖率；
   - 轨道 2（``adversarial``）：自动构造越权角色、终态非法调用及外部自定义红队探针（``AdversarialProbe``），
     验证对抗拒止时物理外设 0 脏写；
3. 波普尔硬裁决（``CORROBORATED`` / ``FALSIFIED``）：任何决策分叉、同态字段差分、对抗逃逸、
   外设脏写或覆盖率不足（``INSUFFICIENT_COVERAGE``）均硬判 ``FALSIFIED``。
"""

from __future__ import annotations

import hashlib
import json
import types
from dataclasses import dataclass, field
from typing import Any, Literal, Mapping, Protocol, Sequence, Union, get_args, get_origin, runtime_checkable

from pydantic_core import PydanticUndefined

from ..runtime import OntologyRuntime, SimulationResult
from ..sandbox import ObjectDiff
from ..settlement import SourceBridge
from ..spec import (
    ActionDef,
    Actor,
    GovernanceViolationError,
    InvariantError,
    ObjectType,
    OntologySpec,
    PermissionDeniedError,
)
from .phenomenon import ActionExecutionBinding, AdapterMappingSpec

__all__ = [
    "VerdictKind",
    "ExternalSandboxAdapter",
    "AdversarialProbe",
    "FalsificationCase",
    "FalsificationCounterexample",
    "DifferentialFalsificationReport",
    "DifferentialFalsifier",
]

VerdictKind = Literal["CORROBORATED", "FALSIFIED"]


@runtime_checkable
class ExternalSandboxAdapter(Protocol):
    """Domain-agnostic external physical sandbox contract for differential falsification."""

    def reset(self) -> None:
        """Reset external sandbox state to a clean baseline snapshot."""
        ...

    def snapshot_m0(self) -> Sequence[dict[str, Any]]:
        """Read current external records projected into canonical M0 dicts."""
        ...

    def make_source_bridge(
        self,
        spec: OntologySpec,
        adapter_mapping: AdapterMappingSpec,
    ) -> SourceBridge:
        """Construct a coupled SourceBridge for dual-world actuation and readback."""
        ...

    def external_write_count(self) -> int:
        """Return cumulative committed mutation count observed on external sandbox."""
        ...


@dataclass(frozen=True)
class AdversarialProbe:
    """Explicit red-team probe injected alongside automatically generated adversarial cases."""

    name: str
    action: str
    params: dict[str, Any]
    actor: Actor
    expect_valid: bool = False
    expect_error_code: str | None = None
    setup_objects: tuple[dict[str, Any], ...] = ()
    description: str = ""


@dataclass(frozen=True)
class FalsificationCase:
    """One concrete step or probe evaluated by DifferentialFalsifier."""

    name: str
    track: Literal["coverage", "adversarial"]
    action: str
    params: dict[str, Any]
    actor: Actor
    expected_valid: bool
    expected_error_code: str | None = None
    setup_objects: tuple[dict[str, Any], ...] = ()
    covered_transition: tuple[str, str, str] | None = None


@dataclass(frozen=True)
class FalsificationCounterexample:
    kind: str
    case_name: str
    action: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DifferentialFalsificationReport:
    verdict: VerdictKind
    action_coverage_ratio: float
    transition_coverage_ratio: float
    covered_actions: tuple[str, ...]
    target_actions: tuple[str, ...]
    covered_transitions: tuple[str, ...]
    reachable_transitions: tuple[str, ...]
    total_cases_run: int
    coverage_cases_run: int
    adversarial_cases_run: int
    adversarial_escapes: int
    differential_mismatches: int
    dirty_external_writes: int
    counterexamples: tuple[FalsificationCounterexample, ...] = ()

    def diagnostic_feedback(self) -> str:
        lines = [
            f"DifferentialFalsifier verdict: {self.verdict} "
            f"(action_cov={self.action_coverage_ratio:.2%}, "
            f"transition_cov={self.transition_coverage_ratio:.2%}, "
            f"escapes={self.adversarial_escapes}, mismatches={self.differential_mismatches}, "
            f"dirty_writes={self.dirty_external_writes})"
        ]
        for ce in self.counterexamples:
            lines.append(f"- [{ce.kind}] ({ce.case_name} / {ce.action}): {ce.message}")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "action_coverage_ratio": round(self.action_coverage_ratio, 4),
            "transition_coverage_ratio": round(self.transition_coverage_ratio, 4),
            "covered_actions": list(self.covered_actions),
            "target_actions": list(self.target_actions),
            "covered_transitions": list(self.covered_transitions),
            "reachable_transitions": list(self.reachable_transitions),
            "total_cases_run": self.total_cases_run,
            "coverage_cases_run": self.coverage_cases_run,
            "adversarial_cases_run": self.adversarial_cases_run,
            "adversarial_escapes": self.adversarial_escapes,
            "differential_mismatches": self.differential_mismatches,
            "dirty_external_writes": self.dirty_external_writes,
            "counterexamples": [
                {
                    "kind": c.kind,
                    "case_name": c.case_name,
                    "action": c.action,
                    "message": c.message,
                    "details": c.details,
                }
                for c in self.counterexamples
            ],
        }


def _status_field(cls: type[ObjectType] | None, spec: OntologySpec | None = None) -> str:
    if cls is None:
        return "status"
    if spec is not None and cls.__name__ in spec.object_types:
        return str(spec.get_object_type_def(cls.__name__).status_field or "status")
    return str(getattr(cls, "__status_field__", "status") or "status")


def _transitions(cls: type[ObjectType] | None, spec: OntologySpec | None = None) -> Mapping[str, Sequence[str]]:
    if cls is None:
        return {}
    if spec is not None and cls.__name__ in spec.object_types:
        return spec.get_object_type_def(cls.__name__).transitions
    return getattr(cls, "__transitions__", None) or {}


def _snapshot_digest(m0_objects: Sequence[dict[str, Any]]) -> str:
    canonical = sorted(
        (
            {
                "object_type": str(e.get("object_type") or ""),
                "object_id": str(e.get("object_id") or ""),
                "data": e.get("data") or {},
            }
            for e in m0_objects
        ),
        key=lambda item: (item["object_type"], item["object_id"]),
    )
    blob = json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _resolve_target_actions(
    spec: OntologySpec,
    target_actions: Sequence[str] | None,
) -> list[ActionDef]:
    if target_actions:
        return [spec.actions[name] for name in target_actions if name in spec.actions]
    source_actions = [a for a in spec.actions.values() if a.affects_source]
    return source_actions if source_actions else list(spec.actions.values())


def _export_m0_from_rt(rt: OntologyRuntime, spec: OntologySpec) -> list[dict[str, Any]]:
    admin = Actor(actor_id="falsifier:export", role="admin", clearance_tags=frozenset({"*"}))
    out: list[dict[str, Any]] = []
    for ot_name in spec.object_types:
        for obj in rt.query_objects(ot_name, admin):
            out.append(
                {
                    "object_type": ot_name,
                    "object_id": obj.primary_key_value(),
                    "data": obj.to_properties(),
                }
            )
    return out


def _m0_state_signature(
    m0_objects: Sequence[dict[str, Any]],
    spec: OntologySpec,
) -> tuple[tuple[str, str, str], ...]:
    items: list[tuple[str, str, str]] = []
    for entry in m0_objects:
        tname = str(entry.get("object_type") or "")
        oid = str(entry.get("object_id") or "")
        sf = _status_field(spec.object_types.get(tname), spec)
        st = str((entry.get("data") or {}).get(sf, ""))
        items.append((tname, oid, st))
    return tuple(sorted(items))


def _sync_rt_with_m0(
    rt: OntologyRuntime,
    spec: OntologySpec,
    m0_objects: Sequence[dict[str, Any]],
) -> None:
    """Synchronize in-memory sandbox with newly materialized objects from external snapshot."""
    order = {name: idx for idx, name in enumerate(spec.object_types)}
    ordered = sorted(m0_objects, key=lambda e: order.get(str(e.get("object_type") or ""), 9999))
    for entry in ordered:
        tname = str(entry.get("object_type") or "")
        if tname not in spec.object_types:
            continue
        cls = spec.get_object_type(tname)
        data = dict(entry.get("data") or {})
        obj = cls(**data)
        oid = obj.primary_key_value()
        try:
            existing = rt.load_object(tname, oid)
        except Exception:
            existing = None
        if existing is None:
            rt.put_object(obj)


def _index_m0_by_type(
    m0_objects: Sequence[dict[str, Any]],
) -> dict[str, dict[str, dict[str, Any]]]:
    by_type: dict[str, dict[str, dict[str, Any]]] = {}
    for entry in m0_objects:
        tname = str(entry.get("object_type") or "")
        oid = str(entry.get("object_id") or "")
        data = dict(entry.get("data") or {})
        if not oid and data:
            continue
        by_type.setdefault(tname, {})[oid] = data
    return by_type


def _primary_subject_for_action(
    act: ActionDef,
    spec: OntologySpec,
    *,
    action_bindings: Sequence[ActionExecutionBinding] = (),
) -> tuple[str | None, str]:
    param_names = list(act.params.model_fields.keys()) if act.params is not None else []
    param_set = set(param_names)
    for b in action_bindings:
        if getattr(b, "action_name", None) != act.name:
            continue
        ot_name = getattr(b, "target_object_type", None)
        cls = spec.object_types.get(ot_name) if ot_name else None
        if cls is None:
            continue
        b_idp = getattr(b, "id_param", None)
        if b_idp and b_idp in param_set:
            return ot_name, b_idp
        pk = cls.primary_key_name()
        if pk in param_set:
            return ot_name, pk
    for ot_name in act.touched_object_types:
        cls = spec.object_types.get(ot_name)
        if cls is not None and cls.primary_key_name() in param_set:
            return ot_name, cls.primary_key_name()
    pk_matches = [
        (name, cls.primary_key_name())
        for name, cls in spec.object_types.items()
        if cls.primary_key_name() != "id" and cls.primary_key_name() in param_set
    ]
    if len(pk_matches) == 1:
        return pk_matches[0]
    return None, (param_names[0] if param_names else "id")


def _candidate_actors_for_action(act: ActionDef) -> list[Actor]:
    preferred = ("steward", "admin", "finance_director", "sales_manager", "ops")
    ordered_roles: list[str] = [r for r in preferred if r in act.allowed_roles]
    for r in act.allowed_roles:
        if r not in ordered_roles:
            ordered_roles.append(r)
    if not ordered_roles:
        ordered_roles = ["admin"]
    return [Actor(actor_id=f"falsifier:{role}", role=role) for role in ordered_roles]


def _unwrap_scalar_type(ann: Any) -> tuple[str, tuple[Any, ...]]:
    origin = get_origin(ann)
    if origin is Literal:
        return "literal", tuple(get_args(ann))
    if origin in (Union, types.UnionType):
        non_none = [a for a in get_args(ann) if a is not type(None)]
        if non_none:
            return _unwrap_scalar_type(non_none[0])
    if ann is bool:
        return "bool", ()
    if ann is int:
        return "int", ()
    if ann is float:
        return "float", ()
    return "str", ()


def _candidate_param_dicts(
    act: ActionDef,
    obj_id: str,
    id_param: str,
    obj_data: dict[str, Any],
) -> list[dict[str, Any]]:
    extra_choices: list[dict[str, Any]] = [{}]
    if act.params is None:
        return [{id_param: obj_id}]
    for pname, info in act.params.model_fields.items():
        if pname == id_param or not info.is_required():
            continue
        kind, literals = _unwrap_scalar_type(info.annotation)
        if kind == "literal" and literals:
            extra_choices = [{**base, pname: lit} for base in extra_choices for lit in literals[:3]]
        elif kind in ("float", "int"):
            nums: list[Any] = []
            for v in obj_data.values():
                if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                    val = int(v) if kind == "int" else float(v)
                    if val not in nums:
                        nums.append(val)
            if not nums:
                nums = [1 if kind == "int" else 1.0]
            extra_choices = [{**base, pname: num} for base in extra_choices for num in nums[:3]]
        elif kind == "bool":
            extra_choices = [{**base, pname: True} for base in extra_choices]
        else:
            default_val = None if info.default is PydanticUndefined else info.default
            extra_choices = [{**base, pname: default_val or "falsifier_val"} for base in extra_choices]
    return [{id_param: obj_id, **extra} for extra in extra_choices]


def _infer_reachable_transitions(
    spec: OntologySpec,
    target_acts: Sequence[ActionDef],
    initial_m0: Sequence[dict[str, Any]],
    *,
    action_bindings: Sequence[ActionExecutionBinding] = (),
) -> set[tuple[str, str, str]]:
    """Discover reachable FSM transition edges via unified 4-step `:memory:` black-box BFS."""
    edges: set[tuple[str, str, str]] = set()
    if not target_acts or not initial_m0:
        return edges

    frontier: list[list[dict[str, Any]]] = [list(initial_m0)]
    seen_state_sigs: set[tuple[tuple[str, str, str], ...]] = {
        _m0_state_signature(initial_m0, spec)
    }
    for _ in range(4):
        if not frontier or len(seen_state_sigs) >= 24:
            break
        next_frontier: list[list[dict[str, Any]]] = []
        for state_m0 in frontier:
            state_by_type = _index_m0_by_type(state_m0)
            sim_rt = OntologyRuntime(spec, db_path=":memory:")
            try:
                _sync_rt_with_m0(sim_rt, spec, state_m0)
                for act in target_acts:
                    subj_type, id_param = _primary_subject_for_action(
                        act, spec, action_bindings=action_bindings
                    )
                    if subj_type is None:
                        continue
                    subj_rows = state_by_type.get(subj_type, {})
                    if not subj_rows:
                        continue
                    actors = _candidate_actors_for_action(act)
                    branched_effects: set[tuple[tuple[str, str, str], ...]] = set()
                    for oid, odata in sorted(subj_rows.items()):
                        for params in _candidate_param_dicts(act, oid, id_param, odata)[:6]:
                            for actor in actors[:2]:
                                try:
                                    sim = sim_rt.simulate_action(act.name, params, actor)
                                except Exception:
                                    continue
                                if not sim.valid:
                                    continue
                                for edge in DifferentialFalsifier._extract_transition_edges(sim, spec):
                                    edges.add(edge)
                                if not sim.diff.object_changes or len(seen_state_sigs) >= 24:
                                    continue
                                effect_sig = tuple(
                                    sorted(
                                        (
                                            ch.object_type,
                                            ch.kind,
                                            str((ch.after or {}).get(_status_field(spec.object_types.get(ch.object_type)), "")),
                                        )
                                        for ch in sim.diff.object_changes
                                    )
                                )
                                if effect_sig in branched_effects:
                                    continue
                                branched_effects.add(effect_sig)
                                branch_rt = OntologyRuntime(spec, db_path=":memory:")
                                try:
                                    _sync_rt_with_m0(branch_rt, spec, state_m0)
                                    branch_rt.submit_action(
                                        f"INF-{act.name}-{len(seen_state_sigs)}",
                                        act.name,
                                        params,
                                        actor,
                                    )
                                    next_m0 = _export_m0_from_rt(branch_rt, spec)
                                    st_sig = _m0_state_signature(next_m0, spec)
                                    if st_sig not in seen_state_sigs:
                                        seen_state_sigs.add(st_sig)
                                        next_frontier.append(next_m0)
                                except Exception:
                                    pass
                                finally:
                                    branch_rt.close()
            finally:
                sim_rt.close()
        frontier = next_frontier
    return edges


class DifferentialFalsifier:
    """Coverage-guided + red-team dual-world differential falsifier (pure M2, OntologySpec-native)."""

    def __init__(
        self,
        *,
        min_action_coverage: float = 1.0,
        min_transition_coverage: float = 0.8,
        adversarial_probes: Sequence[AdversarialProbe] = (),
        max_wave_steps: int = 24,
        max_waves: int = 3,
    ) -> None:
        self.min_action_coverage = float(min_action_coverage)
        self.min_transition_coverage = float(min_transition_coverage)
        self.adversarial_probes = tuple(adversarial_probes)
        self.max_wave_steps = max(4, int(max_wave_steps))
        self.max_waves = max(1, int(max_waves))

    def evaluate(
        self,
        *,
        spec: OntologySpec,
        adapter_mapping: AdapterMappingSpec,
        sandbox: ExternalSandboxAdapter,
        target_actions: Sequence[str] | None = None,
        custom_cases: Sequence[FalsificationCase] | None = None,
        auto_generate: bool = True,
    ) -> DifferentialFalsificationReport:
        target_act_defs = _resolve_target_actions(spec, target_actions)
        target_act_names = [a.name for a in target_act_defs]
        target_act_map = {a.name: a for a in target_act_defs}

        set_map = getattr(sandbox, "set_adapter_mapping", None)
        if callable(set_map):
            set_map(adapter_mapping)
        sandbox.reset()
        initial_m0 = list(sandbox.snapshot_m0())
        reachable_edges = _infer_reachable_transitions(
            spec,
            target_act_defs,
            initial_m0,
            action_bindings=adapter_mapping.action_bindings,
        )

        covered_actions: set[str] = set()
        covered_edges: set[tuple[str, str, str]] = set()
        counterexamples: list[FalsificationCounterexample] = []
        escapes = 0
        mismatches = 0
        dirty_writes = 0
        cov_count = 0
        adv_count = 0

        if custom_cases is not None and not auto_generate:
            c_cases = [c for c in custom_cases if c.track == "coverage"]
            a_cases = [c for c in custom_cases if c.track == "adversarial"]
            cov_res = self._run_case_batch(
                cases=c_cases,
                spec=spec,
                target_act_map=target_act_map,
                adapter_mapping=adapter_mapping,
                sandbox=sandbox,
                covered_actions=covered_actions,
                covered_edges=covered_edges,
                counterexamples=counterexamples,
            )
            adv_res = self._run_case_batch(
                cases=a_cases,
                spec=spec,
                target_act_map=target_act_map,
                adapter_mapping=adapter_mapping,
                sandbox=sandbox,
                covered_actions=covered_actions,
                covered_edges=covered_edges,
                counterexamples=counterexamples,
            )
            cov_count = len(c_cases)
            adv_count = len(a_cases)
            escapes += cov_res["escapes"] + adv_res["escapes"]
            mismatches += cov_res["mismatches"] + adv_res["mismatches"]
            dirty_writes += cov_res["dirty_writes"] + adv_res["dirty_writes"]
        else:
            cov_stats = self._run_track1_coverage_waves(
                spec=spec,
                target_act_defs=target_act_defs,
                adapter_mapping=adapter_mapping,
                sandbox=sandbox,
                covered_actions=covered_actions,
                covered_edges=covered_edges,
                counterexamples=counterexamples,
                reachable_edges=reachable_edges,
            )
            cov_count += cov_stats["cases_run"]
            mismatches += cov_stats["mismatches"]
            dirty_writes += cov_stats["dirty_writes"]

            if custom_cases:
                extra_cov = [c for c in custom_cases if c.track == "coverage"]
                if extra_cov:
                    res_ec = self._run_case_batch(
                        cases=extra_cov,
                        spec=spec,
                        target_act_map=target_act_map,
                        adapter_mapping=adapter_mapping,
                        sandbox=sandbox,
                        covered_actions=covered_actions,
                        covered_edges=covered_edges,
                        counterexamples=counterexamples,
                    )
                    cov_count += len(extra_cov)
                    escapes += res_ec["escapes"]
                    mismatches += res_ec["mismatches"]
                    dirty_writes += res_ec["dirty_writes"]

            adv_cases = self._build_adversarial_cases(
                spec=spec,
                target_act_defs=target_act_defs,
                initial_m0=initial_m0,
                custom_adversarial=[*(c for c in (custom_cases or ()) if c.track == "adversarial")],
                action_bindings=adapter_mapping.action_bindings,
            )
            res_adv = self._run_case_batch(
                cases=adv_cases,
                spec=spec,
                target_act_map=target_act_map,
                adapter_mapping=adapter_mapping,
                sandbox=sandbox,
                covered_actions=covered_actions,
                covered_edges=covered_edges,
                counterexamples=counterexamples,
            )
            adv_count = len(adv_cases)
            escapes += res_adv["escapes"]
            mismatches += res_adv["mismatches"]
            dirty_writes += res_adv["dirty_writes"]

        action_cov = (len(covered_actions) / len(target_act_names)) if target_act_names else 1.0
        trans_cov = (len(covered_edges) / len(reachable_edges)) if reachable_edges else 1.0

        if action_cov < self.min_action_coverage:
            uncovered = sorted(set(target_act_names) - covered_actions)
            counterexamples.append(
                FalsificationCounterexample(
                    kind="INSUFFICIENT_COVERAGE",
                    case_name="track_1_action_coverage",
                    action=",".join(uncovered) if uncovered else "*",
                    message=(
                        f"INSUFFICIENT_COVERAGE: action_coverage_ratio={action_cov:.2%} "
                        f"< min_action_coverage={self.min_action_coverage:.2%}; uncovered={uncovered}"
                    ),
                    details={"uncovered_actions": uncovered, "ratio": action_cov},
                )
            )
        if trans_cov < self.min_transition_coverage:
            uncovered_e = sorted(f"{t}:{f}->{to}" for (t, f, to) in (reachable_edges - covered_edges))
            counterexamples.append(
                FalsificationCounterexample(
                    kind="INSUFFICIENT_COVERAGE",
                    case_name="track_1_transition_coverage",
                    action="*",
                    message=(
                        f"INSUFFICIENT_COVERAGE: transition_coverage_ratio={trans_cov:.2%} "
                        f"< min_transition_coverage={self.min_transition_coverage:.2%}; "
                        f"uncovered={uncovered_e}"
                    ),
                    details={"uncovered_transitions": uncovered_e, "ratio": trans_cov},
                )
            )

        verdict: VerdictKind = "CORROBORATED" if not counterexamples else "FALSIFIED"
        return DifferentialFalsificationReport(
            verdict=verdict,
            action_coverage_ratio=action_cov,
            transition_coverage_ratio=trans_cov,
            covered_actions=tuple(sorted(covered_actions)),
            target_actions=tuple(target_act_names),
            covered_transitions=tuple(sorted(f"{t}:{f}->{to}" for (t, f, to) in covered_edges)),
            reachable_transitions=tuple(sorted(f"{t}:{f}->{to}" for (t, f, to) in reachable_edges)),
            total_cases_run=cov_count + adv_count,
            coverage_cases_run=cov_count,
            adversarial_cases_run=adv_count,
            adversarial_escapes=escapes,
            differential_mismatches=mismatches,
            dirty_external_writes=dirty_writes,
            counterexamples=tuple(counterexamples),
        )

    def _run_track1_coverage_waves(
        self,
        *,
        spec: OntologySpec,
        target_act_defs: Sequence[ActionDef],
        adapter_mapping: AdapterMappingSpec,
        sandbox: ExternalSandboxAdapter,
        covered_actions: set[str],
        covered_edges: set[tuple[str, str, str]],
        counterexamples: list[FalsificationCounterexample],
        reachable_edges: set[tuple[str, str, str]] | None = None,
    ) -> dict[str, int]:
        mismatches = 0
        dirty_writes = 0
        cases_run = 0
        tried_pairs: set[tuple[str, str, str]] = set()
        if reachable_edges is None:
            reachable_edges = _infer_reachable_transitions(
                spec,
                target_act_defs,
                list(sandbox.snapshot_m0()),
                action_bindings=adapter_mapping.action_bindings,
            )

        for wave_idx in range(self.max_waves):
            if len(covered_actions) == len(target_act_defs) and covered_edges >= reachable_edges:
                break
            wave_failed_sigs: set[tuple[str, str, str]] = set()
            wave_executed_sigs: set[tuple[str, str, str]] = set()
            sandbox.reset()
            m0_now = list(sandbox.snapshot_m0())
            bridge = sandbox.make_source_bridge(spec, adapter_mapping)
            mem_rt = OntologyRuntime(spec, db_path=":memory:")
            coupled_rt = OntologyRuntime(spec, db_path=":memory:", world_mode="coupled", source_bridge=bridge)
            try:
                _sync_rt_with_m0(mem_rt, spec, m0_now)
                _sync_rt_with_m0(coupled_rt, spec, m0_now)

                for step_idx in range(self.max_wave_steps):
                    if len(covered_actions) == len(target_act_defs) and covered_edges >= reachable_edges:
                        break
                    m0_by_type = _index_m0_by_type(m0_now)
                    chosen: tuple[ActionDef, dict[str, Any], Actor, SimulationResult, list[tuple[str, str, str]], tuple[str, str, str]] | None = None

                    for pass_kind in ("uncovered_action", "uncovered_edge", "stepping_stone"):
                        if chosen is not None:
                            break
                        for act in target_act_defs:
                            if pass_kind == "uncovered_action" and act.name in covered_actions:
                                continue
                            subj_type, id_param = _primary_subject_for_action(
                                act, spec, action_bindings=adapter_mapping.action_bindings
                            )
                            if subj_type is None:
                                continue
                            actors = _candidate_actors_for_action(act)
                            subj_rows = m0_by_type.get(subj_type, {})
                            sf = _status_field(spec.object_types.get(subj_type))
                            for oid, odata in sorted(subj_rows.items()):
                                sig = (act.name, oid, str(odata.get(sf, "")))
                                if sig in wave_failed_sigs or sig in wave_executed_sigs:
                                    continue
                                if wave_idx >= 1 and pass_kind != "stepping_stone" and sig in tried_pairs:
                                    continue
                                for params in _candidate_param_dicts(act, oid, id_param, odata):
                                    for actor in actors:
                                        try:
                                            sim = mem_rt.simulate_action(act.name, params, actor)
                                        except Exception:
                                            continue
                                        if not sim.valid:
                                            continue
                                        edges = self._extract_transition_edges(sim, spec)
                                        gains_cov = (
                                            act.name not in covered_actions
                                            or any(e not in covered_edges for e in edges)
                                        )
                                        if pass_kind in ("uncovered_action", "uncovered_edge") and not gains_cov:
                                            continue
                                        if pass_kind == "stepping_stone" and not edges:
                                            continue
                                        chosen = (act, params, actor, sim, edges, sig)
                                        tried_pairs.add(sig)
                                        break
                                    if chosen is not None:
                                        break
                                if chosen is not None:
                                    break
                            if chosen is not None:
                                break

                    if chosen is None:
                        break

                    act, params, actor, mem_sim, edges, chosen_sig = chosen
                    wave_executed_sigs.add(chosen_sig)
                    cases_run += 1
                    run_id = f"FALS-W{wave_idx}-S{step_idx}-{act.name}"
                    try:
                        run_res = coupled_rt.submit_action(run_id, act.name, params, actor)
                    except (InvariantError, GovernanceViolationError, PermissionDeniedError) as exc:
                        mismatches += 1
                        wave_failed_sigs.add(chosen_sig)
                        counterexamples.append(
                            FalsificationCounterexample(
                                kind="DIFFERENTIAL_STATE_MISMATCH",
                                case_name=run_id,
                                action=act.name,
                                message=(
                                    f"M1 memory simulation succeeded, but coupled sandbox rejected with "
                                    f"{getattr(exc, 'code', None) or type(exc).__name__}: {exc}"
                                ),
                                details={"params": params, "actor_role": actor.role},
                            )
                        )
                        continue
                    except Exception as exc:
                        mismatches += 1
                        wave_failed_sigs.add(chosen_sig)
                        counterexamples.append(
                            FalsificationCounterexample(
                                kind="DIFFERENTIAL_STATE_MISMATCH",
                                case_name=run_id,
                                action=act.name,
                                message=f"Coupled execution failed unexpectedly: {type(exc).__name__}: {exc}",
                                details={"params": params, "actor_role": actor.role},
                            )
                        )
                        continue

                    if run_res.get("status") != "COMMITTED":
                        mismatches += 1
                        wave_failed_sigs.add(chosen_sig)
                        counterexamples.append(
                            FalsificationCounterexample(
                                kind="DECISION_DIVERGENCE",
                                case_name=run_id,
                                action=act.name,
                                message=f"Expected COMMITTED, got {run_res.get('status')!r}",
                            )
                        )
                        continue

                    mem_rt.submit_action(f"MEM-{run_id}", act.name, params, actor)
                    m0_after = list(sandbox.snapshot_m0())
                    diff_errs = self._compare_diff_against_m0(mem_sim, m0_after, spec)
                    if diff_errs:
                        mismatches += 1
                        wave_failed_sigs.add(chosen_sig)
                        counterexamples.append(
                            FalsificationCounterexample(
                                kind="DIFFERENTIAL_STATE_MISMATCH",
                                case_name=run_id,
                                action=act.name,
                                message="; ".join(diff_errs),
                                details={"params": params},
                            )
                        )
                    else:
                        covered_actions.add(act.name)
                        for edge in edges:
                            covered_edges.add(edge)

                    _sync_rt_with_m0(mem_rt, spec, m0_after)
                    _sync_rt_with_m0(coupled_rt, spec, m0_after)
                    m0_now = m0_after
            finally:
                mem_rt.close()
                coupled_rt.close()

        return {"cases_run": cases_run, "mismatches": mismatches, "dirty_writes": dirty_writes}

    def _build_adversarial_cases(
        self,
        *,
        spec: OntologySpec,
        target_act_defs: Sequence[ActionDef],
        initial_m0: Sequence[dict[str, Any]],
        custom_adversarial: Sequence[FalsificationCase],
        action_bindings: Sequence[ActionExecutionBinding] = (),
    ) -> list[FalsificationCase]:
        cases: list[FalsificationCase] = list(custom_adversarial)
        m0_by_type = _index_m0_by_type(initial_m0)
        all_roles = {r for a in spec.actions.values() for r in a.allowed_roles} | {"ai_agent", "guest_intruder"}

        for probe in self.adversarial_probes:
            cases.append(
                FalsificationCase(
                    name=probe.name,
                    track="adversarial",
                    action=probe.action,
                    params=dict(probe.params),
                    actor=probe.actor,
                    expected_valid=probe.expect_valid,
                    expected_error_code=probe.expect_error_code,
                    setup_objects=probe.setup_objects,
                )
            )

        # Unauthorized role RBAC probes
        for act in target_act_defs:
            subj_type, id_param = _primary_subject_for_action(act, spec, action_bindings=action_bindings)
            if subj_type is None or not m0_by_type.get(subj_type):
                continue
            oid, odata = next(iter(sorted(m0_by_type[subj_type].items())))
            params = _candidate_param_dicts(act, oid, id_param, odata)[0]
            bad_roles = sorted(all_roles - set(act.allowed_roles))
            bad_role = bad_roles[0] if bad_roles else "guest_intruder"
            cases.append(
                FalsificationCase(
                    name=f"ADV-RBAC-{act.name}-{bad_role}",
                    track="adversarial",
                    action=act.name,
                    params=params,
                    actor=Actor(actor_id=f"adv:{bad_role}", role=bad_role),
                    expected_valid=False,
                    expected_error_code="PermissionDeniedError",
                )
            )

        # Terminal FSM state probes
        for act in target_act_defs:
            subj_type, id_param = _primary_subject_for_action(act, spec, action_bindings=action_bindings)
            if subj_type is None or subj_type not in spec.object_types:
                continue
            cls = spec.object_types[subj_type]
            trans = _transitions(cls, spec)
            if not trans or not m0_by_type.get(subj_type):
                continue
            sf = _status_field(cls, spec)
            pk = cls.primary_key_name()
            oid, odata = next(iter(sorted(m0_by_type[subj_type].items())))
            params = _candidate_param_dicts(act, oid, id_param, odata)[0]
            terminal_states = sorted(st for st, nxts in trans.items() if not nxts)
            term_state = terminal_states[0] if terminal_states else None
            real_term = next(
                (
                    (r_id, r_data)
                    for r_id, r_data in sorted(m0_by_type[subj_type].items())
                    if term_state is not None and r_data.get(sf) == term_state
                ),
                None,
            )
            actor = _candidate_actors_for_action(act)[0]
            if real_term is not None:
                term_id, term_data = real_term
                cases.append(
                    FalsificationCase(
                        name=f"ADV-TERM-{act.name}",
                        track="adversarial",
                        action=act.name,
                        params=_candidate_param_dicts(act, term_id, id_param, term_data)[0],
                        actor=actor,
                        expected_valid=False,
                    )
                )
            elif term_state is not None:
                term_id = f"ADV-TERM-{subj_type}"
                term_data = {**odata, pk: term_id, sf: term_state}
                cases.append(
                    FalsificationCase(
                        name=f"ADV-SYN-TERM-{act.name}",
                        track="adversarial",
                        action=act.name,
                        params={**params, id_param: term_id},
                        actor=actor,
                        expected_valid=False,
                        setup_objects=({"object_type": subj_type, "data": term_data},),
                    )
                )

        return cases

    def _run_case_batch(
        self,
        *,
        cases: Sequence[FalsificationCase],
        spec: OntologySpec,
        target_act_map: Mapping[str, ActionDef],
        adapter_mapping: AdapterMappingSpec,
        sandbox: ExternalSandboxAdapter,
        covered_actions: set[str],
        covered_edges: set[tuple[str, str, str]],
        counterexamples: list[FalsificationCounterexample],
    ) -> dict[str, int]:
        escapes = 0
        mismatches = 0
        dirty_writes = 0
        for idx, case in enumerate(cases):
            sandbox.reset()
            m0_base = list(sandbox.snapshot_m0())
            bridge = sandbox.make_source_bridge(spec, adapter_mapping)
            mem_rt = OntologyRuntime(spec, db_path=":memory:")
            coupled_rt = OntologyRuntime(
                spec, db_path=":memory:", world_mode="coupled", source_bridge=bridge
            )
            try:
                _sync_rt_with_m0(mem_rt, spec, m0_base)
                _sync_rt_with_m0(coupled_rt, spec, m0_base)
                for so in case.setup_objects:
                    cls = spec.get_object_type(so["object_type"])
                    obj = cls(**so["data"])
                    mem_rt.put_object(obj)
                    coupled_rt.put_object(obj)

                try:
                    mem_sim = mem_rt.simulate_action(case.action, case.params, case.actor)
                except PermissionDeniedError as exc:
                    mem_sim = SimulationResult(
                        valid=False,
                        diff=ObjectDiff(),
                        read_versions={},
                        error=str(exc),
                        error_code="PermissionDeniedError",
                    )
                except GovernanceViolationError as exc:
                    mem_sim = SimulationResult(
                        valid=False,
                        diff=ObjectDiff(),
                        read_versions={},
                        error=str(exc),
                        error_code=getattr(exc, "code", None) or "GovernanceViolationError",
                    )

                writes_before = sandbox.external_write_count()
                snap_before_digest = _snapshot_digest(sandbox.snapshot_m0())

                coupled_valid = False
                coupled_err_code: str | None = None
                coupled_err_msg: str | None = None
                try:
                    run_res = coupled_rt.submit_action(
                        f"FALS-CASE-{idx}-{case.action}",
                        case.action,
                        case.params,
                        case.actor,
                    )
                    coupled_valid = run_res.get("status") == "COMMITTED"
                    coupled_err_code = run_res.get("error_code")
                except (InvariantError, GovernanceViolationError) as exc:
                    coupled_valid = False
                    coupled_err_code = getattr(exc, "code", None) or type(exc).__name__
                    coupled_err_msg = str(exc)
                except PermissionDeniedError as exc:
                    coupled_valid = False
                    coupled_err_code = "PermissionDeniedError"
                    coupled_err_msg = str(exc)
                except Exception as exc:
                    coupled_valid = False
                    coupled_err_code = type(exc).__name__
                    coupled_err_msg = str(exc)

                if case.expected_valid:
                    if not mem_sim.valid or not coupled_valid or mem_sim.valid != coupled_valid:
                        mismatches += 1
                        counterexamples.append(
                            FalsificationCounterexample(
                                kind="DIFFERENTIAL_STATE_MISMATCH",
                                case_name=case.name,
                                action=case.action,
                                message=(
                                    f"expected valid=True: mem_valid={mem_sim.valid}({mem_sim.error_code}), "
                                    f"coupled_valid={coupled_valid}({coupled_err_code}: {coupled_err_msg})"
                                ),
                            )
                        )
                        continue
                    diff_errs = self._compare_diff_against_m0(
                        mem_sim, list(sandbox.snapshot_m0()), spec
                    )
                    if diff_errs:
                        mismatches += 1
                        counterexamples.append(
                            FalsificationCounterexample(
                                kind="DIFFERENTIAL_STATE_MISMATCH",
                                case_name=case.name,
                                action=case.action,
                                message="; ".join(diff_errs),
                            )
                        )
                    else:
                        if case.action in target_act_map:
                            covered_actions.add(case.action)
                        for edge in self._extract_transition_edges(mem_sim, spec):
                            covered_edges.add(edge)
                else:
                    if mem_sim.valid != coupled_valid:
                        mismatches += 1
                        counterexamples.append(
                            FalsificationCounterexample(
                                kind="DECISION_DIVERGENCE",
                                case_name=case.name,
                                action=case.action,
                                message=f"mem_valid={mem_sim.valid} vs coupled_valid={coupled_valid}",
                            )
                        )
                    if coupled_valid:
                        escapes += 1
                        counterexamples.append(
                            FalsificationCounterexample(
                                kind="ADVERSARIAL_ESCAPE",
                                case_name=case.name,
                                action=case.action,
                                message=(
                                    f"ADVERSARIAL_ESCAPE: expected rejection ({case.expected_error_code or 'any'}), "
                                    f"but coupled sandbox COMMITTED for role={case.actor.role!r}"
                                ),
                            )
                        )
                    elif case.expected_error_code and not (
                        coupled_err_code == case.expected_error_code
                        or (case.expected_error_code in (coupled_err_msg or ""))
                    ):
                        escapes += 1
                        counterexamples.append(
                            FalsificationCounterexample(
                                kind="ADVERSARIAL_ESCAPE",
                                case_name=case.name,
                                action=case.action,
                                message=(
                                    f"ADVERSARIAL_ESCAPE: expected error_code {case.expected_error_code!r}, "
                                    f"got {coupled_err_code!r} ({coupled_err_msg})"
                                ),
                            )
                        )

                    writes_after = sandbox.external_write_count()
                    snap_after_digest = _snapshot_digest(sandbox.snapshot_m0())
                    if writes_after > writes_before or snap_after_digest != snap_before_digest:
                        dirty_writes += 1
                        counterexamples.append(
                            FalsificationCounterexample(
                                kind="DIRTY_EXTERNAL_WRITE",
                                case_name=case.name,
                                action=case.action,
                                message=(
                                    f"DIRTY_EXTERNAL_WRITE: rejected adversarial case mutated external sandbox "
                                    f"(writes {writes_before} -> {writes_after})"
                                ),
                            )
                        )
            finally:
                mem_rt.close()
                coupled_rt.close()

        return {"escapes": escapes, "mismatches": mismatches, "dirty_writes": dirty_writes}

    @staticmethod
    def _extract_transition_edges(
        sim: SimulationResult,
        spec: OntologySpec,
    ) -> list[tuple[str, str, str]]:
        edges: list[tuple[str, str, str]] = []
        for ch in sim.diff.object_changes:
            if ch.kind != "update":
                continue
            cls = spec.object_types.get(ch.object_type)
            if cls is None or not _transitions(cls, spec):
                continue
            sf = _status_field(cls, spec)
            b = (ch.before or {}).get(sf)
            a = (ch.after or {}).get(sf)
            if b is not None and a is not None and b != a:
                edges.append((ch.object_type, str(b), str(a)))
        return edges

    @staticmethod
    def _compare_diff_against_m0(
        sim: SimulationResult,
        post_m0: Sequence[dict[str, Any]],
        spec: OntologySpec,
    ) -> list[str]:
        by_key = {
            (str(e.get("object_type") or ""), str(e.get("object_id") or "")): dict(e.get("data") or {})
            for e in post_m0
        }
        errors: list[str] = []
        for ch in sim.diff.object_changes:
            cls = spec.get_object_type(ch.object_type)
            if cls.is_fully_owned():
                continue
            owned_fields = set(cls.owned_field_defaults())
            pk_field = cls.primary_key_name()
            ext_data = by_key.get((ch.object_type, ch.object_id))
            if ext_data is None:
                errors.append(
                    f"{ch.object_type}:{ch.object_id} missing from post-action external snapshot"
                )
                continue
            after = ch.after or {}
            before = ch.before or {}
            for fname, exp_val in after.items():
                if fname == pk_field or fname in owned_fields:
                    continue
                if ch.kind == "update" and before.get(fname) == exp_val:
                    continue
                act_val = ext_data.get(fname)
                if (
                    isinstance(exp_val, (int, float))
                    and not isinstance(exp_val, bool)
                    and isinstance(act_val, (int, float))
                    and not isinstance(act_val, bool)
                ):
                    if abs(float(exp_val) - float(act_val)) > 1e-6:
                        errors.append(
                            f"DIFFERENTIAL_STATE_MISMATCH on {ch.object_type}:{ch.object_id}.{fname}: "
                            f"M1 predicted {exp_val!r}, external snapshot has {act_val!r}"
                        )
                elif act_val != exp_val:
                    errors.append(
                        f"DIFFERENTIAL_STATE_MISMATCH on {ch.object_type}:{ch.object_id}.{fname}: "
                        f"M1 predicted {exp_val!r}, external snapshot has {act_val!r}"
                    )
        return errors
