"""Native template changes share growth but persist independent patch state."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_character_patches import BASE, PATCH, patch_tables
from test_module_catalog import write_tables
from test_native_battle_start import login
from test_native_battle_usage import database_rows

from terralocal.config import Settings
from terralocal.server.domain import accounts
from terralocal.server.domain.context import Context
from terralocal.server.gamedata import import_data
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.persistence.migrations import MODULE_MISSION_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.backups import backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime

BASE_SKIN = BASE + "#1"
PATCH_SKIN = PATCH + "#2"


def template_tables():
    value = patch_tables()
    character = value["char_patch_table"]["patchChars"][PATCH]
    character["skills"][0]["skillId"] = "patch_skill"
    value["skill_table"]["patch_skill"] = value["skill_table"]["skill"]
    value["skin_table"] = {
        "charSkins": {
            BASE_SKIN: {"skinId": BASE_SKIN, "charId": BASE, "tmplId": None, "isBuySkin": False, "displaySkin": {}},
            PATCH_SKIN: {"skinId": PATCH_SKIN, "charId": BASE, "tmplId": PATCH, "isBuySkin": False, "displaySkin": {}},
        },
        "buildinEvolveMap": {BASE: {"0": BASE_SKIN}},
        "buildinPatchMap": {BASE: {PATCH: PATCH_SKIN}},
    }
    return value


@pytest.fixture
def template_runtime(tmp_path):
    value = template_tables()
    source = tmp_path / "source"
    write_tables(source, value)
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    runtime = Runtime(settings)
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 30
        accounts.create_account(session, runtime.data, "Doctor")
    yield runtime
    runtime.database.close()


def qualify(runtime, *, stars=3, at=30):
    with runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at = at
        for stage_id, count in (("test_1", 1), ("test_2", stars)):
            row = session.get(m.StageProgress, (1, stage_id))
            if row is None:
                row = m.StageProgress(account_id=1, stage_id=stage_id, unlocked=True)
                session.add(row)
            row.stars = count


def change(client, token, *, target=PATCH, seq="template-change", **extra):
    return client.post("/charBuild/changeCharTemplate", headers={"secret": token, "seqnum": seq},
                       json={"charInstId": 1, "templateId": target, **extra})


def test_native_qualified_template_change_delta_and_cold(template_runtime):
    runtime, token = template_runtime, login(template_runtime)
    qualify(runtime)
    before = runtime.sync(token)["user"]
    rows = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        result = change(client, token)
        assert result.status_code == 200, result.text
        after = runtime.sync(token)["user"]
        assert apply(before, result.json()["playerDataDelta"]) == after
        char = after["troop"]["chars"]["1"]
        assert char["currentTmpl"] == PATCH
        assert char["tmpl"][BASE]["skinId"] == BASE_SKIN
        assert char["tmpl"][PATCH]["skinId"] == PATCH_SKIN
        assert char["tmpl"][PATCH]["skills"][0]["skillId"] == "patch_skill"
        assert char["skills"][0]["skillId"] == "skill"
        for name in ("level", "exp", "evolvePhase", "favorPoint", "potentialRank", "mainSkillLvl", "skin"):
            assert char[name] == before["troop"]["chars"]["1"][name]
        assert change(client, token).json() == result.json()
        for name in ("currencies", "inventory_items", "squad_slots"):
            assert database_rows(runtime)[name] == rows[name]
    saved = runtime.sync(token)["user"]
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(token)["user"] == saved
        with TestClient(create_game_app(cold)) as client:
            assert change(client, token, seq="cold-same").status_code == 200
            assert cold.sync(token)["user"] == saved
    finally:
        cold.database.close()


@pytest.mark.parametrize("stars,at", [(0, 30), (2, 30), (3, 28)])
def test_template_requires_all_explicit_stage_and_time_conditions(template_runtime, stars, at):
    runtime, token = template_runtime, login(template_runtime)
    qualify(runtime, stars=stars, at=at)
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        result = change(client, token)
        assert result.status_code == 409
    assert database_rows(runtime) == before


@pytest.mark.parametrize("target", [None, True, 2, ""])
def test_template_request_remains_strict(template_runtime, target):
    runtime, token = template_runtime, login(template_runtime)
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert change(client, token, target=target).status_code == 422
    assert database_rows(runtime) == before


def test_template_unlock_and_selection_are_monotonic_across_clock_rewind(template_runtime):
    runtime, token = template_runtime, login(template_runtime)
    qualify(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert change(client, token).status_code == 200
        qualify(runtime, stars=0, at=0)
        assert change(client, token, target=BASE, seq="return-base").status_code == 200
        assert change(client, token, seq="return-patch").status_code == 200
        assert runtime.sync(token)["user"]["troop"]["chars"]["1"]["currentTmpl"] == PATCH
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.OperatorTemplate).count() == 1
        assert session.query(m.DomainEvent).filter_by(event_type="CharacterTemplateUnlocked").count() == 1


def test_credited_progress_and_template_ownership_share_one_transaction_delta(template_runtime):
    runtime, token = template_runtime, login(template_runtime)
    before = runtime.sync(token)["user"]

    def credited(ctx):
        for stage_id, stars in (("test_1", 1), ("test_2", 3)):
            row = ctx.session.get(m.StageProgress, (ctx.account_id, stage_id))
            if row is None:
                row = m.StageProgress(account_id=ctx.account_id, stage_id=stage_id, unlocked=True)
                ctx.session.add(row)
            row.stars = stars
        return {}

    result = runtime.mutate(token, None, "qa-credit", "authored-template-progress", {}, credited)
    after = runtime.sync(token)["user"]
    assert apply(before, result["playerDataDelta"]) == after
    assert PATCH in after["troop"]["chars"]["1"]["tmpl"]
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.OperatorTemplate).count() == 1
        assert session.query(m.DomainEvent).filter_by(event_type="CharacterTemplateUnlocked").count() == 1


@pytest.mark.parametrize("damage", ["missing-row", "wrong-skin", "unknown-template", "wrong-version",
                                   "orphan", "default-skill", "empty-pointer", "missing-table"])
def test_template_corruption_rejected_before_writable_start(template_runtime, monkeypatch, damage):
    runtime, token = template_runtime, login(template_runtime)
    qualify(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert change(client, token).status_code == 200
    runtime.database.close()
    path = runtime.settings.database_path
    with sqlite3.connect(path) as db:
        if damage == "missing-row":
            db.execute("DELETE FROM operator_templates")
        elif damage == "wrong-skin":
            db.execute("UPDATE operator_templates SET skin_id=?", (BASE_SKIN,))
        elif damage == "unknown-template":
            db.execute("UPDATE operator_templates SET template_id='unknown'")
        elif damage == "wrong-version":
            db.execute("UPDATE operator_templates SET gamedata_hash=?", ("f" * 64,))
        elif damage == "orphan":
            db.execute("UPDATE operator_templates SET operator_id=999")
        elif damage == "default-skill":
            db.execute("UPDATE operator_templates SET default_skill=99")
        elif damage == "empty-pointer":
            db.execute("DELETE FROM operator_templates")
            db.execute("UPDATE operators SET current_template=''")
        else:
            db.execute("DROP TABLE operator_templates")
    before = path.read_bytes()
    writable = []
    monkeypatch.setattr(Database, "initialize", lambda _self: writable.append(True))
    with pytest.raises(ValueError, match="形态"):
        Runtime(runtime.settings)
    assert not writable and path.read_bytes() == before


def test_late_template_projection_failure_rolls_back_grant_selection_and_receipt(template_runtime, monkeypatch):
    runtime, token = template_runtime, login(template_runtime)
    qualify(runtime)
    before = database_rows(runtime)
    original = SyncDataAssembler.assemble

    def fail_after_switch(self):
        if self.ctx.session.get(m.Operator, 1).current_template == PATCH:
            raise RuntimeError("Authored failure after template ownership and selection")
        return original(self)

    monkeypatch.setattr(SyncDataAssembler, "assemble", fail_after_switch)
    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        assert change(client, token).status_code == 500
    assert database_rows(runtime) == before


def test_template_backup_and_restore_keep_source_and_shared_state(template_runtime, tmp_path):
    runtime, token = template_runtime, login(template_runtime)
    qualify(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert change(client, token).status_code == 200
    expected = database_rows(runtime)
    archive = backup_existing_save(runtime.settings)
    target = tmp_path / "restored-template.sqlite3"
    recover_backup(runtime.settings, archive["name"], target)
    with sqlite3.connect(target) as db:
        for name in ("operator_templates", "operators", "operator_skills", "domain_events", "receipts"):
            assert db.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall() == expected[name]


def legacy_save(runtime):
    from schema_legacy import remove_squad_template_state

    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        remove_squad_template_state(db)
        db.execute("DROP TABLE operator_templates")
        db.execute("ALTER TABLE operators DROP COLUMN current_template")
        db.execute("UPDATE alembic_version SET version_num=?", (MODULE_MISSION_REVISION,))
        return db.execute("SELECT * FROM operators ORDER BY id").fetchall()


def test_0040_migration_preserves_existing_operators_and_adds_empty_template_state(template_runtime):
    runtime = template_runtime
    before = legacy_save(runtime)
    cold = Runtime(runtime.settings)
    try:
        with sqlite3.connect(runtime.settings.database_path) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (REVISION,)
            assert db.execute("SELECT * FROM operators ORDER BY id").fetchall() == [(*row, None) for row in before]
            assert db.execute("SELECT COUNT(*) FROM operator_templates").fetchone() == (0,)
    finally:
        cold.database.close()


def test_template_migration_failure_rolls_back_schema_and_version(template_runtime, monkeypatch):
    from terralocal.server.persistence import migrations

    runtime = template_runtime
    before = legacy_save(runtime)
    original = migrations._character_template_schema

    def fail_after_schema(connection, operations):
        original(connection, operations)
        raise RuntimeError("Authored failure before version stamp")

    monkeypatch.setattr(migrations, "_character_template_schema", fail_after_schema)
    with pytest.raises(RuntimeError, match="version stamp"):
        Runtime(runtime.settings)
    with sqlite3.connect(runtime.settings.database_path) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (MODULE_MISSION_REVISION,)
        assert "current_template" not in {r[1] for r in db.execute("PRAGMA table_info(operators)")}
        assert db.execute("SELECT name FROM sqlite_master WHERE name='operator_templates'").fetchone() is None
        assert db.execute("SELECT * FROM operators ORDER BY id").fetchall() == before


def test_independent_run_projection_does_not_inherit_player_template_by_id(template_runtime):
    runtime, token = template_runtime, login(template_runtime)
    qualify(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert change(client, token).status_code == 200
    with runtime.database.transaction(write=False) as session:
        owner = session.get(m.Operator, 1)
        # A run's ordinal can match a real player's instance ID. It is still
        # independent, and deliberately has no persisted current_template field.
        independent = SimpleNamespace(**{col.name: getattr(owner, col.name) for col in m.Operator.__table__.columns
                                         if col.name not in {"account_id", "current_template"}})
        value = SyncDataAssembler(Context(session, runtime.data, 1)).operator(independent, {}, player_templates=False)
        assert value["instId"] == owner.id and "currentTmpl" not in value and "tmpl" not in value
        assert value["skills"][0]["skillId"] == "skill"
        assert session.get(m.Operator, 1).current_template == PATCH


def test_template_entitlement_and_selection_remain_account_scoped(template_runtime):
    runtime, token = template_runtime, login(template_runtime)
    with runtime.database.transaction() as session:
        other = accounts.create_account(session, runtime.data, "Other")
        other_id = other.id
        other_token = accounts.login(session, runtime.settings, name="Other")["secret"]
        other_operator = session.query(m.Operator).filter_by(account_id=other_id, char_id=BASE).one().id
    qualify(runtime)
    runtime.sync(token)
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert change(client, other_token).status_code == 404
        response = client.post("/charBuild/changeCharTemplate", headers={"secret": other_token, "seqnum": "own-locked"},
                               json={"charInstId": other_operator, "templateId": PATCH})
        assert response.status_code == 409
    assert database_rows(runtime) == before
    other_character = runtime.sync(other_token)["user"]["troop"]["chars"][str(other_operator)]
    assert set(other_character["tmpl"]) == {BASE} and other_character["currentTmpl"] == BASE
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.OperatorTemplate, (other_operator, PATCH)) is None
        assert session.get(m.Operator, 1).current_template is None


def test_concurrent_template_retries_grant_and_select_once(template_runtime):
    from terralocal.server.domain.character_templates import change as select_template

    runtime, token = template_runtime, login(template_runtime)
    qualify(runtime)
    before = database_rows(runtime)
    payload = {"charInstId": 1, "templateId": PATCH}

    def select(seq):
        return runtime.mutate(token, None, seq, "native-character-template", payload,
                              lambda ctx: select_template(ctx, 1, PATCH))

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(select, ["same", "same", "same", "other-1", "other-2", "other-3"]))
    assert results[0] == results[1] == results[2]
    assert runtime.sync(token)["user"]["troop"]["chars"]["1"]["currentTmpl"] == PATCH
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.OperatorTemplate).count() == 1
        assert session.query(m.DomainEvent).filter_by(event_type="CharacterTemplateUnlocked").count() == 1
        assert session.query(m.DomainEvent).filter_by(event_type="CharacterTemplateSelected").count() == 1
        assert session.query(m.Receipt).count() == 4
    after = database_rows(runtime)
    for name in ("currencies", "inventory_items", "squad_slots"):
        assert after[name] == before[name]
