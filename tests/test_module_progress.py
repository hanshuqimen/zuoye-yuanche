"""Authored native traffic verifies module skill-stage credit and transaction boundaries."""

import copy
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_module_catalog import tables, write_tables
from test_native_battle_finish import complete, encoded, start_native
from test_native_battle_start import login
from test_native_battle_usage import authored_stats, database_rows

from terralocal.config import Settings
from terralocal.server.domain import accounts
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.persistence.migrations import CRISIS_V2_BATTLE_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def module_runtime(tmp_path, request):
    from terralocal.server.gamedata import import_data

    value = tables()
    variant = getattr(request, "param", 3)
    value["uniequip_table"]["missionList"]["module_mission"]["paramList"][0] = str(variant if type(variant) is int else 3)
    if variant == "future":
        value["uniequip_table"]["equipDict"]["module_owned"]["uniEquipGetTime"] = 1_800_000_005
    value["character_table"]["char_synthetic"]["phases"].append(
        {"maxLevel":5, "evolveCost":[{"id":"material", "count":2}]})
    value["gamedata_const"]["characterExpMap"].append([400, 500, 600, 700])
    value["gamedata_const"]["characterUpgradeCostMap"].append([90, 120, 150, 180])
    if variant == "no-skill":
        value["character_table"]["char_no_skill"] = copy.deepcopy(value["character_table"]["char_synthetic"])
        value["character_table"]["char_no_skill"]["skills"] = []
        value["gamedata_const"]["initCharIdList"].append("char_no_skill")
        value["charword_table"]["voiceLangDict"]["char_no_skill"] = copy.deepcopy(
            value["charword_table"]["voiceLangDict"]["char_synthetic"])
        value["charword_table"]["charDefaultTypeDict"]["char_no_skill"] = "JP"
    for row in value["stage_table"]["stages"].values():
        row.update(stageType="MAIN", difficulty="NORMAL", diffGroup="NONE", apProtectTimes=0,
                   isPredefined=False, isStagePatch=False)
    value["stage_table"]["apProtectZoneInfo"] = {}
    value["skill_table"]["skill_other"] = {}
    value["uniequip_table"]["missionList"]["module_mission"]["paramList"][2] = "skill;skill_other"
    source = tmp_path / "source"
    write_tables(source, value)
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    runtime = Runtime(settings)
    runtime.drop_rules = {key:{"rewards":[], "first_rewards":[]} for key in ("test_1", "test_2")}
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 1_800_000_000
        accounts.create_account(session, runtime.data, "Doctor")
        operator = session.get(m.Operator, 1)
        operator.evolve_phase, operator.level = 2, 1
    yield runtime
    runtime.database.close()


def mission(runtime, token):
    return runtime.sync(token)["user"]["equipment"]["missions"]["module_mission"]


def test_skill_stage_is_one_clear_with_delta_cold_restart_and_retry(module_runtime):
    runtime = module_runtime
    token = login(runtime)
    assert mission(runtime, token) == {"value":0, "target":1}
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        before = runtime.sync(token)
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats":authored_stats()}))
        assert response.status_code == 200
        after = runtime.sync(token)
        assert apply(before["user"], response.json()["playerDataDelta"]) == after["user"]
        assert mission(runtime, token) == {"value":1, "target":1}
    with runtime.database.transaction(write=False) as session:
        row = session.scalar(select(m.ModuleMissionProgress))
        event = session.scalar(select(m.ModuleMissionEvent))
        assert row.battle_id == event.battle_id == ident
        assert row.progress == row.target == 1 and event.observed_count == 3
        assert row.data_hash == runtime.data.manifest["hash"]
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        before_retry = database_rows(cold)
        assert mission(cold, token)["value"] == 1
        with TestClient(create_game_app(cold)) as client:
            payload = encoded(ident, state=3, trace_changes={"stats":authored_stats()}, iv=b"synthetic-IV-002")
            with ThreadPoolExecutor(max_workers=4) as workers:
                responses = list(workers.map(lambda i:complete(client, token, payload, "retry-" + str(i)), range(4)))
            assert all(row.status_code == 200 for row in responses)
        # Request receipts may change; task progress/events do not.
        after_retry = database_rows(cold)
        for name in ("module_mission_progress", "module_mission_events"):
            assert after_retry[name] == before_retry[name]
    finally:
        cold.database.close()


@pytest.mark.parametrize("kind", ["no-stats", "no-characters", "not-deployed", "other-actor",
                                  "below-threshold", "only-unselected-skill", "two-stars", "aborted", "phase-one"])
def test_unproven_or_nonqualifying_battle_cannot_complete_the_task(module_runtime, kind):
    runtime = module_runtime
    if kind == "phase-one":
        with runtime.database.transaction() as session:
            session.get(m.Operator, 1).evolve_phase = 1
    token = login(runtime)
    stats = authored_stats()
    state = 3
    if kind == "no-stats":
        stats = {}
    elif kind == "no-characters":
        del stats["charStats"]
    elif kind == "not-deployed":
        stats["charStats"][0]["Value"] = 0
    elif kind == "other-actor":
        stats["skillTrigStats"][0]["Key"]["charId"] = "char_someone_else"
    elif kind == "below-threshold":
        stats["skillTrigStats"][0]["Value"] = 1
    elif kind == "only-unselected-skill":
        stats["skillTrigStats"][0]["Key"]["skillId"] = "skill_other"
    elif kind in {"two-stars", "aborted"}:
        state = 2 if kind == "two-stars" else 1
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        response = complete(client, token, encoded(ident, state=state, trace_changes={"stats":stats}))
        assert response.status_code == 200
    assert mission(runtime, token) == {"value":0, "target":1}
    with runtime.database.transaction(write=False) as session:
        assert session.scalar(select(m.ModuleMissionEvent)) is None
        assert session.scalar(select(m.ModuleMissionProgress)) is None


def test_promotion_after_start_does_not_retroactively_admit_the_battle(module_runtime):
    runtime = module_runtime
    with runtime.database.transaction() as session:
        session.get(m.Operator, 1).evolve_phase = 1
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        with runtime.database.transaction() as session:
            session.get(m.Operator, 1).evolve_phase = 2
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats":authored_stats()}))
        assert response.status_code == 200
    assert mission(runtime, token)["value"] == 0


@pytest.mark.parametrize("module_runtime", [2], indirect=True)
def test_declared_two_star_task_is_not_forced_to_three_stars(module_runtime):
    runtime = module_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        assert complete(client, token, encoded(ident, state=2, trace_changes={"stats":authored_stats()})).status_code == 200
    assert mission(runtime, token) == {"value":1, "target":1}


@pytest.mark.parametrize("module_runtime", ["no-skill"], indirect=True)
def test_unrelated_no_skill_member_does_not_block_owned_task_battle(module_runtime):
    from test_native_battle_start import begin, body

    runtime = module_runtime
    token = login(runtime)
    payload = body()
    with runtime.database.transaction() as session:
        existing = session.scalar(select(m.SquadSlot).where(m.SquadSlot.account_id == 1,
                                                           m.SquadSlot.squad_id == "0", m.SquadSlot.slot == 1))
        if existing is None:
            session.add(m.SquadSlot(account_id=1, squad_id="0", slot=1, operator_id=2, skill_index=0))
        else:
            existing.operator_id, existing.skill_index = 2, 0
    payload["squad"]["slots"].append({"charInstId":2, "skillIndex":0, "currentEquip":None})
    with TestClient(create_game_app(runtime)) as client:
        response = begin(client, token, payload)
        assert response.status_code == 200
        ident = response.json()["battleId"]
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats":authored_stats()})).status_code == 200
    assert mission(runtime, token)["value"] == 1


@pytest.mark.parametrize("module_runtime", ["future"], indirect=True)
def test_time_advance_cannot_retroactively_enable_an_unreleased_start(module_runtime):
    runtime = module_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        with runtime.database.transaction() as session:
            session.get(m.ServerClockState, 1).fixed_at += 10
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats":authored_stats()})).status_code == 200
    assert mission(runtime, token)["value"] == 0


def test_changed_task_rules_preserve_old_rows_and_do_not_recredit_old_finishes(module_runtime, tmp_path):
    from terralocal.server.gamedata import import_data

    runtime = module_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats":authored_stats()})).status_code == 200
    before = database_rows(runtime)
    runtime.database.close()
    value = {key:json.loads((runtime.data.directory / (key + ".json")).read_bytes())
             for key in runtime.data.manifest["tables"]}
    value["uniequip_table"]["missionList"]["module_mission"]["paramList"][3] = "4"
    source = tmp_path / "changed-rules"
    write_tables(source, value)
    manifest = import_data(source, runtime.settings.data_dir / "cache")
    settings = Settings(data_dir=runtime.settings.data_dir, gamedata_hash=manifest["hash"], tls=False)
    changed = Runtime(settings)
    try:
        assert mission(changed, token) == {"value":0, "target":1}
        with TestClient(create_game_app(changed)) as client:
            assert complete(client, token, encoded(ident, state=3, trace_changes={"stats":authored_stats()}),
                            "changed-rule-retry").status_code == 200
        for name in ("module_mission_progress", "module_mission_events"):
            assert database_rows(changed)[name] == before[name]
    finally:
        changed.database.close()
    restored = Runtime(runtime.settings)
    try:
        assert mission(restored, token) == {"value":1, "target":1}
    finally:
        restored.database.close()


def test_late_failure_rolls_back_credit_rewards_and_all_rows(module_runtime, monkeypatch):
    runtime = module_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        ident = start_native(client, runtime, token)
        before = database_rows(runtime)
        original, calls = SyncDataAssembler.assemble, 0

        def fail_after_credit(self):
            nonlocal calls
            calls += 1
            if calls == 2:
                assert self.ctx.session.scalar(select(m.ModuleMissionProgress)).progress == 1
                raise RuntimeError("Authored response assembly failure after credit")
            return original(self)

        with monkeypatch.context() as patch:
            patch.setattr(SyncDataAssembler, "assemble", fail_after_credit)
            response = complete(client, token, encoded(ident, state=3, trace_changes={"stats":authored_stats()}))
            assert response.status_code == 500
        assert database_rows(runtime) == before
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats":authored_stats()}),
                        "after-rollback").status_code == 200
    assert mission(runtime, token)["value"] == 1


def test_task_progress_is_account_scoped_and_sync_does_not_create_rows(module_runtime):
    runtime = module_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats":authored_stats()})).status_code == 200
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "Other")
        other = accounts.login(session, runtime.settings, name="Other")["secret"]
    before = database_rows(runtime)
    assert mission(runtime, other) == {"value":0, "target":1}
    after = database_rows(runtime)
    for name in ("module_mission_progress", "module_mission_events"):
        assert before[name] == after[name]
    assert mission(runtime, token)["value"] == 1


@pytest.mark.parametrize("kind", ["hash", "formation", "entry"])
def test_corrupt_start_admission_cannot_commit_any_settlement(module_runtime, kind):
    runtime = module_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        with runtime.database.transaction() as session:
            battle = session.get(m.BattleSession, ident)
            context = copy.deepcopy(battle.native_context)
            if kind == "hash":
                context["module_mission_admission"]["hash"] = "0" * 64
            elif kind == "formation":
                battle.squad_snapshot = [{**battle.squad_snapshot[0], "level":2}]
            else:
                from terralocal.server.gamedata.repository import fingerprint

                value = context["module_mission_admission"]["value"]
                value["entries"][0]["skill_id"] = "skill_other"
                context["module_mission_admission"]["hash"] = fingerprint(value)
            battle.native_context = context
        before = database_rows(runtime)
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats":authored_stats()}))
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "INVALID_MODULE_MISSION_STATE"
        assert database_rows(runtime) == before


def test_additive_upgrade_from_0039_retains_all_previous_rows(module_runtime, tmp_path):
    target = tmp_path / "previous.sqlite3"
    module_runtime.database.backup(target)
    with sqlite3.connect(target) as db:
        db.execute("DROP TABLE module_mission_events")
        db.execute("DROP TABLE module_mission_progress")
        db.execute("UPDATE alembic_version SET version_num=?", (CRISIS_V2_BATTLE_REVISION,))
        names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name!='alembic_version' AND name NOT LIKE 'sqlite_%'")]
        before = {name:db.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall() for name in names}
    candidate = Database(target)
    try:
        candidate.initialize()
        with sqlite3.connect(target) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (REVISION,)
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
            assert {name:db.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall() for name in names} == before
            assert db.execute("SELECT count(*) FROM module_mission_progress").fetchone() == (0,)
            assert db.execute("SELECT count(*) FROM module_mission_events").fetchone() == (0,)
    finally:
        candidate.close()


@pytest.mark.parametrize("damage", ["target", "event-count", "missing-event", "actor-account", "data-hash",
                                    "battle-state", "battle-stage", "usage-hash", "admission-hash",
                                    "missing-source", "one-table", "both-tables", "missing-column"])
def test_preflight_refuses_corrupt_task_state_before_any_writable_startup(module_runtime, monkeypatch, damage):
    runtime = module_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats":authored_stats()})).status_code == 200
    runtime.database.close()
    path = runtime.database.path
    with closing(sqlite3.connect(path)) as db, db:
        if damage == "target":
            db.execute("UPDATE module_mission_progress SET target=2")
        elif damage == "event-count":
            db.execute("UPDATE module_mission_events SET observed_count=2")
        elif damage == "missing-event":
            db.execute("DELETE FROM module_mission_events")
        elif damage == "actor-account":
            db.execute("UPDATE operators SET account_id=999 WHERE id=1")
        elif damage == "data-hash":
            db.execute("UPDATE module_mission_progress SET data_hash=?", ("0" * 64,))
        elif damage in {"battle-state", "battle-stage"}:
            column, value = ("state", "ABORTED") if damage == "battle-state" else ("stage_id", "test_2")
            db.execute('UPDATE battle_sessions SET "' + column + '"=?', (value,))
        elif damage in {"usage-hash", "admission-hash"}:
            value = json.loads(db.execute("SELECT native_context FROM battle_sessions").fetchone()[0])
            if damage == "usage-hash":
                value["usage_hash"] = "0" * 64
            else:
                value["module_mission_admission"]["hash"] = "0" * 64
            db.execute("UPDATE battle_sessions SET native_context=?", (json.dumps(value),))
        elif damage == "missing-source":
            db.execute("DELETE FROM battle_sessions")
        elif damage in {"one-table", "both-tables"}:
            db.execute("DROP TABLE module_mission_events")
            if damage == "both-tables":
                db.execute("DROP TABLE module_mission_progress")
        else:
            db.execute("ALTER TABLE module_mission_progress RENAME COLUMN progress TO broken_progress")
    before = path.read_bytes()
    writable = []
    monkeypatch.setattr(Database, "initialize", lambda self:writable.append(True))
    with pytest.raises(ValueError, match="模组任务"):
        Runtime(runtime.settings)
    assert writable == [] and path.read_bytes() == before


def test_completed_task_and_origin_survive_standalone_backup_recovery(module_runtime, tmp_path):
    from terralocal.server.services.backups import backup_existing_save, recover_backup

    runtime = module_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats":authored_stats()})).status_code == 200
    before = database_rows(runtime)
    archive = backup_existing_save(runtime.settings)
    target = tmp_path / "recovered" / "save.sqlite3"
    recover_backup(runtime.settings, archive["name"], target)
    with closing(sqlite3.connect(target)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        for name in ("module_mission_progress", "module_mission_events"):
            assert db.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall() == before[name]


def test_0040_ddl_failure_rolls_back_both_tables_and_version(module_runtime, tmp_path, monkeypatch):
    from terralocal.server.persistence import migrations

    target = tmp_path / "previous.sqlite3"
    module_runtime.database.backup(target)
    with closing(sqlite3.connect(target)) as db, db:
        db.execute("DROP TABLE module_mission_events")
        db.execute("DROP TABLE module_mission_progress")
        db.execute("UPDATE alembic_version SET version_num=?",(CRISIS_V2_BATTLE_REVISION,))
        before_schema = db.execute("SELECT type,name,sql FROM sqlite_master ORDER BY type,name").fetchall()
        before_version = db.execute("SELECT * FROM alembic_version").fetchall()
    original = migrations._module_mission_tables

    def fail_after_tables(connection):
        original(connection)
        raise ValueError("Authored DDL failure after both module tables")

    monkeypatch.setattr(migrations, "_module_mission_tables", fail_after_tables)
    with closing(Database(target)) as candidate, pytest.raises(ValueError, match="Authored DDL"):
        candidate.initialize()
    with closing(sqlite3.connect(target)) as db:
        assert db.execute("SELECT type,name,sql FROM sqlite_master ORDER BY type,name").fetchall() == before_schema
        assert db.execute("SELECT * FROM alembic_version").fetchall() == before_version


@pytest.mark.parametrize("feature,version", [
    ("crisis", "0039_crisis_v2_battles"), ("crisis", "0040_module_mission_progress"),
    *[("bank", value) for value in ("0035_rogue_bank_journals", "0036_rogue_bank_awards",
                                    "0037_rogue_battle_loot_plans", "0038_crisis_v2_state",
                                    "0039_crisis_v2_battles", "0040_module_mission_progress")],
    *[("closure", value) for value in ("0034_rogue_run_closures", "0035_rogue_bank_journals",
                                       "0036_rogue_bank_awards", "0037_rogue_battle_loot_plans",
                                       "0038_crisis_v2_state", "0039_crisis_v2_battles",
                                       "0040_module_mission_progress")],
])
def test_feature_guards_are_kept_from_their_first_required_version(module_runtime, tmp_path, feature, version):
    from terralocal.server.domain import crisis_v2, rogue_banks, rogue_giveup

    target = tmp_path / (feature + ".sqlite3")
    module_runtime.database.backup(target)
    with closing(sqlite3.connect(target)) as db, db:
        db.execute("UPDATE alembic_version SET version_num=?",(version,))
        if feature == "crisis":
            db.execute("DROP TABLE crisis_v2_battles")
        elif feature == "bank":
            db.execute("DROP TABLE rlv2_bank_visits")
            db.execute("DROP TABLE rlv2_bank_wallets")
        else:
            db.execute("DROP TABLE rlv2_run_closures")
    before = target.read_bytes()
    operation = {"crisis":crisis_v2.preflight, "bank":rogue_banks.preflight, "closure":rogue_giveup.preflight}[feature]
    with pytest.raises(ValueError):
        operation(module_runtime.data, target)
    assert target.read_bytes() == before


@pytest.mark.parametrize("version", ["0036_rogue_bank_awards", "0037_rogue_battle_loot_plans",
                                    "0038_crisis_v2_state", "0039_crisis_v2_battles", "0040_module_mission_progress"])
def test_awards_column_is_required_for_each_known_awards_capable_version(module_runtime, tmp_path, version):
    from terralocal.server.domain import rogue_banks

    target = tmp_path / "missing-awards.sqlite3"
    module_runtime.database.backup(target)
    with closing(sqlite3.connect(target)) as db, db:
        db.execute("ALTER TABLE rlv2_bank_wallets DROP COLUMN awards")
        db.execute("UPDATE alembic_version SET version_num=?",(version,))
    before = target.read_bytes()
    with pytest.raises(ValueError):
        rogue_banks.preflight(module_runtime.data, target)
    assert target.read_bytes() == before
