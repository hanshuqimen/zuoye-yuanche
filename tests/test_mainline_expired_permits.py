"""Owned QA rewards and time windows for the pinned EP12 expiry contract."""

import copy
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from test_accepted_data import forbid_digest
from test_mainline_records import build_runtime, claim, eligible, login

from terralocal.server.domain.context import Context
from terralocal.server.domain.mainline_records import EXPIRED_PERMIT_POLICY, POLICY
from terralocal.server.gamedata import repository
from terralocal.server.gamedata.mainline_records import PERMIT_ID, PERMIT_ZONE, MainlineRecordCatalog
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

START, END = 1_700_000_000, 1_700_000_999  # Synthetic QA window.


def permit_tables(tables):
    zones = tables["zone_table"]
    for key in ("zones", "mainlineAdditionInfo", "zoneRecordGroupedData", "zoneRecordRewardData"):
        zones[key][PERMIT_ZONE] = zones[key].pop("zone_synthetic")
    zones["mainlineAdditionInfo"][PERMIT_ZONE]["zoneId"] = PERMIT_ZONE
    group = zones["zoneRecordGroupedData"][PERMIT_ZONE]
    group["zoneId"] = PERMIT_ZONE
    for record in group["records"]:
        record["zoneId"] = PERMIT_ZONE
        for view in record["rewards"]:
            if view["bindStageId"] == "record_limited":
                view["recordReward"] = [
                    {"id": PERMIT_ID, "type": "LIMITED_BUFF", "count": 2},
                    {"id": "char_extra", "type": "CHAR", "count": 1},
                    {"id": "furn_synthetic", "type": "FURN", "count": 1},
                    {"id": "avatar_synthetic", "type": "PLAYER_AVATAR", "count": 1},
                    {"id": "material", "type": "MATERIAL", "count": 3},
                    {"id": "4001", "type": "GOLD", "count": 5}]
    for stage in tables["stage_table"]["stages"].values():
        if stage.get("zoneId") == "zone_synthetic":
            stage["zoneId"] = PERMIT_ZONE
    tables["item_table"]["items"][PERMIT_ID] = {
        "itemId": PERMIT_ID, "itemType": "LIMITED_BUFF", "name": "Owned QA permit"}
    tables["stage_table"]["overrideDropInfo"] = {PERMIT_ID: {
        "itemId": PERMIT_ID, "zoneRange": PERMIT_ZONE, "startTs": START, "endTs": END}}


@pytest.fixture(autouse=True)
def no_table_digest(monkeypatch):
    monkeypatch.setattr(repository, "fingerprint", forbid_digest)


@pytest.fixture
def permit_runtime(tmp_path):
    runtime, accepted, tables = build_runtime(tmp_path, change=permit_tables)
    runtime.qa_accepted, runtime.qa_tables = accepted, tables
    yield runtime
    runtime.database.close()


def set_time(runtime, at):
    with runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at = at


def test_expired_permit_does_not_block_permanent_rewards_or_enter_inventory(permit_runtime):
    runtime = permit_runtime
    eligible(runtime)
    token = login(runtime)
    before = runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        response = claim(client, token, ["record_easy", "record_limited"])
    assert response.status_code == 200
    body = response.json()
    assert [(r["id"], r["count"]) for r in body["items"]] == [
        ("material", 2), ("char_extra", 1), ("furn_synthetic", 1),
        ("avatar_synthetic", 1), ("material", 3), ("4001", 5)]
    assert body["items"][1]["charGet"]["isNew"] is True
    after = runtime.sync(token)
    assert apply(before["user"], body["playerDataDelta"]) == after["user"]
    assert after["user"]["dungeon"] == before["user"]["dungeon"]
    assert after["user"]["status"]["ap"] == before["user"]["status"]["ap"]
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.InventoryItem, (1, PERMIT_ID)) is None
        assert session.get(m.MainlineRecordClaim, (1, "record_easy")).policy == POLICY
        record = session.get(m.MainlineRecordClaim, (1, "record_limited"))
        assert record.policy == EXPIRED_PERMIT_POLICY
        assert record.rewards == [{k: v for k, v in item.items() if k != "charGet"}
                                  for item in body["items"][1:]]


@pytest.mark.parametrize("at", [START - 1, START, END])
def test_not_yet_expired_permit_stays_unsupported_atomically(permit_runtime, at):
    runtime = permit_runtime
    eligible(runtime)
    token = login(runtime)
    set_time(runtime, at)
    before = runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        response = claim(client, token, ["record_easy", "record_limited"])
    assert response.status_code == 501
    assert response.json()["error"]["code"] == "MAINLINE_RECORD_REWARD_UNSUPPORTED"
    assert runtime.sync(token) == before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.MainlineRecordClaim).count() == session.query(m.Receipt).count() == 0


def test_end_plus_one_second_and_rewound_cold_retry_keep_original_receipt(permit_runtime):
    runtime = permit_runtime
    eligible(runtime)
    token = login(runtime)
    set_time(runtime, END + 1)
    with TestClient(create_game_app(runtime)) as client:
        response = claim(client, token, ["record_limited"])
        assert response.status_code == 200
    result = response.json()
    set_time(runtime, START)
    runtime.database.close()
    restarted = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        with TestClient(create_game_app(restarted)) as client:
            assert claim(client, token, ["record_limited"]).json() == result
            retry = claim(client, token, ["record_limited"], key="rewound-new-sequence")
            assert retry.status_code == 200 and retry.json()["items"] == []
        with restarted.database.transaction(write=False) as session:
            assert session.get(m.MainlineRecordClaim, (1, "record_limited")).claimed_at == END + 1
            assert session.get(m.InventoryItem, (1, PERMIT_ID)) is None
            assert session.query(m.Operator).filter_by(char_id="char_extra").count() == 1
    finally:
        restarted.database.close()


def test_expired_pack_and_all_ownership_roll_back_if_a_later_item_overflows(permit_runtime):
    runtime = permit_runtime
    eligible(runtime)
    with runtime.database.transaction() as session:
        Context(session, runtime.data, 1).change_item("material", 2_000_000_000)
    token = login(runtime)
    before = runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        response = claim(client, token, ["record_limited"])
    assert response.status_code == 400 and response.json()["error"]["code"] == "INVENTORY_LIMIT"
    assert runtime.sync(token) == before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.MainlineRecordClaim).count() == session.query(m.MainlineRecordAvatar).count() == 0
        assert session.query(m.Operator).filter_by(char_id="char_extra").count() == 0


@pytest.mark.parametrize("field,value", [("itemId", "different"), ("zoneRange", "other_zone"),
    ("startTs", True), ("endTs", "1700000999"), ("startTs", END + 1), ("endTs", -1)])
def test_invalid_pinned_window_is_rejected(permit_runtime, field, value):
    tables = copy.deepcopy(permit_runtime.qa_tables)
    tables["stage_table"]["overrideDropInfo"][PERMIT_ID][field] = value
    with pytest.raises(ValueError, match="许可证"):
        MainlineRecordCatalog(tables["zone_table"], tables["stage_table"]["stages"],
                              tables["stage_table"]["overrideDropInfo"])


@pytest.mark.parametrize("change", ["missing-window", "another-limited-item", "another-zone"])
def test_expiry_requires_the_specific_item_zone_and_window(tmp_path, change):
    def modify(tables):
        permit_tables(tables)
        if change == "missing-window":
            tables["stage_table"].pop("overrideDropInfo")
        elif change == "another-limited-item":
            group = tables["zone_table"]["zoneRecordGroupedData"][PERMIT_ZONE]
            group["records"][-1]["rewards"][0]["recordReward"][0]["id"] = "permit"
        else:
            zones = tables["zone_table"]
            for key in ("zones", "mainlineAdditionInfo", "zoneRecordGroupedData", "zoneRecordRewardData"):
                zones[key]["other_zone"] = zones[key].pop(PERMIT_ZONE)
            zones["mainlineAdditionInfo"]["other_zone"]["zoneId"] = "other_zone"
            group = zones["zoneRecordGroupedData"]["other_zone"]
            group["zoneId"] = "other_zone"
            for record in group["records"]:
                record["zoneId"] = "other_zone"
            for stage in tables["stage_table"]["stages"].values():
                if stage.get("zoneId") == PERMIT_ZONE:
                    stage["zoneId"] = "other_zone"
    runtime, _, _ = build_runtime(tmp_path, change=modify)
    try:
        eligible(runtime)
        token = login(runtime)
        before = runtime.sync(token)
        with TestClient(create_game_app(runtime)) as client:
            response = claim(client, token, ["record_easy", "record_limited"])
        assert response.status_code == 501
        assert runtime.sync(token) == before
    finally:
        runtime.database.close()


@pytest.mark.parametrize("damage", ["time", "payout", "policy"])
def test_expiry_receipt_tampering_is_rejected_before_database_changes(permit_runtime, damage):
    runtime = permit_runtime
    eligible(runtime)
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token, ["record_limited"]).status_code == 200
    runtime.database.close()
    path = runtime.database.path
    with sqlite3.connect(path) as db:
        if damage == "time":
            db.execute("UPDATE mainline_record_claims SET claimed_at=?", (END,))
        elif damage == "payout":
            row = db.execute("SELECT rewards FROM mainline_record_claims").fetchone()[0]
            rewards = json.loads(row) + [{"id": PERMIT_ID, "type": "LIMITED_BUFF", "count": 2}]
            db.execute("UPDATE mainline_record_claims SET rewards=?", (json.dumps(rewards),))
        else:
            db.execute("UPDATE mainline_record_claims SET policy=?", (POLICY,))
    before = path.read_bytes()
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    assert path.read_bytes() == before
