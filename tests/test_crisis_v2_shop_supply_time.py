"""Native permanent supply dates: debit boundary, retry and rewind behavior."""

import json

import pytest
from crisis_v2_qa import set_time
from fastapi.testclient import TestClient
from test_crisis_v2_coin_missions import balances
from test_crisis_v2_native_shop import BUY, FILE, LIST, credit, prepare, send
from test_crisis_v2_persistence import rows

from terralocal.server.main import create_game_app
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


def prepared(directory, *, supply=None, good="materials", seasonal=False):
    runtime, token = prepare(directory)
    settings = runtime.settings
    due = runtime.data.crisis_v2.seasons["season_a"].end + 1 if supply is None else supply
    path = settings.data_dir / FILE
    catalog = json.loads(path.read_text("utf8"))
    offers = catalog["seasons"]["season_a"]["goods"] if seasonal else catalog["permanent"]
    next(row for row in offers if row["goodId"] == good)["itemSupplyTime"] = due
    runtime.database.close()
    path.write_text(json.dumps(catalog), "utf8")
    return Runtime(settings), token, due


def test_future_permanent_cannot_be_bought_by_direct_api_before_supply(tmp_path):
    runtime, token, due = prepared(tmp_path)
    try:
        with TestClient(create_game_app(runtime)) as client:
            credit(client, token)
            set_time(runtime, due - 1)
            listing = send(client, token, "future-list", path=LIST).raise_for_status().json()
            offer = next(row for row in listing["permanent"] if row["goodId"] == "materials")
            assert offer["itemSupplyTime"] == due and offer["availCount"] == 3
            unchanged = rows(runtime.database.path)
            response = send(client, token, "too-early")
            assert response.status_code == 409, response.text
            assert response.json()["error"]["code"] == "CRISIS_V2_NATIVE_SHOP_NOT_SUPPLIED"
            assert rows(runtime.database.path) == unchanged
    finally:
        runtime.database.close()


@pytest.mark.parametrize("offset", [0, 1])
def test_exact_supply_second_and_later_allow_normal_debit_and_full_delta(tmp_path, offset):
    runtime, token, due = prepared(tmp_path)
    try:
        with TestClient(create_game_app(runtime)) as client:
            credit(client, token)
            set_time(runtime, due + offset)
            before = runtime.sync(token)["user"]
            balance = balances(runtime)
            result = send(client, token, "supplied").raise_for_status().json()
            assert apply(before, result["playerDataDelta"]) == runtime.sync(token)["user"]
            assert balances(runtime)["shop"] == balance["shop"] - 2
            assert balances(runtime)["material"] == balance["material"] + 2
            assert send(client, token, "supplied").json() == result
    finally:
        runtime.database.close()


@pytest.mark.parametrize("supply", [-1, 0])
def test_unscheduled_existing_permanents_keep_their_current_purchase_behavior(tmp_path, supply):
    runtime, token, _ = prepared(tmp_path, supply=supply)
    try:
        with TestClient(create_game_app(runtime)) as client:
            credit(client, token)
            assert send(client, token, "unscheduled").status_code == 200
    finally:
        runtime.database.close()


def test_rewind_preserves_sealed_purchase_but_rejects_a_new_early_intent_after_cold_start(tmp_path):
    runtime, token, due = prepared(tmp_path)
    settings = runtime.settings
    try:
        with TestClient(create_game_app(runtime)) as client:
            credit(client, token)
            set_time(runtime, due)
            first = send(client, token, "original").raise_for_status().json()
            set_time(runtime, due - 1)
        runtime.database.close()
        runtime = Runtime(settings)
        with TestClient(create_game_app(runtime)) as client:
            balance = balances(runtime)
            assert send(client, token, "original").json() == first
            assert balances(runtime) == balance
            unchanged = rows(runtime.database.path)
            response = send(client, token, "new-early-intent")
            assert response.status_code == 409, response.text
            assert response.json()["error"]["code"] == "CRISIS_V2_NATIVE_SHOP_NOT_SUPPLIED"
            assert rows(runtime.database.path) == unchanged
            set_time(runtime, due)
            send(client, token, "next-supplied-intent").raise_for_status()
            assert balances(runtime)["shop"] == balance["shop"] - 2
            assert balances(runtime)["material"] == balance["material"] + 2
    finally:
        runtime.database.close()


def test_season_window_is_not_replaced_by_the_permanent_item_supply_flag(tmp_path):
    runtime, token, _ = prepared(tmp_path, good="records", seasonal=True)
    try:
        with TestClient(create_game_app(runtime)) as client:
            credit(client, token)
            assert send(client, token, "season-window", good="records", perm=0, path=BUY).status_code == 200
    finally:
        runtime.database.close()
