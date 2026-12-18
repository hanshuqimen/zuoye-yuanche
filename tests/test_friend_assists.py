"""Support ownership, native wire data, atomic replacement and cold recovery.

All tables and accounts here are authored QA data, not official traffic.
"""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from types import SimpleNamespace

import pytest
from conftest import miniature
from fastapi.testclient import TestClient
from sqlalchemy import select

from terralocal.config import Settings
from terralocal.server.domain import accounts, friend_assists
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.friend_assists import rules
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import MAIL_SUPPLY_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

NOW = 1_800_000_000
CONSTANTS = {"friendAssistRarityLimit": [4, -1, -1], "maxSquadAssistDisplayNum": 9,
             "charAssistRefreshTime": [{"Hour": 4, "Minute": 0}, {"Hour": 16, "Minute": 0}]}


@pytest.fixture
def support_runtime(tmp_path, request):
    if getattr(request, "param", None) == "templates":
        from test_character_templates import template_tables

        tables = template_tables()
        tables["character_table"]["char_synthetic"]["profession"] = "WARRIOR"
        tables["char_patch_table"]["patchChars"]["char_synthetic_patch"]["profession"] = "MEDIC"
    else:
        tables = miniature()
        first = tables["character_table"]["char_synthetic"]
        first["profession"] = "WARRIOR"
        first["skills"].append({"skillId": "skill_locked", "unlockCond": {"phase": "PHASE_1", "level": 1}})
        tables["skill_table"]["skill_locked"] = {}
        tables["character_table"]["char_six"] = {**deepcopy(first), "profession": "CASTER", "rarity": "TIER_6"}
        tables["gamedata_const"]["initCharIdList"] = ["char_synthetic", "char_six"]
        tables["charword_table"]["voiceLangDict"]["char_six"] = deepcopy(
            tables["charword_table"]["voiceLangDict"]["char_synthetic"])
        tables["charword_table"]["charDefaultTypeDict"]["char_six"] = "JP"
    tables["gamedata_const"].update(deepcopy(CONSTANTS))
    source = tmp_path / "source"
    source.mkdir()
    for name, value in tables.items():
        (source / (name + ".json")).write_text(json.dumps(value), encoding="utf8", newline="\n")
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    runtime = Runtime(settings)
    actors = {}
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", NOW
        for name in ("Doctor", "Publisher"):
            account = accounts.create_account(session, runtime.data, name)
            session.flush()
            actors[name] = {"id": account.id, "uid": account.uid,
                "token": accounts.login(session, runtime.settings, name=name)["secret"],
                "operators": {op.char_id: op.id for op in session.scalars(
                    select(m.Operator).where(m.Operator.account_id == account.id))}}
    runtime.support_actors = actors
    yield runtime
    runtime.database.close()


def rows(runtime):
    with sqlite3.connect(runtime.database.path) as db:
        names = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {name: db.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall() for name in names}


def post(client, actor, route, payload, seq):
    return client.post(route, headers={"secret": actor["token"], "seqnum": seq}, json=payload)


def publish(client, actor, slots, seq="publish"):
    return post(client, actor, "/social/setAssistCharList", {"assistCharList": slots}, seq)


def slot(actor, char="char_synthetic", **extra):
    return {"charInstId": actor["operators"][char], "skillIndex": 0, "currentEquip": None, **extra}


def listing(client, actor, seq="list", **extra):
    return post(client, actor, "/quest/getAssistList", {
        "profession": "NONE", "askRefresh": False, "currSquadId": "0", **extra}, seq)


def test_publication_delta_empty_slots_no_training_and_clear(support_runtime):
    runtime = support_runtime
    actor = runtime.support_actors["Doctor"]
    before = runtime.sync(actor["token"])["user"]
    saved = rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        result = publish(client, actor, [slot(actor), None, slot(actor, "char_six")])
        assert result.status_code == 200, result.text
        after = runtime.sync(actor["token"])["user"]
        assert apply(before, result.json()["playerDataDelta"]) == after
        assert after["social"]["assistCharList"] == [slot(actor), None, slot(actor, "char_six")]
        assert publish(client, actor, [slot(actor), None, slot(actor, "char_six")]).json() == result.json()
        for name in ("operators", "operator_skills", "squad_slots", "currencies", "inventory_items"):
            assert rows(runtime)[name] == saved[name]
        cleared = publish(client, actor, [], seq="clear")
        assert cleared.status_code == 200
        assert apply(after, cleared.json()["playerDataDelta"]) == runtime.sync(actor["token"])["user"]
        assert runtime.sync(actor["token"])["user"]["social"]["assistCharList"] == [None] * 3


@pytest.mark.parametrize("case,status", [("six-first", 409), ("duplicate", 400), ("foreign", 404),
    ("locked-skill", 409), ("unowned-module", 503), ("fourth-slot", 400)])
def test_invalid_replacement_keeps_all_tables(support_runtime, case, status):
    runtime = support_runtime
    actor, other = (runtime.support_actors[name] for name in ("Doctor", "Publisher"))
    with TestClient(create_game_app(runtime)) as client:
        assert publish(client, actor, [slot(actor)]).status_code == 200
        variants = {"six-first": [slot(actor, "char_six")], "duplicate": [slot(actor), slot(actor)],
            "foreign": [slot(other)], "locked-skill": [slot(actor, skillIndex=1)],
            "unowned-module": [slot(actor, currentEquip="not-owned")], "fourth-slot": [None] * 4}
        before = rows(runtime)
        result = publish(client, actor, variants[case], seq="invalid")
        assert result.status_code == status, result.text
        assert rows(runtime) == before


@pytest.mark.parametrize("payload", [
    {"assistCharList": [{"charInstId": True}]}, {"assistCharList": [], "extra": 1},
    {"assistCharList": [{"charInstId": 1, "currentTmpl": "a", "tmpl": {"a": {"skillIndex": 0}}, "skillIndex": 0}]},
    {"assistCharList": [{"charInstId": 1, "S_skillIndex": 0}]},
])
def test_native_request_is_strict_and_does_not_write(support_runtime, payload):
    runtime = support_runtime
    before = rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        result = post(client, runtime.support_actors["Doctor"], "/social/setAssistCharList", payload, "strict")
        assert result.status_code == 422
    assert rows(runtime) == before


def test_candidates_come_from_other_owned_publications_and_real_profession(support_runtime):
    runtime = support_runtime
    actor, provider = (runtime.support_actors[name] for name in ("Doctor", "Publisher"))
    with TestClient(create_game_app(runtime)) as client:
        assert publish(client, provider, [slot(provider), None, slot(provider, "char_six")]).status_code == 200
        assert publish(client, actor, [slot(actor)]).status_code == 200
        result = listing(client, actor)
        assert result.status_code == 200, result.text
        cards = result.json()["assistList"]
        assert len(cards) == 2 and {row["uid"] for row in cards} == {provider["uid"]}
        assert {row["assistSlotIndex"] for row in cards} == {0, 2}
        shared = cards[0]["assistCharList"][0]
        assert shared["charId"] == "char_synthetic" and shared["skillIndex"] == 0
        assert shared["skills"][0] == {"skillId": "skill", "specializeLevel": 0}
        assert not {"charInstId", "m_skillIndex", "overrideSkillIndex", "overrideEquipId"} & shared.keys()
        assert not cards[0]["isFriend"] and not cards[0]["canRequestFriend"]
        assert cards[0]["assistCharList"][1] is None
        caster = listing(client, actor, seq="caster", profession="CASTER")
        assert caster.status_code == 200 and [row["assistSlotIndex"] for row in caster.json()["assistList"]] == [2]
        empty = listing(client, actor, seq="medic", profession="MEDIC")
        assert empty.status_code == 200 and empty.json()["assistList"] == []
        assert runtime.sync(actor["token"])["user"]["social"]["assistCharList"] == [slot(actor), None, None]


def test_manual_refresh_concurrent_retry_cooldown_and_cold(support_runtime):
    runtime = support_runtime
    actor, provider = (runtime.support_actors[name] for name in ("Doctor", "Publisher"))
    with TestClient(create_game_app(runtime)) as client:
        assert publish(client, provider, [slot(provider)]).status_code == 200
        with ThreadPoolExecutor(max_workers=3) as pool:
            replies = list(pool.map(lambda _: listing(client, actor, seq="refresh", askRefresh=True), range(3)))
        assert all(reply.status_code == 200 for reply in replies)
        assert replies[0].json() == replies[1].json() == replies[2].json()
        original = replies[0].json()
        assert original["allowAskTs"] == NOW + friend_assists.MANUAL_REFRESH_SECONDS
        before = rows(runtime)
        assert listing(client, actor, seq="too-soon", askRefresh=True).status_code == 409
        assert rows(runtime) == before
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        with TestClient(create_game_app(cold)) as client:
            assert listing(client, actor, seq="refresh", askRefresh=True).json() == original
            with cold.database.transaction() as session:
                session.get(m.ServerClockState, 1).fixed_at = original["allowAskTs"]
            assert listing(client, actor, seq="next-refresh", askRefresh=True).status_code == 200
            with cold.database.transaction(write=False) as session:
                assert session.get(m.AssistRefreshState, actor["id"]).generation == 2
    finally:
        cold.database.close()


def test_friend_star_and_note_do_not_read_arbitrary_profile_fields(support_runtime):
    runtime = support_runtime
    actor, provider = (runtime.support_actors[name] for name in ("Doctor", "Publisher"))
    with runtime.database.transaction() as session:
        session.add(m.Friend(account_id=actor["id"], friend_uid=provider["uid"], synthetic=False,
            profile={"aliasName": "QA publisher", "isStarFriend": True, "privateValue": "not-public"}))
    with TestClient(create_game_app(runtime)) as client:
        assert publish(client, provider, [slot(provider)]).status_code == 200
        result = listing(client, actor)
        assert result.status_code == 200
        card, = result.json()["starFriendAssistList"]
        assert card["aliasName"] == "QA publisher" and card["isStarFriend"] and card["isFriend"]
        assert "privateValue" not in json.dumps(result.json()) and "not-public" not in json.dumps(result.json())


def test_natural_refresh_uses_imported_cn_boundary_and_clock_reversal_is_not_free(support_runtime):
    runtime = support_runtime
    actor = runtime.support_actors["Doctor"]
    with TestClient(create_game_app(runtime)) as client:
        assert listing(client, actor, askRefresh=True).status_code == 200
        with runtime.database.transaction() as session:
            session.get(m.ServerClockState, 1).fixed_at = NOW - 1
        before = rows(runtime)
        assert listing(client, actor, seq="reverse", askRefresh=True).status_code == 409
        assert rows(runtime) == before
        boundary = rules(runtime.data).period(NOW) + 12 * 3600
        with runtime.database.transaction() as session:
            session.get(m.ServerClockState, 1).fixed_at = boundary
        result = listing(client, actor, seq="natural")
        assert result.status_code == 200 and result.json()["allowAskTs"] == 0
        with runtime.database.transaction(write=False) as session:
            state = session.get(m.AssistRefreshState, actor["id"])
            assert state.period_start == boundary and state.generation == 2


@pytest.mark.parametrize("extra,status", [({"profession": "TOKEN"}, 400), ({"askRefresh": 2}, 422),
    ({"currSquadId": "other-account"}, 404), ({"unknown": 1}, 422)])
def test_bad_list_request_rolls_back_every_table(support_runtime, extra, status):
    runtime = support_runtime
    before = rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        result = listing(client, runtime.support_actors["Doctor"], **extra)
        assert result.status_code == status, result.text
    assert rows(runtime) == before


def test_unconfigured_data_does_not_invent_support_slots(runtime, client, token):
    assert "social" not in runtime.sync(token)["user"]
    before = rows(runtime)
    response = client.post("/social/setAssistCharList", json={"assistCharList": []},
                           headers={"secret": token, "seqnum": "unsupported"})
    assert response.status_code == 503 and rows(runtime) == before


@pytest.mark.parametrize("wire", [0, 1, False, True])
def test_native_integer_and_boolean_refresh_encodings(support_runtime, wire):
    with TestClient(create_game_app(support_runtime)) as client:
        result = listing(client, support_runtime.support_actors["Doctor"], askRefresh=wire)
        assert result.status_code == 200, result.text
        expected = NOW + 60 if wire else 0
        assert result.json()["allowAskTs"] == expected


def test_list_limit_and_refresh_rotation_cover_more_than_one_page(support_runtime):
    runtime = support_runtime
    with runtime.database.transaction() as session:
        for index in range(11):
            actor = accounts.create_account(session, runtime.data, "QA provider " + str(index))
            op = session.scalar(select(m.Operator).where(m.Operator.account_id == actor.id,
                                                        m.Operator.char_id == "char_synthetic"))
            friend_assists.publish(Context(session, runtime.data, actor.id), [
                {"charInstId": op.id, "skillIndex": 0, "currentEquip": None}])
    actor = runtime.support_actors["Doctor"]
    with TestClient(create_game_app(runtime)) as client:
        first = listing(client, actor)
        second = listing(client, actor, seq="rotated", askRefresh=True)
        assert first.status_code == second.status_code == 200
        before = [row["uid"] for row in first.json()["assistList"]]
        after = [row["uid"] for row in second.json()["assistList"]]
        assert len(before) == len(after) == 9 and len(set(before)) == len(set(after)) == 9
        assert before[1:] == after[:-1] and after[-1] not in before


def test_publication_event_failure_rolls_back_slots_and_receipt(support_runtime, monkeypatch):
    runtime = support_runtime
    actor = runtime.support_actors["Doctor"]
    original = Context.emit

    def fail(ctx, event_type, **values):
        if event_type == "SupportUnitsPublished":
            raise DomainError("QA_EVENT_FAILURE", "Authored post-flush failure", 503)
        return original(ctx, event_type, **values)

    before = rows(runtime)
    monkeypatch.setattr(Context, "emit", fail)
    with TestClient(create_game_app(runtime)) as client:
        assert publish(client, actor, [slot(actor)]).status_code == 503
    assert rows(runtime) == before


@pytest.mark.parametrize("support_runtime", ["templates"], indirect=True)
def test_shared_equipment_uses_owned_level_without_changing_default(support_runtime):
    runtime = support_runtime
    actor, provider = (runtime.support_actors[name] for name in ("Doctor", "Publisher"))
    ident = provider["operators"]["char_synthetic"]
    with runtime.database.transaction() as session:
        # Explicit authored ownership fixture; publication itself grants nothing.
        session.add(m.OperatorModule(operator_id=ident, module_id="module_owned", level=2, unlocked=True))
    with TestClient(create_game_app(runtime)) as client:
        response = publish(client, provider, [slot(provider, currentEquip="module_owned")])
        assert response.status_code == 200, response.text
        result = listing(client, actor)
        assert result.status_code == 200
        unit = result.json()["assistList"][0]["assistCharList"][0]
        assert unit["currentEquip"] == "module_owned" and unit["equip"]["module_owned"] == {"locked": False, "level": 2}
        with runtime.database.transaction(write=False) as session:
            assert session.get(m.Operator, ident).current_module is None
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(provider["token"])["user"]["social"]["assistCharList"][0]["currentEquip"] == "module_owned"
    finally:
        cold.database.close()


def test_refresh_generation_limit_is_explicit_and_atomic(support_runtime):
    runtime = support_runtime
    actor = runtime.support_actors["Doctor"]
    with TestClient(create_game_app(runtime)) as client:
        assert listing(client, actor).status_code == 200
        with runtime.database.transaction() as session:
            session.get(m.AssistRefreshState, actor["id"]).generation = 2**63 - 1
        before = rows(runtime)
        result = listing(client, actor, seq="limit", askRefresh=True)
        assert result.status_code == 409 and result.json()["error"]["code"] == "ASSIST_REFRESH_LIMIT"
        assert rows(runtime) == before


@pytest.mark.parametrize("tamper", ["foreign-owner", "bad-period", "missing-column"])
def test_corrupt_support_state_refuses_startup_before_touching_save(support_runtime, tamper):
    runtime = support_runtime
    actor, provider = (runtime.support_actors[name] for name in ("Doctor", "Publisher"))
    with TestClient(create_game_app(runtime)) as client:
        assert publish(client, actor, [slot(actor)]).status_code == 200
        assert listing(client, actor).status_code == 200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        if tamper == "foreign-owner":
            db.execute("UPDATE support_units SET operator_id=?", (provider["operators"]["char_synthetic"],))
        elif tamper == "bad-period":
            db.execute("UPDATE assist_refresh_states SET period_start=1")
        else:
            db.execute("ALTER TABLE support_units DROP COLUMN module_id")
    before = runtime.settings.database_path.read_bytes()
    with pytest.raises(ValueError, match="助战"):
        Runtime(runtime.settings)
    assert runtime.settings.database_path.read_bytes() == before


def test_previous_schema_migrates_without_rewriting_legacy_support(support_runtime):
    runtime = support_runtime
    actor = runtime.support_actors["Doctor"]
    with TestClient(create_game_app(runtime)) as client:
        assert publish(client, actor, [slot(actor)]).status_code == 200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("DROP TABLE assist_refresh_states")
        db.execute("ALTER TABLE support_units DROP COLUMN module_id")
        db.execute("ALTER TABLE support_units DROP COLUMN template_state")
        db.execute("UPDATE alembic_version SET version_num=?", (MAIL_SUPPLY_REVISION,))
        original = db.execute("SELECT * FROM support_units").fetchall()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(actor["token"])["user"]["social"]["assistCharList"] == [slot(actor), None, None]
        with sqlite3.connect(cold.settings.database_path) as db:
            assert db.execute("SELECT account_id,slot,operator_id,skill_index FROM support_units").fetchall() == original
            assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (REVISION,)
    finally:
        cold.database.close()


@pytest.mark.parametrize("support_runtime", ["templates"], indirect=True)
def test_template_support_preserves_player_selector_and_projects_independent_forms(support_runtime):
    from test_character_templates import BASE, PATCH

    runtime = support_runtime
    actor, provider = (runtime.support_actors[name] for name in ("Doctor", "Publisher"))
    with runtime.database.transaction() as session:
        for stage in ("test_1", "test_2"):
            session.add(m.StageProgress(account_id=provider["id"], stage_id=stage, stars=3,
                                       clear_count=1, unlocked=True))
    runtime.sync(provider["token"])
    body = {"charInstId": provider["operators"][BASE], "currentTmpl": PATCH,
            "tmpl": {BASE: {"skillIndex": 0, "currentEquip": None}, PATCH: {"skillIndex": 0, "currentEquip": None}}}
    with TestClient(create_game_app(runtime)) as client:
        result = publish(client, provider, [body])
        assert result.status_code == 200, result.text
        response = listing(client, actor, profession="MEDIC")
        assert response.status_code == 200
        card, = response.json()["assistList"]
        unit = card["assistCharList"][0]
        assert unit["currentTmpl"] == PATCH and unit["tmpl"][PATCH]["skills"][0]["skillId"] == "patch_skill"
        assert unit["tmpl"][BASE]["skills"][0]["skillId"] == "skill"
        with runtime.database.transaction(write=False) as session:
            assert session.get(m.Operator, provider["operators"][BASE]).current_template is None
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(provider["token"])["user"]["social"]["assistCharList"][0] == {
            "skillIndex": 0, "currentEquip": None, **body}
    finally:
        cold.database.close()


@pytest.mark.parametrize("changed", [{"friendAssistRarityLimit": [True]}, {"maxSquadAssistDisplayNum": 0},
    {"charAssistRefreshTime": [{"Hour": 24, "Minute": 0}]}, {"friendAssistRarityLimit": None}])
def test_rules_refuse_invalid_partial_values(changed):
    with pytest.raises(ValueError):
        rules(SimpleNamespace(constants={**CONSTANTS, **changed}))
