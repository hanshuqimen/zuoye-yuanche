"""Explicit clue input over an unchanged frozen base GameData.

The source is trusted local configuration, not official authentication. Its
version and rule binding are distinct from the base manifest's file identities.
"""
import json
import re
from dataclasses import dataclass
from pathlib import Path

from terralocal.server.gamedata.building_meeting import MeetingRules
from terralocal.server.gamedata.repository import fingerprint

MAX_BYTES = 16 * 1024 * 1024
KEYS = {'schema', 'data_hash', 'data_version', 'source_id', 'source_revision', 'clue_data'}


@dataclass(frozen=True)
class MeetingSource:
    data_hash: str
    data_version: str
    id: str
    revision: str
    rules: MeetingRules
    hash: str
    _definition: str

    def definition(self):
        return json.loads(self._definition)


def compile_source(data, document):
    if (data is None or type(document) is not dict or set(document) != KEYS
            or type(document['schema']) is not int or document['schema'] != 1
            or type(document['data_hash']) is not str or document['data_hash'] != data.manifest['hash']
            or type(document['data_version']) is not str or document['data_version'] != data.manifest['version']
            or type(document['source_id']) is not str
            or re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,63}', document['source_id']) is None
            or type(document['source_revision']) is not str
            or re.fullmatch(r'[0-9a-f]{40}', document['source_revision']) is None):
        raise ValueError('会客室补充来源缺少明确匹配的基础版本和来源标识')
    if 'clue_data' in data.manifest['tables']:
        raise ValueError('基础GameData已有线索表，不能以补充来源覆盖')
    if 'building_data' not in data.manifest['tables'] or getattr(data, 'construction_catalog', None) is None:
        raise ValueError('会客室补充来源缺少已验证的基建目录')
    rules = MeetingRules(data.table('building_data'), document['clue_data'], data.items,
                         data_hash=data.manifest['hash'])
    definition = {'schema': 'building-meeting-source-v1', 'data_hash': document['data_hash'],
        'data_version': document['data_version'], 'source_id': document['source_id'],
        'source_revision': document['source_revision'], 'catalog_hash': rules.hash,
        'policy': 'explicit-local-supplement-without-base-table-overrides'}
    return MeetingSource(document['data_hash'], document['data_version'], document['source_id'],
        document['source_revision'], rules, fingerprint(definition),
        json.dumps(definition, ensure_ascii=False, allow_nan=False))


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('会客室补充来源包含重复JSON字段')
        result[key] = value
    return result


def _nonfinite(value):
    raise ValueError('会客室补充来源包含非有限数字')


def read_source(path: Path, data):
    if path.is_symlink() or path.is_junction() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError('会客室补充来源必须是大小受限的普通文件')
    raw = path.read_bytes()
    if len(raw) > MAX_BYTES:
        raise ValueError('会客室补充来源超过大小限制')
    try:
        document = json.loads(raw, object_pairs_hook=_pairs, parse_constant=_nonfinite)
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError('会客室补充来源JSON无效') from error
    return compile_source(data, document)
