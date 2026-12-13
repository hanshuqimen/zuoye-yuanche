"""Dated eligibility compiler checks on owned facts, never official source files."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_limited_headhunting import POOL
from test_limited_headhunting_transactions import EXPIRY, NOW, SECOND, build_runtime

from terralocal.server.gamedata.historical_gacha_exchange import HistoricalFacts

BOUNDARY = "LIMITED_50_0_1"
CURRENT = "char_limited_qa_5_0"
PAST = "char_limited_qa_5_2"


@pytest.fixture
def historical_inputs(tmp_path):
    runtime = build_runtime(tmp_path)
    pools = deepcopy(runtime.data.headhunting.pools)
    pools[SECOND]["limited"]["extra_char"] = PAST
    pools[SECOND]["up"][5] = [PAST, "char_limited_qa_5_3"]
    for key in (POOL, SECOND):
        pools[key]["limited"]["weights"] = {}
    boundary = deepcopy(pools[POOL])
    boundary["limited"].update(coin_start=EXPIRY + 86400, coin_end=EXPIRY + 2 * 86400)
    pools[BOUNDARY] = boundary
    table = deepcopy(runtime.data.table("gacha_table"))
    for key, name in ((POOL, "OwnedOldOne"), (SECOND, "OwnedOldTwo")):
        next(row for row in table["gachaPoolClient"] if row["gachaPoolId"] == key)["gachaPoolName"] = name
    data = SimpleNamespace(headhunting=SimpleNamespace(pools=pools),
        table=lambda _: table, character=runtime.data.character, item=runtime.data.item)
    facts = {"schema_version": 1, "policy": "cn-pre-20240501-contract-exchange",
        "policySource": "fixture://owned-dated-rule", "discountBoundaryPool": BOUNDARY,
        "sixStarPrice": 300, "fiveStarPrice": 75, "availCount": -1,
        "characters": [
            {"charId": CURRENT, "name": CURRENT, "family": "celebration", "debutTime": NOW - 86400,
             "unrestrictedTime": NOW + 86400, "source": "fixture://current-release"},
            {"charId": PAST, "name": PAST, "family": "celebration", "debutTime": NOW - 5 * 86400,
             "unrestrictedTime": NOW - 2 * 86400, "source": "fixture://past-release"}],
        "pools": [{"poolId": key, "poolName": name, "family": "celebration", "source": "fixture://" + name}
                  for key, name in ((POOL, "OwnedOldOne"), (SECOND, "OwnedOldTwo"))]}
    yield data, facts
    runtime.database.close()


def test_released_unweighted_limited_is_included_and_locked_target_is_not_reintroduced(historical_inputs):
    data, facts = historical_inputs
    captures, audit = HistoricalFacts.model_validate(facts).derive(data)
    first = next(row for row in captures if row["poolId"] == POOL)
    second = next(row for row in captures if row["poolId"] == SECOND)
    assert any(row == {"name": PAST, "price": 300} for row in first["offers"])
    assert not any(row["name"] == CURRENT for row in second["offers"])
    assert len([row for row in first["offers"] if row["name"] == CURRENT]) == 1
    assert all(row["poolId"] != BOUNDARY for row in captures)
    assert all(row["firstDiscountBoundary"] == EXPIRY + 86400 for row in audit)


def test_different_family_is_not_sold_even_when_released(historical_inputs):
    data, facts = historical_inputs
    facts["characters"][1]["family"] = facts["pools"][1]["family"] = "summer"
    captures, _ = HistoricalFacts.model_validate(facts).derive(data)
    first = next(row for row in captures if row["poolId"] == POOL)
    assert not any(row["name"] == PAST for row in first["offers"])


def test_exact_unrestriction_boundary_is_explicit_and_inclusive(historical_inputs):
    data, facts = historical_inputs
    facts["characters"][1]["unrestrictedTime"] = NOW - 86400
    captures, _ = HistoricalFacts.model_validate(facts).derive(data)
    assert PAST in {row["name"] for row in next(row for row in captures if row["poolId"] == POOL)["offers"]}
    facts["characters"][1]["unrestrictedTime"] += 1
    captures, _ = HistoricalFacts.model_validate(facts).derive(data)
    assert PAST not in {row["name"] for row in next(row for row in captures if row["poolId"] == POOL)["offers"]}


@pytest.mark.parametrize("fault", ["missing-pool", "extra-modern-pool", "duplicate-pool", "missing-character",
    "duplicate-character", "wrong-character-name", "wrong-pool-name", "wrong-family", "bad-price",
    "bad-capacity", "reversed-release", "missing-boundary", "boundary-type", "crosses-discount", "weighted-contradiction"])
def test_incomplete_or_contradictory_facts_never_fall_back_to_default_goods(historical_inputs, fault):
    data, facts = historical_inputs
    if fault == "missing-pool":
        facts["pools"].pop()
    elif fault == "extra-modern-pool":
        facts["pools"].append({**facts["pools"][0], "poolId": BOUNDARY})
    elif fault == "duplicate-pool":
        facts["pools"].append(dict(facts["pools"][0]))
    elif fault == "missing-character":
        facts["characters"].pop()
    elif fault == "duplicate-character":
        facts["characters"].append(dict(facts["characters"][0]))
    elif fault == "wrong-character-name":
        facts["characters"][0]["name"] = "Unknown name"
    elif fault == "wrong-pool-name":
        facts["pools"][0]["poolName"] = "Different edition"
    elif fault == "wrong-family":
        facts["pools"][0]["family"] = "spring"
    elif fault == "bad-price":
        facts["sixStarPrice"] = 200
    elif fault == "bad-capacity":
        facts["availCount"] = 1
    elif fault == "reversed-release":
        facts["characters"][0]["unrestrictedTime"] = NOW - 2 * 86400
    elif fault == "missing-boundary":
        data.headhunting.pools.pop(BOUNDARY)
    elif fault == "boundary-type":
        data.headhunting.pools[BOUNDARY]["rule_type"] = "DOUBLE"
    elif fault == "crosses-discount":
        data.headhunting.pools[POOL]["limited"]["coin_end"] = EXPIRY + 86400
    else:
        data.headhunting.pools[POOL]["limited"]["weights"] = {"char_limited_qa_5_3": 500}
    with pytest.raises(ValueError):
        HistoricalFacts.model_validate(facts).derive(data)
