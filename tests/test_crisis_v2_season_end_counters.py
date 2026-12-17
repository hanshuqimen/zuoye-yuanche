"""Owned snapshots: cumulative creep events versus explicit end tile counts."""

import copy

import pytest
from test_crisis_v2_rules import load, player, source

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.crisis_v2_comments import CrisisV2CommentRules
from terralocal.server.protocol.crisis_v2_counters import (
    CODEC,
    END_SNAPSHOT_EVENTS,
    EVENT_CODEC,
    SEASON_EVENT_CODEC,
    decode_counters,
    restore_counters,
)


def compile_comment(event, threshold, kind="PassWithEventMore"):
    detail = source()
    detail["commentDataMap"] = {"observed": {"id": "observed", "condition": kind,
        "paramList": [event, str(threshold)], "sortId": 0}}
    rules = load(detail)
    return rules, CrisisV2CommentRules(detail, rules)


def facts(extra=None, *, end=True, codec=SEASON_EVENT_CODEC, shape="object"):
    fields = ({"SIMPLE,,COST": 10} if end else {}) | (extra or {})
    values = fields if shape == "object" else [{"Key": key, "Value": count} for key, count in fields.items()]
    return decode_counters({"extraBattleInfo": values}, codec=codec)


def evaluate(event, threshold, extra=None, *, kind="PassWithEventMore", end=True):
    rules, comments = compile_comment(event, threshold, kind)
    assert comments.counter_codec == SEASON_EVENT_CODEC and comments.counter_codecs == {SEASON_EVENT_CODEC}
    return comments.evaluate(rules.evaluate([], player(), permanent=True), facts(extra, end=end),
        ("WARRIOR",), cleared=True)


@pytest.mark.parametrize(("event", "entity"), [
    ("creep_tile", ""), ("character_on_creep_tile", "owned_character"),
    *((event, "") for event in sorted(END_SNAPSHOT_EVENTS)),
])
@pytest.mark.parametrize("shape", ["object", "list"])
def test_native_event_shape_and_restored_receipt_are_equal(event, entity, shape):
    counter = facts({f"SIMPLE,{entity},{event}": 3}, shape=shape)
    row = next(row for row in counter.extra if row.name == event)
    assert row.kind == "SIMPLE" and row.entity == entity and row.value == 3
    assert restore_counters(counter.canonical()).canonical() == counter.canonical()


@pytest.mark.parametrize("codec", [CODEC, EVENT_CODEC])
@pytest.mark.parametrize("event", ["creep_tile", "character_on_creep_tile", *sorted(END_SNAPSHOT_EVENTS)])
def test_old_counter_versions_keep_ignoring_new_event_names(codec, event):
    previous = facts({f"SIMPLE,owned_character,{event}": 3}, codec=codec)
    assert [(r.kind, r.entity, r.name, r.value) for r in previous.extra] == [("SIMPLE", "", "COST", 10)]
    assert restore_counters(previous.canonical()).canonical() == previous.canonical()


@pytest.mark.parametrize("key", ["SIMPLE,character,creep_tile", "SIMPLE,,character_on_creep_tile",
    "SIMPLE,character,act49side_end_cnt_camp", "DETAILED,,creep_tile", "ATTRIBUTE,,creep_tile,1",
    "DETAILED,,act49side_end_cnt_highland", "ATTRIBUTE,character,character_on_creep_tile,1"])
def test_new_logs_cannot_change_the_native_kind_or_entity_shape(key):
    with pytest.raises(DomainError, match="计数无效"):
        facts({key: 1})


@pytest.mark.parametrize("count", [-1, True, "3", 2**31, 100001])
def test_mistyped_negative_and_unbounded_new_counts_are_rejected(count):
    with pytest.raises(DomainError):
        facts({"SIMPLE,,act49side_end_cnt_camp": count})


@pytest.mark.parametrize("event", sorted(END_SNAPSHOT_EVENTS))
def test_missing_end_snapshot_is_unavailable_while_explicit_zero_is_known(event):
    absent = evaluate(event, 0, kind="PassWithEventLess")
    assert absent.earned == () and absent.unavailable == ("observed",)
    explicit = evaluate(event, 0, {f"SIMPLE,,{event}": 0}, kind="PassWithEventLess")
    assert explicit.earned == ("observed",) and explicit.unavailable == ()
    unfinished = evaluate(event, 0, {f"SIMPLE,,{event}": 0}, kind="PassWithEventLess", end=False)
    assert unfinished.earned == () and unfinished.unavailable == ("observed",)


def test_creep_aggregate_counts_and_entity_counts_are_different_inputs():
    selected = {"SIMPLE,,creep_tile": 33, **{f"SIMPLE,owned_{i},character_on_creep_tile": 1 for i in range(3)}}
    assert evaluate("creep_tile", 33, selected).earned == ("observed",)
    assert evaluate("character_on_creep_tile", 3, selected).earned == ("observed",)
    assert evaluate("character_on_creep_tile", 4, selected).earned == ()
    # The cumulative writer emits no key when the tile loop has no matching tile.
    assert evaluate("creep_tile", 10, kind="PassWithEventLess").earned == ("observed",)


def test_snapshot_threshold_uses_final_value_inclusively():
    key = "SIMPLE,,act49side_end_cnt_camp"
    assert evaluate("act49side_end_cnt_camp", 3, {key: 2}).earned == ()
    assert evaluate("act49side_end_cnt_camp", 3, {key: 3}).earned == ("observed",)


def test_season_map_rejects_a_legacy_counter_version_instead_of_assuming_zero():
    rules, comments = compile_comment("act49side_end_cnt_fortune", 0, "PassWithEventLess")
    with pytest.raises(ValueError, match="计数版本"):
        comments.evaluate(rules.evaluate([], player(), permanent=True), facts(codec=EVENT_CODEC),
            ("WARRIOR",), cleared=True)


def test_duplicate_entity_rows_cannot_inflate_or_replace_counts():
    raw = [{"Key": "SIMPLE,owned,character_on_creep_tile", "Value": 1}]*2
    with pytest.raises(DomainError):
        decode_counters({"extraBattleInfo": raw}, codec=SEASON_EVENT_CODEC)


def test_saved_new_counter_cannot_be_downgraded_to_old_interpretation():
    saved = copy.deepcopy(facts({"SIMPLE,,act49side_end_cnt_camp": 3}).canonical())
    saved["codec"] = EVENT_CODEC
    with pytest.raises(ValueError, match="回执计数"):
        restore_counters(saved)


def test_unknown_season_events_remain_rejected():
    with pytest.raises(ValueError, match="尚未适配"):
        compile_comment("lrmm_max_radius_unverified", 1)
