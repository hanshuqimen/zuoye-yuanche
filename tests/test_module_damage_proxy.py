"""Damage uses the owned recorded form, even after current squad changes."""

import pytest
import test_module_damage as fixtures
from fastapi.testclient import TestClient
from test_character_templates import BASE, PATCH
from test_module_profession_exclusion import mission_id, progress
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin
from test_native_replay import save as save_replay
from test_template_battles import logged
from test_template_formations import body as formation_body
from test_template_formations import save as save_formation
from test_template_module_cumulative import start_payload

from terralocal.server.domain import module_damage
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime

damage_task = fixtures.damage_task


@pytest.mark.parametrize("damage_task", [(BASE, "EquipmentDamageTotal", 0, True),
                                       (PATCH, "EquipmentDamageTotal", 0, True)], indirect=True)
def test_proxy_uses_recorded_damage_form_and_persists_parent(damage_task):
    runtime, token, actor, kind, index = damage_task
    with TestClient(create_game_app(runtime)) as client:
        first, _, reply = fixtures.settle(client, damage_task)
        assert reply.status_code == 200
        replay = logged(template=actor, skill="skill" if actor == BASE else "patch_second", index=0 if actor == BASE else 1)
        assert save_replay(client, token, first, replay).status_code == 200
        other = PATCH if actor == BASE else BASE
        assert save_formation(client, token, formation_body(current=other, patch_skill=1), seq="other-form").status_code == 200
        payload = start_payload(template=actor)
        payload["isReplay"], payload["squad"]["name"] = True, None
        reply = begin(client, token, payload, key="proxy-start")
        assert reply.status_code == 200, reply.text
        last = reply.json()["battleId"]
        reply = complete(client, token, encoded(last, state=3,
            trace_changes={"stats": fixtures.telemetry(kind, index, 2)}), key="proxy-finish")
        assert reply.status_code == 200, reply.text
    assert progress(runtime, token, actor) == {"value": 5, "target": 5}
    with runtime.database.transaction(write=False) as session:
        source = session.get(m.BattleSession, last)
        assert source.native_context["formation_mode"] == "AUTO_BATTLE"
        assert source.native_context["replay_source_battle_id"] == first
        ledger = source.native_context[module_damage.LEDGER]["entries"]
        assert ledger[0]["parent_battle_id"] == first
        assert session.query(m.ModuleMissionProgress).filter_by(mission_id=mission_id(actor)).one().battle_id == last
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert progress(cold, token, actor)["value"] == 5
    finally:
        cold.database.close()
