"""The two source codecs must coexist without merging or double credit."""

import pytest
import test_module_damage as fixtures
from fastapi.testclient import TestClient
from test_character_templates import BASE

from terralocal.server.domain import module_damage
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime

damage_task = fixtures.damage_task


@pytest.mark.parametrize("damage_task", [(BASE, "EquipmentDamageTotalWithToken", 0, False, True)], indirect=True)
def test_root_and_token_facts_credit_distinct_rules_in_one_transaction(damage_task):
    runtime, secret, actor, _, _ = damage_task
    stats = fixtures.telemetry("EquipmentDamageTotal", 0, 1.25)
    stats["extraBattleInfo"] = {"OUTPUT_DAMAGE_TOTAL," + BASE: -2, "OUTPUT_DAMAGE_TOTAL,token_synthetic": -1}
    with TestClient(create_game_app(runtime)) as client:
        ident, _, reply = fixtures.settle(client, damage_task, stats=stats)
        assert reply.status_code == 200, reply.text
    equipment = runtime.sync(secret)["user"]["equipment"]["missions"]
    assert equipment["module_mission"] == {"value": 3, "target": 5}
    assert equipment["root_damage_task"] == {"value": 1, "target": 5}
    with runtime.database.transaction(write=False) as session:
        source = session.get(m.BattleSession, ident)
        assert source.native_context[module_damage.FACTS]["values"][0]["totals"][0] == "-1.25"
        assert len(source.native_context[module_damage.OUTPUT_FACTS]["values"]) == 2
        quantities = {r["mission_id"]: r["quantity"] for r in source.native_context[module_damage.LEDGER]["entries"]}
        assert quantities == {"module_mission": "3", "root_damage_task": "1.25"}
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(secret)["user"]["equipment"]["missions"] == equipment
    finally:
        cold.database.close()


@pytest.mark.parametrize("damage_task", [(BASE, "EquipmentDamageTotalWithToken", 0, False, False, False)], indirect=True)
def test_legacy_data_without_log_configuration_does_not_invent_task_sources(damage_task):
    runtime, secret, actor, _, _ = damage_task
    stats = {"extraBattleInfo": {"OUTPUT_DAMAGE_TOTAL," + BASE: -5, "OUTPUT_DAMAGE_TOTAL,token_synthetic": -5}}
    with TestClient(create_game_app(runtime)) as client:
        ident, _, reply = fixtures.settle(client, damage_task, stats=stats)
        assert reply.status_code == 200, reply.text
    assert runtime.sync(secret)["user"]["equipment"]["missions"]["module_mission"] == {"value": 0, "target": 5}
    with runtime.database.transaction(write=False) as session:
        assert module_damage.OUTPUT_FACTS not in session.get(m.BattleSession, ident).native_context
    runtime.database.close()
    cold = Runtime(runtime.settings)
    cold.database.close()
