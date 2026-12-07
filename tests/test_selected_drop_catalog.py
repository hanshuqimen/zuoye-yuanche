"""Source selection and observed rewards on explicitly synthetic archive data."""

import copy
import json
import sys

import pytest
import test_retro_wallet as archive_support
from fastapi.testclient import TestClient
from test_drops import catalog, sources
from test_drops import drop_runtime as drop_runtime
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, body
from test_native_replay import load, save
from test_retro_wallet import rows

from terralocal.cli import main
from terralocal.server.gamedata import battle_rules as profile
from terralocal.server.gamedata.drops import DefinitionDropCatalog, DropCatalog, read_catalog, write_catalog
from terralocal.server.gamedata.penguin import compile_penguin
from terralocal.server.gamedata.repository import canonical
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m


def test_base_v2_binds_source_without_changing_existing_v1_rules(drop_runtime):
    rt = drop_runtime
    old = catalog(rt)
    held = copy.deepcopy(old.model_dump())
    v1 = old.rules(rt.data)
    selected, _ = compile_penguin(*sources(rt.settings.data_dir / "download"), rt.data, at=1_800_000_000)
    assert isinstance(selected, DefinitionDropCatalog)
    rules = selected.rules(rt.data)
    assert rules["test_1"]["stage_source"] == "stage_table"
    assert {k: v for k, v in rules["test_1"].items()
            if k not in {"kind", "policy_version", "stage_source", "stage_hash", "source_stage_id"}} == {
                k: v for k, v in v1["test_1"].items() if k not in {"kind", "policy_version"}}
    write_catalog(selected, rt.settings.data_dir)
    assert read_catalog(rt.settings.data_dir / "drop_rules.json", rt.data).model_dump() == selected.model_dump()
    assert old.model_dump() == held and old.rules(rt.data) == v1
    assert type(DropCatalog.model_validate(held)) is DropCatalog


@pytest.fixture
def archive(tmp_path, monkeypatch):
    tables = archive_support.fixture_tables()
    for sid, row in tables["stage_table"]["stages"].items():
        row.update(code="SYN-" + sid, apCost=8, canBattleReplay=False)
    for sid, row in tables["retro_table"]["stageList"].items():
        row.update(code="SYN-" + sid, apCost=7, apFailReturn=7,
                   stageDropInfo={"displayDetailRewards": [{"id": "material", "dropType": "NORMAL"}],
                                  "firstPassRewards": [], "firstCompleteRewards": []})
    monkeypatch.setattr(archive_support, "fixture_tables", lambda: copy.deepcopy(tables))
    rt, secret = archive_support.create_runtime(tmp_path)
    monkeypatch.setattr(profile, "VERSION", rt.data.manifest["version"])
    monkeypatch.setattr(profile, "STAGE_HASH", rt.data.manifest["tables"]["stage_table"])
    monkeypatch.setattr(profile, "CONSTANTS_HASH", rt.data.manifest["tables"]["gamedata_const"])
    public = [{"stageId": "independent-public-archive-id", "stageType": "ACTIVITY", "apCost": 7,
               "zoneId": "archive_zone", "code": "SYN-test_1", "existence": {"CN": {"exist": True}},
               "dropInfos": [{"itemId": "material", "bounds": {"lower": 3, "upper": 3}}]}]
    patterns = {"pattern_matrix": [{"stageId": public[0]["stageId"], "start": 30_000, "end": None,
                                   "times": 4, "quantity": 4,
                                   "pattern": {"drops": [{"itemId": "material", "quantity": 3}]}}]}
    paths = tmp_path / "public-patterns.json", tmp_path / "public-stages.json"
    def compile_case():
        for path, value in zip(paths, (patterns, public), strict=True):
            path.write_bytes(canonical(value))
        return compile_penguin(*paths, rt.data, at=archive_support.AT)[0]
    yield rt, secret, public, patterns, compile_case
    rt.database.close()


@pytest.mark.parametrize("fault", ["zone", "code", "ambiguous", "interval", "closed", "profile"])
def test_archive_statistics_require_exact_location_window_and_profile(archive, monkeypatch, fault):
    _, _, public, patterns, compile_case = archive
    if fault in {"zone", "code"}:
        public[0]["zoneId" if fault == "zone" else "code"] = "different"
    elif fault == "ambiguous":
        public.append({**public[0], "stageId": "second-public-id"})
    elif fault == "interval":
        patterns["pattern_matrix"][0]["start"] += 1
    elif fault == "closed":
        patterns["pattern_matrix"][0]["end"] = 40_000
    else:
        monkeypatch.setattr(profile, "STAGE_HASH", "unrecognized")
    with pytest.raises(ValueError, match="没有与 GameData 匹配"):
        compile_case()


@pytest.mark.parametrize("fault", ["missing", "extra", "unknown", "base"])
def test_catalog_admission_rejects_incomplete_or_wrong_definition_sources(archive, fault):
    rt, _, _, _, compile_case = archive
    raw = compile_case().model_dump()
    if fault == "missing":
        raw["stage_sources"].clear()
    elif fault == "extra":
        raw["stage_sources"]["extra"] = "retro_table"
    elif fault == "unknown":
        raw["stage_sources"]["test_1"] = "unknown"
    else:
        raw["stage_sources"]["test_1"] = "stage_table"
    with pytest.raises(ValueError):
        DefinitionDropCatalog.model_validate(raw).validate_data(rt.data)


@pytest.mark.parametrize("fault", ["legacy", "base", "hash", "data"])
def test_wrong_drop_source_rejects_before_cost_or_recovery(archive, fault):
    rt, secret, _, _, compile_case = archive
    policy = compile_case()
    rt.drop_rules = policy.rules(rt.data)
    good = copy.deepcopy(rt.drop_rules)
    with TestClient(create_game_app(rt)) as client:
        archive_support.post(rt, client, secret, archive_support.RETRO_ID, "unlock")
        command = {**body(), "isRetro": True}
        assert begin(client, secret, command, "active").status_code == 200
        rule = rt.drop_rules["test_1"]
        if fault == "legacy":
            rule["kind"] = "versioned-drops-v1"
        else:
            rule[{"base": "stage_source", "hash": "stage_hash", "data": "gamedata_hash"}[fault]] = "wrong"
        held = rows(rt.database.path)
        rejected = begin(client, secret, command, "bad")
        assert rejected.status_code == 503 and "DROP_STAGE_CHANGED" in rejected.text
        assert rows(rt.database.path) == held
        rt.drop_rules = good


def test_archive_success_uses_observed_rewards_and_frozen_replay_definition(archive):
    rt, secret, _, _, compile_case = archive
    policy = compile_case()
    assert policy.stage_sources == {"test_1": "retro_table"}
    assert policy.source_stage_ids == {"test_1": "independent-public-archive-id"}
    write_catalog(policy, rt.settings.data_dir)
    rt.drop_rules = read_catalog(rt.settings.data_dir / "drop_rules.json", rt.data).rules(rt.data)
    with TestClient(create_game_app(rt)) as client:
        archive_support.post(rt, client, secret, archive_support.RETRO_ID, "unlock")
        before = rt.sync(secret)["user"]
        started = begin(client, secret, {**body(), "isRetro": True})
        assert started.status_code == 200, started.text
        ident = started.json()["battleId"]
        with rt.database.transaction(write=False) as session:
            login_time = session.get(m.BattleSession, ident).native_context["login_time"]
        result = complete(client, secret, encoded(ident, login_time=login_time, state=3))
        assert result.status_code == 200, result.text
        user = rt.sync(secret)["user"]
        assert user["inventory"].get("material", 0) == before["inventory"].get("material", 0) + 3
        assert user["status"]["ap"] == before["status"]["ap"] - 7
        assert user["dungeon"]["stages"]["test_1"]["state"] == 3
        assert save(client, secret, ident).status_code == 200
        assert load(client, secret).status_code == 200


def test_cli_selected_catalog_exposes_verified_binding_without_touching_save(archive, monkeypatch, capsys):
    rt, _, _, _, compile_case = archive
    value = compile_case()
    path = rt.settings.data_dir / "selected.json"
    path.write_bytes(canonical(value.model_dump()))
    held = rows(rt.database.path)
    prefix = ["terralocal", "--data-dir", str(rt.settings.data_dir), "drops"]
    monkeypatch.setattr(sys, "argv", [*prefix, "import", str(path)])
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["stage_sources"] == {"stage_table": 0, "retro_table": 1}
    monkeypatch.setattr(sys, "argv", [*prefix, "show", "test_1"])
    assert main() == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["binding"]["stage_source"] == "retro_table"
    assert shown["binding"]["stage_hash"] == rt.data.retro.stages["test_1"].sha256
    assert shown["binding"]["source_stage_id"] == "independent-public-archive-id"
    assert rows(rt.database.path) == held
