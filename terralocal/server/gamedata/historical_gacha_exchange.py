"""Bound pre-discount exchanges derived from explicit historical rule facts.

This is a dated derivation, not an observed server response or a default price
for unknown pools. Later pools must retain their explicit announced offers.
"""

from typing import Literal

from pydantic import Field, model_validator

from terralocal.server.api.schemas import Command, Identifier
from terralocal.server.domain.clock import MAX_TIMESTAMP

Family = Literal["celebration", "spring", "summer"]


class CharacterFact(Command):
    charId: Identifier
    name: str = Field(min_length=1, max_length=96)
    family: Family
    debutTime: int = Field(ge=0, le=MAX_TIMESTAMP)
    unrestrictedTime: int = Field(ge=0, le=MAX_TIMESTAMP)
    source: str = Field(min_length=1, max_length=2048)

    @model_validator(mode="after")
    def ordered(self):
        if self.debutTime >= self.unrestrictedTime:
            raise ValueError("历史限定的解限日期必须晚于初次登场")
        return self


class PoolFact(Command):
    poolId: Identifier
    poolName: str = Field(min_length=1, max_length=128)
    family: Family
    source: str = Field(min_length=1, max_length=2048)


class HistoricalFacts(Command):
    schema_version: Literal[1]
    policy: Literal["cn-pre-20240501-contract-exchange"]
    policySource: str = Field(min_length=1, max_length=2048)
    discountBoundaryPool: Literal["LIMITED_50_0_1"]
    sixStarPrice: Literal[300]
    fiveStarPrice: Literal[75]
    availCount: Literal[-1]
    characters: list[CharacterFact] = Field(min_length=1, max_length=64)
    pools: list[PoolFact] = Field(min_length=1, max_length=64)

    def derive(self, data):
        catalog = data.headhunting.pools
        boundary = catalog.get(self.discountBoundaryPool)
        if boundary is None or boundary["rule_type"] != "LIMITED":
            raise ValueError("历史兑换规则缺少实际导入的首次降价边界池")
        cutoff = boundary["limited"]["coin_start"]
        eligible_pools = {key: pool for key, pool in catalog.items()
                          if pool["rule_type"] == "LIMITED" and pool["limited"]["coin_start"] < cutoff}
        if any(pool["limited"]["coin_end"] >= cutoff for pool in eligible_pools.values()):
            raise ValueError("历史规则不得跨越首次降价生效期")
        facts = {row.poolId: row for row in self.pools}
        characters = {row.charId: row for row in self.characters}
        if (len(facts) != len(self.pools) or set(facts) != set(eligible_pools)
                or len(characters) != len(self.characters)
                or set(characters) != {pool["limited"]["extra_char"] for pool in eligible_pools.values()}):
            raise ValueError("历史规则必须完整提供降价前具体池及全部限定身份，不能静默缺省")
        definitions = {row["gachaPoolId"]: row for row in data.table("gacha_table")["gachaPoolClient"]}
        for ident, fact in characters.items():
            definition = data.character(ident)
            if (not ident.startswith("char_") or definition.get("name") != fact.name
                    or definition.get("rarity") != "TIER_6" or definition.get("isNotObtainable")
                    or data.item(ident)["itemType"] != "CHAR"):
                raise ValueError("历史限定身份、名字或可获得性与本版不一致")
        captures, audit = [], []
        for key, pool in sorted(eligible_pools.items(), key=lambda item: (item[1]["limited"]["coin_start"], item[0])):
            fact, at = facts[key], pool["limited"]["coin_start"]
            target = characters[pool["limited"]["extra_char"]]
            if (fact.poolName != definitions[key].get("gachaPoolName") or target.family != fact.family
                    or target.debutTime >= pool["limited"]["coin_end"]):
                raise ValueError("具体历史池名称、系列或登场日期不一致")
            historical = [row for row in characters.values()
                          if row.family == fact.family and row.unrestrictedTime <= at]
            available = set(pool["up"][5]) | {row.charId for row in historical}
            if not set(pool["limited"]["weights"]) <= available:
                raise ValueError("历史限定权重与系列/解限资格相矛盾")
            # Explicit source prices apply only inside the fully bound dated
            # policy. Modern 200-price changes cannot fall through this path.
            offers = [{"name": data.character(ident)["name"], "price": self.sixStarPrice}
                      for ident in pool["up"][5]]
            offers += [{"name": row.name, "price": self.sixStarPrice}
                       for row in sorted(historical, key=lambda row: (row.debutTime, row.charId))
                       if row.charId not in pool["up"][5]]
            offers += [{"name": data.character(ident)["name"], "price": self.fiveStarPrice}
                       for ident in pool["up"].get(4, [])]
            refs = [fact.source, self.policySource] + [row.source for row in historical]
            provenance = "; ".join(dict.fromkeys(refs)) + "; derived dated eligibility, not server goods observation"
            captures.append({"poolId": key, "poolName": fact.poolName, "source": provenance,
                             "availCount": self.availCount, "offers": offers})
            audit.append({"poolId": key, "family": fact.family, "exchangeStart": at,
                          "historicalEligible": sorted(row.charId for row in historical),
                          "upSix": list(pool["up"][5]), "upFive": list(pool["up"].get(4, [])),
                          "offers": len(offers), "firstDiscountBoundary": cutoff,
                          "method": "explicit pre-discount rule + complete family/release facts + imported UP"})
        return captures, audit
