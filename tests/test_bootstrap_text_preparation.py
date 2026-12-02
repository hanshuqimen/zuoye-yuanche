"""Synthetic public-text preparation; no official document or live download."""

import json
from contextlib import contextmanager

import httpx
import pytest
from test_bootstrap_auth import bootstrap as bootstrap

from terralocal.server.domain.errors import DomainError
from tools.client.bootstrap_texts import prepare_bootstrap_texts


def _download(monkeypatch, body, *, status=200, content_type="text/plain; charset=utf-8"):
    calls = []

    class PublicClient:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        @contextmanager
        def stream(self, method, url):
            calls.append((method, url))
            yield httpx.Response(status, content=body, headers={"content-type": content_type},
                                 request=httpx.Request(method, url))

    monkeypatch.setattr("terralocal.server.services.bootstrap_texts.httpx.Client", PublicClient)
    return calls


def test_freezing_retains_existing_sources_and_serves_frozen_bytes_without_network(runtime, bootstrap, monkeypatch):
    root, _ = bootstrap
    original = (root / "sources.json").read_bytes()
    body = "合成的适龄提示。\n".encode()
    calls = _download(monkeypatch, body)
    result = prepare_bootstrap_texts(runtime.settings)
    assert result["cadpa_age"]["status"] == "prepared"
    assert (root / "cadpa-age.txt").read_bytes() == body
    sources = json.loads((root / "sources.json").read_bytes())
    assert all(sources[name] == entry for name, entry in json.loads(original).items())
    backups = list(root.glob("sources.before-text-*.json"))
    assert len(backups) == 1 and backups[0].read_bytes() == original
    assert calls == [{"trust_env": False, "verify": True, "follow_redirects": False, "timeout": 30},
                     ("GET", "https://ak.hycdn.cn/protocol/cadpa-age.txt")]
    assert prepare_bootstrap_texts(runtime.settings)["cadpa_age"]["status"] == "retained-frozen"
    assert len(calls) == 2
    (root / "cadpa-age.txt").write_bytes(b"tampered")
    with pytest.raises(DomainError) as failure:
        prepare_bootstrap_texts(runtime.settings)
    assert failure.value.code == "BOOTSTRAP_TEXT_INVALID"
    assert len(calls) == 2 and (root / "cadpa-age.txt").read_bytes() == b"tampered"


@pytest.mark.parametrize("fault", ["oversized", "wrong-type", "redirect", "invalid-utf8", "empty"])
def test_bad_public_response_preserves_the_existing_manifest_and_creates_no_asset(runtime, bootstrap, monkeypatch, fault):
    root, _ = bootstrap
    original = (root / "sources.json").read_bytes()
    body = {"oversized": b"x" * (64 * 1024 + 1), "invalid-utf8": b"\xff", "empty": b""}.get(fault, b"synthetic")
    _download(monkeypatch, body, status=302 if fault == "redirect" else 200,
              content_type="application/json" if fault == "wrong-type" else "text/plain")
    with pytest.raises((ValueError, httpx.HTTPStatusError)):
        prepare_bootstrap_texts(runtime.settings)
    assert (root / "sources.json").read_bytes() == original
    assert not (root / "cadpa-age.txt").exists()
    assert not list(root.glob("sources.before-text-*.json"))


def test_existing_unrecorded_text_is_preserved_without_download(runtime, bootstrap, monkeypatch):
    root, _ = bootstrap
    path = root / "cadpa-age.txt"
    path.write_bytes(b"unrecorded existing text")
    calls = _download(monkeypatch, b"replacement")
    with pytest.raises(ValueError, match="unrecorded existing"):
        prepare_bootstrap_texts(runtime.settings)
    assert not calls and path.read_bytes() == b"unrecorded existing text"


def test_dry_run_plans_a_missing_text_without_network_or_writes(runtime, bootstrap, monkeypatch):
    root, _ = bootstrap
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    calls = _download(monkeypatch, b"synthetic")
    result = prepare_bootstrap_texts(runtime.settings, dry_run=True)
    assert result["cadpa_age"]["status"] == "would-download"
    assert not calls and before == {p.name: p.read_bytes() for p in root.iterdir()}


@pytest.mark.parametrize("changed_public_body", [False, True])
def test_missing_frozen_file_uses_the_saved_fingerprint_without_rewriting_manifest(runtime, bootstrap, monkeypatch, changed_public_body):
    from test_bootstrap_auth import _freeze_age_text

    root, _ = bootstrap
    body = b"synthetic frozen notice"
    _freeze_age_text(root, body)
    original = (root / "sources.json").read_bytes()
    (root / "cadpa-age.txt").unlink()
    calls = _download(monkeypatch, b"changed public notice" if changed_public_body else body)
    assert prepare_bootstrap_texts(runtime.settings, dry_run=True)["cadpa_age"]["status"] == "would-restore-frozen"
    assert not calls
    if changed_public_body:
        with pytest.raises(ValueError, match="saved fingerprint"):
            prepare_bootstrap_texts(runtime.settings)
        assert not (root / "cadpa-age.txt").exists()
    else:
        assert prepare_bootstrap_texts(runtime.settings)["cadpa_age"]["status"] == "restored-frozen"
        assert (root / "cadpa-age.txt").read_bytes() == body
    assert (root / "sources.json").read_bytes() == original
    assert not list(root.glob("sources.before-text-*.json"))
