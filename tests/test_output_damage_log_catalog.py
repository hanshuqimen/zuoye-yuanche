"""Optional log data must match actual mission actors; display flags do not bind it."""

from copy import deepcopy
from dataclasses import FrozenInstanceError

import pytest
from test_module_catalog import tables, write_tables

from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.output_damage_logs import OutputDamageLogs
from terralocal.server.gamedata.repository import GameData, validate_tables

OWNER, TOKEN = "char_synthetic", "token_synthetic"


def log_row(actor):
    return {"description": None, "sourceId": actor, "sourceMode": None, "enemyId": None,
            "enemyApplyWay": None, "projectileName": None, "abilityName": None, "enemyLevelType": None,
            "enemyTag": None, "logAlias": None}


def authored():
    value = tables()
    value["character_table"][TOKEN] = {"name": "Authored QA token"}
    value["character_table"][OWNER]["displayTokenDict"] = None
    value["extra_battlelog_table"] = {"OUTPUT_DAMAGE_TOTAL": {"data": [log_row(OWNER), log_row(TOKEN)]}}
    value["uniequip_table"]["missionList"]["module_mission"].update(
        template="EquipmentDamageTotalWithToken", paramList=[OWNER + ";" + TOKEN, "150000", OWNER], jumpStageId=None)
    return value


def test_import_hashes_the_optional_table_and_preserves_old_version(tmp_path):
    value = authored()
    old = deepcopy(value)
    del old["extra_battlelog_table"]
    source, other, cache = tmp_path / "old", tmp_path / "new", tmp_path / "cache"
    write_tables(source, old)
    before = import_data(source, cache)
    held = {p.name: p.read_bytes() for p in (cache / before["hash"]).iterdir() if p.is_file()}
    write_tables(other, value)
    after = import_data(other, cache)
    assert after["hash"] != before["hash"] and "extra_battlelog_table" not in before["tables"]
    data = GameData(cache / after["hash"])
    data.verify()
    assert data.output_damage_logs.keys_for((OWNER, TOKEN)) == (
        "OUTPUT_DAMAGE_TOTAL," + OWNER, "OUTPUT_DAMAGE_TOTAL," + TOKEN)
    assert held == {p.name: p.read_bytes() for p in (cache / before["hash"]).iterdir() if p.is_file()}


def test_catalog_is_immutable_and_does_not_use_display_token_flag():
    value = authored()
    logs = OutputDamageLogs(value["extra_battlelog_table"], value["character_table"])
    value["extra_battlelog_table"]["OUTPUT_DAMAGE_TOTAL"]["data"][0]["sourceId"] = "changed"
    assert logs.keys_for((OWNER, TOKEN))[0] == "OUTPUT_DAMAGE_TOTAL," + OWNER
    with pytest.raises(TypeError):
        logs.keys_by_actor[OWNER] = "wrong"
    with pytest.raises(FrozenInstanceError):
        logs.keys_by_actor = {}


@pytest.mark.parametrize("corruption", ["missing-category", "bad-list", "unknown-field", "duplicate", "unknown-actor",
    "alias", "mode", "enemy", "tags", "description", "missing-token"])
def test_bad_or_unsupported_configuration_fails_import_without_touching_cache(tmp_path, corruption):
    value = authored()
    source, other, cache = tmp_path / "good", tmp_path / "bad", tmp_path / "cache"
    write_tables(source, value)
    manifest = import_data(source, cache)
    held = {str(p.relative_to(cache)): p.read_bytes() for p in cache.rglob("*") if p.is_file()}
    category = value["extra_battlelog_table"]["OUTPUT_DAMAGE_TOTAL"]
    rows = category["data"]
    if corruption == "missing-category":
        value["extra_battlelog_table"] = {}
    elif corruption == "bad-list":
        category["data"] = {}
    elif corruption == "unknown-field":
        rows[0]["future"] = True
    elif corruption == "duplicate":
        rows.append(deepcopy(rows[0]))
    elif corruption == "unknown-actor":
        rows[0]["sourceId"] = "char_unowned"
    elif corruption == "alias":
        rows[0]["logAlias"] = "unverified"
    elif corruption == "mode":
        rows[0]["sourceMode"] = "1"
    elif corruption == "enemy":
        rows[0]["enemyId"] = "enemy_synthetic"
    elif corruption == "tags":
        rows[0]["enemyTag"] = []
    elif corruption == "description":
        rows[0]["description"] = True
    else:
        rows.pop()
    write_tables(other, value)
    with pytest.raises(ValueError):
        import_data(other, cache)
    assert held == {str(p.relative_to(cache)): p.read_bytes() for p in cache.rglob("*") if p.is_file()}
    GameData(cache / manifest["hash"]).verify()


@pytest.mark.parametrize("actors", [(OWNER, OWNER), ("char_missing",), (), [OWNER], (True,)])
def test_selector_must_be_complete_and_unambiguous(actors):
    value = authored()
    logs = OutputDamageLogs(value["extra_battlelog_table"], value["character_table"])
    with pytest.raises(ValueError):
        logs.keys_for(actors)


def test_optional_table_is_not_required_for_legacy_imports():
    value = authored()
    del value["extra_battlelog_table"]
    assert "extra_battlelog_table" not in validate_tables(value)
