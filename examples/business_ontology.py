"""通用商业领域 M1 抽象上位本体（Abstract Business Ontology）。

为企业 ERP / 供应链 / 业财融合等具体领域本体（如 O2C、P2P、WMS、总账）提供
可继承的领域原型与公理约束：

1. :class:`MasterEntity` —— 主数据实体（默认聚合根，低频管护）；
2. :class:`BalanceLedger` —— 存量结存台账（支持账证 $\\Delta$ 守恒与非负边界）；
3. :class:`ProcessDocument` —— 流程作业单据（有限状态机合法跃迁边约束）；
4. :class:`EventVoucher` —— 业务事件凭证/流水（默认 ``__append_only__ = True`` 不可篡改）。

具体业务本体通过 ``spec = OntologySpec(extends=(business_spec,))`` 导入并继承：
* 四个抽象类本身声明 ``__abstract__ = True``，只进入 TBox 谱系与多态检索，不会
  变成具体落库实体表、OSDK 工具或界面卡片；
* 本模块声明的全局状态不变量与跃迁不变量随 ``extends`` 自动注入所有子本体。
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any, ClassVar, Literal, Sequence

from pydantic import BaseModel

from open_ontology.inbox import register_work_item_primitives
from open_ontology.spec import (
    AutoID,
    InvariantError,
    ObjectType,
    OntologyObject,
    OntologySpec,
)

__all__ = [
    "spec",
    "MasterEntity",
    "BalanceLedger",
    "DerivedLedger",
    "ProcessDocument",
    "EventVoucher",
    "WorkCardKind",
    "WorkCardStatus",
    "WorkCard",
    "register_work_card_primitives",
    "settle_work_card",
    "submit_or_open_work_card",
]

spec = OntologySpec()


# ---------------------------------------------------------------------------
# Abstract Business Archetypes (__abstract__ = True; M1 superclasses)
# ---------------------------------------------------------------------------
@spec.object_type
class MasterEntity(OntologyObject):
    """主数据实体原型：低频管护、多为领域聚合根（如客户、物料、仓库）。"""

    __abstract__: ClassVar[bool] = True
    __aggregate_root__: ClassVar[bool] = True
    __non_negative_fields__: ClassVar[tuple[str, ...]] = ()


@spec.object_type
class BalanceLedger(OntologyObject):
    """存量结存台账原型：记录多维组合的当前余额/库存，遵循非负与账证守恒。"""

    __abstract__: ClassVar[bool] = True
    __non_negative_fields__: ClassVar[tuple[str, ...]] = ()
    #: 账证守恒规则：{余额字段名: (凭证类型名, 凭证指向本台账的对象属性字段名, 凭证有符号增量字段名)}
    __voucher_delta_rules__: ClassVar[dict[str, tuple[str, str, str]]] = {}
    __meta_extension_attrs__: ClassVar[tuple[str, ...]] = ("__voucher_delta_rules__",)


@spec.object_type
class DerivedLedger(BalanceLedger):
    """物化派生台账原型：由上游事件凭证同事务推导并受账证 Δ 守恒与非负边界保护，禁止人工直写。"""

    __abstract__: ClassVar[bool] = True


@spec.object_type
class ProcessDocument(OntologyObject):
    """流程作业单据原型：承载履行契约与审批流转的有限状态机。"""

    __abstract__: ClassVar[bool] = True
    __status_field__: ClassVar[str] = "status"
    __initial_statuses__: ClassVar[tuple[str, ...] | None] = None
    __transitions__: ClassVar[dict[str, tuple[str, ...]]] = {}
    __deletable_statuses__: ClassVar[tuple[str, ...] | None] = None


@spec.object_type
class EventVoucher(OntologyObject):
    """业务事件凭证/流水原型：已定格的法律或财务事实，默认仅允许追加与红冲。"""

    __abstract__: ClassVar[bool] = True
    __append_only__: ClassVar[bool] = True


# ---------------------------------------------------------------------------
# Inheritable Business Axioms (State & Transition Invariants)
# ---------------------------------------------------------------------------
@spec.invariant(
    "business_non_negative_fields",
    code="NEGATIVE_BALANCE",
    description="商业台账及主数据声明的非负数值字段（库存量、余额、额度等）均不得小于零。",
)
def business_non_negative_fields(view: Any) -> bool:
    for ot_name, cls in view.spec.object_types.items():
        non_neg_fields = view.spec.get_object_type_def(ot_name).non_negative_fields
        if not non_neg_fields:
            continue
        for obj in view.query(cls):
            for field_name in non_neg_fields:
                value = getattr(obj, field_name, None)
                if isinstance(value, (int, float)) and not isinstance(value, bool) and value < 0:
                    raise InvariantError(
                        f"{cls.__name__}:{obj.primary_key_value()}.{field_name} "
                        f"cannot be negative ({value})",
                        code="NEGATIVE_BALANCE",
                    )
    return True


@spec.transition_invariant(
    "process_document_state_transitions",
    code="ILLEGAL_DOCUMENT_TRANSITION",
    description="所有声明状态机的业务对象（含流程单据与有状态主数据）的创建初态、跃迁边及删除前置状态必须符合模型状态机声明。",
)
def process_document_state_transitions(diff: Any, view: Any) -> bool:
    for change in diff.object_changes:
        tdef = view.spec.get_object_type_def(change.object_type)
        cls = tdef.model_cls
        status_field = tdef.status_field or "status"
        initial_statuses = tdef.initial_statuses
        transitions = tdef.transitions
        deletable_statuses = tdef.deletable_statuses
        if initial_statuses is None and not transitions and deletable_statuses is None:
            continue

        if change.kind == "create":
            if initial_statuses is not None:
                after_status = (change.after or {}).get(status_field)
                if after_status not in initial_statuses:
                    raise InvariantError(
                        f"{cls.__name__}:{change.object_id} created with invalid "
                        f"initial {status_field}={after_status!r}; "
                        f"expected one of {list(initial_statuses)}",
                        code="INVALID_INITIAL_DOCUMENT_STATUS",
                    )
        elif change.kind == "update":
            before_status = (change.before or {}).get(status_field)
            after_status = (change.after or {}).get(status_field)
            if transitions and before_status != after_status:
                allowed_targets = transitions.get(before_status, ())
                if after_status not in allowed_targets:
                    raise InvariantError(
                        f"{cls.__name__}:{change.object_id} illegal transition "
                        f"{before_status!r} -> {after_status!r}; "
                        f"allowed targets: {list(allowed_targets)}",
                        code="ILLEGAL_DOCUMENT_TRANSITION",
                    )
        elif change.kind == "delete":
            if deletable_statuses is not None:
                before_status = (change.before or {}).get(status_field)
                if before_status not in deletable_statuses:
                    raise InvariantError(
                        f"{cls.__name__}:{change.object_id} cannot be deleted "
                        f"from status {before_status!r}; "
                        f"allowed: {list(deletable_statuses)}",
                        code="NON_DELETABLE_DOCUMENT_STATUS",
                    )
    return True


@spec.transition_invariant(
    "voucher_backed_balance_conservation",
    code="UNBACKED_BALANCE_MUTATION",
    description="受账证守恒规则约束的存量结存台账变更必须与同事务新增事件凭证增量精确配平。",
)
def voucher_backed_balance_conservation(diff: Any, view: Any) -> bool:
    for ledger_cls in view.spec.subtypes_of(BalanceLedger):
        tdef = view.spec.get_object_type_def(ledger_cls.__name__)
        rules = tdef.extensions.get("voucher_delta_rules") or getattr(ledger_cls, "__voucher_delta_rules__", {}) or {}
        if not rules:
            continue
        ledger_type = ledger_cls.__name__
        for balance_field, (voucher_type, link_field, delta_field) in rules.items():
            ledger_deltas: dict[str, int | float] = defaultdict(int)
            for change in diff.object_changes:
                if change.object_type != ledger_type:
                    continue
                if change.kind == "create":
                    delta = (change.after or {}).get(balance_field, 0) or 0
                elif change.kind == "update":
                    after_val = (change.after or {}).get(balance_field, 0) or 0
                    before_val = (change.before or {}).get(balance_field, 0) or 0
                    delta = after_val - before_val
                elif change.kind == "delete":
                    before_val = (change.before or {}).get(balance_field, 0) or 0
                    delta = -before_val
                else:
                    delta = 0
                if delta != 0:
                    ledger_deltas[change.object_id] += delta

            voucher_sums: dict[str, int | float] = defaultdict(int)
            for change in diff.object_changes:
                if change.object_type != voucher_type or change.kind != "create":
                    continue
                after_props = change.after or {}
                target_id = after_props.get(link_field)
                delta_val = after_props.get(delta_field, 0) or 0
                if target_id is None:
                    continue
                voucher_sums[str(target_id)] += delta_val

            for ledger_id in sorted(set(ledger_deltas) | set(voucher_sums)):
                expected_ledger = ledger_deltas.get(ledger_id, 0)
                actual_voucher = voucher_sums.get(ledger_id, 0)
                if abs(expected_ledger - actual_voucher) > 1e-9:
                    raise InvariantError(
                        f"{ledger_type}:{ledger_id}.{balance_field} changed by "
                        f"{expected_ledger}, but {voucher_type}.{delta_field} sum "
                        f"in transaction is {actual_voucher}",
                        code="UNBACKED_BALANCE_MUTATION",
                    )
    return True


spec.display = {
    "ontologies": {
        "business_ontology": "商业领域抽象上位本体",
    },
    "categories": {
        "Business": "商业核心",
    },
    "objects": {
        "MasterEntity": "主数据",
        "ProcessDocument": "流程单据",
        "EventVoucher": "事实凭证",
        "DerivedLedger": "派生台账",
        "BalanceLedger": "派生台账",
    },
}


# ---------------------------------------------------------------------------
# Unified M1 Collaboration WorkCard (Approval + Human Task + Dept Work)
# ---------------------------------------------------------------------------
WorkCardKind = Literal["APPROVAL", "HUMAN_TASK", "DEPT_WORK", "MESSAGE"]
WorkCardStatus = Literal[
    "OPEN",
    "IN_PROGRESS",
    "COMPLETED",
    "REJECTED",
    "SLA_BREACHED",
    "CANCELLED",
]

_WORK_CARD_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "OPEN": ("IN_PROGRESS", "COMPLETED", "REJECTED", "SLA_BREACHED", "CANCELLED"),
    "IN_PROGRESS": ("COMPLETED", "REJECTED", "SLA_BREACHED", "CANCELLED"),
    "SLA_BREACHED": ("IN_PROGRESS", "COMPLETED", "REJECTED", "CANCELLED"),
    "COMPLETED": (),
    "REJECTED": (),
    "CANCELLED": (),
}


class WorkCard(ProcessDocument):
    """统一 M1 协作工单卡（收编审批卡、人工任务卡与跨部门协同卡）。

    只承载原始意图与协作元数据，绝不缓存任何跨时间 ``object_diff_json``；
    批准 ``APPROVAL`` 卡时在 $t_1$ 同一 ``EditBatch`` 事务内重新执行
    ``requested_action``，完整重跑全部前置校验与全局不变量并以最新 OCC 版本号落库。
    """

    __primary_key__: ClassVar[str] = "card_id"
    __title__: ClassVar[str] = "requested_action"
    __aggregate_root__: ClassVar[bool] = True
    __owned__: ClassVar[bool] = True
    __status_field__: ClassVar[str] = "status"
    __initial_statuses__: ClassVar[tuple[str, ...]] = ("OPEN",)
    __transitions__: ClassVar[dict[str, tuple[str, ...]]] = _WORK_CARD_TRANSITIONS
    __deletable_statuses__: ClassVar[tuple[str, ...]] = ("CANCELLED",)

    card_id: AutoID
    card_kind: WorkCardKind = "APPROVAL"
    target_object_type: str = ""
    target_object_id: str = ""
    requested_action: str = ""
    requested_params_json: str = "{}"
    requester_actor_id: str
    assignee_role: str = "steward"
    assignee_dept: str = ""
    parent_order_id: str = ""
    status: WorkCardStatus = "OPEN"
    sla_due_at: str = ""
    external_ref: str = ""
    resolution_note: str = ""
    claimed_by_actor_id: str = ""
    resolved_by_actor_id: str = ""


class OpenWorkCardParams(BaseModel):
    card_id: str = ""
    card_kind: WorkCardKind = "APPROVAL"
    target_object_type: str = ""
    target_object_id: str = ""
    requested_action: str = ""
    requested_params_json: str = "{}"
    assignee_role: str = "steward"
    assignee_dept: str = ""
    parent_order_id: str = ""
    sla_due_at: str = ""
    external_ref: str = ""


class ClaimWorkCardParams(BaseModel):
    card_id: str
    external_ref: str = ""


class CompleteWorkCardParams(BaseModel):
    card_id: str
    resolution_note: str = ""
    external_ref: str = ""
    settled_run_id: str = ""


class RejectWorkCardParams(BaseModel):
    card_id: str
    resolution_note: str = ""


class MarkWorkCardSlaBreachedParams(BaseModel):
    card_id: str
    resolution_note: str = ""


class CancelWorkCardParams(BaseModel):
    card_id: str
    resolution_note: str = ""


_APPROVAL_RESOLVER_ROLES: frozenset[str] = frozenset(
    {
        "steward",
        "sales_manager",
        "procurement_manager",
        "finance_director",
        "finance_manager",
        "plant_manager",
        "chief_accountant",
        "hr_director",
        "dept_lead",
        "store_manager",
        "ops_manager",
        "mdm_steward",
        "warehouse",
        "ops",
        "admin",
    }
)


def register_work_card_primitives(
    target_spec: OntologySpec,
    *,
    opener_roles: Sequence[str] | None = None,
    resolver_roles: Sequence[str] | None = None,
) -> OntologySpec:
    """将统一 M1 ``WorkCard`` 通过纯 M2 ``register_work_item_primitives`` 薄配置挂载到具体领域本体。"""
    default_openers = (
        "ai_agent",
        "sales_rep",
        "buyer",
        "ops",
        "clerk",
        "warehouse",
        "steward",
        "admin",
    )
    default_resolvers = (
        "steward",
        "finance_director",
        "sales_manager",
        "dept_lead",
        "warehouse",
        "ops",
        "admin",
    )
    declared_roles = set(target_spec.roles)
    eff_openers = (
        tuple(opener_roles)
        if opener_roles is not None
        else (
            tuple(r for r in default_openers if not declared_roles or r in declared_roles)
            or tuple(sorted(declared_roles))
        )
    )
    eff_resolvers = (
        tuple(resolver_roles)
        if resolver_roles is not None
        else (
            tuple(r for r in default_resolvers if not declared_roles or r in declared_roles)
            or tuple(sorted(declared_roles))
        )
    )
    eff_approval_resolvers = (
        _APPROVAL_RESOLVER_ROLES | set(resolver_roles)
        if resolver_roles is not None
        else _APPROVAL_RESOLVER_ROLES
    )

    if "process_document_state_transitions" not in target_spec.transition_invariants:
        target_spec.transition_invariant(
            "process_document_state_transitions",
            code="ILLEGAL_DOCUMENT_TRANSITION",
            description="流程作业单据的创建初态、状态跃迁边及删除前置状态必须符合模型状态机声明。",
        )(process_document_state_transitions)

    register_work_item_primitives(
        target_spec,
        item_cls=WorkCard,
        id_prefix="WC",
        id_hex_len=10,
        claimed_status="IN_PROGRESS",
        enforce_sod_on_all_complete=True,
        enforce_sod_on_all_reject=True,
        enforce_unique_active_intent=True,
        validate_all_requested_actions=False,
        approval_resolver_roles=eff_approval_resolvers,
        opener_roles=eff_openers,
        resolver_roles=eff_resolvers,
        complete_revert_roles=eff_resolvers,
        cancel_privileged_roles=("steward", "admin"),
        action_names={
            "open": "open_work_card",
            "claim": "claim_work_card",
            "complete": "complete_work_card",
            "reject": "reject_work_card",
            "sla_breach": "mark_work_card_sla_breached",
            "cancel": "cancel_work_card",
        },
        action_descriptions={
            "open": "开立 M1 WorkCard（只记录原始意图与参数，绝不缓存 object_diff_json）。",
            "claim": "认领推进 WorkCard（OPEN/SLA_BREACHED -> IN_PROGRESS）并记录外部回执号。",
            "complete": "批结 WorkCard；若为 APPROVAL 卡且目标动作纯自有则在 t1 当场重算执行，源系统写动作须经 settle_work_card 提供 settled_run_id。",
            "reject": "驳回 WorkCard（校验 SoD 后跃迁为 REJECTED）。",
            "sla_breach": "标记超时未处理 WorkCard 为 SLA_BREACHED。",
            "cancel": "撤销不再需要的 WorkCard（仅原申请人或 steward/admin 可撤销）。",
        },
        param_models={
            "open": OpenWorkCardParams,
            "claim": ClaimWorkCardParams,
            "complete": CompleteWorkCardParams,
            "reject": RejectWorkCardParams,
            "sla_breach": MarkWorkCardSlaBreachedParams,
            "cancel": CancelWorkCardParams,
        },
        error_codes={
            "exists": "WORK_CARD_EXISTS",
            "invalid_intent": "INVALID_WORK_CARD_INTENT",
            "duplicate_active": "DUPLICATE_ACTIVE_WORK_CARD",
            "assignee_mismatch": "WORK_CARD_ASSIGNEE_MISMATCH",
            "cancel_forbidden": "WORK_CARD_CANCEL_FORBIDDEN",
        },
        invariant_names={
            "unique_active": "work_card_unique_active_intent",
            "sod": "work_card_segregation_of_duties",
        },
        invariant_descriptions={
            "unique_active": "同一目标对象上的同类型同动作在途工单（OPEN/IN_PROGRESS）不得重复开卡。",
            "sod": "职责分离（SoD）：WorkCard 的申请人（requester_actor_id）与批结人（resolved_by_actor_id）不得为同一身份。",
        },
        bind_work_item_interface=False,
        include_escalate=False,
        include_sla_breach=True,
        include_cancel=True,
        update_default_display=False,
    )

    target_spec.update_display(
        {
            "objects": {
                "WorkCard": "协同审批工单卡",
            },
            "actions": {
                "open_work_card": "发起协同工单卡",
                "claim_work_card": "认领协同工单卡",
                "complete_work_card": "批结协同工单卡",
                "reject_work_card": "驳回协同工单卡",
                "mark_work_card_sla_breached": "标记工单卡超时",
                "cancel_work_card": "撤销协同工单卡",
            },
            "fields": {
                "card_id": "工单卡编号",
                "card_kind": "工单卡类别",
                "target_object_type": "目标对象类型",
                "target_object_id": "目标对象编号",
                "requested_action": "申请执行动作",
                "requested_params_json": "申请动作参数",
                "requester_actor_id": "发起人标识",
                "assignee_role": "指派审批角色",
                "assignee_dept": "指派协同部门",
                "parent_order_id": "上游父工单编号",
                "sla_due_at": "时效截止时间",
                "external_ref": "外部回执编号",
                "resolution_note": "审批处理意见",
                "claimed_by_actor_id": "认领人标识",
                "resolved_by_actor_id": "批结人标识",
                "settled_run_id": "关联结算流水号",
            },
            "statuses": {
                "OPEN": "待处理",
                "IN_PROGRESS": "处理中",
                "COMPLETED": "已批结",
                "SLA_BREACHED": "已超时",
                "CANCELLED": "已撤销",
                "MESSAGE": "外部协同消息",
            },
        }
    )
    return target_spec


def settle_work_card(
    rt_handle: Any,
    card_id: str,
    approver: Any,
    *,
    resolution_note: str = "",
    external_ref: str = "",
    action_run_id: str | None = None,
    complete_run_id: str | None = None,
) -> dict[str, Any]:
    """按严格双面隔离语义结算一张 ``WorkCard``。

    - 若目标动作纯自有（``affects_source=False``）或非 ``APPROVAL`` 卡：
      直接单次提交 ``complete_work_card``，在同一个 ``EditBatch`` 内于 $t_1$ 重算落库。
    - 若为 ``APPROVAL`` 卡且目标动作写回外部源（``affects_source=True``）：
      先在内存校验状态流转、职责分离（SoD）与指派角色，再在 $t_1$ 单独提交
      ``requested_action``（触发完整前置/不变量校验与 ``SourceBridge``），最后提交
      ``complete_work_card`` 记录 ``settled_run_id`` 并合卡。
    """
    card = rt_handle.get_object(WorkCard, card_id, approver)
    if "COMPLETED" not in _WORK_CARD_TRANSITIONS.get(card.status, ()):
        raise InvariantError(
            f"WorkCard:{card.card_id} in status {card.status!r} cannot transition to 'COMPLETED'",
            code="WORK_CARD_NOT_ACTIVE",
        )

    complete_action = rt_handle.spec.get_action("complete_work_card")
    if complete_action.allowed_roles and approver.role not in complete_action.allowed_roles:
        raise InvariantError(
            f"role {approver.role!r} is not allowed to settle WorkCard:{card.card_id}",
            code="WORK_CARD_RESOLVER_FORBIDDEN",
        )

    if approver.actor_id == card.requester_actor_id:
        raise InvariantError(
            f"SoD violation: requester {approver.actor_id!r} cannot self-resolve WorkCard:{card.card_id}",
            code="SOD_SELF_APPROVAL_FORBIDDEN",
        )
    if card.assignee_role and approver.role not in (card.assignee_role, "admin"):
        raise InvariantError(
            f"WorkCard:{card.card_id} assigned to role {card.assignee_role!r}, "
            f"cannot be handled by role {approver.role!r}",
            code="WORK_CARD_ASSIGNEE_MISMATCH",
        )

    comp_rid = complete_run_id or f"WC-COMP-{uuid.uuid4().hex[:12]}"
    if card.card_kind == "APPROVAL":
        target_action = rt_handle.spec.get_action(card.requested_action)
        if target_action.affects_source:
            target_params = target_action.params.model_validate_json(
                card.requested_params_json or "{}"
            )
            act_rid = action_run_id or f"WC-ACT-{uuid.uuid4().hex[:12]}"
            settled_run = rt_handle.submit_action(
                act_rid,
                card.requested_action,
                target_params,
                approver,
            )
            if settled_run.get("status") != "COMMITTED":
                raise InvariantError(
                    f"WorkCard:{card_id} target action run {act_rid!r} did not commit "
                    f"(status={settled_run.get('status')!r}, error_code={settled_run.get('error_code')!r})",
                    code=str(settled_run.get("error_code") or "WORK_CARD_SETTLEMENT_NOT_COMMITTED"),
                )
            comp_run = rt_handle.submit_action(
                comp_rid,
                "complete_work_card",
                {
                    "card_id": card_id,
                    "resolution_note": resolution_note,
                    "external_ref": external_ref,
                    "settled_run_id": settled_run.get("run_id", act_rid),
                },
                approver,
            )
            return {**comp_run, "settled_action_run": settled_run}

    return rt_handle.submit_action(
        comp_rid,
        "complete_work_card",
        {
            "card_id": card_id,
            "resolution_note": resolution_note,
            "external_ref": external_ref,
        },
        approver,
    )


def submit_or_open_work_card(
    rt_handle: Any,
    run_id: str,
    action_name: str,
    params: BaseModel | dict[str, Any] | None,
    actor: Any,
    *,
    target_object_type: str,
    target_object_id: str,
    assignee_role: str = "steward",
    assignee_dept: str = "",
    card_id: str | None = None,
    sla_due_at: str = "",
    external_ref: str = "",
) -> dict[str, Any]:
    """尝试同步执行目标动作；遇 ``APPROVAL_REQUIRED_*`` 时改开一张 M1 ``WorkCard``。"""
    try:
        return rt_handle.submit_action(run_id, action_name, params, actor)
    except InvariantError as exc:
        if not str(exc.code or "").startswith("APPROVAL_REQUIRED_"):
            raise
        target_action = rt_handle.spec.get_action(action_name)
        if isinstance(params, BaseModel):
            params_json = params.model_dump_json()
        else:
            params_model = target_action.params.model_validate(params or {})
            params_json = params_model.model_dump_json()
        cid = (card_id or run_id).strip()
        card_run = rt_handle.submit_action(
            f"{cid}-OPEN",
            "open_work_card",
            {
                "card_id": cid,
                "card_kind": "APPROVAL",
                "target_object_type": target_object_type,
                "target_object_id": target_object_id,
                "requested_action": action_name,
                "requested_params_json": params_json,
                "assignee_role": assignee_role,
                "assignee_dept": assignee_dept,
                "sla_due_at": sla_due_at,
                "external_ref": external_ref,
            },
            actor,
        )
        return {
            "status": "AWAITING_WORK_CARD",
            "card_id": cid,
            "work_card_status": "OPEN",
            "blocked_run_id": run_id,
            "work_card_run": card_run,
            "error_code": exc.code,
            "error_message": str(exc),
        }


