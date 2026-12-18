"""Sourced past availability cannot rewrite any previously known shop period."""

import copy
import json
import shutil

import pytest
from crisis_v2_qa import set_time
from test_crisis_v2_native_shop import prepare as prepare_native
from test_crisis_v2_persistence import rows
from test_crisis_v2_shop_sources import document as additions

from terralocal.server.gamedata.crisis_v2 import CLIENT_ELF_SHA256
from terralocal.server.gamedata.crisis_v2_shop import Catalog
from terralocal.server.gamedata.crisis_v2_shop_history import compile_catalog
from terralocal.server.gamedata.crisis_v2_shop_sources import compile_catalog as compile_additions
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.services.runtime import Runtime
from tools.research.prepare_crisis_v2_shop_history import prepare


def later_base(path):
    runtime, token = prepare_native(path)
    settings = runtime.settings
    value = runtime.crisis_v2_native_shop.model_dump()
    value.update(valid_from=1300, catalog_id="owned-later-observation")
    runtime.database.close()
    (settings.data_dir / "crisis_v2_native_shop.json").write_text(json.dumps(value), "utf8")
    runtime = Runtime(settings)
    set_time(runtime, 1400)
    return runtime, token


def document(data, profile, base):
    return {"schema_version": 1, "data_hash": data.manifest["hash"], "data_version": data.manifest["version"],
        "client_profile": profile, "client_elf_sha256": CLIENT_ELF_SHA256, "base_catalog_hash": base.fingerprint,
        "source": "Owned complete historical availability", "catalog_id": "owned-historical-shop-v1",
        "availability": {"start_ts": 1000,
            "introduced_at": {"chair": 1100, "materials": 1000, "gold": 1020, "operator": 1100}}}


@pytest.fixture(scope="module")
def base_inputs(tmp_path_factory):
    runtime, _ = later_base(tmp_path_factory.mktemp("historical-shop"))
    yield runtime.data, runtime.settings.client_profile, runtime.crisis_v2_native_shop
    runtime.database.close()


def test_history_extends_only_the_past_and_keeps_all_prior_bindings_exact(base_inputs):
    data, profile, base = base_inputs
    old = base.model_dump()
    assert "historical" not in old and base.fingerprint == fingerprint(old)
    source = document(*base_inputs)
    original = copy.deepcopy(source)
    current = compile_catalog(data, profile, base, source)
    assert source == original and base.model_dump() == old
    assert current.valid_from == base.valid_from == 1300 and current.supported_from == 1000
    assert current.binding(base.fingerprint) is base
    assert current.visible_permanent(999) == []
    assert [r.goodId for r in current.visible_permanent(1000)] == ["materials"]
    assert [r.goodId for r in current.visible_permanent(1020)] == ["materials", "gold"]
    assert current.visible_permanent(1100) == base.permanent
    for at in (1300, 1400, 1901, 2000):
        assert current.visible_permanent(at) == base.visible_permanent(at)
        assert current.supply(data, at) == base.supply(data, at)
    assert current.supply(data, 1100)[0] == "season_a"


@pytest.mark.parametrize("damage", ["schema", "data", "version", "profile", "elf", "base", "blank-source",
    "same-id", "missing", "extra", "too-early", "not-earlier", "negative-intro", "boolean-intro",
    "unexplained-future", "extra-field"])
def test_invalid_or_partial_history_is_not_admitted(base_inputs, damage):
    data, profile, base = base_inputs
    source = document(*base_inputs)
    if damage == "schema":
        source["schema_version"] = True
    elif damage in {"data", "version", "profile", "elf", "base"}:
        key = {"data": "data_hash", "version": "data_version", "profile": "client_profile",
               "elf": "client_elf_sha256", "base": "base_catalog_hash"}[damage]
        source[key] = "f" * 64 if damage in {"data", "elf", "base"} else "other"
    elif damage == "blank-source":
        source["source"] = "  "
    elif damage == "same-id":
        source["catalog_id"] = base.catalog_id
    elif damage == "missing":
        del source["availability"]["introduced_at"]["gold"]
    elif damage == "extra":
        source["availability"]["introduced_at"]["unknown"] = 1000
    elif damage == "too-early":
        source["availability"]["start_ts"] = data.crisis_v2.system_start - 1
    elif damage == "not-earlier":
        source["availability"]["start_ts"] = 1300
    elif damage == "negative-intro":
        source["availability"]["introduced_at"]["gold"] = 999
    elif damage == "boolean-intro":
        source["availability"]["introduced_at"]["gold"] = True
    elif damage == "unexplained-future":
        source["availability"]["introduced_at"]["gold"] = 1500
    else:
        source["availability"]["items"] = []
    with pytest.raises(ValueError):
        compile_catalog(data, profile, base, source)


def test_future_goods_keep_their_declared_date_in_the_past_and_after_new_additions(base_inputs):
    data, profile, base = base_inputs
    value = additions(data, profile, base, intro=1500)
    first = compile_additions(data, profile, base, value)
    source = document(data, profile, first)
    source["availability"]["introduced_at"]["extra"] = 1500
    current = compile_catalog(data, profile, first, source)
    assert current.visible_permanent(1299) == base.permanent
    assert current.visible_permanent(1499) == base.permanent
    assert current.visible_permanent(1500)[-1].goodId == "extra"
    changed = copy.deepcopy(source)
    changed["availability"]["introduced_at"]["extra"] = 1100
    with pytest.raises(ValueError):
        compile_catalog(data, profile, first, changed)
    later = additions(data, profile, current, ident="extra-two", intro=1600)
    later["batches"][0]["catalog_id"] = "owned-after-history"
    later["batches"][0]["permanent"][0]["slotId2"] = 2
    final = compile_additions(data, profile, current, later)
    assert final.binding(current.fingerprint) is not None and final.binding(base.fingerprint) is base
    assert final.visible_permanent(1599) == current.visible_permanent(1599)
    assert final.visible_permanent(1600)[-1].goodId == "extra-two"


@pytest.mark.parametrize("damage", ["remove", "date", "start"])
def test_a_known_history_cannot_be_silently_removed_or_rewritten(base_inputs, damage):
    current = compile_catalog(*base_inputs, document(*base_inputs))
    value = current.model_dump()
    if damage == "remove":
        del value["historical"]
    elif damage == "date":
        value["historical"]["introduced_at"]["gold"] += 1
    else:
        value["historical"]["start_ts"] += 1
    replacement = Catalog.model_validate(value)
    with pytest.raises(ValueError):
        replacement.bind_predecessor(current)


def test_preparer_keeps_all_save_rows_and_refuses_overwrite_or_incomplete_source(tmp_path):
    runtime, _ = later_base(tmp_path / "save")
    try:
        reference = tmp_path / "accepted" / runtime.data.directory.name
        shutil.copytree(runtime.data.directory, reference)
        availability = tmp_path / "availability.json"
        availability.write_text(json.dumps(document(runtime.data, runtime.settings.client_profile,
            runtime.crisis_v2_native_shop)["availability"]), "utf8")
        output = tmp_path / "new-history.json"
        args = (runtime.data.directory, reference, runtime.settings.data_dir / "crisis_v2_native_shop.json",
                runtime.settings.client_profile, output, availability, "Owned source", "owned-new-history")
        before = rows(runtime.database.path)
        result = prepare(*args)
        assert not result["activated"] and not result["save_modified"]
        assert result["historical_from"] == 1000 and result["known_base_from"] == 1300
        assert rows(runtime.database.path) == before
        original = output.read_bytes()
        with pytest.raises(ValueError):
            prepare(*args)
        assert output.read_bytes() == original and rows(runtime.database.path) == before
        availability.write_text('{"start_ts":1000,"introduced_at":{}}', "utf8")
        with pytest.raises(ValueError):
            prepare(*args[:4], tmp_path / "bad-history.json", *args[5:])
        assert not (tmp_path / "bad-history.json").exists() and rows(runtime.database.path) == before
    finally:
        runtime.database.close()
