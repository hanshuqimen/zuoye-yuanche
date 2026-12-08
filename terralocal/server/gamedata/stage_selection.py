"""Explicit frozen M33977 definition selection; account entry is separate."""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.retro import RetroCatalog, StageDefinition, _encoded
from terralocal.server.gamedata.stage_validity import StageValidity, timestamp, valid_at
from terralocal.server.gamedata.table_identity import TableIdentity


@dataclass(frozen=True, init=False)
class StageCatalog:
    stages: Mapping[str, StageDefinition]
    validity: Mapping[str, StageValidity | None]
    retro: RetroCatalog | None

    def __init__(self, stage_table, retro: RetroCatalog | None = None, *, base_identity: TableIdentity | None = None):
        if base_identity is not None and type(base_identity) is not TableIdentity:
            raise ValueError("原始关卡表需要明确的已验内容身份")
        if type(stage_table) is not dict or type(stage_table.get("stages")) is not dict:
            raise ValueError("关卡目录缺少原始关卡表")
        times = stage_table.get("stageValidInfo", {})
        if type(times) is not dict or not times.keys() <= stage_table["stages"].keys():
            raise ValueError("原始关卡有效期引用非法")
        if base_identity is not None:
            value = base_identity.require("stage_table", stage_table)
            if retro is not None and retro.base_table_hash != value:
                raise ValueError("归档目录与已验原始关卡表身份不匹配")
        elif retro is not None and retro.base_table_hash != hashlib.sha256(_encoded(stage_table)).hexdigest():
            raise ValueError("归档目录与原始关卡表指纹不匹配")
        stages = {}
        for ident, row in stage_table["stages"].items():
            if type(ident) is not str or type(row) is not dict or row.get("stageId") != ident:
                raise ValueError("原始关卡目录主键非法")
            stages[ident] = StageDefinition(ident, "stage_table", _encoded(row))
        object.__setattr__(self, "stages", MappingProxyType(stages))
        object.__setattr__(self, "validity", MappingProxyType({key: StageValidity.parse(v) for key, v in times.items()}))
        object.__setattr__(self, "retro", retro)

    def select(self, stage_id, at: int) -> StageDefinition | None:
        timestamp(at)
        if stage_id is None or stage_id == "":
            return None
        if type(stage_id) is not str:
            raise ValueError("关卡标识必须为字符串")
        # Missing or valid base validity chooses ONLY the base table, including
        # a failed lookup. A retro entry never replaces a currently valid base.
        if stage_id not in self.validity or valid_at(self.validity[stage_id], at):
            return self.stages.get(stage_id)
        if self.retro is None:
            raise DomainError("RETRO_DATA_MISSING", "原活动已关闭，缺少匹配的常驻归档数据", 503)
        if stage_id not in self.retro.validity or not valid_at(self.retro.validity[stage_id], at):
            return None
        return self.retro.stages.get(stage_id)
