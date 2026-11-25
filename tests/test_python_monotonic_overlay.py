"""Tests for Code-First Monotonic Customer OverlayBuilder (PR 3).

Covers all monotonic guards (role/type/field/relation/FSM/invariant/RBAC/precondition/action)
plus the ``std_v1 -> std_v2`` standard library upgrade zero-collision regression.
"""

from __future__ import annotations

from typing import Any, ClassVar

import pytest
from pydantic import BaseModel, Field

from open_ontology import Actor, InvariantError, OntologyRuntime, OntologySpec
from open_ontology.overlay import OverlayBuilder
from open_ontology.spec import ObjectProperty, ObjectType, PermissionDeniedError


def _make_std_spec(*, v2: bool = False) -> OntologySpec:
    spec = OntologySpec()
    spec.role("sales_rep", "Sales Rep")
    spec.role("sales_manager", "Sales Manager")
    spec.role("admin", "Administrator")

    @spec.object_type
    class Account(ObjectType):
        __primary_key__: ClassVar[str] = "account_id"
        __title__: ClassVar[str] = "name"
        __owned__: ClassVar[dict[str, Any]] = {"internal_tag": "std"}
        account_id: str
        name: str
        internal_tag: str = "std"

    @spec.object_type
    class AuditLog(ObjectType):
        __primary_key__: ClassVar[str] = "log_id"
        __append_only__: ClassVar[bool] = True
        __owned__: ClassVar[bool] = True
        log_id: str
        note: str

    if not v2:
        @spec.object_type
        class Order(ObjectType):
            __primary_key__: ClassVar[str] = "order_id"
            __title__: ClassVar[str] = "order_id"
            __status_field__: ClassVar[str] = "status"
            __initial_statuses__: ClassVar[tuple[str, ...]] = ("draft", "review")
            __transitions__: ClassVar[dict[str, tuple[str, ...]]] = {
                "draft": ("review", "confirmed", "cancelled"),
                "review": ("confirmed", "cancelled"),
                "confirmed": ("shipped", "cancelled"),
                "shipped": (),
                "cancelled": (),
            }
            __non_negative_fields__: ClassVar[tuple[str, ...]] = ("amount",)

            order_id: str
            account: ObjectProperty[Account]
            reviewers: ObjectProperty[tuple[Account, ...]] = ()
            amount: float = Field(default=0.0, ge=0.0)
            status: str = "draft"
    else:
        @spec.object_type
        class Order(ObjectType):
            __primary_key__: ClassVar[str] = "order_id"
            __title__: ClassVar[str] = "order_id"
            __status_field__: ClassVar[str] = "status"
            __initial_statuses__: ClassVar[tuple[str, ...]] = ("draft", "review")
            __transitions__: ClassVar[dict[str, tuple[str, ...]]] = {
                "draft": ("review", "confirmed", "cancelled"),
                "review": ("confirmed", "cancelled"),
                "confirmed": ("shipped", "cancelled"),
                "shipped": (),
                "cancelled": (),
            }
            __non_negative_fields__: ClassVar[tuple[str, ...]] = ("amount",)

            order_id: str
            account: ObjectProperty[Account]
            reviewers: ObjectProperty[tuple[Account, ...]] = ()
            amount: float = Field(default=0.0, ge=0.0)
            status: str = "draft"
            # v2 standard library additions (non-x_ namespace)
            currency: str = "USD"
            sales_region: str = "APAC"
            priority_tier: str = "STANDARD"

    @spec.invariant("order_amount_positive_when_confirmed", code="ZERO_CONFIRMED_ORDER")
    def _inv_confirmed_positive(view: Any) -> bool:
        for order in view.query(view.spec.get_object_type("Order")):
            if order.status == "confirmed" and float(order.amount) <= 0.0:
                raise InvariantError("confirmed order must have amount > 0", code="ZERO_CONFIRMED_ORDER")
        return True

    @spec.transition_invariant("order_status_no_rollback", code="NO_STATUS_ROLLBACK")
    def _tinv_no_rollback(diff: Any, _view: Any) -> bool:
        for ch in diff.object_changes:
            if ch.object_type == "Order" and ch.before and ch.after:
                if ch.before.get("status") == "shipped" and ch.after.get("status") != "shipped":
                    raise InvariantError("cannot mutate shipped order status", code="NO_STATUS_ROLLBACK")
        return True

    class ConfirmOrderParams(BaseModel):
        order_id: str

    @spec.edit_function("confirm_order", params=ConfirmOrderParams, touched_object_types=("Order",))
    def _confirm_order(ctx: Any, params: ConfirmOrderParams) -> None:
        order = ctx.require(ctx.spec.get_object_type("Order"), params.order_id)
        if order.status not in ("draft", "review"):
            raise InvariantError("order must be draft/review", code="ORDER_NOT_DRAFT")
        ctx.modify(order, status="confirmed")

    spec.declare_action(
        "confirm_order",
        edit_function="confirm_order",
        allowed_roles=("sales_rep", "sales_manager", "admin"),
        affects_source=True,
    )

    class CountOrdersParams(BaseModel):
        pass

    @spec.function("count_orders", params=CountOrdersParams)
    def _count_orders(ctx: Any, _params: CountOrdersParams) -> int:
        return len(ctx.query(ctx.spec.get_object_type("Order")))

    return spec


def test_base_spec_immutability_and_role_collision() -> None:
    base = _make_std_spec()
    base_order_fields = set(base.get_object_type("Order").model_fields)
    base_roles = set(base.roles)
    base_actions = set(base.actions)

    ov = OverlayBuilder(base, overlay_id="acme")
    ov.add_role("export_officer", "Export Compliance Officer")
    with pytest.raises(InvariantError) as exc_dup:
        ov.add_role("admin")
    assert exc_dup.value.code == "OVERLAY_ROLE_COLLISION"
    with pytest.raises(InvariantError) as exc_empty:
        ov.add_role("   ")
    assert exc_empty.value.code == "OVERLAY_ROLE_COLLISION"

    ov.extend_object("Order", fields={"x_channel": (str, "direct")}, owned_fields=("x_channel",))
    derived = ov.build()

    assert "x_channel" in derived.get_object_type("Order").model_fields
    assert "x_channel" not in base.get_object_type("Order").model_fields
    assert set(base.get_object_type("Order").model_fields) == base_order_fields
    assert set(base.roles) == base_roles
    assert set(base.actions) == base_actions


def test_add_object_type_lsp_and_disjoint_guards() -> None:
    base = _make_std_spec()
    ov = OverlayBuilder(base, overlay_id="lsp_test")
    OrderBase = ov.get_object_type("Order")
    AccountBase = ov.get_object_type("Account")
    AuditBase = ov.get_object_type("AuditLog")

    # Duplicate type name rejected
    class Order(OrderBase):
        pass

    with pytest.raises(InvariantError) as exc_dup:
        ov.add_object_type(Order)
    assert exc_dup.value.code == "OVERLAY_TYPE_COLLISION"

    # Changing primary key rejected
    class BadPkOrder(OrderBase):
        __primary_key__: ClassVar[str] = "status"

    with pytest.raises(InvariantError) as exc_pk:
        ov.add_object_type(BadPkOrder)
    assert exc_pk.value.code == "OVERLAY_LSP_VIOLATION"

    # Relaxing required field rejected
    class BadOptOrder(OrderBase):
        account: str = ""  # type: ignore[assignment]

    with pytest.raises(InvariantError) as exc_req:
        ov.add_object_type(BadOptOrder)
    assert exc_req.value.code == "OVERLAY_LSP_VIOLATION"

    # Relaxing non_negative_fields rejected
    class BadNonNegOrder(OrderBase):
        __non_negative_fields__: ClassVar[tuple[str, ...]] = ()

    with pytest.raises(InvariantError) as exc_nn:
        ov.add_object_type(BadNonNegOrder)
    assert exc_nn.value.code == "OVERLAY_LSP_VIOLATION"

    # Relaxing __append_only__ rejected
    class BadAuditAppend(AuditBase):
        __append_only__: ClassVar[bool] = False

    with pytest.raises(InvariantError) as exc_ao:
        ov.add_object_type(BadAuditAppend)
    assert exc_ao.value.code == "OVERLAY_LSP_VIOLATION"

    # Relaxing full __owned__ rejected
    class BadAuditOwned(AuditBase):
        __owned__: ClassVar[bool] = False

    with pytest.raises(InvariantError) as exc_own:
        ov.add_object_type(BadAuditOwned)
    assert exc_own.value.code == "OVERLAY_LSP_VIOLATION"

    # Relaxing partial owned_field_defaults rejected
    class BadAccountOwned(AccountBase):
        __owned__: ClassVar[dict[str, Any]] = {"x_extra": ""}
        x_extra: str = ""

    with pytest.raises(InvariantError) as exc_pown:
        ov.add_object_type(BadAccountOwned)
    assert exc_pown.value.code == "OVERLAY_LSP_VIOLATION"

    # Subtype FSM widening rejected
    class BadFsmOrder(OrderBase):
        __transitions__: ClassVar[dict[str, tuple[str, ...]]] = {
            "draft": ("confirmed", "shipped"),
            "confirmed": ("shipped",),
            "shipped": (),
        }

    with pytest.raises(InvariantError) as exc_fsm:
        ov.add_object_type(BadFsmOrder)
    assert exc_fsm.value.code == "OVERLAY_FSM_WIDENING"

    # Valid sibling subtypes + disjointness
    class ExportOrder(OrderBase):
        __initial_statuses__: ClassVar[tuple[str, ...]] = ("draft",)
        __transitions__: ClassVar[dict[str, tuple[str, ...]]] = {
            "draft": ("confirmed", "cancelled"),
            "confirmed": ("shipped",),
            "shipped": (),
            "cancelled": (),
        }
        x_incoterms: str = "FOB"

    class SampleOrder(OrderBase):
        x_sample_qty: int = Field(default=1, ge=0)

    ov.add_object_type(ExportOrder)
    ov.add_object_type(SampleOrder)
    assert ExportOrder.__extends_type__ == "Order"

    ov.add_disjoint_types("ExportOrder", "SampleOrder")
    with pytest.raises(InvariantError) as exc_disj_self:
        ov.add_disjoint_types("ExportOrder", "ExportOrder")
    assert exc_disj_self.value.code == "OVERLAY_DISJOINT_VIOLATION"
    with pytest.raises(InvariantError) as exc_disj_inh:
        ov.add_disjoint_types("Order", "ExportOrder")
    assert exc_disj_inh.value.code == "OVERLAY_DISJOINT_VIOLATION"


def test_extend_object_prefix_and_collision_guards() -> None:
    base = _make_std_spec()
    ov = OverlayBuilder(base, overlay_id="ext_test", require_x_prefix=True)

    # Non-x_ field rejected by default
    with pytest.raises(InvariantError) as exc_prefix:
        ov.extend_object("Order", fields={"custom_tag": (str, "")})
    assert exc_prefix.value.code == "OVERLAY_FIELD_PREFIX_REQUIRED"

    # Base field collision rejected even with require_x_prefix=False
    with pytest.raises(InvariantError) as exc_col:
        ov.extend_object("Order", fields={"amount": (float, 0.0)}, require_x_prefix=False)
    assert exc_col.value.code == "OVERLAY_FIELD_COLLISION"

    # Valid x_ field with ObjectProperty + owned_fields
    ov.extend_object(
        "Order",
        fields={
            "x_vip_tier": (str, "SILVER"),
            "x_sponsor": (ObjectProperty["Account"] | None, None),
        },
        owned_fields=("x_vip_tier", "x_sponsor"),
    )
    derived = ov.build()
    OrderCls = derived.get_object_type("Order")
    assert "x_vip_tier" in OrderCls.owned_field_defaults()
    assert "Order.x_sponsor" in derived.object_properties
    assert derived.object_properties["Order.x_sponsor"].range == "Account"
    assert derived.object_properties["Order.x_sponsor"].owned is True


def test_narrow_relation_cardinality_and_runtime_bounds() -> None:
    base = _make_std_spec()
    ov = OverlayBuilder(base, overlay_id="rel_test")

    # Widening many-to-one -> many-to-many rejected
    with pytest.raises(InvariantError) as exc_widen:
        ov.narrow_relation("Order", "account", cardinality="many-to-many")
    assert exc_widen.value.code == "OVERLAY_RELATION_WIDENING"

    # Tightening many-to-many -> many-to-one -> one-to-one succeeds
    ov.narrow_relation("Order", "reviewers", cardinality="one-to-many")
    ov.narrow_relation("Order", "account", cardinality="one-to-one")
    assert ov.build().get_object_property("Order.account").cardinality == "one-to-one"

    # Tightening bounds works; subsequent widening rejected
    ov.narrow_relation("Order", "reviewers", min_cardinality=1, max_cardinality=2)
    with pytest.raises(InvariantError) as exc_b1:
        ov.narrow_relation("Order", "reviewers", min_cardinality=0)
    assert exc_b1.value.code == "OVERLAY_RELATION_WIDENING"
    with pytest.raises(InvariantError) as exc_b2:
        ov.narrow_relation("Order", "reviewers", max_cardinality=3)
    assert exc_b2.value.code == "OVERLAY_RELATION_WIDENING"
    with pytest.raises(InvariantError) as exc_b3:
        ov.narrow_relation("Order", "reviewers", min_cardinality=3, max_cardinality=2)
    assert exc_b3.value.code == "OVERLAY_RELATION_WIDENING"

    # Runtime enforcement of cardinality invariant
    derived = ov.build()
    rt = OntologyRuntime(derived, db_path=":memory:")
    admin = Actor(actor_id="u1", role="admin")
    try:
        AccCls = derived.get_object_type("Account")
        OrdCls = derived.get_object_type("Order")
        rt.put_object(AccCls(account_id="A1", name="Alpha"), actor=admin)
        rt.put_object(OrdCls(order_id="O1", account="A1", reviewers=(), amount=100.0), actor=admin)
        sim_bad = rt.simulate_action("confirm_order", {"order_id": "O1"}, admin)
        assert sim_bad.valid is False
        assert sim_bad.error_code == "RELATION_CARDINALITY_VIOLATION"

        rt.put_object(OrdCls(order_id="O1", account="A1", reviewers=("A1",), amount=100.0), actor=admin)
        sim_ok = rt.simulate_action("confirm_order", {"order_id": "O1"}, admin)
        assert sim_ok.valid is True
    finally:
        rt.close()


def test_narrow_fsm_subset_and_bfs_liveness_guards() -> None:
    base = _make_std_spec()

    # Widening initial_statuses rejected
    ov_bad_init = OverlayBuilder(base, overlay_id="fsm_bad1")
    with pytest.raises(InvariantError) as exc_init:
        ov_bad_init.narrow_fsm("Order", initial_statuses=("draft", "confirmed"))
    assert exc_init.value.code == "OVERLAY_FSM_WIDENING"

    # Adding new transition edge rejected
    ov_bad_edge = OverlayBuilder(base, overlay_id="fsm_bad2")
    with pytest.raises(InvariantError) as exc_edge:
        ov_bad_edge.narrow_fsm(
            "Order",
            transitions={
                "draft": ("shipped",),
                "shipped": (),
            },
        )
    assert exc_edge.value.code == "OVERLAY_FSM_WIDENING"

    # Trap state (cycle unable to reach any terminal) rejected by BFS liveness
    ov_trap = OverlayBuilder(base, overlay_id="fsm_trap")
    with pytest.raises(InvariantError) as exc_trap:
        ov_trap.narrow_fsm(
            "Order",
            initial_statuses=("draft",),
            transitions={
                "draft": ("review",),
                "review": ("review",),  # self-loop not even in base -> test valid base edge cycle below
                "confirmed": ("shipped",),
                "shipped": (),
                "cancelled": (),
            },
        )
    assert exc_trap.value.code in ("OVERLAY_FSM_WIDENING", "OVERLAY_FSM_DEAD_END")

    # Trap where base allows a cycle (pending <-> hold -> closed) and overlay prunes edge to closed
    cyclic_spec = OntologySpec()

    @cyclic_spec.object_type
    class Ticket(ObjectType):
        __primary_key__: ClassVar[str] = "ticket_id"
        __initial_statuses__: ClassVar[tuple[str, ...]] = ("open",)
        __transitions__: ClassVar[dict[str, tuple[str, ...]]] = {
            "open": ("hold", "closed"),
            "hold": ("open", "closed"),
            "closed": (),
        }
        ticket_id: str
        status: str = "open"

    ov_dead = OverlayBuilder(cyclic_spec, overlay_id="dead_cycle")
    with pytest.raises(InvariantError) as exc_dead:
        ov_dead.narrow_fsm(
            "Ticket",
            initial_statuses=("open",),
            transitions={
                "open": ("hold",),
                "hold": ("open",),
                "closed": (),
            },
        )
    assert exc_dead.value.code == "OVERLAY_FSM_DEAD_END"

    # Pruning away all terminal keys from a terminating FSM also rejected
    ov_noterm = OverlayBuilder(cyclic_spec, overlay_id="no_term")
    with pytest.raises(InvariantError) as exc_noterm:
        ov_noterm.narrow_fsm(
            "Ticket",
            initial_statuses=("open",),
            transitions={"open": ("hold",), "hold": ("open",)},
        )
    assert exc_noterm.value.code == "OVERLAY_FSM_DEAD_END"

    # Valid narrowing succeeds
    ov_ok = OverlayBuilder(base, overlay_id="fsm_ok")
    narrowed = ov_ok.narrow_fsm(
        "Order",
        initial_statuses=("draft",),
        transitions={
            "draft": ("confirmed", "cancelled"),
            "confirmed": ("shipped",),
            "shipped": (),
            "cancelled": (),
        },
    )
    assert narrowed.__initial_statuses__ == ("draft",)
    assert narrowed.__transitions__["confirmed"] == ("shipped",)


def test_invariants_roles_preconditions_and_actions_monotonicity() -> None:
    base = _make_std_spec()
    ov = OverlayBuilder(base, overlay_id="gov_test")

    # Cannot overwrite base invariant or transition_invariant
    with pytest.raises(InvariantError) as exc_inv:
        ov.invariant("order_amount_positive_when_confirmed", code="DUP")
    assert exc_inv.value.code == "OVERLAY_INVARIANT_COLLISION"

    with pytest.raises(InvariantError) as exc_tinv:
        ov.transition_invariant("order_status_no_rollback", code="DUP")
    assert exc_tinv.value.code == "OVERLAY_INVARIANT_COLLISION"

    # Role restriction: widening or empty or unknown rejected; narrowing succeeds
    with pytest.raises(InvariantError) as exc_empty:
        ov.restrict_roles("confirm_order", [])
    assert exc_empty.value.code == "OVERLAY_ROLE_WIDENING"

    with pytest.raises(InvariantError) as exc_unk:
        ov.restrict_roles("confirm_order", ["super_hacker"])
    assert exc_unk.value.code == "UNKNOWN_ROLE"

    ov.add_role("auditor")
    with pytest.raises(InvariantError) as exc_widen:
        ov.restrict_roles("confirm_order", ["sales_manager", "auditor"])
    assert exc_widen.value.code == "OVERLAY_ROLE_WIDENING"

    ov.restrict_roles("confirm_order", ["sales_manager", "admin"])

    # Cannot collide existing function / edit_function / action
    class EmptyParams(BaseModel):
        pass

    with pytest.raises(InvariantError) as exc_fn:
        ov.add_function("count_orders", params=EmptyParams)
    assert exc_fn.value.code == "OVERLAY_FUNCTION_COLLISION"

    with pytest.raises(InvariantError) as exc_ef:
        ov.add_edit_function("confirm_order", params=EmptyParams)
    assert exc_ef.value.code == "OVERLAY_ACTION_COLLISION"

    with pytest.raises(InvariantError) as exc_act:
        ov.add_action("confirm_order", edit_function="confirm_order", allowed_roles=("admin",))
    assert exc_act.value.code == "OVERLAY_ACTION_COLLISION"

    # Chained precondition guards without mutating base action
    def _min_amount_guard(ctx: Any, params: Any) -> None:
        order = ctx.require(ctx.spec.get_object_type("Order"), params.order_id)
        if float(order.amount) < 1000.0:
            raise InvariantError("minimum order amount is 1000", code="MIN_AMOUNT_REQUIRED")

    ov.add_precondition("confirm_order", _min_amount_guard)

    # New overlay action is still constrained by base invariants!
    class ForceConfirmParams(BaseModel):
        order_id: str

    @ov.add_edit_function("force_confirm_zero", params=ForceConfirmParams, touched_object_types=("Order",))
    def _force_confirm(ctx: Any, params: ForceConfirmParams) -> None:
        order = ctx.require(ctx.spec.get_object_type("Order"), params.order_id)
        ctx.modify(order, status="confirmed")

    ov.add_action("force_confirm_zero", edit_function="force_confirm_zero", allowed_roles=("admin",), affects_source=True)
    derived = ov.build()

    rep = Actor(actor_id="u-rep", role="sales_rep")
    mgr = Actor(actor_id="u-mgr", role="sales_manager")
    admin = Actor(actor_id="u-adm", role="admin")

    # Derived runtime enforces restricted roles, precondition, AND base invariant on new action
    rt = OntologyRuntime(derived, db_path=":memory:")
    base_rt = OntologyRuntime(base, db_path=":memory:")
    try:
        for r, sp in ((rt, derived), (base_rt, base)):
            Acc = sp.get_object_type("Account")
            Ord = sp.get_object_type("Order")
            r.put_object(Acc(account_id="A1", name="Acme"), actor=admin)
            r.put_object(Ord(order_id="O-SMALL", account="A1", amount=500.0), actor=admin)
            r.put_object(Ord(order_id="O-BIG", account="A1", amount=2000.0), actor=admin)
            r.put_object(Ord(order_id="O-ZERO", account="A1", amount=0.0), actor=admin)

        # sales_rep blocked on derived, still allowed on base!
        with pytest.raises(PermissionDeniedError):
            rt.simulate_action("confirm_order", {"order_id": "O-BIG"}, rep)
        assert base_rt.simulate_action("confirm_order", {"order_id": "O-SMALL"}, rep).valid is True

        # Precondition blocks O-SMALL on derived, passes O-BIG
        sim_small = rt.simulate_action("confirm_order", {"order_id": "O-SMALL"}, mgr)
        assert sim_small.valid is False
        assert sim_small.error_code == "MIN_AMOUNT_REQUIRED"
        assert rt.simulate_action("confirm_order", {"order_id": "O-BIG"}, mgr).valid is True

        # New overlay action cannot violate base invariant ZERO_CONFIRMED_ORDER
        sim_zero = rt.simulate_action("force_confirm_zero", {"order_id": "O-ZERO"}, admin)
        assert sim_zero.valid is False
        assert sim_zero.error_code == "ZERO_CONFIRMED_ORDER"
    finally:
        rt.close()
        base_rt.close()


def test_std_v1_to_v2_upgrade_zero_collision_regression() -> None:
    """Reusable customer overlay with x_* fields upgrades cleanly from std_v1 -> std_v2."""

    class SetVipDiscountParams(BaseModel):
        order_id: str
        discount_pct: int

    def apply_customer_overlay(base_spec: OntologySpec) -> OntologySpec:
        ov = OverlayBuilder(base_spec, overlay_id="customer_vip", require_x_prefix=True)
        ov.extend_object(
            "Order",
            fields={"x_vip_tier": (str, "GOLD"), "x_discount_pct": (int, 0)},
            owned_fields=("x_vip_tier", "x_discount_pct"),
            non_negative_fields=("x_discount_pct",),
        )
        ov.narrow_fsm(
            "Order",
            initial_statuses=("draft",),
            transitions={
                "draft": ("confirmed", "cancelled"),
                "confirmed": ("shipped",),
                "shipped": (),
                "cancelled": (),
            },
        )

        @ov.invariant("vip_discount_cap", code="DISCOUNT_CAP")
        def _inv_cap(view: Any) -> bool:
            for order in view.query(view.spec.get_object_type("Order")):
                if int(order.x_discount_pct) > 15:
                    raise InvariantError("discount > 15%", code="DISCOUNT_CAP")
            return True

        @ov.add_edit_function("set_vip_discount", params=SetVipDiscountParams, touched_object_types=("Order",))
        def _set_disc(ctx: Any, params: SetVipDiscountParams) -> None:
            order = ctx.require(ctx.spec.get_object_type("Order"), params.order_id)
            ctx.modify(order, x_discount_pct=params.discount_pct)

        ov.add_action(
            "set_vip_discount",
            edit_function="set_vip_discount",
            allowed_roles=("sales_manager", "admin"),
            affects_source=False,
        )
        return ov.build()

    spec_v1 = apply_customer_overlay(_make_std_spec(v2=False))
    spec_v2 = apply_customer_overlay(_make_std_spec(v2=True))

    # v2 retains all standard v2 fields AND customer x_* fields without collision
    OrderV2 = spec_v2.get_object_type("Order")
    assert {"currency", "sales_region", "priority_tier", "x_vip_tier", "x_discount_pct"}.issubset(
        set(OrderV2.model_fields)
    )

    mgr = Actor(actor_id="u-mgr", role="sales_manager")
    for ver, sp in (("v1", spec_v1), ("v2", spec_v2)):
        rt = OntologyRuntime(sp, db_path=":memory:")
        try:
            Acc = sp.get_object_type("Account")
            Ord = sp.get_object_type("Order")
            rt.put_object(Acc(account_id="A1", name="GlobalMed"), actor=mgr)
            kwargs: dict[str, Any] = {"order_id": f"O-{ver}", "account": "A1", "amount": 5000.0}
            if ver == "v2":
                kwargs["currency"] = "EUR"
                kwargs["sales_region"] = "EMEA"
            rt.put_object(Ord(**kwargs), actor=mgr)

            assert rt.simulate_action("set_vip_discount", {"order_id": f"O-{ver}", "discount_pct": 10}, mgr).valid is True
            bad = rt.simulate_action("set_vip_discount", {"order_id": f"O-{ver}", "discount_pct": 20}, mgr)
            assert bad.valid is False
            assert bad.error_code == "DISCOUNT_CAP"
            assert rt.simulate_action("confirm_order", {"order_id": f"O-{ver}"}, mgr).valid is True
        finally:
            rt.close()
