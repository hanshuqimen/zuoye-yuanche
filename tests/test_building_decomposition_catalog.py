"""Decomposition has its own versioned inputs without rewriting existing catalogs."""

import copy
from dataclasses import FrozenInstanceError

import pytest
from decomposition_fixture import PARTS, A, B, C, tables
from workshop_fixture import tables as old_tables

from terralocal.server.gamedata.building_decomposition import DecompositionCatalog, validate_table
from terralocal.server.gamedata.building_diy import DiyCatalog
from terralocal.server.gamedata.building_workshop import WorkshopCatalog


def source(values):
    return DecompositionCatalog(values["building_data"], values["item_table"]["items"], data_hash="authored-furniture")


def test_payout_and_eligibility_are_exact_furniture_fields_and_catalog_is_immutable():
    values = tables()
    catalog = source(values)
    assert catalog.recipe(A).product_count == 7 and catalog.recipe(C).product_count == 198
    assert catalog.recipe(A).supported and not catalog.recipe(B).allowed
    values["building_data"]["customData"]["furnitures"][A]["processedProductCount"] = 999
    definition = catalog.definition()
    definition["furnitures"][A]["processedProductCount"] = 1
    assert catalog.recipe(A).product_count == 7
    assert catalog.definition()["furnitures"][A]["processedProductCount"] == 7
    with pytest.raises(TypeError):
        catalog.recipes[A] = catalog.recipe(C)
    with pytest.raises(FrozenInstanceError):
        catalog.recipe(A).product_count = 123
    assert source(values).hash != catalog.hash


def test_legacy_optional_inputs_and_old_physical_and_material_catalog_identities_stay_unchanged():
    old = old_tables()
    assert validate_table(old["building_data"], old["item_table"]["items"]) is None
    new = tables()
    assert DiyCatalog(old["building_data"], data_hash="same").hash == DiyCatalog(new["building_data"], data_hash="same").hash
    args = (old["item_table"]["items"], old["stage_table"]["stages"])
    assert WorkshopCatalog(old["building_data"], *args, data_hash="same").hash == WorkshopCatalog(new["building_data"], *args, data_hash="same").hash


@pytest.mark.parametrize("field,value", [
    ("canBeDestroy", 1), ("canBeDestroy", "true"),
    ("processedProductCount", True), ("processedProductCount", -1),
    ("processedProductCount", 2_147_483_648), ("processedProductCount", 7.0),
    ("processedByProductPercentage", True), ("processedByProductPercentage", -1),
    ("processedByProductGroup", {}), ("processedProductId", "unknown"),
    ("processedProductId", "4001"), ("id", C), ("futureGoldCost", 10),
])
def test_malformed_types_references_and_new_unknown_rules_fail_closed(field, value):
    values = tables()
    values["building_data"]["customData"]["furnitures"][A][field] = value
    with pytest.raises(ValueError):
        source(values)


def test_mixed_partial_declarations_and_conflicting_item_storage_are_rejected():
    values = tables()
    del values["building_data"]["customData"]["furnitures"][B]["processedProductCount"]
    with pytest.raises(ValueError):
        source(values)
    values = tables()
    values["item_table"]["items"][A] = {"itemId": A, "itemType": "MATERIAL"}
    with pytest.raises(ValueError):
        source(values)


@pytest.mark.parametrize("change", [
    {"processedProductCount": 0}, {"processedByProductPercentage": 1},
    {"processedByProductGroup": [{"itemId": PARTS, "itemCount": 1, "weight": 1}]},
])
def test_future_declared_outcomes_are_preserved_but_not_silently_implemented(change):
    values = tables()
    values["building_data"]["customData"]["furnitures"][A].update(copy.deepcopy(change))
    catalog = source(values)
    assert catalog.recipe(A).allowed and not catalog.recipe(A).supported
    assert all(catalog.definition()["furnitures"][A][key] == value for key, value in change.items())
