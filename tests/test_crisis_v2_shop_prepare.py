"""The offline preparer preserves saves and writes only a new admitted source."""

import copy
import json
import shutil

import pytest
from test_crisis_v2_native_shop import prepare as prepare_runtime
from test_crisis_v2_persistence import rows
from test_crisis_v2_shop_sources import document

from terralocal.server.gamedata.crisis_v2_shop_sources import read_catalog
from tools.research.prepare_crisis_v2_shop_supplements import ROOT, prepare


@pytest.fixture
def inputs(tmp_path):
    runtime, _ = prepare_runtime(tmp_path / "save")
    reference = tmp_path / "reference" / runtime.data.directory.name
    shutil.copytree(runtime.data.directory, reference)
    source = tmp_path / "batch.json"
    value = document(runtime.data, runtime.settings.client_profile, runtime.crisis_v2_native_shop)
    source.write_text(json.dumps(value["batches"][0]), "utf8")
    yield runtime, reference, source
    runtime.database.close()


def run(inputs, output, **kwargs):
    runtime, reference, source = inputs
    return prepare(runtime.data.directory, reference, runtime.settings.data_dir / "crisis_v2_native_shop.json",
                   runtime.settings.client_profile, output, [source], **kwargs)


def test_preparer_writes_new_loadable_source_and_does_not_touch_the_save(inputs, tmp_path):
    runtime, _, _ = inputs
    before = rows(runtime.database.path)
    output = tmp_path / "prepared" / "sources.json"
    result = run(inputs, output)
    catalog = read_catalog(output, runtime.data, runtime.settings.client_profile, runtime.crisis_v2_native_shop)
    assert result["catalog"] == catalog.fingerprint and result["accepted_predecessors"] == 1
    assert result["earliest_supported_ts"] == runtime.crisis_v2_native_shop.valid_from
    assert result["permanent_goods"] == 5 and result["season_goods"] == {"season_a": 1}
    assert not result["activated"] and not result["save_modified"] and not result["file_sha_computed"]
    assert rows(runtime.database.path) == before
    original = output.read_bytes()
    with pytest.raises(ValueError, match="新文件"):
        run(inputs, output)
    assert output.read_bytes() == original and rows(runtime.database.path) == before


def test_preparer_appends_to_a_new_file_while_preserving_all_previous_batches(inputs, tmp_path):
    runtime, _, source = inputs
    first = tmp_path / "first.json"
    run(inputs, first)
    original = first.read_bytes()
    batch = json.loads(source.read_text("utf8"))
    batch.update(catalog_id="owned-second", introduced_at={"extra-second": 1500})
    batch["permanent"][0].update(goodId="extra-second", slotId2=2)
    source.write_text(json.dumps(batch), "utf8")
    second = tmp_path / "second.json"
    result = run(inputs, second, previous=first)
    before = json.loads(original)
    after = json.loads(second.read_bytes())
    assert after["batches"][:-1] == before["batches"]
    assert first.read_bytes() == original and result["accepted_predecessors"] == 2
    assert result["permanent_goods"] == 6
    with pytest.raises(ValueError):
        run(inputs, tmp_path / "bad-duplicate.json", previous=second)
    assert not (tmp_path / "bad-duplicate.json").exists()


@pytest.mark.parametrize("damage", ["unknown-item", "duplicate-json", "changed-base", "changed-reference"])
def test_invalid_inputs_never_leave_an_output_or_modify_any_save_table(inputs, tmp_path, damage):
    runtime, reference, source = inputs
    before = rows(runtime.database.path)
    if damage == "duplicate-json":
        source.write_text('{"source":"one","source":"two"}', "utf8")
    elif damage == "changed-reference":
        path = reference / "item_table.json"
        path.write_bytes(path.read_bytes() + b"\n")
    else:
        batch = json.loads(source.read_text("utf8"))
        if damage == "unknown-item":
            batch["permanent"][0]["item"]["id"] = "unknown"
        else:
            old = copy.deepcopy(runtime.crisis_v2_native_shop.permanent[1].model_dump())
            batch["permanent"] = [old]
            batch["introduced_at"] = {old["goodId"]: 1001}
        source.write_text(json.dumps(batch), "utf8")
    output = tmp_path / "rejected.json"
    with pytest.raises(ValueError):
        run(inputs, output)
    assert not output.exists() and rows(runtime.database.path) == before


def test_output_outside_workspace_is_refused_before_reading_inputs(inputs):
    output = ROOT.parent / "terralocal-shop-preparer-must-not-create.json"
    existed = output.exists()
    with pytest.raises(ValueError, match="项目内"):
        run(inputs, output)
    assert output.exists() == existed
