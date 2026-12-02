"""TDD red-green tests for separating OntologyObject (M0/M1 host) from immutable ObjectTypeDef (M2)."""

from __future__ import annotations

import pytest

from open_ontology import (
    ObjectProperty,
    ObjectType,
    ObjectTypeDef,
    OntologyObject,
    OntologySpec,
)
from open_ontology.spec import GovernanceViolationError


def test_ontology_object_and_object_type_def_separation() -> None:
    spec = OntologySpec()

    @spec.object_type(primary_key="order_id", aggregate_root=True)
    class ProbeOrder(OntologyObject):
        order_id: str
        region: str | None = None

    order = ProbeOrder(order_id="ORD-1", region="east")

    assert ObjectType is OntologyObject
    assert isinstance(order, OntologyObject) is True
    assert isinstance(order, ObjectTypeDef) is False

    tdef = spec.get_object_type_def("ProbeOrder")
    assert isinstance(tdef, ObjectTypeDef) is True
    assert tdef.name == "ProbeOrder"
    assert tdef.model_cls is ProbeOrder
    assert tdef.primary_key == "order_id"
    assert tdef.aggregate_root is True
    assert spec.get_object_type("ProbeOrder") is ProbeOrder


def test_parameterized_decorator_and_abstract_non_inheritance() -> None:
    spec = OntologySpec()

    @spec.object_type(abstract=True, aggregate_root=True, non_negative_fields=("qty",))
    class BaseItem(OntologyObject):
        item_id: str
        qty: int = 0

    @spec.object_type(primary_key="item_id")
    class ConcreteItem(BaseItem):
        sku: str

    base_def = spec.get_any_type_def("BaseItem")
    concrete_def = spec.get_object_type_def("ConcreteItem")

    assert base_def.abstract is True
    assert concrete_def.abstract is False
    assert concrete_def.aggregate_root is True
    assert concrete_def.non_negative_fields == ("qty",)
    assert concrete_def.superclasses == ("BaseItem",)

    with pytest.raises(GovernanceViolationError):
        spec.get_object_type_def("BaseItem")


def test_cross_spec_zero_in_place_class_mutation() -> None:
    from examples.std_core_ontology import BusinessParty, spec as std_core_spec

    before_dict_keys = set(BusinessParty.__dict__.keys())
    before_props = dict(getattr(BusinessParty, "__object_properties__", {}) or {})

    spec_a = OntologySpec(extends=(std_core_spec,))
    spec_b = OntologySpec(extends=(std_core_spec,))

    spec_a.add_object_property(
        ObjectProperty(
            name="BusinessParty.extra_ref",
            domain="BusinessParty",
            range="AccountingEntity",
            field="extra_ref",
        )
    )

    assert set(BusinessParty.__dict__.keys()) == before_dict_keys
    assert dict(getattr(BusinessParty, "__object_properties__", {}) or {}) == before_props

    def_a = spec_a.get_object_type_def("BusinessParty")
    def_b = spec_b.get_object_type_def("BusinessParty")
    assert "extra_ref" in def_a.object_properties
    assert "extra_ref" not in def_b.object_properties


def test_object_type_def_security_tags_fail_closed_and_evolve() -> None:
    spec = OntologySpec()

    @spec.object_type(primary_key="doc_id", security_tag_fields=("dept",))
    class SecretDoc(OntologyObject):
        doc_id: str
        dept: str | None = None
        region: str = "north"

    unassigned = SecretDoc(doc_id="D-1")
    assigned = SecretDoc(doc_id="D-2", dept="fin", region="south")

    tdef = spec.get_object_type_def("SecretDoc")
    assert tdef.security_tags(unassigned) == ["dept:__unassigned__"]
    assert tdef.security_tags(assigned) == ["dept:fin"]

    evolved = tdef.evolve(security_tag_fields=("dept", "region"))
    assert evolved.security_tags(unassigned) == ["dept:__unassigned__", "region:north"]
    assert evolved.security_tags(assigned) == ["dept:fin", "region:south"]
    assert tdef.security_tag_fields == ("dept",)


def test_meta_extension_attrs_merge_and_survive_evolve_and_derive() -> None:
    spec = OntologySpec()

    @spec.object_type(abstract=True)
    class BaseLedger(OntologyObject):
        __meta_extension_attrs__ = ("__voucher_delta_rules__",)
        __voucher_delta_rules__ = {"bal": ("Voucher", "ledger", "delta")}
        ledger_id: str
        bal: int = 0

    @spec.object_type(primary_key="ledger_id")
    class SubLedger(BaseLedger):
        pass

    tdef = spec.get_object_type_def("SubLedger")
    assert tdef.extensions["voucher_delta_rules"] == {"bal": ("Voucher", "ledger", "delta")}

    evolved = tdef.evolve(aggregate_root=True)
    assert evolved.extensions["voucher_delta_rules"] == {"bal": ("Voucher", "ledger", "delta")}

    derived = evolved.derive_subclass(extra_fields={"x_note": (str, "")})
    assert getattr(derived, "__voucher_delta_rules__", None) == {
        "bal": ("Voucher", "ledger", "delta")
    }
    assert derived is not SubLedger
