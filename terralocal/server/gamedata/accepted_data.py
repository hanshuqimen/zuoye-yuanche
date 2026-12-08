"""Load a snapshot by exact comparison to a caller-selected accepted copy.

The caller is responsible for selecting an independently accepted reference.
This does not establish a new cryptographic identity or validate a new import.
The normal GameData checksum entry point remains the default.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import MappingProxyType

from terralocal.server.gamedata.table_identity import TableIdentity, encoded

MAX_TABLE_BYTES = 128 * 1024 * 1024


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("已验副本包含重复JSON字段")
        result[key] = value
    return result


def _nonfinite(value):
    raise ValueError("已验副本不能包含非有限JSON数字")


def _decode(raw):
    try:
        return json.loads(raw, object_pairs_hook=_unique, parse_constant=_nonfinite)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("已验副本JSON无法读取") from exc


def _read(path):
    if path.is_symlink() or path.is_junction() or not path.is_file():
        raise ValueError("已验副本只接受普通文件")
    if path.stat().st_size > MAX_TABLE_BYTES:
        raise ValueError("GameData 单表超过 128 MiB")
    raw = path.read_bytes()
    if len(raw) > MAX_TABLE_BYTES:
        raise ValueError("GameData 单表超过 128 MiB")
    return raw


class AcceptedDataSnapshot:
    """Immutable input bytes, rechecked against both files on verification.

    No files are written. Identical bytes inherit the reference's recorded
    identity; they are not described as newly SHA-verified. Content parsing,
    table counts and domain references are still validated by GameData.verify.
    """

    def __init__(self, directory: Path, reference: Path, *, expected_hash: str):
        from terralocal.server.gamedata.repository import validate_manifest_shape

        directory, reference = Path(directory), Path(reference)
        if any(path.is_symlink() or path.is_junction() or not path.is_dir() for path in (directory, reference)):
            raise ValueError("已验副本需要两个独立普通目录")
        self.directory, self.reference = directory.resolve(), reference.resolve()
        if self.directory == self.reference or self.directory.samefile(self.reference):
            raise ValueError("已验副本不能与待加载目录相同")
        manifest_bytes = _read(self.directory / "manifest.json")
        reference_manifest = _read(self.reference / "manifest.json")
        if (self.directory / "manifest.json").samefile(self.reference / "manifest.json"):
            raise ValueError("GameData 待加载manifest与已验副本不能为同一文件")
        if manifest_bytes != reference_manifest:
            raise ValueError("GameData manifest 与已验副本字节不同")
        manifest = validate_manifest_shape(_decode(manifest_bytes))
        if (manifest["hash"] != expected_hash or self.directory.name != expected_hash
                or self.reference.name != expected_hash):
            raise ValueError("GameData 已验副本身份或目录不匹配")
        bodies = {"manifest": manifest_bytes}
        for name in manifest["tables"]:
            path, accepted_path = self.directory / (name + ".json"), self.reference / (name + ".json")
            body, accepted_body = _read(path), _read(accepted_path)
            if path.samefile(accepted_path):
                raise ValueError("GameData 待加载表与已验副本不能为同一文件")
            if body != accepted_body:
                raise ValueError(f"GameData 表与已验副本字节不同：{name}")
            bodies[name] = body
        self._bodies = MappingProxyType(bodies)
        self.expected_hash = expected_hash

    @property
    def manifest(self):
        return _decode(self._bodies["manifest"])

    def verify_current(self):
        for directory in (self.directory, self.reference):
            if directory.is_symlink() or directory.is_junction() or not directory.is_dir():
                raise ValueError("GameData 已验副本目录在加载后改变")
            for name, body in self._bodies.items():
                if _read(directory / (name + ".json")) != body:
                    raise ValueError(f"GameData 已验副本内容在加载后改变：{name}")

    def table(self, name):
        if name == "manifest" or name not in self._bodies:
            raise ValueError("已验副本缺少所选表")
        return _decode(self._bodies[name])

    def identity(self, name, table):
        original = self.table(name)
        if original != table:
            raise ValueError("已验副本的内存表内容已改变")
        return TableIdentity(name, self.manifest["tables"][name], encoded(original))

    def require_tables(self, tables, *, version):
        manifest = self.manifest
        if version != manifest["version"] or tables.keys() != manifest["tables"].keys():
            raise ValueError("已验副本的表集合或版本不同")
        if any(table != self.table(name) for name, table in tables.items()):
            raise ValueError("已验副本的完整表内容不同")
        return manifest["hash"]
