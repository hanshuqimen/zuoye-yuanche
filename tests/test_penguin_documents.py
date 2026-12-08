"""Pure loaded-data checks; identities and quantities below are synthetic QA."""

import copy
from pathlib import Path

import pytest

from terralocal.server.gamedata import battle_rules as profile
from terralocal.server.gamedata.drops import DefinitionDropCatalog, read_catalog
from terralocal.server.gamedata.penguin import compile_penguin_documents, first_rewards
from terralocal.server.gamedata.stage_selection import StageCatalog

AT = 1_800_000_000
SOURCES = [{"name": "Synthetic accepted source", "url": "https://example.invalid/qa",
            "sha256": "b" * 64, "license": "Synthetic QA only"}]


class LoadedQAData:
    """No GameData loader or Runtime: no artifact hashing and no live saves."""

    def __init__(self):
        self.manifest = {"hash": "a" * 64, "version": "synthetic-qa",
                         "tables": {"stage_table": "c" * 64, "gamedata_const": "d" * 64}}
        self.furnitures = {}
        base = {"stageId": "normal", "mainStageId": "normal", "stageType": "MAIN", "difficulty": "NORMAL",
                "diffGroup": "NORMAL", "levelId": "owned-qa", "zoneId": "qa", "apCost": 6,
                "isPredefined": False, "diamondOnceDrop": 1, "stageDropInfo": {
                    "displayRewards": [{"id": "4002", "dropType": "COMPLETE"}],
                    "displayDetailRewards": [{"id": "material", "dropType": "NORMAL"}]}}
        self.stages = {"normal": base, "easy": {**base, "stageId": "easy", "diffGroup": "EASY", "apCost": 0},
                       "tough": {**base, "stageId": "tough", "diffGroup": "TOUGH", "apCost": 9}}
        self.stage_table = {"stages": self.stages, "diffGroupTable": {
            "normal": {"normalId": "normal", "easyId": "easy", "toughId": "tough"}}}
        self.refresh()

    def refresh(self):
        self.stage_catalog = StageCatalog(self.stage_table)

    def table(self, name):
        assert name == "stage_table"
        return self.stage_table

    def stage(self, ident):
        return self.stages[ident]

    def select_stage(self, ident, at):
        return self.stage_catalog.select(ident, at)

    def item(self, ident):
        return {"itemType": {"material": "MATERIAL", "4002": "DIAMOND", "4001": "GOLD"}[ident]}


@pytest.fixture
def documents(monkeypatch):
    data = LoadedQAData()
    monkeypatch.setattr(profile, "VERSION", "synthetic-qa")
    monkeypatch.setattr(profile, "STAGE_HASH", "c" * 64)
    monkeypatch.setattr(profile, "CONSTANTS_HASH", "d" * 64)
    public, rows = [], []
    for ident, ap in (("normal", 6), ("tough", 9)):
        public.append({"stageId": ident, "stageType": "MAIN", "apCost": ap,
                       "existence": {"CN": {"exist": True}},
                       "dropInfos": [{"itemId": "material", "bounds": {"lower": 1, "upper": 3}}]})
        for qty, weight in ((1, 1), (3, 3)):
            rows.append({"stageId": ident, "start": 1, "end": None, "times": 4, "quantity": weight,
                         "pattern": {"drops": [{"itemId": "material", "quantity": qty}]}})
    return data, {"pattern_matrix": rows}, public


def compile_case(documents, **kwargs):
    data, patterns, public = documents
    return compile_penguin_documents(patterns, public, data, sources=SOURCES,
                                      policy_version="owned-qa-loaded-v1", at=AT, **kwargs)


def test_loaded_compiler_has_no_input_file_io_and_does_not_mutate_documents(documents, monkeypatch):
    data, patterns, public = documents
    before = copy.deepcopy((data.stage_table, patterns, public, SOURCES))

    def forbidden(*args, **kwargs):
        raise AssertionError("Loaded compiler must not read an input file")

    with monkeypatch.context() as guard:
        guard.setattr(Path, "read_bytes", forbidden)
        guard.setattr(Path, "read_text", forbidden)
        catalog, report = compile_case(documents)
    assert set(catalog.stages) == {"normal", "tough"}
    assert catalog.schema_version == 2
    assert catalog.stages["tough"].ap_cost == 9
    assert catalog.stages["tough"].sample_count == 4  # Not sum(times) == 8.
    assert sorted((outcome.weight, outcome.rewards[0].count) for outcome in catalog.stages["tough"].patterns) == [
        (1, 1), (3, 3)]
    assert catalog.sources[0].sha256 == SOURCES[0]["sha256"]
    assert "not recalculated" in report["source_identity_basis"]
    assert (data.stage_table, patterns, public, SOURCES) == before


def test_tough_id_never_borrows_normal_outcomes_and_missing_patterns_are_excluded(documents):
    data, patterns, _ = documents
    patterns["pattern_matrix"] = [row for row in patterns["pattern_matrix"] if row["stageId"] == "normal"]
    catalog, report = compile_case(documents, stage_ids=["normal", "tough"])
    assert set(catalog.stages) == {"normal"}
    assert "完整组合样本" in report["excluded_stages"]["tough"]
    assert data.stage("tough")["apCost"] == 9


@pytest.mark.parametrize("fault", ["ap", "kind", "profile", "group", "duplicate_sibling", "missing_sibling",
                                   "incomplete", "future", "closed", "interval", "drop", "bounds", "duplicate_pattern"])
def test_mismatched_or_incomplete_tough_data_is_excluded_without_affecting_normal(documents, fault):
    data, patterns, public = documents
    target = next(row for row in public if row["stageId"] == "tough")
    rows = [row for row in patterns["pattern_matrix"] if row["stageId"] == "tough"]
    if fault == "ap":
        target["apCost"] = 6
    elif fault == "kind":
        target["stageType"] = "SUB"
    elif fault == "profile":
        data.manifest["version"] = "unknown"
    elif fault in {"group", "duplicate_sibling", "missing_sibling"}:
        group = data.stage_table["diffGroupTable"]["normal"]
        group["toughId"] = "wrong" if fault == "group" else "normal" if fault == "duplicate_sibling" else None
    elif fault == "incomplete":
        rows[1]["quantity"] = 2
    elif fault == "future":
        for row in rows:
            row["start"] = AT * 1000 + 1
    elif fault == "closed":
        for row in rows:
            row["end"] = 10
    elif fault == "interval":
        rows[1]["start"] = 2
    elif fault == "drop":
        rows[0]["pattern"]["drops"][0]["itemId"] = "4001"
    elif fault == "bounds":
        target["dropInfos"][0]["bounds"]["upper"] = 2
    else:
        rows[1]["pattern"] = copy.deepcopy(rows[0]["pattern"])
    # An independent NONE stage remains admissible even if the environment
    # group/profile is invalid. Never treat it as proof of the TOUGH group.
    data.stages["plain"] = {**data.stages["normal"], "stageId": "plain", "diffGroup": "NONE"}
    public.append({**public[0], "stageId": "plain"})
    patterns["pattern_matrix"].extend({**row, "stageId": "plain"}
                                      for row in list(patterns["pattern_matrix"]) if row["stageId"] == "normal")
    data.refresh()
    catalog, report = compile_case(documents, stage_ids=["plain", "tough"])
    assert set(catalog.stages) == {"plain"}
    assert "tough" in report["excluded_stages"]


@pytest.mark.parametrize("kind,key", [("ONCE", "firstPassRewards"), ("COMPLETE", "firstCompleteRewards")])
@pytest.mark.parametrize("declared", [None, []])
def test_missing_first_reward_quantities_never_default_to_one(documents, kind, key, declared):
    data, _, _ = documents
    stage = copy.deepcopy(data.stages["tough"])
    stage["stageDropInfo"]["displayRewards"].append({"id": "4001", "dropType": kind})
    if declared is not None:
        stage["stageDropInfo"][key] = declared
    data.stages["tough"] = stage
    data.refresh()
    catalog, report = compile_case(documents)
    assert set(catalog.stages) == {"normal"}
    assert "缺少明确数量" in report["excluded_stages"]["tough"]


def test_explicit_first_counts_are_kept_and_op_is_not_duplicated(documents):
    data, _, _ = documents
    data.stages["tough"] = copy.deepcopy(data.stages["tough"])
    info = data.stages["tough"]["stageDropInfo"]
    info["displayRewards"].append({"id": "4001", "dropType": "COMPLETE"})
    info["firstCompleteRewards"] = [{"id": "4001", "count": 23}, {"id": "4002", "count": 1}]
    data.refresh()
    catalog, _ = compile_case(documents)
    assert [row.model_dump() for row in catalog.stages["tough"].first_complete_rewards] == [
        {"id": "4001", "count": 23, "type": "GOLD"}]


def test_detailed_first_rewards_also_require_explicit_quantities(documents):
    data, _, _ = documents
    stage = copy.deepcopy(data.stages["tough"])
    stage["stageDropInfo"]["displayDetailRewards"].append({"id": "4001", "dropType": "ONCE"})
    with pytest.raises(ValueError, match="缺少明确数量"):
        first_rewards(data, stage, strict_counts=True)


@pytest.mark.parametrize("ids", [[], "tough", ["unknown"], ["tough", "tough"], [None]])
def test_explicit_subset_rejects_invalid_or_unknown_ids(documents, ids):
    with pytest.raises(ValueError, match="关卡子集"):
        compile_case(documents, stage_ids=ids)


def test_subset_filters_before_definition_selection(documents, monkeypatch):
    data, _, _ = documents
    original = data.select_stage

    def only_tough(ident, at):
        assert ident == "tough", "Excluded stages must not trigger selection or archive initialization"
        return original(ident, at)

    monkeypatch.setattr(data, "select_stage", only_tough)
    catalog, report = compile_case(documents, stage_ids=["tough"])
    assert set(catalog.stages) == {"tough"}
    assert report["source_stage_ids"] == {"tough": "tough"}


def test_explicit_sub_main_normal_group_accepts_exact_public_main_ids_without_aliasing(documents):
    data, _, _ = documents
    for ident, stage in data.stages.items():
        stage.update(stageType="SUB", appearanceStyle="MAIN_NORMAL", mainStageId="unrelated-" + ident)
    data.refresh()
    catalog, _ = compile_case(documents)
    assert set(catalog.stages) == {"normal", "tough"}
    assert catalog.source_stage_ids == {"normal": "normal", "tough": "tough"}
    assert [catalog.stages[ident].ap_cost for ident in ("normal", "tough")] == [6, 9]


def test_sub_type_exception_is_not_applied_to_ungrouped_stages(documents):
    data, _, _ = documents
    data.stages["normal"]["diffGroup"] = "NONE"
    data.stages["tough"].update(stageType="SUB", appearanceStyle="MAIN_NORMAL", diffGroup="NONE")
    data.refresh()
    catalog, report = compile_case(documents, stage_ids=["normal", "tough"])
    assert "tough" not in catalog.stages
    assert "来源关卡类型" in report["excluded_stages"]["tough"]


def test_missing_time_keeps_legacy_schema_and_cannot_authorize_tough(documents):
    data, patterns, public = documents
    catalog, _ = compile_penguin_documents(patterns, public, data, sources=SOURCES, policy_version="owned-qa-v1")
    assert catalog.schema_version == 1
    assert set(catalog.stages) == {"normal"}


@pytest.mark.parametrize("source", [{}, {**SOURCES[0], "sha256": "unknown"}, {**SOURCES[0], "extra": True}])
def test_loaded_entry_requires_explicit_valid_existing_source_metadata(documents, source):
    data, patterns, public = documents
    with pytest.raises(ValueError):
        compile_penguin_documents(patterns, public, data, sources=[source], policy_version="owned-qa", at=AT)


def test_catalog_roundtrip_preserves_sources_definitions_and_empirical_weights(documents, tmp_path):
    data, _, _ = documents
    catalog, _ = compile_case(documents)
    path = tmp_path / "loaded-policy.json"
    path.write_text(catalog.model_dump_json(), encoding="utf-8")
    assert read_catalog(path, data) == catalog
    assert isinstance(catalog, DefinitionDropCatalog)


def test_legacy_first_reward_helper_keeps_its_labeled_policy(documents):
    data, _, _ = documents
    stage = copy.deepcopy(data.stages["normal"])
    stage["stageDropInfo"]["displayRewards"].append({"id": "4001", "dropType": "ONCE"})
    rewards, _, basis = first_rewards(data, stage)
    assert rewards == [{"id": "4001", "count": 1, "type": "GOLD"}]
    assert "local quantity=1" in basis


@pytest.mark.parametrize("at", [0, -1, 1.2, True])
def test_loaded_source_selection_requires_positive_integer_time(documents, at):
    data, patterns, public = documents
    with pytest.raises(ValueError):
        compile_penguin_documents(patterns, public, data, sources=SOURCES, policy_version="qa", at=at)
