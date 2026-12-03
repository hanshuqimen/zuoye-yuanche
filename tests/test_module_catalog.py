"""Owned module data: foreign references, immutable costs and failed imports."""

import json
from dataclasses import FrozenInstanceError

import pytest
from conftest import miniature

from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.repository import GameData, validate_tables


def module_table():
    return {"charEquip": {"char_synthetic": ["module_initial", "module_owned"]},
            "equipDict": {
                "module_initial": definition("module_initial", category="INITIAL"),
                "module_owned": definition("module_owned", costs={
                    "1": [{"id": "4001", "count": 5, "type": "GOLD"}],
                    "2": [{"id": "4001", "count": 7, "type": "GOLD"}]}),
            },
            "missionList": {"module_mission": {"uniEquipMissionId": "module_mission",
                "uniEquipId": "module_owned", "template": "EquipmentSkillCastStage",
                "paramList": ["3", "test_1", "skill", "2", "char_synthetic"],
                "desc": "Authored stage and skill condition", "jumpStageId": "test_1",
                "uniEquipMissionSort": 2}}}


def definition(ident, *, category="ADVANCED", costs=None):
    return {"uniEquipId": ident, "charId": "char_synthetic", "tmplId": None,
            "type": category, "isSpecialEquip": False, "hasUnlockMission": ident == "module_owned",
            "missionList": ["module_mission"] if ident == "module_owned" else [],
            "itemCost": costs, "unlockFavors": {"1": 0, "2": 42} if costs is not None else None,
            "showEvolvePhase": "PHASE_2", "showLevel": 1,
            "unlockEvolvePhase": "PHASE_0" if category == "INITIAL" else "PHASE_2",
            "unlockLevel": 0 if category == "INITIAL" else 50,
            "uniEquipGetTime": 1_700_000_000, "uniEquipShowEnd": -62_135_625_600}


def tables():
    result = miniature()
    result["uniequip_table"] = module_table()
    return result


def write_tables(folder, value):
    folder.mkdir()
    for name, content in value.items():
        (folder / (name + ".json")).write_text(json.dumps(content), encoding="utf8")


def test_import_rejects_orphan_module_and_preserves_existing_cache(tmp_path):
    cache = tmp_path / "cache"
    source = tmp_path / "good"
    write_tables(source, miniature())
    manifest = import_data(source, cache)
    before = {str(path.relative_to(cache)): path.read_bytes() for path in cache.rglob("*") if path.is_file()}
    broken = tables()
    broken["uniequip_table"]["equipDict"]["module_owned"]["itemCost"]["1"][0]["id"] = "missing_module_item"
    other = tmp_path / "bad"
    write_tables(other, broken)
    with pytest.raises(ValueError, match="模组"):
        import_data(other, cache)
    assert {str(path.relative_to(cache)): path.read_bytes() for path in cache.rglob("*") if path.is_file()} == before
    GameData(cache / manifest["hash"], expected_hash=manifest["hash"]).verify()


def test_catalog_keeps_declared_costs_signed_times_and_no_free_fallback():
    from terralocal.server.gamedata.modules import ModuleCatalog, ModuleRuleUnavailable

    value = tables()
    catalog = ModuleCatalog(value["uniequip_table"], value["character_table"], value["item_table"]["items"])
    entry = catalog.modules["module_owned"]
    assert catalog.by_character["char_synthetic"] == ("module_initial", "module_owned")
    assert entry.cost_for(1)[0].item_id == "4001" and entry.cost_for(1)[0].count == 5
    assert entry.favor_for(1) == 0 and entry.favor_for(2) == 42
    assert entry.show_end == -62_135_625_600
    value["uniequip_table"]["equipDict"]["module_owned"]["itemCost"]["1"][0]["count"] = 999
    assert entry.cost_for(1)[0].count == 5
    with pytest.raises(TypeError):
        entry.costs[1] = ()
    with pytest.raises(TypeError):
        catalog.modules["unowned"] = entry
    with pytest.raises(FrozenInstanceError):
        catalog.modules = {}
    with pytest.raises(ModuleRuleUnavailable):
        catalog.modules["module_initial"].cost_for(1)
    with pytest.raises(ModuleRuleUnavailable):
        entry.cost_for(3)
    with pytest.raises(ModuleRuleUnavailable):
        entry.favor_for(3)
    with pytest.raises(ValueError):
        entry.cost_for(True)


@pytest.mark.parametrize("change", [
    "foreign-character", "unknown-index", "duplicate-index", "unindexed-module",
    "unknown-mission", "mission-other-module", "false-cost-count", "negative-cost",
    "unknown-cost-item", "wrong-cost-kind", "unsupported-cost-level", "bad-favor",
    "bad-phase", "boolean-timestamp", "wrong-module-id", "unknown-template",
    "object-phase", "object-category", "object-mission-module",
])
def test_bad_module_sources_fail_import_validation(change):
    value = tables()
    table = value["uniequip_table"]
    entry = table["equipDict"]["module_owned"]
    cost = entry["itemCost"]["1"][0]
    if change == "foreign-character":
        entry["charId"] = "char_missing"
    elif change == "unknown-index":
        table["charEquip"]["char_synthetic"].append("module_missing")
    elif change == "duplicate-index":
        table["charEquip"]["char_synthetic"].append("module_owned")
    elif change == "unindexed-module":
        table["charEquip"]["char_synthetic"].remove("module_owned")
    elif change == "unknown-mission":
        entry["missionList"] = ["mission_missing"]
    elif change == "mission-other-module":
        table["missionList"]["module_mission"]["uniEquipId"] = "module_initial"
    elif change == "false-cost-count":
        cost["count"] = True
    elif change == "negative-cost":
        cost["count"] = -1
    elif change == "unknown-cost-item":
        cost["id"] = "item_missing"
    elif change == "wrong-cost-kind":
        cost["type"] = "MATERIAL"
    elif change == "unsupported-cost-level":
        entry["itemCost"]["4"] = []
    elif change == "bad-favor":
        entry["unlockFavors"]["1"] = False
    elif change == "bad-phase":
        entry["unlockEvolvePhase"] = "PHASE_UNKNOWN"
    elif change == "boolean-timestamp":
        entry["uniEquipGetTime"] = True
    elif change == "wrong-module-id":
        entry["uniEquipId"] = "different"
    elif change == "unknown-template":
        entry["tmplId"] = "char_missing"
    elif change == "object-phase":
        entry["unlockEvolvePhase"] = {}
    elif change == "object-category":
        entry["type"] = []
    elif change == "object-mission-module":
        table["missionList"]["module_mission"]["uniEquipId"] = {}
    with pytest.raises(ValueError, match="模组"):
        validate_tables(value)


def test_template_index_uses_declared_template_not_character_primary_key(tmp_path):
    value = tables()
    module = value["uniequip_table"]["equipDict"]["module_owned"]
    module["tmplId"] = "template_synthetic"
    value["uniequip_table"]["missionList"]["module_mission"]["paramList"][-1] = "template_synthetic"
    value["uniequip_table"]["charEquip"] = {
        "char_synthetic": ["module_initial"], "template_synthetic": ["module_owned"]}
    source = tmp_path / "source"
    write_tables(source, value)
    manifest = import_data(source, tmp_path / "cache")
    data = GameData(tmp_path / "cache" / manifest["hash"], expected_hash=manifest["hash"])
    data.verify()
    assert data.modules.by_character["char_synthetic"] == ("module_initial",)
    assert data.modules.by_character["template_synthetic"] == ("module_owned",)
    assert data.modules.modules["module_owned"].char_id == "char_synthetic"
    assert data.modules.modules["module_owned"].template_id == "template_synthetic"
    assert data.modules is data.modules
