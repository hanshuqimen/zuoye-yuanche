"""Cumulative events consume the owned formation in the saved proxy replay."""

import pytest
import test_module_event_total as fixtures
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

from terralocal.server.domain import module_event_totals as totals
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m

total_task = fixtures.total_task


@pytest.mark.parametrize("total_task", [(BASE, "death", True), (PATCH, "death", True),
                                       (BASE, "projectile", True), (BASE, "spawn", True)], indirect=True)
def test_proxy_credits_recorded_form_instead_of_current_squad(total_task):
    runtime, token, actor, key = total_task
    with TestClient(create_game_app(runtime)) as client:
        first, _, reply = fixtures.settle(client, runtime, token, actor, key)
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
            trace_changes={"stats": fixtures.telemetry(key, 2)}), key="proxy-finish")
        assert reply.status_code == 200, reply.text
    assert progress(runtime, token, actor) == {"value": 5, "target": 5}
    with runtime.database.transaction(write=False) as session:
        source = session.get(m.BattleSession, last)
        assert source.native_context["formation_mode"] == "AUTO_BATTLE"
        assert source.native_context["replay_source_battle_id"] == first
        assert source.native_context[totals.KEY]["value"]["entries"][0]["operator_id"] == 1
        assert session.query(m.ModuleMissionProgress).filter_by(mission_id=mission_id(actor)).one().battle_id == last
