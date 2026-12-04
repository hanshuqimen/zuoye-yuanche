"""Native template formations persist independently from the player's selector."""

import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from test_character_templates import BASE, PATCH, qualify, template_tables
from test_character_templates import template_runtime as template_runtime  # noqa: F401
from test_module_catalog import definition, write_tables
from test_native_battle_start import login
from test_native_battle_usage import database_rows

from terralocal.config import Settings
from terralocal.server.api.schemas import SquadSlot
from terralocal.server.domain import accounts, operators
from terralocal.server.gamedata import import_data
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.persistence.migrations import CHARACTER_TEMPLATE_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.backups import BackupService, backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime


def formation_tables():
    tables = template_tables()
    for char, ident in ((tables["character_table"][BASE], "base_second"),
                        (tables["char_patch_table"]["patchChars"][PATCH], "patch_second")):
        second = deepcopy(char["skills"][0])
        second["skillId"] = ident
        char["skills"].append(second)
        tables["skill_table"][ident] = deepcopy(tables["skill_table"]["skill"])
    module = definition("module_patch", category="INITIAL")
    module["tmplId"] = PATCH
    tables["uniequip_table"]["equipDict"]["module_patch"] = module
    tables["uniequip_table"]["charEquip"][PATCH] = ["module_patch"]
    return tables


@pytest.fixture
def rich_runtime(tmp_path):
    tables = formation_tables()
    source = tmp_path / "source"
    write_tables(source, tables)
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    runtime = Runtime(settings)
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 30
        accounts.create_account(session, runtime.data, "Doctor")
        session.add(m.Squad(account_id=1, squad_id="other", name="Other squad"))
    yield runtime
    runtime.database.close()


def ready(runtime):
    token = login(runtime)
    qualify(runtime)
    runtime.sync(token)
    return token


def body(*, current=PATCH, change_skill=0, squad="0", base_skill=0, patch_skill=0):
    return {"squadId": squad, "changeSkill": change_skill, "slots": [{
        "charInstId": 1, "currentTmpl": current,
        "tmpl": {BASE: {"skillIndex": base_skill, "currentEquip": None},
                 PATCH: {"skillIndex": patch_skill, "currentEquip": None}}}]}


def save(client, token, payload=None, *, seq="template-formation"):
    return client.post("/quest/squadFormation", json=payload if payload is not None else body(),
                       headers={"secret": token, "seqnum": seq})


def test_native_template_formation_delta_retry_and_cold_preserve_player_selection(template_runtime):
    runtime, token = template_runtime, login(template_runtime)
    qualify(runtime)
    before = runtime.sync(token)["user"]
    original = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        response = save(client, token)
        assert response.status_code == 200, response.text
        after = runtime.sync(token)["user"]
        assert apply(before, response.json()["playerDataDelta"]) == after
        slot = after["troop"]["squads"]["0"]["slots"][0]
        assert slot["currentTmpl"] == PATCH and slot["tmpl"] == body()["slots"][0]["tmpl"]
        assert after["troop"]["chars"]["1"] == before["troop"]["chars"]["1"]
        assert save(client, token).json() == response.json()
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.Operator, 1).current_template is None
    for name in ("currencies", "inventory_items", "operator_templates", "operators"):
        assert database_rows(runtime)[name] == original[name]
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(token)["user"] == after
    finally:
        cold.database.close()


def test_two_squads_and_player_defaults_are_independent(rich_runtime):
    runtime, token = rich_runtime, ready(rich_runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save(client, token, body(base_skill=1, patch_skill=1, change_skill=1)).status_code == 200
        assert save(client, token, body(current=BASE, squad="other"), seq="other").status_code == 200
        state = runtime.sync(token)["user"]["troop"]
        assert state["squads"]["0"]["slots"][0]["currentTmpl"] == PATCH
        assert state["squads"]["other"]["slots"][0]["currentTmpl"] == BASE
        char = state["chars"]["1"]
        assert char["currentTmpl"] == BASE and char["defaultSkillIndex"] == 0
        assert char["tmpl"][BASE]["defaultSkillIndex"] == 0
        assert char["tmpl"][PATCH]["defaultSkillIndex"] == 1
        assert client.post("/charBuild/changeCharTemplate", headers={"secret": token, "seqnum": "player-select"},
                           json={"charInstId": 1, "templateId": PATCH}).status_code == 200
        assert runtime.sync(token)["user"]["troop"]["squads"] == state["squads"]
        assert save(client, token, body(current=BASE, squad="other", base_skill=1, change_skill=1), seq="base-skill").status_code == 200
    char = runtime.sync(token)["user"]["troop"]["chars"]["1"]
    assert char["defaultSkillIndex"] == 1 and char["tmpl"][PATCH]["defaultSkillIndex"] == 1


def test_partial_map_replaces_only_submitted_slot_and_retains_base_fallback(rich_runtime):
    runtime, token = rich_runtime, ready(rich_runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save(client, token, body(base_skill=1)).status_code == 200
        partial = body(patch_skill=1)
        del partial["slots"][0]["tmpl"][BASE]
        assert save(client, token, partial, seq="partial").status_code == 200
    slot = runtime.sync(token)["user"]["troop"]["squads"]["0"]["slots"][0]
    assert slot["skillIndex"] == 1 and set(slot["tmpl"]) == {PATCH}
    assert slot["tmpl"][PATCH]["skillIndex"] == 1


def test_template_gear_is_owned_scoped_and_does_not_change_player_default(rich_runtime):
    runtime, token = rich_runtime, ready(rich_runtime)
    with runtime.database.transaction() as session:
        for ident in ("module_initial", "module_patch"):
            session.add(m.OperatorModule(operator_id=1, module_id=ident, unlocked=True, level=1))
    request = body()
    request["slots"][0]["tmpl"][BASE]["currentEquip"] = "module_initial"
    request["slots"][0]["tmpl"][PATCH]["currentEquip"] = "module_patch"
    with TestClient(create_game_app(runtime)) as client:
        response = save(client, token, request)
        assert response.status_code == 200, response.text
        state = database_rows(runtime)
        wrong = deepcopy(request)
        wrong["slots"][0]["tmpl"][PATCH]["currentEquip"] = "module_initial"
        assert save(client, token, wrong, seq="wrong-scope").status_code == 409
        assert database_rows(runtime) == state
    troop = runtime.sync(token)["user"]["troop"]
    assert troop["chars"]["1"]["currentEquip"] is None
    assert troop["chars"]["1"]["tmpl"][PATCH]["currentEquip"] is None
    assert troop["squads"]["0"]["slots"][0]["tmpl"] == request["slots"][0]["tmpl"]


@pytest.mark.parametrize("damage", ["empty-current", "missing-map", "empty-map", "missing-current-entry",
                                   "mixed-skill", "mixed-gear", "null-current-map", "bool-skill", "unknown-field"])
def test_template_wire_branches_are_strict_without_writes(rich_runtime, damage):
    runtime, token = rich_runtime, ready(rich_runtime)
    request = body()
    slot = request["slots"][0]
    if damage == "empty-current":
        slot["currentTmpl"] = ""
    elif damage == "missing-map":
        del slot["tmpl"]
    elif damage == "empty-map":
        slot["tmpl"] = {}
    elif damage == "missing-current-entry":
        del slot["tmpl"][PATCH]
    elif damage == "mixed-skill":
        slot["skillIndex"] = 0
    elif damage == "mixed-gear":
        slot["currentEquip"] = None
    elif damage == "null-current-map":
        slot["currentTmpl"] = None
    elif damage == "bool-skill":
        slot["tmpl"][PATCH]["skillIndex"] = True
    else:
        slot["tmpl"][PATCH]["unused"] = 1
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save(client, token, request).status_code == 422
    assert database_rows(runtime) == before


@pytest.mark.parametrize("damage", ["unknown-template", "locked-skill", "unowned-gear", "duplicate", "unowned-template"])
def test_template_business_failures_roll_back_all_slots_and_defaults(rich_runtime, damage):
    runtime, token = rich_runtime, ready(rich_runtime)
    request = body(change_skill=1, patch_skill=1)
    slot = request["slots"][0]
    if damage == "unknown-template":
        slot["tmpl"]["unknown-template"] = {"skillIndex": 0, "currentEquip": None}
    elif damage == "locked-skill":
        slot["tmpl"][PATCH]["skillIndex"] = 2
    elif damage == "unowned-gear":
        slot["tmpl"][PATCH]["currentEquip"] = "module_patch"
    elif damage == "duplicate":
        request["slots"].append(deepcopy(slot))
    else:
        with runtime.database.transaction() as session:
            # An existing stage/time precondition no longer qualifies. The
            # request itself must not create an entitlement from its map.
            session.get(m.StageProgress, (1, "test_2")).stars = 0
            session.delete(session.get(m.OperatorTemplate, (1, PATCH)))
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        response = save(client, token, request)
        assert response.status_code == (400 if damage == "duplicate" else 409), response.text
    assert database_rows(runtime) == before


def test_clearing_or_using_legacy_slot_removes_template_state(rich_runtime):
    runtime, token = rich_runtime, ready(rich_runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save(client, token).status_code == 200
        request = {"squadId": "0", "changeSkill": 0, "slots": [{"charInstId": 1, "skillIndex": 0}]}
        assert save(client, token, request, seq="base-slot").status_code == 200
        slot = runtime.sync(token)["user"]["troop"]["squads"]["0"]["slots"][0]
        assert slot == {"charInstId": 1, "skillIndex": 0, "currentEquip": None}
        assert save(client, token, seq="again").status_code == 200
        assert save(client, token, {"squadId": "0", "changeSkill": 0, "slots": []}, seq="clear").status_code == 200
    assert runtime.sync(token)["user"]["troop"]["squads"]["0"]["slots"] == [None] * 12


def test_late_failure_rolls_back_template_slot_defaults_event_and_receipt(rich_runtime, monkeypatch):
    runtime, token = rich_runtime, ready(rich_runtime)
    before = database_rows(runtime)
    original = SyncDataAssembler.assemble

    def fail_after_save(self):
        slot = self.ctx.session.get(m.SquadSlot, (1, "0", 0))
        if slot is not None and slot.template_state is not None:
            raise RuntimeError("Authored failure after template slot/default/event writes")
        return original(self)

    monkeypatch.setattr(SyncDataAssembler, "assemble", fail_after_save)
    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        assert save(client, token, body(change_skill=1, patch_skill=1)).status_code == 500
    assert database_rows(runtime) == before


def test_concurrent_template_formation_retry_has_one_event_and_no_charges(rich_runtime):
    runtime, token = rich_runtime, ready(rich_runtime)
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client, ThreadPoolExecutor(max_workers=6) as pool:
        responses = list(pool.map(lambda seq: save(client, token, seq=seq), ["same"] * 3 + ["a", "b", "c"]))
    assert all(response.status_code == 200 for response in responses)
    assert responses[0].json() == responses[1].json() == responses[2].json()
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.Receipt).count() == 4
        assert session.query(m.DomainEvent).filter_by(event_type="SquadTemplateFormationSaved").count() == 1
    after = database_rows(runtime)
    for name in ("operators", "operator_templates", "operator_modules", "currencies", "inventory_items"):
        assert after[name] == before[name]


def test_template_slot_backup_and_independent_recovery(rich_runtime, tmp_path):
    runtime, token = rich_runtime, ready(rich_runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save(client, token, body(patch_skill=1)).status_code == 200
    before = database_rows(runtime)
    archive = backup_existing_save(runtime.settings)
    target = tmp_path / "recovered" / "formation.sqlite3"
    recover_backup(runtime.settings, archive["name"], target)
    with sqlite3.connect(target) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (REVISION,)
        for name in ("squad_slots", "operators", "operator_templates", "receipts", "domain_events"):
            assert db.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall() == before[name]


@pytest.mark.parametrize("damage", ["invalid-json", "json-null", "policy", "hash", "empty-current", "bool-skill",
                                   "missing-current-entry", "wrong-module", "foreign-owner", "missing-column"])
def test_bad_template_slot_is_rejected_before_writable_start(rich_runtime, monkeypatch, damage):
    runtime, token = rich_runtime, ready(rich_runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save(client, token).status_code == 200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        raw = db.execute("SELECT template_state FROM squad_slots WHERE account_id=1 AND squad_id='0' AND slot=0").fetchone()[0]
        state = json.loads(raw)
        if damage == "invalid-json":
            raw = "invalid-json"
        elif damage == "json-null":
            raw = "null"
        elif damage == "foreign-owner":
            db.execute("UPDATE squad_slots SET account_id=999 WHERE squad_id='0'")
        elif damage == "missing-column":
            db.execute("ALTER TABLE squad_slots DROP COLUMN template_state")
        else:
            if damage == "policy":
                state["policy"] = "unknown-policy"
            elif damage == "hash":
                state["gamedata_hash"] = "0" * 64
            elif damage == "empty-current":
                state["currentTmpl"] = ""
            elif damage == "bool-skill":
                state["tmpl"][PATCH]["skillIndex"] = True
            elif damage == "missing-current-entry":
                del state["tmpl"][PATCH]
            else:
                state["tmpl"][PATCH]["currentEquip"] = "module_initial"
            raw = json.dumps(state)
        if damage not in {"foreign-owner", "missing-column"}:
            db.execute("UPDATE squad_slots SET template_state=? WHERE squad_id='0'", (raw,))
    held = runtime.settings.database_path.read_bytes()
    writable = []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError, match="编队形态"):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held


@pytest.mark.parametrize("rollback", [False, True])
def test_0041_additive_slot_migration_preserves_every_old_column(rich_runtime, monkeypatch, rollback):
    from terralocal.server.persistence import migrations

    runtime = rich_runtime
    token = ready(runtime)
    before_user = runtime.sync(token)["user"]
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("ALTER TABLE squad_slots DROP COLUMN template_state")
        db.execute("UPDATE alembic_version SET version_num=?", (CHARACTER_TEMPLATE_REVISION,))
    before = database_rows(runtime)
    if rollback:
        original = migrations._squad_template_schema

        def fail_after_column(connection, operations):
            original(connection, operations)
            raise RuntimeError("Authored failure after squad template column")

        monkeypatch.setattr(migrations, "_squad_template_schema", fail_after_column)
        with pytest.raises(RuntimeError, match="after squad template"):
            Runtime(runtime.settings)
        assert database_rows(runtime) == before
        monkeypatch.setattr(migrations, "_squad_template_schema", original)
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(token)["user"] == before_user
        after = database_rows(cold)
        assert [row[:-1] for row in after["squad_slots"]] == before["squad_slots"]
        assert all(row[-1] is None for row in after["squad_slots"])
        for name, rows in before.items():
            if name not in {"squad_slots", "alembic_version"}:
                assert after[name] == rows
    finally:
        cold.database.close()


def test_template_formation_authentication_and_account_entitlement_are_isolated(rich_runtime):
    runtime, token = rich_runtime, ready(rich_runtime)
    with runtime.database.transaction() as session:
        other = accounts.create_account(session, runtime.data, "Other")
        other_token = accounts.login(session, runtime.settings, name="Other")["secret"]
        other_operator = session.query(m.Operator).filter_by(account_id=other.id, char_id=BASE).one().id
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert client.post("/quest/squadFormation", headers={"seqnum": "no-auth"}, json=body()).status_code == 401
        assert client.post("/quest/squadFormation", headers={"secret": token, "uid": "wrong", "seqnum": "wrong-uid"},
                           json=body()).status_code == 401
        assert save(client, other_token).status_code == 404
        request = body()
        request["slots"][0]["charInstId"] = other_operator
        assert save(client, other_token, request, seq="own-locked").status_code == 409
    assert database_rows(runtime) == before


def test_local_start_uses_saved_template_instead_of_substituting_base(rich_runtime):
    runtime, token = rich_runtime, ready(rich_runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save(client, token).status_code == 200
        before = runtime.sync(token)["user"]["status"]["ap"]
        response = client.post("/local/v1/battle/start", headers={"secret": token, "seqnum": "template-battle"},
                               json={"stageId": "test_1", "squadId": "0"})
        assert response.status_code == 200, response.text
    with runtime.database.transaction(write=False) as session:
        source = session.get(m.BattleSession, response.json()["battleId"])
        assert source.squad_snapshot[0]["tmplId"] == PATCH
        assert source.squad_snapshot[0]["templateSnapshot"]["skinId"] == PATCH + "#2"
        assert session.get(m.SanityState, 1).current == before - runtime.data.stage("test_1")["apCost"]


def test_legacy_plain_slot_receipt_retries_after_native_shape_extension(rich_runtime):
    runtime, token = rich_runtime, ready(rich_runtime)
    request = {"squadId": "0", "changeSkill": 0, "slots": [{"charInstId": 1, "skillIndex": 0}]}
    # Authored pre-0042 request canonicalization, using the unchanged original
    # three-field type. The real receipt path stores its fingerprint and delta.
    command = {**request, "changeSkill": False,
               "slots": [SquadSlot.model_validate(request["slots"][0]).model_dump()]}

    def legacy_action(ctx):
        operators.formation(ctx, "0", command["slots"], change_skill=False)
        return {}

    original = runtime.mutate(token, None, "legacy-receipt", "native-squad-formation", command, legacy_action)
    before = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        response = save(client, token, request, seq="legacy-receipt")
        assert response.status_code == 200, response.text
        assert response.json() == original
    assert database_rows(runtime) == before


def test_template_slot_cannot_refer_to_a_deleted_account(rich_runtime, monkeypatch):
    runtime, token = rich_runtime, ready(rich_runtime)
    request = body(current=BASE)
    del request["slots"][0]["tmpl"][PATCH]
    with TestClient(create_game_app(runtime)) as client:
        assert save(client, token, request).status_code == 200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("DELETE FROM operator_templates")
        db.execute("DELETE FROM accounts")
    held = runtime.settings.database_path.read_bytes()
    writable = []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError, match="编队形态"):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held


def test_rehashed_invalid_template_backup_never_publishes_recovery_output(rich_runtime, tmp_path):
    runtime, token = rich_runtime, ready(rich_runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save(client, token).status_code == 200
    before = database_rows(runtime)
    saved = backup_existing_save(runtime.settings)
    archive = BackupService(runtime).directory / saved["name"]
    with sqlite3.connect(archive) as db:
        state = json.loads(db.execute("SELECT template_state FROM squad_slots WHERE squad_id='0'").fetchone()[0])
        state["gamedata_hash"] = "0" * 64
        db.execute("UPDATE squad_slots SET template_state=? WHERE squad_id='0'", (json.dumps(state),))
    metadata = archive.with_suffix(".json")
    facts = json.loads(metadata.read_bytes())
    facts["sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
    metadata.write_text(json.dumps(facts), encoding="utf8")
    held = archive.read_bytes(), metadata.read_bytes()
    target = tmp_path / "failed-recovery" / "formation.sqlite3"
    with pytest.raises(ValueError, match="编队形态"):
        recover_backup(runtime.settings, saved["name"], target)
    assert not target.exists() and database_rows(runtime) == before
    assert (archive.read_bytes(), metadata.read_bytes()) == held
