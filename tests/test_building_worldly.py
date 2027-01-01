"""Complete source directives, five-room scope, slots, AP bands and training."""
import copy
import json
from fractions import Fraction
from types import SimpleNamespace

import pytest
from worldly_fixture import UNIT, frame, source, values

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_worldly import WorldlyCatalog, catalog


def prepared():
    subject = source()
    current, qualified = frame()
    return subject, current, qualified, subject.catalog.bind(current, qualified)


def test_all_nine_complete_rules_produce_derived_tokens_and_explicit_side_effects():
    subject, _, _, context = prepared()
    quote = context.quote()
    assert len(subject.catalog.rules) == 9
    assert quote.fireworks == 77 and quote.information_delta == 0
    assert sorted(quote.producer_points.values()) == [2, 15, 15, 20, 25]
    assert quote.control_recovery == {"cc": Fraction(1, 20)}
    assert quote.self_ap_cost == {"1": Fraction(1, 2), "3": Fraction(1, 2)}
    assert quote.reset_operators == {"1", "2", "3"}
    assert quote.other_recovery_candidates == (("3", "chong-recovery", Fraction(1, 5)),)
    assert quote.other_room_kinds == {"POWER", "MANUFACTURE", "TRADING", "HIRE", "MEETING"}
    assert "TRAINING" not in quote.other_room_kinds and "WORKSHOP" not in quote.other_room_kinds
    assert quote.comparison_names == ("公事公办", "孤光共照", "巴别塔之帜")
    assert quote.trading_speed == {"trade": Fraction(77, 100)}


@pytest.mark.parametrize("level,amount", [(1, 57), (2, 67), (3, 77)])
def test_extra_recruit_slots_come_from_matched_unlock_levels_not_refresh_pool_capacity(level, amount):
    subject, current, qualified, _ = prepared()
    current["rooms"]["office"]["level"] = level
    assert subject.catalog.bind(current, qualified).quote().fireworks == amount


@pytest.mark.parametrize("ap,expected,information", [(11*UNIT, 77, 0), (12*UNIT, 77, 0), (13*UNIT, 62, 10), (0, 62, 0)])
def test_dusk_bands_use_documented_literal_inclusive_lower_policy_without_claiming_native(ap, expected, information):
    subject, current, qualified, _ = prepared()
    current["workers"]["1"]["ap"] = ap
    quote = subject.catalog.bind(current, qualified).quote()
    assert quote.fireworks == expected and quote.information_delta == information
    assert subject.catalog.definition()["policy"]["native_verified"] is False


@pytest.mark.parametrize("ap,expected,information", [(11*UNIT, 62, 10), (12*UNIT, 62, 10), (13*UNIT, 77, 0), (0, 62, 0)])
def test_ling_switch_keeps_both_complete_resource_branches_and_zero_AP_disables_reset(ap, expected, information):
    subject, current, qualified, _ = prepared()
    current["workers"]["2"]["ap"] = ap
    quote = subject.catalog.bind(current, qualified).quote()
    assert quote.fireworks == expected and quote.information_delta == information
    assert bool(quote.reset_operators) is (ap > 10)


def test_tired_stationed_sui_still_count_but_dorm_and_unassigned_sui_do_not():
    subject, current, qualified, context = prepared()
    assert context.quote().producer_points[("3", "chong-count")] == 25
    current["workers"]["7"].update(slot_id="", index=-1)
    changed = subject.catalog.bind(current, qualified).quote()
    assert changed.producer_points[("3", "chong-count")] == 20
    assert changed.fireworks == 72


def test_provider_departure_or_fatigue_is_recomputed_without_spending_a_stored_currency():
    subject, current, qualified, context = prepared()
    original = context.definition()
    current["workers"]["5"].update(slot_id="", index=-1)
    current["workers"]["4"]["ap"] = 0
    after = subject.catalog.bind(current, qualified).quote()
    assert after.fireworks == 55
    assert after.trading_speed == {}
    assert context.quote().fireworks == 77 and context.definition() == original


def test_training_quote_binds_whole_frame_AP_qualification_extra_cost_and_running_state():
    subject, current, qualified, context = prepared()
    teacher = {"char_id": "world_yu", "phase": 2, "level": 1, "ap": 24*UNIT}
    quote = context.quote_training(teacher, trainee_char_id="char_other", target_level=1, running=True)
    assert quote.speed == Fraction(91, 50) and quote.additional_ap_per_hour == 1
    idle = context.quote_training(teacher, trainee_char_id="char_other", target_level=1, running=False)
    assert idle.speed == 1 and idle.additional_ap_per_hour == 0
    current["workers"]["6"]["ap"] = 0
    tired = subject.catalog.bind(current, qualified).quote_training({**teacher, "ap": 0}, trainee_char_id="char_other", target_level=1, running=True)
    assert tired.speed == 1 and tired.additional_ap_per_hour == 0
    with pytest.raises(DomainError):
        context.quote_training({**teacher, "ap": 23*UNIT}, trainee_char_id="char_other", target_level=1, running=True)


def test_training_extra_cost_is_unconditional_when_all_producers_are_unassigned():
    subject, current, qualified, _ = prepared()
    for ident in ("1", "2", "3", "4", "5"):
        current["workers"][ident].update(slot_id="", index=-1)
    context = subject.catalog.bind(current, qualified)
    assert context.quote().fireworks == 0
    quote = context.quote_training({"char_id": "world_yu", "phase": 2, "level": 1, "ap": 24*UNIT},
        trainee_char_id="char_other", target_level=3, running=True)
    assert quote.speed == Fraction(21, 20) and quote.additional_ap_per_hour == 1


def test_context_JSON_sources_frames_and_quotes_are_detached_and_canonical():
    subject, current, qualified, context = prepared()
    before = context.definition()
    loaded = subject.catalog.load_context(json.loads(json.dumps(before)))
    assert loaded.definition() == before and loaded.quote() == context.quote()
    current["workers"]["1"]["ap"] = 0
    qualified["1"]["phase"] = 1
    assert context.definition() == before
    definition = subject.catalog.definition()
    definition["rules"].clear()
    assert len(subject.catalog.rules) == 9
    with pytest.raises(TypeError):
        context.quote().producer_points[("1", "dusk-low")] = 1000


@pytest.mark.parametrize("damage", ["source", "AP-bool", "fraction", "missing-member", "extra-qualified", "duplicate-char"])
def test_malformed_or_forged_context_cannot_claim_a_valid_source(damage):
    subject, _, _, context = prepared()
    raw = context.definition()
    if damage == "source":
        raw["catalog_hash"] = "other"
    elif damage == "AP-bool":
        raw["frame"]["workers"]["1"]["ap"]["numerator"] = True
    elif damage == "fraction":
        raw["frame"]["workers"]["1"]["ap"] = {"numerator": 79200, "denominator": 2}
    elif damage == "missing-member":
        raw["qualifications"].pop("9")
    elif damage == "extra-qualified":
        raw["qualifications"]["1"]["default"] = True
    else:
        raw["frame"]["workers"]["7"]["char_id"] = raw["frame"]["workers"]["3"]["char_id"]
    with pytest.raises(DomainError):
        subject.catalog.load_context(raw)


@pytest.mark.parametrize("damage", ["missing-rule", "unparsed-whole-rule", "wrong-tags", "efficiency", "targets", "member-name", "wrong-room-scope", "comparison", "slot-source"])
def test_incomplete_source_or_side_effect_is_rejected_instead_of_partially_counted(damage):
    inputs, terms = values()
    if damage == "missing-rule":
        inputs["building_data"]["chars"]["world_ling"]["buffChar"] = inputs["building_data"]["chars"]["world_ling"]["buffChar"][:1]
        inputs["building_data"]["buffs"].pop("ling-reset")
    elif damage == "unparsed-whole-rule":
        inputs["building_data"]["buffs"]["dusk-low"]["description"] += "；另有未知效果"
    elif damage == "wrong-tags":
        inputs["building_data"]["buffs"]["dusk-low"]["description"] = inputs["building_data"]["buffs"]["dusk-low"]["description"].replace("cc.bd_b1", "wrong")
    elif damage in {"efficiency", "targets"}:
        inputs["building_data"]["buffs"]["dusk-low"][damage] = 1 if damage == "efficiency" else ["unexpected"]
    elif damage == "member-name":
        terms["cc.g.sui"]["description"] += "、不存在"
    elif damage == "wrong-room-scope":
        terms["cc.c.room2"]["description"] += "、训练室"
    elif damage == "comparison":
        terms["cc.c.sui2_1"]["description"] = "同类效果相加"
    else:
        subject = source()
        subject.hire.slot_levels = {}
        with pytest.raises(ValueError):
            WorldlyCatalog(subject.staff, subject.ordinary, subject.morale, subject.hire, subject.terms, subject.values["character_table"])
        return
    with pytest.raises(ValueError):
        source((inputs, terms))


@pytest.mark.parametrize("value", [None, [], {"workers": []}])
def test_non_object_frames_are_rejected_by_the_context_boundary(value):
    subject, _, _, context = prepared()
    raw = context.definition()
    raw["frame"] = value
    with pytest.raises(DomainError) as error:
        subject.catalog.load_context(raw)
    assert error.value.code == "BUILDING_WORLDLY_CONTEXT_SOURCE"


def test_non_text_character_identity_is_a_qualification_error():
    subject = source()
    with pytest.raises(DomainError) as error:
        subject.catalog.active([], 0, 1)
    assert error.value.code == "BUILDING_WORLDLY_QUALIFICATION"


def test_factory_exposes_only_the_explicit_complete_family_and_leaves_ordinary_data_unchanged():
    subject = source()
    data = SimpleNamespace(building_staff_catalog=subject.staff, building_training_skill_catalog=subject.ordinary,
        building_morale_rules=subject.morale, building_hire_rules=subject.hire,
        constants={"termDescriptionDict": subject.terms}, characters=subject.values["character_table"])
    assert catalog(data).definition() == subject.catalog.definition()
    assert catalog(None) is None
    from training_clock_fixture import data as ordinary_data

    assert catalog(ordinary_data()) is None


def test_mutating_original_staff_sources_does_not_change_an_existing_worldly_context():
    subject, _, _, context = prepared()
    before = context.quote()
    subject.staff.characters["world_dusk"]["groups"].clear()
    subject.staff.buffs["dusk-low"]["description"] = "Changed caller-owned source"
    subject.staff.level_limits["world_dusk"] = [1]
    assert context.quote() == before
    assert subject.catalog.active("world_dusk", 0, 1, room="CONTROL") == ("dusk-low", "dusk-high")


def test_unknown_separate_training_effect_cannot_be_hidden_by_the_known_worldly_component():
    inputs, terms = values()
    raw = dict(inputs["building_data"]["buffs"]["yu-training"])
    raw.update(buffId="unknown-training", description="Additional unknown complete training behavior")
    inputs["building_data"]["buffs"][raw["buffId"]] = raw
    inputs["building_data"]["chars"]["world_yu"]["buffChar"].append({"buffData": [
        {"buffId": raw["buffId"], "cond": {"phase": 2, "level": 1}}]})
    subject = source((inputs, terms))
    current, qualified = frame()
    context = subject.catalog.bind(current, qualified)
    assert ("6", "unknown-training") in context.quote().unconsumed_buffs
    with pytest.raises(DomainError) as error:
        context.quote_training({"char_id": "world_yu", "phase": 2, "level": 1, "ap": 24*UNIT},
            trainee_char_id="char_other", target_level=1, running=True)
    assert error.value.code == "BUILDING_WORLDLY_TRAINING_UNSUPPORTED"


@pytest.mark.parametrize("damage", ["omit-helper", "replace-learner"])
def test_training_quote_cannot_drop_an_assigned_helper_or_replace_the_bound_learner(damage):
    _, _, _, context = prepared()
    teacher = None if damage == "omit-helper" else {"char_id": "world_yu", "phase": 2, "level": 1, "ap": 24*UNIT}
    with pytest.raises(DomainError) as error:
        context.quote_training(teacher, trainee_char_id="char_other" if damage == "omit-helper" else "char_synthetic", target_level=1, running=True)
    assert error.value.code == "BUILDING_WORLDLY_CONTEXT"


def test_qualification_matrix_is_part_of_the_new_source_identity_even_if_a_caller_keeps_a_stale_staff_hash():
    subject = source()
    changed = copy.deepcopy(subject.staff)
    changed.characters["world_dusk"]["groups"][0][0]["phase"] = 1
    new = WorldlyCatalog(changed, subject.ordinary, subject.morale, subject.hire, subject.terms, subject.values["character_table"])
    assert new.hash != subject.catalog.hash
    assert new.active("world_dusk", 0, 1, room="CONTROL") == ("dusk-high",)
