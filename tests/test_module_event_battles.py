"""Event thresholds qualify individual owned battles, not raw cumulative counts."""

from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from test_character_templates import BASE, PATCH, qualify
from test_module_catalog import write_tables
from test_module_profession_exclusion import mission_id, progress
from test_module_profession_exclusion import tables as profession_tables
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, login
from test_template_formations import body as formation_body
from test_template_formations import save as save_formation
from test_template_module_cumulative import start_payload

from terralocal.config import Settings
from terralocal.server.domain import accounts
from terralocal.server.gamedata import import_data
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture(params=[(BASE, "fall"), (PATCH, "fall"), (BASE, "death"),
                        (PATCH, "death"), (BASE, "retrigger")])
def threshold_task(tmp_path, request):
    actor, kind = request.param[:2]
    proxy = len(request.param) == 3 and request.param[2]
    tables = profession_tables(actor, proxy=proxy)
    key = {"fall": "SIMPLE,*,fall_down", "death": "DEATHDETAIL," + actor + ",drone",
           "retrigger": "SIMPLE," + actor + ",retrigger_skill"}[kind]
    tables["uniequip_table"]["missionList"][mission_id(actor)].update(
        template="EquipmentEventBattleMore", paramList=["2", actor, key, "3"],
        jumpStageId=None, desc="Authored two qualifying battles, each with three selected events")
    write_tables(tmp_path / "source", tables)
    manifest = import_data(tmp_path / "source", tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    runtime = Runtime(settings)
    runtime.drop_rules = {stage: {"rewards": [], "first_rewards": []} for stage in ("test_1", "test_2")}
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 1_800_000_000
        accounts.create_account(session, runtime.data, "Doctor")
        operator = session.get(m.Operator, 1)
        operator.evolve_phase, operator.level = 2, 4
        session.get(m.SanityState, 1).current = 200
        session.add(m.InventoryItem(account_id=1, item_id="material", count=20))
        if proxy:
            session.add(m.StageProgress(account_id=1, stage_id="tr_06", stars=2, unlocked=True))
    qualify(runtime, at=1_800_000_000)
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body(current=actor, patch_skill=1)).status_code == 200
    yield runtime, token, actor, key, kind
    runtime.database.close()


def telemetry(key, count=3, *, deploy=True):
    result = {"extraBattleInfo": [{"Key": key, "Value": count}]}
    if deploy:
        result["charStats"] = [{"Key": {"charId": BASE, "counterType": "SPAWN"}, "Value": 1}]
    return result


def settle(client, token, actor, key, *, count=3, name="first", state=3, deploy=True, stats=None):
    response = begin(client, token, start_payload(template=actor), key="start-" + name)
    assert response.status_code == 200, response.text
    ident = response.json()["battleId"]
    trace = telemetry(key, count, deploy=deploy) if stats is None else stats
    response = complete(client, token, encoded(ident, state=state, trace_changes={"stats": trace}),
                        key="finish-" + name)
    return ident, response


def test_battle_threshold_progress_is_one_per_qualifying_clear_and_survives_restart(threshold_task):
    runtime, token, actor, key, kind = threshold_task
    with TestClient(create_game_app(runtime)) as client:
        response = begin(client, token, start_payload(template=actor), key="start-first")
        assert response.status_code == 200, response.text
        first = response.json()["battleId"]
        before = runtime.sync(token)["user"]
        response = complete(client, token, encoded(first, state=3,
            trace_changes={"stats": telemetry(key, 15000, deploy=kind != "fall")}), key="finish-first")
        assert response.status_code == 200, response.text
        assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
        assert progress(runtime, token, actor) == {"value": 1, "target": 2}
        assert complete(client, token, encoded(first, state=3,
            trace_changes={"stats": telemetry(key, 15000, deploy=kind != "fall")}), key="retry").status_code == 200
        assert progress(runtime, token, actor)["value"] == 1
    held = deepcopy(runtime.sync(token)["user"])
    runtime.database.close()
    cold = Runtime(runtime.settings)
    cold.drop_rules = runtime.drop_rules
    try:
        assert cold.sync(token)["user"] == held
        with TestClient(create_game_app(cold)) as client:
            latest, response = settle(client, token, actor, key, name="second")
            assert response.status_code == 200, response.text
            assert progress(cold, token, actor) == {"value": 2, "target": 2}
            assert settle(client, token, actor, key, count=300, name="after-completion")[1].status_code == 200
        with cold.database.transaction(write=False) as session:
            events = session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).all()
            assert len(events) == 2 and sorted(e.observed_count for e in events) == [3, 15000]
            assert session.query(m.ModuleMissionProgress).filter_by(mission_id=mission_id(actor)).one().battle_id == latest
    finally:
        cold.database.close()


def test_subthreshold_counts_cannot_accumulate_across_battles(threshold_task):
    runtime, token, actor, key, _ = threshold_task
    with TestClient(create_game_app(runtime)) as client:
        for name in ("below-a", "below-b"):
            assert settle(client, token, actor, key, count=2, name=name)[1].status_code == 200
    assert progress(runtime, token, actor) == {"value": 0, "target": 2}


def test_fall_requires_formation_but_other_selected_events_require_deployment(threshold_task):
    runtime, token, actor, key, kind = threshold_task
    with TestClient(create_game_app(runtime)) as client:
        assert settle(client, token, actor, key, deploy=False)[1].status_code == 200
    assert progress(runtime, token, actor)["value"] == (1 if kind == "fall" else 0)


@pytest.mark.parametrize("state", [1, 2])
def test_failure_is_not_a_qualifying_clear_but_two_star_is(threshold_task, state):
    runtime, token, actor, key, _ = threshold_task
    with TestClient(create_game_app(runtime)) as client:
        assert settle(client, token, actor, key, state=state)[1].status_code == 200
    assert progress(runtime, token, actor)["value"] == (1 if state == 2 else 0)
