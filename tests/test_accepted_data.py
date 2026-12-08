"""Accepted-copy loading checks. All identities below are synthetic QA labels."""

import copy
import json
import os

import pytest
from conftest import miniature
from test_retro_stage_catalog import tables as retro_tables

from terralocal.config import Settings
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata import repository
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.repository import REQUIRED, ROOTS, GameData
from terralocal.server.gamedata.retro import RetroCatalog
from terralocal.server.gamedata.stage_selection import StageCatalog
from terralocal.server.gamedata.table_identity import TableIdentity, encoded
from terralocal.server.services.runtime import Runtime

IDENTITY = "a" * 64


def prepare_pair(tmp_path, *, archive=False, change=None):
    tables = (retro_tables() if archive else miniature())
    allowed = REQUIRED | ({"retro_table", "activity_table"} if archive else set())
    tables = {name: value for name, value in tables.items() if name in allowed}
    if change:
        change(tables)
    manifest = {"schema": 1, "adapter": "cn-json-v1", "version": "owned-synthetic-qa",
                "hash": IDENTITY, "source": "Owned QA copies; identities not computed", "client_verified": False,
                "tables": {name: f"{index:064x}" for index, name in enumerate(tables, 1)},
                "counts": {name: len(table[ROOTS[name]] if name in ROOTS else table) for name, table in tables.items()}}
    directory, reference = tmp_path / "data/cache" / IDENTITY, tmp_path / "accepted" / IDENTITY
    for folder in (directory, reference):
        folder.mkdir(parents=True)
        for name, table in {"manifest": manifest, **tables}.items():
            (folder / (name + ".json")).write_bytes(json.dumps(table, ensure_ascii=False).encode())
    return directory, reference, tables


def snapshot(directory, reference):
    return AcceptedDataSnapshot(directory, reference, expected_hash=IDENTITY)


def forbid_digest(*args, **kwargs):
    raise AssertionError("Checksum entry must not run for accepted-copy loading")


def test_direct_copy_loading_does_not_call_checksum_entry_and_returns_independent_tables(tmp_path, monkeypatch):
    directory, reference, tables = prepare_pair(tmp_path)
    accepted = snapshot(directory, reference)
    monkeypatch.setattr(repository, "fingerprint", forbid_digest)
    data = GameData(directory, expected_hash=IDENTITY, accepted_snapshot=accepted)
    data.verify()
    assert data.stage("test_1") == tables["stage_table"]["stages"]["test_1"]
    assert data.select_stage("test_1", 1_800_000_000).data == data.stage("test_1")
    mutable = accepted.table("stage_table")
    mutable["stages"]["test_1"]["apCost"] = 99
    assert data.stage("test_1")["apCost"] == 6
    assert accepted.table("stage_table")["stages"]["test_1"]["apCost"] == 6
    with pytest.raises(ValueError, match="内存表内容"):
        accepted.identity("stage_table", mutable)
    with pytest.raises(DomainError, match="缺少"):
        data.table("unknown")


def test_legacy_default_still_reaches_its_checksum_gate(tmp_path, monkeypatch):
    directory, _, _ = prepare_pair(tmp_path)
    monkeypatch.setattr(repository, "fingerprint", forbid_digest)
    with pytest.raises(AssertionError, match="Checksum entry"):
        GameData(directory, expected_hash=IDENTITY)


@pytest.mark.parametrize("target", ["directory", "reference", "both", "manifest"])
def test_later_content_changes_are_rejected_even_when_both_copies_match(tmp_path, target):
    directory, reference, _ = prepare_pair(tmp_path)
    accepted = snapshot(directory, reference)
    data = GameData(directory, expected_hash=IDENTITY, accepted_snapshot=accepted)
    data.verify()
    folders = [directory, reference] if target in {"both", "manifest"} else [directory if target == "directory" else reference]
    for folder in folders:
        path = folder / ("manifest.json" if target == "manifest" else "stage_table.json")
        # Whitespace is also an exact-copy change, even with identical JSON values.
        path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="加载后改变"):
        data.verify()


@pytest.mark.parametrize("file", ["manifest.json", "stage_table.json", "skill_table.json"])
def test_initial_byte_mismatch_is_rejected(tmp_path, file):
    directory, reference, _ = prepare_pair(tmp_path)
    path = directory / file
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="字节不同"):
        snapshot(directory, reference)


@pytest.mark.parametrize("name", ["manifest", "stage_table"])
def test_same_directory_or_same_file_is_not_an_independent_reference(tmp_path, name):
    directory, reference, _ = prepare_pair(tmp_path)
    with pytest.raises(ValueError, match="不能与待加载目录相同"):
        snapshot(directory, directory)
    target = directory / (name + ".json")
    # Move only this owned temporary file aside, retaining the original bytes.
    target.rename(directory / (name + "-before-link.json"))
    os.link(reference / (name + ".json"), target)
    with pytest.raises(ValueError, match="不能为同一文件"):
        snapshot(directory, reference)


@pytest.mark.parametrize("location", ["directory", "reference"])
def test_missing_declared_table_is_rejected(tmp_path, location):
    directory, reference, _ = prepare_pair(tmp_path)
    folder = directory if location == "directory" else reference
    # Preserve the failed artifact instead of deleting it.
    (folder / "stage_table.json").rename(folder / "stage_table-missing.json")
    with pytest.raises(ValueError, match="普通文件"):
        snapshot(directory, reference)


@pytest.mark.parametrize("field,value", [("schema", True), ("adapter", "unknown"), ("hash", "invalid"),
                                          ("version", ""), ("tables", []), ("counts", {}),
                                          ("source", None), ("client_verified", 1)])
def test_equal_copies_do_not_bypass_manifest_shape_checks(tmp_path, field, value):
    directory, reference, _ = prepare_pair(tmp_path)
    manifest = json.loads((directory / "manifest.json").read_bytes())
    manifest[field] = value
    for folder in (directory, reference):
        (folder / "manifest.json").write_bytes(json.dumps(manifest).encode())
    with pytest.raises(ValueError):
        snapshot(directory, reference)


@pytest.mark.parametrize("fault", ["skill", "prerequisite", "initial_operator", "count"])
def test_equal_copies_still_require_all_structural_references_and_counts(tmp_path, fault, monkeypatch):
    def corrupt(tables):
        if fault == "skill":
            tables["character_table"]["char_synthetic"]["skills"][0]["skillId"] = "unknown"
        elif fault == "prerequisite":
            tables["stage_table"]["stages"]["test_1"]["unlockCondition"] = [{"stageId": "unknown", "completeState": 3}]
        elif fault == "initial_operator":
            tables["gamedata_const"]["initCharIdList"] = ["char_unknown"]
    directory, reference, _ = prepare_pair(tmp_path, change=corrupt)
    if fault == "count":
        for folder in (directory, reference):
            manifest = json.loads((folder / "manifest.json").read_bytes())
            manifest["counts"]["stage_table"] += 1
            (folder / "manifest.json").write_bytes(json.dumps(manifest).encode())
    accepted = snapshot(directory, reference)
    monkeypatch.setattr(repository, "fingerprint", forbid_digest)
    with pytest.raises(ValueError):
        GameData(directory, expected_hash=IDENTITY, accepted_snapshot=accepted).verify()


def test_duplicate_json_fields_are_not_accepted_as_a_trusted_value(tmp_path):
    directory, reference, _ = prepare_pair(tmp_path)
    for folder in (directory, reference):
        (folder / "skill_table.json").write_bytes(b'{"skill": {}, "skill": {}}')
    accepted = snapshot(directory, reference)
    with pytest.raises(ValueError, match="重复JSON"):
        GameData(directory, expected_hash=IDENTITY, accepted_snapshot=accepted).verify()


def test_equal_nonfinite_json_is_not_accepted(tmp_path):
    directory, reference, _ = prepare_pair(tmp_path)
    for folder in (directory, reference):
        (folder / "skill_table.json").write_bytes(b'{"skill": NaN}')
    accepted = snapshot(directory, reference)
    with pytest.raises(ValueError, match="非有限"):
        GameData(directory, expected_hash=IDENTITY, accepted_snapshot=accepted).verify()


@pytest.mark.parametrize("fault", ["identity", "directory", "snapshot_type"])
def test_snapshot_configuration_cannot_be_silently_rebound(tmp_path, fault):
    directory, reference, _ = prepare_pair(tmp_path)
    accepted = snapshot(directory, reference)
    with pytest.raises(ValueError, match="配置不匹配"):
        GameData(reference if fault == "directory" else directory,
                 expected_hash="b" * 64 if fault == "identity" else IDENTITY,
                 accepted_snapshot=object() if fault == "snapshot_type" else accepted)


def test_full_archive_validation_and_stage_selection_use_direct_table_binding(tmp_path, monkeypatch):
    directory, reference, tables = prepare_pair(tmp_path, archive=True)
    accepted = snapshot(directory, reference)
    monkeypatch.setattr(repository.hashlib, "sha256", forbid_digest)
    data = GameData(directory, expected_hash=IDENTITY, accepted_snapshot=accepted)
    data.verify()
    assert data.retro.base_table_hash == data.manifest["tables"]["stage_table"]
    stage = data.select_stage("test_1", 1_800_000_000)
    assert stage.source == "retro_table"
    assert stage.data == tables["retro_table"]["stageList"]["test_1"]
    changed = copy.deepcopy(tables["stage_table"])
    changed["stages"]["test_1"]["apCost"] += 1
    identity = accepted.identity("stage_table", tables["stage_table"])
    with pytest.raises(ValueError, match="完整内容不同"):
        StageCatalog(changed, data.retro, base_identity=identity)
    with pytest.raises(ValueError, match="完整内容不同"):
        RetroCatalog(tables["retro_table"], changed, tables["activity_table"], base_identity=identity)


def test_runtime_uses_verified_copies_and_rejects_changed_data_before_database_creation(tmp_path, monkeypatch):
    directory, reference, _ = prepare_pair(tmp_path)
    accepted = snapshot(directory, reference)
    monkeypatch.setattr(repository, "fingerprint", forbid_digest)
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=IDENTITY, tls=False)
    runtime = Runtime(settings, accepted_snapshot=accepted)
    assert runtime.require_data().stage("test_1")["apCost"] == 6
    runtime.database.close()
    # A new independent QA save, sharing only the immutable reference inputs.
    changed_dir = tmp_path / "changed/data/cache" / IDENTITY
    changed_dir.mkdir(parents=True)
    for path in directory.iterdir():
        if path.is_file():
            (changed_dir / path.name).write_bytes(path.read_bytes())
    new_snapshot = snapshot(changed_dir, reference)
    (changed_dir / "stage_table.json").write_bytes(b"{}")
    changed_settings = Settings(data_dir=tmp_path / "changed/data", gamedata_hash=IDENTITY, tls=False)
    with pytest.raises(ValueError, match="加载后改变"):
        Runtime(changed_settings, accepted_snapshot=new_snapshot)
    assert not changed_settings.database_path.exists()


def test_table_identity_binds_content_and_table_name_without_calculating_a_digest():
    identity = TableIdentity("stage_table", "1" * 64, encoded({"stages": {}}))
    assert identity.require("stage_table", {"stages": {}}) == "1" * 64
    with pytest.raises(ValueError, match="完整内容不同"):
        identity.require("item_table", {"stages": {}})
    with pytest.raises(ValueError, match="完整内容不同"):
        identity.require("stage_table", {"stages": {"changed": {}}})


@pytest.mark.parametrize("fault", [None, "version", "extra_table", "changed_table"])
def test_complete_snapshot_identity_requires_exact_version_table_set_and_values(tmp_path, fault, monkeypatch):
    directory, reference, tables = prepare_pair(tmp_path)
    accepted = snapshot(directory, reference)
    monkeypatch.setattr(repository, "fingerprint", forbid_digest)
    version = "different" if fault == "version" else "owned-synthetic-qa"
    if fault == "extra_table":
        tables["unknown"] = {}
    elif fault == "changed_table":
        tables["stage_table"]["stages"]["test_1"]["apCost"] += 1
    if fault is None:
        assert accepted.require_tables(tables, version=version) == IDENTITY
    else:
        with pytest.raises(ValueError, match="已验副本"):
            accepted.require_tables(tables, version=version)


@pytest.mark.parametrize("factory", [StageCatalog, RetroCatalog])
def test_base_identity_cannot_be_a_success_shaped_duck_type(factory):
    class Untrusted:
        def require(self, *args):
            return "1" * 64
    with pytest.raises(ValueError, match="明确的已验内容身份"):
        if factory is StageCatalog:
            factory({"stages": {}}, base_identity=Untrusted())
        else:
            factory({}, {}, {}, base_identity=Untrusted())
