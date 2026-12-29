"""Training and other facilities share exact fatigue/completion boundaries."""

import copy
from dataclasses import replace
from fractions import Fraction

import pytest
from training_clock_fixture import SLOT, UNIT, data, frame, run, station

from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain import building_skill_effects as effects
from terralocal.server.domain import building_skill_simulation as clock
from terralocal.server.domain import building_trade_simulation as trade_clock
from terralocal.server.domain import building_training_clock as training
from terralocal.server.domain.errors import DomainError


def test_completion_stops_assistant_AP_while_trainee_AP_and_inputs_stay_unchanged():
    subject, current, plan = data(), frame(), station()
    before = copy.deepcopy((current, plan))
    result = run(subject, current, plan, 500)
    assert result.training.work.remaining_work == 0 and result.training_completed_after == 200
    assert result.frame["workers"]["1"]["ap"] == 9800 and result.frame["workers"]["2"]["ap"] == 123
    assert result.frame["rooms"][SLOT]["status"] == "TRAINEE" and result.rates["1"] == result.rates["2"] == 0
    assert [boundary.duration for boundary in result.boundaries] == [200, 300]
    assert result.boundaries[0].stopped_rooms == (SLOT,) and result.policy.endswith("-training-v1")
    assert (current, plan) == before


def test_no_assistant_preserves_standard_work_and_never_drains_the_trainee():
    result = run(data(), frame(trainer=None), station(trainer=None), 500)
    assert result.training_completed_after == 260 and result.frame["workers"]["2"]["ap"] == 123
    assert result.frame["workers"]["1"]["ap"] == 10000


@pytest.mark.parametrize("trainee", [None, "2"])
def test_idle_assistant_is_supported_without_inventing_work_or_consuming_AP(trainee):
    result = run(data(), frame(trainee=trainee), station(trainee=trainee, remaining=None), 7 * 86400)
    assert result.frame["workers"]["1"]["ap"] == 10000 and result.rates["1"] == 0
    assert result.training_completed_after is None and result.training.work is None


def test_completed_item_does_not_emit_another_completion_on_later_observation():
    subject = data()
    first = run(subject, frame(), station(), 500)
    later = run(subject, first.frame, first.training, 100)
    assert later.training_completed_after is None and later.frame == first.frame


def test_assistant_fatigue_zero_and_completion_have_independent_boundaries():
    result = run(data(), frame(ap=(110, 123, 10000)), station(), 500)
    assert [boundary.duration for boundary in result.boundaries] == [100, 10, 120, 270]
    assert result.training_completed_after == 230 and result.frame["workers"]["1"]["ap"] == 0
    assert result.frame["workers"]["2"]["ap"] == 123
    assert result.boundaries[0].became_tired == ("1",)


def test_simultaneous_fatigue_and_completion_stop_cost_at_the_same_endpoint():
    result = run(data(), frame(ap=(210, 123, 10000)), station(), 500)
    assert result.training_completed_after == 200 and result.frame["workers"]["1"]["ap"] == 10
    assert result.boundaries[0].became_tired == ("1",) and result.boundaries[0].stopped_rooms == (SLOT,)


def test_extra_cost_turns_off_at_fatigue_and_never_charges_the_learner():
    subject = data(text="进驻训练室协助位时，近卫与狙击干员的专精技能训练速度+50%，心情每小时消耗+1",
        targets=["WARRIOR", "SNIPER"], efficiency=50)
    result = run(subject, frame(ap=(110, 123, 10000)), station(remaining=155), 500)
    assert result.boundaries[0].duration == 50 and result.training_completed_after == Fraction(255, 2)
    assert result.frame["workers"]["1"]["ap"] == 0 and result.frame["workers"]["2"]["ap"] == 123


def test_control_fatigue_recomposes_the_assistant_rate_inside_one_offline_interval():
    subject = data(control_cost=-2, display_factor=36000)
    current = frame(ap=(10000, 123, 18))
    current["rooms"]["c"] = {"kind": "CONTROL", "level": 1, "status": "WORKING", "comfort": 0}
    current["workers"]["3"].update(slot_id="c", index=0)
    result = run(subject, current, station(), 500)
    assert [boundary.duration for boundary in result.boundaries] == [1, 199, 300]
    assert result.boundaries[0].became_tired == ("3",)
    assert result.frame["workers"]["1"]["ap"] == 8002 and result.training_completed_after == 200
    assert result.frame["workers"]["2"]["ap"] == 123


def test_factory_capacity_and_training_completion_share_two_distinct_fractional_cuts():
    subject, current = data(), frame()
    current["rooms"]["m"] = {"kind": "MANUFACTURE", "level": 1, "status": "WORKING", "comfort": 0}
    current["workers"]["3"].update(slot_id="m", index=0)
    queue = factory.create(subject.building_manufacture_catalog, "made-gold", 10).queue
    result = run(subject, current, station(), 500, queues={"m": queue})
    assert [boundary.duration for boundary in result.boundaries] == [Fraction(20000, 101), Fraction(200, 101), 300]
    assert result.queues["m"].output == 2 and result.training_completed_after == 200
    assert result.frame["workers"]["3"]["ap"] == 10000 - Fraction(20000, 101)
    assert result.frame["workers"]["1"]["ap"] == 9800


def test_trade_keeps_running_after_training_stops_without_resetting_order_choices():
    subject, current = data(), frame()
    current["rooms"]["t"] = {"kind": "TRADING", "level": 1, "status": "WORKING", "comfort": 0}
    current["workers"]["3"].update(slot_id="t", index=0)
    trade = trade_clock.create_station(subject.building_trading_catalog, "O_GOLD", 1, "12" * 32)
    result = run(subject, current, station(), 300, stations={"t": trade})
    assert result.training_completed_after == 200 and result.trading["t"].queue.pending.progress == 303
    assert result.trading["t"].choices.draws == 1 and result.frame["workers"]["3"]["ap"] == 9700
    assert result.frame["workers"]["1"]["ap"] == 9800


def test_split_observations_preserve_fractional_work_and_complete_AP_frame():
    subject, current, plan = data(), frame(ap=(110, 123, 10000)), station()
    whole = run(subject, current, plan, 200)
    first = run(subject, current, plan, Fraction(333, 7))
    second = run(subject, first.frame, first.training, 200 - Fraction(333, 7))
    assert second.frame == whole.frame and second.training == whole.training and second.rates == whole.rates


def test_mid_plan_assistant_change_uses_remaining_work_and_preserves_the_old_AP_balance():
    subject = data()
    first = run(subject, frame(), station(), 100)
    current = copy.deepcopy(first.frame)
    current["workers"]["1"].update(slot_id="", index=-1)
    current["workers"]["3"].update(slot_id=SLOT, index=0)
    changed = replace(first.training, trainer_id="3")
    result = run(subject, current, changed, 200)
    assert result.training_completed_after == Fraction(2600, 21)
    assert result.frame["workers"]["1"]["ap"] == 9900
    assert result.frame["workers"]["3"]["ap"] == 10000 - Fraction(2600, 21)
    assert result.frame["workers"]["2"]["ap"] == 123


def test_legacy_clocks_and_composer_refuse_unbound_assistant_even_with_no_skill():
    subject, current = data(), frame()
    with pytest.raises(DomainError) as failure:
        clock.advance(subject, current, {}, {}, 0, subject.qualifications, enabled={}, trading_enabled={})
    assert failure.value.code == "BUILDING_TRAINING_CONSUMER_REQUIRED"
    with pytest.raises(DomainError) as failure:
        morale.base_rates(subject.building_morale_rules, current)
    assert failure.value.code == "BUILDING_MORALE_INSTRUCTOR_UNVERIFIED"
    with pytest.raises(DomainError):
        effects.compose(subject, current, subject.qualifications)


@pytest.mark.parametrize("idle", [False, True])
def test_unknown_complete_assistant_skill_is_rejected_even_when_no_training_runs(idle):
    subject = data(text="进驻训练室协助位时，根据未绑定累计决定训练效果", efficiency=0)
    with pytest.raises(DomainError) as failure:
        run(subject, frame(), station(remaining=None if idle else 260), 100)
    assert failure.value.code == "TRAINING_ASSIST_SKILL_UNSUPPORTED"


@pytest.mark.parametrize("damage", ["trainer", "trainee", "same", "slot", "no-trainee", "negative", "float",
    "bool", "over-duration", "skill-bool", "initial", "room-level", "phase", "bool-phase", "bool-level", "extra-qualification"])
def test_bad_positions_work_or_qualification_never_execute_a_partial_clock(damage):
    subject, current, plan = data(), frame(), station()
    if damage == "trainer":
        plan = replace(plan, trainer_id="3")
    elif damage == "trainee":
        plan = replace(plan, trainee_id="3")
    elif damage == "same":
        plan = replace(plan, trainee_id="1")
    elif damage == "slot":
        plan = replace(plan, slot_id="missing")
    elif damage == "no-trainee":
        current["workers"]["2"].update(slot_id="", index=-1)
        plan = replace(plan, trainee_id=None)
    elif damage in {"negative", "float", "bool", "over-duration"}:
        plan = replace(plan, work=replace(plan.work, remaining_work={"negative": -1, "float": 0.5, "bool": True, "over-duration": 261}[damage]))
    elif damage == "skill-bool":
        plan = replace(plan, work=replace(plan.work, skill_index=True))
    elif damage == "initial":
        plan = replace(plan, work=replace(plan.work, initial_level=3))
    elif damage == "room-level":
        current["rooms"][SLOT]["level"] = 1
        plan = replace(plan, work=replace(plan.work, initial_level=1))
    elif damage == "phase":
        subject.qualifications["2"]["phase"] = 1
    elif damage == "bool-phase":
        subject.qualifications["2"]["phase"] = True
    elif damage == "bool-level":
        subject.qualifications["1"]["level"] = True
    else:
        subject.qualifications["1"]["unverified"] = 1
    before = copy.deepcopy(current)
    with pytest.raises(DomainError):
        run(subject, current, plan, 100)
    assert current == before


def test_changed_training_data_identity_is_refused_before_AP_or_progress():
    subject = data()
    subject.training_catalog.data_hash = "different-version"
    with pytest.raises(DomainError) as failure:
        run(subject, frame(), station(), 100)
    assert failure.value.code == "BUILDING_TRAINING_CLOCK_SOURCE"


def test_helper_ap_at_zero_still_allows_baseline_training_and_preserves_AP():
    result = run(data(), frame(ap=(0, UNIT, 10000)), station(), 300)
    assert result.training_completed_after == 260 and result.frame["workers"]["1"]["ap"] == 0
    assert result.frame["workers"]["2"]["ap"] == UNIT


def test_untyped_station_dictionary_cannot_bypass_source_validation():
    subject = data()
    with pytest.raises(DomainError):
        training.validate(subject, frame(), subject.qualifications, station().definition())


def test_training_shares_office_meeting_factory_and_power_clock_without_double_charging_AP():
    from terralocal.server.domain import building_hire_math as hire
    from terralocal.server.domain import building_meeting_math as meeting
    from terralocal.server.domain import building_power_math as power

    subject, current = data(full_consumers=True), frame()
    for slot, kind in (("m", "MANUFACTURE"), ("h", "HIRE"), ("q", "MEETING"), ("p", "POWER")):
        current["rooms"][slot] = {"kind": kind, "level": 1, "status": "WORKING", "comfort": 0}
    current["workers"]["3"].update(slot_id="m", index=0)
    current["workers"]["4"] = {"char_id": "char_joint_office", "slot_id": "h", "index": 0, "ap": 10000}
    current["workers"]["5"] = {"char_id": "char_joint_meeting", "slot_id": "q", "index": 0, "ap": 10000}
    queue = factory.create(subject.building_manufacture_catalog, "made-gold", 10).queue
    result = run(subject, current, station(remaining=13), 20, queues={"m": queue},
        hire_pools={"h": hire.ContactPool(0, Fraction(0))}, hire_enabled={"h": True},
        meeting_pools={"q": meeting.CollectionPool(Fraction(0))}, meeting_enabled={"q": True},
        meeting_sources={"q": {"policy": "explicit-authored-extra-and-eligibility", "room_bonus": Fraction(0),
            "worker_bonuses": {"5": Fraction(0)}, "allow_tired": True}}, labor=power.Battery(0, Fraction(0), 100))
    assert result.training_completed_after == 10 and result.frame["workers"]["1"]["ap"] == 9990
    assert result.frame["workers"]["2"]["ap"] == 123 and result.frame["workers"]["3"]["ap"] == 9980
    assert result.frame["workers"]["4"]["ap"] == 10000 - Fraction(200, 11)
    assert result.frame["workers"]["5"]["ap"] == 10000 - Fraction(100, 11)
    assert result.meeting_pools["q"].ready and result.hire_pools["h"].count == 2
    assert result.queues["m"].progress == Fraction(101, 5) and result.labor.battery == power.Battery(2, Fraction(0), 100)


def test_training_assistant_and_positive_R6_control_recovery_share_one_frame():
    from test_building_r6_clock import CONTROL, FACTOR, HOURLY, control_frame
    from test_building_r6_clock import source as r6_source
    from training_clock_fixture import attach
    from training_fixture import tables as basic_training_tables

    def edit(values):
        authored = basic_training_tables()
        building = values["building_data"]
        values["character_table"]["char_other"]["phases"] = copy.deepcopy(authored["character_table"]["char_synthetic"]["phases"])
        building["trainingData"] = copy.deepcopy(authored["building_data"]["trainingData"])
        building["buffs"]["joint-teacher"] = {"buffId": "joint-teacher", "buffName": "Authored training teacher",
            "roomType": "TRAINING", "buffCategory": "AUTHORED", "description": "进驻训练室协助位时，干员的专精技能训练速度+25%",
            "efficiency": 25, "targets": ["PIONEER", "WARRIOR", "TANK", "SNIPER", "CASTER", "MEDIC", "SUPPORT", "SPECIAL"]}
        building["chars"]["char_synthetic"]["buffChar"].append({"buffData": [
            {"buffId": "joint-teacher", "cond": {"phase": 0, "level": 1}}]})
        for row in values["character_table"].values():
            row["profession"], row["subProfessionId"] = "WARRIOR", "fighter"
            for skill in row["skills"]:
                skill["levelUpCostCond"] = copy.deepcopy(authored["character_table"]["char_synthetic"]["skills"][0]["levelUpCostCond"])
                for phase in skill["levelUpCostCond"]:
                    phase["lvlUpTime"] = 260
    subject = r6_source(edit)
    attach(subject, subject.authored_tables)
    current, qualified = control_frame()
    current["rooms"][SLOT] = {"kind": "TRAINING", "level": 3, "status": "TRAINEE", "comfort": 0}
    current["workers"]["100"] = {"char_id": "char_synthetic", "slot_id": SLOT, "index": 0, "ap": 10000}
    current["workers"]["101"] = {"char_id": "char_other", "slot_id": SLOT, "index": 1, "ap": 123}
    qualified.update({"100": {"phase": 0, "level": 1}, "101": {"phase": 2, "level": 1}})
    subject.qualifications = qualified
    result = run(subject, current, station(trainer="100", trainee="101", remaining=13), 20,
        workshop_enabled=True, workshop_r6_enabled=True)
    assert result.training_completed_after == 10 and result.frame["workers"]["100"]["ap"] == 9850
    assert result.frame["workers"]["101"]["ap"] == 123
    from building_r6_fixture import IDS

    for key in CONTROL:
        assert result.frame["workers"][IDS[key]]["ap"] == 10 * FACTOR + 20 * HOURLY / 4
