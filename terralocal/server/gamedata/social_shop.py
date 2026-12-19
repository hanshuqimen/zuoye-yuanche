"""Version-bound credit supply; the daily random policy is explicitly local."""

import json
from pathlib import Path

from pydantic import Field, model_validator

from terralocal.server.api.schemas import Command, Identifier
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.gamedata.voucher_shop import Bundle, Hash

POLICY = "local-cn-credit-daily-supply-v1"
MAX_TIME = 253_402_271_999


class PoolItem(Command):
    key: Identifier
    item: Bundle
    price: int = Field(ge=1, le=10000)
    rare_discount: int = Field(default=0)

    @model_validator(mode="after")
    def discount_known(self):
        if self.rare_discount not in {0, 95, 99}:
            raise ValueError("信用稀有折扣超出已记录范围")
        return self


class Contract(Command):
    key: Identifier
    order: int = Field(ge=1, le=128)
    character_id: Identifier
    unlock_spend: int = Field(ge=0, le=2_000_000_000)
    price: int = Field(ge=1, le=10000)


class Group(Command):
    id: Identifier
    index: int = Field(ge=1, le=128)
    starts_at: int = Field(ge=0, le=MAX_TIME)
    contracts: list[Contract] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def ordered(self):
        if [r.order for r in self.contracts] != list(range(1, len(self.contracts) + 1)):
            raise ValueError("信用合同必须保留游戏表的连续顺序")
        if [r.unlock_spend for r in self.contracts] != sorted(r.unlock_spend for r in self.contracts):
            raise ValueError("信用合同解锁累计不可回退")
        return self


class Catalog(Command):
    schema_version: int
    policy: str
    gamedata_hash: Hash
    client_profile: Identifier
    provenance: list[str] = Field(min_length=1, max_length=16)
    valid_from: int = Field(ge=0, le=MAX_TIME)
    pool: list[PoolItem] = Field(min_length=10, max_length=128)
    groups: list[Group] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def shape(self):
        if self.schema_version != 1 or self.policy != POLICY:
            raise ValueError("信用供给版本或本地选品策略不支持")
        keys = [r.key for r in self.pool] + [r.key for group in self.groups for r in group.contracts]
        if len(keys) != len(set(keys)) or any(len(key) > 48 for key in keys):
            raise ValueError("信用供给键重复或过长")
        if len({g.id for g in self.groups}) != len(self.groups) or len({g.index for g in self.groups}) != len(self.groups):
            raise ValueError("信用解锁组重复")
        if [(g.starts_at, g.index) for g in self.groups] != sorted((g.starts_at, g.index) for g in self.groups):
            raise ValueError("信用组必须保留实际开放顺序")
        if any(not 1 <= len(text) <= 2048 for text in self.provenance):
            raise ValueError("信用来源记录无效")
        return self

    @property
    def hash(self):
        return fingerprint(self.model_dump())

    def validate_data(self, data, profile):
        if self.gamedata_hash != data.manifest["hash"] or self.client_profile != profile:
            raise ValueError("信用供给不匹配客户端或游戏表")
        if data.item("SOCIAL_PT")["itemType"] != "SOCIAL_PT":
            raise ValueError("信用钱包定义不匹配")
        unique_items = set()
        for offer in self.pool:
            item = data.item(offer.item.id)
            if (item["itemType"] != offer.item.type
                    or offer.item.type not in {"GOLD", "CARD_EXP", "MATERIAL", "TKT_RECRUIT", "TKT_INST_FIN"}
                    or (offer.item.id, offer.item.count) in unique_items):
                raise ValueError("信用普通物品类型、引用或组合重复")
            unique_items.add((offer.item.id, offer.item.count))
            if offer.rare_discount:
                expected = ({("龙门币", 1800), ("基础作战记录", 9)} if offer.rare_discount == 95 else
                            {("龙门币", 3600), ("初级作战记录", 9)})
                if (item["name"], offer.item.count) not in expected:
                    raise ValueError("信用稀有折扣不能套用到其他商品")
            for rate in (50, 75, offer.rare_discount or 50):
                if offer.price * (100 - rate) % 100:
                    raise ValueError("信用折扣需要未实现的价格取整规则")
        actual = data.table("shop_client_table").get("creditUnlockGroup")
        if type(actual) is not dict or set(actual) != {g.id for g in self.groups}:
            raise ValueError("信用供给没有覆盖匹配版本全部解锁组")
        for group in self.groups:
            original = actual[group.id]
            if (original.get("id") != group.id or original.get("index") != str(group.index)
                    or original.get("startDateTime") != group.starts_at
                    or [{"charId": c.character_id, "sortId": c.order, "unlockNum": c.unlock_spend}
                        for c in group.contracts] != original.get("charDict")):
                raise ValueError("信用干员顺序、门槛或开放时刻不匹配游戏表")
            for contract in group.contracts:
                data.character(contract.character_id)


def read_catalog(path, data, profile):
    path = Path(path)
    if path.is_symlink() or path.is_junction() or path.stat().st_size > 1_000_000:
        raise ValueError("信用目录路径或大小无效")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("信用目录包含重复JSON字段")
            result[key] = value
        return result

    value = Catalog.model_validate(json.loads(path.read_text("utf-8-sig"), object_pairs_hook=unique))
    value.validate_data(data, profile)
    return value
