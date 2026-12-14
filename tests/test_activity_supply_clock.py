"""Clock rewinds neither spend before a grant nor advance natural regeneration."""
import pytest
from fastapi.testclient import TestClient
from test_activity_checkin_transactions import AP, at_day, checkin_tables, claim, sign, use
from test_activity_login_transactions import read_rows
from test_limited_headhunting_transactions import build_runtime, clock, login

from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


@pytest.fixture
def supply_runtime(tmp_path):
    runtime = build_runtime(tmp_path, change=checkin_tables)
    token = login(runtime)
    runtime.sync(token)
    sign(runtime, token, 1)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token, 1).status_code == 200
    yield runtime, token
    runtime.database.close()


def test_supply_use_preserves_future_regeneration_anchor_and_retry_is_not_another_dose(supply_runtime):
    runtime, token = supply_runtime
    at = at_day(1)
    with runtime.database.transaction() as session:
        state = session.get(m.SanityState, 1)
        state.current, state.last_recovery_at = 20, at+600
    clock(runtime, at+60)
    before = runtime.sync(token)["user"]
    instance = int(next(iter(before["consumable"][AP])))
    with TestClient(create_game_app(runtime)) as client:
        response = use(client, token, instance)
        assert response.status_code == 200, response.text
        after = runtime.sync(token)["user"]
        assert after["status"]["ap"] == 140
        assert apply(before, response.json()["playerDataDelta"]) == after
        assert use(client, login(runtime), instance).json() == response.json()
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.SanityState, 1).last_recovery_at == at+600
        source = session.query(m.ActivityRewardSupply).filter_by(consumable_id=instance).one()
        assert source.spent == 1 and session.get(m.Consumable, instance).count == 1


def test_supply_use_before_its_recorded_receipt_rolls_back_all_tables(supply_runtime):
    runtime, token = supply_runtime
    instance = int(next(iter(runtime.sync(token)["user"]["consumable"][AP])))
    clock(runtime, at_day(1)-1)
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        response = use(client, token, instance)
        assert response.status_code == 409 and response.json()["error"]["code"] == "ACTIVITY_SUPPLY_BEFORE_RECEIPT"
    assert read_rows(runtime.settings.database_path) == before
