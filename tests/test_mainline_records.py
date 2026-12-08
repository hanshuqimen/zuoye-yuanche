"""Owned notebook fixtures. IDs/identities and eligibility are synthetic QA."""

import copy
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_accepted_data import IDENTITY, prepare_pair, snapshot

from terralocal.config import Settings
from terralocal.server.domain import accounts
from terralocal.server.domain.context import Context
from terralocal.server.gamedata.mainline_records import MainlineRecordCatalog
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import MAINLINE_RECORD_REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime, StartupInputs


def notebook_tables(tables):
    stages = tables["stage_table"]["stages"]
    prototype = copy.deepcopy(stages["test_1"])
    definitions = [
        ("record_easy", "EASY", [{"id": "material", "type": "MATERIAL", "count": 2}]),
        ("record_normal", "NORMAL", [{"id": "furn_synthetic", "type": "FURN", "count": 1},
            {"id": "char_extra", "type": "CHAR", "count": 1},
            {"id": "avatar_synthetic", "type": "PLAYER_AVATAR", "count": 1}]),
        ("record_predefined", "NORMAL", [{"id": "4001", "type": "GOLD", "count": 7}]),
        ("record_mission", "TOUGH", [{"id": "material", "type": "MATERIAL", "count": 3}]),
        ("record_limited", "NORMAL", [{"id": "permit", "type": "LIMITED_BUFF", "count": 1}]),
    ]
    records, ids = [], []
    for ident, diff, rewards in definitions:
        stages[ident] = {**prototype, "stageId": ident, "zoneId": "zone_synthetic",
                        "stageType": "MAIN", "difficulty": "NORMAL", "diffGroup": diff}
        views = [{"bindStageId": ident, "stageDiff": diff, "stageDiff1": diff, "recordReward": rewards}]
        if ident == "record_predefined":
            views = [{"bindStageId": ident, "stageDiff": d, "stageDiff1": "PREDEFINED",
                      "recordReward": rewards if d == "NORMAL" else None} for d in ("EASY", "NORMAL", "TOUGH")]
        records.append({"recordId": "note_" + ident, "zoneId": "zone_synthetic",
                        "preRecordId": records[-1]["recordId"] if records else None, "rewards": views})
        ids.append(ident)
    tables["zone_table"] = {"zones": {"zone_synthetic": {"type": "MAINLINE"}},
        "mainlineAdditionInfo": {"zone_synthetic": {"zoneId": "zone_synthetic", "zoneOpenTime": -1}},
        "zoneRecordGroupedData": {"zone_synthetic": {"zoneId": "zone_synthetic", "records": records}},
        "zoneRecordRewardData": {"zone_synthetic": ids},
        "zoneMetaData": {"ZoneRecordMissionData": {"record_mission": {
            "recordStageId": "record_mission", "missionId": "mission_synthetic"}}}}
    tables["character_table"]["char_extra"] = copy.deepcopy(tables["character_table"]["char_synthetic"])
    tables["building_data"] = {"customData": {"furnitures": {
        "furn_synthetic": {"name": "Owned QA furniture", "rarity": "TIER_1"}}}}
    tables["display_meta_table"] = {"homeBackgroundData": {"defaultBackgroundId": "bg_default",
        "defaultThemeId": "tm_default", "homeBgDataList": [{"bgId": "bg_default"}],
        "themeList": [{"id": "tm_default"}]}, "playerAvatarData": {"avatarList": [{
        "avatarId": "avatar_synthetic", "avatarStartTs": -1}]}}
    for ident, kind in (("4004", "HGG_SHD"), ("4005", "LGG_SHD"), ("permit", "LIMITED_BUFF")):
        tables["item_table"]["items"][ident] = {"itemId": ident, "itemType": kind, "name": "Owned QA " + ident}


def build_runtime(path, *, change=None):
    def modify(tables):
        notebook_tables(tables)
        if change:
            change(tables)
    directory, reference, tables = prepare_pair(path, change=modify)
    accepted = snapshot(directory, reference)
    runtime = Runtime(Settings(data_dir=directory.parent.parent, gamedata_hash=IDENTITY, tls=False),
                      accepted_snapshot=accepted)
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 1_800_000_000
        accounts.create_account(session, runtime.data, "NotebookDoctor")
    return runtime, accepted, tables


@pytest.fixture
def notebook_runtime(tmp_path):
    runtime, accepted, tables = build_runtime(tmp_path)
    runtime.qa_accepted = accepted
    runtime.qa_tables = tables
    yield runtime
    runtime.database.close()


def login(runtime, name="NotebookDoctor"):
    with runtime.database.transaction() as session:
        return accounts.login(session, runtime.settings, name=name)["secret"]


def eligible(runtime, stages=None, *, stars=2):
    # Explicit QA setup; no native battle or natural qualification claim.
    with runtime.database.transaction() as session:
        for ident in stages or runtime.data.mainline_records.claims:
            session.add(m.StageProgress(account_id=1, stage_id=ident, unlocked=True, stars=stars,
                clear_count=1, start_count=1, first_clear_claimed=False))


def claim(client, token, ids=None, *, key="record-claim"):
    return client.post("/quest/getMainlineRecordRewards", headers={"secret": token, "seqnum": key},
                       json={"stageId": ["record_easy", "record_normal", "record_predefined"] if ids is None else ids})


def test_batch_delta_concurrency_retry_restart_and_sql_backup(notebook_runtime, tmp_path):
    runtime = notebook_runtime
    eligible(runtime)
    token = login(runtime)
    before = runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        with ThreadPoolExecutor(max_workers=6) as pool:
            replies = list(pool.map(lambda _: claim(client, token), range(6)))
        assert all(r.status_code == 200 for r in replies)
        result = replies[0].json()
        assert all(r.json() == result for r in replies)
        assert [r["type"] for r in result["items"]] == ["MATERIAL", "FURN", "CHAR", "PLAYER_AVATAR", "GOLD"]
        assert result["items"][2]["charGet"]["isNew"] is True
        assert all("charGet" in r for r in result["items"])
        after = runtime.sync(token)
        assert apply(before["user"], result["playerDataDelta"]) == after["user"]
        assert after["user"]["mainline"]["record"] == dict.fromkeys(
            ("record_easy", "record_normal", "record_predefined"), 1)
        assert after["user"]["avatar"]["avatar_icon"] == {"avatar_synthetic": {"ts": 1_800_000_000, "src": ""}}
        assert after["user"]["dungeon"] == before["user"]["dungeon"]
        assert after["user"]["status"]["ap"] == before["user"]["status"]["ap"]
        retry = claim(client, token, key="new-sequence")
        assert retry.status_code == 200 and retry.json()["items"] == []
        assert runtime.sync(token)["user"] == after["user"]
        assert claim(client, token, ["record_easy"]).status_code == 409
    backup = runtime.database.backup(tmp_path / "snapshot/claim.sqlite3")
    runtime.database.close()
    restarted = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        assert restarted.sync(token)["user"] == after["user"]
        with TestClient(create_game_app(restarted)) as client:
            assert claim(client, token).json() == result
        with restarted.database.transaction(write=False) as session:
            assert session.query(m.MainlineRecordClaim).count() == 3
            assert session.query(m.MainlineRecordAvatar).count() == 1
            assert session.query(m.Receipt).count() == 2
    finally:
        restarted.database.close()
    restore_settings = runtime.settings.model_copy(update={"data_dir": tmp_path / "restored"})
    restore_settings.data_dir.mkdir()
    # SQL backup restoration is tested separately from the checksum-bearing archive CLI.
    restore_path = restore_settings.database_path
    restore_path.parent.mkdir(parents=True, exist_ok=True)
    restore_path.write_bytes(backup.read_bytes())
    # Reuse the accepted data pair with the source settings and a separate Database directly.
    from terralocal.server.persistence.database import Database
    restored = Database(restore_path)
    try:
        StartupInputs(runtime.settings, restore_path, accepted_snapshot=runtime.qa_accepted)
        restored.initialize()
        with restored.transaction(write=False) as session:
            assert session.query(m.MainlineRecordClaim).count() == 3
            assert session.query(m.MainlineRecordAvatar).count() == 1
    finally:
        restored.close()


@pytest.mark.parametrize("ids,status,code", [([], 422, None), ([True], 422, None),
    (["record_easy"] * 129, 422, None), (["record_easy", "record_easy"], 400, "INVALID_MAINLINE_RECORD_IDS"),
    (["record_easy", "test_1"], 404, "UNKNOWN_MAINLINE_RECORD"),
    (["record_easy", "record_mission"], 501, "MAINLINE_RECORD_MISSION_UNSUPPORTED"),
    (["record_easy", "record_limited"], 501, "MAINLINE_RECORD_REWARD_UNSUPPORTED")])
def test_invalid_batch_is_atomic(notebook_runtime, ids, status, code):
    runtime = notebook_runtime
    eligible(runtime)
    token = login(runtime)
    before = runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        result = claim(client, token, ids)
        assert result.status_code == status
        if code:
            assert result.json()["error"]["code"] == code
    assert runtime.sync(token) == before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.MainlineRecordClaim).count() == session.query(m.Receipt).count() == 0


def test_no_clear_or_other_account_cannot_borrow_progress(notebook_runtime):
    runtime = notebook_runtime
    eligible(runtime, ["record_easy"])
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "OtherDoctor")
    token, other = login(runtime), login(runtime, "OtherDoctor")
    before = runtime.sync(other)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, other, ["record_easy"]).status_code == 409
        assert claim(client, token, ["record_easy", "record_normal"]).status_code == 409
        assert claim(client, token, ["record_easy"]).status_code == 200
    assert runtime.sync(other) == before


def test_overflow_rolls_back_prior_character_avatar_furniture_and_claims(notebook_runtime):
    runtime = notebook_runtime
    eligible(runtime)
    with runtime.database.transaction() as session:
        Context(session, runtime.data, 1).change_item("material", 2_000_000_000)
    token = login(runtime)
    before = runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        result = claim(client, token, ["record_normal", "record_easy"])
        assert result.status_code == 400 and result.json()["error"]["code"] == "INVENTORY_LIMIT"
    assert runtime.sync(token) == before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.MainlineRecordClaim).count() == session.query(m.MainlineRecordAvatar).count() == 0
        assert session.query(m.Operator).filter_by(char_id="char_extra").count() == 0


def test_receipt_insert_failure_rolls_back_entire_award(notebook_runtime):
    runtime = notebook_runtime
    eligible(runtime)
    token = login(runtime)
    before = runtime.sync(token)
    def fail(mapper, connection, target):
        raise ValueError("Owned QA receipt failure")
    event.listen(m.Receipt, "before_insert", fail)
    try:
        with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
            assert claim(client, token).status_code == 500
    finally:
        event.remove(m.Receipt, "before_insert", fail)
    assert runtime.sync(token) == before


def test_record_schema_requires_singular_array_and_strict_fields(notebook_runtime):
    token = login(notebook_runtime)
    with TestClient(create_game_app(notebook_runtime)) as client:
        for body in ({"stageId": "record_easy"}, {"stageIds": ["record_easy"]},
                     {"stageId": ["record_easy"], "items": []}):
            assert client.post("/quest/getMainlineRecordRewards", headers={"secret": token}, json=body).status_code == 422
        assert client.post("/quest/getMainlineRecordRewards", headers={"seqnum": "unauthenticated"},
                           json={"stageId": ["record_easy"]}).status_code == 401


@pytest.mark.parametrize("what", ["chapter", "stage", "avatar"])
def test_specific_open_time_is_checked(tmp_path, what):
    def change(tables):
        if what == "chapter":
            tables["zone_table"]["mainlineAdditionInfo"]["zone_synthetic"]["zoneOpenTime"] = 1_900_000_000
        elif what == "stage":
            tables["stage_table"]["stageValidInfo"] = {"record_normal": {"startTs": 1_900_000_000, "endTs": -1}}
        else:
            tables["display_meta_table"]["playerAvatarData"]["avatarList"][0]["avatarStartTs"] = 1_900_000_000
    runtime, _, _ = build_runtime(tmp_path, change=change)
    try:
        eligible(runtime)
        token = login(runtime)
        before = runtime.sync(token)
        with TestClient(create_game_app(runtime)) as client:
            result = claim(client, token, ["record_normal"])
            assert result.status_code == (503 if what == "stage" else 409)
            if what == "stage":
                assert result.json()["error"]["code"] == "RETRO_DATA_MISSING"
        assert runtime.sync(token) == before
    finally:
        runtime.database.close()


def test_additive_0043_migration_preserves_every_existing_row(notebook_runtime):
    runtime = notebook_runtime
    path = runtime.database.path
    runtime.database.close()
    with sqlite3.connect(path) as db:
        before = {n: list(db.execute(f'SELECT * FROM "{n}"')) for n, in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'") if n not in {
                "mainline_record_claims", "mainline_record_avatars", "alembic_version"}}
        db.execute("DROP TABLE mainline_record_avatars")
        db.execute("DROP TABLE mainline_record_claims")
        db.execute("UPDATE alembic_version SET version_num='0043_retro_accounts'")
    restarted = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    restarted.database.close()
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (MAINLINE_RECORD_REVISION,)
        for name, rows in before.items():
            assert list(db.execute(f'SELECT * FROM "{name}"')) == rows
        assert db.execute("SELECT COUNT(*) FROM mainline_record_claims").fetchone() == (0,)


@pytest.mark.parametrize("damage", ["claims-table", "avatar-table", "claim-policy", "claim-reward", "avatar-source", "avatar-missing"])
def test_damaged_save_is_rejected_before_database_changes(notebook_runtime, damage):
    runtime = notebook_runtime
    eligible(runtime)
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token).status_code == 200
    runtime.database.close()
    path = runtime.database.path
    with sqlite3.connect(path) as db:
        if damage == "claims-table":
            db.execute("DROP TABLE mainline_record_claims")
        elif damage == "avatar-table":
            db.execute("DROP TABLE mainline_record_avatars")
        elif damage == "claim-policy":
            db.execute("UPDATE mainline_record_claims SET policy='unknown'")
        elif damage == "claim-reward":
            db.execute("UPDATE mainline_record_claims SET rewards='[]'")
        elif damage == "avatar-source":
            db.execute("UPDATE mainline_record_avatars SET source_stage_id='record_easy'")
        else:
            db.execute("DELETE FROM mainline_record_avatars")
    before = path.read_bytes()
    with pytest.raises((ValueError, KeyError)):
        Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    assert path.read_bytes() == before


def test_current_revision_still_requires_all_retro_tables(notebook_runtime):
    from terralocal.server.domain.retro import preflight

    runtime = notebook_runtime
    runtime.database.close()
    path = runtime.database.path
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE retro_blocks")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="归档数据库版本缺少必要数据表"):
        preflight(runtime.data, path)
    assert path.read_bytes() == before


def test_missing_claim_catalog_cannot_detach_existing_claims(notebook_runtime):
    from types import SimpleNamespace

    from terralocal.server.domain.mainline_records import preflight

    runtime = notebook_runtime
    eligible(runtime)
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token, ["record_easy"]).status_code == 200
    runtime.database.close()
    path = runtime.database.path
    before = path.read_bytes()
    with pytest.raises(ValueError, match="不能移除奖励目录"):
        preflight(SimpleNamespace(manifest={"tables": {}}), path)
    assert path.read_bytes() == before


@pytest.mark.parametrize("mutation", ["map", "missing-missions", "bad-count", "predefined-paid-twice",
                                    "stage-zone", "stage-environment", "missing-rewards", "bad-predecessor"])
def test_catalog_rejects_ambiguous_or_incomplete_contracts(tmp_path, mutation):
    _, _, tables = prepare_pair(tmp_path, change=notebook_tables)
    zone, stages = tables["zone_table"], tables["stage_table"]["stages"]
    views = zone["zoneRecordGroupedData"]["zone_synthetic"]["records"]
    if mutation == "map":
        zone["zoneRecordRewardData"]["zone_synthetic"].append("record_easy")
    elif mutation == "missing-missions":
        del zone["zoneMetaData"]["ZoneRecordMissionData"]
    elif mutation == "bad-count":
        views[0]["rewards"][0]["recordReward"][0]["count"] = True
    elif mutation == "predefined-paid-twice":
        views[2]["rewards"][0]["recordReward"] = views[2]["rewards"][1]["recordReward"]
    elif mutation == "stage-zone":
        stages["record_easy"]["zoneId"] = "unknown"
    elif mutation == "stage-environment":
        stages["record_easy"]["diffGroup"] = "TOUGH"
    elif mutation == "missing-rewards":
        del views[0]["rewards"][0]["recordReward"]
    else:
        views[0]["preRecordId"] = []
    with pytest.raises(ValueError):
        MainlineRecordCatalog(zone, stages)
