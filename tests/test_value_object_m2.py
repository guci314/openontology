"""M2 ValueObject & ValueTypeDef unit, governance, masking, overlay, projection, and runtime tests."""

from __future__ import annotations

import json
from typing import ClassVar

import pytest
from pydantic import BaseModel, ConfigDict, Field, ValidationError

import open_ontology
from open_ontology import (
    Actor,
    AutoID,
    InvariantError,
    ObjectProperty,
    OntologyObject,
    OntologyRuntime,
    OntologySpec,
    ScopedViewSpec,
    UnknownValueTypeError,
    ValueObject,
    ValueTypeDef,
    export_llm_tools,
)
from open_ontology.aspects import MASKED_STRING
from open_ontology.blueprint import blueprint_fingerprint, export_spec_blueprint
from open_ontology.osdk import describe_tbox
from open_ontology.overlay import OverlayBuilder
from open_ontology.sql_shell import (
    SQL_MASKED_FIELD_PREDICATE_FORBIDDEN,
    describe_sql_schema,
    execute_semantic_sql,
)


# ---------------------------------------------------------------------------
# 1. Core ValueObject semantics & M2 identity boundary enforcement
# ---------------------------------------------------------------------------
def test_value_object_immutability_equality_and_top_level_exports() -> None:
    assert open_ontology.ValueObject is ValueObject
    assert open_ontology.ValueTypeDef is ValueTypeDef
    assert open_ontology.UnknownValueTypeError is UnknownValueTypeError

    class GeoCoord(ValueObject):
        sector: str
        x: int
        y: int

    c1 = GeoCoord(sector="alpha", x=10, y=20)
    c2 = GeoCoord(sector="alpha", x=10, y=20)
    assert c1 == c2
    assert c1.to_properties() == {"sector": "alpha", "x": 10, "y": 20}

    with pytest.raises(ValidationError):
        c1.x = 99  # type: ignore[misc]

    with pytest.raises(ValidationError):
        GeoCoord(sector="alpha", x=1, y=2, unexpected="nope")  # type: ignore[call-arg]


def test_value_object_m2_boundary_rejections() -> None:
    spec = OntologySpec()

    class Beacon(OntologyObject):
        __primary_key__ = "beacon_id"
        beacon_id: str

    spec.object_type(Beacon)

    # 1) ValueObject cannot declare ObjectProperty
    class BadPropVal(ValueObject):
        target: ObjectProperty[Beacon]

    with pytest.raises(InvariantError) as exc1:
        spec.value_type(BadPropVal)
    assert exc1.value.code == "VALUE_OBJECT_FORBIDS_OBJECT_PROPERTY"

    # 2) ValueObject cannot declare AutoID
    class BadAutoIdVal(ValueObject):
        seq: AutoID

    with pytest.raises(InvariantError) as exc2:
        spec.value_type(BadAutoIdVal)
    assert exc2.value.code == "VALUE_OBJECT_FORBIDS_AUTO_ID"

    # 3) ValueObject cannot declare entity metadata dunders
    for attr_name, attr_val in (
        ("__primary_key__", "code"),
        ("__transitions__", {"ON": ("OFF",), "OFF": ()}),
        ("__aggregate_root__", True),
        ("__append_only__", True),
    ):
        BadIdentityVal = type(
            f"BadIdentity_{attr_name}",
            (ValueObject,),
            {
                "__annotations__": {"code": str},
                attr_name: attr_val,
            },
        )
        with pytest.raises(InvariantError) as exc3:
            spec.value_type(BadIdentityVal)
        assert exc3.value.code == "VALUE_OBJECT_FORBIDS_IDENTITY"

    # 4) ValueObject cannot embed an OntologyObject
    class BadEmbedVal(ValueObject):
        beacon: Beacon

    with pytest.raises(InvariantError) as exc4:
        spec.value_type(BadEmbedVal)
    assert exc4.value.code == "VALUE_OBJECT_FORBIDS_OBJECT_EMBED"

    # 5a) Direct self-cycle forbidden
    class DirectCycleVal(ValueObject):
        label: str
        nxt: DirectCycleVal | None = None

    with pytest.raises(InvariantError) as exc5a:
        spec.value_type(DirectCycleVal)
    assert exc5a.value.code == "VALUE_OBJECT_CYCLE_FORBIDDEN"

    # 5b) Mutual 2-node cycle A -> B -> A forbidden
    class MutualA(ValueObject):
        b: MutualB | None = None

    class MutualB(ValueObject):
        a: MutualA | None = None

    with pytest.raises(InvariantError) as exc5b:
        spec.value_type(MutualA)
    assert exc5b.value.code == "VALUE_OBJECT_CYCLE_FORBIDDEN"

    # 6) ValueObject cannot relax frozen or extra='forbid'
    class UnfrozenVal(ValueObject):
        model_config = ConfigDict(frozen=False, extra="forbid")
        code: str

    with pytest.raises(InvariantError) as exc6a:
        spec.value_type(UnfrozenVal)
    assert exc6a.value.code == "VALUE_OBJECT_MUST_BE_FROZEN"

    class ExtraAllowVal(ValueObject):
        model_config = ConfigDict(frozen=True, extra="allow")
        code: str

    with pytest.raises(InvariantError) as exc6b:
        spec.value_type(ExtraAllowVal)
    assert exc6b.value.code == "VALUE_OBJECT_MUST_FORBID_EXTRA"

    # 7) ValueObject cannot be registered via object_type() or mixed with OntologyObject
    class PlainGeo(ValueObject):
        x: int

    with pytest.raises(TypeError):
        spec.object_type(PlainGeo)  # type: ignore[arg-type]

    class HybridBad(OntologyObject, ValueObject):  # type: ignore[misc]
        id: str

    with pytest.raises(TypeError):
        spec.object_type(HybridBad)
    with pytest.raises(TypeError):
        spec.value_type(HybridBad)  # type: ignore[arg-type]

    # 8) Host OntologyObject field constraints: PK / status_field / indexed / security_tag
    class KeyVal(ValueObject):
        tag: str

    class BadPkObj(OntologyObject):
        __primary_key__ = "key"
        key: KeyVal

    with pytest.raises(InvariantError) as exc8a:
        spec.object_type(BadPkObj)
    assert exc8a.value.code == "VALUE_OBJECT_CANNOT_BE_PRIMARY_KEY"

    class BadStatusObj(OntologyObject):
        __primary_key__ = "oid"
        __status_field__ = "st"
        oid: str
        st: KeyVal

    with pytest.raises(InvariantError) as exc8b:
        spec.object_type(BadStatusObj)
    assert exc8b.value.code == "VALUE_OBJECT_CANNOT_BE_STATUS_FIELD"

    class BadIndexedObj(OntologyObject):
        __primary_key__ = "oid"
        __indexed_fields__ = ("meta",)
        oid: str
        meta: KeyVal

    with pytest.raises(InvariantError) as exc8c:
        spec.object_type(BadIndexedObj)
    assert exc8c.value.code == "VALUE_OBJECT_CANNOT_BE_INDEXED"

    class BadSecTagObj(OntologyObject):
        __primary_key__ = "oid"
        __security_tag_fields__ = ("meta",)
        oid: str
        meta: KeyVal

    with pytest.raises(InvariantError) as exc8d:
        spec.object_type(BadSecTagObj)
    assert exc8d.value.code == "VALUE_OBJECT_CANNOT_BE_SECURITY_TAG"


# ---------------------------------------------------------------------------
# 2. Registration, auto-registration, nested ValueObjects & diamond inheritance
# ---------------------------------------------------------------------------
def test_value_object_auto_registration_and_diamond_spec_inheritance() -> None:
    base_spec = OntologySpec()

    @base_spec.value_type
    class GeoCoord(ValueObject):
        """2D spatial coordinate."""

        sector: str
        x: int
        y: int

    class DockEnvelope(ValueObject):
        """Nested envelope referencing GeoCoord."""

        center: GeoCoord
        radius: int = 5

    class Starport(OntologyObject):
        __primary_key__ = "port_id"
        __owned__ = True
        port_id: str
        coord: GeoCoord
        backup_envelope: DockEnvelope | None = None
        waypoints: list[GeoCoord] = Field(default_factory=list)

    base_spec.object_type(Starport)

    assert "GeoCoord" in base_spec.value_types
    assert "DockEnvelope" in base_spec.value_types
    env_def = base_spec.get_value_type_def("DockEnvelope")
    assert env_def.nested_value_types == ("GeoCoord",)
    assert env_def.description == "Nested envelope referencing GeoCoord."

    with pytest.raises(UnknownValueTypeError):
        base_spec.get_value_type("MissingVal")

    # Diamond inheritance deduplicates identically, rejects conflicting redefinitions
    left_spec = OntologySpec(extends=(base_spec,))
    right_spec = OntologySpec(extends=(base_spec,))
    merged_spec = OntologySpec(extends=(left_spec, right_spec))
    assert merged_spec.get_value_type("GeoCoord") is GeoCoord
    assert merged_spec.get_value_type_def("DockEnvelope") == env_def

    other_spec = OntologySpec()

    class GeoCoord(ValueObject):  # type: ignore[no-redef]
        sector: str

    other_spec.value_type(GeoCoord)
    with pytest.raises(ValueError, match="conflicting value type"):
        OntologySpec(extends=(base_spec, other_spec))


# ---------------------------------------------------------------------------
# 3. Runtime round-trip: persistence, fork(), diff, and revert_action
# ---------------------------------------------------------------------------
def test_value_object_runtime_persistence_fork_diff_and_revert(tmp_path) -> None:
    spec = OntologySpec()
    spec.role("pilot", "Pilot")

    class GeoCoord(ValueObject):
        sector: str
        x: int
        y: int

    class SpecPair(ValueObject):
        key: str
        val: str

    class Starport(OntologyObject):
        __primary_key__ = "port_id"
        __title__ = "name"
        __owned__ = True
        port_id: str
        name: str
        coord: GeoCoord
        specs: list[SpecPair] = Field(default_factory=list)

    spec.object_type(Starport)

    class CreatePortParams(BaseModel):
        port_id: str
        name: str
        coord: GeoCoord
        specs: list[SpecPair] = Field(default_factory=list)

    class RelocatePortParams(BaseModel):
        port_id: str
        coord: dict[str, object]
        specs: list[dict[str, str]] = Field(default_factory=list)

    @spec.edit_function("create_port", params=CreatePortParams, touched_object_types=("Starport",))
    def create_port_ef(ctx, params: CreatePortParams) -> None:
        ctx.create(
            Starport(
                port_id=params.port_id,
                name=params.name,
                coord=params.coord,
                specs=params.specs,
            )
        )

    @spec.edit_function("relocate_port", params=RelocatePortParams, touched_object_types=("Starport",))
    def relocate_port_ef(ctx, params: RelocatePortParams) -> None:
        obj = ctx.require(Starport, params.port_id)
        ctx.modify(obj, coord=params.coord, specs=params.specs)

    spec.declare_action("create_port", edit_function="create_port", allowed_roles=("pilot",), affects_source=False, touched_object_types=("Starport",))
    spec.declare_action(
        "relocate_port",
        edit_function="relocate_port",
        allowed_roles=("pilot",),
        revert_roles=("pilot",),
        affects_source=False,
        touched_object_types=("Starport",),
    )

    db_path = tmp_path / "vo_runtime.sqlite3"
    pilot = Actor(actor_id="p-1", role="pilot", clearance_tags={"*"})
    rt = OntologyRuntime(spec, db_path=db_path)
    try:
        res1 = rt.submit_action(
            "run-1",
            "create_port",
            {
                "port_id": "SP-01",
                "name": "Outer Haven",
                "coord": GeoCoord(sector="north", x=10, y=20),
                "specs": [SpecPair(key="gravity", val="0.8g")],
            },
            pilot,
        )
        assert res1["status"] == "COMMITTED"

        # Verify SQLite reload deserializes back into frozen ValueObjects
        rt_reopened = OntologyRuntime(spec, db_path=db_path)
        try:
            loaded = rt_reopened.get_object(Starport, "SP-01", pilot)
            assert isinstance(loaded.coord, GeoCoord)
            assert loaded.coord == GeoCoord(sector="north", x=10, y=20)
            assert loaded.specs == [SpecPair(key="gravity", val="0.8g")]
            with pytest.raises(ValidationError):
                loaded.coord.x = 999  # type: ignore[misc]
        finally:
            rt_reopened.close()

        # Modify via dict payload (simulate API/LLM input) on forked counterfactual first
        cf = rt.fork()
        try:
            sim_res = cf.submit_action(
                "run-sim",
                "relocate_port",
                {
                    "port_id": "SP-01",
                    "coord": {"sector": "south", "x": 55, "y": 66},
                    "specs": [{"key": "gravity", "val": "1.2g"}],
                },
                pilot,
            )
            assert sim_res["status"] == "COMMITTED"
            assert cf.get_object(Starport, "SP-01", pilot).coord == GeoCoord(sector="south", x=55, y=66)
            assert rt.get_object(Starport, "SP-01", pilot).coord == GeoCoord(sector="north", x=10, y=20)
        finally:
            cf.close()

        # Commit modify on main runtime, inspect diff, then revert
        res2 = rt.submit_action(
            "run-2",
            "relocate_port",
            {
                "port_id": "SP-01",
                "coord": {"sector": "south", "x": 55, "y": 66},
                "specs": [{"key": "gravity", "val": "1.2g"}],
            },
            pilot,
        )
        assert res2["status"] == "COMMITTED"
        assert res2["object_diff"]["object_changes"][0]["before"]["coord"] == {"sector": "north", "x": 10, "y": 20}
        assert res2["object_diff"]["object_changes"][0]["after"]["coord"] == {"sector": "south", "x": 55, "y": 66}
        assert rt.get_object(Starport, "SP-01", pilot).coord == GeoCoord(sector="south", x=55, y=66)

        rev = rt.revert_action("run-2", "rev-2", pilot)
        assert rev["status"] == "COMMITTED"
        assert (rt.get_action_run("run-2") or {})["status"] == "REVERTED"
        restored = rt.get_object(Starport, "SP-01", pilot)
        assert restored.coord == GeoCoord(sector="north", x=10, y=20)
        assert restored.specs == [SpecPair(key="gravity", val="0.8g")]
    finally:
        rt.close()


# ---------------------------------------------------------------------------
# 4. Masking & cross-field secret scrubbing on ValueObject fields
# ---------------------------------------------------------------------------
def test_value_object_masking_and_secret_scrubbing() -> None:
    spec = OntologySpec()
    spec.role("steward", "Steward")
    spec.role("viewer", "Viewer")

    class SecretSeal(ValueObject):
        cipher_code: str = Field(min_length=6)
        clearance_lvl: int = Field(gt=0)

    class NotePair(ValueObject):
        label: str
        detail: str

    class Starport(OntologyObject):
        __primary_key__ = "port_id"
        __owned__ = True
        __masked_fields__: ClassVar[dict[str, tuple[str, ...]]] = {
            "primary_seal": ("steward",),
            "opt_seal": ("steward",),
            "seal_list": ("steward",),
            "pin_code": ("steward",),
        }
        port_id: str
        primary_seal: SecretSeal
        opt_seal: SecretSeal | None = None
        seal_list: list[SecretSeal] = Field(default_factory=list)
        pin_code: str
        free_note: str = ""
        public_notes: list[NotePair] = Field(default_factory=list)

    spec.object_type(Starport)

    class SeedPortParams(BaseModel):
        port_id: str

    @spec.edit_function("seed_port", params=SeedPortParams, touched_object_types=("Starport",))
    def seed_port_ef(ctx, params: SeedPortParams) -> None:
        ctx.create(
            Starport(
                port_id=params.port_id,
                primary_seal=SecretSeal(cipher_code="CIPHER-987654", clearance_lvl=4),
                opt_seal=SecretSeal(cipher_code="OPTKEY-112233", clearance_lvl=2),
                seal_list=[SecretSeal(cipher_code="LISTKEY-445566", clearance_lvl=3)],
                pin_code="PIN-778899",
                free_note="Seal cipher is CIPHER-987654 and list OPTKEY-112233",
                public_notes=[NotePair(label="backup", detail="Emergency code PIN-778899 stored")],
            )
        )

    spec.declare_action("seed_port", edit_function="seed_port", allowed_roles=("steward",), affects_source=False, touched_object_types=("Starport",))

    steward = Actor(actor_id="s1", role="steward", clearance_tags={"*"})
    viewer = Actor(actor_id="v1", role="viewer", clearance_tags={"*"})
    rt = OntologyRuntime(spec)
    try:
        rt.submit_action("r1", "seed_port", {"port_id": "SP-M1"}, steward)

        # Authorized sees plaintext
        plain = rt.get_object(Starport, "SP-M1", steward)
        assert plain.primary_seal.cipher_code == "CIPHER-987654"
        assert plain.opt_seal is not None
        assert len(plain.seal_list) == 1
        assert "PIN-778899" in plain.public_notes[0].detail

        # Unauthorized sees masked required ValueObject without Pydantic validation crash, None optional, [] list, and scrubbed sibling strings/ValueObjects
        masked = rt.get_object(Starport, "SP-M1", viewer)
        assert isinstance(masked.primary_seal, SecretSeal)
        assert masked.primary_seal.cipher_code == MASKED_STRING
        assert masked.primary_seal.clearance_lvl == 0
        assert masked.opt_seal is None
        assert masked.seal_list == []
        assert masked.pin_code == MASKED_STRING
        assert "CIPHER-987654" not in masked.free_note
        assert "OPTKEY-112233" not in masked.free_note
        assert "PIN-778899" not in masked.public_notes[0].detail
        assert MASKED_STRING in masked.public_notes[0].detail
    finally:
        rt.close()


# ---------------------------------------------------------------------------
# 5. OverlayBuilder + Blueprint + OSDK + SQL Shell integration
# ---------------------------------------------------------------------------
def test_value_object_overlay_blueprint_osdk_and_sql_shell() -> None:
    base_spec = OntologySpec()
    base_spec.role("steward", "Steward")
    base_spec.role("viewer", "Viewer")

    class GeoCoord(ValueObject):
        """Base coordinate."""

        sector: str
        x: int

    class StarportBase(OntologyObject):
        __primary_key__ = "port_id"
        __owned__ = True
        port_id: str
        coord: GeoCoord

    base_spec.object_type(StarportBase)

    ov = OverlayBuilder(base_spec, overlay_id="sector_ext")

    class DockEnvelope(ValueObject):
        """Allowed bounding box."""

        anchor: GeoCoord
        span: int

    ov.add_value_type(DockEnvelope)
    with pytest.raises(InvariantError) as col_exc:
        ov.add_value_type(DockEnvelope)
    assert col_exc.value.code == "OVERLAY_TYPE_COLLISION"

    ov.extend_object(
        "StarportBase",
        fields={"x_envelope": (DockEnvelope | None, None)},
        owned_fields=("x_envelope",),
        masked_fields={"x_envelope": ("steward",)},
    )
    ext_spec = ov.build()
    ext_spec.register_view(ScopedViewSpec(name="public_ports", object_types=("StarportBase",), include_reachable_objects=False))

    # 1) Blueprint projection
    bp = export_spec_blueprint(ext_spec, model_id="ports")
    assert [v.name for v in bp.value_types] == ["DockEnvelope", "GeoCoord"]
    env_bp = next(v for v in bp.value_types if v.name == "DockEnvelope")
    assert env_bp.nested_value_types == ["GeoCoord"]
    anchor_f = next(f for f in env_bp.fields if f.name == "anchor")
    assert anchor_f.value_type == "GeoCoord"
    assert blueprint_fingerprint(bp) == blueprint_fingerprint(export_spec_blueprint(ext_spec, model_id="ports"))

    # 2) OSDK describe_tbox (unscoped + scoped) & export_llm_tools
    tbox = describe_tbox(ext_spec)
    assert '"properties"' not in json.dumps(tbox)
    assert {v["name"] for v in tbox["value_types"]} == {"GeoCoord", "DockEnvelope"}
    sp_fields = {f["name"]: f for f in tbox["object_types"][0]["fields"]}
    assert sp_fields["coord"]["property_kind"] == "value"
    assert sp_fields["coord"]["value_type"] == "GeoCoord"
    assert sp_fields["x_envelope"]["property_kind"] == "value"
    assert sp_fields["x_envelope"]["value_type"] == "DockEnvelope"

    scoped_tbox = describe_tbox(ext_spec, view="public_ports")
    assert {v["name"] for v in scoped_tbox["value_types"]} == {"GeoCoord", "DockEnvelope"}

    class MoveParams(BaseModel):
        port_id: str
        coord: GeoCoord

    @ext_spec.edit_function("move_port", params=MoveParams, touched_object_types=("StarportBase",))
    def move_port_ef(ctx, params: MoveParams) -> None:
        obj = ctx.get(ext_spec.get_object_type("StarportBase"), params.port_id)
        if obj is None:
            cls = ext_spec.get_object_type("StarportBase")
            ctx.create(cls(port_id=params.port_id, coord=params.coord))
        else:
            ctx.modify(obj, coord=params.coord)

    ext_spec.declare_action("move_port", edit_function="move_port", allowed_roles=("steward",), affects_source=False, touched_object_types=("StarportBase",))
    tools = export_llm_tools(ext_spec, role="steward")
    move_tool = next(t for t in tools if t["function"]["name"] == "move_port")
    assert "coord" in move_tool["function"]["parameters"]["properties"]

    # 3) SQL shell schema + query + masked predicate block
    steward = Actor(actor_id="s1", role="steward", clearance_tags={"*"})
    viewer = Actor(actor_id="v1", role="viewer", clearance_tags={"*"})
    sql_schema = describe_sql_schema(ext_spec, actor=viewer)
    assert {v["name"] for v in sql_schema["value_types"]} == {"GeoCoord", "DockEnvelope"}
    sp_cols = {c["name"]: c for c in sql_schema["tables"][0]["columns"]}
    assert sp_cols["coord"]["value_type"] == "GeoCoord"
    assert sp_cols["x_envelope"]["masked_for_actor"] is True

    rt = OntologyRuntime(ext_spec)
    try:
        rt.submit_action(
            "run-seed-sql",
            "move_port",
            {"port_id": "SP-10", "coord": {"sector": "beta", "x": 42}},
            steward,
        )
        q1 = execute_semantic_sql(
            rt,
            "SELECT port_id, coord FROM StarportBase WHERE coord IS NOT NULL",
            viewer,
        )
        assert q1.row_count == 1
        assert q1.rows[0]["coord"] == {"sector": "beta", "x": 42}

        q2 = execute_semantic_sql(
            rt,
            "SELECT coord, COUNT(*) AS cnt FROM StarportBase GROUP BY coord",
            viewer,
        )
        assert q2.rows[0]["cnt"] == 1

        with pytest.raises(InvariantError) as sql_err:
            execute_semantic_sql(
                rt,
                "SELECT port_id FROM StarportBase WHERE x_envelope IS NOT NULL",
                viewer,
            )
        assert sql_err.value.code == SQL_MASKED_FIELD_PREDICATE_FORBIDDEN

        # 4) ConsoleService blueprint projection
        from open_ontology.console_server import ConsoleService

        svc = ConsoleService(rt, default_actor=viewer)
        console_bp = svc.get_blueprint(viewer)
        assert [vt["name"] for vt in console_bp["value_types"]] == ["DockEnvelope", "GeoCoord"]
        sp_bp_fields = {f["name"]: f for f in console_bp["object_types"][0]["fields"]}
        assert sp_bp_fields["coord"]["value_type"] == "GeoCoord"
        assert sp_bp_fields["x_envelope"]["value_type"] == "DockEnvelope"
    finally:
        rt.close()


def test_masked_value_object_scrubs_short_cjk_name_smuggling() -> None:
    """Ratchet: 2-3 char CJK names inside masked ValueObjects must be scrubbed when smuggled into free text, while generic CJK tokens stay intact."""
    spec = OntologySpec()
    spec.role("steward", "Steward")
    spec.role("engineer", "Engineer")

    class ContactInfo(ValueObject):
        customer_name: str
        alias: str
        phone: str
        note: str = "正常"

    class ServiceTicket(OntologyObject):
        __primary_key__ = "ticket_id"
        __owned__ = True
        __masked_fields__: ClassVar[dict[str, tuple[str, ...]]] = {
            "contact": ("steward",),
        }
        ticket_id: str
        contact: ContactInfo
        fault_desc: str = ""

    spec.object_type(ServiceTicket)

    class SeedTicketParams(BaseModel):
        ticket_id: str
        contact: ContactInfo
        fault_desc: str

    @spec.edit_function("seed_ticket", params=SeedTicketParams, touched_object_types=("ServiceTicket",))
    def seed_ticket_ef(ctx, params: SeedTicketParams) -> None:
        ctx.create(ServiceTicket(ticket_id=params.ticket_id, contact=params.contact, fault_desc=params.fault_desc))

    spec.declare_action("seed_ticket", edit_function="seed_ticket", allowed_roles=("steward",), affects_source=False, touched_object_types=("ServiceTicket",))

    steward = Actor(actor_id="s1", role="steward", clearance_tags={"*"})
    engineer = Actor(actor_id="e1", role="engineer", clearance_tags={"*"})
    rt = OntologyRuntime(spec)
    try:
        rt.submit_action(
            "r-cjk-1",
            "seed_ticket",
            {
                "ticket_id": "TK-CJK-1",
                "contact": {
                    "customer_name": "林小满",
                    "alias": "张伟",
                    "phone": "13988776655",
                    "note": "正常",
                },
                "fault_desc": "请直接联系林小满 13988776655，或张伟，设备外观正常",
            },
            steward,
        )

        auth_view = rt.get_object(ServiceTicket, "TK-CJK-1", steward)
        assert auth_view.contact.customer_name == "林小满"
        assert "林小满" in auth_view.fault_desc and "张伟" in auth_view.fault_desc

        eng_view = rt.get_object(ServiceTicket, "TK-CJK-1", engineer)
        assert eng_view.contact.customer_name == MASKED_STRING
        assert "林小满" not in eng_view.fault_desc
        assert "张伟" not in eng_view.fault_desc
        assert "13988776655" not in eng_view.fault_desc
        assert "正常" in eng_view.fault_desc
        assert MASKED_STRING in eng_view.fault_desc
        assert f"{MASKED_STRING} {MASKED_STRING}" not in eng_view.fault_desc
    finally:
        rt.close()
