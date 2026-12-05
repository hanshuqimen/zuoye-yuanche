"""SIMPLE tasks use the owned formation recorded in proxy replay admission."""

import pytest
from fastapi.testclient import TestClient
from test_character_templates import BASE, PATCH
from test_module_event_missions import event_task as _event_task
from test_module_event_missions import settle
from test_module_profession_exclusion import mission_id, progress
from test_module_simple_missions import BIND, FALL, telemetry
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin
from test_native_replay import save as save_replay
from test_template_battles import logged
from test_template_formations import body as formation_body
from test_template_formations import save as save_formation
from test_template_module_cumulative import start_payload

from terralocal.server.domain import module_event_missions as events
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m

event_task = _event_task


@pytest.mark.parametrize("event_task", [(BASE, FALL, True), (PATCH, FALL, True),
                                       (BASE, BIND, True), (PATCH, BIND, True)], indirect=True)
def test_simple_proxy_uses_recorded_form_and_first_source(event_task):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        missing = telemetry(key)
        missing["extraBattleInfo"] = []
        first, _, response = settle(client, runtime, token, actor, missing)
        assert response.status_code == 200 and progress(runtime, token, actor)["value"] == 0
        replay = logged(template=actor, skill="skill" if actor == BASE else "patch_second", index=0 if actor == BASE else 1)
        assert save_replay(client, token, first, replay).status_code == 200
        other = PATCH if actor == BASE else BASE
        assert save_formation(client, token, formation_body(current=other, patch_skill=1), seq="edit-away").status_code == 200
        payload = start_payload(template=actor)
        payload["isReplay"], payload["squad"]["name"] = True, None
        reply = begin(client, token, payload, key="proxy-start")
        assert reply.status_code == 200, reply.text
        ident = reply.json()["battleId"]
        reply = complete(client, token, encoded(ident, state=3,
            trace_changes={"stats": telemetry(key, deploy=key == BIND)}), key="proxy-finish")
        assert reply.status_code == 200, reply.text
    assert progress(runtime, token, actor)["value"] == 1
    with runtime.database.transaction(write=False) as session:
        source = session.get(m.BattleSession, ident)
        assert source.native_context["formation_mode"] == "AUTO_BATTLE"
        assert source.native_context["replay_source_battle_id"] == first
        assert source.native_context[events.KEY]["value"]["entries"][0]["operator_id"] == 1
        saved = session.query(m.ModuleMissionProgress).filter_by(mission_id=mission_id(actor)).one()
        assert saved.battle_id == ident
