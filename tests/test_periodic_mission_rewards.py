"""Stamp transactions and conserved supply ownership; no official traffic."""
import copy
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from test_social_shop import NOW, buy, clock, goods, rows
from test_social_shop import runtime as shop_runtime

from terralocal.server.domain import accounts
from terralocal.server.domain import periodic_rewards as rewards
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

pytestmark = pytest.mark.parametrize("runtime", ["periodic-rewards"], indirect=True)
runtime = shop_runtime


def request(client, token, route, body, key):
    return client.post("/mission/" + route, json=body, headers={"secret": token, "seqnum": key})


def confirm(client, token, ident, key=None):
    return request(client, token, "confirmMission", {"missionId": ident}, key or "claim-" + ident)


def exchange(client, token, ident, key=None):
    return request(client, token, "exchangeMissionRewards", {"targetRewardsId": ident}, key or "exchange-" + ident)


def authored_counts(runtime, number=1):
    # Explicit synthetic completion sources, not fake successful gameplay calls.
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, 1)
        for _ in range(number):
            ctx.emit("OperatorLeveled", operator_id=1, levels=1)
            ctx.emit("RecruitCompleted")


def earn_three(runtime, client, token):
    authored_counts(runtime)
    offer = goods(client, token)["goodList"][1]
    assert buy(client, token, offer["goodId"]).status_code == 200
    for suffix in ("upgrade", "recruit", "buy"):
        assert confirm(client, token, "week_" + suffix).status_code == 200
    assert runtime.sync(token)["user"]["mission"]["missionRewards"]["weeklyPoint"] == 3


def test_point_claim_does_not_automatically_exchange_and_retries_survive_login(runtime, client, token):
    offer = goods(client, token)["goodList"][1]
    assert buy(client, token, offer["goodId"]).status_code == 200
    before = runtime.sync(token)["user"]
    first = confirm(client, token, "weekday_buy")
    assert first.status_code == 200
    assert set(first.json()) == {"result", "playerDataDelta", "ts", "revision"}
    after = runtime.sync(token)["user"]
    assert apply(before, first.json()["playerDataDelta"]) == after
    assert after["mission"]["missionRewards"]["dailyPoint"] == 1
    assert after["mission"]["missionRewards"]["rewards"]["DAILY"]["weekday_reward"] == 0
    assert after["status"]["gold"] == before["status"]["gold"]
    assert confirm(client, token, "weekday_buy").json() == first.json()
    with runtime.database.transaction() as session:
        second_token = accounts.login(session, runtime.settings, name="Doctor")["secret"]
    assert confirm(client, second_token, "weekday_buy").json() == first.json()
    response = confirm(client, second_token, "weekday_buy", "distinct-key")
    assert response.status_code == 200
    assert runtime.sync(second_token)["user"]["mission"]["missionRewards"]["dailyPoint"] == 1
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.PeriodicPointClaim).count() == 1


def test_parallel_exchange_deducts_once_and_sets_only_its_own_flag(runtime, client, token):
    earn_three(runtime, client, token)
    before = runtime.sync(token)["user"]
    with ThreadPoolExecutor(max_workers=4) as workers:
        replies = list(workers.map(lambda _: exchange(client, token, "week_reward"), range(6)))
    assert all(r.status_code == 200 and r.json() == replies[0].json() for r in replies)
    after = runtime.sync(token)["user"]
    assert apply(before, replies[0].json()["playerDataDelta"]) == after
    assert after["status"]["gold"] == before["status"]["gold"] + 500
    state = after["mission"]["missionRewards"]
    assert state["weeklyPoint"] == 2 and state["rewards"]["WEEKLY"] == {"week_reward": 1, "week_second": 0}
    assert exchange(client, token, "week_reward", "new-key").status_code == 200
    assert runtime.sync(token)["user"]["status"]["gold"] == after["status"]["gold"]


@pytest.mark.parametrize("route,body,status", [
    ("confirmMission", {"missionId": "weekday_base"}, 409),
    ("confirmMission", {"missionId": "weekday_clear_more"}, 409),
    ("confirmMission", {"missionId": "weekend_buy"}, 409),
    ("exchangeMissionRewards", {"targetRewardsId": "week_reward"}, 409),
    ("exchangeMissionRewards", {"targetRewardsId": "week_second"}, 409),
    ("exchangeMissionRewards", {"targetRewardsId": "weekend_reward"}, 409),
    ("exchangeMissionRewards", {"missionId": "weekday_reward"}, 422),
    ("exchangeMissionRewards", {"targetRewardsId": "weekday_reward", "count": 2}, 422),
    ("autoConfirmMissions", {"type": "ACTIVITY"}, 501)])
def test_incomplete_locked_stale_and_wrong_contracts_leave_all_rows_unchanged(runtime, client, token, route, body, status):
    runtime.sync(token)
    before = rows(runtime)
    response = request(client, token, route, body, "refusal")
    assert response.status_code == status, response.text
    assert rows(runtime) == before


def test_batch_follows_predecessors_and_keeps_cumulative_facts(runtime, client, token):
    runtime.sync(token)
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, 1)
        # Opening-only count setup avoids fabricating a BattleSession.
        period = session.get(m.PeriodicMissionPeriod, (1, "DAILY", ctx.clock.period("daily")))
        value = copy.deepcopy(period.definition)
        value["opening"] = {"weekday_clear": {"progress": 2, "claimed": False},
            "weekday_clear_more": {"progress": 2, "claimed": False}}
        from terralocal.server.gamedata.repository import fingerprint

        period.definition, period.definition_hash = value, fingerprint(value)
    before = runtime.sync(token)["user"]
    response = request(client, token, "autoConfirmMissions", {"type": "DAILY"}, "batch")
    assert response.status_code == 200 and response.json()["items"] == []
    after = runtime.sync(token)["user"]
    assert apply(before, response.json()["playerDataDelta"]) == after
    assert after["mission"]["missions"]["DAILY"]["weekday_clear_more"]["state"] == 3
    assert after["mission"]["missionRewards"]["dailyPoint"] == 2
    assert request(client, token, "autoConfirmMissions", {"type": "DAILY"}, "batch-new").status_code == 200
    assert runtime.sync(token)["user"]["mission"]["missionRewards"]["dailyPoint"] == 2


def test_supply_redemption_mixed_reward_use_and_exact_expiry_are_conserved(runtime, client, token):
    earn_three(runtime, client, token)
    assert exchange(client, token, "week_reward").status_code == 200
    before = runtime.sync(token)["user"]
    response = exchange(client, token, "week_second")
    assert response.status_code == 200, response.text
    after = runtime.sync(token)["user"]
    assert apply(before, response.json()["playerDataDelta"]) == after
    assert after["inventory"]["material"] == before["inventory"].get("material", 0) + 2
    instance, lot = next(iter(after["consumable"]["ap_supply_test"].items()))
    assert lot == {"ts": rewards.supply_deadline(NOW), "count": 2}
    assert after["mission"]["missionRewards"]["weeklyPoint"] == 0
    use_body = {"itemId": "ap_supply_test", "instId": int(instance), "cnt": 1}
    used = client.post("/user/useItem", json=use_body, headers={"secret": token, "seqnum": "use-supply"})
    assert used.status_code == 200, used.text
    current = runtime.sync(token)["user"]
    assert current["status"]["ap"] == after["status"]["ap"] + 120
    assert current["consumable"]["ap_supply_test"][instance]["count"] == 1
    assert client.post("/user/useItem", json=use_body, headers={"secret": token, "seqnum": "use-supply"}).json() == used.json()
    clock(runtime, lot["ts"])
    expired = runtime.sync(token)["user"]
    assert expired["consumable"]["ap_supply_test"][instance]["count"] == 0
    with runtime.database.transaction(write=False) as session:
        grant = session.get(m.PeriodicSupplyGrant, int(instance))
        assert (grant.credited, grant.spent, grant.expired, grant.expired_at) == (2, 1, 1, lot["ts"])


def test_failure_after_material_grant_rolls_back_points_sources_and_receipt(runtime, client, token, monkeypatch):
    earn_three(runtime, client, token)
    assert exchange(client, token, "week_reward").status_code == 200
    original = rewards._audit

    def fail(ctx, name, payload):
        if name == rewards.GRANTED:
            raise DomainError("QA_PERIODIC_GRANT_FAULT", "Authored post-award fault", 503)
        return original(ctx, name, payload)

    before = rows(runtime)
    with monkeypatch.context() as patch:
        patch.setattr(rewards, "_audit", fail)
        response = exchange(client, token, "week_second")
    assert response.status_code == 503 and rows(runtime) == before
    assert exchange(client, token, "week_second").status_code == 200


@pytest.mark.parametrize("change", ["point", "reward", "missing-claim", "point-event", "supply-count", "supply-event", "missing-table", "all-tables"])
def test_corrupted_history_is_refused_without_writable_startup(runtime, client, token, change):
    earn_three(runtime, client, token)
    assert exchange(client, token, "week_reward").status_code == 200
    assert exchange(client, token, "week_second").status_code == 200
    with runtime.database.transaction() as session:
        point = session.query(m.PeriodicPointClaim).first()
        reward = session.query(m.PeriodicRewardClaim).filter_by(reward_id="week_second").one()
        source = session.query(m.PeriodicSupplyGrant).one()
        if change == "point":
            point.definition = {**point.definition, "claimed_at": point.claimed_at + 1}
        elif change == "reward":
            reward.definition = {**reward.definition, "before_points": 999}
        elif change == "missing-claim":
            session.delete(point)
        elif change == "point-event":
            session.delete(session.get(m.DomainEvent, point.event_id))
        elif change == "supply-count":
            source.spent = 1
        elif change == "supply-event":
            session.delete(session.get(m.DomainEvent, source.event_id))
    runtime.database.close()
    if change in {"missing-table", "all-tables"}:
        with closing(sqlite3.connect(runtime.database.path)) as db:
            for table in sorted(rewards.TABLES) if change == "all-tables" else ["periodic_point_claims"]:
                db.execute('DROP TABLE "' + table + '"')
            db.commit()
    before = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert rows(runtime) == before


def test_cold_restart_keeps_balances_instances_and_original_replies(runtime, client, token):
    earn_three(runtime, client, token)
    assert exchange(client, token, "week_reward").status_code == 200
    response = exchange(client, token, "week_second")
    assert response.status_code == 200
    expected, before = runtime.sync(token)["user"], rows(runtime)
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(token)["user"] == expected and rows(cold) == before
        with TestClient(create_game_app(cold)) as viewer:
            assert exchange(viewer, token, "week_second").json() == response.json()
    finally:
        cold.database.close()


def test_daily_rollover_resets_claim_flags_and_points_but_keeps_weekly_history(runtime, client, token):
    earn_three(runtime, client, token)
    assert confirm(client, token, "weekday_buy").status_code == 200
    assert exchange(client, token, "weekday_reward").status_code == 200
    clock(runtime, NOW + 86400)
    fresh = runtime.sync(token)["user"]["mission"]["missionRewards"]
    assert fresh["dailyPoint"] == 0 and set(fresh["rewards"]["DAILY"].values()) == {0}
    assert fresh["weeklyPoint"] == 3
    clock(runtime, NOW)
    before = rows(runtime)
    assert confirm(client, token, "weekday_upgrade", "rewound").status_code == 409
    assert rows(runtime) == before


def test_other_account_cannot_reuse_claims_reward_balance_or_supply_instance(runtime, client, token):
    earn_three(runtime, client, token)
    assert exchange(client, token, "week_reward").status_code == 200
    assert exchange(client, token, "week_second").status_code == 200
    instance = next(iter(runtime.sync(token)["user"]["consumable"]["ap_supply_test"]))
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "Other")
        other = accounts.login(session, runtime.settings, name="Other")["secret"]
    runtime.sync(other)
    before = rows(runtime)
    assert confirm(client, other, "week_buy", "foreign-claim").status_code == 409
    assert exchange(client, other, "week_reward", "foreign-reward").status_code == 409
    response = client.post("/user/useItem", json={"itemId": "ap_supply_test", "instId": int(instance), "cnt": 1},
        headers={"secret": other, "seqnum": "foreign-use"})
    assert response.status_code == 404 and rows(runtime) == before


def test_warm_changed_claim_basis_is_rejected_without_repair(runtime, client, token):
    earn_three(runtime, client, token)
    with runtime.database.transaction() as session:
        claim = session.query(m.PeriodicPointClaim).first()
        claim.definition = {**claim.definition, "opening_progress": 1000}
    before = rows(runtime)
    with pytest.raises(DomainError, match="任务积分"):
        runtime.sync(token)
    assert rows(runtime) == before


def test_0062_additive_upgrade_keeps_old_rows_and_adds_empty_sources(runtime, client, token):
    authored_counts(runtime)
    runtime.sync(token)
    runtime.database.close()
    with closing(sqlite3.connect(runtime.database.path)) as db:
        for table in sorted(rewards.TABLES):
            db.execute('DROP TABLE "' + table + '"')
        db.execute("UPDATE alembic_version SET version_num='0062_periodic_missions'")
        db.commit()
    before = rows(runtime)
    cold = Runtime(runtime.settings)
    try:
        after = rows(cold)
        assert set(after) - set(before) == rewards.TABLES
        assert all(not after[name] for name in rewards.TABLES)
        assert all(after[name] == value for name, value in before.items() if name != "alembic_version")
    finally:
        cold.database.close()


def test_batch_fault_after_first_claim_rolls_back_all_points_and_receipts(runtime, client, token, monkeypatch):
    authored_counts(runtime)
    runtime.sync(token)
    original = rewards.confirm
    calls = []

    def fault(ctx, ident):
        result = original(ctx, ident)
        calls.append(ident)
        if len(calls) == 2:
            raise DomainError("QA_BATCH_FAULT", "Authored mid-batch fault", 503)
        return result

    before = rows(runtime)
    with monkeypatch.context() as patch:
        patch.setattr(rewards, "confirm", fault)
        response = request(client, token, "autoConfirmMissions", {"type": "DAILY"}, "batch-fault")
    assert response.status_code == 503 and len(calls) == 2 and rows(runtime) == before
    assert request(client, token, "autoConfirmMissions", {"type": "DAILY"}, "batch-fault").status_code == 200
    assert runtime.sync(token)["user"]["mission"]["missionRewards"]["dailyPoint"] == 2


def test_projection_basis_cache_keeps_times_distinct_and_does_not_survive_a_read(runtime, client, token):
    authored_counts(runtime)
    assert confirm(client, token, "weekday_upgrade").status_code == 200
    clock(runtime, NOW + 1)
    assert confirm(client, token, "weekday_recruit").status_code == 200
    view = runtime.sync(token)["user"]["mission"]
    assert view["missionRewards"]["dailyPoint"] == 2
    with runtime.database.transaction() as session:
        second = session.query(m.PeriodicPointClaim).filter_by(mission_id="weekday_recruit").one()
        second.claimed_at = NOW - 1
    before = rows(runtime)
    with pytest.raises(DomainError, match="任务积分"):
        runtime.sync(token)
    assert rows(runtime) == before


def test_sdk_session_cannot_read_game_account_scoped_claim_receipts(runtime, client, token):
    earn_three(runtime, client, token)
    assert exchange(client, token, "week_reward").status_code == 200
    with runtime.database.transaction() as session:
        sdk = accounts.login(session, runtime.settings, name="Doctor", kind="sdk")["secret"]
    before = rows(runtime)
    assert confirm(client, sdk, "week_buy").status_code == 401
    assert exchange(client, sdk, "week_reward").status_code == 401
    assert request(client, sdk, "autoConfirmMissions", {"type": "WEEKLY"}, "sdk-batch").status_code == 401
    assert rows(runtime) == before
