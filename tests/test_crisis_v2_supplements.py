"""Additive source provenance and actual saves on owned accepted-copy fixtures."""

import copy
import json
import sqlite3
from types import SimpleNamespace

import pytest
from crisis_v2_qa import season_info, tables
from fastapi.testclient import TestClient
from test_accepted_data import IDENTITY
from test_activity_login_transactions import read_rows
from test_crisis_v2_claims import fixture_tables
from test_crisis_v2_coin_missions import tables as coin_tables
from test_crisis_v2_native_missions import inventory, send
from test_limited_headhunting_transactions import build_runtime, clock, login

from terralocal.server.domain import crisis_v2_battles, operators
from terralocal.server.domain.context import Context
from terralocal.server.gamedata.crisis_v2_catalog import CLIENT_ELF_SHA256, SERVER_TABLE, CrisisV2Catalog
from terralocal.server.gamedata.crisis_v2_supplements import compile_catalog, read_catalog
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.services.backups import _check_compatibility, _configuration_hashes
from terralocal.server.services.runtime import Runtime
from tools.research.prepare_crisis_v2_supplements import prepare


def data():
    source = tables()
    return SimpleNamespace(manifest={"hash": IDENTITY, "version": source[SERVER_TABLE]["data_version"],
        "tables": dict.fromkeys(source)}, table=source.__getitem__, item=source["item_table"]["items"].__getitem__)


def document(data):
    return {"schema": 1, "data_hash": data.manifest["hash"], "data_version": data.manifest["version"],
        "client_elf_sha256": CLIENT_ELF_SHA256,
        "batches": [{"source": "Owned authored season B", "infos": [season_info("season_b")]}]}


def write_source(runtime, value=None):
    path = runtime.settings.data_dir / "crisis_v2_sources.json"
    path.write_text(json.dumps(document(runtime.data) if value is None else value), encoding="utf8")
    return path


def test_addition_preserves_original_rules_and_limits_predecessor_seasons():
    base = data()
    old = CrisisV2Catalog(base)
    before = copy.deepcopy(base.table(SERVER_TABLE))
    extended = compile_catalog(base, document(base))
    assert extended.current(3001) == "season_b"
    assert extended.info("season_a") == old.info("season_a")
    assert extended.fingerprint != old.fingerprint and len(extended.bindings) == 2
    assert extended.accepts_binding(old.fingerprint, "season_a")
    assert not extended.accepts_binding(old.fingerprint, "season_b")
    assert not extended.accepts_binding("f" * 64) and not extended.accepts_binding(None)
    assert all(extended.rules[key].fingerprint == value.fingerprint for key, value in old.rules.items())
    assert base.table(SERVER_TABLE) == before


@pytest.mark.parametrize("damage", ["schema", "hash", "version", "elf", "empty", "blank-source", "wrapped",
    "overwrite", "unknown", "duplicate", "missing-detail", "extra-field", "bad-reference"])
def test_invalid_source_is_rejected_instead_of_default_season(damage):
    base = data()
    value = document(base)
    batch, info = value["batches"][0], value["batches"][0]["infos"][0]
    if damage == "schema":
        value["schema"] = True
    elif damage == "hash":
        value["data_hash"] = "b" * 64
    elif damage == "version":
        value["data_version"] += "-other"
    elif damage == "elf":
        value["client_elf_sha256"] = "b" * 64
    elif damage == "empty":
        value["batches"] = []
    elif damage == "blank-source":
        batch["source"] = "  "
    elif damage == "wrapped":
        batch["infos"] = [{"info": info}]
    elif damage == "overwrite":
        batch["infos"] = [season_info("season_a")]
    elif damage == "unknown":
        info["seasonId"] = "unknown"
    elif damage == "duplicate":
        batch["infos"].append(copy.deepcopy(info))
    elif damage == "missing-detail":
        info["mapDetailDataMap"] = {}
    elif damage == "extra-field":
        info["playerDataDelta"] = {}
    else:
        info["mapDetailDataMap"]["season_b_p"]["nodeDataMap"]["rune"]["runeId"] = "missing"
    with pytest.raises(ValueError):
        compile_catalog(base, value)


def test_constructor_cannot_register_changed_predecessor():
    base = data()
    old = CrisisV2Catalog(base)
    source = copy.deepcopy(base.table(SERVER_TABLE))
    source["seasons"]["season_a"]["source"] = "Changed existing provenance"
    with pytest.raises(ValueError, match="只能追加"):
        CrisisV2Catalog(base, source=source, predecessor=old)


def test_ordered_batches_preserve_each_proven_predecessor():
    base = data()
    base.table("crisis_v2_table")["seasonInfoDataMap"]["season_c"] = {
        "seasonId": "season_c", "startTs": 5000, "endTs": 5999}
    first = document(base)
    previous = compile_catalog(base, first)
    later = copy.deepcopy(first)
    later["batches"].append({"source": "Owned authored C", "infos": [season_info("season_c")]})
    current = compile_catalog(base, later)
    assert len(current.bindings) == 3 and current.current(5001) == "season_c"
    assert current.accepts_binding(previous.fingerprint, "season_b")
    assert not current.accepts_binding(previous.fingerprint, "season_c")


@pytest.mark.parametrize("raw", [b'{"schema":1,"schema":1}', b'{"schema":NaN}', b'\xff', b'null'])
def test_file_decoder_rejects_duplicate_nonfinite_invalid_and_empty(tmp_path, raw):
    path = tmp_path / "crisis_v2_sources.json"
    path.write_bytes(raw)
    with pytest.raises(ValueError):
        read_catalog(path, data())


def change_tables(result, rules):
    source = fixture_tables()
    result["item_table"]["items"].update(source["item_table"]["items"])
    for name in ("crisis_v2_table", SERVER_TABLE):
        result[name] = source[name]
    result[SERVER_TABLE]["data_version"] = "owned-limited-qa"


@pytest.fixture
def ready(tmp_path):
    runtime = build_runtime(tmp_path, change=change_tables)
    token = login(runtime)
    clock(runtime, 1201)
    runtime.sync(token)
    yield runtime, token
    runtime.database.close()


def reopen(runtime):
    accepted = runtime.qa_accepted
    runtime.database.close()
    current = Runtime(runtime.settings, accepted_snapshot=accepted)
    current.qa_accepted = accepted
    return current


def test_missing_source_still_fails_then_addition_enables_sync_and_get_info(ready):
    runtime, token = ready
    old_binding = runtime.data.crisis_v2.fingerprint
    with runtime.database.transaction() as session:
        row = session.get(m.CrisisV2MapProgress, (1, "season_a", "season_a_p"))
        row.cleared, row.score_total = True, [10, 0, 0, 0, 0, 0]
    clock(runtime, 3001)
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        response = client.post("/account/syncData", json={}, headers={"secret": token})
        assert response.status_code == 503 and response.json()["error"]["code"] == "CRISIS_V2_INFO_MISSING"
    assert read_rows(runtime.settings.database_path) == before
    write_source(runtime)
    current = reopen(runtime)
    try:
        state = current.sync(token)["user"]["crisisV2"]
        assert state["current"] == "season_b" and set(state["seasons"]) == {"season_a", "season_b"}
        assert state["seasons"]["season_a"]["permanent"]["scoreTotal"] == [10, 0, 0, 0, 0, 0]
        assert not state["seasons"]["season_b"]["permanent"]["state"]
        with current.database.transaction(write=False) as session:
            assert session.get(m.CrisisV2Account, 1).catalog_hash == current.data.crisis_v2.fingerprint != old_binding
        with TestClient(create_game_app(current)) as client:
            response = client.post("/crisisV2/getInfo", json={}, headers={"secret": token, "seqnum": "1"})
            assert response.status_code == 200, response.text
            assert response.json()["info"]["seasonId"] == "season_b"
        cold = reopen(current)
        try:
            assert cold.sync(token)["user"]["crisisV2"] == state
        finally:
            cold.database.close()
    finally:
        current.database.close()


def test_old_mission_receipt_replays_after_catalog_addition_without_second_grant(ready):
    runtime, token = ready
    with runtime.database.transaction() as session:
        row = session.get(m.CrisisV2MapProgress, (1, "season_a", "season_a_p"))
        row.cleared = True
        row.rewards = {"treasure": {"state": 1, "progress": 10}}
    with TestClient(create_game_app(runtime)) as client:
        original = send(client, token).raise_for_status().json()
    assert inventory(runtime) == 1
    before = read_rows(runtime.settings.database_path)
    write_source(runtime)
    current = reopen(runtime)
    try:
        assert read_rows(current.settings.database_path) == before
        with TestClient(create_game_app(current)) as client:
            assert send(client, token).json() == original
            reply = send(client, token, key="new-transport").raise_for_status().json()
            assert reply["rewards"] == original["rewards"]
        assert inventory(current) == 1
        with current.database.transaction(write=False) as session:
            assert session.query(m.Receipt).filter(m.Receipt.key.startswith("crisis-v2-native-missions:")).count() == 1
    finally:
        current.database.close()


def test_pending_battle_and_original_receipt_remain_valid(ready):
    runtime, token = ready
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, 1)
        slots = [{"charInstId": ctx.rows(m.Operator)[0].id, "skillIndex": 0}]
        operators.formation(ctx, "1", slots)
    payload = {"map_id": "season_a_p", "squad_id": "1", "slots": slots, "rune_slots": []}
    original = runtime.mutate(token, None, "source-battle", "qa-crisis-v2-start", payload,
        lambda ctx: crisis_v2_battles.start(ctx, **payload))
    before = read_rows(runtime.settings.database_path)
    write_source(runtime)
    current = reopen(runtime)
    try:
        assert read_rows(current.settings.database_path) == before
        result = current.mutate(token, None, "source-battle", "qa-crisis-v2-start", payload,
            lambda ctx: crisis_v2_battles.start(ctx, **payload))
        assert result == original
        with current.database.transaction(write=False) as session:
            assert session.query(m.CrisisV2Battle).count() == 1
    finally:
        current.database.close()


@pytest.mark.parametrize("damage", ["missing", "changed", "orphan-binding"])
def test_missing_or_replaced_supplement_rejects_used_save_before_writes(ready, monkeypatch, damage):
    runtime, token = ready
    path = write_source(runtime)
    current = reopen(runtime)
    clock(current, 3001)
    current.sync(token)
    current.database.close()
    if damage == "missing":
        path.unlink()
    elif damage == "changed":
        value = json.loads(path.read_bytes())
        value["batches"][0]["infos"][0]["seasonConst"]["different"] = 1
        path.write_text(json.dumps(value), encoding="utf8")
    else:
        with sqlite3.connect(runtime.settings.database_path) as connection:
            connection.execute("UPDATE crisis_v2_accounts SET catalog_hash=?", (runtime.data.crisis_v2.fingerprint,))
    before = read_rows(runtime.settings.database_path)
    from terralocal.server.persistence.database import Database

    def fail(*args, **kwargs):
        pytest.fail("Invalid source reached writable database startup")

    monkeypatch.setattr(Database, "initialize", fail)
    with pytest.raises(ValueError, match="绑定|来源"):
        Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    assert read_rows(runtime.settings.database_path) == before


def test_backup_binding_accepts_proven_predecessor_and_rejects_unknown(ready):
    runtime, _ = ready
    old = _configuration_hashes(runtime)
    write_source(runtime)
    current = reopen(runtime)
    try:
        assert _configuration_hashes(current)["crisis_v2_catalog_hash"] != old["crisis_v2_catalog_hash"]
        _check_compatibility(current, old)
        with pytest.raises(ValueError):
            _check_compatibility(current, old | {"crisis_v2_catalog_hash": "f" * 64})
    finally:
        current.database.close()


def test_prepare_tool_writes_only_new_source_and_preserves_database(ready, tmp_path):
    runtime, _ = ready
    before = read_rows(runtime.settings.database_path)
    info = tmp_path / "owned-season.json"
    info.write_text(json.dumps(season_info("season_b")), encoding="utf8")
    output = runtime.settings.data_dir / "crisis_v2_sources.json"
    result = prepare(runtime.data.directory, runtime.qa_accepted.reference, output, [info], "Owned tool source")
    assert not result["activated"] and not result["save_modified"] and not result["file_sha_computed"]
    assert result["seasons"] == ["season_a", "season_b"]
    assert result["accepted_predecessors"] == 1
    assert read_rows(runtime.settings.database_path) == before
    original = output.read_bytes()
    with pytest.raises(ValueError, match="新文件"):
        prepare(runtime.data.directory, runtime.qa_accepted.reference, output, [info], "Repeated tool source")
    assert output.read_bytes() == original


def test_prepare_rejects_invalid_info_without_leaving_output(ready, tmp_path):
    runtime, _ = ready
    info = tmp_path / "wrapped-info.json"
    info.write_text(json.dumps({"info": season_info("season_b")}), encoding="utf8")
    output = tmp_path / "new-info.json"
    before = read_rows(runtime.settings.database_path)
    with pytest.raises(ValueError):
        prepare(runtime.data.directory, runtime.qa_accepted.reference, output, [info], "Invalid tool source")
    assert not output.exists() and read_rows(runtime.settings.database_path) == before


def test_old_coin_claim_keeps_ledger_and_replays_without_second_credit(tmp_path):
    def coin_change(result, rules):
        change_tables(result, rules)
        source = coin_tables()
        result["item_table"]["items"].update(source["item_table"]["items"])
        result[SERVER_TABLE] = source[SERVER_TABLE]
        result[SERVER_TABLE]["data_version"] = "owned-limited-qa"

    runtime = build_runtime(tmp_path, change=coin_change)
    token = login(runtime)
    clock(runtime, 1201)
    runtime.sync(token)
    with runtime.database.transaction() as session:
        row = session.get(m.CrisisV2MapProgress, (1, "season_a", "season_a_p"))
        row.cleared, row.challenges, row.rune_packs = True, {"challenge": 1}, {"bag": 1}
    body = {"mapId": "season_a_p", "missions": [{"id": "bag", "type": 0}, {"id": "challenge", "type": 1}]}
    with TestClient(create_game_app(runtime)) as client:
        original = client.post("/crisisV2/confirmMissions", json=body,
            headers={"secret": token, "seqnum": "coin-old"}).raise_for_status().json()
    assert runtime.sync(token)["user"]["crisisV2"]["shop"]["coin"] == 18
    before = read_rows(runtime.settings.database_path)
    write_source(runtime)
    current = reopen(runtime)
    try:
        assert read_rows(current.settings.database_path) == before
        with TestClient(create_game_app(current)) as client:
            for sequence in ("coin-old", "coin-new"):
                reply = client.post("/crisisV2/confirmMissions", json=body,
                    headers={"secret": token, "seqnum": sequence}).raise_for_status().json()
                assert reply["rewards"] == original["rewards"]
        assert current.sync(token)["user"]["crisisV2"]["shop"]["coin"] == 18
        with current.database.transaction(write=False) as session:
            assert session.query(m.Receipt).filter(m.Receipt.key.startswith("crisis-v2-native-missions:")).count() == 1
    finally:
        current.database.close()
