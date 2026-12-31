from types import SimpleNamespace

import pytest
from autochess_initial_fixture import InitialRuntime, initial, tables
from autochess_native_fixture import headers
from autochess_pool_fixture import deployment
from autochess_training_fixture import context, rows
from pydantic import ValidationError
from sqlalchemy import event

from terralocal.server.domain import autochess_pool as pool
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.protocol.autochess_state import BuiltinPoolSlot, SeasonInitialState


@pytest.fixture
def ready(tmp_path):
    runtime = InitialRuntime(tmp_path / "initial.sqlite3")
    yield runtime
    runtime.database.close()


def view(runtime, account=1):
    with runtime.database.transaction(write=False) as session:
        return pool.snapshot(context(session, runtime.data, account))


def test_initial_own_backup_and_preset_do_not_grant_permanent_ownership_or_write_SQL(ready):
    before = rows(ready.database.path)
    state = view(ready)
    assert set(state) == {"season_1", "season_2"}
    first = state["season_1"]
    assert set(first) == {"piece_alpha", "piece_beta", "piece_missing", "piece_preset"}
    assert first["piece_alpha"]["type"] == first["piece_beta"]["type"] == 0
    assert first["piece_alpha"]["currentEquip"] == "module_alpha"
    assert first["piece_alpha"]["skillIndex"] == 1
    assert first["piece_missing"]["type"] == 1
    assert first["piece_missing"]["charId"] == "char_backup"
    assert first["piece_missing"]["currentEquip"] == "module_backup"
    assert first["piece_missing"]["skin"] == "char_backup#1"
    assert first["piece_preset"]["type"] == 4
    assert first["piece_preset"]["potentialRank"] == 2
    assert first["piece_preset"]["skillIndex"] == 0
    assert first["piece_preset"]["cultivateEffect"] == "effect_base"
    assert rows(ready.database.path) == before


def test_current_roster_and_growth_choose_own_without_changing_fixed_preset(ready):
    before = view(ready)["season_1"]
    with ready.database.transaction() as session:
        session.add(m.Operator(id=3, account_id=1, char_id="char_missing", skin="char_missing#1",
            level=60, evolve_phase=2, potential=5, gained_at=110))
        op = session.get(m.Operator, 1)
        op.level, op.evolve_phase, op.potential = 60, 2, 5
    after = view(ready)["season_1"]
    assert after["piece_missing"]["type"] == 0
    assert after["piece_missing"]["charId"] == "char_missing"
    assert after["piece_missing"]["cultivateEffect"] == "effect_elite60"
    assert after["piece_alpha"]["potentialRank"] == 5
    assert after["piece_preset"] == before["piece_preset"]
    assert rows(ready.database.path)["autochess_pool_changes"] == []


def test_other_accounts_get_fixed_fallbacks_and_never_borrow_ownership(ready):
    other = view(ready, 2)
    for season in other.values():
        assert all(season["piece_" + name]["type"] == 1 for name in ("alpha", "beta", "missing"))
        assert season["piece_preset"]["type"] == 4
    before = rows(ready.database.path)
    with pytest.raises(DomainError) as failure:
        with ready.database.transaction() as session:
            pool.set_deploy(context(session, ready.data, 2), "season_1", deployment("alpha"))
    assert failure.value.code == "AUTOCHESS_POOL_NOT_OWNED"
    assert rows(ready.database.path) == before


def test_explicit_config_overrides_only_one_owned_slot_and_survives_restart(ready):
    before = view(ready)
    with ready.database.transaction() as session:
        pool.set_deploy(context(session, ready.data), "season_1", deployment("alpha", skill=0))
    expected = view(ready)
    first = expected["season_1"].copy()
    changed = first.pop("piece_alpha")
    assert changed["skillIndex"] == 0 and changed["currentEquip"] is None
    assert first == {key: value for key, value in before["season_1"].items() if key != "piece_alpha"}
    assert expected["season_2"] == before["season_2"]
    pool.preflight(ready.data, ready.database.path)
    ready.database.close()
    ready.database.initialize()
    assert view(ready) == expected


def test_initial_views_are_detached_and_do_not_query_permanent_skill_progress(ready):
    statements = []
    def observe(_db, _cursor, statement, _params, _ctx, _many):
        statements.append(statement)

    event.listen(ready.database.engine, "before_cursor_execute", observe)
    try:
        first = view(ready)
    finally:
        event.remove(ready.database.engine, "before_cursor_execute", observe)
    assert not any("operator_skills" in statement.lower() for statement in statements)
    first["season_1"]["piece_preset"]["potentialRank"] = 5
    assert view(ready)["season_1"]["piece_preset"]["potentialRank"] == 2


@pytest.mark.parametrize("corruption", ["skin_owner", "skin_paid", "no_base_skin", "module_owner", "backup_skill", "preset_role", "template"])
def test_incomplete_or_ambiguous_source_is_rejected_before_projection(corruption):
    values = tables()
    row = values["activity_table"]["activity"]["AUTOCHESS_SEASON"]["season_1"]["charShopChessDatas"]["piece_alpha"]
    if corruption == "skin_owner":
        values["skin_table"]["charSkins"]["char_backup#1"]["charId"] = "char_beta"
    elif corruption == "skin_paid":
        values["skin_table"]["charSkins"]["char_backup#1"]["isBuySkin"] = True
    elif corruption == "no_base_skin":
        values["skin_table"]["buildinEvolveMap"]["char_backup"] = {}
    elif corruption == "module_owner":
        values["uniequip_table"]["equipDict"]["module_backup"]["charId"] = "char_alpha"
    elif corruption == "backup_skill":
        row["backupCharSkillIndex"] = 1
    elif corruption == "preset_role":
        values["activity_table"]["activity"]["AUTOCHESS_SEASON"]["season_1"]["charShopChessDatas"]["piece_preset"]["backupCharId"] = "char_beta"
    else:
        row["tmplId"] = "char_beta"
    with pytest.raises((ValueError, KeyError)):
        initial(values)


def test_hidden_and_DIY_rows_are_not_filled_as_owned_or_as_generic_backups():
    values = tables()
    for season in values["activity_table"]["activity"]["AUTOCHESS_SEASON"].values():
        season["charShopChessDatas"]["piece_beta"]["isHidden"] = True
    data = initial(values)
    for slots in data.autochess_initial_pool_catalog.seasons.values():
        assert "piece_beta" not in slots and "piece_diy" not in slots


def test_initial_source_is_immutable_and_keeps_existing_pool_history_identity():
    values = tables()
    data = initial(values)
    pool_hash = data.autochess_pool_catalog.hash
    catalog = data.autochess_initial_pool_catalog
    values["skin_table"]["charSkins"]["char_backup#1"]["skinId"] = "unrelated"
    with pytest.raises(TypeError):
        catalog.seasons["season_1"]["piece_alpha"].builtin["type"] = 0
    assert catalog.seasons["season_1"]["piece_alpha"].builtin["type"] == 1
    assert data.autochess_pool_catalog.hash == pool_hash


def test_mismatched_initial_source_cannot_silently_replace_a_pool(ready):
    ready.data.autochess_initial_pool_catalog = SimpleNamespace(data_hash="other", pool_hash="other", seasons={})
    before = rows(ready.database.path)
    with pytest.raises(DomainError, match="棋子池保存"):
        view(ready)
    assert rows(ready.database.path) == before


@pytest.mark.parametrize("kind", [True, False, 0, 2, 3, 5])
def test_builtin_wire_shape_does_not_accept_own_assist_or_DIY(kind, ready):
    slot = view(ready)["season_1"]["piece_preset"]
    with pytest.raises(ValidationError):
        BuiltinPoolSlot.model_validate({**slot, "type": kind})


def test_native_sync_shape_contains_typed_initial_pool_without_online_match_success(ready):
    before = rows(ready.database.path)
    response = ready.client().post("/activity/autochessSeason/syncInfo", json={"actId": "season_1"},
        headers=headers(ready, "initial-sync"))
    assert response.status_code == 200
    body = response.json()
    state = body["playerDataDelta"]["modified"]["activity"]["AUTOCHESS_SEASON"]["season_1"]
    assert SeasonInitialState.model_validate(state).model_dump() == state
    assert len(state["chessSquad"]) == 4
    assert body["battleInfo"] is None and body["changed"] == []
    assert rows(ready.database.path) == before
