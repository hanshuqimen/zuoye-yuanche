"""Activity-owned display rewards, native edits and additive save compatibility."""

import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_accepted_data import IDENTITY
from test_accepted_data import snapshot as accepted_snapshot
from test_activity_checkin_transactions import BG, END, STATIC, checkin_tables, claim
from test_activity_login_transactions import read_rows
from test_limited_headhunting_transactions import NOW, build_runtime, clock, login

from terralocal.config import Settings
from terralocal.server.domain import accounts, activity_cosmetics, activity_itempacks
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import ACTIVITY_CHECKIN_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

CARD, DEFAULT, PACK = "qa_event_card", "qa_default_card", "qa_recruit_pack"
MODULES = ["module_sign", "module_assist"]


def cosmetic_tables(tables, rules):
    checkin_tables(tables, rules)
    display = tables["display_meta_table"]
    display["homeBackgroundData"]["homeBgDataList"].append(
        {"bgId": BG, "bgStartTime": NOW, "bgType": "BASE", "isMultiForm": False}
    )
    base = {"type": "BASE", "skinStartTime": NOW, "isSpTheme": False, "isTimeLimit": False,
            "canChangeTmpl": False, "defaultShowDetail": True, "skinTmplCnt": 1,
            "unlockConditionCnt": 0, "fixedModuleList": ["fixed_avatar"], "timeLimitInfoList": {}}
    special = {**deepcopy(base), "id": CARD, "isTimeLimit": True, "unlockConditionCnt": 1,
               "timeLimitInfoList": {CARD: {"id": CARD, "limitId": CARD,
                                           "availStartTime": NOW, "availEndTime": END}}}
    display["nameCardV2Data"] = {
        "consts": {"defaultNameCardSkinId": DEFAULT, "removableModuleMaxCount": 7},
        "fixedModuleData": {"fixed_avatar": {"id": "fixed_avatar", "type": "FIXED"}},
        "removableModuleData": {key: {"id": key, "type": "REMOVABLE"} for key in MODULES},
        "skinData": {DEFAULT: {**base, "id": DEFAULT}, CARD: special}, "skinGroupDatas": {},
    }
    skin = "char_synthetic#1"
    tables["skin_table"]["charSkins"][skin] = {"skinId": skin, "charId": "char_synthetic",
        "isBuySkin": False, "tmplId": None, "displaySkin": {"skinName": "Owned QA default"}}
    tables["skin_table"]["buildinEvolveMap"] = {"char_synthetic": {"0": skin}}
    tables["gamedata_const"].update(charRotationPresetMaxCnt=3, charRotationSkinListMaxCnt=3,
        defaultCRPresetCharId="char_synthetic", defaultCRPresetCharSkinId=skin,
        defaultCRPresetBGId="bg_default", defaultCRPresetThemeId="tm_default", defaultCRPresetName="QA")
    tables["item_table"]["items"][PACK] = {"itemId": PACK, "itemType": "ITEM_PACK", "name": "QA fixed pack"}
    tables["item_table"]["itemPackInfos"] = {PACK: {"packId": PACK, "content": [
        {"id": "7001", "type": "TKT_RECRUIT", "count": 10},
        {"id": "7002", "type": "TKT_INST_FIN", "count": 10}]}}
    tables["activity_table"]["activity"]["CHECKIN_ONLY"][STATIC]["checkInList"]["0"]["itemList"] += [
        {"id": BG, "type": "HOME_BACKGROUND", "count": 1},
        {"id": CARD, "type": "NAME_CARD_SKIN", "count": 1},
        {"id": PACK, "type": "ITEM_PACK", "count": 2}]


@pytest.fixture
def cosmetic_runtime(tmp_path):
    runtime = build_runtime(tmp_path, change=cosmetic_tables)
    yield runtime
    runtime.database.close()


def edit(client, token, *, flag=2, content=None, key="card-edit"):
    return client.post("/businessCard/editNameCard", headers={"secret": token, "seqnum": key},
                       json={"flag": flag, "content": {"skinId": CARD} if content is None else content})


def obtain(runtime, client, token):
    runtime.sync(token)
    response = claim(client, token)
    assert response.status_code == 200, response.text
    return response


def test_defaults_are_derived_without_granting_event_themes(cosmetic_runtime):
    runtime = cosmetic_runtime
    token = login(runtime)
    user = runtime.sync(token)["user"]
    assert user["nameCardStyle"] == {"componentOrder": [], "skin": {"selected": DEFAULT,
        "state": {DEFAULT: {"unlock": True, "progress": [], "unlockTs": 0}}, "tmpl": {DEFAULT: 0}},
        "misc": {"showDetail": True, "showBirthday": False}}
    assert set(user["background"]["bgs"]) == {"bg_default"}
    with TestClient(create_game_app(runtime)) as client:
        before = read_rows(runtime.settings.database_path)
        assert edit(client, token).status_code == 400
        background = client.post("/charRotation/updatePreset", headers={"secret": token, "seqnum": "unowned"},
            json={"instId": user["charRotation"]["current"], "flag": 3, "data": {"name": "changed", "background": BG}})
        assert background.status_code == 400, background.text
        assert read_rows(runtime.settings.database_path) == before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.ActivityRewardCosmetic).count() == session.query(m.NameCardPreference).count() == 0


def test_natural_claim_is_atomic_across_concurrent_retries_and_expands_only_fixed_pack(cosmetic_runtime):
    runtime = cosmetic_runtime
    token = login(runtime)
    before = runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        with ThreadPoolExecutor(max_workers=3) as workers:
            replies = list(workers.map(lambda _: claim(client, token), range(4)))
        assert all(r.status_code == 200 and r.json() == replies[0].json() for r in replies), [r.text for r in replies]
        after = runtime.sync(token)["user"]
        assert apply(before, replies[0].json()["playerDataDelta"]) == after
        assert claim(client, login(runtime)).json() == replies[0].json()
        assert claim(client, token, key="different-sequence").status_code == 409
    assert {"id": "7001", "type": "TKT_RECRUIT", "count": 20} in replies[0].json()["items"]
    assert {"id": "7002", "type": "TKT_INST_FIN", "count": 20} in replies[0].json()["items"]
    assert all(i["id"] != PACK for i in replies[0].json()["items"])
    assert after["inventory"]["7001"] == before["inventory"].get("7001", 0) + 20
    assert after["inventory"]["7002"] == before["inventory"].get("7002", 0) + 20
    assert all(k not in after["inventory"] for k in (PACK, BG, CARD))
    assert after["background"]["bgs"][BG] == {"unlock": NOW}
    assert after["nameCardStyle"]["skin"]["state"][CARD] == {"unlock": True, "progress": [[1, 1]], "unlockTs": NOW}
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.ActivityRewardCosmetic).count() == 2
        row = session.get(m.ActivityRewardClaim, (1, STATIC, "day:0"))
        assert row.policy == activity_itempacks.POLICY and PACK in row.definition["packs"]


def test_owned_background_and_card_edit_delta_persist_beyond_acquisition_window(cosmetic_runtime):
    runtime = cosmetic_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        obtain(runtime, client, token)
        before = runtime.sync(token)["user"]
        current = before["charRotation"]["current"]
        background = client.post("/charRotation/updatePreset", headers={"secret": token, "seqnum": "background"},
            json={"instId": current, "flag": 2, "data": {"background": BG}})
        assert background.status_code == 200, background.text
        assert apply(before, background.json()["playerDataDelta"]) == runtime.sync(token)["user"]
        before = runtime.sync(token)["user"]
        changed = edit(client, token, flag=7,
                       content={"skinId": CARD, "component": MODULES, "misc": {"showDetail": False, "showBirthday": True}})
        assert changed.status_code == 200, changed.text
        after = runtime.sync(token)["user"]
        assert apply(before, changed.json()["playerDataDelta"]) == after
        assert after["background"]["selected"] == BG
        assert after["nameCardStyle"]["skin"]["selected"] == CARD
        assert after["nameCardStyle"]["componentOrder"] == MODULES
        assert after["nameCardStyle"]["misc"] == {"showDetail": False, "showBirthday": True}
        assert edit(client, token, flag=7,
                    content={"skinId": CARD, "component": MODULES, "misc": {"showDetail": False, "showBirthday": True}}).json() == changed.json()
        changed_misc = {"misc": {"showDetail": True, "showBirthday": False}}
        assert edit(client, token, flag=4, content=changed_misc).status_code == 409
        # Mutable preferences use session-scoped sequence numbers, like other appearance edits.
        renewed = login(runtime)
        before_relogin_edit = runtime.sync(renewed)["user"]
        reused_seq = edit(client, renewed, flag=4, content=changed_misc)
        assert reused_seq.status_code == 200, reused_seq.text
        assert apply(before_relogin_edit, reused_seq.json()["playerDataDelta"]) == runtime.sync(renewed)["user"]
        clock(runtime, END + 1)
        assert edit(client, token, key="after-close").status_code == 200
        assert runtime.sync(token)["user"]["nameCardStyle"]["skin"]["state"] == after["nameCardStyle"]["skin"]["state"]
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "OtherCosmeticDoctor")
    other = runtime.sync(login(runtime, "OtherCosmeticDoctor"))["user"]
    assert set(other["nameCardStyle"]["skin"]["state"]) == {DEFAULT}
    assert set(other["background"]["bgs"]) == {"bg_default"}


def test_template_bit_edits_target_without_implicitly_selecting_theme(tmp_path):
    def change(tables, rules):
        cosmetic_tables(tables, rules)
        tables["display_meta_table"]["nameCardV2Data"]["skinData"][CARD].update(canChangeTmpl=True, skinTmplCnt=2)

    runtime = build_runtime(tmp_path, change=change)
    try:
        token = login(runtime)
        with TestClient(create_game_app(runtime)) as client:
            obtain(runtime, client, token)
            result = edit(client, token, flag=8, content={"skinId": CARD, "skinTmpl": 1})
            assert result.status_code == 200, result.text
            skin = runtime.sync(token)["user"]["nameCardStyle"]["skin"]
            assert skin["selected"] == DEFAULT and skin["tmpl"][CARD] == 1
    finally:
        runtime.database.close()


@pytest.mark.parametrize("flag,content,status", [
    (0, {}, 422), (16, {}, 422), (True, {}, 422), (2, {"skinId": []}, 422),
    (2, {"unexpected": 1}, 422), (4, {"misc": {"showDetail": 1}}, 422),
    (8, {"skinId": CARD, "skinTmpl": True}, 422), (2, {}, 400),
    (1, {"component": ["module_unknown"]}, 400), (1, {"component": [MODULES[0]] * 2}, 400),
    (4, {}, 400), (8, {"skinId": CARD, "skinTmpl": 1}, 400), (8, {"skinTmpl": 0}, 400),
])
def test_invalid_edits_cannot_change_any_table(cosmetic_runtime, flag, content, status):
    runtime = cosmetic_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        obtain(runtime, client, token)
        before = read_rows(runtime.settings.database_path)
        response = edit(client, token, flag=flag, content=content)
        assert response.status_code == status, response.text
        assert read_rows(runtime.settings.database_path) == before


def test_future_cosmetic_rolls_back_earlier_rewards_and_keeps_eligibility(tmp_path):
    def change(tables, rules):
        cosmetic_tables(tables, rules)
        tables["display_meta_table"]["nameCardV2Data"]["skinData"][CARD]["skinStartTime"] = NOW + 1

    runtime = build_runtime(tmp_path, change=change)
    try:
        token = login(runtime)
        runtime.sync(token)
        before = read_rows(runtime.settings.database_path)
        with TestClient(create_game_app(runtime)) as client:
            assert claim(client, token).status_code == 409
        assert read_rows(runtime.settings.database_path) == before
    finally:
        runtime.database.close()


def test_receipt_failure_rolls_back_cosmetic_pack_and_wallet_together(cosmetic_runtime):
    runtime = cosmetic_runtime
    token = login(runtime)
    runtime.sync(token)
    before = read_rows(runtime.settings.database_path)

    def reject(mapper, connection, target):
        raise RuntimeError("cosmetic receipt fault")

    event.listen(m.Receipt, "before_insert", reject)
    try:
        with TestClient(create_game_app(runtime)) as client, pytest.raises(RuntimeError, match="cosmetic receipt fault"):
            claim(client, token)
    finally:
        event.remove(m.Receipt, "before_insert", reject)
    assert read_rows(runtime.settings.database_path) == before


@pytest.mark.parametrize("damage,status", [
    ("missing", 503), ("wrong-pack", 503), ("unknown-item", 503),
    ("boolean-count", 503), ("negative-count", 503), ("nested-pack", 501),
    ("overflow", 400),
])
def test_invalid_fixed_pack_cannot_consume_claim_or_partially_credit(tmp_path, damage, status):
    def change(tables, rules):
        cosmetic_tables(tables, rules)
        row = tables["item_table"]["itemPackInfos"][PACK]
        if damage == "missing":
            tables["item_table"]["itemPackInfos"] = {}
        elif damage == "wrong-pack":
            row["packId"] = "unknown"
        elif damage == "unknown-item":
            row["content"][0]["id"] = "missing"
        elif damage == "boolean-count":
            row["content"][0]["count"] = True
        elif damage == "negative-count":
            row["content"][0]["count"] = -1
        elif damage == "nested-pack":
            row["content"][0] = {"id": PACK, "type": "ITEM_PACK", "count": 1}
        else:
            row["content"][0]["count"] = 2_000_000_000

    runtime = build_runtime(tmp_path, change=change)
    try:
        token = login(runtime)
        runtime.sync(token)
        before = read_rows(runtime.settings.database_path)
        with TestClient(create_game_app(runtime)) as client:
            response = claim(client, token)
            assert response.status_code == status, response.text
        assert read_rows(runtime.settings.database_path) == before
    finally:
        runtime.database.close()


@pytest.mark.parametrize("at,status", [(NOW - 1, 409), (NOW, 200), (END - 1, 200), (END, 409)])
def test_cosmetic_claim_respects_actual_acquisition_window(cosmetic_runtime, at, status):
    runtime = cosmetic_runtime
    token = login(runtime)
    clock(runtime, at)
    runtime.sync(token)
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        response = claim(client, token)
        assert response.status_code == status, response.text
    if status != 200:
        assert read_rows(runtime.settings.database_path) == before


@pytest.mark.parametrize("damage", ["source", "definition", "claim-catalog", "time", "claim-fk", "preference",
                                   "template-bool", "module", "misc", "preset-background", "source-table", "preference-table"])
def test_corrupt_sources_and_preferences_reject_startup_without_writing(cosmetic_runtime, damage):
    runtime = cosmetic_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        obtain(runtime, client, token)
        assert edit(client, token).status_code == 200
    runtime.database.close()
    sql = {
        "source": "DELETE FROM activity_reward_cosmetics",
        "definition": "UPDATE activity_reward_cosmetics SET definition='{}'",
        "claim-catalog": "UPDATE activity_reward_claims SET definition='{}' WHERE activity_type='CHECKIN_ONLY'",
        "time": "UPDATE activity_reward_cosmetics SET obtained_at=obtained_at+1",
        "claim-fk": "DELETE FROM activity_reward_claims WHERE activity_type='CHECKIN_ONLY'",
        "preference": "UPDATE name_card_preferences SET selected='unowned'",
        "template-bool": f"UPDATE name_card_preferences SET templates='{{\"{CARD}\":true}}'",
        "module": "UPDATE name_card_preferences SET component_order='[\"unknown\"]'",
        "misc": "UPDATE name_card_preferences SET misc='{}'",
        "preset-background": "UPDATE home_presets SET background='unowned'",
        "source-table": "DROP TABLE activity_reward_cosmetics",
        "preference-table": "DROP TABLE name_card_preferences",
    }[damage]
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute(sql)
    before = read_rows(runtime.settings.database_path)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    assert read_rows(runtime.settings.database_path) == before


def test_0051_raw_pack_claim_remains_unchanged_and_new_claim_expands(tmp_path):
    def change(tables, rules):
        cosmetic_tables(tables, rules)
        tables["activity_table"]["activity"]["CHECKIN_ONLY"][STATIC]["checkInList"]["0"]["itemList"] = [
            {"id": PACK, "type": "ITEM_PACK", "count": 1}]

    runtime = build_runtime(tmp_path, change=change)
    token = login(runtime)
    with patch.object(activity_itempacks, "bindings", return_value={}):
        with TestClient(create_game_app(runtime)) as client:
            obtain(runtime, client, token)
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("DROP TABLE name_card_preferences")
        db.execute("DROP TABLE activity_reward_cosmetics")
        db.execute("UPDATE alembic_version SET version_num=?", (ACTIVITY_CHECKIN_REVISION,))
    before = read_rows(runtime.settings.database_path)
    upgraded = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        after = read_rows(runtime.settings.database_path)
        assert set(after) - set(before) == activity_cosmetics.TABLES
        assert all(after[k] == [] for k in activity_cosmetics.TABLES)
        assert all(after[k] == v for k, v in before.items() if k != "alembic_version")
        assert after["alembic_version"] == [(REVISION,)]
        assert upgraded.sync(token)["user"]["inventory"][PACK] == 1
        with upgraded.database.transaction() as session:
            accounts.create_account(session, upgraded.data, "NewPolicyDoctor")
        second = login(upgraded, "NewPolicyDoctor")
        with TestClient(create_game_app(upgraded)) as client:
            obtain(upgraded, client, second)
        user = upgraded.sync(second)["user"]
        assert PACK not in user["inventory"] and user["inventory"]["7001"] == user["inventory"]["7002"] == 10
        with upgraded.database.transaction(write=False) as session:
            assert session.get(m.ActivityRewardClaim, (1, STATIC, "day:0")).policy != activity_itempacks.POLICY
            assert session.get(m.ActivityRewardClaim, (2, STATIC, "day:0")).policy == activity_itempacks.POLICY
    finally:
        upgraded.database.close()


def test_cold_and_new_directory_restore_keep_owned_display_and_edits(cosmetic_runtime, tmp_path):
    runtime = cosmetic_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        obtain(runtime, client, token)
        assert edit(client, token).status_code == 200
    expected_user, expected_rows = runtime.sync(token)["user"], read_rows(runtime.settings.database_path)
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        assert cold.sync(token)["user"] == expected_user
        assert read_rows(runtime.settings.database_path) == expected_rows
    finally:
        cold.database.close()
    restored = tmp_path / "fresh-cosmetic-restore"
    shutil.copytree(runtime.settings.data_dir, restored, ignore=shutil.ignore_patterns("*.sqlite3", "*.sqlite3-*"))
    with sqlite3.connect(runtime.settings.database_path.resolve().as_uri() + "?mode=ro", uri=True) as original:
        with sqlite3.connect(restored / "terralocal.sqlite3") as destination:
            original.backup(destination)
    accepted = accepted_snapshot(restored / "cache" / IDENTITY, runtime.qa_accepted.reference)
    fresh = Runtime(Settings(data_dir=restored, gamedata_hash=IDENTITY, tls=False), accepted_snapshot=accepted)
    try:
        assert fresh.sync(token)["user"] == expected_user
        assert read_rows(fresh.settings.database_path) == expected_rows
    finally:
        fresh.database.close()
