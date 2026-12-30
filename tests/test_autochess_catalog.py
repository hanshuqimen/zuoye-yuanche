"""Reject mismatched references, invented eligibility and forged source bindings."""

import copy
import json
from dataclasses import FrozenInstanceError

import pytest
from autochess_fixture import catalog, data, tables

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata import autochess


def test_two_seasons_keep_their_own_windows_modes_and_nullable_version_values():
    source = catalog()
    assert tuple(source.seasons) == ("season_1", "season_2")
    assert source.seasons["season_1"].versions == ("lookup_1_1", "lookup_1_2")
    assert source.seasons["season_2"].versions == ("lookup_2_1", "lookup_2_2")
    assert all(row["versionId"] is None for row in source.definition()["versions"].values())
    mode = source.seasons["season_2"].modes["advanced"]
    assert mode.prerequisite_keys == ("solo", "multi") and mode.prerequisite_source == "solo;multi"
    assert mode.unlock_text == "Authored prerequisite display, not a threshold rule"
    assert autochess.POLICY["other_modes"] == "no-unlock-count-or-prerequisite-operator-inferred"


def test_complete_training_keeps_reused_round_resources_and_explicit_special_prepare():
    plan = catalog().training_plan("season_2", "terrain")
    assert plan["initial_hp"] == 45 and (plan["deck_limit"], plan["battle_limit"]) == (10, 8)
    assert (
        len(plan["rounds"]) == 4
        and plan["rounds"][1]["templates"][0]["levelId"] == plan["rounds"][2]["templates"][0]["levelId"]
    )
    assert plan["rounds"][1]["templates"][0]["isSpPrepare"] is False
    assert plan["rounds"][2]["templates"][0]["isSpPrepare"] is True
    assert plan["rounds"][3]["templates"][0]["bossId"] == "boss"
    assert plan["currency_rewards"] is False and plan["band_unlock"] is False
    # A supplied training NPC is a source reference, not a player-owned reward.
    assert plan["npcs"][0]["charId"] == "char_npc"


@pytest.mark.parametrize("at,allowed", [(99, False), (100, True), (199, True), (200, False), (219, False)])
def test_training_uses_the_shared_game_window_not_the_later_reward_window(at, allowed):
    source = catalog()
    if allowed:
        assert source.training_at("season_1", "terrain", at)["activity_id"] == "season_1"
    else:
        with pytest.raises(DomainError) as error:
            source.training_at("season_1", "terrain", at)
        assert error.value.code == "AUTOCHESS_SEASON_CLOSED"


@pytest.mark.parametrize("at", [True, 1.0, "100", -1, 253402300800])
def test_noncanonical_time_never_grants_temporal_admission(at):
    with pytest.raises(DomainError):
        catalog().training_at("season_1", "terrain", at)


def test_sources_and_returned_plan_are_detached_and_immutable():
    values = tables()
    source = catalog(values)
    plan = source.training_plan("season_1", "terrain")
    values["activity_table"]["activity"]["AUTOCHESS_SEASON"]["season_1"]["constData"]["maxDeckChessCnt"] = 20
    plan["rounds"][0]["templates"].clear()
    view = source.definition()
    view["sources"].clear()
    assert source.training_plan("season_1", "terrain")["rounds"][0]["templates"]
    assert source.seasons["season_1"].training.deck_limit == 10 and source.definition()["sources"]
    with pytest.raises(TypeError):
        source.seasons["extra"] = source.seasons["season_1"]
    with pytest.raises(FrozenInstanceError):
        source.seasons["season_1"].training.deck_limit = 20


def test_changed_conditions_rebind_source_identity_without_inventing_unlock_semantics():
    values = tables()
    old = catalog(values)
    values["activity_table"]["activity"]["AUTOCHESS_SEASON"]["season_2"]["modeDataDict"]["advanced"][
        "unlockText"
    ] = "Different condition"
    new = catalog(values)
    assert new.hash != old.hash
    with pytest.raises(DomainError):
        new.load_training_plan(old.training_plan("season_2", "terrain"))


def test_optional_family_absent_is_distinct_from_explicit_empty_or_wrong_variant():
    values = tables()
    values["activity_table"]["activity"].pop("AUTOCHESS_SEASON")
    assert autochess.catalog(data(values)) is None
    assert autochess.validate_table(values["activity_table"], values["character_table"]) is None
    assert autochess.catalog(None) is None
    with pytest.raises(DomainError) as error:
        catalog().season("old_variant")
    assert error.value.status == 501
    with pytest.raises(DomainError) as error:
        catalog().season("unknown")
    assert error.value.status == 404


@pytest.mark.parametrize(
    "damage",
    [
        "family",
        "basic",
        "type",
        "window",
        "bool-time",
        "mode-id",
        "mode-kind",
        "mode-time",
        "predecessor",
        "self",
        "local-conditions",
        "local-predecessor",
        "terrain",
        "terrain-mode",
        "weight",
        "band",
        "effect",
        "boss",
        "limits",
        "round-gap",
        "round-key",
        "round-bool",
        "round-extra",
        "round-path",
        "boss-reference",
        "missing-boss-round",
        "npc-char",
        "npc-band",
        "npc-duplicate",
        "npc-extra",
        "version-activity",
        "version-value",
        "version-window",
        "version-duplicate",
    ],
)
def test_incomplete_or_cross_source_data_is_rejected_as_a_whole_family(damage):
    values = tables()
    activity = values["activity_table"]
    season = activity["activity"]["AUTOCHESS_SEASON"]["season_1"]
    mode, const = season["modeDataDict"]["training"], season["constData"]
    if damage == "family":
        activity["activity"]["AUTOCHESS_SEASON"] = {}
    elif damage in {"basic", "type", "window", "bool-time"}:
        basic = activity["basicInfo"]["season_1"]
        if damage == "basic":
            basic["id"] = "other"
        elif damage == "type":
            basic["type"] = "AUTOCHESS_VERIFY1"
        elif damage == "window":
            basic["rewardEndTime"] = 150
        else:
            basic["startTime"] = True
    elif damage == "mode-id":
        mode["modeId"] = "wrong"
    elif damage == "mode-kind":
        mode["modeType"] = "OTHER"
    elif damage == "mode-time":
        mode["startTime"] = 99
    elif damage == "predecessor":
        season["modeDataDict"]["solo"]["preposedMode"] = "unknown"
    elif damage == "self":
        mode["preposedMode"] = "training"
    elif damage == "local-conditions":
        mode["effectDescList"].append("Unsupported additional effect")
    elif damage == "local-predecessor":
        mode["preposedMode"] = "solo"
    elif damage == "terrain":
        const["trStageId"] = "unknown"
    elif damage == "terrain-mode":
        season["stageDatasDict"]["terrain"]["mode"] = ["TRAINING"]
    elif damage == "weight":
        season["stageDatasDict"]["terrain"]["weight"] = True
    elif damage == "band":
        const["trstageBandId"] = "unknown"
    elif damage == "effect":
        season["bandDataListDict"]["band"]["effectId"] = "unknown"
    elif damage == "boss":
        const["trstageBossId"] = "unknown"
    elif damage == "limits":
        const["maxBattleChessCnt"] = 11
    elif damage == "round-gap":
        season["battleDataDict"]["training"].pop("3")
    elif damage == "round-key":
        season["battleDataDict"]["training"]["01"] = season["battleDataDict"]["training"].pop("1")
    elif damage == "round-bool":
        season["battleDataDict"]["training"]["1"][0]["isSpPrepare"] = 1
    elif damage == "round-extra":
        season["battleDataDict"]["training"]["1"][0]["unknown"] = True
    elif damage == "round-path":
        season["battleDataDict"]["training"]["1"][0]["levelId"] = "Activities/../private"
    elif damage == "boss-reference":
        season["battleDataDict"]["training"]["4"][0]["bossId"] = "unknown"
    elif damage == "missing-boss-round":
        season["battleDataDict"]["training"]["4"][0]["bossId"] = None
    elif damage == "npc-char":
        season["trainingNpcList"][0]["charId"] = "unknown"
    elif damage == "npc-band":
        season["trainingNpcList"][0]["bandId"] = "unknown"
    elif damage == "npc-duplicate":
        season["trainingNpcList"].append(copy.deepcopy(season["trainingNpcList"][0]))
    elif damage == "npc-extra":
        season["trainingNpcList"][0]["unknown"] = True
    elif damage == "version-activity":
        activity["autoChessData"]["versionInfoDict"]["lookup_1_1"]["activityId"] = "season_2"
    elif damage == "version-value":
        activity["autoChessData"]["versionInfoDict"]["lookup_1_1"]["versionId"] = "lookup_1_1"
    elif damage == "version-window":
        activity["autoChessData"]["versionInfoDict"]["lookup_1_1"]["startTime"] = 250
    else:
        activity["autoChessData"]["versionInfoDict"]["lookup_1_2"]["startTime"] = 100
    with pytest.raises(ValueError):
        autochess.validate_table(activity, values["character_table"])


@pytest.mark.parametrize(
    "damage", ["version", "catalog", "extra", "bool-hp", "round", "reward", "npc", "season"]
)
def test_reloaded_training_plan_matches_exact_source_and_json_types(damage):
    source = catalog()
    plan = json.loads(json.dumps(source.training_plan("season_1", "terrain")))
    assert source.load_training_plan(plan) == plan
    if damage == "version":
        plan["schema"] = "older"
    elif damage == "catalog":
        plan["catalog_hash"] = "different"
    elif damage == "extra":
        plan["hidden"] = True
    elif damage == "bool-hp":
        plan["initial_hp"] = True
    elif damage == "round":
        plan["rounds"][2]["templates"][0]["isSpPrepare"] = False
    elif damage == "reward":
        plan["currency_rewards"] = True
    elif damage == "npc":
        plan["npcs"][0]["charId"] = "other"
    else:
        plan["activity_id"] = "season_2"
    with pytest.raises(DomainError):
        source.load_training_plan(plan)
