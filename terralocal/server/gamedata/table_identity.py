"""Direct-content bindings to identities supplied by an accepted data snapshot."""

import json
import re
from dataclasses import dataclass


def encoded(table):
    return json.dumps(table, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


@dataclass(frozen=True)
class TableIdentity:
    """An existing identity, not a newly computed checksum or authenticity claim."""

    name: str
    value: str
    payload: bytes

    def __post_init__(self):
        if (type(self.name) is not str or not re.fullmatch(r"[a-z][a-z0-9_]{0,95}", self.name)
                or type(self.value) is not str or not re.fullmatch(r"[0-9a-f]{64}", self.value)
                or type(self.payload) is not bytes):
            raise ValueError("已验表身份格式非法")

    def require(self, name, table):
        if self.name != name or encoded(table) != self.payload:
            raise ValueError("已验表身份与完整内容不同")
        return self.value
