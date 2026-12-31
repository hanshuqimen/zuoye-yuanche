import base64
import re
import subprocess
import threading
from pathlib import Path

import pytest
from test_launcher_android import transport as transport

from terralocal.launcher import android
from terralocal.launcher.accepted_apk import AcceptedApkReference
from terralocal.launcher.client_binding import DEVICE_SERIAL, PACKAGE, expected_apk, private_directory
from terralocal.launcher.client_session import ClientConnectionError


class Device:
    """Authored APK bytes and an ADB boundary; never executes a real command."""

    path = "/data/app/local/base.apk"
    boot = "11111111-1111-4111-8111-111111111111"
    serial = DEVICE_SERIAL
    uid = 10001
    update = "2026-10-12 00:00:00"
    epoch = 10
    tools = True
    resources = True
    collision = False
    cleanup = True

    def __init__(self, owner, body):
        self.owner, self.body = owner, body
        self.calls, self.privileged, self.pushes, self.inputs = [], [], [], []
        self.remote = {}
        self.on_compare = None
        self.on_input = None

    def command(self, *args, probe=False):
        if self.owner.cancel.is_set():
            raise ClientConnectionError("CLIENT_CANCELLED", "Authored cancellation")
        self.calls.append(args)
        assert "sha256sum" not in " ".join(args)
        if args == ("shell", "getprop", "ro.serialno"):
            return self.serial
        if args == ("shell", "cat", "/proc/sys/kernel/random/boot_id"):
            return self.boot
        if args == ("shell", "pm", "path", PACKAGE):
            return "package:" + self.path
        if args == ("shell", "dumpsys", "package", PACKAGE):
            return f"userId={self.uid}\nlastUpdateTime={self.update}"
        if args[:3] == ("shell", "test", "-f"):
            return "" if self.resources else None
        if args[0] == "push":
            raise AssertionError("Accepted reference data must not be pushed to a guest data file")
        assert args[0] == "shell" and len(args) == 2
        guard = f'[ "$(getprop ro.serialno)" = "{DEVICE_SERIAL}" ] || exit 97; '
        assert args[1].startswith(guard)
        if self.serial != DEVICE_SERIAL:
            return None
        command = args[1][len(guard):]
        if "echo TL_APK_TOOLS" in command:
            return "TL_APK_TOOLS" if self.tools else None
        if command.startswith("test -f "):
            return f"{len(self.body)}:{self.epoch}:7"
        if command.startswith("test ! -e "):
            if command.endswith("TL_APK_CLEAN"):
                return "TL_APK_CLEAN" if self.cleanup else None
            return None if self.collision else "TL_APK_NEW"
        raise AssertionError("Unexpected authored command")

    def stream(self, command, path, probe=False):
        if self.owner.cancel.is_set():
            raise ClientConnectionError("CLIENT_CANCELLED", "Authored cancellation")
        self.calls.append(("stream", command, str(path)))
        self.inputs.append((str(path), command))
        encoded = path.read_bytes()
        assert encoded.isascii() and b"\x1a" not in encoded
        expected = base64.b64decode(encoded, validate=True)
        assert base64.b64encode(expected) == encoded
        assert "base64 -d | cmp -s " in command and "trap 'rm -f " in command
        assert "set -o pipefail" in command and "wait $tl_reader" in command
        match = re.search(r"toybox dd if=([^ ]+) bs=(\d+) skip=(\d+) count=(\d+)", command)
        assert match and match[1] == "/data/app/local/base.apk"
        unit, offset, count = (int(match[index]) for index in (2, 3, 4))
        actual = self.body[unit * offset:unit * (offset + count)]
        matches = actual == expected
        if self.on_compare:
            self.on_compare()
        if self.on_input:
            self.on_input()
        if self.owner.cancel.is_set():
            raise ClientConnectionError("CLIENT_CANCELLED", "Authored cancellation")
        return "TL_APK_MATCH" if matches else None

    def root(self, command, probe=False):
        self.privileged.append(command)
        assert command == "id"
        return "uid=0(root)"


def setup_reference(transport, monkeypatch, tmp_path, body=None):
    body = b"PK\x03\x04" + b"authored-reference" * 20 if body is None else body
    source = tmp_path / "accepted.apk"
    source.write_bytes(body)
    reference = AcceptedApkReference(
        transport.settings, source, apk_identity=expected_apk(transport.settings.client_profile)
    )
    transport._accepted_apk = reference
    device = Device(transport, body)
    monkeypatch.setattr(transport, "command", device.command)
    monkeypatch.setattr(transport, "root", device.root)
    monkeypatch.setattr(transport, "_apk_stream", device.stream)
    return reference, device


def test_entire_multiblock_apk_and_final_partial_block_are_compared_without_file_hashing(
    transport, monkeypatch, tmp_path
):
    unit = android.APK_READ_UNIT
    body = b"PK\x03\x04" + b"A" * (2 * unit + 253)
    reference, device = setup_reference(transport, monkeypatch, tmp_path, body)
    monkeypatch.setattr(android, "APK_BLOCK_SIZE", unit)

    def no_hash(*args, **kwargs):
        raise AssertionError("File hashing is forbidden in accepted-reference admission")

    monkeypatch.setattr(android.hashlib, "sha256", no_hash)
    identity = transport.identify()
    assert identity.apk_path == device.path and identity.application_uid == device.uid
    assert len(device.inputs) == 3 and device.pushes == [] and device.privileged == ["id"]
    assert device.remote == {} and reference.path.read_bytes() == body
    assert list((private_directory(transport.settings) / "apk-compare").iterdir()) == []
    assert transport.identify() == identity
    assert len(device.inputs) == 3


def test_middle_block_mismatch_never_reaches_privileged_setup_and_preserves_failed_block(
    transport, monkeypatch, tmp_path
):
    unit = android.APK_READ_UNIT
    body = b"PK\x03\x04" + b"A" * (2 * unit + 253)
    _reference, device = setup_reference(transport, monkeypatch, tmp_path, body)
    monkeypatch.setattr(android, "APK_BLOCK_SIZE", unit)
    device.body = body[:unit + 10] + b"X" + body[unit + 11:]
    with pytest.raises(ClientConnectionError) as failure:
        transport.identify()
    assert failure.value.code == "UNSUPPORTED_CLIENT_APK"
    assert len(device.inputs) == 2 and not device.privileged and transport._verified is None
    assert base64.b64decode(Path(device.inputs[-1][0]).read_bytes(), validate=True) == body[unit:2 * unit]
    assert device.remote == {} and device.pushes == []


@pytest.mark.parametrize("change", ["short", "long", "tools", "collision", "resources", "hardware"])
def test_environment_and_length_failures_are_explicit_and_cannot_cache_admission(
    transport, monkeypatch, tmp_path, change
):
    _reference, device = setup_reference(transport, monkeypatch, tmp_path)
    if change == "short":
        device.body = device.body[:-1]
    elif change == "long":
        device.body += b"x"
    elif change == "tools":
        device.tools = False
    elif change == "collision":
        device.collision = True
    elif change == "resources":
        device.resources = False
    else:
        device.serial = "original-instance"
    with pytest.raises(ClientConnectionError):
        transport.identify()
    assert transport._verified is None and device.privileged == []
    if change != "resources":
        assert device.inputs == []


@pytest.mark.parametrize("change", ["file_epoch", "boot", "path", "uid", "package_epoch"])
def test_an_install_or_boot_change_during_comparison_is_not_approved(
    transport, monkeypatch, tmp_path, change
):
    _reference, device = setup_reference(transport, monkeypatch, tmp_path)

    def alter():
        if change == "file_epoch":
            device.epoch += 1
        elif change == "boot":
            device.boot = "22222222-2222-4222-8222-222222222222"
        elif change == "path":
            device.path = "/data/app/changed/base.apk"
        elif change == "uid":
            device.uid += 1
        else:
            device.update = "2026-10-13 00:00:00"

    device.on_compare = alter
    with pytest.raises(ClientConnectionError) as failure:
        transport.identify()
    assert failure.value.code == "CLIENT_APK_REFERENCE_INVALID"
    assert transport._verified is None and not device.privileged and Path(device.inputs[-1][0]).is_file()


def test_cancellation_during_push_keeps_the_incomplete_attempt_unapproved(transport, monkeypatch, tmp_path):
    _reference, device = setup_reference(transport, monkeypatch, tmp_path)
    device.on_input = transport.cancel.set
    with pytest.raises(ClientConnectionError) as failure:
        transport.identify()
    assert failure.value.code == "CLIENT_CANCELLED"
    assert transport._verified is None and not device.privileged and Path(device.inputs[-1][0]).is_file()


@pytest.mark.parametrize("change", ["directory", "profile", "gamedata", "reference"])
def test_changed_reference_or_binding_cannot_reuse_a_previously_approved_identity(
    transport, monkeypatch, tmp_path, change
):
    reference, device = setup_reference(transport, monkeypatch, tmp_path)
    transport.identify()
    calls = len(device.calls)
    if change == "directory":
        transport.settings.data_dir = tmp_path / "other-data"
    elif change == "profile":
        transport.settings.client_profile = "cn-android-2.7.71-local-cash"
    elif change == "gamedata":
        transport.settings.gamedata_hash = "1" * 64
    else:
        reference.path.write_bytes(b"PK\x03\x04changed")
    with pytest.raises(ClientConnectionError) as failure:
        transport.identify()
    assert failure.value.code == "CLIENT_APK_REFERENCE_INVALID"
    assert len(device.calls) == calls


def test_a_new_reference_file_and_install_epoch_force_a_full_new_comparison(transport, monkeypatch, tmp_path):
    reference, device = setup_reference(transport, monkeypatch, tmp_path)
    transport.identify()
    replacement = tmp_path / "other-accepted.apk"
    replacement.write_bytes(reference.path.read_bytes())
    transport._accepted_apk = AcceptedApkReference(
        transport.settings, replacement, apk_identity=expected_apk(transport.settings.client_profile)
    )
    transport.identify()
    assert len(device.inputs) == 2
    device.update = "2026-10-13 00:00:00"
    transport.identify()
    assert len(device.inputs) == 3


@pytest.mark.parametrize("body", [b"", b"PK", b"not-an-apk"])
def test_reference_requires_a_bounded_ordinary_apk_file(transport, tmp_path, body):
    path = tmp_path / "invalid.apk"
    path.write_bytes(body)
    with pytest.raises(ValueError):
        AcceptedApkReference(transport.settings, path, apk_identity=expected_apk(transport.settings.client_profile))


def test_reference_cannot_be_labelled_with_another_adapter_identity(transport, tmp_path):
    path = tmp_path / "reference.apk"
    path.write_bytes(b"PK\x03\x04authored")
    with pytest.raises(ValueError):
        AcceptedApkReference(transport.settings, path, apk_identity="0" * 64)


def test_constructor_accepts_explicit_reference_without_starting_adb(transport, tmp_path):
    path = tmp_path / "reference.apk"
    path.write_bytes(b"PK\x03\x04authored")
    reference = AcceptedApkReference(
        transport.settings, path, apk_identity=expected_apk(transport.settings.client_profile)
    )
    created = android.AndroidTransport(transport.settings, threading.Event(), accepted_apk=reference)
    assert created._accepted_apk is reference and created._adb_server._process is None


def test_host_staging_paths_with_spaces_remain_adb_arguments_not_guest_shell_syntax(
    transport, monkeypatch, tmp_path
):
    transport.settings.data_dir = tmp_path / "data with spaces"
    _reference, device = setup_reference(transport, monkeypatch, tmp_path)
    transport.identify()
    assert len(device.inputs) == 1 and "data with spaces" in device.inputs[0][0]
    assert "data with spaces" not in device.inputs[0][1]
    assert device.remote == {} and transport._verified is not None


def test_leftover_current_fifo_cannot_be_cached_as_a_complete_admission(transport, monkeypatch, tmp_path):
    _reference, device = setup_reference(transport, monkeypatch, tmp_path)
    device.cleanup = False
    with pytest.raises(ClientConnectionError) as failure:
        transport.identify()
    assert failure.value.code == "CLIENT_APK_REFERENCE_INVALID"
    assert transport._verified is None and device.privileged == []
    assert Path(device.inputs[-1][0]).is_file()


@pytest.mark.parametrize("timeout", [False, True])
def test_raw_adb_file_stdin_has_hardware_guard_eight_second_timeout_and_owned_cleanup(
    transport, monkeypatch, tmp_path, timeout
):
    source = tmp_path / "reference.b64"
    source.write_bytes(base64.b64encode(bytes(range(256))))
    calls = []
    closes = []
    monkeypatch.setattr(transport._adb_server, "ensure", lambda: 51234)
    monkeypatch.setattr(transport._adb_server, "close", lambda: closes.append(True))

    def run(arguments, **kwargs):
        assert kwargs["timeout"] == 8
        assert kwargs["stdin"].read() == source.read_bytes()
        assert arguments[1:7] == ["-H", "127.0.0.1", "-P", "51234", "-s", "emulator-5556"]
        assert arguments[7:9] == ["shell", "-T"]
        assert arguments[9].startswith('[ "$(getprop ro.serialno)" = "0063090c" ] || exit 97; ')
        calls.append(kwargs["stdin"])
        if timeout:
            raise subprocess.TimeoutExpired(arguments, 8)
        return subprocess.CompletedProcess(arguments, 0, stdout="TL_APK_MATCH\n", stderr="")

    monkeypatch.setattr(android.subprocess, "run", run)
    if timeout:
        with pytest.raises(ClientConnectionError) as failure:
            transport._apk_stream("echo TL_APK_MATCH", source)
        assert failure.value.code == "EMULATOR_TIMEOUT" and closes == [True]
    else:
        assert transport._apk_stream("echo TL_APK_MATCH", source) == "TL_APK_MATCH"
        assert closes == []
    assert len(calls) == 1 and calls[0].closed
