"""Upgrade a genuinely unlocked module through the frozen four-field route."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from test_equipment_battles import battle_body, formation, replay, source_row
from test_equipment_selection import choose
from test_module_unlock import earn, unlock
from test_module_unlock import unlock_runtime as unlock_runtime
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, login
from test_native_battle_usage import database_rows
from test_native_replay import save

from terralocal.server.domain import accounts
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.backups import BackupService, backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime


def upgrade(client,token,target=2,seq="module-upgrade",**changes):
    return client.post("/charBuild/upgradeEquipment",headers={"secret":token,"seqnum":seq},json={
        "charInstId":1,"templateId":None,"equipId":"module_owned","targetLevel":target,**changes})


def owned(client,runtime,token,*,trust=20):
    if runtime.data.modules.modules["module_owned"].has_unlock_missions:
        earn(client,runtime,token)
    assert unlock(client,token).status_code == 200
    if trust is not None:
        with runtime.database.transaction() as session:
            session.get(m.Operator,1).trust = trust


def test_upgrade_commits_declared_next_cost_and_cold_new_sequence_is_free(unlock_runtime):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime)) as client:
        earn(client,runtime,token)
        assert unlock(client,token).status_code == 200
        with runtime.database.transaction() as session:
            session.get(m.Operator,1).trust = 20
        before = runtime.sync(token)["user"]
        response = upgrade(client,token)
        assert response.status_code == 200,response.text
        after = runtime.sync(token)["user"]
        assert apply(before,response.json()["playerDataDelta"]) == after
        assert before["status"]["gold"]-after["status"]["gold"] == 7
        assert after["troop"]["chars"]["1"]["equip"]["module_owned"]["level"] == 2
        assert upgrade(client,token).json() == response.json()
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        before = database_rows(cold)
        with TestClient(create_game_app(cold)) as client:
            assert upgrade(client,token,seq="new-sequence-cold").status_code == 200
        after = database_rows(cold)
        for name in ("operator_modules","currencies","inventory_items","domain_events"):
            assert after[name] == before[name]
    finally:
        cold.database.close()


@pytest.mark.parametrize("unlock_runtime",["upgrade"],indirect=True)
@pytest.mark.parametrize("steps",[(3,),(2,3)])
def test_crossed_tier_costs_aggregate_duplicates_and_keep_achieved_targets(unlock_runtime,steps):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime)) as client:
        owned(client,runtime,token)
        before = runtime.sync(token)["user"]
        rows = database_rows(runtime)
        for n,target in enumerate(steps):
            previous = runtime.sync(token)["user"]
            response = upgrade(client,token,target,seq=f"tier-{n}")
            assert response.status_code == 200,response.text
            assert apply(previous,response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
        after = runtime.sync(token)["user"]
        assert before["status"]["gold"]-after["status"]["gold"] == 18
        assert before["inventory"]["material"]-after["inventory"]["material"] == 7
        assert after["troop"]["chars"]["1"]["equip"]["module_owned"]["level"] == 3
        assert after["troop"]["chars"]["1"]["currentEquip"] is None
        assert database_rows(runtime)["squad_slots"] == rows["squad_slots"]
        paid = database_rows(runtime)
        assert upgrade(client,token,2,seq="delayed-lower-target").status_code == 200
        relogin = login(runtime)
        assert upgrade(client,relogin,3,seq="already-achieved-new-login").status_code == 200
        for key in ("operator_modules","currencies","inventory_items","domain_events"):
            assert database_rows(runtime)[key] == paid[key]


@pytest.mark.parametrize("unlock_runtime",["upgrade"],indirect=True)
def test_target_favor_uses_both_percentage_frames_and_is_not_consumed(unlock_runtime):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime)) as client:
        owned(client,runtime,token,trust=15)
        assert upgrade(client,token).status_code == 200  # 15 and required 19 share 50%.
        before = database_rows(runtime)
        failure = upgrade(client,token,3,seq="favor-not-enough")
        assert failure.status_code == 409 and failure.json()["error"]["code"] == "MODULE_FAVOR_REQUIRED"
        assert database_rows(runtime) == before
        with runtime.database.transaction() as session:
            session.get(m.Operator,1).trust = 20
        assert upgrade(client,token,3,seq="favor-now-met").status_code == 200
        assert runtime.sync(token)["user"]["troop"]["chars"]["1"]["favorPoint"] == 20


@pytest.mark.parametrize("unlock_runtime",["upgrade-target-favor-only"],indirect=True)
def test_cross_level_request_uses_target_favor_instead_of_invented_intermediate_maximum(unlock_runtime):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime)) as client:
        owned(client,runtime,token,trust=15)
        before = database_rows(runtime)
        assert upgrade(client,token,2).status_code == 409
        assert database_rows(runtime) == before
        assert upgrade(client,token,3,seq="actual-target-favor").status_code == 200


@pytest.mark.parametrize("unlock_runtime",["upgrade-cost-missing-2","upgrade-cost-missing-3","upgrade-favor-missing"],indirect=True)
def test_missing_any_crossed_cost_or_target_favor_rejects_without_defaulting_to_free(unlock_runtime):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime)) as client:
        owned(client,runtime,token)
        before = database_rows(runtime)
        response = upgrade(client,token,3)
        assert response.status_code == 503 and response.json()["error"]["code"] == "MODULE_RULE_UNAVAILABLE"
        assert database_rows(runtime) == before


@pytest.mark.parametrize("unlock_runtime",["upgrade-explicit-zero","upgrade-zero-no-curve"],indirect=True)
def test_explicit_zero_cost_and_favor_do_not_require_a_curve_or_grant_a_missing_tier(unlock_runtime):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime)) as client:
        owned(client,runtime,token,trust=None)
        before = database_rows(runtime)
        assert upgrade(client,token,3).status_code == 200
        after = database_rows(runtime)
        for key in ("inventory_items","currencies","operators"):
            assert after[key] == before[key]
        assert runtime.sync(token)["user"]["troop"]["chars"]["1"]["equip"]["module_owned"]["level"] == 3


@pytest.mark.parametrize("unlock_runtime",["upgrade"],indirect=True)
@pytest.mark.parametrize("missing",["gold","material"])
def test_one_short_aggregated_cost_rolls_back_every_resource(unlock_runtime,missing):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime)) as client:
        owned(client,runtime,token)
        with runtime.database.transaction() as session:
            if missing == "gold":
                session.get(m.Currency,(1,"4001")).balance = 17
            else:
                session.get(m.InventoryItem,(1,"material")).count = 6
        before = database_rows(runtime)
        response = upgrade(client,token,3)
        assert response.status_code == 400 and response.json()["error"]["code"] == "INSUFFICIENT_ITEM"
        assert database_rows(runtime) == before


@pytest.mark.parametrize("changes",[{"targetLevel":True},{"targetLevel":"2"},{"targetLevel":2.0},
    {"targetLevel":0},{"targetLevel":4},{"targetLevel":None},{"charInstId":True},{"equipId":""},
    {"templateId":False},{"unexpected":1}])
def test_upgrade_request_is_strict_and_never_writes(unlock_runtime,changes):
    runtime, token = unlock_runtime, login(unlock_runtime)
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert upgrade(client,token,**changes).status_code == 422
    assert database_rows(runtime) == before


def test_upgrade_requires_target_and_a_game_login(unlock_runtime):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with runtime.database.transaction() as session:
        sdk=accounts.login(session,runtime.settings,name="Doctor",kind="sdk")["secret"]
    before=database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert upgrade(client,"invalid").status_code == 401
        assert upgrade(client,sdk).status_code == 401
        response=client.post("/charBuild/upgradeEquipment",headers={"secret":token},json={
            "charInstId":1,"templateId":None,"equipId":"module_owned"})
        assert response.status_code == 422
    assert database_rows(runtime)==before


def test_upgrade_without_module_data_is_explicit_and_atomic(runtime,token):
    before=database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        response=upgrade(client,token)
        assert response.status_code == 503 and response.json()["error"]["code"] == "MODULE_DATA_UNAVAILABLE"
    assert database_rows(runtime)==before


def test_upgrade_requires_actual_ordinary_owned_row_and_account(unlock_runtime):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with runtime.database.transaction() as session:
        accounts.create_account(session,runtime.data,"Other")
        other = accounts.login(session,runtime.settings,name="Other")["secret"]
    with TestClient(create_game_app(runtime)) as client:
        for changes,auth,status in [({},token,409),({"equipId":"unknown"},token,404),
                ({"equipId":"module_initial"},token,409),({"templateId":"template_synthetic"},token,503),
                ({},other,404),({"charInstId":2},token,404),({"charInstId":2},other,409)]:
            before = database_rows(runtime)
            assert upgrade(client,auth,**changes).status_code == status
            assert database_rows(runtime) == before
        with runtime.database.transaction() as session:
            session.add(m.OperatorModule(operator_id=1,module_id="module_owned",level=0,unlocked=False))
        before = database_rows(runtime)
        assert upgrade(client,token,target=1).status_code == 409
        assert database_rows(runtime) == before


@pytest.mark.parametrize("unlock_runtime",["upgrade"],indirect=True)
def test_concurrent_distinct_targets_charge_the_crossed_tiers_once(unlock_runtime):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime)) as client:
        owned(client,runtime,token)
        before = runtime.sync(token)["user"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda n:upgrade(client,token,2 if n%2 else 3,seq=f"upgrade-{n}"),range(8)))
        assert all(reply.status_code == 200 for reply in replies)
        after = runtime.sync(token)["user"]
        assert before["status"]["gold"]-after["status"]["gold"] == 18
        assert before["inventory"]["material"]-after["inventory"]["material"] == 7
        with runtime.database.transaction(write=False) as session:
            events=session.query(m.DomainEvent).filter_by(event_type="OperatorModuleUpgraded").all()
            assert 1 <= len(events) <= 2
            assert sum(e.payload["level"]-e.payload["from_level"] for e in events) == 2
            assert all(e.payload["gamedata_hash"]==runtime.data.manifest["hash"] for e in events)


@pytest.mark.parametrize("unlock_runtime",["upgrade"],indirect=True)
def test_owned_upgrade_does_not_repeat_initial_phase_task_or_release_admission(unlock_runtime):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime)) as client:
        owned(client,runtime,token)
        with runtime.database.transaction() as session:
            op=session.get(m.Operator,1)
            op.evolve_phase,op.level=0,1
            session.get(m.ServerClockState,1).fixed_at=1_600_000_000
        assert upgrade(client,token,3).status_code == 200


@pytest.mark.parametrize("unlock_runtime",["upgrade"],indirect=True)
def test_upgrade_keeps_start_snapshot_and_recorded_replay_level(unlock_runtime):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime)) as client:
        owned(client,runtime,token)
        assert choose(client,token).status_code == 200
        assert formation(client,token).status_code == 200
        with runtime.database.transaction() as session:
            session.get(m.SanityState,1).current=60
            session.add(m.StageProgress(account_id=1,stage_id="tr_06",stars=2,
                unlocked=True,start_count=1,clear_count=1))
        started=begin(client,token,battle_body(),"before-module-upgrade")
        assert started.status_code == 200,started.text
        ident=started.json()["battleId"]
        frozen=source_row(runtime,ident)
        before=runtime.sync(token)["user"]
        response=upgrade(client,token,2)
        assert response.status_code == 200
        after=runtime.sync(token)["user"]
        assert apply(before,response.json()["playerDataDelta"]) == after
        assert before["troop"]["squads"]==after["troop"]["squads"]
        assert before["troop"]["chars"]["1"]["currentEquip"]==after["troop"]["chars"]["1"]["currentEquip"]
        assert source_row(runtime,ident)==frozen
        assert complete(client,token,encoded(ident,state=3),"old-module-finish").status_code == 200
        assert save(client,token,ident,replay()).status_code == 200
        proxy=begin(client,token,battle_body(proxy=True),"old-module-proxy")
        assert proxy.status_code == 200,proxy.text
        assert source_row(runtime,proxy.json()["battleId"])["squad"][0]["uniequipLevel"] == 1


@pytest.mark.parametrize("unlock_runtime",["upgrade"],indirect=True)
def test_failed_response_rolls_back_upgraded_level_cost_event_and_receipt(unlock_runtime,monkeypatch):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime),raise_server_exceptions=False) as client:
        owned(client,runtime,token)
        original=SyncDataAssembler.assemble

        def fail_after_upgrade(self):
            if self.ctx.session.query(m.OperatorModule).filter(m.OperatorModule.level>1).count():
                raise RuntimeError("Authored post-upgrade response failure")
            return original(self)

        before=database_rows(runtime)
        with monkeypatch.context() as patch:
            patch.setattr(SyncDataAssembler,"assemble",fail_after_upgrade)
            assert upgrade(client,token,3).status_code == 500
        assert database_rows(runtime)==before
        assert upgrade(client,token,3).status_code == 200


@pytest.mark.parametrize("unlock_runtime",["upgrade"],indirect=True)
def test_backup_and_cold_continue_from_persisted_level_without_repaying_prior_tier(unlock_runtime,tmp_path):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime)) as client:
        owned(client,runtime,token)
        assert upgrade(client,token,2).status_code == 200
    rows=database_rows(runtime)
    archive=backup_existing_save(runtime.settings)
    output=tmp_path/"restored-upgrade/save.sqlite3"
    recover_backup(runtime.settings,archive["name"],output)
    with closing(sqlite3.connect(output)) as db:
        for key in ("operator_modules","currencies","inventory_items","domain_events"):
            assert db.execute('SELECT * FROM "'+key+'" ORDER BY rowid').fetchall()==rows[key]
    runtime.database.close()
    cold=Runtime(runtime.settings)
    try:
        before=cold.sync(token)["user"]
        with TestClient(create_game_app(cold)) as client:
            assert upgrade(client,token,3,seq="after-cold-next-tier").status_code == 200
        after=cold.sync(token)["user"]
        assert before["status"]["gold"]-after["status"]["gold"] == 11
        assert before["inventory"]["material"]-after["inventory"]["material"] == 4
    finally:
        cold.database.close()


@pytest.mark.parametrize("unlock_runtime",["upgrade"],indirect=True)
def test_online_restore_recovers_upgrade_level_and_retains_previous_progress(unlock_runtime):
    runtime, token = unlock_runtime, login(unlock_runtime)
    with TestClient(create_game_app(runtime)) as client:
        owned(client,runtime,token)
        assert upgrade(client,token,2).status_code == 200
        before=database_rows(runtime)
        service=BackupService(runtime)
        backup=service.create()
        assert upgrade(client,token,3,seq="after-upgrade-backup").status_code == 200
        result=service.restore(backup["name"])
        assert result["previous"].startswith("before-restore-")
        assert database_rows(runtime)==before
