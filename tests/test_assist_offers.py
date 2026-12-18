"""Server-issued support authority, without enabling battle borrowing yet."""

import copy
import json
import shutil
import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_friend_assists import NOW, listing, publish, rows, slot
from test_friend_assists import support_runtime as support_runtime  # noqa: F401

from terralocal.server.domain import accounts, assist_offers
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.sessions import authenticate_session
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import FRIEND_ASSIST_REVISION, REVISION
from terralocal.server.services.runtime import Runtime


def actors(runtime):
    return runtime.support_actors["Doctor"], runtime.support_actors["Publisher"]


def issued(runtime):
    with runtime.database.transaction(write=False) as session:
        return [{column.name: copy.deepcopy(getattr(row, column.name)) for column in m.AssistOffer.__table__.columns}
                for row in session.scalars(select(m.AssistOffer).order_by(m.AssistOffer.id))]


def allowed(runtime, actor, uid, index=0):
    with runtime.database.transaction(write=False) as session:
        account, local = authenticate_session(session, actor["token"])
        return assist_offers.available(Context(session, runtime.data, account.id, local_session=local), uid, index)


def clock(runtime, at):
    with runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at = at


def mint(runtime, *, units=None):
    actor, provider = actors(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert publish(client, provider, units if units is not None else [slot(provider)]).status_code == 200
        response = listing(client, actor)
        assert response.status_code == 200, response.text
    return response.json()


def test_only_selected_returned_slots_are_authorized(support_runtime):
    runtime = support_runtime
    actor, provider = actors(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert publish(client, provider, [slot(provider), None, slot(provider, "char_six")]).status_code == 200
        response = listing(client, actor, profession="WARRIOR")
        assert response.status_code == 200, response.text
        assert response.json()["assistList"][0]["assistCharList"][2]["charId"] == "char_six"
    records = issued(runtime)
    assert len(records) == 1 and records[0]["provider_slot"] == 0
    assert len(allowed(runtime, actor, provider["uid"])) == 1
    assert allowed(runtime, actor, provider["uid"], 2) == []
    assert allowed(runtime, provider, provider["uid"]) == []
    assert allowed(runtime, actor, actor["uid"]) == []
    assert "offer_hash" not in json.dumps(response.json()) and "session_binding" not in json.dumps(response.json())


def test_listing_stores_owned_frozen_data_without_granting_an_operator(support_runtime):
    runtime = support_runtime
    actor, provider = actors(runtime)
    before = rows(runtime)
    mint(runtime)
    record, = issued(runtime)
    assert record["provider_id"] == provider["id"] and record["operator_id"] == provider["operators"]["char_synthetic"]
    assert record["account_id"] == actor["id"] and record["shared_data"]["level"] == 1
    assert record["shared_data"]["currentTmpl"] is None and record["shared_data"]["tmpl"] is None
    for name in ("operators", "operator_skills", "operator_modules", "currencies", "inventory_items", "squad_slots"):
        assert rows(runtime)[name] == before[name]
    permission, = allowed(runtime, actor, provider["uid"])
    permission.shared_data["level"] = 99
    assert allowed(runtime, actor, provider["uid"])[0].shared_data["level"] == 1


def test_cached_retry_does_not_renew_authority_but_a_new_list_does(support_runtime):
    runtime = support_runtime
    actor, provider = actors(runtime)
    original = mint(runtime)
    previous = issued(runtime)
    clock(runtime, NOW + 60)
    with TestClient(create_game_app(runtime)) as client:
        assert listing(client, actor).json() == original
        assert issued(runtime) == previous
        renewed = listing(client, actor, seq="fresh-list")
        assert renewed.status_code == 200
    current, = issued(runtime)
    assert current["id"] == previous[0]["id"] and current["offer_hash"] == previous[0]["offer_hash"]
    assert current["offered_at"] == NOW + 60 and current["expires_at"] == NOW + 60 + assist_offers.LIFETIME


def test_new_login_must_obtain_its_own_candidates(support_runtime):
    runtime = support_runtime
    actor, provider = actors(runtime)
    mint(runtime)
    original = issued(runtime)
    with runtime.database.transaction() as session:
        new_actor = {**actor, "token": accounts.login(session, runtime.settings, name="Doctor")["secret"]}
    assert allowed(runtime, new_actor, provider["uid"]) == []
    assert issued(runtime) == original
    with TestClient(create_game_app(runtime)) as client:
        assert listing(client, new_actor).status_code == 200
    assert len(issued(runtime)) == 2 and len(allowed(runtime, new_actor, provider["uid"])) == 1
    assert len({row["session_binding"] for row in issued(runtime)}) == 2


def test_publisher_growth_keeps_both_issued_versions_immutable(support_runtime):
    runtime = support_runtime
    actor, provider = actors(runtime)
    mint(runtime)
    first = issued(runtime)[0]
    with runtime.database.transaction() as session:
        session.get(m.Operator, provider["operators"]["char_synthetic"]).level = 2
    with TestClient(create_game_app(runtime)) as client:
        assert listing(client, actor, seq="updated-growth").status_code == 200
    current = issued(runtime)
    assert len(current) == 2 and current[0] == first
    assert {value.shared_data["level"] for value in allowed(runtime, actor, provider["uid"])} == {1, 2}


def test_revocation_removes_authority_and_old_receipt_does_not_reissue_it(support_runtime):
    runtime = support_runtime
    actor, provider = actors(runtime)
    original = mint(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert publish(client, provider, [], seq="revoke").status_code == 200
        assert issued(runtime) == [] and allowed(runtime, actor, provider["uid"]) == []
        assert publish(client, provider, [slot(provider)], seq="republish").status_code == 200
        assert listing(client, actor).json() == original
        assert issued(runtime) == []
        assert listing(client, actor, seq="new-offer").status_code == 200
    assert len(allowed(runtime, actor, provider["uid"])) == 1


def test_expiry_boundary_and_clock_reversal_do_not_extend_a_grant(support_runtime):
    runtime = support_runtime
    actor, provider = actors(runtime)
    mint(runtime)
    original = issued(runtime)
    clock(runtime, NOW - 1)
    assert allowed(runtime, actor, provider["uid"]) == []
    before = rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert listing(client, actor, seq="reverse-read").status_code == 409
    assert rows(runtime) == before
    clock(runtime, NOW + assist_offers.LIFETIME - 1)
    assert len(allowed(runtime, actor, provider["uid"])) == 1
    clock(runtime, NOW + assist_offers.LIFETIME)
    assert allowed(runtime, actor, provider["uid"]) == [] and issued(runtime) == original
    with TestClient(create_game_app(runtime)) as client:
        assert listing(client, actor, seq="after-expiry").status_code == 200
    assert len(issued(runtime)) == 1 and issued(runtime)[0]["offered_at"] == NOW + assist_offers.LIFETIME


def test_duplicate_regular_and_star_cards_share_one_grant(support_runtime):
    runtime = support_runtime
    actor, provider = actors(runtime)
    with runtime.database.transaction() as session:
        session.add(m.Friend(account_id=actor["id"], friend_uid=provider["uid"], synthetic=False,
            profile={"isStarFriend": True, "aliasName": "QA friend"}))
    reply = mint(runtime)
    assert len(reply["assistList"]) == len(reply["starFriendAssistList"]) == 1
    assert len(issued(runtime)) == 1 and issued(runtime)[0]["is_friend"] is True


def test_budget_failure_rolls_back_refresh_offers_and_receipt(support_runtime, monkeypatch):
    runtime = support_runtime
    actor, provider = actors(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert publish(client, provider, [slot(provider), slot(provider, "char_six")]).status_code == 200
        before = rows(runtime)
        monkeypatch.setattr(assist_offers, "MAX_OFFERS", 1)
        reply = listing(client, actor)
        assert reply.status_code == 409 and reply.json()["error"]["code"] == "ASSIST_OFFER_LIMIT"
    assert rows(runtime) == before


def test_deep_avatar_fields_are_rejected_without_exposure_or_partial_mint(support_runtime):
    runtime = support_runtime
    actor, provider = actors(runtime)
    with runtime.database.transaction() as session:
        session.get(m.PlayerProfile, provider["id"]).avatar = {"type": "DEFAULT", "id": "0", "private": "QA-hidden-value"}
    with TestClient(create_game_app(runtime)) as client:
        assert publish(client, provider, [slot(provider)]).status_code == 200
        before = rows(runtime)
        response = listing(client, actor)
        assert response.status_code == 503 and "QA-hidden-value" not in response.text
    assert rows(runtime) == before


def test_plausible_but_unowned_card_stats_cannot_be_minted(support_runtime):
    runtime = support_runtime
    actor, provider = actors(runtime)
    card = copy.deepcopy(mint(runtime)["assistList"][0])
    card["assistCharList"][0]["level"] = 2
    before = rows(runtime)
    with pytest.raises(DomainError) as failure:
        runtime.mutate(actor["token"], None, "forged-internal-handoff", "qa-source-check", {},
            lambda ctx: assist_offers.record(ctx, [card]))
    assert failure.value.code == "ASSIST_OFFER_SOURCE_INVALID" and rows(runtime) == before


def test_failed_unpublish_rolls_back_cross_account_revocation(support_runtime, monkeypatch):
    runtime = support_runtime
    actor, provider = actors(runtime)
    mint(runtime)
    original = Context.emit

    def fail(ctx, event, **payload):
        if event == "SupportUnitsPublished":
            raise DomainError("QA_REVOKE_FAILURE", "Authored failure after permission deletion", 503)
        return original(ctx, event, **payload)

    monkeypatch.setattr(Context, "emit", fail)
    before = rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert publish(client, provider, [], seq="failed-revocation").status_code == 503
    assert rows(runtime) == before and len(allowed(runtime, actor, provider["uid"])) == 1


def test_source_account_deletion_cascades_ephemeral_authority(support_runtime):
    runtime = support_runtime
    actor, provider = actors(runtime)
    mint(runtime)
    with runtime.database.transaction() as session:
        session.delete(session.get(m.Account, provider["id"]))
    assert issued(runtime) == [] and allowed(runtime, actor, provider["uid"]) == []


@pytest.mark.parametrize("damage", ["provider", "session", "binding", "growth", "expiry", "friend-flag", "large", "missing-table"])
def test_corrupt_permission_refuses_writable_start(support_runtime, damage):
    runtime = support_runtime
    actor, provider = actors(runtime)
    mint(runtime)
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        if damage == "provider":
            db.execute("UPDATE assist_offers SET provider_uid=?", (actor["uid"],))
        elif damage == "session":
            ident, = db.execute("SELECT id FROM local_sessions WHERE account_id=? LIMIT 1", (provider["id"],)).fetchone()
            db.execute("UPDATE assist_offers SET session_id=?", (ident,))
        elif damage == "binding":
            db.execute("UPDATE assist_offers SET session_binding=?", ("0" * 64,))
        elif damage == "growth":
            value = json.loads(db.execute("SELECT shared_data FROM assist_offers").fetchone()[0])
            value["level"] = 2
            db.execute("UPDATE assist_offers SET shared_data=?", (json.dumps(value),))
        elif damage == "expiry":
            db.execute("UPDATE assist_offers SET expires_at=expires_at+1")
        elif damage == "friend-flag":
            db.execute("UPDATE assist_offers SET is_friend=2")
        elif damage == "large":
            db.execute("UPDATE assist_offers SET shared_data=?", (" " * (assist_offers.MAX_PAYLOAD_BYTES + 1),))
        else:
            db.execute("DROP TABLE assist_offers")
    before = runtime.settings.database_path.read_bytes()
    with pytest.raises(ValueError, match="助战候选"):
        Runtime(runtime.settings)
    assert runtime.settings.database_path.read_bytes() == before


@pytest.mark.parametrize("rollback", [False, True])
def test_0058_upgrade_is_additive_and_ddl_failure_is_atomic(support_runtime, monkeypatch, rollback):
    runtime = support_runtime
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("DROP TABLE assist_offers")
        db.execute("UPDATE alembic_version SET version_num=?", (FRIEND_ASSIST_REVISION,))
    original = rows(runtime)
    if rollback:
        create = m.AssistOffer.__table__.create

        def fail(*args, **kwargs):
            create(*args, **kwargs)
            raise RuntimeError("Authored failure after offer table creation")

        monkeypatch.setattr(m.AssistOffer.__table__, "create", fail)
        with pytest.raises(RuntimeError, match="offer table creation"):
            Runtime(runtime.settings)
        assert rows(runtime) == original
        monkeypatch.setattr(m.AssistOffer.__table__, "create", create)
    cold = Runtime(runtime.settings)
    try:
        current = rows(cold)
        assert set(current) - set(original) == {"assist_offers"} and current["assist_offers"] == []
        for name, value in original.items():
            assert current[name] == ([(REVISION,)] if name == "alembic_version" else value)
    finally:
        cold.database.close()


def test_cold_and_new_directory_sql_copy_preserve_all_authority(support_runtime, tmp_path):
    runtime = support_runtime
    actor, provider = actors(runtime)
    original_response = mint(runtime)
    previous = rows(runtime)
    runtime.database.close()
    target = tmp_path / "restored-data"
    target.mkdir()
    for path in runtime.settings.data_dir.iterdir():
        if path.name.startswith(("terralocal.sqlite3", ".save-owner.")):
            continue
        shutil.copytree(path, target / path.name) if path.is_dir() else shutil.copy2(path, target / path.name)
    with sqlite3.connect(runtime.settings.database_path) as source, sqlite3.connect(target / "terralocal.sqlite3") as dest:
        source.backup(dest)
    settings = runtime.settings.model_copy(update={"data_dir": target})
    cold = Runtime(settings)
    try:
        assert rows(cold) == previous
        assert len(allowed(cold, actor, provider["uid"])) == 1
        with TestClient(create_game_app(cold)) as client:
            assert listing(client, actor).json() == original_response
        assert rows(cold) == previous
    finally:
        cold.database.close()


@pytest.mark.parametrize("support_runtime", ["templates"], indirect=True)
def test_form_and_owned_equipment_are_frozen_in_permission(support_runtime):
    runtime = support_runtime
    actor, provider = actors(runtime)
    with runtime.database.transaction() as session:
        ident = provider["operators"]["char_synthetic"]
        op = session.get(m.Operator, ident)
        phases = runtime.data.character(op.char_id)["phases"]
        op.evolve_phase, op.level = len(phases) - 1, phases[-1]["maxLevel"]
        session.add(m.OperatorModule(operator_id=ident, module_id="module_owned", unlocked=True, level=2))
    mint(runtime, units=[slot(provider, currentEquip="module_owned")])
    permission, = allowed(runtime, actor, provider["uid"])
    assert permission.shared_data["currentEquip"] == "module_owned"
    assert permission.shared_data["equip"]["module_owned"] == {"level": 2, "locked": False}
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert allowed(cold, actor, provider["uid"])[0] == permission
    finally:
        cold.database.close()


@pytest.mark.parametrize("at", [42, NOW + 365 * 86400])
def test_game_clock_offset_is_independent_of_real_login_expiry(support_runtime, at):
    runtime = support_runtime
    actor, provider = actors(runtime)
    clock(runtime, at)
    mint(runtime)
    permission, = allowed(runtime, actor, provider["uid"])
    assert permission.offered_at == at and permission.expires_at == at + assist_offers.LIFETIME
