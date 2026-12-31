"""Explicit, previously accepted local APK reference for bytewise admission.

The inherited APK identifier is a trust input, not a newly computed digest.
Package/device/resource/TLS admission still belongs to AndroidTransport.
"""

from contextlib import contextmanager
from pathlib import Path
from stat import S_ISREG

from terralocal.launcher.client_binding import expected_apk
from terralocal.server.compatibility.profile import native_profile

APK_LIMIT = 4 * 1024 * 1024 * 1024


def _state(value):
    return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns


class AcceptedApkReference:
    """Bind one trusted ordinary reference file to the selected local setup."""

    def __init__(self, settings, path: Path, *, apk_identity: str):
        if (
            native_profile(settings.client_profile) not in {"cn-android-2.7.71", "cn-android-2.7.71-display"}
            or apk_identity != expected_apk(settings.client_profile)
        ):
            raise ValueError("已接受APK参考与明确客户端版本不符")
        self.path = Path(path).absolute()
        self.binding = (Path(settings.data_dir).resolve(), settings.client_profile, settings.gamedata_hash)
        self.apk_identity = apk_identity
        self._initial = self._current()
        with self.path.open("rb") as stream:
            if stream.read(4) != b"PK\x03\x04":
                raise ValueError("已接受APK参考不是已支持的本地ZIP文件")

    def _current(self):
        if any(part.is_symlink() or part.is_junction() for part in (self.path, *self.path.parents)):
            raise ValueError("已接受APK参考不允许文件或目录链接")
        value = self.path.stat()
        if not S_ISREG(value.st_mode) or not 4 <= value.st_size <= APK_LIMIT:
            raise ValueError("已接受APK参考需要有界普通文件")
        return _state(value)

    def require_binding(self, settings):
        if (
            (Path(settings.data_dir).resolve(), settings.client_profile, settings.gamedata_hash) != self.binding
            or expected_apk(settings.client_profile) != self.apk_identity
            or self._current() != self._initial
        ):
            raise ValueError("已接受APK参考、版本或数据目录在选择后改变")
        return self.path, self._initial, self.apk_identity

    @contextmanager
    def open(self, settings):
        self.require_binding(settings)
        with self.path.open("rb") as stream:
            import os

            if _state(os.fstat(stream.fileno())) != self._initial:
                raise ValueError("已接受APK参考在打开时改变")
            try:
                yield stream, self._initial[2]
            finally:
                if _state(os.fstat(stream.fileno())) != self._initial:
                    raise ValueError("已接受APK参考在比较期间改变")
                self.require_binding(settings)
