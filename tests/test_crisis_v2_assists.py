"""Native-shaped owned support -> Crisis start/log/clear/snapshot transactions."""

import copy
import json
import shutil

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_crisis_v2_battle_sessions import pending
from test_crisis_v2_clears import request, setup
from test_crisis_v2_native_battles import finish, native, source, start
from test_crisis_v2_persistence import rows
from test_friend_assists import CONSTANTS
from test_native_replay import journal, packed

from terralocal.server.domain import (
    accounts,
    battle_assists,
    crisis_v2_battles,
    crisis_v2_snapshots,
    operators,
)
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.replay_codec import decode_replay
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def ready(tmp_path, request):
    count = getattr(request, "param", 1)
    tables = source()
    tables["gamedata_const"].update(copy.deepcopy(CONSTANTS))
    originals = ["char_synthetic"]
    for char_id in ["char_borrowed", *(f"char_owned_{i}" for i in range(1, count))]:
        tables["character_table"][char_id] = copy.deepcopy(tables["character_table"]["char_synthetic"])
        tables["character_table"][char_id]["profession"] = "MEDIC" if char_id == "char_borrowed" else "WARRIOR"
        voices = tables["charword_table"]
        voices["voiceLangDict"][char_id] = copy.deepcopy(voices["voiceLangDict"]["char_synthetic"])
        voices["charDefaultTypeDict"][char_id] = voices["charDefaultTypeDict"]["char_synthetic"]
        if char_id != "char_borrowed":
            originals.append(char_id)
    tables["gamedata_const"]["initCharIdList"] = originals
    runtime, token, payload = setup(tmp_path, tables=tables)
    with runtime.database.transaction() as session:
        owned = list(session.scalars(select(m.Operator).where(m.Operator.account_id == 1).order_by(m.Operator.id)))
        slots = [{"charInstId": row.id, "skillIndex": 0, "currentEquip": None} for row in owned]
        operators.formation(Context(session, runtime.data, 1), "1", slots)
        payload["slots"] = [*slots, *([None] * (12 - len(slots)))]
        provider = accounts.create_account(session, runtime.data, "SupportProvider")
        session.flush()
        op, _ = Context(session, runtime.data, provider.id).acquire_operator("char_borrowed")
        provider_id, operator_id = provider.id, op.id
        provider_token = accounts.login(session, runtime.settings, name=provider.name)["secret"]
    with TestClient(create_game_app(runtime)) as client:
        response = client.post("/social/setAssistCharList", headers={"secret": provider_token, "seqnum": "provider-publish"},
            json={"assistCharList": [{"charInstId": operator_id, "skillIndex": 0, "currentEquip": None}]})
        assert response.status_code == 200, response.text
        response = client.post("/quest/getAssistList", headers={"secret": token, "seqnum": "receiver-list"},
            json={"profession": "MEDIC", "askRefresh": 0, "currSquadId": "1"})
        assert response.status_code == 200, response.text
        card, = response.json()["assistList"]
        choice = {key: card[key] for key in battle_assists.PublicProfile.model_fields}
        choice.update(assistSlotIndex=card["assistSlotIndex"], assistChar=card["assistCharList"][card["assistSlotIndex"]])
        yield runtime, client, token, payload, choice, provider_id, provider_token
    runtime.database.close()


def begin(ready, key="assisted-start", **changes):
    runtime, client, token, payload, choice, _, _ = ready
    response = start(client, token, payload, key, assistFriend=choice, **changes)
    assert response.status_code == 200, response.text
    return response, pending(runtime, token, response.json()["battleId"])


def result_request(ready, saved, *, rank=3, change=None):
    runtime, _, _, payload, _, _, _ = ready
    capture = battle_assists.from_battle(runtime.data, {column.name: getattr(saved.battle, column.name)
                                                     for column in m.BattleSession.__table__.columns})
    borrowed = battle_assists.log_member(capture)
    log = journal()
    log["journal"]["metadata"]["stageId"] = saved.battle.stage_id
    members = [{"charInstId": member["charInstId"], "tmplId": member.get("tmplId"), "skillId": "skill",
        "skillIndex": member["skillIndex"], "isAssistChar": False, "uniequipId": "", "uniequipLevel": 0}
        for member in saved.battle.squad_snapshot]
    members.append({"charInstId": borrowed.operator_id, "tmplId": borrowed.template_id,
        "skillId": borrowed.skill_id, "skillIndex": borrowed.skill_index, "isAssistChar": True,
        "uniequipId": borrowed.module_id, "uniequipLevel": borrowed.module_level})
    if change:
        change(members)
    log["journal"]["squad"] = members
    body = request(saved.battle.id, payload, rank=rank,
        stats={"leftHp": 3 if rank > 1 else 0, "charStats": [], "extraBattleInfo": {"SIMPLE,,COST": 10}})
    return body.model_copy(update={"battleLog": packed(log)})


@pytest.mark.parametrize("ready", [1, 12], indirect=True)
def test_assisted_start_clear_snapshot_delta_retry_and_cold_history(ready):
    runtime, client, token, payload, choice, provider_id, provider_token = ready
    started, saved = begin(ready)
    owned_count = len(saved.battle.squad_snapshot)
    captured = saved.battle.native_context["assist_capture"]
    assert captured["fake_inst_id"] == 0x81000c
    assert all(row["charId"] != "char_borrowed" for row in saved.battle.squad_snapshot)
    assert start(client, token, payload, assistFriend=choice, key="assisted-start").json() == started.json()
    body = result_request(ready, saved)
    if owned_count == 12:
        with pytest.raises(DomainError):
            decode_replay(body.battleLog)
        assert len(decode_replay(body.battleLog, max_members=13).squad) == 13
    revoked = client.post("/social/setAssistCharList", headers={"secret": provider_token, "seqnum": "provider-revoke"},
                          json={"assistCharList": []})
    assert revoked.status_code == 200
    with runtime.database.transaction() as session:
        session.delete(session.get(m.Account, provider_id))
    before = runtime.sync(token)["user"]
    cleared = finish(client, token, body, "assisted-clear")
    assert cleared.status_code == 200, cleared.text
    assert apply(before, cleared.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    snap = client.post("/crisisV2/getSnapshot", json={}, headers={"secret": token, "seqnum": "assisted-snapshot"})
    assert snap.status_code == 200, snap.text
    assert snap.json()["simple"] == {}
    detail = snap.json()["detail"]["season_a"]
    assert detail["assistFriend"]["charId"] == "char_borrowed" and detail["leftHp"] == 3
    assert sum(row is not None for row in detail["squad"]) == owned_count
    assert "provider_id" not in json.dumps(snap.json()) and "session_binding" not in json.dumps(snap.json())
    finished = pending(runtime, token, saved.battle.id)
    brief, full = crisis_v2_snapshots.project(runtime.data, crisis_v2_battles._values(finished.battle),
        crisis_v2_battles._values(finished.crisis), finished.evaluation, 3)
    assert brief.assistSkinId == choice["assistChar"]["skinId"] and full.model_dump() == detail
    complete = rows(runtime.database.path)
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert rows(cold.database.path) == complete
        with TestClient(create_game_app(cold)) as cold_client:
            replay = finish(cold_client, token, body, "assisted-cold-clear")
            assert replay.status_code == 200, replay.text
            assert native(replay.json()) == native(cleared.json())
            new_snap = cold_client.post("/crisisV2/getSnapshot", json={}, headers={"secret": token, "seqnum": "cold-snapshot"})
            assert {key: new_snap.json()[key] for key in ("simple", "detail")} == {
                key: snap.json()[key] for key in ("simple", "detail")}
        assert rows(cold.database.path)["operators"] == complete["operators"]
    finally:
        cold.database.close()


@pytest.mark.parametrize("change", ["missing", "duplicate", "owner-id", "own-assist", "skill", "equipment", "template"])
def test_assist_log_mismatch_rolls_back_the_entire_settlement(ready, change):
    runtime, client, token, _, _, _, _ = ready
    _, saved = begin(ready)

    def mutate(members):
        if change == "missing":
            members.pop()
        elif change == "duplicate":
            members.append({**members[-1], "charInstId": 99999})
        elif change == "owner-id":
            members[-1]["charInstId"] = saved.battle.native_context["assist_capture"]["operator_id"]
        elif change == "own-assist":
            members[0]["isAssistChar"] = True
        elif change == "skill":
            members[-1]["skillId"] = "forged-skill"
        elif change == "equipment":
            members[-1]["uniequipId"] = "forged-module"
        else:
            members[-1]["tmplId"] = "another-form"
    body = result_request(ready, saved, change=mutate)
    before = rows(runtime.database.path)
    response = finish(client, token, body, "bad-assist-log")
    assert response.status_code == 409, response.text
    assert rows(runtime.database.path) == before


def test_unissued_or_changed_growth_start_is_rejected_without_creating_a_battle(ready):
    runtime, client, token, payload, choice, _, _ = ready
    changed = copy.deepcopy(choice)
    changed["assistChar"]["level"] = 2
    before = rows(runtime.database.path)
    response = start(client, token, payload, "forged-growth", assistFriend=changed)
    assert response.status_code == 409, response.text
    assert rows(runtime.database.path) == before


def test_nonclear_assisted_result_preserves_snapshot_and_can_be_retried(ready):
    runtime, client, token, _, _, _, _ = ready
    _, saved = begin(ready)
    body = result_request(ready, saved, rank=1)
    response = finish(client, token, body, "assisted-loss")
    assert response.status_code == 200, response.text
    assert pending(runtime, token, saved.battle.id).battle.native_context["assist_capture"] == saved.battle.native_context["assist_capture"]
    assert finish(client, token, body, "assisted-loss").json() == response.json()


def test_snapshot_failure_rolls_back_assisted_clear_and_retry_can_commit(ready, monkeypatch):
    runtime, client, token, _, _, _, _ = ready
    _, saved = begin(ready)
    body = result_request(ready, saved)
    before = rows(runtime.database.path)

    def unavailable(*args):
        raise ValueError("Authored failure after assist admission")
    with monkeypatch.context() as patch:
        patch.setattr("terralocal.server.domain.crisis_v2_snapshots.prepare", unavailable)
        response = finish(client, token, body, "assisted-fault")
    assert response.status_code == 503 and rows(runtime.database.path) == before
    response = finish(client, token, body, "assisted-fault")
    assert response.status_code == 200, response.text


def test_changed_assist_capture_is_refused_before_cold_activation(ready):
    runtime, _, token, _, _, _, _ = ready
    _, saved = begin(ready)
    with runtime.database.transaction() as session:
        row = session.get(m.BattleSession, saved.battle.id)
        context = copy.deepcopy(row.native_context)
        context["assist_capture"]["selected"]["level"] = 2
        # A changed outer seal cannot make source growth a legitimate choice.
        context["assist_capture"]["hash"] = fingerprint({key: value for key, value in context["assist_capture"].items() if key != "hash"})
        row.native_context = context
    runtime.database.close()
    before = rows(runtime.database.path)
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert rows(runtime.database.path) == before


def test_new_local_save_copy_keeps_borrowed_history_without_any_provider(ready, tmp_path):
    runtime, client, token, _, _, provider_id, _ = ready
    _, saved = begin(ready)
    with runtime.database.transaction() as session:
        session.delete(session.get(m.Account, provider_id))
    response = finish(client, token, result_request(ready, saved), "assisted-copy-clear")
    assert response.status_code == 200, response.text
    before = rows(runtime.database.path)
    runtime.database.close()
    target = tmp_path / "new-local-runtime"
    shutil.copytree(runtime.settings.data_dir, target)
    copied = Runtime(runtime.settings.model_copy(update={"data_dir": target}))
    try:
        assert rows(copied.database.path) == before
        assert pending(copied, token, saved.battle.id).battle.native_context["assist_capture"] == saved.battle.native_context["assist_capture"]
    finally:
        copied.database.close()
