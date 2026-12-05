#!/usr/bin/env python3
"""Independent Pydantic schemas for the 4 fixed OpenOntology UI card types.

Provides:
- Shared compact interaction atoms (``Btn``, ``Chip``, ``SelectControl``, ``FieldControl``, ``FormBox``);
- 4 mutually isolated card view schemas under a discriminated union (``kind``):
  - ``BlueprintView`` (``m1-blueprint``)
  - ``LedgerView`` (``m0-ledger``) with a 6-way mutually exclusive ``panel`` union
  - ``CounterView`` (``external-counter``)
  - ``SimtestView`` (``simtest-report``)
  - plus ``EmptyOrUnknownView`` fallback
- Thin outer envelope ``ScreenObservation``, zero-blind-spot extra control fallback,
  and ``dump_compact`` recursive empty-value pruning (while preserving ``0`` indices).
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

_ELEM_ID_RE = re.compile(r"^e\d+$")
_ELEM_ID_KEYS = frozenset(
    {
        "id",
        "submit",
        "add",
        "add_btn",
        "goto",
        "edit",
        "save",
        "open",
        "back_parent",
        "chat",
        "toggle",
        "run",
        "send",
        "confirm",
        "revise",
        "expand_optional",
        "onboard_btn",
    }
)
_INPUT_IDX_KEYS = frozenset({"in", "search_in", "msg_in"})
_SELECT_IDX_KEYS = frozenset({"sel"})


class _CompactBase(BaseModel):
    model_config = ConfigDict(populate_by_name=True)


# ---------------------------------------------------------------------------
# Shared compact interaction atoms
# ---------------------------------------------------------------------------


class Btn(_CompactBase):
    id: str = ""
    label: str
    on: bool = False
    locked: str = ""


class Chip(_CompactBase):
    id: str = ""
    label: str
    on: bool = False


class SelectControl(_CompactBase):
    sel: int
    val: str = ""
    opts: list[str] = Field(default_factory=list)
    label: str = ""
    req: bool = False


class FieldControl(_CompactBase):
    label: str = ""
    req: bool = False
    val: str = ""
    in_: int | None = Field(default=None, alias="in")
    sel: int | None = None
    opts: list[str] = Field(default_factory=list)
    chips: list[Chip] = Field(default_factory=list)
    locked: bool = False
    synced: bool = False
    placeholder: str = ""


class FormBox(_CompactBase):
    action: str = ""
    action_choices: list[Btn] = Field(default_factory=list)
    fields: list[FieldControl] = Field(default_factory=list)
    submit: str = ""
    blocked: str = ""
    receipt: str = ""


# ---------------------------------------------------------------------------
# Card 1: BlueprintView (m1-blueprint)
# ---------------------------------------------------------------------------


class BlueprintChildLink(_CompactBase):
    label: str
    goto: str = ""


class BlueprintInspector(_CompactBase):
    obj: str
    fields: list[str] = Field(default_factory=list)
    children: list[BlueprintChildLink] = Field(default_factory=list)
    add_btn: str = ""
    add_form: FormBox | None = None


class BlueprintRoleItem(_CompactBase):
    name: str
    sop: str = ""
    edit: str = ""


class SopEditor(_CompactBase):
    in_: int | None = Field(default=None, alias="in")
    val: str = ""
    save: str = ""


class BlueprintView(_CompactBase):
    kind: Literal["m1-blueprint"] = "m1-blueprint"
    tabs: list[Btn] = Field(default_factory=list)
    stale: bool = False
    nodes: list[Btn] = Field(default_factory=list)
    edges: list[Btn] = Field(default_factory=list)
    inspector: BlueprintInspector | None = None
    roles: list[BlueprintRoleItem] = Field(default_factory=list)
    sop_editor: SopEditor | None = None
    subtabs: list[Btn] = Field(default_factory=list)
    items: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Card 2: LedgerView (m0-ledger) with 6 mutually exclusive panel schemas
# ---------------------------------------------------------------------------


class LedgerRow(_CompactBase):
    id: str = ""
    summary: str


class ChildRow(_CompactBase):
    pk: str = ""
    summary: str
    open: str = ""


class MasterDetailSection(_CompactBase):
    label: str
    add: str = ""
    rows: list[ChildRow] = Field(default_factory=list)


class LedgerDetailBox(_CompactBase):
    fields: dict[str, str] = Field(default_factory=dict)
    children: list[MasterDetailSection] = Field(default_factory=list)
    actions: list[Btn] = Field(default_factory=list)
    back_parent: str = ""


class InboxCardItem(_CompactBase):
    item_id: str
    summary: str
    advice: str = ""
    btns: list[Btn] = Field(default_factory=list)


class StaffItem(_CompactBase):
    actor_id: str = ""
    summary: str
    chat: str = ""
    toggle: str = ""


class ActorChatDrawer(_CompactBase):
    msgs: list[str] = Field(default_factory=list)
    in_: int | None = Field(default=None, alias="in")
    send: str = ""
    pending: bool = False


class LedgerDataPanel(_CompactBase):
    section: Literal["data"] = "data"
    search_in: int | None = None
    new_btns: list[Btn] = Field(default_factory=list)
    rows: list[LedgerRow] = Field(default_factory=list)
    detail: LedgerDetailBox | None = None
    embedded_form: FormBox | None = None


class LedgerActionsPanel(_CompactBase):
    section: Literal["actions"] = "actions"
    form: FormBox | None = None


class LedgerFunctionsPanel(_CompactBase):
    section: Literal["functions"] = "functions"
    fn_select: SelectControl | None = None
    fields: list[FieldControl] = Field(default_factory=list)
    run: str = ""
    result_status: str = ""
    result: str = ""


class LedgerInboxPanel(_CompactBase):
    section: Literal["inbox"] = "inbox"
    pending_domain: list[Btn] = Field(default_factory=list)
    items: list[InboxCardItem] = Field(default_factory=list)


class LedgerActorsPanel(_CompactBase):
    section: Literal["actors"] = "actors"
    onboard_btn: str = ""
    onboard_form: FormBox | None = None
    staff: list[StaffItem] = Field(default_factory=list)
    chat: ActorChatDrawer | None = None


class LedgerExternalPanel(_CompactBase):
    section: Literal["external"] = "external"
    target: SelectControl | None = None
    msg_in: int | None = None
    send: str = ""
    summary: str = ""


LedgerPanelUnion = Annotated[
    LedgerDataPanel
    | LedgerActionsPanel
    | LedgerFunctionsPanel
    | LedgerInboxPanel
    | LedgerActorsPanel
    | LedgerExternalPanel,
    Field(discriminator="section"),
]


class LedgerView(_CompactBase):
    kind: Literal["m0-ledger"] = "m0-ledger"
    ledger: SelectControl | None = None
    ledger_text: str = ""
    actor: SelectControl | None = None
    tabs: list[Btn] = Field(default_factory=list)
    objects: list[Btn] = Field(default_factory=list)
    panel: LedgerPanelUnion | None = None


# ---------------------------------------------------------------------------
# Card 3: CounterView (external-counter)
# ---------------------------------------------------------------------------


class CounterTurn(_CompactBase):
    who: Literal["user", "counter"]
    phase: str = ""
    text: str


class CounterLeftForm(_CompactBase):
    fields: list[FieldControl] = Field(default_factory=list)
    expand_optional: str = ""
    submit: str = ""


class CounterRightChat(_CompactBase):
    turns: list[CounterTurn] = Field(default_factory=list)
    in_: int | None = Field(default=None, alias="in")
    send: str = ""
    confirm: str = ""
    revise: str = ""
    receipt: str = ""


class CounterView(_CompactBase):
    kind: Literal["external-counter"] = "external-counter"
    ledger: SelectControl | None = None
    ledger_text: str = ""
    ext_role: SelectControl | None = None
    counter_role: str = ""
    banner: str = ""
    actions: list[Btn] = Field(default_factory=list)
    catalog: list[Btn] = Field(default_factory=list)
    left_form: CounterLeftForm | None = None
    right_chat: CounterRightChat | None = None


# ---------------------------------------------------------------------------
# Card 4: SimtestView (simtest-report)
# ---------------------------------------------------------------------------


class SimtestView(_CompactBase):
    kind: Literal["simtest-report"] = "simtest-report"
    verdict: str = ""
    mode: str = ""
    ledger: str = ""
    db_stats: str = ""
    warnings: list[str] = Field(default_factory=list)
    scenarios: list[str] = Field(default_factory=list)
    counterexamples: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Fallback View + Thin Outer Envelope
# ---------------------------------------------------------------------------


class EmptyOrUnknownView(_CompactBase):
    kind: Literal["none", "unknown"] = "none"
    clickables: list[Btn] = Field(default_factory=list)
    selects: list[SelectControl] = Field(default_factory=list)
    inputs: list[FieldControl] = Field(default_factory=list)
    text: str = ""


CardViewUnion = Annotated[
    BlueprintView | LedgerView | CounterView | SimtestView | EmptyOrUnknownView,
    Field(discriminator="kind"),
]

_CARD_VIEW_ADAPTER: TypeAdapter[CardViewUnion] = TypeAdapter(CardViewUnion)


class ScreenObservation(_CompactBase):
    step: str
    event: str
    cards: list[str] = Field(default_factory=list)
    notice: str = ""
    view: CardViewUnion
    extra_btns: list[Btn] = Field(default_factory=list)
    extra_selects: list[SelectControl] = Field(default_factory=list)
    extra_inputs: list[FieldControl] = Field(default_factory=list)
    visual_notes: list[str] = Field(default_factory=list)
    scrollable: list[str] = Field(default_factory=list)
    raw_text: str = ""


def _compact_card_summary(all_cards: Any) -> list[str]:
    if not isinstance(all_cards, list):
        return []
    out: list[str] = []
    for item in all_cards:
        if not isinstance(item, Mapping):
            continue
        idx = item.get("card_index")
        raw_hdr = str(item.get("header_preview") or "").strip()
        if "业务蓝图" in raw_hdr:
            name = "业务蓝图"
        elif "接待柜台" in raw_hdr:
            name = "接待柜台"
        elif "业务台账" in raw_hdr:
            name = "业务台账"
        elif "演练" in raw_hdr or "仿真" in raw_hdr:
            name = "演练报告"
        else:
            name = raw_hdr[:24] or f"卡片{idx}"
        star = "*" if item.get("is_focused") else ""
        out.append(f"{idx}:{name}{star}")
    return out


def _collect_seen_handles(
    obj: Any,
    seen_ids: set[str],
    seen_sels: set[int],
    seen_ins: set[int],
) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in _ELEM_ID_KEYS and isinstance(v, str) and _ELEM_ID_RE.match(v):
                seen_ids.add(v)
            elif k in _SELECT_IDX_KEYS and isinstance(v, int) and not isinstance(v, bool):
                seen_sels.add(v)
            elif k in _INPUT_IDX_KEYS and isinstance(v, int) and not isinstance(v, bool):
                seen_ins.add(v)
            else:
                _collect_seen_handles(v, seen_ids, seen_sels, seen_ins)
    elif isinstance(obj, list):
        for it in obj:
            _collect_seen_handles(it, seen_ids, seen_sels, seen_ins)


def _fallback_view(card_kind: str, screen_info: Mapping[str, Any]) -> EmptyOrUnknownView:
    kind: Literal["none", "unknown"] = "none" if card_kind == "none" else "unknown"
    clickables = [
        Btn(
            id=str(c.get("elem_id") or ""),
            label=str(c.get("label") or ""),
            on=bool(c.get("active")),
        )
        for c in (screen_info.get("clickables") or [])[:40]
        if isinstance(c, Mapping) and str(c.get("label") or "").strip()
    ]
    selects = [
        SelectControl(
            sel=int(s["idx"]),
            val=str(s.get("current") or ""),
            opts=[str(o) for o in (s.get("options") or [])],
            label=str(s.get("label") or ""),
            req=bool(s.get("required")),
        )
        for s in (screen_info.get("selects") or [])
        if isinstance(s, Mapping) and isinstance(s.get("idx"), int)
    ]
    inputs = [
        FieldControl(
            **{
                "in": int(inp["idx"]),
                "label": str(inp.get("label") or ""),
                "req": bool(inp.get("required")),
                "val": str(inp.get("value") or ""),
                "placeholder": "" if str(inp.get("label") or "").strip() else str(inp.get("placeholder") or ""),
            }
        )
        for inp in (screen_info.get("inputs") or [])
        if isinstance(inp, Mapping) and isinstance(inp.get("idx"), int)
    ]
    txt = str(screen_info.get("screen_text") or "").strip()
    if len(txt) > 2200:
        txt = txt[:2200] + "\n...（页面长文本已截断）"
    return EmptyOrUnknownView(kind=kind, clickables=clickables, selects=selects, inputs=inputs, text=txt)


def build_screen_observation(
    *,
    step: int,
    max_steps: int,
    event_note: str,
    screen_info: Mapping[str, Any],
    include_raw_text: bool = False,
) -> ScreenObservation:
    """Validate DOM-projected card JSON against independent Pydantic card schemas."""
    card_kind = str(screen_info.get("card_kind") or "").strip() or "none"
    raw_view = screen_info.get("card_view")

    view: CardViewUnion
    if card_kind in ("m1-blueprint", "m0-ledger", "external-counter", "simtest-report") and isinstance(raw_view, Mapping):
        candidate = dict(raw_view)
        candidate["kind"] = card_kind
        try:
            view = _CARD_VIEW_ADAPTER.validate_python(candidate)
        except Exception:
            view = _fallback_view("unknown", screen_info)
    else:
        view = _fallback_view(card_kind if card_kind == "none" else "unknown", screen_info)

    seen_ids: set[str] = set()
    seen_sels: set[int] = set()
    seen_ins: set[int] = set()
    _collect_seen_handles(view.model_dump(mode="json", by_alias=True), seen_ids, seen_sels, seen_ins)

    extra_btns: list[Btn] = []
    for c in (screen_info.get("clickables") or [])[:40]:
        if not isinstance(c, Mapping):
            continue
        eid = str(c.get("elem_id") or "")
        lbl = str(c.get("label") or "").strip()
        if eid and eid not in seen_ids and lbl:
            extra_btns.append(Btn(id=eid, label=lbl, on=bool(c.get("active"))))

    extra_selects: list[SelectControl] = []
    for s in screen_info.get("selects") or []:
        if not isinstance(s, Mapping) or not isinstance(s.get("idx"), int):
            continue
        sidx = int(s["idx"])
        if sidx not in seen_sels:
            extra_selects.append(
                SelectControl(
                    sel=sidx,
                    val=str(s.get("current") or ""),
                    opts=[str(o) for o in (s.get("options") or [])],
                    label=str(s.get("label") or ""),
                    req=bool(s.get("required")),
                )
            )

    extra_inputs: list[FieldControl] = []
    for inp in screen_info.get("inputs") or []:
        if not isinstance(inp, Mapping) or not isinstance(inp.get("idx"), int):
            continue
        iidx = int(inp["idx"])
        if iidx not in seen_ins:
            lbl = str(inp.get("label") or "").strip()
            extra_inputs.append(
                FieldControl(
                    **{
                        "in": iidx,
                        "label": lbl,
                        "req": bool(inp.get("required")),
                        "val": str(inp.get("value") or ""),
                        "placeholder": "" if lbl else str(inp.get("placeholder") or ""),
                    }
                )
            )

    raw_text = ""
    if include_raw_text:
        raw_text = str(screen_info.get("screen_text") or "").strip()
        if len(raw_text) > 3500:
            raw_text = raw_text[:3500] + "\n...（页面长文本已截断）"

    return ScreenObservation(
        step=f"{step}/{max_steps}",
        event=str(event_note or "").strip(),
        cards=_compact_card_summary(screen_info.get("all_cards")),
        notice=str(screen_info.get("card_notice") or "").strip(),
        view=view,
        extra_btns=extra_btns,
        extra_selects=extra_selects,
        extra_inputs=extra_inputs,
        visual_notes=[str(v) for v in (screen_info.get("visual_notes") or []) if str(v).strip()],
        scrollable=[str(d) for d in (screen_info.get("scrollable_dirs") or []) if str(d).strip()],
        raw_text=raw_text,
    )


def _prune_empty(obj: Any, *, preserve_keys: frozenset[str] = frozenset()) -> Any:
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            pv = _prune_empty(v)
            is_empty = pv is None or pv is False or pv == "" or pv == [] or pv == {}
            if is_empty and k not in preserve_keys:
                continue
            out[k] = pv
        return out
    if isinstance(obj, list):
        out_list = []
        for it in obj:
            pv = _prune_empty(it)
            if pv is None or pv is False or pv == "" or pv == [] or pv == {}:
                continue
            out_list.append(pv)
        return out_list
    return obj


def dump_compact(obs: ScreenObservation) -> dict[str, Any]:
    """Serialize ``ScreenObservation`` with aliases and recursive omit-empty pruning."""
    raw = obs.model_dump(mode="json", by_alias=True)
    pruned = _prune_empty(raw, preserve_keys=frozenset({"step", "event", "view"}))
    if isinstance(pruned, dict) and isinstance(raw.get("view"), dict):
        pruned_view = dict(pruned.get("view") or {})
        pruned_view["kind"] = raw["view"].get("kind", "none")
        raw_panel = raw["view"].get("panel")
        if isinstance(raw_panel, dict) and isinstance(pruned_view.get("panel"), dict):
            pruned_view["panel"]["section"] = raw_panel.get("section")
        pruned["view"] = pruned_view
    return pruned if isinstance(pruned, dict) else {"step": obs.step, "event": obs.event, "view": {}}


__all__ = [
    "ActorChatDrawer",
    "BlueprintChildLink",
    "BlueprintInspector",
    "BlueprintRoleItem",
    "BlueprintView",
    "Btn",
    "CardViewUnion",
    "ChildRow",
    "Chip",
    "CounterLeftForm",
    "CounterRightChat",
    "CounterTurn",
    "CounterView",
    "EmptyOrUnknownView",
    "FieldControl",
    "FormBox",
    "InboxCardItem",
    "LedgerActionsPanel",
    "LedgerActorsPanel",
    "LedgerDataPanel",
    "LedgerDetailBox",
    "LedgerExternalPanel",
    "LedgerFunctionsPanel",
    "LedgerInboxPanel",
    "LedgerPanelUnion",
    "LedgerRow",
    "LedgerView",
    "MasterDetailSection",
    "ScreenObservation",
    "SelectControl",
    "SimtestView",
    "SopEditor",
    "StaffItem",
    "build_screen_observation",
    "dump_compact",
]
