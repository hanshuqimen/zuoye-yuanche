"""Owned ordinary support: formation, rollback, credit boundaries and recovery."""

import copy
import json
import shutil

import pytest
from conftest import miniature
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_friend_assists import CONSTANTS, listing, publish, rows
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, body
from test_native_replay import journal, packed

from terralocal.config import Settings
from terralocal.server.domain import accounts, battle, battle_assists, ordinary_assists
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata import import_data
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

NOW = 1_800_000_000


@pytest.fixture
def ordinary_support(tmp_path, request):
    option = getattr(request, "param", "plain")
    module = option.startswith("module-")
    if module:
        from test_module_profession_exclusion import BASE
        from test_module_profession_exclusion import tables as mission_tables

        tables = mission_tables(BASE)
        borrowed = "char_other_" + option.removeprefix("module-")
    else:
        tables = miniature()
        borrowed = "char_borrowed"
        tables["character_table"]["char_synthetic"]["profession"] = "WARRIOR"
        tables["character_table"][borrowed] = copy.deepcopy(tables["character_table"]["char_synthetic"])
        tables["character_table"][borrowed]["profession"] = "MEDIC"
        tables["charword_table"]["voiceLangDict"][borrowed] = copy.deepcopy(
            tables["charword_table"]["voiceLangDict"]["char_synthetic"])
        tables["charword_table"]["charDefaultTypeDict"][borrowed] = "JP"
    tables["gamedata_const"].update(copy.deepcopy(CONSTANTS))
    if option == "credit":
        tables["gamedata_const"].update(useAssistSocialPt=30, useAssistSocialPtMaxCount=1,
                                      assistBeUsedSocialPt={"1": 20}, creditLimit=300)
    for stage in tables["stage_table"]["stages"].values():
        stage.update(stageType="MAIN", difficulty="NORMAL", diffGroup="NONE",
                     apProtectTimes=0, isPredefined=False, isStagePatch=False)
    tables["stage_table"]["apProtectZoneInfo"] = {}
    if option in {"excluded", "excluded-first-cleared", "required-owned"}:
        tables["stage_table"]["stageStartConds"] = {"test_1": {
            "requireChars": [{"charId": borrowed if option == "required-owned" else "char_synthetic",
                              "evolvePhase": "PHASE_0"}],
            "excludeAssists": [borrowed], "isNotPass": option == "excluded-first-cleared"}}
    if option != "missing-gate":
        tables["stage_table"]["stages"]["tr_05"] = {
            **copy.deepcopy(tables["stage_table"]["stages"]["test_1"]),
            "stageId": "tr_05", "apCost": 0, "unlockCondition": [], "canBattleReplay": False}
    source = tmp_path / "source"
    source.mkdir()
    for name, content in tables.items():
        (source / (name + ".json")).write_text(json.dumps(content), encoding="utf8", newline="\n")
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    runtime = Runtime(settings)
    runtime.drop_rules = {key: {"rewards": [], "first_rewards": []} for key in ("test_1", "test_2")}
    actors = []
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", NOW
        for name in ("Doctor", "OrdinarySupportPublisher"):
            account = accounts.create_account(session, runtime.data, name)
            token = accounts.login(session, settings, name=name)["secret"]
            actors.append({"id": account.id, "uid": account.uid, "token": token})
        receiver, provider = actors
        ctx = Context(session, runtime.data, provider["id"])
        op, fresh = ctx.acquire_operator(borrowed)
        assert fresh
        op.evolve_phase, op.level, op.skill_level = 1, 3, 2
        provider.update(operator=op.id, char_id=borrowed)
        if option not in {"locked", "missing-gate"}:
            session.add(m.StageProgress(account_id=receiver["id"], stage_id="tr_05", stars=1, unlocked=True))
        if option == "excluded-first-cleared":
            session.add(m.StageProgress(account_id=receiver["id"], stage_id="test_1", stars=1, unlocked=True))
        if module:
            owner = session.scalar(select(m.Operator).where(m.Operator.account_id == receiver["id"], m.Operator.char_id == "char_synthetic"))
            owner.evolve_phase, owner.level = 2, 4
        session.get(m.SanityState, receiver["id"]).current = 100
    if module:
        from test_character_templates import qualify

        qualify(runtime, at=NOW)
    with TestClient(create_game_app(runtime)) as client:
        response = publish(client, provider, [{"charInstId": provider["operator"], "skillIndex": 0, "currentEquip": None}])
        assert response.status_code == 200, response.text
        response = listing(client, receiver)
        assert response.status_code == 200, response.text
        card, = [row for row in response.json()["assistList"] if row["uid"] == provider["uid"]]
        choice = {key: card[key] for key in battle_assists.PublicProfile.model_fields}
        choice.update(assistSlotIndex=card["assistSlotIndex"], assistChar=card["assistCharList"][card["assistSlotIndex"]])
        payload = body()
        payload["squad"]["slots"].extend([None] * 11)
        payload["assistFriend"] = choice
        yield runtime, client, receiver, provider, payload
    runtime.database.close()


def started(ready, key="ordinary-assist-start"):
    runtime, client, receiver, _, payload = ready
    before = runtime.sync(receiver["token"])["user"]
    response = begin(client, receiver["token"], payload, key)
    assert response.status_code == 200, response.text
    assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(receiver["token"])["user"]
    return response.json()


def test_ordinary_assist_keeps_owned_roster_and_replays_after_provider_deletion(ordinary_support, tmp_path):
    runtime, client, receiver, provider, payload = ordinary_support
    before = rows(runtime)
    opened = started(ordinary_support)
    assert begin(client, receiver["token"], payload, "ordinary-assist-start").json() == opened
    ident = opened["battleId"]
    with runtime.database.transaction(write=False) as session:
        source = session.get(m.BattleSession, ident)
        captured = ordinary_assists.validate(runtime.data, source)
        assert captured.fake_inst_id == 0x81000c and len(source.squad_snapshot) == 1
        assert captured.selected.charId == provider["char_id"] and captured.selected.level == 3
    for name in ("operators", "operator_skills", "squad_slots"):
        assert rows(runtime)[name] == before[name]
    assert publish(client, provider, [], "withdraw").status_code == 200
    with runtime.database.transaction() as session:
        session.delete(session.get(m.Account, provider["id"]))
    request = encoded(ident, login_time=NOW, state=3)
    before_finish = runtime.sync(receiver["token"])["user"]
    finished = complete(client, receiver["token"], request, "ordinary-assist-clear")
    assert finished.status_code == 200, finished.text
    assert apply(before_finish, finished.json()["playerDataDelta"]) == runtime.sync(receiver["token"])["user"]
    assert complete(client, receiver["token"], request, "ordinary-assist-clear").json() == finished.json()
    assert not runtime.sync(receiver["token"])["user"]["dungeon"]["stages"]["test_1"]["hasBattleReplay"]
    complete_rows = rows(runtime)
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert rows(cold) == complete_rows
        with TestClient(create_game_app(cold)) as cold_client:
            repeated = complete(cold_client, receiver["token"], request, "ordinary-assist-cold")
            assert repeated.status_code == 200, repeated.text
            excluded = {"revision", "playerDataDelta", "ts"}
            assert {k: v for k, v in repeated.json().items() if k not in excluded} == {
                k: v for k, v in finished.json().items() if k not in excluded}
    finally:
        cold.database.close()
    target = tmp_path / "new-local-save"
    shutil.copytree(runtime.settings.data_dir, target)
    restored = Runtime(runtime.settings.model_copy(update={"data_dir": target}))
    try:
        with restored.database.transaction(write=False) as session:
            assert ordinary_assists.validate(restored.data, session.get(m.BattleSession, ident)).fake_inst_id == 0x81000c
    finally:
        restored.database.close()


@pytest.mark.parametrize("ordinary_support", ["locked"], indirect=True)
def test_assist_requires_passed_tr05_and_does_not_reserve_any_ap(ordinary_support):
    runtime, client, receiver, _, payload = ordinary_support
    before = rows(runtime)
    response = begin(client, receiver["token"], payload)
    assert response.status_code == 409 and response.json()["error"]["code"] == "BATTLE_ASSIST_LOCKED"
    assert rows(runtime) == before


@pytest.mark.parametrize("ordinary_support", ["missing-gate"], indirect=True)
def test_missing_gate_definition_is_not_silently_unlocked(ordinary_support):
    runtime, client, receiver, _, payload = ordinary_support
    before = rows(runtime)
    response = begin(client, receiver["token"], payload)
    assert response.status_code == 503 and response.json()["error"]["code"] == "BATTLE_ASSIST_GATE_UNAVAILABLE"
    assert rows(runtime) == before


@pytest.mark.parametrize("change,status", [("empty", 400), ("growth", 409), ("expired", 409),
    ("missing-uid", 400), ("replay", 409)])
def test_bad_assist_start_rolls_back_all_tables(ordinary_support, change, status):
    runtime, client, receiver, _, payload = ordinary_support
    payload = copy.deepcopy(payload)
    if change == "empty":
        payload["assistFriend"] = {}
    elif change == "growth":
        payload["assistFriend"]["assistChar"]["level"] += 1
    elif change == "missing-uid":
        payload["assistFriend"].pop("uid")
    elif change == "replay":
        payload["isReplay"] = 1
    else:
        with runtime.database.transaction() as session:
            session.get(m.ServerClockState, 1).fixed_at += 3600
    before = rows(runtime)
    response = begin(client, receiver["token"], payload)
    assert response.status_code == status, response.text
    assert rows(runtime) == before


def test_assisted_clear_cannot_save_or_overwrite_an_own_only_proxy(ordinary_support):
    runtime, client, receiver, _, payload = ordinary_support
    own_payload = copy.deepcopy(payload)
    own_payload["assistFriend"] = None
    original = begin(client, receiver["token"], own_payload, "own-proxy-origin")
    assert original.status_code == 200, original.text
    original_id = original.json()["battleId"]
    assert complete(client, receiver["token"], encoded(original_id, login_time=NOW, state=3), "own-proxy-clear").status_code == 200
    with runtime.database.transaction(write=False) as session:
        log = journal(session.get(m.BattleSession, original_id).seed)
    original_log = packed(log)
    saved = client.post("/quest/saveBattleReplay", json={"battleId": original_id, "battleReplay": original_log},
                        headers={"secret": receiver["token"], "seqnum": "original-own-proxy"})
    assert saved.status_code == 200, saved.text
    ident = started(ordinary_support)["battleId"]
    response = complete(client, receiver["token"], encoded(ident, login_time=NOW, state=3))
    assert response.status_code == 200, response.text
    with runtime.database.transaction(write=False) as session:
        source = session.get(m.BattleSession, ident)
        log = journal(source.seed)
    before = rows(runtime)
    result = client.post("/quest/saveBattleReplay", json={"battleId": ident, "battleReplay": packed(log)},
                         headers={"secret": receiver["token"], "seqnum": "assisted-proxy-attempt"})
    assert result.status_code == 409, result.text
    assert rows(runtime) == before
    with runtime.database.transaction() as session, pytest.raises(DomainError) as error:
        battle.save_replay(Context(session, runtime.data, receiver["id"]), ident, {"authored": "own-only"})
    assert error.value.status == 409 and rows(runtime) == before
    original_view = client.post("/quest/getBattleReplay", json={"stageId": "test_1"},
                                headers={"secret": receiver["token"], "seqnum": "old-proxy-still-readable"})
    assert original_view.status_code == 200 and original_view.json()["battleReplay"] == original_log
    assert rows(runtime) == before


@pytest.mark.parametrize("change", ["capture", "binding", "missing-capture", "missing-binding", "formation"])
def test_invalid_ordinary_assist_is_refused_before_writable_cold_start(ordinary_support, change):
    runtime, _, _, _, _ = ordinary_support
    ident = started(ordinary_support)["battleId"]
    with runtime.database.transaction() as session:
        source = session.get(m.BattleSession, ident)
        context = copy.deepcopy(source.native_context)
        if change == "capture":
            context["assist_capture"]["selected"]["level"] += 1
        elif change == "binding":
            context[ordinary_assists.KEY]["battle_id"] = "another-battle"
        elif change == "missing-capture":
            context.pop("assist_capture")
        elif change == "missing-binding":
            context.pop(ordinary_assists.KEY)
        else:
            context["formation_mode"] = "AUTO_BATTLE"
        source.native_context = context
    runtime.database.close()
    before = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert rows(runtime) == before


@pytest.mark.parametrize("ordinary_support,expected", [("module-medic", 0), ("module-sniper", 1)], indirect=["ordinary_support"])
def test_module_exclusion_includes_support_but_never_credits_the_borrowed_owner(ordinary_support, expected):
    runtime, client, receiver, provider, _ = ordinary_support
    ident = started(ordinary_support)["battleId"]
    with runtime.database.transaction(write=False) as session:
        source = session.get(m.BattleSession, ident)
        value = source.native_context["module_squad_mission_admission"]["value"]
        assert value["assist"]["character_id"] == provider["char_id"]
        assert {p["operator_id"] for p in value["members"]} == {1}
    stats = {"charStats": [{"Key": {"charId": "char_synthetic", "counterType": "SPAWN"}, "Value": 1}]}
    response = complete(client, receiver["token"], encoded(ident, login_time=NOW, state=3, trace_changes={"stats": stats}))
    assert response.status_code == 200, response.text
    assert runtime.sync(receiver["token"])["user"]["equipment"]["missions"]["module_mission"]["value"] == expected
    with runtime.database.transaction(write=False) as session:
        assert not session.scalars(select(m.ModuleMissionProgress).where(m.ModuleMissionProgress.account_id == provider["id"])).all()


def test_ordinary_assist_reward_failure_rolls_back_and_same_request_can_retry(ordinary_support, monkeypatch):
    runtime, client, receiver, _, _ = ordinary_support
    ident = started(ordinary_support)["battleId"]
    before = rows(runtime)
    original = battle._award_stage

    def unavailable(*args, **kwargs):
        original(*args, **kwargs)
        raise DomainError("AUTHORED_REWARD_FAILURE", "Authored failure after stage rewards", 503)

    request = encoded(ident, login_time=NOW, state=3)
    with monkeypatch.context() as patch:
        patch.setattr(battle, "_award_stage", unavailable)
        response = complete(client, receiver["token"], request, "ordinary-assist-award-fault")
    assert response.status_code == 503 and rows(runtime) == before
    response = complete(client, receiver["token"], request, "ordinary-assist-award-fault")
    assert response.status_code == 200, response.text
    after = rows(runtime)
    assert complete(client, receiver["token"], request, "ordinary-assist-award-fault").json() == response.json()
    assert rows(runtime) == after


def test_foreign_finish_cannot_modify_an_assisted_battle(ordinary_support):
    runtime, client, _, provider, _ = ordinary_support
    ident = started(ordinary_support)["battleId"]
    before = rows(runtime)
    response = complete(client, provider["token"], encoded(ident, login_time=NOW, state=3), "foreign-assist-finish")
    assert response.status_code == 404, response.text
    assert rows(runtime) == before


def test_failed_replacement_start_does_not_recover_old_assist_or_charge_again(ordinary_support):
    runtime, client, receiver, provider, payload = ordinary_support
    old_id = started(ordinary_support)["battleId"]
    with runtime.database.transaction() as session:
        receiver["token"] = accounts.login(session, runtime.settings, name="Doctor")["secret"]
    offered = listing(client, receiver, "new-login-offer")
    assert offered.status_code == 200, offered.text
    card, = [r for r in offered.json()["assistList"] if r["uid"] == provider["uid"]]
    payload = copy.deepcopy(payload)
    choice = {key: card[key] for key in battle_assists.PublicProfile.model_fields}
    choice.update(assistSlotIndex=card["assistSlotIndex"], assistChar=card["assistCharList"][card["assistSlotIndex"]])
    payload["assistFriend"] = choice
    bad = copy.deepcopy(payload)
    bad["assistFriend"]["assistChar"]["level"] += 1
    before = rows(runtime)
    response = begin(client, receiver["token"], bad, "bad-new-login-replacement")
    assert response.status_code == 409, response.text
    assert rows(runtime) == before
    replacement = begin(client, receiver["token"], payload, "valid-new-login-replacement")
    assert replacement.status_code == 200, replacement.text
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.BattleSession, old_id).state == "ABORTED"
        current = session.get(m.BattleSession, replacement.json()["battleId"])
        assert current.state == "STARTED" and ordinary_assists.validate(runtime.data, current) is not None


@pytest.mark.parametrize("ordinary_support,code", [("excluded", "BATTLE_ASSIST_STAGE_CONFLICT"),
                                                  ("required-owned", "STAGE_REQUIRED_OPERATOR")], indirect=["ordinary_support"])
def test_stage_specific_assist_exclusions_and_owned_requirements_are_not_bypassed(ordinary_support, code):
    runtime, client, receiver, _, payload = ordinary_support
    before = rows(runtime)
    response = begin(client, receiver["token"], payload)
    assert response.status_code in {400, 409} and response.json()["error"]["code"] == code, response.text
    assert rows(runtime) == before


@pytest.mark.parametrize("ordinary_support", ["excluded-first-cleared"], indirect=True)
def test_first_pass_only_assist_exclusion_preserves_its_admitted_prior_clear(ordinary_support):
    runtime, _, _, _, _ = ordinary_support
    ident = started(ordinary_support)["battleId"]
    with runtime.database.transaction(write=False) as session:
        value = session.get(m.BattleSession, ident).native_context[ordinary_assists.KEY]
        assert value["stage_admission"]["passed_before"] is True
    runtime.database.close()
    before = rows(runtime)
    cold = Runtime(runtime.settings)
    try:
        assert rows(cold) == before
        with cold.database.transaction(write=False) as session:
            assert ordinary_assists.validate(cold.data, session.get(m.BattleSession, ident)) is not None
    finally:
        cold.database.close()
