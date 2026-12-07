"""Synthetic archive definitions, clocks and immutable imports; no game assets."""

import copy
import hashlib
import json
from dataclasses import FrozenInstanceError

import pytest
from conftest import miniature

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import GameData, diff_data, import_data, validate_tables
from terralocal.server.gamedata.retro import RetroCatalog
from terralocal.server.gamedata.stage_selection import StageCatalog
from terralocal.server.gamedata.stage_validity import StageValidity, valid_at

RETRO_ID = "permanent_test_Player's_Archive"


def tables():
    data = miniature()
    stages = data["stage_table"]["stages"]
    for row in stages.values():
        row.update(stageType="ACTIVITY", difficulty="NORMAL", diffGroup="NONE", zoneId="event_zone",
                   mainStageId="test_1", apProtectTimes=1, practiceTicketCost=1,
                   loseGoldGain=0, loseExpGain=0, isPredefined=False, isHardPredefined=False,
                   isSkillSelectablePredefined=False, isStagePatch=False, stageDropInfo={"firstPassRewards": []})
    data["stage_table"]["stageValidInfo"] = {key: {"startTs": 10, "endTs": 20} for key in stages}
    data["activity_table"] = {"basicInfo": {"synthetic_act": {}, "synthetic_rerun": {}}}
    archived = copy.deepcopy(stages)
    for row in archived.values():
        row["zoneId"], row["apFailReturn"] = "archive_zone", row["apCost"]
    data["retro_table"] = {
        "zoneToRetro": {"archive_zone": RETRO_ID}, "stages": None, "stageList": archived,
        "stageValidInfo": {key: {"startTs": 30, "endTs": -1} for key in stages},
        "retroActList": {RETRO_ID: {"retroId": RETRO_ID, "type": "SIDESTORY",
            "linkedActId": ["synthetic_act", "synthetic_rerun"], "startTime": 30, "trailStartTime": -1,
            "index": 1, "name": "Synthetic Archive", "haveTrail": False, "customActId": None,
            "customActType": "DEFAULT", "trapDomainId": None}},
        "retroTrailList": {}, "ruleData": {}, "customData": {}, "initRetroCoin": 2,
        "retroCoinPerWeek": 3, "retroCoinMaxOfLevels": {"0": 2, "60": 3}, "retroUnlockCost": 1,
        "retroDetail": "Synthetic description", "retroPreShowTime": 60,
    }
    return data


def catalogs(data):
    retro = RetroCatalog(data["retro_table"], data["stage_table"], data["activity_table"])
    return retro, StageCatalog(data["stage_table"], retro)


def write_source(path, data):
    path.mkdir()
    for name, table in data.items():
        (path / f"{name}.json").write_text(json.dumps(table), encoding="utf-8")
    (path / "data_version.txt").write_text("synthetic-retro-v1", encoding="utf-8")


@pytest.mark.parametrize(("at", "source", "refund"), [
    (0, "stage_table", 5), (-1, "stage_table", 5),
    (9, None, None), (10, "stage_table", 5), (19, "stage_table", 5),
    (20, None, None), (29, None, None), (30, "retro_table", 6), (2**63 - 1, "retro_table", 6),
])
def test_select_exact_clock_and_full_refund(at, source, refund):
    data = tables()
    _, catalog = catalogs(data)
    result = catalog.select("test_1", at)
    if source is None:
        assert result is None
    else:
        assert result.source == source and result.data["apFailReturn"] == refund
        assert result.data["apProtectTimes"] == 1
        assert result.retro_id == (RETRO_ID if source == "retro_table" else None)
        assert result.sha256 == hashlib.sha256(result.payload).hexdigest()
    assert data["stage_table"]["stages"]["test_1"]["apFailReturn"] == 5


def test_valid_base_wins_over_already_valid_archive_and_missing_base_window():
    data = tables()
    data["retro_table"]["stageValidInfo"]["test_1"]["startTs"] = 1
    _, catalog = catalogs(data)
    assert catalog.select("test_1", 15).source == "stage_table"
    del data["stage_table"]["stageValidInfo"]["test_1"]
    _, catalog = catalogs(data)
    assert catalog.select("test_1", 100).source == "stage_table"
    assert catalog.select("not_in_base", 100) is None
    assert catalog.select(None, 100) is None and catalog.select("", 100) is None


def test_missing_optional_table_is_explicit_only_when_fallback_needed():
    catalog = StageCatalog(tables()["stage_table"])
    assert catalog.select("test_1", 15).source == "stage_table"
    with pytest.raises(DomainError) as error:
        catalog.select("test_1", 30)
    assert error.value.code == "RETRO_DATA_MISSING" and error.value.status == 503


@pytest.mark.parametrize(("window", "at", "expected"), [
    (None, 100, True), ({"startTs": -1, "endTs": 10}, 100, True),
    ({"startTs": 10, "endTs": -1}, 9, False), ({"startTs": 10, "endTs": -1}, 10, True),
    ({"startTs": 10, "endTs": 20}, 20, False), ({"startTs": 10, "endTs": 20}, 0, True),
    ({"startTs": 20, "endTs": 10}, 15, False),
])
def test_native_time_sentinels(window, at, expected):
    assert valid_at(StageValidity.parse(window), at) is expected


def test_catalog_snapshots_nested_definitions_and_rules():
    data = tables()
    retro, catalog = catalogs(data)
    definition = catalog.select("test_1", 30)
    value = definition.data
    value["stageDropInfo"]["firstPassRewards"].append({"id": "injected"})
    value["apFailReturn"] = 0
    retro.activity(RETRO_ID)["linkedActId"].append("injected")
    data["retro_table"]["stageList"]["test_1"]["apFailReturn"] = 0
    data["stage_table"]["stages"]["test_1"]["apFailReturn"] = 0
    assert definition.data["stageDropInfo"] == {"firstPassRewards": []}
    assert definition.data["apFailReturn"] == 6 and catalog.select("test_1", 15).data["apFailReturn"] == 5
    assert retro.activity(RETRO_ID)["linkedActId"] == ["synthetic_act", "synthetic_rerun"]
    assert retro.coin_rules.caps == ((0, 2), (60, 3))
    assert (retro.coin_rules.initial, retro.coin_rules.per_week, retro.coin_rules.unlock_cost) == (2, 3, 1)
    with pytest.raises(TypeError):
        retro.zones["archive_zone"] = "injected"
    with pytest.raises(FrozenInstanceError):
        definition.retro_id = "injected"


def test_training_practice_cost_sentinel_is_preserved_without_changing_flags():
    data = tables()
    row = data["retro_table"]["stageList"]["test_1"]
    row["practiceTicketCost"], row["canPractice"] = -1, False
    _, catalog = catalogs(data)
    selected = catalog.select("test_1", 30)
    assert selected.data["practiceTicketCost"] == -1 and selected.data["canPractice"] is False


@pytest.mark.parametrize(("level", "expected"), [(0, 2), (59, 2), (60, 3), (99, 3), (100, 1), (2**31 - 1, 1)])
def test_coin_cap_uses_highest_eligible_level_not_largest_cap(level, expected):
    data = tables()
    data["retro_table"]["retroCoinMaxOfLevels"] = {"100": 1, "60": 3, "0": 2}
    retro, _ = catalogs(data)
    assert retro.coin_rules.cap_for_level(level) == expected


@pytest.mark.parametrize("level", [-1, True, 60.0, "60", 2**31])
def test_coin_cap_rejects_invalid_player_level(level):
    retro, _ = catalogs(tables())
    with pytest.raises(ValueError):
        retro.coin_rules.cap_for_level(level)


@pytest.mark.parametrize(("at", "available"), [(-1, False), (0, False), (29, False), (30, True), (31, True)])
def test_archive_opening_is_separate_from_preview_and_generic_time_fallback(at, available):
    retro, _ = catalogs(tables())
    assert retro.available_at(RETRO_ID, at) is available
    assert retro.available_at("unknown_archive", at) is False
    assert retro.activity(RETRO_ID)["haveTrail"] is False


@pytest.mark.parametrize("fault", [
    "legacy_overrides", "partial_stage", "bad_cost", "excess_refund", "bad_flag", "wrong_stage_key",
    "bad_prerequisite", "bad_clear_state", "bad_main_reference", "missing_zone", "missing_retro",
    "wrong_retro_key", "missing_activity", "duplicate_activity", "missing_validity", "bad_time",
    "bad_validity_field", "bad_coin_level", "bad_coin_amount", "bad_trail_reference", "missing_activity_table",
    "unknown_practice_cost",
])
def test_bad_import_is_rejected_before_creating_cache(tmp_path, fault):
    data = tables()
    table = data["retro_table"]
    stage = table["stageList"]["test_1"]
    if fault == "legacy_overrides":
        table["stages"] = {}
    elif fault == "partial_stage":
        del stage["apFailReturn"]
    elif fault == "bad_cost":
        stage["apCost"] = True
    elif fault == "excess_refund":
        stage["apFailReturn"] = 7
    elif fault == "bad_flag":
        stage["isStoryOnly"] = 0
    elif fault == "wrong_stage_key":
        stage["stageId"] = "test_2"
    elif fault == "bad_prerequisite":
        stage["unlockCondition"] = [{"stageId": "missing", "completeState": "PASS"}]
    elif fault == "bad_clear_state":
        stage["unlockCondition"] = [{"stageId": "test_2", "completeState": True}]
    elif fault == "bad_main_reference":
        stage["mainStageId"] = "missing"
    elif fault == "missing_zone":
        stage["zoneId"] = "missing"
    elif fault == "missing_retro":
        table["zoneToRetro"]["archive_zone"] = "missing"
    elif fault == "wrong_retro_key":
        table["retroActList"][RETRO_ID]["retroId"] = "missing"
    elif fault == "missing_activity":
        table["retroActList"][RETRO_ID]["linkedActId"] = ["missing"]
    elif fault == "duplicate_activity":
        table["retroActList"][RETRO_ID]["linkedActId"] *= 2
    elif fault == "missing_validity":
        del table["stageValidInfo"]["test_1"]
    elif fault == "bad_time":
        table["stageValidInfo"]["test_1"]["endTs"] = 2**63
    elif fault == "bad_validity_field":
        table["stageValidInfo"]["test_1"]["end"] = -1
    elif fault == "bad_coin_level":
        table["retroCoinMaxOfLevels"]["01"] = 2
    elif fault == "bad_coin_amount":
        table["retroCoinPerWeek"] = -1
    elif fault == "bad_trail_reference":
        table["retroTrailList"]["missing"] = {}
    elif fault == "missing_activity_table":
        del data["activity_table"]
    elif fault == "unknown_practice_cost":
        stage["practiceTicketCost"] = -2
    write_source(tmp_path / "source", data)
    cache = tmp_path / "cache"
    with pytest.raises(ValueError):
        import_data(tmp_path / "source", cache)
    assert not cache.exists()


def test_cannot_mix_archive_with_another_base_revision():
    data = tables()
    retro, _ = catalogs(data)
    data["stage_table"]["stageValidInfo"]["test_1"]["endTs"] = 21
    with pytest.raises(ValueError, match="指纹不匹配"):
        StageCatalog(data["stage_table"], retro)


def test_new_immutable_import_diff_and_fresh_reload(tmp_path):
    data = tables()
    archive = data.pop("retro_table")
    source, cache = tmp_path / "source", tmp_path / "cache"
    write_source(source, data)
    first = import_data(source, cache)
    old_dir = cache / first["hash"]
    old_bytes = {p.name: p.read_bytes() for p in old_dir.iterdir()}
    (source / "retro_table.json").write_text(json.dumps(archive), encoding="utf-8")
    second = import_data(source, cache)
    assert first["hash"] != second["hash"] and first["version"] == second["version"]
    assert all(second["tables"][key] == value for key, value in first["tables"].items())
    assert second["counts"]["retro_table"] == 2 and second["client_verified"] is False
    assert import_data(source, cache) == second
    assert {p.name: p.read_bytes() for p in old_dir.iterdir()} == old_bytes
    old, new = GameData(old_dir), GameData(cache / second["hash"])
    differences = diff_data(old, new)
    assert differences["retro_table"]["added"] == ["test_1", "test_2"]
    assert all(not row["added"] and not row["removed"] and not row["changed"]
               for key, row in differences.items() if key != "retro_table")
    assert new.select_stage("test_1", 30).data["apFailReturn"] == 6
    assert new.stage("test_1")["apFailReturn"] == 5
    assert new.retro.activity(RETRO_ID)["retroId"] == RETRO_ID
    archive["stageValidInfo"]["test_1"]["startTs"] = 40
    (source / "retro_table.json").write_text(json.dumps(archive), encoding="utf-8")
    third = import_data(source, cache)
    later = GameData(cache / third["hash"])
    changed = diff_data(new, later)["retro_table"]
    assert changed["metadata_changed"] == ["stageValidInfo"]
    assert not changed["added"] and not changed["removed"] and not changed["changed"]
    assert new.select_stage("test_1", 35).source == "retro_table" and later.select_stage("test_1", 35) is None
    with pytest.raises(DomainError) as error:
        _ = old.retro
    assert error.value.code == "GAMEDATA_MISSING"
    # Verification must read disk even after the immutable selected view loaded.
    (new.directory / "retro_table.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="校验失败"):
        new.verify()


@pytest.mark.parametrize("at", [True, 1.0, "30", 2**63, -(2**63) - 1])
def test_invalid_server_clock_rejected(at):
    _, catalog = catalogs(tables())
    with pytest.raises(ValueError):
        catalog.select("test_1", at)


def test_base_time_definition_is_validated_with_optional_archive():
    data = tables()
    data["stage_table"]["stageValidInfo"]["missing"] = {"startTs": 1, "endTs": -1}
    with pytest.raises(ValueError, match="有效期引用"):
        validate_tables(data)
