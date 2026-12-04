"""Owned ordinary module traffic, frozen source levels and replay fallback."""

import hashlib
import json
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from test_equipment_selection import choose
from test_module_unlock import earn, unlock
from test_module_unlock import unlock_runtime as unlock_runtime
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, body, login
from test_native_battle_usage import database_rows
from test_native_proxy_start import proxy_body
from test_native_replay import journal, load, packed, save

from terralocal.server.domain import module_equipment
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.backups import BackupService, backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime

pytestmark = pytest.mark.parametrize("unlock_runtime",["equipment"],indirect=True)


@pytest.fixture
def ready(unlock_runtime):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime)) as client:
        earn(client,runtime,token)
        assert unlock(client,token).status_code == 200
        assert unlock(client,token,"second-unlock",equipId="module_second").status_code == 200
        assert choose(client,token).status_code == 200
        with runtime.database.transaction() as session:
            session.get(m.SanityState,1).current = 60
            session.add(m.StageProgress(account_id=1,stage_id="tr_06",stars=2,
                unlocked=True,start_count=1,clear_count=1))
        yield runtime, client, token


def formation(client,token,module="module_owned",*,key="save-module-squad",holes=0):
    return client.post("/quest/squadFormation",headers={"secret":token,"seqnum":key},json={
        "squadId":"0","changeSkill":False,"slots":[None]*holes+[
            {"charInstId":1,"skillIndex":0,"currentEquip":module}]})


def battle_body(module="module_owned",*,proxy=False,holes=0):
    value = proxy_body() if proxy else body()
    value["squad"]["slots"] = [None]*holes+[{"charInstId":1,"skillIndex":0,"currentEquip":module}]
    return value


def source_row(runtime,ident):
    with runtime.database.transaction(write=False) as session:
        source = session.get(m.BattleSession,ident)
        return {"squad":source.squad_snapshot,"context":source.native_context}


def replay(module="module_owned",level=1):
    value = journal()
    value["journal"]["squad"][0].update(uniequipId=module,uniequipLevel=level)
    return packed(value)


def test_default_squad_and_battle_keep_independent_selections(ready):
    runtime, client, token = ready
    before = runtime.sync(token)["user"]
    selected = formation(client,token,holes=2)
    assert selected.status_code == 200,selected.text
    assert apply(before,selected.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    before = runtime.sync(token)["user"]
    changed = choose(client,token,"new-default",equipId="module_second")
    assert changed.status_code == 200
    after = runtime.sync(token)["user"]
    assert apply(before,changed.json()["playerDataDelta"]) == after
    assert after["troop"]["chars"]["1"]["currentEquip"] == "module_second"
    assert after["troop"]["squads"] == before["troop"]["squads"]
    begun = begin(client,token,battle_body(holes=2),"with-module")
    assert begun.status_code == 200,begun.text
    ident = begun.json()["battleId"]
    frozen = source_row(runtime,ident)
    assert frozen["squad"][0]["uniequipId"] == "module_owned"
    assert frozen["squad"][0]["uniequipLevel"] == 1
    with runtime.database.transaction() as session:
        session.query(m.OperatorModule).filter_by(module_id="module_owned").one().level = 2
    assert source_row(runtime,ident) == frozen
    assert complete(client,token,encoded(ident,state=3),"module-finish").status_code == 200
    assert save(client,token,ident,replay()).status_code == 200


def test_missing_squad_choice_follows_verified_default_without_rewriting_save(ready):
    runtime, client, token = ready
    before = database_rows(runtime)
    rejected = begin(client,token,battle_body("module_second"),"wrong-default")
    assert rejected.status_code == 409
    assert database_rows(runtime) == before
    begun = begin(client,token,battle_body(),"default-fallback")
    assert begun.status_code == 200,begun.text
    ident = begun.json()["battleId"]
    assert source_row(runtime,ident)["squad"][0]["uniequipId"] == "module_owned"
    assert database_rows(runtime)["squad_slots"] == before["squad_slots"]


@pytest.mark.parametrize("first_locked",[False,True])
def test_client_default_fallback_is_first_entry_without_grant_or_search(ready,first_locked):
    runtime, client, token = ready
    with runtime.database.transaction() as session:
        session.get(m.Operator,1).current_module = None
        if first_locked:
            first = session.query(m.OperatorModule).filter_by(module_id="module_owned").one()
            first.level, first.unlocked = 0, False
    before = database_rows(runtime)
    module = "module_second" if first_locked else "module_owned"
    response = begin(client,token,battle_body(module),"dictionary-fallback")
    assert response.status_code == (409 if first_locked else 200),response.text
    after = database_rows(runtime)
    if first_locked:
        assert after == before
    else:
        assert source_row(runtime,response.json()["battleId"])["squad"][0]["uniequipId"] == "module_owned"
        for key in ("operators","operator_modules","squad_slots"):
            assert after[key] == before[key]


def test_module_replay_keeps_recorded_level_after_upgrade_and_default_change(ready):
    runtime, client, token = ready
    assert formation(client,token).status_code == 200
    begun = begin(client,token,battle_body(),"recorded-module")
    assert begun.status_code == 200
    ident = begun.json()["battleId"]
    assert complete(client,token,encoded(ident,state=3),"recorded-finish").status_code == 200
    assert save(client,token,ident,replay()).status_code == 200
    with runtime.database.transaction() as session:
        session.query(m.OperatorModule).filter_by(module_id="module_owned").one().level = 2
    assert choose(client,token,"other-default",equipId="module_second").status_code == 200
    assert formation(client,token,"module_second",key="other-squad").status_code == 200
    assert load(client,token).json()["battleReplay"] == replay()
    before = database_rows(runtime)
    assert begin(client,token,battle_body("module_second",proxy=True),"wrong-proxy").status_code == 409
    assert database_rows(runtime) == before
    proxy = begin(client,token,battle_body(proxy=True),"module-proxy")
    assert proxy.status_code == 200,proxy.text
    row = source_row(runtime,proxy.json()["battleId"])
    assert row["squad"][0]["uniequipLevel"] == 1
    assert row["context"]["replay_source_battle_id"] == ident
    assert row["squad"][0]["uniequipId"] == "module_owned"


def test_empty_record_falls_back_to_input_module_and_current_level(ready):
    runtime, client, token = ready
    # Explicit empty input preserves an old no-module journal, despite the
    # independently selected global default.
    begun = begin(client,token,battle_body(None),"empty-record")
    assert begun.status_code == 200
    ident = begun.json()["battleId"]
    assert complete(client,token,encoded(ident,state=3),"empty-finish").status_code == 200
    assert save(client,token,ident,replay("",0)).status_code == 200
    with runtime.database.transaction() as session:
        session.query(m.OperatorModule).filter_by(module_id="module_second").one().level = 2
    proxy = begin(client,token,battle_body("module_second",proxy=True),"empty-fallback")
    assert proxy.status_code == 200,proxy.text
    selected = source_row(runtime,proxy.json()["battleId"])["squad"][0]
    assert (selected["uniequipId"],selected["uniequipLevel"]) == ("module_second",2)


@pytest.mark.parametrize("module,level",[("",0),("module_owned",2),("module_second",1),("module_owned",0)])
def test_replay_module_or_level_mismatch_cannot_store_a_record(ready,module,level):
    runtime, client, token = ready
    assert formation(client,token).status_code == 200
    ident = begin(client,token,battle_body(),"replay-source").json()["battleId"]
    assert complete(client,token,encoded(ident,state=3),"replay-finish").status_code == 200
    before = database_rows(runtime)
    assert save(client,token,ident,replay(module,level)).status_code == 409
    assert database_rows(runtime) == before


@pytest.mark.parametrize("damage",["default","squad","source-id","source-level","source-hash","missing-binding"])
def test_damaged_selection_or_history_is_rejected_before_writes(ready,monkeypatch,damage):
    runtime, client, token = ready
    assert formation(client,token).status_code == 200
    ident = begin(client,token,battle_body(),"frozen-for-damage").json()["battleId"]
    runtime.database.close()
    path = runtime.database.path
    with closing(sqlite3.connect(path)) as db, db:
        if damage == "default":
            db.execute("UPDATE operators SET current_module='unknown'")
        elif damage == "squad":
            db.execute("UPDATE squad_slots SET module_id='unknown'")
        else:
            raw, context = db.execute("SELECT squad_snapshot,native_context FROM battle_sessions WHERE id=?",(ident,)).fetchone()
            squad, context = json.loads(raw), json.loads(context)
            if damage == "source-id":
                squad[0]["uniequipId"] = "module_second"
            elif damage == "source-level":
                squad[0]["uniequipLevel"] = True
            elif damage == "source-hash":
                context[module_equipment.KEY]["hash"] = "0"*64
            else:
                context.pop(module_equipment.KEY)
            db.execute("UPDATE battle_sessions SET squad_snapshot=?,native_context=? WHERE id=?",
                (json.dumps(squad),json.dumps(context),ident))
    before = path.read_bytes()
    writable = []
    monkeypatch.setattr(Database,"initialize",lambda self:writable.append(True))
    with pytest.raises(ValueError,match="模组保存"):
        Runtime(runtime.settings)
    assert writable == [] and path.read_bytes() == before


def test_cold_and_independent_backup_keep_default_squad_and_source(ready,tmp_path):
    runtime, client, token = ready
    assert formation(client,token).status_code == 200
    ident = begin(client,token,battle_body(),"backup-source").json()["battleId"]
    assert complete(client,token,encoded(ident,state=3),"backup-finish").status_code == 200
    assert save(client,token,ident,replay()).status_code == 200
    assert choose(client,token,"backup-default",equipId="module_second").status_code == 200
    before = database_rows(runtime)
    saved = runtime.sync(token)["user"]
    archive = backup_existing_save(runtime.settings)
    target = tmp_path/"independent/save.sqlite3"
    recover_backup(runtime.settings,archive["name"],target)
    with closing(sqlite3.connect(target)) as db:
        for key in ("operators","operator_modules","squad_slots","battle_sessions","stage_replays","domain_events"):
            assert db.execute('SELECT * FROM "'+key+'" ORDER BY rowid').fetchall() == before[key]
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(token)["user"] == saved
        with TestClient(create_game_app(cold)) as current:
            assert load(current,token).json()["battleReplay"] == replay()
    finally:
        cold.database.close()


def test_late_formation_and_battle_failures_roll_back_all_state(ready,monkeypatch):
    runtime, client, token = ready
    original = SyncDataAssembler.assemble

    def fail_after_selected_squad(self):
        if self.ctx.session.query(m.SquadSlot).filter(m.SquadSlot.module_id.is_not(None)).count():
            raise RuntimeError("Authored post-formation failure")
        return original(self)

    with TestClient(create_game_app(runtime),raise_server_exceptions=False) as guarded:
        before = database_rows(runtime)
        with monkeypatch.context() as patch:
            patch.setattr(SyncDataAssembler,"assemble",fail_after_selected_squad)
            assert formation(guarded,token).status_code == 500
        assert database_rows(runtime) == before

        def fail_after_module_battle(self):
            if self.ctx.session.query(m.BattleSession).filter_by(state="STARTED").count():
                raise RuntimeError("Authored post-start failure")
            return original(self)

        with monkeypatch.context() as patch:
            patch.setattr(SyncDataAssembler,"assemble",fail_after_module_battle)
            assert begin(guarded,token,battle_body(),"late-start").status_code == 500
        assert database_rows(runtime) == before


@pytest.mark.parametrize("damage",["default","history","mission"])
def test_online_restore_checks_equipment_and_task_sources_before_activation(ready,monkeypatch,damage):
    runtime, client, token = ready
    assert formation(client,token).status_code == 200
    ident = begin(client,token,battle_body(),"online-source").json()["battleId"]
    service = BackupService(runtime)
    backup = service.create()
    path = service.directory/backup["name"]
    with closing(sqlite3.connect(path)) as db, db:
        if damage == "default":
            db.execute("UPDATE operators SET current_module='unknown'")
        elif damage == "history":
            context = json.loads(db.execute("SELECT native_context FROM battle_sessions WHERE id=?",(ident,)).fetchone()[0])
            context[module_equipment.KEY]["hash"] = "0"*64
            db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?",(json.dumps(context),ident))
        else:
            db.execute("UPDATE module_mission_progress SET progress=0")
    metadata = path.with_suffix(".json")
    info = json.loads(metadata.read_bytes())
    info["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    info["bytes"] = path.stat().st_size
    metadata.write_text(json.dumps(info),encoding="utf8")
    before = database_rows(runtime)
    raw = path.read_bytes(),metadata.read_bytes()
    writable = []
    original = Database.initialize
    monkeypatch.setattr(Database,"initialize",lambda self:(writable.append(self.path),original(self))[-1])
    with pytest.raises(ValueError):
        service.restore(backup["name"])
    assert writable == []
    assert database_rows(runtime) == before
    assert raw == (path.read_bytes(),metadata.read_bytes())
    assert not list(service.directory.glob("before-restore-*"))


def test_valid_online_restore_preserves_equipment_and_keeps_a_rollback_backup(ready):
    runtime, client, token = ready
    assert formation(client,token).status_code == 200
    assert begin(client,token,battle_body(),"valid-online-source").status_code == 200
    before = database_rows(runtime)
    service = BackupService(runtime)
    backup = service.create()
    assert choose(client,token,"new-online-default",equipId="module_second").status_code == 200
    response = service.restore(backup["name"])
    assert response["restored"] == backup["name"]
    assert response["previous"].startswith("before-restore-")
    assert database_rows(runtime) == before


def test_current_schema_missing_context_cannot_take_legacy_skip(ready):
    from terralocal.server.domain.modules import preflight

    runtime, client, token = ready
    runtime.database.close()
    path = runtime.database.path
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("ALTER TABLE battle_sessions DROP COLUMN native_context")
    before = path.read_bytes()
    with pytest.raises(ValueError,match="模组保存"):
        preflight(runtime.data,path)
    assert path.read_bytes() == before
