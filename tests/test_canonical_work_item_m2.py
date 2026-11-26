"""Canonical M2 ``WorkItem`` + ``register_work_item_primitives`` Unification Tests.

Verifies that a brand-new domain ontology with ZERO custom work-item classes can
enable full 6-table collaboration, ``Barrier(3)`` atomic claim mutex, duplicate-intent
prevention, SLA recovery, ``AutonomyRampController`` escalation, Segregation of Duties
(SoD), coupled-source settlement guards, and ``RoleInbox`` cascade closure via a single
``register_work_item_primitives(spec)`` call.
"""

from __future__ import annotations

import json
import threading
from typing import Any, ClassVar

import pytest
from pydantic import BaseModel

from open_ontology import (
    Actor,
    ConcurrencyConflictError,
    EditBatch,
    InvariantError,
    ObjectType,
    OntologyRuntime,
    OntologySpec,
    SourceBridge,
)
from open_ontology.autonomy import (
    ActionAutonomyRule,
    AutonomyPolicy,
    AutonomyRampController,
)
from open_ontology.inbox import (
    WORK_ITEM_INTERFACE_NAME,
    RoleInbox,
    WorkItem,
    infer_work_item_descriptor,
    register_work_item_primitives,
)


def _build_minimal_vault_spec(*, coupled_source: bool = False) -> tuple[OntologySpec, type[ObjectType]]:
    spec = OntologySpec()
    spec.role(
        "operator",
        "Front-desk vault operator",
        kind="internal",
        accepts_external=True,
        allowed_delegate_roles=("treasurer",),
    )
    spec.role(
        "treasurer",
        "Independent vault treasurer & approver",
        kind="internal",
        accepts_external=False,
        allowed_delegate_roles=("operator",),
    )
    spec.role("admin", "System administrator", kind="internal", accepts_external=False)
    spec.role(
        "external_client",
        "External settlement client",
        kind="external",
        allowed_target_roles=("operator",),
    )

    class Vault(ObjectType):
        __primary_key__: ClassVar[str] = "vault_id"
        __title__: ClassVar[str] = "vault_id"
        __owned__: ClassVar[bool] = not coupled_source

        vault_id: str
        balance: int = 10000

    class DisburseVaultParams(BaseModel):
        vault_id: str
        amount: int

    spec.object_type(Vault)

    @spec.edit_function(
        "disburse_vault",
        DisburseVaultParams,
        touched_object_types=("Vault",),
    )
    def _disburse_vault(ctx: EditBatch, params: DisburseVaultParams) -> None:
        if params.amount <= 0:
            raise InvariantError("amount must be positive", code="INVALID_AMOUNT")
        vault = ctx.require(Vault, params.vault_id)
        if vault.balance < params.amount:
            raise InvariantError("insufficient vault balance", code="INSUFFICIENT_VAULT_BALANCE")
        ctx.modify(vault, balance=vault.balance - params.amount)

    spec.declare_action(
        "disburse_vault",
        edit_function="disburse_vault",
        allowed_roles=("operator", "treasurer", "admin"),
        affects_source=coupled_source,
        allow_external_origin=True,
    )

    # Single-line M2 WorkItem registration — zero custom work-item ObjectType or handlers!
    register_work_item_primitives(spec, validate_all_requested_actions=True)
    return spec, Vault


def test_one_line_canonical_work_item_barrier3_claim_mutex_escalation_sod_and_role_inbox() -> None:
    """1-line ``register_work_item_primitives(spec)`` delivers full concurrency, escalation, SoD, and RoleInbox closure."""
    spec, Vault = _build_minimal_vault_spec()

    assert "WorkItem" in spec.object_types
    assert WORK_ITEM_INTERFACE_NAME in spec.interfaces
    desc = infer_work_item_descriptor(spec)
    assert desc is not None
    assert desc.object_type == "WorkItem"
    assert desc.create_op == "open_work_item"
    assert desc.claim_op == "claim_work_item"
    assert desc.accept_op == "complete_work_item"
    assert desc.decline_op == "reject_work_item"
    assert desc.escalate_op == "escalate_work_item"

    op_1 = Actor(actor_id="act:op-1", role="operator", clearance_tags={"*"})
    op_2 = Actor(actor_id="act:op-2", role="operator", clearance_tags={"*"})
    op_3 = Actor(actor_id="act:op-3", role="operator", clearance_tags={"*"})
    treasurer_same = Actor(actor_id="act:op-1", role="treasurer", clearance_tags={"*"})
    treasurer_indep = Actor(actor_id="act:treasurer-2", role="treasurer", clearance_tags={"*"})
    ext_client = Actor(actor_id="act:ext-1", role="external_client", clearance_tags={"*"})

    rt = OntologyRuntime(spec, db_path=":memory:")
    try:
        rt.put_object(Vault(vault_id="V-01", balance=10000))

        # 1. Open WorkItem + duplicate active intent guard
        rt.submit_action(
            "WI-OPEN-RACE",
            "open_work_item",
            {
                "item_id": "WI-RACE-01",
                "card_kind": "EXECUTION",
                "assignee_role": "operator",
                "target_object_type": "Vault",
                "target_object_id": "V-01",
                "requested_action": "disburse_vault",
                "requested_params_json": json.dumps({"vault_id": "V-01", "amount": 400}),
            },
            ext_client,
        )
        with pytest.raises(InvariantError) as dup_exc:
            rt.submit_action(
                "WI-OPEN-DUP",
                "open_work_item",
                {
                    "item_id": "WI-RACE-DUP",
                    "card_kind": "EXECUTION",
                    "assignee_role": "operator",
                    "target_object_type": "Vault",
                    "target_object_id": "V-01",
                    "requested_action": "disburse_vault",
                    "requested_params_json": json.dumps({"vault_id": "V-01", "amount": 400}),
                },
                ext_client,
            )
        assert dup_exc.value.code == "DUPLICATE_ACTIVE_WORK_ITEM"

        # 2. Barrier(3) concurrent atomic claim race across 3 operator agents
        barrier = threading.Barrier(3)
        claim_results: list[tuple[str, str, str]] = []
        res_lock = threading.Lock()

        def _claim_worker(agent_actor: Actor) -> None:
            barrier.wait(timeout=5.0)
            try:
                out = RoleInbox.resolve_item(
                    rt,
                    "WI-RACE-01",
                    decision="claim",
                    note=f"claimed by {agent_actor.actor_id}",
                    actor=agent_actor,
                )
                with res_lock:
                    claim_results.append((agent_actor.actor_id, "OK", str(out.get("status"))))
            except (InvariantError, ConcurrencyConflictError) as err:
                with res_lock:
                    claim_results.append(
                        (agent_actor.actor_id, "ERR", str(getattr(err, "code", "CONCURRENCY_CONFLICT")))
                    )

        threads = [threading.Thread(target=_claim_worker, args=(a,)) for a in (op_1, op_2, op_3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        assert len(claim_results) == 3
        winners = [aid for aid, tag, _ in claim_results if tag == "OK"]
        losers = [(aid, code) for aid, tag, code in claim_results if tag == "ERR"]
        assert len(winners) == 1
        assert len(losers) == 2
        assert all(code in {"WORK_ITEM_ALREADY_CLAIMED", "CONCURRENCY_CONFLICT"} for _, code in losers)

        winner_actor = {a.actor_id: a for a in (op_1, op_2, op_3)}[winners[0]]
        loser_actor = next(a for a in (op_1, op_2, op_3) if a.actor_id != winners[0])

        # Post-commit re-claim or hijack by non-owner deterministically raises WORK_ITEM_ALREADY_CLAIMED
        with pytest.raises(InvariantError) as reclaim_exc:
            RoleInbox.resolve_item(
                rt,
                "WI-RACE-01",
                decision="claim",
                note="late claim attempt",
                actor=loser_actor,
            )
        assert reclaim_exc.value.code == "WORK_ITEM_ALREADY_CLAIMED"

        # Non-owner cannot hijack completion or rejection
        with pytest.raises(InvariantError) as hijack_exc:
            RoleInbox.resolve_item(
                rt,
                "WI-RACE-01",
                decision="reject",
                note="hijack attempt",
                actor=loser_actor,
            )
        assert hijack_exc.value.code == "WORK_ITEM_ALREADY_CLAIMED"

        # Owner settles within autonomy ceiling (400 <= 1000) -> Vault becomes 9600
        auto_ctrl = AutonomyRampController(
            AutonomyPolicy(
                default_mode="AUTO_UNDER_CEILING",
                default_escalation_action="open_work_item",
                default_escalation_assignee_role="treasurer",
                rules=(
                    ActionAutonomyRule(
                        action="disburse_vault",
                        mode="AUTO_UNDER_CEILING",
                        ceiling_field="amount",
                        max_value=1000.0,
                        escalation_action="open_work_item",
                        escalation_assignee_role="treasurer",
                    ),
                ),
            ),
        )
        done_small = RoleInbox.resolve_item(
            rt,
            "WI-RACE-01",
            decision="accept",
            note="executed within operator ceiling",
            actor=winner_actor,
            autonomy_controller=auto_ctrl,
        )
        assert done_small["status"] == "COMPLETED"
        assert rt.get_object(Vault, "V-01", op_1).balance == 9600
        assert rt.get_object(WorkItem, "WI-RACE-01", op_1).status == "COMPLETED"

        # 3. Over-ceiling EXECUTION WorkItem -> ESCALATED + child APPROVAL WorkItem -> SoD + Cascade closure
        rt.submit_action(
            "WI-OPEN-BIG",
            "open_work_item",
            {
                "item_id": "WI-BIG-01",
                "card_kind": "EXECUTION",
                "assignee_role": "operator",
                "target_object_type": "Vault",
                "target_object_id": "V-01",
                "requested_action": "disburse_vault",
                "requested_params_json": json.dumps({"vault_id": "V-01", "amount": 5000}),
            },
            ext_client,
        )
        esc_out = RoleInbox.resolve_item(
            rt,
            "WI-BIG-01",
            decision="accept",
            note="process large disbursement",
            actor=op_1,
            autonomy_controller=auto_ctrl,
        )
        assert esc_out["outcome"] == "ESCALATED_COMMITTED"
        assert esc_out["status"] == "ESCALATED"
        assert rt.get_object(WorkItem, "WI-BIG-01", op_1).status == "ESCALATED"
        assert rt.get_object(Vault, "V-01", op_1).balance == 9600

        appr_items = [
            it
            for it in rt.query_objects(WorkItem, treasurer_indep)
            if it.parent_order_id == "WI-BIG-01" and it.card_kind == "APPROVAL"
        ]
        assert len(appr_items) == 1
        appr_id = appr_items[0].item_id
        assert appr_items[0].requester_actor_id == op_1.actor_id

        # Same actor_id (even holding treasurer role) is blocked by SoD on claim, approve, and reject
        for bad_dec in ("claim", "approve", "reject"):
            with pytest.raises(InvariantError) as sod_exc:
                RoleInbox.resolve_item(
                    rt,
                    appr_id,
                    decision=bad_dec,
                    note="self-signoff attempt",
                    actor=treasurer_same,
                )
            assert sod_exc.value.code == "SOD_SELF_APPROVAL_FORBIDDEN"

        # Independent treasurer approves -> atomically executes disburse_vault at t1 & cascades parent to COMPLETED
        appr_done = RoleInbox.resolve_item(
            rt,
            appr_id,
            decision="approve",
            note="independent treasurer approved 5000 disbursement",
            actor=treasurer_indep,
        )
        assert appr_done["status"] == "COMPLETED"
        assert rt.get_object(Vault, "V-01", treasurer_indep).balance == 4600
        assert rt.get_object(WorkItem, appr_id, treasurer_indep).status == "COMPLETED"
        parent_final = rt.get_object(WorkItem, "WI-BIG-01", treasurer_indep)
        assert parent_final.status == "COMPLETED"
        assert appr_id in parent_final.resolution_note

        # 4. SLA breach + reclaim + cancel authorization guard
        rt.submit_action(
            "WI-OPEN-SLA",
            "open_work_item",
            {
                "item_id": "WI-SLA-01",
                "card_kind": "MESSAGE",
                "assignee_role": "operator",
                "external_ref": "Please confirm vault cut-off window",
            },
            ext_client,
        )
        rt.submit_action(
            "WI-MARK-SLA",
            "mark_work_item_sla_breached",
            {"item_id": "WI-SLA-01", "resolution_note": "SLA window exceeded"},
            op_1,
        )
        assert rt.get_object(WorkItem, "WI-SLA-01", op_1).status == "SLA_BREACHED"
        rt.submit_action(
            "WI-RECLAIM-SLA",
            "claim_work_item",
            {"item_id": "WI-SLA-01", "external_ref": "reclaimed"},
            op_2,
        )
        assert rt.get_object(WorkItem, "WI-SLA-01", op_2).status == "CLAIMED"

        with pytest.raises(InvariantError) as cancel_exc:
            rt.submit_action(
                "WI-BAD-CANCEL",
                "cancel_work_item",
                {"item_id": "WI-SLA-01"},
                op_2,
            )
        assert cancel_exc.value.code == "WORK_ITEM_CANCEL_FORBIDDEN"

        admin_actor = Actor(actor_id="act:admin-1", role="admin", clearance_tags={"*"})
        rt.submit_action(
            "WI-ADMIN-CANCEL",
            "cancel_work_item",
            {"item_id": "WI-SLA-01", "resolution_note": "superseded"},
            admin_actor,
        )
        assert rt.get_object(WorkItem, "WI-SLA-01", admin_actor).status == "CANCELLED"
    finally:
        rt.close()


def test_canonical_work_item_coupled_source_requires_settled_run() -> None:
    """Coupled-source ``APPROVAL`` ``WorkItem`` blocks raw completion without ``settled_run_id`` and settles via ``RoleInbox``."""
    spec, Vault = _build_minimal_vault_spec(coupled_source=True)
    ext_vault = {"V-SRC": {"vault_id": "V-SRC", "balance": 8000}}
    actuate_count = 0

    def _actuate(_payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal actuate_count
        actuate_count += 1
        ext_vault["V-SRC"]["balance"] -= 2500
        return {"ok": True}

    def _observe() -> dict[str, Any]:
        return {"Vault": list(ext_vault.values())}

    op_1 = Actor(actor_id="act:op-1", role="operator", clearance_tags={"*"})
    treasurer = Actor(actor_id="act:treasurer-1", role="treasurer", clearance_tags={"*"})

    rt = OntologyRuntime(
        spec,
        db_path=":memory:",
        world_mode="coupled",
        source_bridge=SourceBridge(actuate=_actuate, observe=_observe),
    )
    try:
        rt.load_snapshot({"Vault": [{"vault_id": "V-SRC", "balance": 8000}]})
        rt.submit_action(
            "SRC-WI-OPEN",
            "open_work_item",
            {
                "item_id": "WI-SRC-01",
                "card_kind": "APPROVAL",
                "assignee_role": "treasurer",
                "target_object_type": "Vault",
                "target_object_id": "V-SRC",
                "requested_action": "disburse_vault",
                "requested_params_json": json.dumps({"vault_id": "V-SRC", "amount": 2500}),
            },
            op_1,
        )
        with pytest.raises(InvariantError) as raw_exc:
            rt.submit_action(
                "SRC-WI-RAW-BYPASS",
                "complete_work_item",
                {"item_id": "WI-SRC-01"},
                treasurer,
            )
        assert raw_exc.value.code == "SOURCE_APPROVAL_REQUIRES_SETTLED_RUN"
        assert actuate_count == 0

        settled = RoleInbox.resolve_item(
            rt,
            "WI-SRC-01",
            decision="approve",
            note="source disbursement approved",
            actor=treasurer,
        )
        assert settled["status"] == "COMPLETED"
        assert actuate_count == 1
        assert rt.get_object(Vault, "V-SRC", treasurer).balance == 5500
        wi_done = rt.get_object(WorkItem, "WI-SRC-01", treasurer)
        assert wi_done.status == "COMPLETED"
        assert wi_done.settled_run_id != ""
    finally:
        rt.close()
