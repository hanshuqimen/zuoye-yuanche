"""Explicit additive information batches over an unchanged frozen GameData.

Every accepted predecessor is reconstructed from the same ordered batches.
Historical account/battle/claim bindings keep their original fingerprints;
neither changed old seasons nor omitted previously used batches are accepted.
"""

import copy
import json
from pathlib import Path

from terralocal.server.gamedata.crisis_v2_catalog import (
    CLIENT_ELF_SHA256,
    INFO_FIELDS,
    SERVER_TABLE,
    CrisisV2Catalog,
)

MAX_BYTES = 32 * 1024 * 1024


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("危机合约补充信息包含重复JSON字段")
        result[key] = value
    return result


def _nonfinite(value):
    raise ValueError("危机合约补充信息包含非有限数字")


def compile_catalog(data, document):
    if (data is None or SERVER_TABLE not in data.manifest["tables"]
            or type(document) is not dict
            or set(document) != {"schema", "data_hash", "data_version", "client_elf_sha256", "batches"}
            or type(document["schema"]) is not int or document["schema"] != 1
            or document["data_hash"] != data.manifest["hash"]
            or document["data_version"] != data.manifest["version"]
            or document["client_elf_sha256"] != CLIENT_ELF_SHA256
            or type(document["batches"]) is not list or not 1 <= len(document["batches"]) <= 32):
        raise ValueError("危机合约补充信息缺少明确的基础版本、客户端或追加批次")
    source = copy.deepcopy(data.table(SERVER_TABLE))
    catalog = CrisisV2Catalog(data)
    for batch in document["batches"]:
        if (type(batch) is not dict or set(batch) != {"source", "infos"}
                or type(batch["source"]) is not str or not 1 <= len(batch["source"].strip()) <= 4096
                or type(batch["infos"]) is not list or not 1 <= len(batch["infos"]) <= 16):
            raise ValueError("危机合约追加批次必须包含来源和完整赛季info对象")
        for info in batch["infos"]:
            if (type(info) is not dict or set(info) != INFO_FIELDS or type(info["seasonId"]) is not str
                    or not info["seasonId"] or info["seasonId"] in source["seasons"]):
                raise ValueError("危机合约追加赛季重复、覆盖旧来源或缺少完整info")
            source["seasons"][info["seasonId"]] = {"info": copy.deepcopy(info), "source": batch["source"]}
        catalog = CrisisV2Catalog(data, source=source, predecessor=catalog)
    return catalog


def read_document(path: Path):
    if path.is_symlink() or path.is_junction() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("危机合约补充信息必须是大小受限的普通文件")
    raw = path.read_bytes()
    if len(raw) > MAX_BYTES:
        raise ValueError("危机合约补充信息超出大小限制")
    try:
        return json.loads(raw, object_pairs_hook=_pairs, parse_constant=_nonfinite)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("危机合约补充信息JSON无效") from exc


def read_catalog(path: Path, data):
    return compile_catalog(data, read_document(path))
