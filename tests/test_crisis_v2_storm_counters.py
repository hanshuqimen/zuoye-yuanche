"""Owned snapshots for the three specifically recovered third-season events."""

import copy

import pytest
from test_crisis_v2_rules import load, player, source

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.crisis_v2_comments import CrisisV2CommentRules
from terralocal.server.protocol.crisis_v2_counters import (
    CODEC,
    EVENT_CODEC,
    SEASON_EVENT_CODEC,
    STORM_EVENT_CODEC,
    STORM_EVENTS,
    decode_counters,
    restore_counters,
)


def compile_comments(conditions=None):
    detail = source()
    conditions = conditions or [
        ("radius", "PassWithEventMore", "lrmm_max_radius", "1"),
        ("slain", "PassWithEventLess", "lrboom_slain", "0"),
        ("push", "PassWithEventMore", "lrchld_push", "1"),
    ]
    detail["commentDataMap"] = {ident: {"id": ident, "condition": kind,
        "paramList": [event, threshold], "sortId": order}
        for order, (ident, kind, event, threshold) in enumerate(conditions)}
    rules = load(detail)
    return rules, CrisisV2CommentRules(detail, rules)


def facts(extra=None, *, end=True, codec=STORM_EVENT_CODEC, shape="object"):
    values = ({"SIMPLE,,COST": 10} if end else {}) | (extra or {})
    if shape == "list":
        values = [{"Key": key, "Value": value} for key, value in reversed(values.items())]
    return decode_counters({"extraBattleInfo": values}, codec=codec)


def evaluate(counters, *, cleared=True):
    rules, comments = compile_comments()
    assert comments.counter_codec == STORM_EVENT_CODEC
    assert comments.counter_codecs == {STORM_EVENT_CODEC}
    return comments.evaluate(rules.evaluate([], player(), permanent=True), counters,
        ("WARRIOR",), cleared=cleared)


@pytest.mark.parametrize("event", sorted(STORM_EVENTS))
@pytest.mark.parametrize("shape", ["object", "list"])
def test_recovered_simple_entity_occurrences_survive_sealed_restore(event, shape):
    counter = facts({f"SIMPLE,owned_enemy,{event}": 3}, shape=shape)
    row = next(row for row in counter.extra if row.name == event)
    assert (row.kind, row.entity, row.value) == ("SIMPLE", "owned_enemy", 3)
    assert restore_counters(counter.canonical()).canonical() == counter.canonical()


@pytest.mark.parametrize("codec", [CODEC, EVENT_CODEC, SEASON_EVENT_CODEC])
@pytest.mark.parametrize("event", sorted(STORM_EVENTS))
def test_older_counter_versions_keep_their_previous_selected_facts(codec, event):
    counter = facts({f"SIMPLE,owned_enemy,{event}": 3}, codec=codec)
    assert [(r.kind, r.entity, r.name, r.value) for r in counter.extra] == [("SIMPLE", "", "COST", 10)]
    assert restore_counters(counter.canonical()).canonical() == counter.canonical()


@pytest.mark.parametrize("event", sorted(STORM_EVENTS))
@pytest.mark.parametrize("prefix", ["SIMPLE,", "DETAILED,owned", "ATTRIBUTE,owned"])
def test_native_storm_event_cannot_be_empty_entity_or_another_pool(event, prefix):
    with pytest.raises(DomainError, match="计数无效"):
        facts({f"{prefix},{event}": 1})


@pytest.mark.parametrize("count", [-1, True, "1", 1.0, 2**31, 100001])
def test_storm_occurrences_require_bounded_nonnegative_integers(count):
    with pytest.raises(DomainError):
        facts({"SIMPLE,owned,lrchld_push": count})


def test_conditions_use_occurrences_across_entities_and_inclusive_thresholds():
    result = evaluate(facts({"SIMPLE,storm_a,lrmm_max_radius": 1,
                            "SIMPLE,child_a,lrchld_push": 0,
                            "SIMPLE,child_b,lrchld_push": 1}))
    assert result.earned == ("radius", "slain", "push") and result.unavailable == ()
    result = evaluate(facts({"SIMPLE,storm_a,lrmm_max_radius": 0,
                            "SIMPLE,boom_a,lrboom_slain": 1}))
    assert result.earned == () and result.unavailable == ()


def test_conditional_absence_is_zero_only_after_the_known_game_over_marker():
    result = evaluate(facts())
    assert result.earned == ("slain",) and result.unavailable == ()
    result = evaluate(facts(end=False))
    assert result.earned == () and result.unavailable == ("radius", "slain", "push")
    assert evaluate(facts(), cleared=False).earned == ()


def test_generic_deaths_runtime_pool_and_radius_distance_samples_are_not_events():
    counter = decode_counters({
        "enemyStats": [{"Key": {"enemyId": "enemy_1424_lrboom", "counterType": "HP_ZERO",
                                "isInvalidKilled": False}, "Value": 20}],
        "extraBattleInfoStats": {"SIMPLE,owned,lrmm_max_radius": 5},
        "extraBattleInfo": {"SIMPLE,,COST": 0, "SIMPLE,owned,range_radius_current": 8,
                            "SIMPLE,owned,manhattan_distance": 4},
    }, codec=STORM_EVENT_CODEC)
    assert evaluate(counter).earned == ("slain",)


@pytest.mark.parametrize("codec", [CODEC, EVENT_CODEC, SEASON_EVENT_CODEC])
def test_third_season_map_does_not_reinterpret_an_older_receipt(codec):
    with pytest.raises(ValueError, match="计数版本"):
        evaluate(facts(codec=codec))
    sealed = copy.deepcopy(facts({"SIMPLE,owned,lrchld_push": 1}).canonical())
    sealed["codec"] = codec
    with pytest.raises(ValueError, match="回执计数"):
        restore_counters(sealed)


def test_duplicate_entity_rows_and_occurrence_total_cannot_inflate_comments():
    row = {"Key": "SIMPLE,owned,lrchld_push", "Value": 1}
    with pytest.raises(DomainError):
        decode_counters({"extraBattleInfo": [row, row]}, codec=STORM_EVENT_CODEC)
    with pytest.raises(DomainError):
        facts({"SIMPLE,one,lrchld_push": 100000, "SIMPLE,two,lrchld_push": 1})


def test_v4_keeps_prior_season_entity_and_explicit_end_snapshot_requirements():
    counter = facts({"SIMPLE,character,character_on_creep_tile": 1, "SIMPLE,,creep_tile": 3,
                     "SIMPLE,,act49side_end_cnt_camp": 0})
    assert restore_counters(counter.canonical()).canonical() == counter.canonical()
    with pytest.raises(DomainError):
        facts({"SIMPLE,enemy,act49side_end_cnt_camp": 0})


@pytest.mark.parametrize(("kind", "event"), [
    ("PassWithEventLess", "lrmm_max_radius"), ("PassWithEventLess", "lrchld_push"),
    ("PassWithEventMore", "lrboom_slain"), ("PassWithEventMore", "lrmm_max_radius_unknown"),
])
def test_only_the_actual_imported_third_season_condition_combinations_are_admitted(kind, event):
    with pytest.raises(ValueError, match="尚未适配"):
        compile_comments([("unverified", kind, event, "1")])
