"""Periodic counter sources and cold recovery, not point redemption proof."""

import copy
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from test_social_shop import NOW, buy, clock, goods, rows
from test_social_shop import runtime as shop_runtime

from terralocal.server.domain import periodic_missions as periodic
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

pytestmark = pytest.mark.parametrize("runtime", ["periodic"], indirect=True)
runtime = shop_runtime


def snapshot(runtime, token):
    return runtime.sync(token)["user"]["mission"]


def daily(view, suffix):
    return next(row for ident, row in view["missions"]["DAILY"].items() if ident.endswith("_" + suffix))


def value(view, suffix, category="DAILY"):
    return next(row["progress"][0]["value"] for ident, row in view["missions"][category].items()
                if ident.endswith("_" + suffix))


def test_assignment_selects_one_pool_and_projects_evidenced_zero_reward_shape(runtime, token):
    view = snapshot(runtime, token)
    assert len(view["missions"]["DAILY"]) == 9 and len(view["missions"]["WEEKLY"]) == 9
    assert daily(view, "clear")["state"] == 2 and daily(view, "clear_more")["state"] == 1
    assert view["missionRewards"] == {"dailyPoint": 0, "weeklyPoint": 0,
        "rewards": {"DAILY": {"weekday_reward": 0}, "WEEKLY": {"week_reward": 0}}}
    assert value(view, "base") == 0
    with runtime.database.transaction(write=False) as session:
        assert not session.query(m.MissionProgress).filter_by(account_id=1).all()
        assert len(session.query(m.PeriodicMissionPeriod).filter_by(account_id=1).all()) == 2


def test_real_credit_purchase_counts_both_periods_once_and_keeps_full_delta(runtime, client, token):
    offer = goods(client, token)["goodList"][1]
    before = runtime.sync(token)["user"]
    response = buy(client, token, offer["goodId"])
    assert response.status_code == 200, response.text
    after = runtime.sync(token)["user"]
    assert apply(before, response.json()["playerDataDelta"]) == after
    assert value(after["mission"], "buy") == value(after["mission"], "buy", "WEEKLY") == 1
    assert buy(client, token, offer["goodId"]).json() == response.json()
    assert buy(client, token, offer["goodId"], key="different").status_code == 409
    assert snapshot(runtime, token) == after["mission"]
    with runtime.database.transaction(write=False) as session:
        assert len(session.query(m.PeriodicMissionEvent).all()) == 1


def test_business_event_fanout_and_duplicate_source_do_not_increment_twice(runtime, token):
    snapshot(runtime, token)
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, 1)
        ctx.emit("RecruitCompleted")  # Authored completion event, no fake recruitment API response.
        event = session.query(m.DomainEvent).filter_by(event_type="RecruitCompleted").one()
        periodic.record(ctx, event)
        ctx.emit("OperatorLeveled", operator_id=1, levels=2)
    view = snapshot(runtime, token)
    assert value(view, "recruit") == 1 and value(view, "upgrade") == 1
    assert value(view, "recruit", "WEEKLY") == value(view, "upgrade", "WEEKLY") == 1


def test_normal_battle_hook_counts_clear_and_kills_but_does_not_claim_rewards(runtime, client, token):
    runtime.drop_rules = {"test_1": {"rewards": [], "first_rewards": []}}
    start = client.post("/local/v1/battle/start", json={"stageId": "test_1", "squadId": "0", "practice": False},
                        headers={"secret": token, "seqnum": "start"})
    assert start.status_code == 200, start.text
    before = runtime.sync(token)["user"]
    response = client.post("/local/v1/battle/finish", json={"battleId": start.json()["battleId"],
        "stars": 3, "kills": 125, "duration": 10}, headers={"secret": token, "seqnum": "finish"})
    assert response.status_code == 200, response.text
    after = runtime.sync(token)["user"]
    assert apply(before, response.json()["playerDataDelta"]) == after
    assert value(after["mission"], "clear") == 1 and value(after["mission"], "kills") == 100
    assert value(after["mission"], "support") == 0
    assert after["mission"]["missionRewards"]["dailyPoint"] == 0
    claimed = client.post("/mission/confirmMission", json={"missionId": "weekday_clear"},
        headers={"secret": token, "seqnum": "points-now-implemented"})
    assert claimed.status_code == 200
    view = snapshot(runtime, token)
    assert view["missionRewards"]["dailyPoint"] == 1
    assert view["missionRewards"]["rewards"]["DAILY"] == {"weekday_reward": 0}


@pytest.mark.parametrize("practice,stars,friend,expected", [(False, 3, True, 1),
    (True, 3, True, 0), (False, 0, True, 0), (False, 3, False, 0)])
def test_support_eligibility_does_not_expand_to_unverified_nonfriend_or_practice(runtime, practice, stars, friend, expected):
    rule = next(r for r in runtime.data.periodic_mission_catalog.selection("DAILY", NOW)["missions"]
                if r["template"] == "StageWithAssistChar")
    facts = {"kind": "PeriodicBattleSettled", "practice": practice, "stars": stars,
             "assist": True, "is_friend": friend, "kills": 1}
    assert periodic.contribution(rule, facts) == expected


def test_weekend_rollover_has_fresh_daily_values_and_keeps_weekly_source(runtime, client, token):
    offer = goods(client, token)["goodList"][1]
    assert buy(client, token, offer["goodId"]).status_code == 200
    clock(runtime, NOW + 86400)
    view = snapshot(runtime, token)
    assert set(view["missions"]["DAILY"]) == {key.replace("weekday_", "weekend_") for key in
        runtime.data.periodic_mission_catalog.groups["weekday"]["mission_ids"]}
    assert value(view, "buy") == 0 and value(view, "buy", "WEEKLY") == 1
    clock(runtime, NOW)
    before = rows(runtime)
    assert buy(client, token, offer["goodId"], key="rewound").status_code == 409
    assert rows(runtime) == before


def test_counter_fault_after_award_rolls_back_purchase_and_source(runtime, client, token, monkeypatch):
    offer = goods(client, token)["goodList"][1]
    original = periodic.record

    def fault(ctx, event):
        original(ctx, event)
        if event.event_type == "SocialShopPurchased":
            raise DomainError("AUTHORED_PERIODIC_FAULT", "Fault after periodic recording", 503)

    before = rows(runtime)
    with monkeypatch.context() as patch:
        patch.setattr(periodic, "record", fault)
        response = buy(client, token, offer["goodId"], key="fault")
    assert response.status_code == 503 and rows(runtime) == before
    assert buy(client, token, offer["goodId"], key="fault").status_code == 200


@pytest.mark.parametrize("change", ["binding", "period", "event", "origin", "missing-period", "missing-table"])
def test_bad_counter_history_is_refused_before_writable_startup(runtime, client, token, change):
    offer = goods(client, token)["goodList"][1]
    assert buy(client, token, offer["goodId"]).status_code == 200
    with runtime.database.transaction() as session:
        if change == "binding":
            session.get(m.PeriodicMissionAccount, 1).uid = "another-user"
        elif change == "period":
            row = session.get(m.PeriodicMissionPeriod, (1, "DAILY", periodic.key("DAILY", NOW)))
            source = copy.deepcopy(row.definition)
            source["selection"]["missions"][0]["point"] += 1
            row.definition = source
        elif change == "event":
            row = session.query(m.PeriodicMissionEvent).one()
            row.occurred_at += 1
        elif change == "origin":
            event = session.query(m.DomainEvent).filter_by(event_type="SocialShopPurchased").one()
            event.payload = {**event.payload, "amount": event.payload["amount"] + 1}
        elif change == "missing-period":
            session.delete(session.get(m.PeriodicMissionPeriod, (1, "DAILY", periodic.key("DAILY", NOW))))
    if change == "missing-table":
        with closing(sqlite3.connect(runtime.database.path)) as db:
            db.execute("DROP TABLE periodic_mission_periods")
            db.commit()
    before = rows(runtime)
    runtime.database.close()
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert rows(runtime) == before


def test_cold_source_recovery_keeps_counter_and_immutable_purchase_receipt(runtime, client, token):
    offer = goods(client, token)["goodList"][1]
    response = buy(client, token, offer["goodId"])
    assert response.status_code == 200
    expected, before = runtime.sync(token)["user"], rows(runtime)
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert rows(cold) == before and cold.sync(token)["user"] == expected
        with TestClient(create_game_app(cold)) as viewer:
            assert buy(viewer, token, offer["goodId"]).json() == response.json()
    finally:
        cold.database.close()


def test_rollover_delta_removes_prior_pool_from_both_old_and_fresh_mission_views(runtime, client, token):
    previous = runtime.sync(token)["user"]
    clock(runtime, NOW + 86400)
    fresh = runtime.sync(token)["user"]
    response = client.post("/shop/getSocialGoodList", json={}, headers={"secret": token, "seqnum": "new-day"})
    assert response.status_code == 200
    after = runtime.sync(token)["user"]
    for baseline in (previous, fresh):
        assert apply(baseline, response.json()["playerDataDelta"])["mission"] == after["mission"]
    assert not (set(previous["mission"]["missions"]["DAILY"]) & set(after["mission"]["missions"]["DAILY"]))


def test_warm_missing_assignment_is_rejected_instead_of_regenerating_counter_basis(runtime, client, token):
    offer = goods(client, token)["goodList"][1]
    assert buy(client, token, offer["goodId"]).status_code == 200
    with runtime.database.transaction() as session:
        session.delete(session.get(m.PeriodicMissionPeriod, (1, "DAILY", periodic.key("DAILY", NOW))))
    before = rows(runtime)
    with pytest.raises(DomainError, match="周期任务保存"):
        runtime.sync(token)
    assert rows(runtime) == before
