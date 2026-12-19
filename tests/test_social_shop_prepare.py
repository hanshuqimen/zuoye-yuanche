"""Authored public-source markup; no copied game/wiki content in tests."""

import copy
from types import SimpleNamespace

import pytest

from tools.research.prepare_social_shop_catalog import freeze_loaded


@pytest.fixture
def authored():
    kinds = ("GOLD", "CARD_EXP", "MATERIAL", "TKT_RECRUIT", "TKT_INST_FIN")
    items = {"i" + str(n): {"name": "Item " + str(n), "itemType": kinds[n % 5]} for n in range(25)}
    chars = {"char_" + key: {"name": "Operator " + key} for key in ("a", "b", "c")}
    groups = {"group" + str(n): {"id": "group" + str(n), "index": str(n), "startDateTime": n,
        "charDict": [{"sortId": index + 1, "charId": "char_" + suffix, "unlockNum": index * 100}
                     for index, suffix in enumerate(suffixes)]}
        for n, suffixes in ((1, ["a", "b"] * 6), (2, ["c"] * 6))}
    data = SimpleNamespace(manifest={"hash": "0" * 64, "version": "Authored source"},
        table=lambda key: {"item_table": {"items": items}, "shop_client_table": {"creditUnlockGroup": groups}}[key],
        item=lambda key: {"itemType": "SOCIAL_PT"} if key == "SOCIAL_PT" else items[key],
        character=lambda key: chars[key])
    text = "==信用交易所==\n" + "\n".join(
        "{{道具图标|Item " + str(n) + "|2|50px}}\n{{道具图标|信用|100|50px}}" for n in range(25))
    text += "\n===干员兑换===\n" + "\n".join("{{招聘合同|Operator " + s + "|50px}}" for s in ["a", "b"] * 6 + ["c"] * 6)
    for _ in range(3):
        text += "\n! 售价\n" + "\n".join("|colspan=2|{{道具图标|信用|" + str(n) + "|50px}}" for n in (100, 120, 140)) + "\n|-\n"
    source = {"article": "采购中心", "page_id": 11068, "revision": 434045,
              "revision_timestamp": "2026-10-04T01:55:18Z"}
    return data, text, source


def test_preparer_preserves_twenty_five_bundles_and_eighteen_contract_prices(authored):
    data, text, source = authored
    value = freeze_loaded(data, "authored-profile", text, source)
    assert len(value.pool) == 25 and [len(g.contracts) for g in value.groups] == [12, 6]
    assert [c.price for g in value.groups for c in g.contracts] == [100, 100, 120, 120, 140, 140] * 3
    assert [r.item.type for r in value.pool[:5]] == ["GOLD", "CARD_EXP", "MATERIAL", "TKT_RECRUIT", "TKT_INST_FIN"]
    assert value.client_profile == "authored-profile" and value.valid_from == 1791078918


@pytest.mark.parametrize("field", ["article", "page_id", "revision", "revision_timestamp"])
def test_preparer_requires_the_recorded_revision_identity(authored, field):
    data, text, source = authored
    source[field] = "not the recorded source"
    with pytest.raises(ValueError, match="明确记录"):
        freeze_loaded(data, "authored-profile", text, source)


@pytest.mark.parametrize("change", ["missing-price", "wrong-contract-order", "ambiguous-name"])
def test_preparer_refuses_incomplete_or_ambiguous_supply(authored, change):
    data, text, source = authored
    if change == "missing-price":
        text = text.replace("|colspan=2|", "|", 1)
    elif change == "wrong-contract-order":
        text = text.replace("招聘合同|Operator a", "招聘合同|Operator c", 1)
    else:
        items = data.table("item_table")["items"]
        items["duplicate"] = copy.deepcopy(items["i0"])
    with pytest.raises(ValueError):
        freeze_loaded(data, "authored-profile", text, source)
