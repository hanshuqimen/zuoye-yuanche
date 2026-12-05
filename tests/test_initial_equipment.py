"""Explicitly owned initial gear is selectable, without inventing entitlement."""

import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_equipment_battles import battle_body, formation, replay, source_row
from test_equipment_selection import choose
from test_module_unlock import unlock_runtime as unlock_runtime
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, login
from test_native_battle_usage import database_rows
from test_native_replay import save

from terralocal.server.domain import module_equipment
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.backups import backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime

pytestmark = pytest.mark.parametrize("unlock_runtime", ["equipment"], indirect=True)


def own_initial(runtime):
    # Authored already-owned state; acquisition/automatic entitlement is not claimed.
    with runtime.database.transaction() as session:
        session.add(m.OperatorModule(operator_id=1, module_id="module_initial", level=1, unlocked=True))


def test_owned_initial_selection_full_delta_retry_and_cold(unlock_runtime):
    runtime = unlock_runtime
    own_initial(runtime)
    token = login(runtime)
    before = runtime.sync(token)["user"]
    rows = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        reply = choose(client, token, equipId="module_initial")
        assert reply.status_code == 200, reply.text
        after = runtime.sync(token)["user"]
        assert apply(before, reply.json()["playerDataDelta"]) == after
        char = after["troop"]["chars"]["1"]
        assert char["currentEquip"] == "module_initial"
        assert char["equip"]["module_initial"] == {"hide": False, "locked": False, "level": 1}
        assert choose(client, token, equipId="module_initial").json() == reply.json()
        for name in ("currencies", "inventory_items", "operator_modules"):
            assert database_rows(runtime)[name] == rows[name]
    saved = runtime.sync(token)["user"]
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(token)["user"] == saved
        with TestClient(create_game_app(cold)) as client:
            rows = database_rows(cold)
            assert choose(client, token, "initial-cold", equipId="module_initial").status_code == 200
            for name in ("currencies", "inventory_items", "operator_modules", "domain_events"):
                assert database_rows(cold)[name] == rows[name]
    finally:
        cold.database.close()


def test_missing_or_locked_initial_never_granted_by_sync_or_selection(unlock_runtime):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert "module_initial" not in runtime.sync(token)["user"]["troop"]["chars"]["1"]["equip"]
        before = database_rows(runtime)
        assert choose(client, token, equipId="module_initial").status_code == 409
        assert database_rows(runtime) == before
        with runtime.database.transaction() as session:
            session.add(m.OperatorModule(operator_id=1, module_id="module_initial", level=0, unlocked=False))
        before = database_rows(runtime)
        assert choose(client, token, equipId="module_initial").status_code == 409
        assert database_rows(runtime) == before


def test_owned_initial_concurrent_retry_emits_one_selection(unlock_runtime):
    runtime = unlock_runtime
    own_initial(runtime)
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda n: choose(client, token, f"initial-{n}", equipId="module_initial"), range(6)))
        assert all(reply.status_code == 200 for reply in replies)
    with runtime.database.transaction(write=False) as session:
        events = session.query(m.DomainEvent).filter_by(event_type="OperatorModuleSelected").all()
        assert len(events) == 1 and events[0].payload["module_id"] == "module_initial"


@pytest.mark.parametrize("changes,status", [({"templateId": "template_synthetic"}, 503), ({"charInstId": 2}, 404)])
def test_owned_initial_still_obeys_template_and_owner_boundaries(unlock_runtime, changes, status):
    runtime = unlock_runtime
    own_initial(runtime)
    token = login(runtime)
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert choose(client, token, equipId="module_initial", **changes).status_code == status
    assert database_rows(runtime) == before


@pytest.mark.parametrize("target", [1, 2, 3])
def test_owned_initial_does_not_use_advanced_upgrade_rules(unlock_runtime, target):
    runtime = unlock_runtime
    own_initial(runtime)
    token = login(runtime)
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        response = client.post("/charBuild/upgradeEquipment", headers={"secret": token, "seqnum": "initial-upgrade"},
                               json={"charInstId": 1, "templateId": None, "equipId": "module_initial", "targetLevel": target})
        assert response.status_code == 501
    assert database_rows(runtime) == before


def test_initial_default_squad_battle_and_replay_keep_owned_level_one(unlock_runtime):
    runtime = unlock_runtime
    own_initial(runtime)
    token = login(runtime)
    with runtime.database.transaction() as session:
        session.add(m.OperatorModule(operator_id=1, module_id="module_owned", level=2, unlocked=True))
    with TestClient(create_game_app(runtime)) as client:
        assert choose(client, token, equipId="module_initial").status_code == 200
        assert formation(client, token, "module_initial").status_code == 200
        assert choose(client, token, "new-advanced-default").status_code == 200
        assert runtime.sync(token)["user"]["troop"]["squads"]["0"]["slots"][0]["currentEquip"] == "module_initial"
        started = begin(client, token, battle_body("module_initial"), "initial-battle")
        assert started.status_code == 200, started.text
        ident = started.json()["battleId"]
        frozen = source_row(runtime, ident)
        assert frozen["squad"][0]["uniequipId"] == "module_initial"
        assert frozen["squad"][0]["uniequipLevel"] == 1
        assert frozen["context"][module_equipment.KEY]["policy"] == module_equipment.POLICY
        assert complete(client, token, encoded(ident, state=3), "initial-finish").status_code == 200
        completed = source_row(runtime, ident)
        assert completed["squad"] == frozen["squad"]
        assert all(completed["context"][key] == value for key, value in frozen["context"].items())
        assert save(client, token, ident, replay("module_initial", 1)).status_code == 200


@pytest.mark.parametrize("level", [0, 2, 3, True])
def test_initial_snapshot_only_supports_explicit_level_one(unlock_runtime, level):
    with pytest.raises(ValueError):
        module_equipment.from_snapshot(unlock_runtime.data, {"charId": "char_synthetic", "uniequipId": "module_initial", "uniequipLevel": level})


@pytest.mark.parametrize("legacy,module,accepted", [(True, "module_owned", True), (False, "module_initial", True), (True, "module_initial", False)])
def test_initial_snapshot_version_does_not_reinterpret_advanced_only_history(unlock_runtime, legacy, module, accepted):
    squad = [{"charId": "char_synthetic", "uniequipId": module, "uniequipLevel": 1}]
    policy = "owned-advanced-equipment-snapshot-v1" if legacy else module_equipment.POLICY
    source = SimpleNamespace(squad_snapshot=squad, native_context={module_equipment.KEY: {"policy": policy, "hash": fingerprint(squad)}})
    if accepted:
        module_equipment.validate_battle(unlock_runtime.data, source)
    else:
        with pytest.raises(ValueError):
            module_equipment.validate_battle(unlock_runtime.data, source)


@pytest.mark.parametrize("policy", [[], {}, 0, None, "unknown-policy"])
def test_initial_snapshot_malformed_policy_rejected(unlock_runtime, policy):
    squad = [{"charId": "char_synthetic", "uniequipId": "module_initial", "uniequipLevel": 1}]
    source = SimpleNamespace(squad_snapshot=squad, native_context={module_equipment.KEY: {"policy": policy, "hash": fingerprint(squad)}})
    with pytest.raises(ValueError):
        module_equipment.validate_battle(unlock_runtime.data, source)


def test_initial_save_round_trip_and_invalid_level_readonly_preflight(unlock_runtime, tmp_path):
    runtime = unlock_runtime
    own_initial(runtime)
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert choose(client, token, equipId="module_initial").status_code == 200
    expected = runtime.sync(token)["user"]
    before = database_rows(runtime)
    backup = backup_existing_save(runtime.settings)
    recovered = tmp_path / "initial-recovered.sqlite3"
    recover_backup(runtime.settings, backup["name"], recovered)
    with sqlite3.connect(recovered) as db:
        for key in ("operators", "operator_modules", "squad_slots", "domain_events", "receipts"):
            assert db.execute('SELECT * FROM "' + key + '" ORDER BY rowid').fetchall() == before[key]
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(token)["user"] == expected
    finally:
        cold.database.close()
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("UPDATE operator_modules SET level=2 WHERE module_id='module_initial'")
    raw = runtime.settings.database_path.read_bytes()
    with pytest.raises(ValueError, match="模组保存无法验证"):
        Runtime(runtime.settings)
    assert hashlib.sha256(runtime.settings.database_path.read_bytes()).digest() == hashlib.sha256(raw).digest()
