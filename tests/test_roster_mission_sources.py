"""Owned roster/source predicates; no task completion counts are seeded here."""
import copy
from types import SimpleNamespace

import pytest
from test_social_shop import rows
from test_social_shop import runtime as shop_runtime

from terralocal.server.domain import accounts
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.mission_roster import value
from terralocal.server.domain.mission_rules import target
from terralocal.server.gamedata.roster_missions import RosterCatalog, rule
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.runtime import Runtime

pytestmark = pytest.mark.parametrize("runtime", ["roster"], indirect=True)
runtime = shop_runtime


def values(runtime, token, category="SUB"):
    return runtime.sync(token)["user"]["mission"]["missions"][category]


def progress(runtime, token, ident, category="SUB"):
    return values(runtime, token, category)[ident]["progress"][0]["value"]


def post(client, token, route, body, key):
    return client.post(route, json=body, headers={"secret": token, "seqnum": key})


def opening_roster(runtime):
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, 1)
        third, _ = ctx.acquire_operator("char_three")
        medic, _ = ctx.acquire_operator("char_medic")
        ctx.change_item("2001", 20)
        ctx.change_item("book", 10)
        ctx.change_item("material", 10)
        return third.id, medic.id


def upgrade(client, token, operator, count=1, key="grow"):
    return post(client, token, "/charBuild/upgradeChar", {"charInstId": operator,
        "expMats": [{"id": "2001", "count": count}]}, key)


def test_native_growth_counts_exact_rarity_profession_promotion_and_claim_successors(runtime, client, token):
    third, medic = opening_roster(runtime)
    assert "s_rarity" not in values(runtime, token)
    with runtime.database.transaction() as session:
        session.add(m.StageProgress(account_id=1, stage_id="test_1", stars=1))
    assert progress(runtime, token, "s_rarity") == 0
    assert upgrade(client, token, 1, key="four-star").status_code == 200
    assert progress(runtime, token, "s_rarity") == 0
    before = runtime.sync(token)["user"]
    response = upgrade(client, token, third, key="three-star")
    assert response.status_code == 200, response.text
    assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    assert progress(runtime, token, "s_rarity") == 1
    assert "s_evolve" not in values(runtime, token)
    assert post(client, token, "/mission/confirmMission", {"missionId": "s_rarity"}, "claim-rarity").status_code == 200
    assert progress(runtime, token, "s_evolve") == 0
    assert upgrade(client, token, third, count=2, key="reach-cap").status_code == 200
    response = post(client, token, "/charBuild/evolveChar", {"charInstId": third, "destEvolvePhase": 1}, "promote")
    assert response.status_code == 200, response.text
    assert progress(runtime, token, "s_evolve") == 1
    assert upgrade(client, token, medic, key="medic").status_code == 200
    assert progress(runtime, token, "s_profession") == 1
    assert "s_locked" not in values(runtime, token)
    before = runtime.sync(token)["user"]
    response = post(client, token, "/mission/autoConfirmMissions", {"type": "SUB"}, "claim-grown")
    assert response.status_code == 200 and len(response.json()["items"]) == 2
    assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    assert upgrade(client, token, medic, key="medic").status_code == 200
    assert progress(runtime, token, "s_profession") == 1


def test_native_support_publication_counts_owned_nonempty_slots_and_keeps_achievement_after_clear(runtime, client, token):
    _, medic = opening_roster(runtime)
    before = runtime.sync(token)["user"]
    body = {"assistCharList": [{"charInstId": 1, "skillIndex": 0, "currentEquip": None},
                              None, {"charInstId": medic, "skillIndex": 0, "currentEquip": None}]}
    response = post(client, token, "/social/setAssistCharList", body, "publish-support")
    assert response.status_code == 200, response.text
    assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    assert progress(runtime, token, "g_support", "GUIDE") == 2
    response = post(client, token, "/social/setAssistCharList", {"assistCharList": []}, "clear-support")
    assert response.status_code == 200
    assert progress(runtime, token, "g_support", "GUIDE") == 2


def test_trust_uses_declared_percentage_frames_and_distinct_owned_operators(runtime, token):
    _, medic = opening_roster(runtime)
    with runtime.database.transaction() as session:
        session.get(m.Operator, 1).trust = 29
        session.get(m.Operator, medic).trust = 9
    assert progress(runtime, token, "s_trust") == 1
    assert progress(runtime, token, "g_trust", "GUIDE") == 0
    with runtime.database.transaction() as session:
        session.get(m.Operator, 1).trust = 30
        session.get(m.Operator, medic).trust = 10
    assert progress(runtime, token, "s_trust") == 2
    assert progress(runtime, token, "g_trust", "GUIDE") == 1


def test_one_plain_local_battle_finish_naturally_crosses_trust_threshold_in_delta(runtime, client, token):
    runtime.drop_rules = {"test_1": {"rewards": [], "first_rewards": []}}
    with runtime.database.transaction() as session:
        session.get(m.Operator, 1).trust = 29
    before = runtime.sync(token)["user"]
    assert progress(runtime, token, "g_trust", "GUIDE") == 0
    started = post(client, token, "/local/v1/battle/start", {"stageId": "test_1", "squadId": "0", "practice": False}, "trust-battle-start")
    assert started.status_code == 200, started.text
    before = runtime.sync(token)["user"]
    response = post(client, token, "/local/v1/battle/finish", {"battleId": started.json()["battleId"],
        "stars": 3, "kills": 1, "duration": 1.0}, "trust-battle-finish")
    assert response.status_code == 200, response.text
    assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    assert progress(runtime, token, "g_trust", "GUIDE") == 1
    assert post(client, token, "/local/v1/battle/finish", {"battleId": started.json()["battleId"],
        "stars": 3, "kills": 1, "duration": 1.0}, "trust-battle-finish").json() == response.json()


def test_mastery_uses_completed_rank_not_pending_time_or_operation_count(runtime, token):
    with runtime.database.transaction() as session:
        op = session.get(m.Operator, 1)
        op.evolve_phase, op.level = 1, 1
        skill = session.query(m.OperatorSkill).filter_by(operator_id=1).one()
        skill.mastery, skill.training_complete_at = 1, 1_900_000_000
    assert progress(runtime, token, "g_mastery", "GUIDE") == 1
    assert progress(runtime, token, "g_mastery_count", "GUIDE") == 0
    with runtime.database.transaction() as session:
        skill = session.query(m.OperatorSkill).filter_by(operator_id=1).one()
        skill.mastery, skill.training_complete_at = 2, None
    assert progress(runtime, token, "s_mastery") == 2
    assert progress(runtime, token, "g_mastery", "GUIDE") == 2
    assert progress(runtime, token, "g_mastery_count", "GUIDE") == 0


def test_pending_role_attribution_does_not_infer_alternate_form_profession(runtime):
    _, medic = opening_roster(runtime)
    with runtime.database.transaction() as session:
        op = session.get(m.Operator, medic)
        op.level, op.current_template = 2, "unverified-form"
        ctx = Context(session, runtime.data, 1)
        definition = runtime.data.table("mission_table")["missions"]["s_profession"]
        assert value(ctx, definition) == 0


def test_cold_restart_and_new_claim_key_preserve_derived_progress(runtime, client, token):
    opening_roster(runtime)
    assert upgrade(client, token, 1).status_code == 200
    before = runtime.sync(token)["user"]
    runtime.database.close()
    restarted = Runtime(runtime.settings)
    try:
        assert restarted.sync(token)["user"] == before
        assert restarted.sync(token)["user"] == before
    finally:
        restarted.database.close()


@pytest.mark.parametrize("damage", ["trust", "skill", "phase", "potential", "progress", "foreign-skill", "mastery-condition"])
def test_bad_owned_state_is_refused_without_repair_or_partial_sync(runtime, token, damage):
    runtime.sync(token)
    with runtime.database.transaction() as session:
        op = session.get(m.Operator, 1)
        if damage == "progress":
            session.get(m.MissionProgress, (1, "s_level", "permanent")).progress = -1
        elif damage == "foreign-skill":
            skill = session.query(m.OperatorSkill).filter_by(operator_id=1).one()
            skill.skill_id = "not-owned"
        elif damage == "mastery-condition":
            session.query(m.OperatorSkill).filter_by(operator_id=1).one().mastery = 1
        else:
            setattr(op, {"trust": "trust", "skill": "skill_level", "phase": "evolve_phase", "potential": "potential"}[damage], -1)
    before = rows(runtime)
    with pytest.raises(DomainError):
        runtime.sync(token)
    assert rows(runtime) == before


def test_failure_after_native_action_rolls_back_training_and_derived_tasks(runtime, client, token, monkeypatch):
    opening_roster(runtime)
    runtime.sync(token)
    original = SyncDataAssembler.assemble
    def fault(self):
        if self.ctx.operator(1).level > 1:
            raise DomainError("QA_ROSTER_RESPONSE_FAULT", "Authored post-action failure", 503)
        return original(self)
    monkeypatch.setattr(SyncDataAssembler, "assemble", fault)
    before = rows(runtime)
    assert upgrade(client, token, 1).status_code == 503
    assert rows(runtime) == before


def test_foreign_native_operator_cannot_progress_receivers_roster_tasks(runtime, client, token):
    opening_roster(runtime)
    with runtime.database.transaction() as session:
        account = accounts.create_account(session, runtime.data, "Other")
        foreign = session.query(m.Operator).filter_by(account_id=account.id).first().id
    runtime.sync(token)
    before = rows(runtime)
    assert upgrade(client, token, foreign).status_code == 404
    assert rows(runtime) == before


@pytest.mark.parametrize("params,expected", [(["0", "2", "0", "30", "3", "ALL"], 2),
    (["1", "1", "1", "50", "-1", "MEDIC"], 1)])
def test_has_char_target_is_distinct_operator_count(runtime, params, expected):
    definition = {"type": "SUB", "template": "HasChar", "param": params}
    assert rule(definition)["target"] == target(definition) == expected


@pytest.mark.parametrize("damage", ["filter", "phase", "type", "missing-stage", "cycle"])
def test_unknown_filter_and_bad_catalog_sources_are_explicit(runtime, damage):
    table = copy.deepcopy(runtime.data.table("mission_table"))
    mission = table["missions"]["s_rarity"]
    if damage == "filter":
        mission["param"][5] = "MEDIC"
    elif damage == "phase":
        mission["param"][2] = "3"
    elif damage == "type":
        mission["param"][1] = 1
    elif damage == "missing-stage":
        mission["unlockParam"][1] = "missing"
    else:
        mission["preMissionIds"] = ["s_evolve"]
    data = SimpleNamespace(table=lambda _:table, stages=runtime.data.stages)
    with pytest.raises(ValueError):
        RosterCatalog(data)
