"""Explicit, version-bound contract/model storefronts; never infer offers from rarity."""

import json
import uuid
from typing import Literal

from pydantic import Field, model_validator

from terralocal.server.api.schemas import Command, Identifier
from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.gamedata.voucher_shop import Hash

LIMIT = 2_000_000_000


class Bundle(Command):
    id: Identifier
    type: Literal["CHAR", "MATERIAL"]
    count: int = Field(ge=1, le=LIMIT)


class Offer(Command):
    goodId: Identifier
    startTime: int = Field(ge=0, le=MAX_TIMESTAMP)
    endTime: int | None = Field(default=None, ge=0, le=MAX_TIMESTAMP)
    availCount: int = Field(ge=-1, le=LIMIT)
    item: Bundle
    price: int = Field(ge=1, le=LIMIT)
    sortId: int = Field(ge=0, le=LIMIT)

    @model_validator(mode="after")
    def coherent(self):
        if self.endTime is not None and self.endTime < self.startTime:
            raise ValueError("兑换商品的结束时间早于开始时间")
        return self

    def active(self, at):
        return self.startTime <= at and (self.endTime is None or at <= self.endTime)

    def wire(self, shop, coin):
        result = self.model_dump(exclude_none=True)
        if shop == "LMTGS":
            result["price"] = {"id": coin, "type": "LMTGS_COIN", "count": self.price}
        return result


class Cycle(Command):
    shop: Literal["LMTGS", "EPGS"]
    period: Identifier
    poolId: Identifier | None = None
    currencyId: Identifier
    startTime: int = Field(ge=0, le=MAX_TIMESTAMP)
    endTime: int | None = Field(default=None, ge=0, le=MAX_TIMESTAMP)
    provenance: str = Field(min_length=1, max_length=4096)
    newFlag: list[Identifier] = Field(max_length=256)
    goodList: list[Offer] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def coherent(self):
        ids = [row.goodId for row in self.goodList]
        if (len(ids) != len(set(ids)) or len(self.newFlag) != len(set(self.newFlag))
                or set(self.newFlag) - set(ids)
                or self.endTime is not None and self.endTime < self.startTime
                or any(row.startTime < self.startTime or self.endTime is not None
                       and (row.endTime is None or row.endTime > self.endTime) for row in self.goodList)):
            raise ValueError("兑换目录商品、提示或销售窗口不一致")
        return self

    def active(self, at):
        return self.startTime <= at and (self.endTime is None or at <= self.endTime)


class ExchangeCatalog(Command):
    schema_version: Literal[1]
    gamedata_hash: Hash
    client_profile: Identifier
    catalog_id: Identifier
    provenance: str = Field(min_length=1, max_length=4096)
    cycles: list[Cycle] = Field(min_length=1, max_length=128)

    def validate_data(self, data, profile):
        if self.gamedata_hash != data.manifest["hash"] or self.client_profile != profile:
            raise ValueError("兑换目录与当前 GameData 或客户端配置不一致")
        keys = [(c.shop, c.period) for c in self.cycles]
        ids = [row.goodId for c in self.cycles for row in c.goodList]
        if len(keys) != len(set(keys)) or len(ids) != len(set(ids)):
            raise ValueError("兑换周期和商品标识必须唯一，不能用新周期重置同一商品")
        for cycle in self.cycles:
            if cycle.shop == "LMTGS":
                pool = data.headhunting.pools.get(cycle.poolId)
                cfg = pool.get("limited") if pool and pool["rule_type"] == "LIMITED" else None
                if (cfg is None or cycle.period != cycle.poolId or cycle.currencyId != cfg["coin"]
                        or (cycle.startTime, cycle.endTime) != (cfg["coin_start"], cfg["coin_end"])):
                    raise ValueError("契约商品必须绑定具体限定池、契约和真实兑换期")
                up = {char for rarity, chars in pool["up"].items() if rarity >= 4 for char in chars}
                if not up <= {row.item.id for row in cycle.goodList}:
                    raise ValueError("契约清单缺少当期五星或六星提升干员")
            elif (cycle.period != "permanent" or cycle.poolId is not None
                  or cycle.currencyId != "EPGS_COIN" or cycle.endTime is not None):
                raise ValueError("参数模型商店为明确的永久目录，不能推算月度重置")
            expected = "LMTGS_COIN" if cycle.shop == "LMTGS" else "EPGS_COIN"
            if data.item(cycle.currencyId)["itemType"] != expected:
                raise ValueError("兑换商店币种类型不一致")
            for row in cycle.goodList:
                if row.item.type != data.item(row.item.id)["itemType"]:
                    raise ValueError("兑换奖励类型与导入数据不同")
                if cycle.shop == "LMTGS":
                    if (row.item.type != "CHAR" or row.item.count != 1
                            or data.character(row.item.id).get("isNotObtainable")
                            or data.character(row.item.id).get("rarity") not in {"TIER_5", "TIER_6"}):
                        raise ValueError("契约商品必须为明确可获得的五星或六星干员")
                    token = data.character(row.item.id).get("potentialItemId")
                    if not token or data.item(token)["itemType"] != "MATERIAL":
                        raise ValueError("契约干员缺少普通获得信物")
                elif row.item.type != "MATERIAL":
                    raise ValueError("参数模型目录只接已核实的材料商品")

    def binding(self, cycle):
        # Store exact bounded JSON, rather than computing a digest of a file.
        return {"gamedata_hash": self.gamedata_hash, "client_profile": self.client_profile,
                "cycle": cycle.model_dump()}

    def cycle(self, shop, period):
        return next((c for c in self.cycles if (c.shop, c.period) == (shop, period)), None)

    def summary(self):
        return {"catalog_id": self.catalog_id, "gamedata_hash": self.gamedata_hash,
                "client_profile": self.client_profile,
                "cycles": [{"shop": c.shop, "period": c.period, "offers": len(c.goodList),
                            "startTime": c.startTime, "endTime": c.endTime} for c in self.cycles]}


def read_catalog(path, data, profile):
    if path.is_symlink() or path.is_junction() or path.stat().st_size > 4_000_000:
        raise ValueError("兑换目录文件类型或大小无效")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("兑换目录包含重复 JSON 字段")
            result[key] = value
        return result

    result = ExchangeCatalog.model_validate(json.loads(path.read_text("utf-8-sig"), object_pairs_hook=unique))
    result.validate_data(data, profile)
    return result


def write_catalog(source, folder):
    """Preserve prior local input using new names; no file digest is computed."""
    from terralocal.server.domain.gacha_exchange import preflight
    from terralocal.server.gamedata.drops import atomic_write

    active, snapshots = folder / "gacha_exchange.json", folder / "gacha-exchange-catalogs"
    if any(path.is_symlink() or path.is_junction() for path in (folder, active, snapshots)):
        raise ValueError("兑换目录和快照不能使用链接")
    preflight(source, folder / "terralocal.sqlite3")
    raw = (source.model_dump_json(indent=2) + "\n").encode()
    previous = None
    if active.exists():
        if active.stat().st_size > 4_000_000:
            raise ValueError("原兑换目录超过大小限制")
        previous = active.read_bytes()
        if previous == raw:
            return active
    snapshots.mkdir(parents=True, exist_ok=True)
    if previous is not None:
        atomic_write(snapshots / ("previous-" + str(uuid.uuid4()) + ".json"), previous)
    saved = snapshots / ("catalog-" + str(uuid.uuid4()) + ".json")
    atomic_write(saved, raw)
    atomic_write(active, raw)
    return saved
