"""Cumulative progress comes from separate owned native settlements, never GM grants."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_module_catalog import write_tables
from test_module_unlock import unlock
from test_module_unlock import unlock_runtime as unlock_runtime
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, body, login
from test_native_battle_usage import authored_stats, database_rows

from terralocal.config import Settings
from terralocal.server.domain.module_cumulative import KEY
from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

pytestmark = pytest.mark.parametrize("unlock_runtime", ["second-task", "battle-count-task"], indirect=True)


@pytest.fixture
def cumulative_runtime(unlock_runtime):
    # Authored local reserve allows distinct test battles without clock waits.
    with unlock_runtime.database.transaction() as session:
        state = session.get(m.SanityState, 1)
        state.current, state.maximum = 100, 100
    return unlock_runtime


def progress(runtime, token):
    return runtime.sync(token)["user"]["equipment"]["missions"]["second_task"]


def settle(client, runtime, token, seq, count=3, *, stats=None, state=3):
    response = begin(client, token, body(), "cumulative-start-" + seq)
    assert response.status_code == 200, response.text
    ident = response.json()["battleId"]
    value = authored_stats() if stats is None else stats
    if stats is None:
        value["skillTrigStats"][0]["Value"] = count
    before = runtime.sync(token)["user"]
    response = complete(client, token, encoded(ident, state=state, trace_changes={"stats":value}),
                        "cumulative-finish-" + seq)
    return ident, before, response, value


def test_partial_cold_accumulation_completes_all_tasks_and_material_unlock(cumulative_runtime):
    runtime = cumulative_runtime
    token = login(runtime)
    mission = runtime.data.module_missions.missions["second_task"]
    expected = 3 if mission.template == "EquipmentSkillCast" else 1
    with TestClient(create_game_app(runtime)) as client:
        _, before, response, _ = settle(client, runtime, token, "one")
        assert response.status_code == 200, response.text
        after = runtime.sync(token)["user"]
        assert apply(before, response.json()["playerDataDelta"]) == after
        assert progress(runtime, token) == {"value":expected, "target":mission.target}
        assert unlock(client, token, "still-pending").status_code == 409
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert progress(cold, token)["value"] == expected
        cold.drop_rules = runtime.drop_rules  # Reinstall the explicitly in-memory authored drop fixture.
        with TestClient(create_game_app(cold)) as client:
            _, before, response, _ = settle(client, cold, token, "two")
            assert response.status_code == 200, response.text
            assert apply(before, response.json()["playerDataDelta"]) == cold.sync(token)["user"]
            assert progress(cold, token) == {"value":mission.target, "target":mission.target}
            response = unlock(client, token, "after-completing-both")
            assert response.status_code == 200, response.text
    finally:
        cold.database.close()


def test_non_object_saved_context_fails_readonly_validation(cumulative_runtime, monkeypatch):
    runtime = cumulative_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident, _, response, _ = settle(client, runtime, token, "corrupt-context")
        assert response.status_code == 200
    runtime.database.close()
    path = runtime.database.path
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?",(json.dumps("authored-bad-object"),ident))
    before, writable = path.read_bytes(), []
    monkeypatch.setattr(Database,"initialize",lambda self:writable.append(True))
    with pytest.raises(ValueError, match="模组任务"):
        Runtime(runtime.settings)
    assert not writable and path.read_bytes() == before


def test_totals_cap_and_each_battle_has_one_source_across_concurrent_retries(cumulative_runtime):
    runtime = cumulative_runtime
    token = login(runtime)
    is_total = runtime.data.module_missions.missions["second_task"].template == "EquipmentSkillCast"
    counts, expected = ([2,1,9,4],[2,3,5,5]) if is_total else ([1,2,3,8],[0,1,2,2])
    with TestClient(create_game_app(runtime)) as client:
        for index,(count,value) in enumerate(zip(counts,expected,strict=True)):
            ident, _, response, stats = settle(client,runtime,token,"cap-" + str(index),count)
            assert response.status_code == 200, response.text
            assert progress(runtime,token)["value"] == value
            before = database_rows(runtime)
            payload = encoded(ident,state=3,trace_changes={"stats":stats},iv=b"synthetic-IV-002")
            with ThreadPoolExecutor(max_workers=4) as workers:
                replies = list(workers.map(lambda n:complete(client,token,payload,
                    f"cap-retry-{index}-{n}"),range(4)))
            assert all(reply.status_code == 200 for reply in replies)
            after = database_rows(runtime)
            for name in ("module_mission_progress","module_mission_events","currencies","inventory_items"):
                assert after[name] == before[name]
    with runtime.database.transaction(write=False) as session:
        events = session.scalars(select(m.ModuleMissionEvent).where(m.ModuleMissionEvent.mission_id == "second_task")).all()
        assert sorted(event.observed_count for event in events) == ([1,2,9] if is_total else [2,3])
        completed = [r for r in session.scalars(select(m.DomainEvent).where(m.DomainEvent.event_type == "ModuleMissionCompleted"))
                     if r.payload["mission_id"] == "second_task"]
        assert len(completed) == 1


@pytest.mark.parametrize("kind",["no-stats","unknown-characters","not-spawned","wrong-skill","zero","aborted"])
def test_unproven_or_unqualified_usage_has_no_cumulative_progress(cumulative_runtime,kind):
    runtime = cumulative_runtime
    token = login(runtime)
    stats = authored_stats()
    if kind == "no-stats":
        stats = {}
    elif kind == "unknown-characters":
        stats.pop("charStats")
    elif kind == "not-spawned":
        stats["charStats"][0]["Value"] = 0
    elif kind == "wrong-skill":
        stats["skillTrigStats"][0]["Key"]["skillId"] = "skill_other"
    elif kind == "zero":
        stats["skillTrigStats"][0]["Value"] = 0
    with TestClient(create_game_app(runtime)) as client:
        _, _, response, _ = settle(client,runtime,token,kind,stats=stats,state=1 if kind == "aborted" else 3)
        assert response.status_code == 200, response.text
    assert progress(runtime,token)["value"] == 0
    with runtime.database.transaction(write=False) as session:
        assert session.scalar(select(m.ModuleMissionProgress).where(m.ModuleMissionProgress.mission_id == "second_task")) is None


def test_later_promotion_does_not_backfill_the_start_admission(cumulative_runtime):
    runtime = cumulative_runtime
    with runtime.database.transaction() as session:
        session.get(m.Operator,1).evolve_phase = 1
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        response = begin(client,token,body(),"before-promotion")
        assert response.status_code == 200
        with runtime.database.transaction() as session:
            session.get(m.Operator,1).evolve_phase = 2
        response = complete(client,token,encoded(response.json()["battleId"],state=3,
            trace_changes={"stats":authored_stats()}),"after-promotion")
        assert response.status_code == 200
    assert progress(runtime,token)["value"] == 0


@pytest.mark.parametrize("damage",["progress-total","event-count","missing-event","admission-hash","selection-index"])
def test_saved_cumulative_corruption_is_rejected_before_any_writes(cumulative_runtime,monkeypatch,damage):
    runtime = cumulative_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident, _, response, _ = settle(client,runtime,token,"damage")
        assert response.status_code == 200
    runtime.database.close()
    path = runtime.database.path
    with closing(sqlite3.connect(path)) as db, db:
        if damage == "progress-total":
            db.execute("UPDATE module_mission_progress SET progress=progress+1 WHERE mission_id='second_task'")
        elif damage == "event-count":
            db.execute("UPDATE module_mission_events SET observed_count=4 WHERE mission_id='second_task'")
        elif damage == "missing-event":
            db.execute("DELETE FROM module_mission_events WHERE mission_id='second_task'")
        else:
            context = json.loads(db.execute("SELECT native_context FROM battle_sessions WHERE id=?",(ident,)).fetchone()[0])
            if damage == "admission-hash":
                context[KEY]["hash"] = "0" * 64
            else:
                entry = next(r for r in context[KEY]["value"]["entries"] if r["mission_id"] == "second_task")
                entry["skill_index"] = 1
                context[KEY]["hash"] = fingerprint(context[KEY]["value"])
            db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?",(json.dumps(context),ident))
    before, writable = path.read_bytes(), []
    monkeypatch.setattr(Database,"initialize",lambda self:writable.append(True))
    with pytest.raises(ValueError,match="模组任务"):
        Runtime(runtime.settings)
    assert not writable and path.read_bytes() == before


def test_preflight_checks_an_earlier_source_not_only_latest(cumulative_runtime,monkeypatch):
    runtime = cumulative_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        first, _, response, _ = settle(client,runtime,token,"earlier",2,state=2)
        assert response.status_code == 200
        latest, _, response, _ = settle(client,runtime,token,"latest",2,state=2)
        assert response.status_code == 200
    with runtime.database.transaction(write=False) as session:
        row = session.scalar(select(m.ModuleMissionProgress).where(m.ModuleMissionProgress.mission_id == "second_task"))
        assert row.battle_id == latest != first
    runtime.database.close()
    path = runtime.database.path
    with closing(sqlite3.connect(path)) as db, db:
        context = json.loads(db.execute("SELECT native_context FROM battle_sessions WHERE id=?",(first,)).fetchone()[0])
        context["usage_hash"] = "0" * 64
        db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?",(json.dumps(context),first))
    before, writable = path.read_bytes(), []
    monkeypatch.setattr(Database,"initialize",lambda self:writable.append(True))
    with pytest.raises(ValueError,match="模组任务") as caught:
        Runtime(runtime.settings)
    assert "累计任务计数来源" in str(caught.value.__cause__)
    assert not writable and path.read_bytes() == before


def test_partial_progress_and_old_stage_hash_survive_standalone_backup(cumulative_runtime,tmp_path):
    from terralocal.server.services.backups import backup_existing_save, recover_backup

    runtime = cumulative_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        _, _, response, _ = settle(client,runtime,token,"backup")
        assert response.status_code == 200
    before = database_rows(runtime)
    archive = backup_existing_save(runtime.settings)
    target = tmp_path / "recovered/save.sqlite3"
    recover_backup(runtime.settings,archive["name"],target)
    with closing(sqlite3.connect(target)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        for name in ("module_mission_progress","module_mission_events","currencies","inventory_items"):
            assert db.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall() == before[name]


def test_changed_rule_keeps_retired_sources_without_recrediting_cached_finish(cumulative_runtime,tmp_path):
    runtime = cumulative_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident, _, response, stats = settle(client,runtime,token,"rule-before")
        assert response.status_code == 200
    before = database_rows(runtime)
    tables = {name:json.loads((runtime.data.directory / (name + ".json")).read_bytes())
              for name in runtime.data.manifest["tables"]}
    task = tables["uniequip_table"]["missionList"]["second_task"]
    task["paramList"][2 if task["template"] == "EquipmentSkillCast" else 0] = str(
        runtime.data.module_missions.missions["second_task"].target + 1)
    source = tmp_path / "changed-cumulative-rule"
    write_tables(source,tables)
    manifest = import_data(source,runtime.settings.data_dir / "cache")
    changed = Runtime(Settings(data_dir=runtime.settings.data_dir,gamedata_hash=manifest["hash"],tls=False))
    try:
        assert progress(changed,token)["value"] == 0
        with TestClient(create_game_app(changed)) as client:
            assert complete(client,token,encoded(ident,state=3,trace_changes={"stats":stats}),"rule-cached").status_code == 200
        after = database_rows(changed)
        for name in ("module_mission_progress","module_mission_events"):
            assert after[name] == before[name]
    finally:
        changed.database.close()
    restored = Runtime(runtime.settings)
    try:
        assert progress(restored,token)["value"] > 0
    finally:
        restored.database.close()


def test_old_start_without_cumulative_admission_is_not_backfilled(cumulative_runtime):
    runtime = cumulative_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        response = begin(client,token,body(),"older-start")
        assert response.status_code == 200
        ident = response.json()["battleId"]
        with runtime.database.transaction() as session:
            battle = session.get(m.BattleSession,ident)
            context = dict(battle.native_context)
            context.pop(KEY)
            battle.native_context = context
        response = complete(client,token,encoded(ident,state=3,trace_changes={"stats":authored_stats()}),"older-finish")
        assert response.status_code == 200
    missions = runtime.sync(token)["user"]["equipment"]["missions"]
    assert missions["module_mission"]["value"] == 1 and missions["second_task"]["value"] == 0
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert progress(cold,token)["value"] == 0
    finally:
        cold.database.close()


def test_late_failure_rolls_back_cumulative_old_stage_rewards_and_receipt(cumulative_runtime,monkeypatch):
    from terralocal.server.protocol.sync import SyncDataAssembler

    runtime = cumulative_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime),raise_server_exceptions=False) as client:
        response = begin(client,token,body(),"atomic-start")
        assert response.status_code == 200
        ident = response.json()["battleId"]
        before = database_rows(runtime)
        original = SyncDataAssembler.assemble

        def fail_after_progress(self):
            if self.ctx.session.scalar(select(m.ModuleMissionProgress).where(
                    m.ModuleMissionProgress.mission_id == "second_task")) is not None:
                raise RuntimeError("Authored cumulative reply assembly failure")
            return original(self)

        payload = encoded(ident,state=3,trace_changes={"stats":authored_stats()})
        with monkeypatch.context() as patch:
            patch.setattr(SyncDataAssembler,"assemble",fail_after_progress)
            assert complete(client,token,payload,"atomic-finish").status_code == 500
        assert database_rows(runtime) == before
        assert complete(client,token,payload,"atomic-finish").status_code == 200
    assert progress(runtime,token)["value"] > 0


def test_clock_rewind_keeps_the_actual_latest_source_and_cold_total(cumulative_runtime):
    runtime = cumulative_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        first, _, response, _ = settle(client,runtime,token,"before-rewind")
        assert response.status_code == 200
        with runtime.database.transaction() as session:
            session.get(m.ServerClockState,1).fixed_at -= 10
        latest, _, response, _ = settle(client,runtime,token,"after-rewind")
        assert response.status_code == 200, response.text
    with runtime.database.transaction(write=False) as session:
        row = session.scalar(select(m.ModuleMissionProgress).where(m.ModuleMissionProgress.mission_id == "second_task"))
        assert row.battle_id == latest
        assert row.updated_at == session.get(m.BattleSession,latest).finished_at < session.get(m.BattleSession,first).finished_at
        assert row.progress == row.target
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert progress(cold,token)["value"] == progress(cold,token)["target"]
    finally:
        cold.database.close()
