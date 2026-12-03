"""Authored mission parameters exercise targets, references and import rollback."""

import copy
from dataclasses import FrozenInstanceError

import pytest
from test_module_catalog import tables, write_tables

from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.module_missions import ModuleMissionCatalog
from terralocal.server.gamedata.modules import ModuleCatalog
from terralocal.server.gamedata.repository import GameData, validate_tables


def mission_tables():
    value = tables()
    value["uniequip_table"]["missionList"]["module_mission"].update({
        "template": "EquipmentSkillCastStage", "desc": "Authored stage and skill requirement",
        "paramList": ["3", "test_1", "skill", "2", "char_synthetic"],
        "jumpStageId": "test_1", "uniEquipMissionSort": 2,
    })
    return value


def test_invalid_mission_threshold_is_rejected_during_table_validation():
    value = mission_tables()
    value["uniequip_table"]["missionList"]["module_mission"]["paramList"][3] = "not-a-count"
    with pytest.raises(ValueError, match="模组任务"):
        validate_tables(value)


def parse(value):
    table = value["uniequip_table"]
    modules = ModuleCatalog(table, value["character_table"], value["item_table"]["items"])
    return ModuleMissionCatalog(table, modules, value["stage_table"]["stages"], value["skill_table"])


def test_one_specified_clear_is_not_its_star_rank_or_skill_threshold():
    result = parse(mission_tables()).missions["module_mission"]
    assert result.target == 1 and result.values["stars"] == 3 and result.values["threshold"] == 2
    assert result.owner_id == "char_synthetic" and result.values["skill"] == ("skill",)


@pytest.mark.parametrize("template,parameters,target", [
    ("EquipmentEventTotal", ["char_synthetic", "SIMPLE,char_synthetic,authored", "123"], 123),
    ("EquipmentSkillCast", ["char_synthetic", "skill", "17", "char_synthetic"], 17),
    ("EquipmentDamageTotal", ["char_synthetic", "150000", "0"], 150000),
    ("EquipmentSkillCastBattle", ["5", "skill", "8", "char_synthetic"], 5),
    ("EquipmentDeployTotal", ["9", "token_a;token_b", "char_synthetic"], 9),
    ("EquipmentCharKilled", ["char_synthetic;token_a", "27", "char_synthetic"], 27),
    ("EquipmentBattleCharKilled", ["5", "char_synthetic,token_a", "7"], 5),
])
def test_each_count_target_comes_from_its_own_parameter(template, parameters, target):
    value = mission_tables()
    row = value["uniequip_table"]["missionList"]["module_mission"]
    row.update(template=template, paramList=parameters, jumpStageId=None)
    result = parse(value).missions["module_mission"]
    assert result.target == target and result.owner_id == "char_synthetic"


def test_shared_and_multiple_skill_selectors_are_preserved_separately():
    value = mission_tables()
    value["skill_table"]["skill[2]"] = {}
    value["uniequip_table"]["missionList"]["module_mission"]["paramList"][2] = "skill;skill[2]"
    result = parse(value).missions["module_mission"]
    assert result.values["skill"] == ("skill", "skill[2]")
    assert result.parameters[2] == "skill;skill[2]"


def test_comma_kill_group_does_not_replace_the_modules_owner_identity():
    value = mission_tables()
    value["uniequip_table"]["missionList"]["module_mission"].update(
        template="EquipmentBattleCharKilled", paramList=["5", "char_synthetic,token_a", "7"], jumpStageId=None)
    result = parse(value).missions["module_mission"]
    assert result.owner_id == "char_synthetic"
    assert result.values["killed_actors"] == ("char_synthetic", "token_a")


def test_catalog_is_immutable_and_does_not_retain_mutable_source_parameters():
    value = mission_tables()
    catalog = parse(value)
    entry = catalog.missions["module_mission"]
    value["uniequip_table"]["missionList"]["module_mission"]["paramList"][3] = "999"
    assert entry.values["threshold"] == 2 and entry.parameters[3] == "2"
    with pytest.raises(TypeError):
        entry.values["threshold"] = 99
    with pytest.raises(FrozenInstanceError):
        entry.target = 99
    with pytest.raises(TypeError):
        catalog.missions["another"] = entry


@pytest.mark.parametrize("kind", [
    "arity", "bool-parameter", "leading-zero", "negative", "zero-threshold", "rank-one",
    "unknown-skill", "mixed-unknown-skill", "empty-group", "duplicate-group", "bad-bracket",
    "other-owner", "unknown-template", "jump-conflict", "stage-missing", "description", "sort-bool",
    "unreferenced", "duplicate-ref", "false-mission-flag",
])
def test_invalid_mission_parameters_or_links_never_form_a_catalog(kind):
    value = mission_tables()
    table = value["uniequip_table"]
    row = table["missionList"]["module_mission"]
    params = row["paramList"]
    if kind == "arity":
        params.pop()
    elif kind == "bool-parameter":
        params[3] = True
    elif kind == "leading-zero":
        params[3] = "02"
    elif kind == "negative":
        params[3] = "-2"
    elif kind == "zero-threshold":
        params[3] = "0"
    elif kind == "rank-one":
        params[0] = "1"
    elif kind == "unknown-skill":
        params[2] = "missing_skill"
    elif kind == "mixed-unknown-skill":
        params[2] = "skill;missing_skill"
    elif kind == "empty-group":
        params[2] = "skill;"
    elif kind == "duplicate-group":
        params[2] = "skill;skill"
    elif kind == "bad-bracket":
        params[2] = "skill[2]suffix"
    elif kind == "other-owner":
        params[4] = "other_character"
    elif kind == "unknown-template":
        row["template"] = "UnboundFutureTemplate"
    elif kind == "jump-conflict":
        row["jumpStageId"] = "test_2"
    elif kind == "stage-missing":
        params[1] = row["jumpStageId"] = "missing_stage"
    elif kind == "description":
        row["desc"] = None
    elif kind == "sort-bool":
        row["uniEquipMissionSort"] = True
    elif kind == "unreferenced":
        orphan = copy.deepcopy(row)
        orphan["uniEquipMissionId"] = "orphan"
        table["missionList"]["orphan"] = orphan
    elif kind == "duplicate-ref":
        table["equipDict"]["module_owned"]["missionList"].append("module_mission")
    else:
        table["equipDict"]["module_owned"]["hasUnlockMission"] = False
    with pytest.raises(ValueError, match="模组任务"):
        parse(value)


def test_failed_mission_import_preserves_the_prior_cache_and_cold_catalog(tmp_path):
    source, cache = tmp_path / "good", tmp_path / "cache"
    value = mission_tables()
    write_tables(source, value)
    manifest = import_data(source, cache)
    before = {str(p.relative_to(cache)): p.read_bytes() for p in cache.rglob("*") if p.is_file()}
    value["uniequip_table"]["missionList"]["module_mission"]["paramList"][3] = "bad"
    broken = tmp_path / "bad"
    write_tables(broken, value)
    with pytest.raises(ValueError, match="模组任务"):
        import_data(broken, cache)
    assert {str(p.relative_to(cache)): p.read_bytes() for p in cache.rglob("*") if p.is_file()} == before
    data = GameData(cache / manifest["hash"], expected_hash=manifest["hash"])
    assert data.module_missions.missions["module_mission"].target == 1
