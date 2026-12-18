"""Only explicitly proved additive shop definitions can authorize old bindings."""

import copy
import json

import pytest
from test_crisis_v2_native_shop import prepare

from terralocal.server.gamedata.crisis_v2_shop import Catalog
from terralocal.server.gamedata.crisis_v2_shop_sources import compile_catalog, read_catalog
from terralocal.server.gamedata.crisis_v2_supplements import CLIENT_ELF_SHA256
from terralocal.server.gamedata.repository import fingerprint


@pytest.fixture(scope="module")
def base_inputs(tmp_path_factory):
    runtime, _ = prepare(tmp_path_factory.mktemp("shop-source-inputs"))
    yield runtime.data, runtime.settings.client_profile, runtime.crisis_v2_native_shop
    runtime.database.close()


def document(data, profile, base, *, ident="extra", intro=1001):
    row = copy.deepcopy(base.permanent[1].model_dump())
    row.update(goodId=ident, item={"id": "authored-mat", "type": "MATERIAL", "count": 1},
        slotId1=2, slotId2=1, price=1, availCount=2)
    return {"schema_version": 1, "data_hash": data.manifest["hash"], "data_version": data.manifest["version"],
        "client_profile": profile, "client_elf_sha256": CLIENT_ELF_SHA256, "base_catalog_hash": base.fingerprint,
        "batches": [{"source": "Owned explicit additional goods", "catalog_id": "authored-additional-1",
            "permanent": [row], "seasons": {}, "progress": {}, "introduced_at": {ident: intro}}]}


def test_old_serialization_is_identical_and_new_catalog_proves_only_its_exact_predecessors(base_inputs):
    data, profile, base = base_inputs
    old = base.model_dump()
    assert "introduced_at" not in old and base.fingerprint == fingerprint(old)
    value = document(*base_inputs)
    before = copy.deepcopy(value)
    current = compile_catalog(data, profile, base, value)
    assert value == before and base.model_dump() == old
    assert current.model_dump()["introduced_at"] == {"extra": 1001}
    assert current.binding(base.fingerprint) is base
    assert current.binding(current.fingerprint) is current
    assert not current.accepts_binding("f" * 64) and not current.accepts_binding(None)
    assert [row.model_dump() for row in current.permanent[:-1]] == old["permanent"]
    assert [row.goodId for row in current.visible_permanent(1000)] == [row.goodId for row in base.permanent]
    assert current.visible_permanent(1001)[-1].goodId == "extra"


def test_ordered_batches_prove_each_intermediate_catalog_without_mutating_it(base_inputs):
    data, profile, base = base_inputs
    first = document(*base_inputs)
    intermediate = compile_catalog(data, profile, base, first)
    later = copy.deepcopy(first)
    extra = copy.deepcopy(first["batches"][0])
    extra.update(catalog_id="authored-additional-2", introduced_at={"extra-2": 1300})
    extra["permanent"][0].update(goodId="extra-2", slotId2=2)
    later["batches"].append(extra)
    current = compile_catalog(data, profile, base, later)
    assert current.accepts_binding(intermediate.fingerprint) and current.accepts_binding(base.fingerprint)
    assert not intermediate.accepts_binding(current.fingerprint)
    assert [row.goodId for row in current.visible_permanent(1299)][-1] == "extra"
    assert current.visible_permanent(1300)[-1].goodId == "extra-2"


@pytest.mark.parametrize("damage", ["schema-bool", "data", "version", "profile", "elf", "base", "empty",
    "blank-source", "empty-batch", "empty-season", "duplicate-id", "unknown-item", "wrong-item-type",
    "old-season", "old-progress", "no-intro", "extra-intro", "early-intro", "bool-intro", "extra-field"])
def test_changed_unknown_or_incomplete_additions_fail_before_authorizing_a_binding(base_inputs, damage):
    data, profile, base = base_inputs
    value = document(*base_inputs)
    batch = value["batches"][0]
    row = batch["permanent"][0]
    if damage == "schema-bool":
        value["schema_version"] = True
    elif damage in {"data", "version", "profile", "elf", "base"}:
        key = {"data": "data_hash", "version": "data_version", "profile": "client_profile",
               "elf": "client_elf_sha256", "base": "base_catalog_hash"}[damage]
        value[key] = "f" * 64 if damage in {"data", "elf", "base"} else "different"
    elif damage == "empty":
        value["batches"] = []
    elif damage == "blank-source":
        batch["source"] = "   "
    elif damage == "empty-batch":
        batch.update(permanent=[], introduced_at={})
    elif damage == "empty-season":
        batch["seasons"]["unused"] = {"start_ts": 1, "end_ts": 2, "goods": []}
    elif damage == "duplicate-id":
        row["goodId"] = "materials"
        batch["introduced_at"] = {"materials": 1001}
    elif damage == "unknown-item":
        row["item"]["id"] = "unknown"
    elif damage == "wrong-item-type":
        row["item"]["type"] = "GOLD"
    elif damage == "old-season":
        batch["seasons"]["season_a"] = base.seasons["season_a"].model_dump()
    elif damage == "old-progress":
        batch["progress"]["operator-tiers"] = [r.model_dump() for r in base.progress["operator-tiers"]]
    elif damage == "no-intro":
        batch["introduced_at"] = {}
    elif damage == "extra-intro":
        batch["introduced_at"]["unknown"] = 1001
    elif damage == "early-intro":
        batch["introduced_at"]["extra"] = 999
    elif damage == "bool-intro":
        batch["introduced_at"]["extra"] = True
    else:
        batch["playerDataDelta"] = {}
    with pytest.raises(ValueError):
        compile_catalog(data, profile, base, value)


@pytest.mark.parametrize("damage", ["price", "stock", "item", "date", "order", "window", "tier", "introduced"])
def test_direct_predecessor_proof_cannot_hide_changes_to_existing_business_rules(base_inputs, damage):
    data, profile, base = base_inputs
    current = compile_catalog(data, profile, base, document(*base_inputs))
    raw = current.model_dump()
    if damage in {"price", "stock", "date"}:
        key = {"price": "price", "stock": "availCount", "date": "itemSupplyTime"}[damage]
        raw["permanent"][1][key] += 1
    elif damage == "item":
        raw["permanent"][1]["item"]["count"] += 1
    elif damage == "order":
        raw["permanent"][0], raw["permanent"][1] = raw["permanent"][1], raw["permanent"][0]
    elif damage == "window":
        raw["seasons"]["season_a"]["end_ts"] += 1
    elif damage == "tier":
        raw["progress"]["operator-tiers"][0]["price"] += 1
    else:
        raw["introduced_at"]["materials"] = 1001
    changed = Catalog.model_validate(raw)
    with pytest.raises(ValueError, match="追加不能"):
        changed.bind_predecessor(base)


@pytest.mark.parametrize("field", ["gamedata_hash", "client_profile", "valid_from", "progress_policy"])
def test_predecessor_proof_cannot_change_version_or_calendar(base_inputs, field):
    _, _, base = base_inputs
    other = base.model_copy(deep=True)
    setattr(other, field, 999 if field == "valid_from" else "different")
    with pytest.raises(ValueError, match="追加不能"):
        other.bind_predecessor(base)


@pytest.mark.parametrize("raw", [b'{"schema_version":1,"schema_version":1}', b'{"schema_version":NaN}', b'null', b'\xff'])
def test_file_parser_rejects_duplicate_nonfinite_or_invalid_content(base_inputs, tmp_path, raw):
    data, profile, base = base_inputs
    path = tmp_path / "sources.json"
    path.write_bytes(raw)
    with pytest.raises(ValueError):
        read_catalog(path, data, profile, base)


def test_source_without_the_exact_base_or_with_a_repeated_catalog_id_is_rejected(base_inputs):
    data, profile, base = base_inputs
    value = document(*base_inputs)
    with pytest.raises(ValueError):
        compile_catalog(data, profile, None, value)
    value["batches"][0]["catalog_id"] = base.catalog_id
    with pytest.raises(ValueError):
        compile_catalog(data, profile, base, value)
    with pytest.raises(ValueError):
        base.bind_predecessor(base)


def test_file_reader_keeps_the_same_bound_catalog_as_the_in_memory_compiler(base_inputs, tmp_path):
    data, profile, base = base_inputs
    value = document(*base_inputs)
    path = tmp_path / "sources.json"
    path.write_text(json.dumps(value), "utf8")
    actual = read_catalog(path, data, profile, base)
    assert actual.fingerprint == compile_catalog(data, profile, base, value).fingerprint
