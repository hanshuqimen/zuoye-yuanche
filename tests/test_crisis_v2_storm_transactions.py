"""Third-season counter receipts through actual mutation and native API boundaries."""

import copy

import pytest
from fastapi.testclient import TestClient
from test_crisis_v2_battle_sessions import begin, pending
from test_crisis_v2_clears import business, finish, map_row, request, setup, source
from test_crisis_v2_native_battles import source as native_source
from test_crisis_v2_native_battles import start
from test_crisis_v2_persistence import rows

from terralocal.server.domain import crisis_v2_clears
from terralocal.server.domain.errors import DomainError
from terralocal.server.main import create_game_app
from terralocal.server.protocol.crisis_v2_counters import STORM_EVENT_CODEC
from terralocal.server.services.runtime import Runtime


def definitions():
    return {ident: {"id": ident, "condition": kind, "paramList": [event, threshold], "sortId": order}
        for order, (ident, kind, event, threshold) in enumerate([
            ("radius", "PassWithEventMore", "lrmm_max_radius", "1"),
            ("slain", "PassWithEventLess", "lrboom_slain", "0"),
            ("push", "PassWithEventMore", "lrchld_push", "1")])}


def tables(*, native=False):
    values = native_source() if native else source()
    for season in values["crisis_v2_server_table"]["seasons"].values():
        for key, detail in season["info"]["mapDetailDataMap"].items():
            if key.endswith("_p"):
                detail["commentDataMap"] = definitions()
    return values


def stats(*, slain=0):
    return {"charStats": [], "extraBattleInfo": {"SIMPLE,,COST": 10,
        "SIMPLE,owned_storm,lrmm_max_radius": 1,
        "SIMPLE,owned_boom,lrboom_slain": slain,
        "SIMPLE,owned_child,lrchld_push": 1}}


def test_storm_clear_rolls_back_all_writes_then_restores_the_exact_receipt(tmp_path):
    runtime, token, payload = setup(tmp_path, tables=tables())
    try:
        ident = begin(runtime, token, payload)["battleId"]
        body = request(ident, payload, stats=stats())
        unchanged = rows(runtime.database.path)

        def fail_after_flush(ctx):
            crisis_v2_clears.finish(ctx, body)
            ctx.session.flush()
            raise DomainError("QA_STORM_ROLLBACK", "owned failure after storm settlement writes")

        with pytest.raises(DomainError, match="after storm"):
            runtime.mutate(token, None, "storm-rollback", "qa-storm-clear", {}, fail_after_flush)
        assert rows(runtime.database.path) == unchanged
        assert pending(runtime, token, ident).battle.state == "STARTED"
        first = finish(runtime, token, body)
        assert first["newComments"] == ["radius", "slain", "push"]
        sealed = copy.deepcopy(pending(runtime, token, ident).battle.settlement)
        assert sealed["counters"]["codec"] == STORM_EVENT_CODEC
        assert business(finish(runtime, token, body, "storm-retry")) == business(first)
        runtime.database.close()
        runtime = Runtime(runtime.settings)
        assert pending(runtime, token, ident).battle.settlement == sealed
        assert map_row(runtime)["comments"] == ["radius", "slain", "push"]
        assert business(finish(runtime, token, body, "storm-after-restart")) == business(first)
        conflict = request(ident, payload, stats=stats(slain=1))
        unchanged = rows(runtime.database.path)
        with pytest.raises(DomainError) as error:
            finish(runtime, token, conflict, "changed-storm-event")
        assert error.value.code == "CRISIS_V2_FINISH_CONFLICT"
        assert rows(runtime.database.path) == unchanged
    finally:
        runtime.database.close()


def test_native_storm_finish_uses_event_counts_and_survives_cold_api_retry(tmp_path):
    runtime, token, payload = setup(tmp_path, tables=tables(native=True))
    try:
        with TestClient(create_game_app(runtime)) as client:
            opened = start(client, token, payload)
            assert opened.status_code == 200, opened.text
            ident = opened.json()["battleId"]
            body = request(ident, payload, stats=stats(slain=1)).model_dump()
            headers = {"secret": token, "seqnum": "native-storm-finish"}
            response = client.post("/crisisV2/battleFinish", json=body, headers=headers)
            assert response.status_code == 200, response.text
            first = response.json()
            assert map_row(runtime)["comments"] == ["radius", "push"]
            assert client.post("/crisisV2/battleFinish", json=body, headers=headers).json() == first
            sealed = copy.deepcopy(pending(runtime, token, ident).battle.settlement)
            assert sealed["counters"]["codec"] == STORM_EVENT_CODEC
        runtime.database.close()
        runtime = Runtime(runtime.settings)
        with TestClient(create_game_app(runtime)) as client:
            response = client.post("/crisisV2/battleFinish", json=body,
                headers={"secret": token, "seqnum": "native-storm-cold-retry"})
            assert response.status_code == 200, response.text
            def selected(value):
                return {key: item for key, item in value.items() if key not in {"playerDataDelta", "revision"}}

            assert selected(response.json()) == selected(first)
            assert pending(runtime, token, ident).battle.settlement == sealed
    finally:
        runtime.database.close()
