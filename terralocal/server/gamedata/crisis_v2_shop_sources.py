"""Explicit additive native-shop supply over a preserved, version-bound base.

    Source changes cannot silently replace any previous offer or reset stock.
    Only predecessor catalogs reconstructed from this exact batch chain are
    admitted for saved ledgers and backup configuration metadata.
"""

import json
from pathlib import Path
from typing import Literal

from pydantic import Field

from terralocal.server.api.schemas import Command
from terralocal.server.gamedata.crisis_v2 import CLIENT_ELF_SHA256
from terralocal.server.gamedata.crisis_v2_shop import Catalog, Hash, SeasonSupply
from terralocal.server.protocol.crisis_v2_shop import PermanentGood, ProgressGood
from terralocal.server.protocol.crisis_v2_state import Key, Timestamp

MAX_BYTES = 8 * 1024 * 1024


class Batch(Command):
    source: str = Field(min_length=1, max_length=4096)
    catalog_id: Key
    permanent: list[PermanentGood] = Field(max_length=4096)
    seasons: dict[Key, SeasonSupply] = Field(max_length=256)
    progress: dict[Key, list[ProgressGood]] = Field(max_length=4096)
    introduced_at: dict[Key, Timestamp] = Field(max_length=4096)


class Sources(Command):
    schema_version: Literal[1]
    data_hash: Hash
    data_version: str = Field(min_length=1, max_length=4096)
    client_profile: Key
    client_elf_sha256: Literal[CLIENT_ELF_SHA256]
    base_catalog_hash: Hash
    batches: list[Batch] = Field(min_length=1, max_length=32)


def compile_catalog(data, client_profile, base, document):
    if (type(base) is not Catalog or type(document) is not dict
            or type(document.get("schema_version")) is not int):
        raise ValueError("原版商店补充来源需要明确的原目录和版本")
    sources = Sources.model_validate(document)
    if (sources.data_hash != data.manifest["hash"] or sources.data_version != data.manifest["version"]
            or sources.client_profile != client_profile or sources.base_catalog_hash != base.fingerprint):
        raise ValueError("原版商店补充来源与基础数据、客户端或原目录不同")
    base.validate_data(data, client_profile)
    current = base
    identifiers = {base.catalog_id}
    for batch in sources.batches:
        if (not batch.source.strip() or batch.catalog_id in identifiers
                or not (batch.permanent or batch.seasons or batch.progress)
                or any(not supply.goods for supply in batch.seasons.values())):
            raise ValueError("原版商店追加需要非空来源、独立目录标识和实际商品")
        identifiers.add(batch.catalog_id)
        if current.seasons.keys() & batch.seasons.keys() or current.progress.keys() & batch.progress.keys():
            raise ValueError("原版商店追加不能覆盖旧赛季或分档")
        if set(batch.introduced_at) != {row.goodId for row in batch.permanent}:
            raise ValueError("原版商店新永久商品必须逐项提供明确显示时间")
        value = current.model_dump()
        value.update(catalog_id=batch.catalog_id, mode="reconstruction", provenance=batch.source,
            permanent=[*value["permanent"], *(row.model_dump() for row in batch.permanent)],
            seasons=value["seasons"] | {key: row.model_dump() for key, row in batch.seasons.items()},
            progress=value["progress"] | {
                key: [row.model_dump() for row in rows] for key, rows in batch.progress.items()},
            introduced_at=current.introduced_at | batch.introduced_at)
        if current.historical is not None:
            value["historical"]["introduced_at"].update(batch.introduced_at)
        extended = Catalog.model_validate(value)
        extended.validate_data(data, client_profile)
        extended.bind_predecessor(current)
        current = extended
    return current


def read_document(path: Path):
    if path.is_symlink() or path.is_junction() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("原版商店追加来源必须为大小受限的普通文件")

    def pairs(values):
        result = {}
        for key, value in values:
            if key in result:
                raise ValueError("原版商店追加来源含重复JSON字段")
            result[key] = value
        return result

    def nonfinite(value):
        raise ValueError("原版商店追加来源含非有限数字")

    try:
        return json.loads(path.read_bytes(), object_pairs_hook=pairs, parse_constant=nonfinite)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("原版商店追加来源JSON无效") from exc


def read_catalog(path, data, client_profile, base):
    return compile_catalog(data, client_profile, base, read_document(path))
