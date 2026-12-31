from datetime import UTC, datetime
from pathlib import Path

import pytest
from cryptography import x509
from test_launcher_android import test_readiness_checks_cert_reverse_ipv4_ipv6_owner_and_nat as route_contract
from test_launcher_android import transport as transport

from terralocal.config import Settings
from terralocal.launcher import android
from terralocal.launcher.client_session import ClientConnectionError
from terralocal.server.services import tls


class WithoutDigest:
    def __init__(self, certificate):
        self.certificate = certificate

    def fingerprint(self, *_args):
        raise AssertionError("Certificate equality must not calculate a file/certificate digest")

    def __getattr__(self, name):
        return getattr(self.certificate, name)


@pytest.mark.parametrize("different", [False, True])
def test_canonical_certificate_identity_handles_pem_format_without_digest_api(tmp_path, different):
    first = Settings(data_dir=tmp_path / "first")
    tls.ensure_certificate(first)
    pem = (first.data_dir / "certs/ca.pem").read_bytes()
    original = x509.load_pem_x509_certificate(pem)
    if different:
        second = Settings(data_dir=tmp_path / "other")
        tls.ensure_certificate(second)
        compare = x509.load_pem_x509_certificate((second.data_dir / "certs/ca.pem").read_bytes())
    else:
        compare = x509.load_pem_x509_certificate(pem.replace(b"\n", b"\r\n"))
    assert tls.same_certificate(WithoutDigest(original), WithoutDigest(compare)) is (not different)


def test_real_server_chain_is_reused_with_digest_disabled_only_on_its_public_chain(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path)
    certificate, key = map(Path, tls.ensure_certificate(settings))
    before = certificate.read_bytes()
    ca = x509.load_pem_x509_certificate((tmp_path / "certs/ca.pem").read_bytes())
    load = tls.x509.load_pem_x509_certificates

    def wrapped(raw):
        leaf, *chain = load(raw)
        return [leaf, *(WithoutDigest(value) for value in chain)]

    monkeypatch.setattr(tls.x509, "load_pem_x509_certificates", wrapped)
    assert tls._can_reuse_leaf(certificate, key, ca, tls._server_names(settings), datetime.now(UTC))
    assert tls.ensure_certificate(settings) == (str(certificate), str(key))
    assert certificate.read_bytes() == before


def test_existing_route_contract_keeps_certificate_and_dual_stack_guards_without_digest(
    transport, monkeypatch
):
    load = android.x509.load_pem_x509_certificate
    monkeypatch.setattr(android.x509, "load_pem_x509_certificate", lambda raw: WithoutDigest(load(raw)))
    route_contract(transport, monkeypatch)


@pytest.mark.parametrize("invalid", [False, True])
def test_foreign_or_malformed_android_ca_blocks_before_any_privileged_change(
    transport, tmp_path, monkeypatch, invalid
):
    tls.ensure_certificate(transport.settings)
    other = Settings(data_dir=tmp_path / "foreign")
    tls.ensure_certificate(other)
    foreign = "invalid PEM" if invalid else (other.data_dir / "certs/ca.pem").read_text("utf8")
    privileged = []

    def command(*args, **kwargs):
        assert args[0:2] == ("shell", "cat")
        if args[-1] == "/system/etc/hosts":
            return "127.0.0.1 localhost"
        if args[-1] == "/proc/mounts":
            return ""
        if args[-1].startswith("/system/etc/security/cacerts/"):
            return foreign
        raise AssertionError("Unexpected command")

    monkeypatch.setattr(transport, "command", command)
    monkeypatch.setattr(transport, "root", lambda *args, **kwargs: privileged.append(args))
    with pytest.raises(ClientConnectionError) as failure:
        transport.configure_routes(android.AndroidIdentity("boot", "/data/app/local/base.apk", 10001))
    assert failure.value.code == "ANDROID_CA_COLLISION" and not privileged


def test_malformed_post_install_ca_is_a_typed_failure_before_reverse_or_final_readiness(
    transport, monkeypatch
):
    tls.ensure_certificate(transport.settings)
    calls = []
    reads = []

    def command(*args, **kwargs):
        calls.append(args)
        if args == ("shell", "cat", "/system/etc/hosts"):
            return "127.0.0.1 localhost"
        if args == ("shell", "cat", "/proc/mounts"):
            return ""
        if args[0:2] == ("shell", "cat") and "/cacerts/" in args[-1]:
            reads.append(True)
            return None if len(reads) == 1 else "invalid PEM"
        if args[0] == "push":
            return ""
        raise AssertionError("Unexpected command")

    monkeypatch.setattr(transport, "command", command)
    monkeypatch.setattr(transport, "root", lambda *args, **kwargs: "")
    with pytest.raises(ClientConnectionError) as failure:
        transport.configure_routes(android.AndroidIdentity("boot", "/data/app/local/base.apk", 10001))
    assert failure.value.code == "ANDROID_CA_NOT_VISIBLE"
    assert not any(args[0] == "reverse" for args in calls)
