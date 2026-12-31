"""Read caller-selected, previously accepted local bootstrap copies without hashing.

The reference is a trust input, not a new import or signature verification.
Every frozen byte is rechecked against both distinct local files before use.
"""

import json
import re
from pathlib import Path
from types import MappingProxyType

from terralocal.server.compatibility.profile import ClientCompatibilityProfile

DOCUMENT_NAMES = frozenset(
    {"network", "network_android", "remote", "remote_android", "sdk_app", "sdk_products"}
)
TEXT_FILES = MappingProxyType({"cadpa_age": "cadpa-age.txt"})
PROFILE_LIMIT = 64 * 1024
SOURCES_LIMIT = 256 * 1024
DOCUMENT_LIMIT = 2 * 1024 * 1024
TEXT_LIMIT = 64 * 1024


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("冻结启动配置含重复字段")
        result[key] = value
    return result


def _nonfinite(_value):
    raise ValueError("冻结启动配置含非有限数字")


def _json(raw):
    value = json.loads(raw, object_pairs_hook=_unique, parse_constant=_nonfinite)
    if type(value) is not dict:
        raise ValueError("冻结启动配置需要对象")
    return value


def _read(path, limit):
    if path.is_symlink() or path.is_junction() or not path.is_file():
        raise ValueError("冻结启动配置只接受普通文件")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("冻结启动配置文件超过上限")
    return raw


class AcceptedBootstrapSnapshot:
    """An immutable local byte comparison with explicitly inherited identifiers."""

    def __init__(
        self, directory: Path, reference: Path, *, profile_id: str, expected_gamedata_hash: str | None
    ):
        if not isinstance(profile_id, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", profile_id
        ):
            raise ValueError("冻结启动配置标识无效")
        directory, reference = Path(directory), Path(reference)
        if any(
            path.is_symlink() or path.is_junction() or not path.is_dir() for path in (directory, reference)
        ):
            raise ValueError("冻结启动配置需要独立的普通数据目录")
        self.directory, self.reference = directory.resolve(), reference.resolve()
        if self.directory == self.reference or self.directory.samefile(self.reference):
            raise ValueError("冻结启动参考目录不能与目标相同")
        self.profile_id, self.expected_gamedata_hash = profile_id, expected_gamedata_hash
        bodies, limits = {}, {}

        def capture(relative, limit):
            paths = [root / relative for root in (self.directory, self.reference)]
            for root, path in zip((self.directory, self.reference), paths):
                if any(
                    part.is_symlink() or part.is_junction()
                    for part in (path, *path.parents)
                    if part != root.parent
                ):
                    raise ValueError("冻结启动配置不接受目录链接")
                if not path.resolve().is_relative_to(root):
                    raise ValueError("冻结启动配置离开所选目录")
            first, second = (_read(path, limit) for path in paths)
            if paths[0].samefile(paths[1]) or first != second:
                raise ValueError("冻结启动配置与独立已验副本不同")
            bodies[str(relative)] = first
            limits[str(relative)] = limit
            return first

        profile_relative = Path("profiles") / f"{profile_id}.json"
        profile = ClientCompatibilityProfile.model_validate(_json(capture(profile_relative, PROFILE_LIMIT)))
        if profile.id != profile_id or profile.gamedata_hash != expected_gamedata_hash:
            raise ValueError("冻结启动配置与明确版本绑定不符")
        base = Path("client/bootstrap") / profile_id
        sources = _json(capture(base / "sources.json", SOURCES_LIMIT))
        names = set(sources) & (DOCUMENT_NAMES | TEXT_FILES.keys())
        if not names:
            raise ValueError("冻结启动配置没有已知文档")
        for name in sorted(names):
            source = sources[name]
            if (
                type(source) is not dict
                or not isinstance(source.get("sha256"), str)
                or not re.fullmatch("[a-f0-9]{64}", source["sha256"])
            ):
                raise ValueError("冻结启动文档缺少已记录的来源标识")
            if name in TEXT_FILES:
                body = capture(base / TEXT_FILES[name], TEXT_LIMIT)
                body.decode("utf-8-sig")
            else:
                _json(capture(base / f"{name}.json", DOCUMENT_LIMIT))
        self._profile_relative, self._base = profile_relative, base
        self._bodies, self._limits = MappingProxyType(bodies), MappingProxyType(limits)

    def require_binding(self, settings):
        if (Path(settings.data_dir).resolve(), settings.client_profile, settings.gamedata_hash) != (
            self.directory,
            self.profile_id,
            self.expected_gamedata_hash,
        ):
            raise ValueError("冻结启动副本不属于当前目录、客户端或GameData")

    def verify_current(self):
        for root in (self.directory, self.reference):
            if root.is_symlink() or root.is_junction() or not root.is_dir() or root.resolve() != root:
                raise ValueError("冻结启动目录在加载后改变")
            for relative, expected in self._bodies.items():
                path = root / relative
                if any(
                    part.is_symlink() or part.is_junction()
                    for part in path.parents
                    if part.is_relative_to(root)
                ):
                    raise ValueError("冻结启动配置目录在加载后改变")
                if _read(path, self._limits[relative]) != expected:
                    raise ValueError("冻结启动配置内容在加载后改变")
        if any((self.directory / relative).samefile(self.reference / relative) for relative in self._bodies):
            raise ValueError("冻结启动目标与参考不再是独立文件")

    def profile(self):
        self.verify_current()
        return ClientCompatibilityProfile.model_validate(_json(self._bodies[str(self._profile_relative)]))

    def sources(self):
        self.verify_current()
        return _json(self._bodies[str(self._base / "sources.json")])

    def body(self, name):
        if name not in DOCUMENT_NAMES and name not in TEXT_FILES:
            raise ValueError("未知冻结启动文档")
        self.verify_current()
        filename = TEXT_FILES[name] if name in TEXT_FILES else f"{name}.json"
        try:
            return self._bodies[str(self._base / filename)]
        except KeyError as error:
            raise FileNotFoundError("缺少冻结启动文档") from error
