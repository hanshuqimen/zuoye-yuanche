"""Shared environment fixed stages; production profile is opted in only in QA."""

import copy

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
from terralocal.server.gamedata.repository import canonical
from terralocal.server.gamedata.training import training_rule
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def fixed(tmp_path, monkeypatch, request):
    tables = miniature()
    for stage in tables["stage_table"]["stages"].values():
        stage.update(stageType="MAIN", difficulty="NORMAL", diffGroup="NONE", isPredefined=False)
    stage = copy.deepcopy(tables["stage_table"]["stages"]["test_1"])
    stage.update(stageId="shared", mainStageId="shared", stageType="MAIN", difficulty="NORMAL", diffGroup="ALL",
                 appearanceStyle="MAIN_PREDEFINED", apCost=0, apFailReturn=0, apProtectTimes=0,
                 goldGain=0, expGain=0, passFavor=0, completeFavor=0, diamondOnceDrop=1,
                 canPractice=False, canBattleReplay=False, canMultipleBattle=False,
                 isPredefined=True, isHardPredefined=False, isStagePatch=False, isSkillSelectablePredefined=False,
                 levelId="Synthetic/SharedFixed", unlockCondition=[], stageDropInfo={"displayDetailRewards": [
                     {"id": "4002", "type": "DIAMOND", "dropType": "COMPLETE", "occPercent": "ALWAYS"}]})
    stage.update(getattr(request, "param", {}))
    tables["stage_table"]["stages"]["shared"] = stage
    source = tmp_path / "source"
    source.mkdir()
    for name, value in tables.items():
        (source / f"{name}.json").write_bytes(canonical(value))
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    rt = Runtime(settings)
    monkeypatch.setattr(profile, "VERSION", rt.data.manifest["version"])
    monkeypatch.setattr(profile, "STAGE_HASH", rt.data.manifest["tables"]["stage_table"])
    monkeypatch.setattr(profile, "CONSTANTS_HASH", rt.data.manifest["tables"]["gamedata_const"])
    with rt.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 1_800_000_000
        accounts.create_account(session, rt.data, "Doctor")
    secret = login(rt)
    with TestClient(create_game_app(rt)) as client:
        yield rt, secret, client
    rt.database.close()


@pytest.mark.parametrize("fixed", [{"appearanceStyle": "TRAINING"}, {"appearanceStyle": "MAIN_PREDEFINED"}], indirect=True)
def test_fixed_all_stages_use_null_squad_and_table_first_reward_once(fixed):
    rt, secret, client = fixed
    before = rt.sync(secret)["user"]
    for index in range(2):
        started = begin(client, secret, {**body(), "stageId": "shared", "squad": None}, f"start-{index}")
        assert started.status_code == 200, started.text
        ident = started.json()["battleId"]
        with rt.database.transaction(write=False) as session:
            row = session.get(m.BattleSession, ident)
            assert row.squad_snapshot == [] and row.sanity_cost == 0
            assert row.native_context["formation_mode"] == "CLIENT_PREDEFINED"
            assert row.native_context[battle_rules.KEY]["definition"]["diffGroup"] == "ALL"
        held = rt.sync(secret)["user"]
        result = complete(client, secret, encoded(ident, state=3, changes={"stageId": "shared"}), f"finish-{index}")
        assert result.status_code == 200, result.text
        after = rt.sync(secret)["user"]
        assert apply(held, result.json()["playerDataDelta"]) == after
        assert after["status"]["freeDiamond"] == before["status"]["freeDiamond"] + 1
        for key in ("ap", "gold", "level", "exp"):
            assert after["status"][key] == before["status"][key]
        assert result.json()["rewards"] == []
    assert after["dungeon"]["stages"]["shared"]["completeTimes"] == 2
    assert training_rule(rt.data, "shared")["kind"] == "predefined-shared-stage-v1"


@pytest.mark.parametrize("fixed", [
    {"apCost": 1}, {"canPractice": True}, {"goldGain": 1}, {"isSkillSelectablePredefined": True},
    {"isPredefined": False, "appearanceStyle": "MAIN_NORMAL"},
    {"stageType": "SUB", "appearanceStyle": "SUB", "isPredefined": False, "apCost": 18},
], indirect=True)
def test_shared_label_does_not_authorize_other_costs_or_modes(fixed):
    rt, secret, client = fixed
    held = rows(rt.database.path)
    reply = begin(client, secret, {**body(), "stageId": "shared", "squad": None})
    expected = 503 if rt.data.stage("shared")["stageType"] == "SUB" else 501
    assert reply.status_code == expected, reply.text
    if expected == 503:
        assert "DROP_RULE_MISSING" in reply.text
    assert rows(rt.database.path) == held


def test_shared_predefined_requires_exact_profile_and_rejects_player_formation(fixed, monkeypatch):
    rt, secret, client = fixed
    held = rows(rt.database.path)
    assert begin(client, secret, {**body(), "stageId": "shared"}, "formation").status_code == 409
    assert rows(rt.database.path) == held
    monkeypatch.setattr(profile, "STAGE_HASH", "unrecognized")
    assert begin(client, secret, {**body(), "stageId": "shared", "squad": None}, "unknown").status_code == 501
    assert rows(rt.database.path) == held
