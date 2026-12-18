"""Borrowing admission facts, without claiming a mode's battle is enabled."""

import copy
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_friend_assists import NOW, listing, publish, rows, slot
from test_friend_assists import support_runtime as support_runtime  # noqa: F401

from terralocal.server.domain import accounts, assist_offers, battle_assists
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.sessions import authenticate_session
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime


def setup(runtime, units=None):
    actor, provider = (runtime.support_actors[name] for name in ("Doctor", "Publisher"))
    with TestClient(create_game_app(runtime)) as client:
        response = publish(client, provider, units if units is not None else [slot(provider)])
        assert response.status_code == 200, response.text
        response = listing(client, actor)
        assert response.status_code == 200, response.text
    card, = response.json()["assistList"]
    body = {**{key: card[key] for key in assist_offers.PROFILE_FIELDS},
        "assistSlotIndex": card["assistSlotIndex"],
        "assistChar": copy.deepcopy(card["assistCharList"][card["assistSlotIndex"]])}
    return actor, provider, body


def prepare(runtime, actor, payload, *, count=12, owned=None):
    with runtime.database.transaction(write=False) as session:
        account, local = authenticate_session(session, actor["token"])
        return battle_assists.prepare(Context(session, runtime.data, account.id, local_session=local), payload,
            slot_count=count, owned=owned or [])


def validate(runtime, payload, original=None, owned=None):
    original = original or payload
    return battle_assists.validate(runtime.data, payload, account_id=original["account_id"],
        session_binding=original["session_binding"], started_at=original["started_at"],
        slot_count=original["slot_count"], owned=owned or [])


@pytest.fixture
def grown_runtime(request, monkeypatch):
    import test_friend_assists

    original = test_friend_assists.miniature

    def authored_tables():
        data = original()
        char = data["character_table"]["char_synthetic"]
        char["phases"].append({"maxLevel": 6, "evolveCost": [{"id": "material", "count": 2}]})
        char["allSkillLvlup"] *= 6
        char["skills"][0]["levelUpCostCond"] = [
            {"unlockCond": {"phase": "PHASE_2", "level": 1}, "lvlUpTime": 1,
             "levelUpCost": [{"id": "book", "count": 1}]} for _ in range(3)]
        data["gamedata_const"]["characterExpMap"].append([100] * 5)
        data["gamedata_const"]["characterUpgradeCostMap"].append([10] * 5)
        return data

    monkeypatch.setattr(test_friend_assists, "miniature", authored_tables)
    return request.getfixturevalue("support_runtime")


@pytest.mark.parametrize("count", [1, 12])
def test_capture_uses_submitted_array_extent_and_no_database_mutation(support_runtime, count):
    runtime = support_runtime
    actor, provider, payload = setup(runtime)
    before, sent = rows(runtime), copy.deepcopy(payload)
    captured = prepare(runtime, actor, payload, count=count, owned=[{
        "charId": "char_six", "charInstId": actor["operators"]["char_six"], "slot": 0}])
    assert captured["fake_inst_id"] == 0x810000 + count
    assert captured["fake_inst_id"] != provider["operators"]["char_synthetic"]
    assert captured["slot_count"] == count and captured["provider_uid"] == provider["uid"]
    assert captured["account_id"] == actor["id"]
    assert rows(runtime) == before and payload == sent
    verified = validate(runtime, captured)
    log = battle_assists.log_member(verified)
    assert log.operator_id == captured["fake_inst_id"] and log.is_assist and log.skill_id == "skill"
    assert battle_assists.wire(verified)["assistChar"]["level"] == payload["assistChar"]["level"]


@pytest.mark.parametrize("friend", [False, True])
def test_current_version_keeps_original_growth_and_mastery_for_low_receiver(grown_runtime, friend):
    runtime = grown_runtime
    actor, provider = (runtime.support_actors[name] for name in ("Doctor", "Publisher"))
    ident = provider["operators"]["char_synthetic"]
    with runtime.database.transaction() as session:
        op = session.get(m.Operator, ident)
        op.evolve_phase, op.level, op.skill_level, op.trust = 2, 6, 7, 25570
        session.scalar(select(m.OperatorSkill).where(
            m.OperatorSkill.operator_id == ident, m.OperatorSkill.skill_id == "skill")).mastery = 3
        if friend:
            session.add(m.Friend(account_id=actor["id"], friend_uid=provider["uid"], synthetic=False,
                                 profile={"star": False}))
    actor, provider, body = setup(runtime)
    captured = prepare(runtime, actor, body)
    assert captured["is_friend"] is friend
    assert {key: captured["selected"][key] for key in ("evolvePhase", "level", "mainSkillLvl", "favorPoint")} == {
        "evolvePhase": 2, "level": 6, "mainSkillLvl": 7, "favorPoint": 25570}
    assert captured["selected"]["skills"][0]["specializeLevel"] == 3
    with runtime.database.transaction(write=False) as session:
        own = session.get(m.Operator, actor["operators"]["char_synthetic"])
        assert (own.evolve_phase, own.level, own.skill_level) == (0, 1, 1)
    validate(runtime, captured)


def test_selection_may_change_owned_unlocked_skill_without_changing_the_publication(support_runtime):
    runtime = support_runtime
    provider = runtime.support_actors["Publisher"]
    with runtime.database.transaction() as session:
        op = session.get(m.Operator, provider["operators"]["char_synthetic"])
        op.evolve_phase, op.level = 1, 4
    actor, provider, body = setup(runtime)
    body["assistChar"]["skillIndex"] = 1
    before = rows(runtime)
    captured = prepare(runtime, actor, body)
    assert captured["source"]["skillIndex"] == 0 and captured["selected"]["skillIndex"] == 1
    assert battle_assists.log_member(validate(runtime, captured)).skill_id == "skill_locked"
    assert rows(runtime) == before


@pytest.mark.parametrize("field,value", [
    ("level", 2), ("potentialRank", 1), ("favorPoint", 1), ("mainSkillLvl", 2),
    ("skinId", "forged_skin"), ("crisisRecord", {"forged-season": 9}),
    ("skills", [{"skillId": "skill", "specializeLevel": 1}]),
    ("currentEquip", "unowned_module"), ("currentTmpl", "unpublished_form"),
])
def test_client_cannot_replace_the_issued_ownership_or_growth(support_runtime, field, value):
    runtime = support_runtime
    actor, _, body = setup(runtime)
    before = rows(runtime)
    body["assistChar"][field] = value
    with pytest.raises(DomainError):
        prepare(runtime, actor, body)
    assert rows(runtime) == before


def test_new_login_and_expired_or_revoked_offer_cannot_be_used(support_runtime):
    runtime = support_runtime
    actor, provider, body = setup(runtime)
    with runtime.database.transaction() as session:
        fresh = {**actor, "token": accounts.login(session, runtime.settings, name="Doctor")["secret"]}
    with pytest.raises(DomainError, match="有效候选"):
        prepare(runtime, fresh, body)
    with runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at = NOW + assist_offers.LIFETIME
    with pytest.raises(DomainError, match="有效候选"):
        prepare(runtime, actor, body)
    with TestClient(create_game_app(runtime)) as client:
        assert publish(client, provider, [], seq="capture-revoke").status_code == 200
    with pytest.raises(DomainError, match="有效候选"):
        prepare(runtime, actor, body)


@pytest.mark.parametrize("collision", ["character", "instance"])
def test_borrowed_unit_cannot_duplicate_owned_formation_or_instance(support_runtime, collision):
    runtime = support_runtime
    actor, _, body = setup(runtime)
    owned = [{"charId": body["assistChar"]["charId"] if collision == "character" else "char_six",
              "charInstId": 0x81000c if collision == "instance" else actor["operators"]["char_six"]}]
    before = rows(runtime)
    with pytest.raises(DomainError) as caught:
        prepare(runtime, actor, body, owned=owned)
    assert caught.value.status == 409 and rows(runtime) == before


def test_untrusted_display_fields_are_bounded_but_server_profile_is_retained(support_runtime):
    runtime = support_runtime
    actor, _, body = setup(runtime)
    actual_name = body["nickName"]
    body["nickName"] = "A different submitted public label"
    captured = prepare(runtime, actor, body)
    assert captured["profile"]["nickName"] == actual_name
    body["avatar"]["private"] = "must-not-be-captured"
    with pytest.raises(DomainError):
        prepare(runtime, actor, body)


@pytest.mark.parametrize("count", [0, 13, True])
def test_invalid_slot_extent_cannot_create_a_fake_identity(support_runtime, count):
    runtime = support_runtime
    actor, _, body = setup(runtime)
    with pytest.raises(DomainError):
        prepare(runtime, actor, body, count=count)


@pytest.mark.parametrize("field,value", [
    ("account_id", 9999), ("session_binding", "a" * 64), ("provider_slot", 9),
    ("fake_inst_id", 0x810001), ("offer_hash", "b" * 64), ("started_at", NOW + 1),
    ("expires_at", NOW + 1), ("hash", "c" * 64),
])
def test_persisted_capture_rejects_changed_binding_even_with_new_outer_seal(support_runtime, field, value):
    runtime = support_runtime
    actor, _, body = setup(runtime)
    original = prepare(runtime, actor, body)
    changed = copy.deepcopy(original)
    changed[field] = value
    if field != "hash":
        changed["hash"] = fingerprint({key: value for key, value in changed.items() if key != "hash"})
    with pytest.raises(ValueError):
        validate(runtime, changed, original)


def test_capture_remains_valid_after_revocation_provider_deletion_and_cold_restart(support_runtime, tmp_path):
    runtime = support_runtime
    actor, provider, body = setup(runtime)
    captured = prepare(runtime, actor, body)
    path = tmp_path / "owned-capture.json"
    path.write_text(json.dumps(captured), encoding="utf8", newline="\n")
    with runtime.database.transaction() as session:
        session.delete(session.get(m.Account, provider["id"]))
        session.get(m.ServerClockState, 1).fixed_at = NOW + 10000
    with pytest.raises(DomainError):
        prepare(runtime, actor, body)
    before = rows(runtime)
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        restored = json.loads(path.read_text("utf8"))
        assert validate(cold, restored).model_dump() == captured
        assert rows(cold) == before
    finally:
        cold.database.close()


@pytest.mark.parametrize("support_runtime", ["templates"], indirect=True)
def test_native_integer_booleans_and_owned_equipment_are_normalized_without_input_mutation(support_runtime):
    runtime = support_runtime
    provider = runtime.support_actors["Publisher"]
    with runtime.database.transaction() as session:
        op = session.get(m.Operator, provider["operators"]["char_synthetic"])
        phases = runtime.data.character(op.char_id)["phases"]
        op.evolve_phase, op.level = len(phases) - 1, phases[-1]["maxLevel"]
        session.add(m.OperatorModule(operator_id=op.id, module_id="module_owned", unlocked=True, level=2))
    actor, _, body = setup(runtime)
    body["recentVisited"], body["secretarySkinSp"] = 0, 0
    body["assistChar"]["currentEquip"] = "module_owned"
    body["assistChar"]["equip"]["module_owned"]["locked"] = 0
    before, sent = rows(runtime), copy.deepcopy(body)
    captured = prepare(runtime, actor, body)
    verified = validate(runtime, captured)
    assert battle_assists.log_member(verified).module_level == 2
    assert captured["selected"]["equip"]["module_owned"]["locked"] is False
    assert body == sent and rows(runtime) == before


@pytest.mark.parametrize("support_runtime", ["templates"], indirect=True)
@pytest.mark.parametrize("change", [None, "template", "inactive-equipment"])
def test_template_capture_keeps_published_form_and_only_active_selectors(support_runtime, change):
    from test_character_templates import BASE, PATCH

    runtime = support_runtime
    actor, provider = (runtime.support_actors[name] for name in ("Doctor", "Publisher"))
    with runtime.database.transaction() as session:
        op = session.get(m.Operator, provider["operators"][BASE])
        phases = runtime.data.character(op.char_id)["phases"]
        op.evolve_phase, op.level = len(phases) - 1, phases[-1]["maxLevel"]
        session.add(m.OperatorModule(operator_id=op.id, module_id="module_owned", unlocked=True, level=2))
        for stage in ("test_1", "test_2"):
            session.add(m.StageProgress(account_id=provider["id"], stage_id=stage, stars=3,
                                       clear_count=1, unlocked=True))
    runtime.sync(provider["token"])
    publication = {"charInstId": provider["operators"][BASE], "currentTmpl": PATCH,
        "tmpl": {BASE: {"skillIndex": 0, "currentEquip": None}, PATCH: {"skillIndex": 0, "currentEquip": None}}}
    actor, _, body = setup(runtime, [publication])
    if change == "template":
        body["assistChar"]["currentTmpl"] = BASE
    elif change == "inactive-equipment":
        body["assistChar"]["tmpl"][BASE]["currentEquip"] = "module_owned"
    before = rows(runtime)
    if change is None:
        captured = prepare(runtime, actor, body)
        assert captured["selected"]["currentTmpl"] == PATCH
        member = battle_assists.log_member(validate(runtime, captured))
        assert member.template_id == PATCH and member.skill_id == "patch_skill"
    else:
        with pytest.raises(DomainError):
            prepare(runtime, actor, body)
    assert rows(runtime) == before
