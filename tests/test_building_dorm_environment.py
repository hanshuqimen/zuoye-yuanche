"""The actual workshop profile's conditional dorm recovery is a separate bound consumer."""

from fractions import Fraction

import pytest
from natural_building_fixture import command
from test_friend_relations import full, post
from test_social_shop import rows
from workshop_environment_fixture import UNIT, data, frame, make_room, tables

from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_morale_math as maths
from terralocal.server.domain import building_skill_effects as effects
from terralocal.server.domain import building_workshop_state as source
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import SkillEffectCatalog
from terralocal.server.gamedata.building_workshop_environment import DORM_TEXT
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

DORM = "dorm_rec_oneself2[000]"


def values(level=1):
    value = tables()
    value["building_data"]["buffs"][DORM] = {
        "buffId": DORM, "buffName": "Authored conditional dorm recovery", "roomType": "DORMITORY",
        "buffCategory": "RECOVERY", "description": DORM_TEXT[DORM], "targets": [], "efficiency": 0,
    }
    value["building_data"]["chars"]["char_staff_third"]["buffChar"].append({
        "buffData": [{"buffId": DORM, "cond": {"phase": 0, "level": level}}]})
    return value


@pytest.mark.parametrize("peers,expected", [(0, Fraction(7, 10)), (1, Fraction(3, 4)), (4, Fraction(9, 10))])
def test_recovery_excludes_self_other_rooms_and_unassigned_people_without_ap_filter(peers, expected):
    current = frame(([0, 24 * UNIT] * 2)[:peers], outside_ap=0)
    current["rooms"]["dorm-0"] = {"kind": "DORMITORY", "level": 1, "status": "REST", "comfort": 0}
    current["workers"]["3"].update(slot_id="dorm-0", index=peers)
    current["rooms"]["dorm-other"] = {"kind": "DORMITORY", "level": 1, "status": "REST", "comfort": 0}
    current["workers"]["201"] = {"char_id": "char_authored_dorm_9", "slot_id": "dorm-other", "index": 0, "ap": 0}
    subject = data(values())
    environment = subject.building_workshop_environment_catalog
    quoted = environment.dorm_quote(DORM, "3", current)
    assert len(quoted["other_worker_ids"]) == peers and Fraction(**quoted["hourly_bonus"]) == expected
    subject.building_skill_effects_catalog = SkillEffectCatalog(subject.building_staff_catalog)
    qualified = {ident: {"phase": 0, "level": 1} for ident in current["workers"]}
    result = effects.compose(subject, current, qualified, workshop_enabled=True, workshop_environment_enabled=True)
    assert result.ap_rate_delta["3"] == expected * UNIT / 3600
    assert all(result.ap_rate_delta[ident] == 0 for ident in current["workers"] if ident != "3")
    assert DORM in subject.building_skill_effects_catalog.unsupported
    with pytest.raises(DomainError) as raised:
        effects.compose(subject, current, qualified, workshop_enabled=True)
    assert getattr(raised.value, "code", None) == "BUILDING_SKILL_RULE_UNAVAILABLE"


@pytest.mark.parametrize("adopted", [False, True])
def test_first_ordinary_dorm_assignment_binds_known_recovery_and_projects_exact_ap_without_refill(tmp_path, adopted):
    for person in make_room(tmp_path, values=values(), adopted=adopted, staffed=False, ap=5 * UNIT):
        before = full(person)
        response = post(person, "/building/assignChar", {"roomSlotId": "dorm_a", "charInstIdList": [2, 3]}, "conditional-dorm-first")
        assert response.status_code == 200 and apply(before, response.json()["playerDataDelta"]) == full(person)
        last, point, current = command(person.runtime, manufacture._point)
        assert source.environment_enabled(point.production) and current["workers"]["3"]["ap"] == 5 * UNIT
        base = maths.base_rates(person.runtime.data.building_morale_rules, current)
        predicted = cursor.project(person.runtime.data, last, current, 60, point.production)
        expected_rate = base["3"] + Fraction(3, 4) * UNIT / 3600
        assert predicted.rates["3"] == expected_rate
        assert predicted.frame["workers"]["3"]["ap"] == 5 * UNIT + expected_rate * 60
        assert predicted.rates["2"] == base["2"]
        released = post(person, "/building/assignChar", {"roomSlotId": "dorm_a", "charInstIdList": [3]}, "conditional-dorm-alone")
        assert released.status_code == 200
        last, point, current = command(person.runtime, manufacture._point)
        result = cursor.project(person.runtime.data, last, current, 60, point.production)
        assert result.rates["3"] == maths.base_rates(person.runtime.data.building_morale_rules, current)["3"] + Fraction(7, 10) * UNIT / 3600
        frozen = rows(person.runtime)
        full(person)
        assert rows(person.runtime) == frozen


def test_learning_dorm_rule_in_place_binds_old_boundary_before_new_qualification(tmp_path):
    for person in make_room(tmp_path, values=values(3), adopted=False, staffed=False, ap=5 * UNIT):
        assert post(person, "/building/assignChar", {"roomSlotId": "dorm_a", "charInstIdList": [2, 3]}, "dorm-before-learning").status_code == 200
        assert not source.enabled(command(person.runtime, manufacture._point)[1].production)

        def learn(ctx):
            ctx.operator(3).level = 3
            ctx.session.flush()
            morale.refresh(ctx)

        command(person.runtime, learn)
        _, point, current = command(person.runtime, manufacture._point)
        assert source.environment_enabled(point.production) and current["workers"]["3"]["ap"] == 5 * UNIT
        assert point.production["workshop_context"]["qualifications"]["3"]["level"] == 3


@pytest.mark.parametrize("damage", ["prefix-only", "target", "room"])
def test_conditional_recovery_requires_complete_matching_statement(damage):
    value = values()
    raw = value["building_data"]["buffs"][DORM]
    if damage == "prefix-only":
        raw["description"] += "，另外还有未知的恢复上限"
    elif damage == "target":
        raw["targets"] = ["all"]
    else:
        raw["roomType"] = "WORKSHOP"
    with pytest.raises(ValueError):
        data(value)


def test_missing_optional_dorm_source_preserves_the_prior_five_rule_definition_shape():
    subject = data()
    assert not subject.building_workshop_environment_catalog.dorm_rules
    assert "dorm_rules" not in subject.building_workshop_environment_catalog.definition()
    assert len(subject.building_workshop_environment_catalog.rules) == 5


def test_conditional_recovery_survives_observation_and_cold_restart_with_complete_user_and_all_rows(tmp_path):
    for person in make_room(tmp_path, values=values(), staffed=False, ap=5 * UNIT):
        assert post(person, "/building/assignChar", {"roomSlotId": "dorm_a", "charInstIdList": [2, 3]}, "cold-dorm-assign").status_code == 200
        with person.runtime.database.transaction() as session:
            session.get(m.ServerClockState, 1).fixed_at += 60
        expected, frozen = full(person), rows(person.runtime)
        person.runtime.database.close()
        cold = Runtime(person.runtime.settings, accepted_snapshot=person.runtime._natural_reference)
        try:
            assert cold.sync(person.token)["user"] == expected and rows(cold) == frozen
        finally:
            cold.database.close()
