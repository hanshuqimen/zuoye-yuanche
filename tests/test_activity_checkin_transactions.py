"""Native cumulative attendance and transactional reward sources in owned QA."""

import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_accepted_data import IDENTITY
from test_accepted_data import snapshot as accepted_snapshot
from test_activity_checkin import day
from test_activity_login_transactions import AVATAR, FURNITURE, LINK, login_tables, read_rows
from test_limited_headhunting_transactions import NOW, build_runtime, clock, login, pull
from test_linkage_headhunting_transactions import FIRST, PAIR_POOL, TICKET_TEN

from terralocal.config import Settings
from terralocal.server.domain import accounts
from terralocal.server.domain.activity_checkin import period
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import ACTIVITY_REWARD_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

STATIC, DYNAMIC, AP, SKIN, BG = (
    "qa_static_sign",
    "qa_dyn_sign",
    "qa_timed_ap",
    "char_synthetic@qa#1",
    "qa_sign_bg",
)
END, EXPIRY = NOW + 3 * 86400, NOW + 4 * 86400


def at_day(index):
    return NOW if index == 0 else (period(NOW) + index) * 86400 - 4 * 3600


def checkin_tables(tables, rules):
    login_tables(tables, rules)
    for row in tables["gacha_table"]["linkageGachaItem"]:
        row["endTime"] = END
    items = tables["item_table"]["items"]
    items[AP] = {"itemId": AP, "itemType": "AP_SUPPLY", "name": "Owned timed supply"}
    tables["item_table"]["apSupplies"] = {AP: {"id": AP, "ap": 120, "hasTs": True}}
    tables["skin_table"] = {
        "charSkins": {
            SKIN: {
                "skinId": SKIN,
                "charId": "char_synthetic",
                "isBuySkin": True,
                "tmplId": None,
                "displaySkin": {"skinName": "Owned reward costume"},
            }
        },
        "buildinEvolveMap": {},
        "buildinPatchMap": {},
    }
    entries = {
        "0": day(
            0, [{"id": "4001", "type": "GOLD", "count": 10}, {"id": "4001", "type": "GOLD", "count": 10}]
        ),
        "1": day(
            1,
            [
                {"id": AP, "type": "AP_SUPPLY", "count": 2},
                {"id": TICKET_TEN, "type": "LINKAGE_TKT_GACHA_10", "count": 1},
            ],
        ),
        "2": day(
            2,
            [{"id": AVATAR, "type": "PLAYER_AVATAR", "count": 1}, {"id": FIRST, "type": "CHAR", "count": 1}],
        ),
        "3": day(
            3, [{"id": SKIN, "type": "CHAR_SKIN", "count": 1}, {"id": FURNITURE, "type": "FURN", "count": 1}]
        ),
    }
    body = {
        "checkInList": entries,
        "apSupplyOutOfDateDict": {AP: EXPIRY},
        "dynCheckInData": None,
        "extraCheckinList": [
            {
                "order": 1,
                "relativeData": 2,
                "absolutData": at_day(2),
                "blessing": "QA",
                "adTip": "QA",
                "itemList": [{"id": "4003", "type": "DIAMOND_SHD", "count": 50}],
            }
        ],
    }
    dyn = deepcopy(body)
    dyn["extraCheckinList"] = None
    dyn["checkInList"]["0"] = day(0, [{"id": "4001", "type": "GOLD", "count": 5}])
    dyn["checkInList"]["1"] = day(1, [], dynamic=True)
    options = {
        name: {
            "isStart": name == "root",
            "optionCompleteDesc": None,
            "optionDesc": None,
            "showImageId1": None,
            "showImageId2": None,
        }
        for name in ("root", "branch", "left", "right")
    }

    def branch(node, index, children):
        return {
            "preOption": node,
            "showDay": index,
            "optionList": children,
            "questionDesc": "",
            "spOrderCompleteDesc": "",
            "spOrderDesc": "",
            "spOrderIconId": "",
        }

    dyn["dynCheckInData"] = {
        "initOption": "root",
        "constData": {},
        "dynOptionDict": options,
        "dynCheckInDict": {
            "root": branch("root", 0, ["branch"]),
            "branch": branch("branch", 1, ["left", "right"]),
        },
        "dynItemDict": {
            "left": [
                {"id": FURNITURE, "type": "FURN", "count": 1},
                {"id": AP, "type": "AP_SUPPLY", "count": 1},
            ],
            "right": [{"id": "4001", "type": "GOLD", "count": 99}],
        },
    }
    table = tables["activity_table"]
    table["activity"]["CHECKIN_ONLY"] = {STATIC: body, DYNAMIC: dyn}
    for key in (STATIC, DYNAMIC):
        table["basicInfo"][key] = {
            "id": key,
            "type": "CHECKIN_ONLY",
            "startTime": NOW,
            "endTime": END,
            "rewardEndTime": END,
        }


@pytest.fixture
def checkin_runtime(tmp_path):
    runtime = build_runtime(tmp_path, change=checkin_tables)
    yield runtime
    runtime.database.close()


def claim(client, token, index=0, *, activity=STATIC, key="same-native-seq", option=None, **extra):
    return client.post(
        "/activity/getActivityCheckInReward",
        headers={"secret": token, "seqnum": key},
        json={"activityId": activity, "index": index, "dynOpt": option, **extra},
    )


def use(client, token, instance, *, key="use", count=1, item=AP):
    return client.post(
        "/user/useItem",
        headers={"secret": token, "seqnum": key},
        json={"itemId": item, "instId": instance, "cnt": count},
    )


def sign(runtime, token, index):
    clock(runtime, at_day(index))
    return runtime.sync(token)["user"]


def test_attendance_is_per_observed_day_not_elapsed_days_or_relogin(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    assert runtime.sync(token)["user"]["activity"]["CHECKIN_ONLY"][STATIC]["history"] == [1]
    assert runtime.sync(login(runtime))["user"]["activity"]["CHECKIN_ONLY"][STATIC]["history"] == [1]
    at_boundary = at_day(1)
    clock(runtime, at_boundary - 1)
    assert len(runtime.sync(token)["user"]["activity"]["CHECKIN_ONLY"][STATIC]["history"]) == 1
    clock(runtime, at_boundary)
    assert len(runtime.sync(token)["user"]["activity"]["CHECKIN_ONLY"][STATIC]["history"]) == 2
    clock(runtime, NOW)
    assert len(runtime.sync(token)["user"]["activity"]["CHECKIN_ONLY"][STATIC]["history"]) == 2
    clock(runtime, at_day(3))
    assert len(runtime.sync(token)["user"]["activity"]["CHECKIN_ONLY"][STATIC]["history"]) == 3


def test_native_concurrency_duplicate_rows_cross_login_and_per_day_receipts(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    before = runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda _: claim(client, token), range(5)))
        assert all(r.status_code == 200 for r in replies), [r.text for r in replies]
        assert all(r.json() == replies[0].json() for r in replies)
        assert len(replies[0].json()["items"]) == 2
        relogin = login(runtime)
        assert claim(client, relogin).json() == replies[0].json()
        assert claim(client, relogin, key="new-key").status_code == 409
        assert claim(client, relogin, 1).status_code == 409
        assert claim(client, relogin, activity=DYNAMIC, option="branch").status_code == 200
    after = runtime.sync(relogin)["user"]
    # The static response has its own precise delta before the other activity's claim.
    static_after = apply(before, replies[0].json()["playerDataDelta"])
    assert static_after["status"]["gold"] == before["status"]["gold"] + 20
    assert static_after["activity"]["CHECKIN_ONLY"][STATIC]["history"] == [0]
    assert after["activity"]["CHECKIN_ONLY"][DYNAMIC]["dynOpt"] == ["branch"]


def test_natural_timed_ticket_draw_and_independent_supply_use(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    before = sign(runtime, token, 1)
    with TestClient(create_game_app(runtime)) as client:
        earned = claim(client, token, 1)
        assert earned.status_code == 200, earned.text
        after = runtime.sync(token)["user"]
        assert apply(before, earned.json()["playerDataDelta"]) == after
        assert AP not in after["inventory"]
        instance = int(next(iter(after["consumable"][AP])))
        assert after["consumable"][AP][str(instance)] == {"count": 2, "ts": EXPIRY}
        pulled = pull(
            client,
            token,
            "natural-checkin-pull",
            pool=PAIR_POOL,
            count=10,
            mode=9,
            itemList=[{"id": TICKET_TEN, "count": 1}],
        )
        assert pulled.status_code == 200, pulled.text
        before = runtime.sync(token)["user"]
        used = use(client, token, instance)
        assert used.status_code == 200, used.text
        after = runtime.sync(token)["user"]
        assert apply(before, used.json()["playerDataDelta"]) == after
        assert use(client, login(runtime), instance).json() == used.json()
    assert after["status"]["ap"] == before["status"]["ap"] + 120
    assert after["status"]["diamondShard"] == before["status"]["diamondShard"]
    assert after["consumable"][AP][str(instance)]["count"] == 1
    with runtime.database.transaction(write=False) as session:
        source = session.get(m.ActivityRewardSupply, (1, STATIC, "day:1", AP))
        assert (source.credited, source.spent, source.expired) == (2, 1, 0)
        assert session.query(m.GachaHistory).count() == 10


def test_choice_edges_require_previous_choice_and_award_only_selected_leaf(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    sign(runtime, token, 1)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token, 1, activity=DYNAMIC, option="left").status_code == 409
        assert claim(client, token, activity=DYNAMIC, option="left").status_code == 400
        assert claim(client, token, activity=DYNAMIC, option="branch").status_code == 200
        before = runtime.sync(token)["user"]
        reply = claim(client, token, 1, activity=DYNAMIC, option="left")
        assert reply.status_code == 200, reply.text
        assert {i["id"] for i in reply.json()["items"]} == {FURNITURE, AP}
        assert claim(client, token, 1, activity=DYNAMIC, option="right").status_code == 409
    after = runtime.sync(token)["user"]
    assert apply(before, reply.json()["playerDataDelta"]) == after
    assert after["activity"]["CHECKIN_ONLY"][DYNAMIC]["dynOpt"] == ["branch", "left"]
    assert after["status"]["gold"] == before["status"]["gold"]


def test_extra_marker_requires_both_absolute_date_and_login_count(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token, option="ex").status_code == 409
        sign(runtime, token, 1)
        assert claim(client, token, option="ex").status_code == 409
        clock(runtime, at_day(2) + 1)
        before = runtime.sync(token)["user"]
        assert before["activity"]["CHECKIN_ONLY"][STATIC]["extraHistory"] == [1]
        reply = claim(client, token, option="ex")
        assert reply.status_code == 200, reply.text
        assert claim(client, token, option="ex", key="retry-new").status_code == 409
    after = runtime.sync(token)["user"]
    assert apply(before, reply.json()["playerDataDelta"]) == after
    assert after["activity"]["CHECKIN_ONLY"][STATIC]["extraHistory"] == [0]
    assert after["status"]["diamondShard"] == before["status"]["diamondShard"] + 50


def test_avatar_character_skin_and_furniture_keep_ownership_domains(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    for index in range(3):
        sign(runtime, token, index)
    with TestClient(create_game_app(runtime)) as client:
        reply = claim(client, token, 2)
        assert reply.status_code == 200, reply.text
        assert next(i for i in reply.json()["items"] if i["type"] == "CHAR")["charGet"]["charId"] == FIRST
        sign(runtime, token, 3)
        reply = claim(client, token, 3)
        assert reply.status_code == 200, reply.text
    user = runtime.sync(token)["user"]
    assert user["avatar"]["avatar_icon"][AVATAR]["ts"] == at_day(2)
    assert user["skin"]["characterSkins"][SKIN] == 1
    assert user["building"]["furniture"][FURNITURE]["count"] == 1
    assert not {SKIN, FURNITURE, AVATAR, FIRST} & set(user["inventory"])


def test_sync_status_awards_day_once_and_failed_refresh_rolls_back(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    before = runtime.sync(token)["user"]
    clock(runtime, at_day(1))
    with TestClient(create_game_app(runtime)) as client:
        reply = client.post("/account/syncStatus", headers={"secret": token}, json={"modules": 512})
        assert reply.status_code == 200, reply.text
        assert apply(before, reply.json()["playerDataDelta"])["activity"]["CHECKIN_ONLY"][STATIC][
            "history"
        ] == [1, 1]
        assert client.post("/account/syncStatus", headers={"secret": token}, json={"modules": 512}).json()[
            "playerDataDelta"
        ] == {"modified": {}, "deleted": {}}
        clock(runtime, at_day(2))
        assert (
            client.post("/account/syncStatus", headers={"secret": token}, json={"modules": 768}).status_code
            == 501
        )
    with runtime.database.transaction(write=False) as session:
        assert len(session.get(m.ActivityCheckinState, (1, STATIC)).attendance) == 2


@pytest.mark.parametrize(
    "damage",
    [
        "binding",
        "attendance-duplicate",
        "attendance-before-open",
        "claim-option",
        "claim-reward",
        "supply-count",
        "supply-source",
        "table",
    ],
)
def test_bad_sources_fail_read_only_before_migration(checkin_runtime, damage):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    sign(runtime, token, 1)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token, 1).status_code == 200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        sql = {
            "binding": "UPDATE activity_checkin_states SET rules_hash='broken'",
            "attendance-duplicate": f"UPDATE activity_checkin_states SET attendance='[{NOW},{NOW}]'",
            "attendance-before-open": "UPDATE activity_checkin_states SET attendance='[1]'",
            "claim-option": "UPDATE activity_reward_claims SET definition=json_set(definition,'$.option','wrong') WHERE activity_type='CHECKIN_ONLY'",
            "claim-reward": "UPDATE activity_reward_claims SET rewards='[]' WHERE activity_type='CHECKIN_ONLY'",
            "supply-count": "UPDATE consumables SET count=count+1",
            "supply-source": "DELETE FROM activity_reward_supplies",
            "table": "DROP TABLE activity_checkin_states",
        }[damage]
        db.execute(sql)
    before = read_rows(runtime.settings.database_path)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    assert read_rows(runtime.settings.database_path) == before


def test_expiry_spending_and_rewind_cannot_revive_supply_or_day(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    sign(runtime, token, 1)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token, 1).status_code == 200
        user = runtime.sync(token)["user"]
        instance = int(next(iter(user["consumable"][AP])))
        assert use(client, token, instance).status_code == 200
        clock(runtime, EXPIRY + 1)
        expired = runtime.sync(token)["user"]
        assert expired["consumable"][AP][str(instance)]["count"] == 0
        clock(runtime, at_day(1))
        assert use(client, token, instance, key="rewind-use").status_code == 409
        assert claim(client, token, 1, key="rewind-claim").status_code == 409
    with runtime.database.transaction(write=False) as session:
        row = session.get(m.ActivityRewardSupply, (1, STATIC, "day:1", AP))
        assert (row.credited, row.spent, row.expired) == (2, 1, 1)


def test_claim_failure_rolls_back_sources_inventory_and_receipt(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    sign(runtime, token, 1)
    before = read_rows(runtime.settings.database_path)

    def reject(mapper, connection, target):
        raise RuntimeError("checkin receipt fault")

    event.listen(m.Receipt, "before_insert", reject)
    try:
        with (
            TestClient(create_game_app(runtime)) as client,
            pytest.raises(RuntimeError, match="checkin receipt fault"),
        ):
            claim(client, token, 1)
    finally:
        event.remove(m.Receipt, "before_insert", reject)
    assert read_rows(runtime.settings.database_path) == before


def test_old_0050_upgrade_is_additive_without_historical_attendance(checkin_runtime):
    runtime = checkin_runtime
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("DROP TABLE activity_reward_supplies")
        db.execute("DROP TABLE activity_checkin_states")
        db.execute("UPDATE alembic_version SET version_num=?", (ACTIVITY_REWARD_REVISION,))
    before = read_rows(runtime.settings.database_path)
    upgraded = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        after = read_rows(runtime.settings.database_path)
        assert set(after) - set(before) == {"activity_reward_supplies", "activity_checkin_states"}
        assert after["activity_reward_supplies"] == after["activity_checkin_states"] == []
        assert all(after[k] == v for k, v in before.items() if k != "alembic_version")
        assert after["alembic_version"] == [(REVISION,)]
    finally:
        upgraded.database.close()


def test_cold_and_fresh_directory_runtime_restore_keep_all_reward_sources(checkin_runtime, tmp_path):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        assert (
            client.post(
                "/activity/loginOnly/getReward",
                headers={"secret": token, "seqnum": "combined-login"},
                json={"activityId": LINK},
            ).status_code
            == 200
        )
        assert claim(client, token, activity=DYNAMIC, option="branch").status_code == 200
        sign(runtime, token, 1)
        assert claim(client, token, 1, activity=DYNAMIC, option="left").status_code == 200
    expected_user = runtime.sync(token)["user"]
    expected_rows = read_rows(runtime.settings.database_path)
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        assert cold.sync(token)["user"] == expected_user
    finally:
        cold.database.close()
    restored = tmp_path / "fresh-restored-data"
    shutil.copytree(
        runtime.settings.data_dir, restored, ignore=shutil.ignore_patterns("*.sqlite3", "*.sqlite3-*")
    )
    with sqlite3.connect(
        runtime.settings.database_path.resolve().as_uri() + "?mode=ro", uri=True
    ) as original:
        with sqlite3.connect(restored / "terralocal.sqlite3") as destination:
            original.backup(destination)
    accepted = accepted_snapshot(restored / "cache" / IDENTITY, runtime.qa_accepted.reference)
    recovered = Runtime(
        Settings(data_dir=restored, gamedata_hash=IDENTITY, tls=False), accepted_snapshot=accepted
    )
    try:
        assert read_rows(recovered.settings.database_path) == expected_rows
        assert recovered.sync(token)["user"] == expected_user
    finally:
        recovered.database.close()


def test_other_account_cannot_consume_instance_or_inherit_earned_days(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    sign(runtime, token, 1)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token, 1).status_code == 200
        user = runtime.sync(token)["user"]
        instance = int(next(iter(user["consumable"][AP])))
        with runtime.database.transaction() as session:
            accounts.create_account(session, runtime.data, "OtherCheckinDoctor")
        other = login(runtime, name="OtherCheckinDoctor")
        before = runtime.sync(other)["user"]
        assert before["activity"]["CHECKIN_ONLY"][STATIC]["history"] == [1]
        assert use(client, other, instance).status_code == 404
        assert claim(client, other, 1).status_code == 409
        assert runtime.sync(other)["user"] == before
        assert runtime.sync(token)["user"]["consumable"][AP][str(instance)]["count"] == 2


def test_distinct_concurrent_uses_cannot_overspend_instance(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    sign(runtime, token, 1)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token, 1).status_code == 200
        before = runtime.sync(token)["user"]
        instance = int(next(iter(before["consumable"][AP])))
        with ThreadPoolExecutor(max_workers=3) as pool:
            replies = list(pool.map(lambda i: use(client, token, instance, key=f"use-{i}"), range(3)))
        assert sorted(r.status_code for r in replies) == [200, 200, 400]
    after = runtime.sync(token)["user"]
    assert after["status"]["ap"] == before["status"]["ap"] + 240
    assert after["consumable"][AP][str(instance)]["count"] == 0


def test_ended_activity_rejects_new_claim_without_losing_old_retry(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        original = claim(client, token)
        assert original.status_code == 200
        clock(runtime, END)
        before = runtime.sync(token)["user"]
        assert before["activity"]["CHECKIN_ONLY"] == {}
        assert claim(client, token, key="new-after-close").status_code == 409
        assert claim(client, token).json() == original.json()
        assert runtime.sync(token)["user"] == before


def test_supply_last_second_is_usable_then_expires_at_next_second(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    sign(runtime, token, 1)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token, 1).status_code == 200
        instance = int(next(iter(runtime.sync(token)["user"]["consumable"][AP])))
        clock(runtime, EXPIRY)
        assert use(client, token, instance).status_code == 200
        clock(runtime, EXPIRY + 1)
        assert runtime.sync(token)["user"]["consumable"][AP][str(instance)]["count"] == 0
        assert use(client, token, instance, key="expired-new-key").status_code == 409


def test_unknown_and_other_activity_families_are_explicit_errors(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token, activity="no_such_activity").status_code == 404
        assert claim(client, token, activity=LINK).status_code == 501
    assert read_rows(runtime.settings.database_path) == before


@pytest.mark.parametrize(
    "body",
    [
        {"index": -1},
        {"index": True},
        {"index": "0"},
        {"index": 64},
        {"dynOpt": 7},
        {"unknown": "must-not-be-silently-ignored"},
    ],
)
def test_native_schema_rejects_wrong_types_before_writing(checkin_runtime, body):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    before = read_rows(runtime.settings.database_path)
    request = {"activityId": STATIC, "index": 0, "dynOpt": None, **body}
    with TestClient(create_game_app(runtime)) as client:
        reply = client.post(
            "/activity/getActivityCheckInReward", headers={"secret": token, "seqnum": "bad"}, json=request
        )
        assert reply.status_code == 422, reply.text
    assert read_rows(runtime.settings.database_path) == before


def test_multiform_background_still_fails_explicitly_and_preserves_claim_eligibility(tmp_path):
    def special(tables, rules):
        checkin_tables(tables, rules)
        tables["display_meta_table"]["homeBackgroundData"]["homeBgDataList"].append(
            {"bgId": BG, "bgStartTime": NOW, "bgType": "BASE", "isMultiForm": True}
        )
        tables["activity_table"]["activity"]["CHECKIN_ONLY"][STATIC]["checkInList"]["0"]["itemList"].append(
            {"id": BG, "type": "HOME_BACKGROUND", "count": 1}
        )

    runtime = build_runtime(tmp_path, change=special)
    try:
        token = login(runtime)
        runtime.sync(token)
        before = read_rows(runtime.settings.database_path)
        with TestClient(create_game_app(runtime)) as client:
            assert claim(client, token).status_code == 501
        assert read_rows(runtime.settings.database_path) == before
        assert runtime.sync(token)["user"]["activity"]["CHECKIN_ONLY"][STATIC]["history"] == [1]
    finally:
        runtime.database.close()


def test_inventory_and_sanity_overflow_roll_back_entire_transactions(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    with runtime.database.transaction() as session:
        session.get(m.Currency, (1, "4001")).balance = 2_000_000_000
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token).status_code == 400
        assert read_rows(runtime.settings.database_path) == before
        sign(runtime, token, 1)
        assert claim(client, token, 1).status_code == 200
        instance = int(next(iter(runtime.sync(token)["user"]["consumable"][AP])))
        with runtime.database.transaction() as session:
            session.get(m.SanityState, 1).current = 2_000_000_000
        before = read_rows(runtime.settings.database_path)
        assert use(client, token, instance).status_code == 400
        assert read_rows(runtime.settings.database_path) == before


def test_login_and_checkin_voucher_credits_are_validated_together(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        assert (
            client.post(
                "/activity/loginOnly/getReward",
                headers={"secret": token, "seqnum": "shared-credit"},
                json={"activityId": LINK},
            ).status_code
            == 200
        )
        sign(runtime, token, 1)
        assert claim(client, token, 1).status_code == 200
    runtime.database.close()
    # Each claim individually fits a credit of one; their combined provenance requires two.
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("UPDATE timed_gacha_vouchers SET credited=1 WHERE item_id=?", (TICKET_TEN,))
        db.execute("UPDATE inventory_items SET count=1 WHERE item_id=?", (TICKET_TEN,))
    before = read_rows(runtime.settings.database_path)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    assert read_rows(runtime.settings.database_path) == before


def test_native_home_3207_refresh_earns_next_day_without_activity_bit(checkin_runtime):
    from terralocal.server.domain.refresh import HOME_REFRESH_MODULES, Module

    runtime = checkin_runtime
    token = login(runtime)
    before = runtime.sync(token)["user"]
    assert HOME_REFRESH_MODULES == 3207 and not HOME_REFRESH_MODULES & Module.SYNC_ACTIVITY
    clock(runtime, at_day(1))
    with TestClient(create_game_app(runtime)) as client:
        response = client.post("/account/syncStatus", headers={"secret": token}, json={"modules": 3207})
        assert response.status_code == 200, response.text
        after = runtime.sync(token)["user"]
        assert apply(before, response.json()["playerDataDelta"]) == after
        assert after["activity"]["CHECKIN_ONLY"][STATIC]["history"] == [1, 1]
        assert (
            client.post("/account/syncStatus", headers={"secret": token}, json={"modules": 3207}).status_code
            == 200
        )
        assert runtime.sync(token)["user"]["activity"]["CHECKIN_ONLY"][STATIC]["history"] == [1, 1]


def test_extra_is_not_claimable_at_exact_absolute_timestamp(checkin_runtime):
    runtime = checkin_runtime
    token = login(runtime)
    runtime.sync(token)
    sign(runtime, token, 1)
    clock(runtime, at_day(2))
    before = runtime.sync(token)["user"]
    assert before["activity"]["CHECKIN_ONLY"][STATIC]["extraHistory"] == []
    rows_before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token, option="ex").status_code == 409
        assert read_rows(runtime.settings.database_path) == rows_before
        clock(runtime, at_day(2) + 1)
        assert claim(client, token, option="ex").status_code == 200


def test_default_costume_cannot_be_published_as_a_claimable_reward(tmp_path):
    def builtin(tables, rules):
        checkin_tables(tables, rules)
        tables["skin_table"]["charSkins"][SKIN]["isBuySkin"] = False
        tables["skin_table"]["buildinEvolveMap"]["char_synthetic"] = {"0": SKIN}

    with pytest.raises(ValueError, match="签到奖励不能发放默认服装"):
        build_runtime(tmp_path, change=builtin)
