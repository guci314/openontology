"""Odoo 19 Code-First monotonic customer overlay (replaces legacy overlay.json)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from open_ontology.overlay import OverlayBuilder
from open_ontology.spec import InvariantError, OntologySpec

OVERLAY_ID = "odoo19_customer_overlay"


class TagOdooSalesChannelParams(BaseModel):
    order_id: str
    sales_channel: str


class SetOdooPoBuyerNoteParams(BaseModel):
    po_id: str
    buyer_note: str


class TagOdooJournalCodeParams(BaseModel):
    entry_id: str
    journal_code: str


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


def apply_odoo19_overlay(base_spec: OntologySpec) -> OntologySpec:
    """Apply the strictly monotonic Odoo 19 customer overlay onto ``base_spec``."""
    ov = OverlayBuilder(base_spec, overlay_id=OVERLAY_ID, require_x_prefix=False)
    ov.extend_object("O2cOrder", fields={"odoo_sales_channel": (str, "direct")}, owned_fields=("odoo_sales_channel",))
    ov.extend_object("P2pPurchaseOrder", fields={"odoo_buyer_note": (str, "")}, owned_fields=("odoo_buyer_note",))
    ov.extend_object("JournalEntry", fields={"odoo_journal_code": (str, "MISC")}, owned_fields=("odoo_journal_code",))

    ov.add_precondition("post_o2c_invoice", _guard_delivery_before_invoice)
    ov.add_precondition("post_p2p_bill", _guard_receipt_before_bill)

    @ov.add_edit_function(
        "tag_odoo_order_sales_channel",
        params=TagOdooSalesChannelParams,
        description="设置本体自持扩展字段 O2cOrder.odoo_sales_channel，不回写 Odoo。",
        touched_object_types=("O2cOrder",),
    )
    def _tag_sales_channel(ctx: Any, params: TagOdooSalesChannelParams) -> None:
        order = ctx.require(ctx.spec.get_object_type("O2cOrder"), params.order_id)
        ctx.modify(order, odoo_sales_channel=params.sales_channel)

    @ov.add_edit_function(
        "set_odoo_po_buyer_note",
        params=SetOdooPoBuyerNoteParams,
        description="设置本体自持扩展字段 P2pPurchaseOrder.odoo_buyer_note，不回写 Odoo。",
        touched_object_types=("P2pPurchaseOrder",),
    )
    def _set_po_note(ctx: Any, params: SetOdooPoBuyerNoteParams) -> None:
        po = ctx.require(ctx.spec.get_object_type("P2pPurchaseOrder"), params.po_id)
        ctx.modify(po, odoo_buyer_note=params.buyer_note)

    @ov.add_edit_function(
        "tag_odoo_journal_code",
        params=TagOdooJournalCodeParams,
        description="设置本体自持扩展字段 JournalEntry.odoo_journal_code，不回写 Odoo。",
        touched_object_types=("JournalEntry",),
    )
    def _tag_journal(ctx: Any, params: TagOdooJournalCodeParams) -> None:
        entry = ctx.require(ctx.spec.get_object_type("JournalEntry"), params.entry_id)
        ctx.modify(entry, odoo_journal_code=params.journal_code)

    ov.add_action(
        "tag_odoo_order_sales_channel",
        edit_function="tag_odoo_order_sales_channel",
        allowed_roles=("sales_rep", "sales_manager", "steward", "ai_agent", "admin"),
        affects_source=False,
    )
    ov.add_action(
        "set_odoo_po_buyer_note",
        edit_function="set_odoo_po_buyer_note",
        allowed_roles=("buyer", "procurement_manager", "steward", "ai_agent", "admin"),
        affects_source=False,
    )
    ov.add_action(
        "tag_odoo_journal_code",
        edit_function="tag_odoo_journal_code",
        allowed_roles=("chief_accountant", "finance", "finance_director", "steward", "ai_agent", "admin"),
        affects_source=False,
    )
    ov.update_display(
        {
            "actions": {
                "tag_odoo_order_sales_channel": "标注 Odoo 销售渠道",
                "set_odoo_po_buyer_note": "标注 Odoo 采购备忘",
                "tag_odoo_journal_code": "标注 Odoo 账簿编码",
            }
        }
    )
    return ov.build()


apply_customer_overlay = apply_odoo19_overlay
