"""jshERP Code-First monotonic customer overlay (replaces legacy overlay.json)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from open_ontology.overlay import OverlayBuilder
from open_ontology.spec import InvariantError, OntologySpec

OVERLAY_ID = "jsherp_customer_overlay"


class TagJshPoSettlementAccountParams(BaseModel):
    po_id: str
    account_tag: str


class TagJshOrderDepotParams(BaseModel):
    order_id: str
    depot_tag: str


class AnnotateJshEmployeeRosterParams(BaseModel):
    employee_id: str
    roster_note: str


class RevokeAuthorityMandateParams(BaseModel):
    mandate_id: str


def _guard_delivery_before_invoice(ctx: Any, params: Any) -> None:
    inv = ctx.require(ctx.spec.get_object_type("O2cInvoice"), params.invoice_id)
    order = ctx.require(ctx.spec.get_object_type("O2cOrder"), inv.order)
    if order.status not in ("delivered", "invoiced"):
        raise InvariantError(
            f"O2cOrder:{order.order_id} status={order.status!r} must be delivered before invoicing",
            code="DELIVERY_REQUIRED_BEFORE_INVOICE",
        )


def _guard_receipt_before_bill(ctx: Any, params: Any) -> None:
    bill = ctx.require(ctx.spec.get_object_type("P2pVendorBill"), params.bill_id)
    po = ctx.require(ctx.spec.get_object_type("P2pPurchaseOrder"), bill.purchase_order)
    if po.status != "disputed" and po.status != "received":
        raise InvariantError(
            f"P2pPurchaseOrder:{po.po_id} status={po.status!r} must be received before posting bill",
            code="RECEIPT_REQUIRED_BEFORE_BILL",
        )


def apply_jsherp_overlay(base_spec: OntologySpec) -> OntologySpec:
    """Apply the strictly monotonic jshERP customer overlay onto ``base_spec``."""
    ov = OverlayBuilder(base_spec, overlay_id=OVERLAY_ID, require_x_prefix=False)
    ov.extend_object(
        "P2pPurchaseOrder",
        fields={"jsh_settlement_account_tag": (str, "DEFAULT_ACCT")},
        owned_fields=("jsh_settlement_account_tag",),
    )
    ov.extend_object("O2cOrder", fields={"jsh_depot_tag": (str, "MAIN_DEPOT")}, owned_fields=("jsh_depot_tag",))
    ov.extend_object("Employee", fields={"jsh_roster_note": (str, "")}, owned_fields=("jsh_roster_note",))

    ov.add_precondition("post_o2c_invoice", _guard_delivery_before_invoice)
    ov.add_precondition("post_p2p_bill", _guard_receipt_before_bill)

    @ov.add_edit_function(
        "tag_jsh_po_settlement_account",
        params=TagJshPoSettlementAccountParams,
        description="设置本体自持扩展字段 P2pPurchaseOrder.jsh_settlement_account_tag，不回写 jshERP。",
        touched_object_types=("P2pPurchaseOrder",),
    )
    def _tag_po_acct(ctx: Any, params: TagJshPoSettlementAccountParams) -> None:
        po = ctx.require(ctx.spec.get_object_type("P2pPurchaseOrder"), params.po_id)
        ctx.modify(po, jsh_settlement_account_tag=params.account_tag)

    @ov.add_edit_function(
        "tag_jsh_order_depot",
        params=TagJshOrderDepotParams,
        description="设置本体自持扩展字段 O2cOrder.jsh_depot_tag，不回写 jshERP。",
        touched_object_types=("O2cOrder",),
    )
    def _tag_depot(ctx: Any, params: TagJshOrderDepotParams) -> None:
        order = ctx.require(ctx.spec.get_object_type("O2cOrder"), params.order_id)
        ctx.modify(order, jsh_depot_tag=params.depot_tag)

    @ov.add_edit_function(
        "annotate_jsh_employee_roster",
        params=AnnotateJshEmployeeRosterParams,
        description="设置本体自持扩展字段 Employee.jsh_roster_note，不回写 jshERP。",
        touched_object_types=("Employee",),
    )
    def _annotate_roster(ctx: Any, params: AnnotateJshEmployeeRosterParams) -> None:
        emp = ctx.require(ctx.spec.get_object_type("Employee"), params.employee_id)
        ctx.modify(emp, jsh_roster_note=params.roster_note)

    @ov.add_edit_function(
        "revoke_authority_mandate",
        params=RevokeAuthorityMandateParams,
        description="在本体侧将 active 状态的动态授权委派凭证吊销为 revoked，以便员工合规离职。",
        touched_object_types=("AuthorityMandate",),
    )
    def _revoke_mandate(ctx: Any, params: RevokeAuthorityMandateParams) -> None:
        mandate = ctx.require(ctx.spec.get_object_type("AuthorityMandate"), params.mandate_id)
        if mandate.status != "active":
            raise InvariantError(
                f"AuthorityMandate:{mandate.mandate_id} status={mandate.status!r} must be active to revoke",
                code="MANDATE_NOT_ACTIVE",
            )
        ctx.modify(mandate, status="revoked")

    ov.add_action(
        "tag_jsh_po_settlement_account",
        edit_function="tag_jsh_po_settlement_account",
        allowed_roles=("buyer", "procurement_manager", "steward", "ai_agent", "admin"),
        affects_source=False,
    )
    ov.add_action(
        "tag_jsh_order_depot",
        edit_function="tag_jsh_order_depot",
        allowed_roles=("sales_rep", "sales_manager", "steward", "ai_agent", "admin"),
        affects_source=False,
    )
    ov.add_action(
        "annotate_jsh_employee_roster",
        edit_function="annotate_jsh_employee_roster",
        allowed_roles=("hr_admin", "hr_director", "steward", "ai_agent", "admin"),
        affects_source=False,
    )
    ov.add_action(
        "revoke_authority_mandate",
        edit_function="revoke_authority_mandate",
        allowed_roles=("hr_admin", "hr_director", "steward", "admin"),
        affects_source=False,
    )
    ov.update_display(
        {
            "actions": {
                "tag_jsh_po_settlement_account": "标注华夏 ERP 采购结算账户标签",
                "tag_jsh_order_depot": "标注华夏 ERP 销售出库仓标签",
                "annotate_jsh_employee_roster": "标注华夏 ERP 员工花名册备注",
                "revoke_authority_mandate": "吊销动态授权委派凭证",
            }
        }
    )
    return ov.build()


apply_customer_overlay = apply_jsherp_overlay
