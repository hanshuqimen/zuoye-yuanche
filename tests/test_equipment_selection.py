"""Owned advanced selection must reach delta/cold state without buying twice."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from test_module_unlock import earn, unlock
from test_module_unlock import unlock_runtime as unlock_runtime
from test_native_battle_start import login
from test_native_battle_usage import database_rows

from terralocal.server.domain import accounts
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.runtime import Runtime


def choose(client,token,seq="choose-equipment",**changes):
    return client.post("/charBuild/setEquipment",headers={"secret":token,"seqnum":seq},json={
        "charInstId":1,"templateId":None,"equipId":"module_owned",**changes})


def test_owned_selection_delta_cold_and_new_sequence_do_not_charge(unlock_runtime):
    runtime = unlock_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        earn(client,runtime,token)
        assert unlock(client,token).status_code == 200
        before = runtime.sync(token)["user"]
        rows = database_rows(runtime)
        response = choose(client,token)
        assert response.status_code == 200,response.text
        after = runtime.sync(token)["user"]
        assert apply(before,response.json()["playerDataDelta"]) == after
        assert after["troop"]["chars"]["1"]["currentEquip"] == "module_owned"
        assert choose(client,token).json() == response.json()
        for name in ("currencies","inventory_items","operator_modules"):
            assert database_rows(runtime)[name] == rows[name]
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(token)["user"]["troop"]["chars"]["1"]["currentEquip"] == "module_owned"
        before = database_rows(cold)
        with TestClient(create_game_app(cold)) as client:
            assert choose(client,token,"cold-new-sequence").status_code == 200
        after = database_rows(cold)
        for name in ("currencies","inventory_items","operator_modules","domain_events"):
            assert after[name] == before[name]
    finally:
        cold.database.close()


@pytest.mark.parametrize("changes",[{"charInstId":True},{"equipId":""},{"templateId":False},{"unknown":1}])
def test_equipment_request_stays_strict(unlock_runtime,changes):
    runtime = unlock_runtime
    token = login(runtime)
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert choose(client,token,**changes).status_code == 422
    assert database_rows(runtime) == before


def test_unowned_locked_initial_template_and_foreign_selections_do_not_write(unlock_runtime):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "Other")
        other = accounts.login(session, runtime.settings, name="Other")["secret"]
    with TestClient(create_game_app(runtime)) as client:
        before = database_rows(runtime)
        assert choose(client,token).status_code == 409
        assert database_rows(runtime) == before
        with runtime.database.transaction() as session:
            session.add(m.OperatorModule(operator_id=1, module_id="module_owned", level=0, unlocked=False))
        for changes, auth, status in [({},token,409), ({"equipId":"unknown"},token,404),
                ({"equipId":"module_initial"},token,409), ({"templateId":"char_synthetic"},token,503),
                ({},other,404), ({"charInstId":2},token,404), ({"charInstId":2},other,409)]:
            before = database_rows(runtime)
            assert choose(client,auth,**changes).status_code == status
            assert database_rows(runtime) == before


def test_concurrent_distinct_sequences_and_relogin_emit_one_selection(unlock_runtime):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime)) as client:
        earn(client,runtime,token)
        assert unlock(client,token).status_code == 200
        before = database_rows(runtime)
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda n:choose(client,token,f"select-{n}"),range(6)))
        assert all(reply.status_code == 200 for reply in replies)
        relogin = login(runtime)
        assert choose(client,relogin,"new-login").status_code == 200
        after = database_rows(runtime)
        for key in ("operator_modules","inventory_items","currencies","squad_slots"):
            assert after[key] == before[key]
        assert len(after["domain_events"]) == len(before["domain_events"])+1


def test_failed_response_rolls_back_selection_event_and_receipt(unlock_runtime,monkeypatch):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime),raise_server_exceptions=False) as client:
        earn(client,runtime,token)
        assert unlock(client,token).status_code == 200
        original = SyncDataAssembler.assemble

        def fail_after_selection(self):
            if self.ctx.operator(1).current_module:
                raise RuntimeError("Authored post-selection failure")
            return original(self)

        before = database_rows(runtime)
        with monkeypatch.context() as patch:
            patch.setattr(SyncDataAssembler,"assemble",fail_after_selection)
            assert choose(client,token).status_code == 500
        assert database_rows(runtime) == before
        assert choose(client,token).status_code == 200
