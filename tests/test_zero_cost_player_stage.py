"""A declared first-OP-only encounter; never a missing-drop fallback."""

import copy

import pytest
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, body
from test_retro_wallet import rows
from test_shared_predefined_stages import fixed as fixed

from terralocal.server.gamedata import battle_rules as profile
from terralocal.server.gamedata.drops import DefinitionDropCatalog
from terralocal.server.gamedata.zero_cost_stages import rule
from terralocal.server.persistence import models as m

INFO = {"completeRewards": None, "firstCompleteRewards": None, "firstPassRewards": None, "passRewards": None,
        "displayRewards": [{"id": "4002", "type": "DIAMOND", "dropType": "COMPLETE"}],
        "displayDetailRewards": [{"id": "4002", "type": "DIAMOND", "dropType": "COMPLETE", "occPercent": "ALWAYS"}]}
ZERO = {"appearanceStyle": "MAIN_NORMAL", "isPredefined": False, "loseExpGain": 0, "loseGoldGain": 0,
        "stageDropInfo": INFO}


@pytest.mark.parametrize("fixed", [ZERO], indirect=True)
def test_declared_zero_player_stage_uses_owned_squad_and_first_op_once(fixed):
    rt, secret, client = fixed
    assert not rt.drop_rules
    before = rt.sync(secret)["user"]
    for i in range(2):
        start = begin(client, secret, {**body(), "stageId": "shared"}, f"start-{i}")
        assert start.status_code == 200, start.text
        ident = start.json()["battleId"]
        with rt.database.transaction(write=False) as session:
            row = session.get(m.BattleSession, ident)
            assert row.sanity_cost == 0 and len(row.squad_snapshot) == 1
            assert row.native_context["formation_mode"] == "PLAYER_SQUAD"
        result = complete(client, secret, encoded(ident, state=3, changes={"stageId": "shared"}), f"finish-{i}")
        assert result.status_code == 200 and result.json()["rewards"] == [], result.text
        after = rt.sync(secret)["user"]
        for key in ("ap", "exp", "gold", "level"):
            assert after["status"][key] == before["status"][key]
        assert after["status"]["freeDiamond"] == before["status"]["freeDiamond"] + 1


@pytest.mark.parametrize("fixed", [ZERO], indirect=True)
def test_wrong_profile_and_null_squad_cannot_use_zero_stage(fixed, monkeypatch):
    rt, secret, client = fixed
    held = rows(rt.database.path)
    assert begin(client, secret, {**body(), "stageId": "shared", "squad": None}, "null").status_code == 400
    assert rows(rt.database.path) == held
    monkeypatch.setattr(profile, "STAGE_HASH", "unrecognized")
    assert begin(client, secret, {**body(), "stageId": "shared"}, "profile").status_code == 501
    assert rows(rt.database.path) == held


@pytest.mark.parametrize("fixed", [ZERO], indirect=True)
@pytest.mark.parametrize("field", ["apCost", "goldGain", "expGain", "passFavor", "diamondOnceDrop", "canPractice"])
def test_zero_policy_rejects_other_resources_and_modes(fixed, field):
    rt, _, _ = fixed
    definition = rt.data.stage("shared").copy()
    definition[field] = True if field == "canPractice" else 1 if field != "diamondOnceDrop" else 2
    assert rule(rt.data, definition) is None


@pytest.mark.parametrize("fixed", [ZERO], indirect=True)
def test_zero_policy_requires_full_explicit_drop_table(fixed):
    rt, _, _ = fixed
    for malformed in (None, {}, {**INFO, "passRewards": [{"id": "material", "count": 1, "type": "MATERIAL"}]}):
        assert rule(rt.data, {**rt.data.stage("shared"), "stageDropInfo": malformed}) is None
    altered = copy.deepcopy(INFO)
    altered["displayDetailRewards"].append({"id": "material", "type": "MATERIAL", "dropType": "NORMAL"})
    assert rule(rt.data, {**rt.data.stage("shared"), "stageDropInfo": altered}) is None


@pytest.mark.parametrize("fixed", [ZERO], indirect=True)
def test_explicit_validated_custom_policy_takes_precedence_over_table_default(fixed):
    rt, secret, client = fixed
    catalog = DefinitionDropCatalog.model_validate({
        "schema_version": 2, "gamedata_hash": rt.data.manifest["hash"], "policy_version": "owned-zero-custom-v1",
        "mode": "custom", "sources": [{"name": "Owned synthetic custom rule", "url": "https://example.invalid/qa",
                                      "sha256": "0" * 64, "license": "MIT"}],
        "furniture_pool": [], "furniture_policy": "No furniture in synthetic custom policy",
        "stage_sources": {"shared": "stage_table"}, "stages": {"shared": {
            "ap_cost": 0, "sample_count": 1, "interval_start": 1, "patterns": [{"weight": 1, "rewards": []}],
            "guaranteed_rewards": [], "custom_rewards": [{"id": "material", "type": "MATERIAL", "count": 2}],
            "debug_rewards": [], "first_pass_rewards": [], "first_complete_rewards": [],
            "first_pass_basis": "Owned explicit custom policy"}}})
    rt.drop_rules = catalog.rules(rt.data)
    before = rt.sync(secret)["user"]["inventory"].get("material", 0)
    start = begin(client, secret, {**body(), "stageId": "shared"})
    assert start.status_code == 200, start.text
    result = complete(client, secret, encoded(start.json()["battleId"], state=3, changes={"stageId": "shared"}))
    assert result.status_code == 200, result.text
    assert rt.sync(secret)["user"]["inventory"]["material"] == before + 2
