"""Explicit owned pry policies; independent progress, fees and atomic rewards."""

import copy
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import miniature
from fastapi.testclient import TestClient
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, body, login
from test_retro_wallet import rows

from terralocal.config import Settings
from terralocal.server.domain import accounts, battle_rules
from terralocal.server.gamedata import battle_rules as profile
from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.difficulty_groups import request_mask, resolve
from terralocal.server.gamedata.drops import DefinitionDropCatalog, write_catalog
from terralocal.server.gamedata.repository import canonical, fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime

EASY, NORMAL, TOUGH = "env_e", "env_n", "env_t"


@pytest.fixture
def environments(tmp_path, monkeypatch, request):
    tables = miniature()
    for stage in tables["stage_table"]["stages"].values():
        stage.update(stageType="MAIN", difficulty="NORMAL", diffGroup="NONE", isPredefined=False)
    base = copy.deepcopy(tables["stage_table"]["stages"]["test_1"])
    stages = tables["stage_table"]["stages"]
    for ident, diff, cost, material in ((EASY, "EASY", 0, None), (NORMAL, "NORMAL", 6, "material"),
                                        (TOUGH, "TOUGH", 8, "book")):
        displayed = ([{"id": "material", "type": "MATERIAL", "dropType": "COMPLETE", "occPercent": "ALWAYS"},
                      {"id": "4001", "type": "GOLD", "dropType": "COMPLETE", "occPercent": "ALWAYS"}] if material is None
                     else [{"id": material, "type": "MATERIAL", "dropType": "NORMAL", "occPercent": "ALWAYS"},
                           {"id": "4002", "type": "DIAMOND", "dropType": "COMPLETE", "occPercent": "ALWAYS"}])
        stages[ident] = {**base, "stageId": ident, "mainStageId": ident, "diffGroup": diff,
                         "levelId": "Synthetic/" + ident, "apCost": cost, "apFailReturn": cost,
                         "isHardPredefined": False, "isStagePatch": False, "apProtectTimes": 0,
                         "goldGain": 10 if cost else 0,
                         "expGain": getattr(request, "param", {}).get("paid_exp", 0) if cost else 0,
                         "passFavor": cost, "completeFavor": cost, "diamondOnceDrop": int(bool(cost)),
                         "canPractice": bool(cost), "canBattleReplay": bool(cost),
                         "stageDropInfo": {"firstCompleteRewards": None, "firstPassRewards": None,
                                           "displayDetailRewards": displayed}}
    stages["after_env"] = {**base, "stageId": "after_env", "mainStageId": "after_env",
                            "unlockCondition": [{"stageId": EASY, "completeState": "PASS"}]}
    tables["stage_table"]["diffGroupTable"] = {NORMAL: {"normalId": NORMAL, "easyId": EASY, "toughId": TOUGH}}
    source = tmp_path / "source"
    source.mkdir()
    for name, value in tables.items():
        (source / f"{name}.json").write_bytes(canonical(value))
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    rt = Runtime(settings)
    for key, value in (("VERSION", manifest["version"]), ("STAGE_HASH", manifest["tables"]["stage_table"]),
                       ("CONSTANTS_HASH", manifest["tables"]["gamedata_const"])):
        monkeypatch.setattr(profile, key, value)
    policies = {}
    for ident, material, quantity in ((EASY, None, 0), (NORMAL, "material", 2), (TOUGH, "book", 3)):
        policies[ident] = {"ap_cost": stages[ident]["apCost"], "sample_count": 1, "interval_start": 0,
                           "patterns": [{"weight": 1, "rewards": [] if material is None else [
                               {"id": material, "count": quantity, "type": "MATERIAL"}]}],
                           "guaranteed_rewards": [], "custom_rewards": [], "debug_rewards": [],
                           "first_pass_rewards": [], "first_pass_basis": "Owned deterministic QA quantities, not official",
                           "first_complete_rewards": [] if material else [
                               {"id": "material", "count": 7, "type": "MATERIAL"},
                               {"id": "4001", "count": 23, "type": "GOLD"}]}
    catalog = DefinitionDropCatalog.model_validate({
        "schema_version": 2, "gamedata_hash": manifest["hash"], "policy_version": "owned-pry-fixture-v1",
        "mode": "official-like", "sources": [{"name": "Owned QA, no official quantities",
            "url": "https://example.invalid/owned-pry", "sha256": "0" * 64, "license": "Owned"}],
        "furniture_pool": [], "furniture_policy": "No furniture in the owned fixture",
        "stages": policies, "stage_sources": {ident: "stage_table" for ident in policies}})
    write_catalog(catalog, settings.data_dir)
    rt.drop_rules = catalog.rules(rt.data)
    with rt.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 1_800_000_000
        accounts.create_account(session, rt.data, "Doctor")
        session.get(m.SanityState, 1).current = 100
    secret = login(rt)
    with TestClient(create_game_app(rt)) as client:
        yield rt, secret, client
    rt.database.close()


def start(client, secret, ident=NORMAL, pry=3, seq="start"):
    return begin(client, secret, {**body(), "stageId": ident, "pry": pry}, seq)


def settle(client, secret, response, ident=NORMAL, stars=3, seq="finish"):
    assert response.status_code == 200, response.text
    return complete(client, secret, encoded(response.json()["battleId"], state=stars,
                    changes={"stageId": ident}), seq)


def test_normal_pry_grants_declared_lower_rewards_and_unlocks_lower_prerequisite(environments):
    rt, secret, client = environments
    before = rt.sync(secret)["user"]
    response = start(client, secret)
    assert response.status_code == 200, response.text
    assert response.json()["apFailReturn"] == 6
    result = settle(client, secret, response)
    assert result.status_code == 200, result.text
    after = rt.sync(secret)["user"]
    assert after["status"]["ap"] == before["status"]["ap"] - 6
    assert after["status"]["gold"] == before["status"]["gold"] + 12 + 23
    assert after["inventory"].get("material", 0) == before["inventory"].get("material", 0) + 2 + 7
    assert after["status"]["freeDiamond"] == before["status"]["freeDiamond"] + 1
    assert after["dungeon"]["stages"][EASY]["state"] == 3
    assert "after_env" in result.json()["unlockStages"]
    assert [entry["pryStage"] for entry in result.json()["pryResult"]] == [EASY]
    assert sum(item["count"] for item in result.json()["pryResult"][0]["firstRewards"] if item["id"] == "material") == 7
    retry = settle(client, secret, response, seq="new-seq")
    assert retry.status_code == 200 and rt.sync(secret)["user"] == after
    with rt.database.transaction(write=False) as session:
        progress = session.get(m.StageProgress, (1, EASY))
        assert (progress.start_count, progress.clear_count) == (0, 1)
        source = session.get(m.BattleSession, response.json()["battleId"])
        assert source.native_context["codec_version"] == battle_rules.ENV_CODEC
    cold = Runtime(rt.settings)
    try:
        assert cold.sync(secret)["user"] == after
        with TestClient(create_game_app(cold)) as restarted:
            saved = rows(cold.database.path)
            assert settle(restarted, secret, response).json() == result.json()
            assert rows(cold.database.path) == saved
    finally:
        cold.database.close()


def test_zero_pry_does_not_silently_upgrade_or_invent_lower_progress(environments):
    rt, secret, client = environments
    result = settle(client, secret, start(client, secret, pry=0))
    assert result.status_code == 200 and result.json()["pryResult"] == []
    assert EASY not in rt.sync(secret)["user"]["dungeon"]["stages"] or (
        rt.sync(secret)["user"]["dungeon"]["stages"][EASY]["state"] == 0)
    with rt.database.transaction(write=False) as session:
        assert session.get(m.StageProgress, (1, EASY)) is None


def test_tough_pry_uses_exact_sum_and_independent_per_stage_rewards(environments):
    rt, secret, client = environments
    before = rt.sync(secret)["user"]
    response = start(client, secret, TOUGH, 7)
    assert response.status_code == 200, response.text
    assert response.json()["apFailReturn"] == 14
    result = settle(client, secret, response, TOUGH)
    assert result.status_code == 200, result.text
    after = rt.sync(secret)["user"]
    assert after["status"]["ap"] == before["status"]["ap"] - 14
    assert after["status"]["freeDiamond"] == before["status"]["freeDiamond"] + 2
    assert after["status"]["gold"] == before["status"]["gold"] + 24 + 23
    assert [row["pryStage"] for row in result.json()["pryResult"]] == [NORMAL, EASY]
    assert all(after["dungeon"]["stages"][ident]["state"] == 3 for ident in (EASY, NORMAL, TOUGH))


@pytest.mark.parametrize("complete_ids,mask,cost", [([EASY], 6, 14), ([NORMAL], 5, 8), ([EASY, NORMAL], 0, 8)])
def test_only_unfinished_lower_environments_participate(environments, complete_ids, mask, cost):
    rt, secret, client = environments
    with rt.database.transaction() as session:
        for ident in complete_ids:
            session.add(m.StageProgress(account_id=1, stage_id=ident, unlocked=True, stars=3,
                                        first_clear_claimed=True, start_count=1, clear_count=1))
    response = start(client, secret, TOUGH, mask)
    assert response.status_code == 200, response.text
    assert response.json()["apFailReturn"] == cost
    result = settle(client, secret, response, TOUGH)
    assert result.status_code == 200, result.text
    assert {row["pryStage"] for row in result.json()["pryResult"]} == {EASY, NORMAL} - set(complete_ids)


def test_missing_lower_policy_cannot_recover_old_session_or_charge_new_fee(environments):
    rt, secret, client = environments
    previous = start(client, secret, pry=0)
    assert previous.status_code == 200
    secret2 = login(rt)
    rt.drop_rules.pop(EASY)
    saved = rows(rt.database.path)
    response = start(client, secret2)
    assert response.status_code == 503 and response.json()["error"]["code"] == "DROP_RULE_MISSING"
    assert rows(rt.database.path) == saved
    with rt.database.transaction(write=False) as session:
        assert session.get(m.BattleSession, previous.json()["battleId"]).state == "STARTED"


def test_combined_abort_refunds_all_ap_without_lower_progress_or_rule_dependency(environments):
    rt, secret, client = environments
    before = rt.sync(secret)["user"]["status"]["ap"]
    response = start(client, secret, TOUGH, 7)
    assert response.status_code == 200
    rt.drop_rules.pop(EASY)
    result = settle(client, secret, response, TOUGH, stars=1)
    assert result.status_code == 200, result.text
    assert result.json()["apFailReturn"] == 14 and result.json()["pryResult"] == []
    assert rt.sync(secret)["user"]["status"]["ap"] == before
    assert settle(client, secret, response, TOUGH, stars=1, seq="retry").status_code == 200
    assert rt.sync(secret)["user"]["status"]["ap"] == before
    with rt.database.transaction(write=False) as session:
        assert session.get(m.StageProgress, (1, EASY)) is None
        assert session.get(m.StageProgress, (1, NORMAL)) is None


def test_two_star_compatibility_preserves_first_rewards_for_later_three_stars(environments):
    rt, secret, client = environments
    first = settle(client, secret, start(client, secret), stars=2)
    assert first.status_code == 200, first.text
    assert first.json()["pryResult"][0]["firstRewards"] == []
    assert rt.sync(secret)["user"]["dungeon"]["stages"][EASY]["state"] == 2
    second = settle(client, secret, start(client, secret, seq="start-2"), seq="finish-2")
    assert second.status_code == 200, second.text
    assert len(second.json()["pryResult"][0]["firstRewards"]) == 2
    rejected = start(client, secret, seq="start-3")
    assert rejected.status_code == 409
    plain = settle(client, secret, start(client, secret, pry=0, seq="plain-start"), seq="plain-finish")
    assert plain.status_code == 200 and plain.json()["pryResult"] == []
    with rt.database.transaction(write=False) as session:
        progress = session.get(m.StageProgress, (1, EASY))
        assert (progress.clear_count, progress.start_count) == (2, 0)


def test_changed_lower_policy_rolls_back_every_stage_before_any_reward(environments):
    rt, secret, client = environments
    response = start(client, secret)
    rt.drop_rules[EASY]["first_complete_rewards"][0]["count"] += 1
    saved = rows(rt.database.path)
    result = settle(client, secret, response)
    assert result.status_code == 503 and result.json()["error"]["code"] == "BATTLE_DROP_RULE_CHANGED"
    assert rows(rt.database.path) == saved


@pytest.mark.parametrize("corruption", ["strip", "codec", "cost", "definition", "mask"])
def test_environment_corruption_is_rejected_by_read_only_restore_preflight(environments, corruption):
    rt, secret, client = environments
    response = start(client, secret, TOUGH, 7)
    assert response.status_code == 200, response.text
    with rt.database.transaction() as session:
        source = session.get(m.BattleSession, response.json()["battleId"])
        value = copy.deepcopy(source.native_context)
        if corruption == "strip":
            value[battle_rules.KEY].pop("environment")
        elif corruption == "codec":
            value["codec_version"] = battle_rules.CODEC
        elif corruption == "cost":
            value[battle_rules.KEY]["reserved_ap"] = 8
        else:
            environment = value[battle_rules.KEY]["environment"]
            if corruption == "definition":
                environment["lower"][0]["definition"]["goldGain"] = 999
            else:
                environment["pry"] = 1
            environment["hash"] = fingerprint({key: item for key, item in environment.items() if key != "hash"})
        frozen = value[battle_rules.KEY]
        frozen["hash"] = fingerprint({key: item for key, item in frozen.items() if key != "hash"})
        source.native_context = value
    saved = rows(rt.database.path)
    with pytest.raises(ValueError):
        battle_rules.preflight(rt.data, rt.database.path)
    assert rows(rt.database.path) == saved


def test_group_mapping_uses_explicit_siblings_and_is_profile_bound(environments, monkeypatch):
    rt, _, _ = environments
    group = resolve(rt.data, rt.data.stage(TOUGH))
    assert group is not None
    assert request_mask(group, TOUGH, {EASY: 0, NORMAL: 0, TOUGH: 0}) == 7
    assert request_mask(group, TOUGH, {EASY: 0, NORMAL: 0, TOUGH: 3}) == 0
    monkeypatch.setattr(profile, "STAGE_HASH", "unverified")
    assert resolve(rt.data, rt.data.stage(TOUGH)) is None


def test_concurrent_new_sequence_finishes_credit_all_environments_once(environments):
    rt, secret, client = environments
    before = rt.sync(secret)["user"]
    response = start(client, secret, TOUGH, 7)
    with ThreadPoolExecutor(max_workers=4) as workers:
        results = list(workers.map(lambda index: settle(client, secret, response, TOUGH, seq=f"finish-{index}"), range(4)))
    assert all(result.status_code == 200 for result in results)
    assert all(result.json()["pryResult"] == results[0].json()["pryResult"] for result in results)
    after = rt.sync(secret)["user"]
    assert after["status"]["freeDiamond"] == before["status"]["freeDiamond"] + 2
    with rt.database.transaction(write=False) as session:
        assert all(session.get(m.StageProgress, (1, ident)).clear_count == 1 for ident in (EASY, NORMAL, TOUGH))


def test_empty_easy_reward_policy_cannot_turn_unknown_quantities_into_empty_success(environments):
    rt, secret, client = environments
    rt.drop_rules[EASY]["first_complete_rewards"] = []
    saved = rows(rt.database.path)
    response = start(client, secret)
    assert response.status_code == 503 and response.json()["error"]["code"] == "LOWER_REWARD_POLICY_MISSING"
    assert rows(rt.database.path) == saved


def test_easy_player_mode_uses_explicit_quantities_without_regular_drops(environments):
    rt, secret, client = environments
    before = rt.sync(secret)["user"]
    response = start(client, secret, EASY, 0)
    result = settle(client, secret, response, EASY)
    assert result.status_code == 200, result.text
    assert result.json()["rewards"] == [] and result.json()["pryResult"] == []
    after = rt.sync(secret)["user"]
    assert after["status"]["ap"] == before["status"]["ap"]
    assert after["status"]["gold"] == before["status"]["gold"] + 23
    assert after["inventory"].get("material", 0) == before["inventory"].get("material", 0) + 7
    again = settle(client, secret, start(client, secret, EASY, 0, "easy-again"), EASY, seq="easy-finish-again")
    assert again.status_code == 200 and again.json()["firstRewards"] == []


def test_external_lower_progress_change_rejects_settlement_atomically(environments):
    rt, secret, client = environments
    response = start(client, secret)
    with rt.database.transaction() as session:
        session.add(m.StageProgress(account_id=1, stage_id=EASY, unlocked=True, stars=2,
                                    start_count=1, clear_count=1, first_clear_claimed=False))
    saved = rows(rt.database.path)
    result = settle(client, secret, response)
    assert result.status_code == 409 and result.json()["error"]["code"] == "BATTLE_PROGRESS_CHANGED"
    assert rows(rt.database.path) == saved


def test_external_selected_progress_change_cannot_reuse_frozen_lower_participation(environments):
    rt, secret, client = environments
    response = start(client, secret)
    with rt.database.transaction() as session:
        session.get(m.StageProgress, (1, NORMAL)).stars = 3
    saved = rows(rt.database.path)
    result = settle(client, secret, response)
    assert result.status_code == 409 and result.json()["error"]["code"] == "BATTLE_PROGRESS_CHANGED"
    assert rows(rt.database.path) == saved


@pytest.mark.parametrize("pry,status", [(1, 409), (2, 409), (7, 409), (9, 400)])
def test_inconsistent_client_mask_cannot_select_extra_rewards(environments, pry, status):
    rt, secret, client = environments
    saved = rows(rt.database.path)
    response = start(client, secret, NORMAL, pry)
    assert response.status_code == status, response.text
    assert rows(rt.database.path) == saved


@pytest.mark.parametrize("environments", [{"paid_exp": 10}], indirect=True)
def test_lower_player_exp_is_awarded_once_and_not_duplicated_in_native_visual_groups(environments):
    rt, secret, client = environments
    before = rt.sync(secret)["user"]["status"]["exp"]
    response = start(client, secret, TOUGH, 7)
    result = settle(client, secret, response, TOUGH)
    assert result.status_code == 200, result.text
    assert rt.sync(secret)["user"]["status"]["exp"] == before + 24
    for group in (result.json(), *result.json()["pryResult"]):
        assert all(item["id"] != "5001" for key in ("rewards", "firstRewards") for item in group[key])
    with rt.database.transaction(write=False) as session:
        stored = session.get(m.BattleSession, response.json()["battleId"]).settlement
        assert any(item["id"] == "5001" and item["count"] == 12 for item in stored["rewards"])
        normal = next(group for group in stored["pryResult"] if group["pryStage"] == NORMAL)
        assert any(item["id"] == "5001" and item["count"] == 12 for item in normal["rewards"])
