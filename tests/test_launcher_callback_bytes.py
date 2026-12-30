"""Exact local callback delivery without file digests or real Android input."""

import base64
import threading

import pytest

from terralocal.config import Settings
from terralocal.launcher import android
from terralocal.launcher.client_session import ClientConnectionError


@pytest.fixture
def callback(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path / "data")
    transport = android.AndroidTransport(settings, threading.Event())
    path = tmp_path / "terralocal-login.json"
    calls = []
    answer = [None]

    def command(*args, **kwargs):
        calls.append((args, kwargs))
        return answer[0]

    def no_digest(*_args, **_kwargs):
        raise AssertionError("File digest must not be used for a local callback")

    monkeypatch.setattr(transport, "command", command)
    monkeypatch.setattr(android.hashlib, "sha256", no_digest)
    yield transport, path, calls, answer
    transport.close()


@pytest.mark.parametrize("name", ["terralocal-login.json", "terralocal-update.json"])
def test_both_owned_callbacks_compare_exact_utf8_bytes_without_digest(callback, name):
    transport, path, calls, answer = callback
    body = '{"local_name":"测试","value":"owned fixture"}\n'.encode("utf8")
    path.write_bytes(body)
    answer[0] = base64.b64encode(body).decode("ascii")
    assert transport.file_matches(name, path)
    assert len(calls) == 1
    args, options = calls[0]
    assert args[0] == "shell" and f"{android.FILES}/{name}" in args[1]
    assert "sha256" not in args[1] and options == {"probe": True}


def test_base64_line_wrapping_preserves_all_original_callback_whitespace(callback):
    transport, path, _calls, answer = callback
    body = b'  {"value":"line1\\nline2"}\r\n\t'
    path.write_bytes(body)
    wire = base64.b64encode(body).decode("ascii")
    answer[0] = "\r\n".join(wire[i : i + 8] for i in range(0, len(wire), 8))
    assert transport.file_matches("terralocal-login.json", path)
    path.write_bytes(body.rstrip())
    assert not transport.file_matches("terralocal-login.json", path)


@pytest.mark.parametrize("wire", [None, "", "unexpected status", "e30===", "AB==", "e30=\x00", "e30=\u0085"])
def test_missing_malformed_and_noncanonical_reads_never_match(callback, wire):
    transport, path, _calls, answer = callback
    path.write_bytes(b"{}")
    answer[0] = wire
    assert not transport.file_matches("terralocal-login.json", path)


def test_valid_base64_of_different_or_truncated_callback_never_matches(callback):
    transport, path, _calls, answer = callback
    body = b'{"local":"server-only"}\n'
    path.write_bytes(body)
    for other in (body[:-1], body + b" ", b"{}"):
        answer[0] = base64.b64encode(other).decode("ascii")
        assert not transport.file_matches("terralocal-login.json", path)


@pytest.mark.parametrize("body", [b"", b"x" * (android.CALLBACK_LIMIT + 1)], ids=["empty", "oversized"])
def test_empty_or_oversized_host_callback_is_not_sent_to_android(callback, body):
    transport, path, calls, _answer = callback
    path.write_bytes(body)
    assert not transport.file_matches("terralocal-login.json", path)
    assert not calls


def test_missing_host_callback_is_not_sent_to_android(callback):
    transport, path, calls, _answer = callback
    assert not transport.file_matches("terralocal-login.json", path)
    assert not calls


def test_size_boundary_and_oversized_remote_result(callback):
    transport, path, _calls, answer = callback
    body = b"x" * android.CALLBACK_LIMIT
    path.write_bytes(body)
    answer[0] = base64.b64encode(body).decode("ascii")
    assert transport.file_matches("terralocal-login.json", path)
    answer[0] = base64.b64encode(body + b"x").decode("ascii")
    assert not transport.file_matches("terralocal-login.json", path)
    answer[0] = "A" * (android.CALLBACK_LIMIT * 2)
    assert not transport.file_matches("terralocal-login.json", path)


@pytest.mark.parametrize("name", ["arbitrary-file", "../terralocal-login.json", "terralocal-login.json;id"])
def test_only_fixed_local_callback_names_can_reach_android(callback, name):
    transport, path, calls, _answer = callback
    path.write_bytes(b"{}")
    with pytest.raises(ClientConnectionError) as failure:
        transport.file_matches(name, path)
    assert failure.value.code == "INVALID_CLIENT_FILE" and not calls


def test_delivery_mismatch_still_refuses_completion_with_no_callback_content_in_error(callback):
    transport, path, calls, answer = callback
    path.write_bytes(b'{"local_secret":"owned-synthetic-fixture"}')
    answer[0] = base64.b64encode(b"{}").decode("ascii")
    with pytest.raises(ClientConnectionError) as failure:
        transport.deliver("terralocal-login.json", path)
    assert failure.value.code == "CLIENT_FILE_DELIVERY_FAILED"
    assert "owned-synthetic" not in str(failure.value)
    assert calls[0][0] == ("shell", "mkdir", "-p", android.FILES)
    assert calls[1][0] == ("push", str(path), f"{android.FILES}/terralocal-login.json.tmp")
    assert calls[2][0] == (
        "shell",
        "mv",
        f"{android.FILES}/terralocal-login.json.tmp",
        f"{android.FILES}/terralocal-login.json",
    )
