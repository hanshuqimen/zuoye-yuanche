"""A single processing instant binds dorm occupancy, AP, wallet and provenance."""

from collections import deque

import pytest
from fastapi.testclient import TestClient
from natural_building_fixture import command
from test_building_workshop import balance, process
from test_building_workshop_player import ap
from test_friend_relations import full, post
from test_social_shop import rows
from workshop_environment_fixture import COMPANION, COST, DORM12, UNIT, make_room, tables
from workshop_family_fixture import CRYSTAL, CRYSTAL_FAMILY
from workshop_processing_fixture import add_buff

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain import building_workshop_staffed as staffed
from terralocal.server.domain import building_workshop_state as source
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


def test_ten_exact_dorm_members_reduce_cost_and_boost_probability_then_recovery_changes_only_later_craft(tmp_path, monkeypatch):
    for person in make_room(tmp_path, rule=COST, second=DORM12, dorm_ap=(12 * UNIT,) * 10):
        before, prior_ap, gold = full(person), ap(person), balance(person, "4001")
        tickets, uppers = deque([2, 4, 3]), []
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: uppers.append(upper) or tickets.popleft())
        response = process(person, "build", 2, key="environment-at-boundary")
        assert response.status_code == 200 and uppers == [20, 5, 20] and not tickets
        assert response.json()["additional"] == [{"id": "material", "type": "MATERIAL", "count": 2}]
        assert ap(person) == prior_ap - 6 * UNIT and balance(person, "4001") == gold - 14
        assert apply(before, response.json()["playerDataDelta"]) == full(person)
        record = command(person.runtime, workshop.history)[0].definition
        assert record["schema"] == staffed.ENVIRONMENT_SCHEMA
        assert record["processing"]["environment_quotes"][COST]["groups"] == 1
        assert record["processing"]["environment_quotes"][DORM12]["groups"] == 10
        frame = command(person.runtime, manufacture._point)[2]
        assert all(frame["workers"][str(ident)]["ap"] == value for ident, value in person.dorm_workers)
        with person.runtime.database.transaction() as session:
            session.get(m.ServerClockState, 1).fixed_at += 1
        full(person)
        frame = command(person.runtime, manufacture._point)[2]
        assert all(frame["workers"][str(ident)]["ap"] > 12 * UNIT for ident, _ in person.dorm_workers)
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
        before, prior_ap = full(person), ap(person)
        result = process(person, "build", key="environment-after-recovery")
        assert result.status_code == 200 and ap(person) == prior_ap - 4 * UNIT
        assert apply(before, result.json()["playerDataDelta"]) == full(person)
        records = command(person.runtime, workshop.history)
        assert records[0].definition == record
        assert records[1].definition["processing"]["probability"] == {"numerator": 1, "denominator": 10}
        assert records[1].definition["processing"]["environment_quotes"][COST]["groups"] == 0


def test_named_companion_move_updates_probability_and_keeps_old_dorm_receipt_exact(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, rule=COMPANION, dorm_ap=(24 * UNIT,)):
        assert process(person, "build", key="companion-resting").status_code == 200
        old = command(person.runtime, workshop.history)[0].definition
        assert old["processing"]["probability"] == {"numerator": 4, "denominator": 25}
        before = full(person)
        moved = post(person, "/building/assignChar", {"roomSlotId": "dorm_a", "charInstIdList": [-1]}, "release-companion")
        assert moved.status_code == 200 and apply(before, moved.json()["playerDataDelta"]) == full(person)
        assert process(person, "build", key="companion-unassigned").status_code == 200
        records = command(person.runtime, workshop.history)
        assert records[0].definition == old and records[1].definition["processing"]["probability"] == {"numerator": 3, "denominator": 20}


@pytest.mark.parametrize("material_level,environment_level,old_schema", [(1, 3, staffed.FAMILY_SCHEMA), (3, 1, staffed.ENVIRONMENT_SCHEMA)])
def test_environment_and_material_sources_can_be_learned_in_either_order_without_dropping_flags_or_old_receipts(tmp_path, monkeypatch, material_level, environment_level, old_schema):
    values = tables(level=environment_level)
    for ident in (CRYSTAL, CRYSTAL_FAMILY):
        values["building_data"]["chars"]["char_staff_third"]["buffChar"].append({
            "buffData": [{"buffId": ident, "cond": {"phase": 0, "level": material_level}}]})
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, values=values):
        assert process(person, "build", key="before-environment-material-learning").status_code == 200
        old = command(person.runtime, workshop.history)[0].definition
        assert old["schema"] == old_schema
        prior_ap = ap(person)

        def learn(ctx):
            ctx.operator(3).level = 3
            ctx.session.flush()
            morale.refresh(ctx)

        command(person.runtime, learn)
        point = command(person.runtime, manufacture._point)[1]
        assert source.environment_enabled(point.production) and source.family_enabled(point.production) and source.selection_enabled(point.production)
        assert ap(person) == prior_ap
        assert process(person, "build", key="after-environment-material-learning").status_code == 200
        records = command(person.runtime, workshop.history)
        assert records[0].definition == old and records[1].definition["schema"] == staffed.ENVIRONMENT_SCHEMA
        assert records[1].definition["processing"]["probability"] == {"numerator": 37, "denominator": 200}
        assert ap(person) == prior_ap - 3 * UNIT


def test_first_native_assignment_binds_environment_without_refill_or_client_source_fields(tmp_path):
    for person in make_room(tmp_path, adopted=False, staffed=False):
        prior = ap(person)
        response = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "first-environment-assignment")
        assert response.status_code == 200 and ap(person) == prior
        point = command(person.runtime, manufacture._point)[1]
        assert source.environment_enabled(point.production) and not source.family_enabled(point.production) and not source.selection_enabled(point.production)
        full(person)
        frozen = rows(person.runtime)
        response = post(person, "/building/workshopSynthesis", {"formulaId": "build", "times": 1, "environment": True}, "client-environment-refused")
        assert response.status_code == 422 and rows(person.runtime) == frozen


def test_admin_environment_adoption_requires_session_csrf_once_audit_and_does_not_reset_other_sources(tmp_path):
    for person in make_room(tmp_path, staffed=False):
        prior = command(person.runtime, manufacture._point)
        with TestClient(create_admin_app(person.runtime), base_url="http://127.0.0.1:8080") as admin:
            path, body = "/api/accounts/1/construction/workshop/environment/adopt", {"reason": "Explicit authored dorm conditions"}
            assert admin.post(path, json=body).status_code == 401
            csrf = admin.get("/api/session").json()["csrf"]
            frozen = rows(person.runtime)
            assert admin.post(path, json=body).status_code == 403 and rows(person.runtime) == frozen
            result = admin.post(path, json=body, headers={"x-csrf-token": csrf})
            assert result.status_code == 200 and result.json()["workshop"]["environmentAdopted"] is True
            after = command(person.runtime, manufacture._point)
            assert after[2] == prior[2]
            assert {key: value for key, value in prior[1].production.items() if key != "workshop_context"} == {
                key: value for key, value in after[1].production.items() if key != "workshop_context"}
            frozen = rows(person.runtime)
            assert admin.post(path, json=body, headers={"x-csrf-token": csrf}).status_code == 409
            assert admin.get("/api/accounts/1/construction/workshop").status_code == 200 and rows(person.runtime) == frozen
        with person.runtime.database.transaction(write=False) as session:
            assert session.query(m.AuditLog).filter_by(account_id=1, action="adopt-building-workshop-environment").count() == 1


def test_another_unknown_active_condition_is_not_hidden_by_new_environment_source(tmp_path):
    values = tables()
    add_buff(values, "authored-other-history", "未声明条件累计新的副产物状态")
    values["building_data"]["chars"]["char_staff_third"]["buffChar"].append({
        "buffData": [{"buffId": "authored-other-history", "cond": {"phase": 0, "level": 1}}]})
    for person in make_room(tmp_path, values=values, staffed=False):
        full(person)
        frozen = rows(person.runtime)
        response = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "unknown-with-environment")
        assert response.status_code == 501 and rows(person.runtime) == frozen
        assert not source.environment_enabled(command(person.runtime, manufacture._point)[1].production)
