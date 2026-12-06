"""Versioned patch characters must retain their owner and every prerequisite."""

import json
import shutil
from copy import deepcopy

import pytest
from test_module_catalog import tables, write_tables

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata import GameData, import_data
from terralocal.server.gamedata.repository import fingerprint, validate_tables

BASE = "char_synthetic"
PATCH = "char_synthetic_patch"


def patch_tables():
    value = tables()
    character = deepcopy(value["character_table"][BASE])
    value["char_patch_table"] = {
        "infos": {BASE: {"tmplIds": [BASE, PATCH], "default": BASE}},
        "patchChars": {PATCH: character},
        "unlockConds": {PATCH: {"conds": [
            {"stageId": "test_1", "completeState": "PASS", "unlockTs": 19},
            {"stageId": "test_2", "completeState": "COMPLETE", "unlockTs": 29}]}},
        "patchDetailInfoList": {
            BASE: {"patchId": BASE, "sortId": 0, "transSortId": 1, "infoParam": "Base"},
            PATCH: {"patchId": PATCH, "sortId": 1, "transSortId": 0, "infoParam": "Patch"}},
    }
    return value


def test_patch_prerequisite_import_rejects_unknown_stage(tmp_path):
    value = patch_tables()
    value["char_patch_table"]["unlockConds"][PATCH]["conds"][0]["stageId"] = "missing-stage"
    source = tmp_path / "source"
    write_tables(source, value)
    with pytest.raises(ValueError, match="形态"):
        import_data(source, tmp_path / "cache")
    assert not (tmp_path / "cache").exists()


def test_patch_catalog_keeps_ownership_prerequisites_and_base_roster(tmp_path):
    value = patch_tables()
    value["character_table"][BASE]["profession"] = "CASTER"
    value["char_patch_table"]["patchChars"][PATCH]["profession"] = "MEDIC"
    source = tmp_path / "source"
    write_tables(source, value)
    manifest = import_data(source, tmp_path / "cache")
    data = GameData(tmp_path / "cache" / manifest["hash"], expected_hash=manifest["hash"])
    data.verify()
    catalog = data.character_patches
    group = catalog.groups[BASE]
    assert data.character_profession(BASE, None) == "CASTER"
    assert data.character_profession(BASE, BASE) == "CASTER"
    assert data.character_profession(BASE, PATCH) == "MEDIC"
    with pytest.raises(DomainError) as foreign:
        data.character_profession("char_other_owner", PATCH)
    assert foreign.value.code == "UNKNOWN_CHARACTER_TEMPLATE"
    mutable_copy = data.character_template(BASE, PATCH)
    mutable_copy["profession"] = "SNIPER"
    assert data.character_profession(BASE, PATCH) == "MEDIC"
    assert group.templates == (BASE, PATCH) and group.default == BASE
    assert catalog.owners[PATCH] == BASE
    assert [(r.stage_id, r.required_stars, r.unlock_at) for r in catalog.conditions[PATCH]] == [
        ("test_1", 1, 19), ("test_2", 3, 29)]
    assert catalog.details[PATCH].trans_sort_id == 0
    assert data.character_template(BASE, PATCH) == value["char_patch_table"]["patchChars"][PATCH]
    assert data.character_template(BASE, BASE) == data.character(BASE)
    assert data.character_template(BASE, None) == data.character(BASE)
    assert PATCH not in data.characters
    with pytest.raises(DomainError, match="干员"):
        data.character(PATCH)
    with pytest.raises(ValueError, match="形态"):
        catalog.character(BASE, "unknown-patch")
    first = catalog.character(BASE, PATCH)
    first["phases"][0]["maxLevel"] = 999
    assert catalog.character(BASE, PATCH)["phases"][0]["maxLevel"] != 999
    value["char_patch_table"]["patchChars"][PATCH]["phases"][0]["maxLevel"] = 998
    assert catalog.character(BASE, PATCH)["phases"][0]["maxLevel"] != 998
    with pytest.raises(TypeError):
        catalog.owners[PATCH] = "other"


@pytest.mark.parametrize("damage", [
    "missing-section", "invalid-owner", "default-outside-group", "repeated-member", "missing-base",
    "unknown-member", "orphan-patch", "base-shadow", "orphan-condition", "missing-condition",
    "empty-condition", "missing-time", "bool-time", "negative-time", "unknown-rule-field",
    "unknown-clear-state", "missing-details", "wrong-detail-id", "bool-sort", "unknown-skill",
    "invalid-phase", "unknown-evolve-item", "negative-evolve-count", "skill-id-list",
    "unknown-skill-cost", "unknown-master-cost", "bool-evolve-count",
])
def test_patch_catalog_rejects_dangling_or_uninterpreted_rules(damage):
    value = patch_tables()
    table = value["char_patch_table"]
    if damage == "missing-section":
        table.pop("unlockConds")
    elif damage == "invalid-owner":
        table["infos"]["missing-owner"] = table["infos"].pop(BASE)
    elif damage == "default-outside-group":
        table["infos"][BASE]["default"] = "missing"
    elif damage == "repeated-member":
        table["infos"][BASE]["tmplIds"].append(PATCH)
    elif damage == "missing-base":
        table["infos"][BASE]["tmplIds"].remove(BASE)
    elif damage == "unknown-member":
        table["infos"][BASE]["tmplIds"].append("missing")
    elif damage == "orphan-patch":
        table["patchChars"]["char_orphan"] = deepcopy(table["patchChars"][PATCH])
    elif damage == "base-shadow":
        table["patchChars"][BASE] = deepcopy(table["patchChars"][PATCH])
    elif damage == "orphan-condition":
        table["unlockConds"]["missing"] = table["unlockConds"][PATCH]
    elif damage == "missing-condition":
        table["unlockConds"].pop(PATCH)
    elif damage == "empty-condition":
        table["unlockConds"][PATCH]["conds"] = []
    elif damage == "missing-time":
        table["unlockConds"][PATCH]["conds"][0].pop("unlockTs")
    elif damage == "bool-time":
        table["unlockConds"][PATCH]["conds"][0]["unlockTs"] = True
    elif damage == "negative-time":
        table["unlockConds"][PATCH]["conds"][0]["unlockTs"] = -1
    elif damage == "unknown-rule-field":
        table["unlockConds"][PATCH]["conds"][0]["or"] = True
    elif damage == "unknown-clear-state":
        table["unlockConds"][PATCH]["conds"][0]["completeState"] = "UNKNOWN"
    elif damage == "missing-details":
        table["patchDetailInfoList"].pop(PATCH)
    elif damage == "wrong-detail-id":
        table["patchDetailInfoList"][PATCH]["patchId"] = BASE
    elif damage == "bool-sort":
        table["patchDetailInfoList"][PATCH]["sortId"] = True
    elif damage == "unknown-skill":
        table["patchChars"][PATCH]["skills"][0]["skillId"] = "unknown"
    elif damage == "invalid-phase":
        table["patchChars"][PATCH]["phases"][0]["maxLevel"] = True
    elif damage == "unknown-evolve-item":
        table["patchChars"][PATCH]["phases"][0]["evolveCost"] = [{"id": "missing", "count": 1}]
    elif damage == "negative-evolve-count":
        table["patchChars"][PATCH]["phases"][0]["evolveCost"] = [{"id": "4001", "count": -1}]
    elif damage == "skill-id-list":
        table["patchChars"][PATCH]["skills"][0]["skillId"] = []
    elif damage == "unknown-skill-cost":
        table["patchChars"][PATCH]["allSkillLvlup"] = [{"lvlUpCost": [{"id": "unknown", "count": 1}]}]
    elif damage == "unknown-master-cost":
        table["patchChars"][PATCH]["skills"][0]["levelUpCostCond"] = [{"levelUpCost": [{"id": "unknown", "count": 1}]}]
    else:
        table["patchChars"][PATCH]["phases"][0]["evolveCost"] = [{"id": "4001", "count": True}]
    with pytest.raises(ValueError, match="形态"):
        validate_tables(value)


def test_patch_module_owner_is_checked_when_patch_catalog_present():
    value = patch_tables()
    module = value["uniequip_table"]["equipDict"]["module_owned"]
    module.update(tmplId=PATCH)
    value["uniequip_table"]["charEquip"] = {BASE: ["module_initial"], PATCH: ["module_owned"]}
    # The authored mission's owner must follow this explicitly declared template.
    value["uniequip_table"]["missionList"]["module_mission"]["paramList"][-1] = PATCH
    validate_tables(value)
    module["tmplId"] = "unknown-patch"
    value["uniequip_table"]["charEquip"]["unknown-patch"] = value["uniequip_table"]["charEquip"].pop(PATCH)
    with pytest.raises(ValueError, match="形态"):
        validate_tables(value)


def test_failed_patch_import_preserves_previous_cache(tmp_path):
    source = tmp_path / "source"
    write_tables(source, tables())
    manifest = import_data(source, tmp_path / "cache")
    before = {str(p.relative_to(tmp_path / "cache")): p.read_bytes() for p in (tmp_path / "cache").rglob("*") if p.is_file()}
    value = patch_tables()
    value["char_patch_table"]["infos"][BASE]["default"] = "unknown"
    bad = tmp_path / "bad"
    write_tables(bad, value)
    with pytest.raises(ValueError, match="形态"):
        import_data(bad, tmp_path / "cache")
    assert {str(p.relative_to(tmp_path / "cache")): p.read_bytes() for p in (tmp_path / "cache").rglob("*") if p.is_file()} == before
    data = GameData(tmp_path / "cache" / manifest["hash"])
    assert data.character_template(BASE, None) == data.character(BASE)
    with pytest.raises(DomainError) as error:
        data.character_template(BASE, PATCH)
    assert error.value.code == "GAMEDATA_MISSING"


@pytest.mark.parametrize("damage", ["stage", "skill", "module-owner"])
def test_verify_rejects_rehashed_invalid_patch_rules(tmp_path, damage):
    value = patch_tables()
    source = tmp_path / "source"
    write_tables(source, value)
    cache = tmp_path / "cache"
    manifest = import_data(source, cache)
    if damage == "stage":
        table_name = "char_patch_table"
        value[table_name]["unlockConds"][PATCH]["conds"][0]["stageId"] = "unknown"
    elif damage == "skill":
        table_name = "char_patch_table"
        value[table_name]["patchChars"][PATCH]["skills"][0]["skillId"] = "unknown"
    else:
        table_name = "uniequip_table"
        value[table_name]["equipDict"]["module_owned"]["tmplId"] = "unknown"
    changed = deepcopy(manifest)
    changed["tables"][table_name] = fingerprint(value[table_name])
    changed["hash"] = fingerprint({key: changed[key] for key in ("adapter", "version", "tables")})
    destination = cache / changed["hash"]
    shutil.copytree(cache / manifest["hash"], destination)
    (destination / (table_name + ".json")).write_text(json.dumps(value[table_name]), encoding="utf8")
    (destination / "manifest.json").write_text(json.dumps(changed), encoding="utf8")
    with pytest.raises(ValueError, match="形态"):
        GameData(destination, expected_hash=changed["hash"]).verify()
