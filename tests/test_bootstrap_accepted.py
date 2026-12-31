"""Local frozen bootstrap comparison; no GameData import, digest or network."""

import json
import os
import shutil
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from terralocal.config import Settings
from terralocal.server.compatibility import accepted_bootstrap as accepted
from terralocal.server.compatibility.profile import ClientCompatibilityProfile
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.cash_shop import frozen_products
from terralocal.server.main import create_game_app
from terralocal.server.protocol import auth, bootstrap
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def frozen(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path / "candidate", gamedata_hash="a" * 64, tls=False)
    settings.prepare()
    profile = ClientCompatibilityProfile(
        id=settings.client_profile,
        package="synthetic.test",
        channel="official",
        client_version="2.7.71",
        version_code=190,
        apk_sha256="b" * 64,
        resource_version="synthetic-resource",
        api_version="V070",
        gamedata_hash=settings.gamedata_hash,
    )
    profile.save(settings.data_dir / "profiles" / f"{profile.id}.json")
    folder = settings.data_dir / "client/bootstrap" / profile.id
    folder.mkdir(parents=True)
    docs = {
        "network": {"sign": "owned synthetic signature", "content": json.dumps({"configVer": "7"})},
        "network_android": {"configVer": 7, "gs": "https://owned.invalid"},
        "remote": {"enableGameBI": True},
        "remote_android": {"enableGameBI": True},
        "sdk_app": {"status": 0, "data": {"app": {"appName": "Owned"}, "payment": []}},
        "sdk_products": {"productList": [{"product_id": "owned", "price": 1}]},
    }
    sources = {name: {"sha256": "c" * 64} for name in docs}
    text = "自有适龄文本。\n".encode("utf8")
    sources["cadpa_age"] = {
        "sha256": "d" * 64,
        "url": "https://ak.hycdn.cn/protocol/cadpa-age.txt",
        "size": len(text),
    }
    for name, value in docs.items():
        (folder / f"{name}.json").write_text(json.dumps(value), encoding="utf8")
    (folder / "cadpa-age.txt").write_bytes(text)
    (folder / "sources.json").write_text(json.dumps(sources), encoding="utf8")
    reference = tmp_path / "reference"
    shutil.copytree(settings.data_dir, reference)

    def no_file_digest(*_args, **_kwargs):
        raise AssertionError("Frozen file digest must not run through an accepted snapshot")

    # Replace module bindings rather than the global hashlib module: unrelated
    # memory-only local-session authentication retains its normal implementation.
    monkeypatch.setattr(bootstrap, "hashlib", SimpleNamespace(sha256=no_file_digest))
    monkeypatch.setattr(
        "terralocal.server.gamedata.cash_shop.hashlib", SimpleNamespace(sha256=no_file_digest)
    )
    return SimpleNamespace(settings=settings, folder=folder, reference=reference, docs=docs, text=text)


def snapshot(frozen):
    return accepted.AcceptedBootstrapSnapshot(
        frozen.settings.data_dir,
        frozen.reference,
        profile_id=frozen.settings.client_profile,
        expected_gamedata_hash=frozen.settings.gamedata_hash,
    )


def app_for(runtime):
    app = FastAPI()

    @app.exception_handler(DomainError)
    async def domain_error(_request: Request, error):
        return JSONResponse({"error": {"code": error.code}}, status_code=error.status)

    app.include_router(bootstrap.router(runtime))
    app.include_router(auth.router(runtime))
    return app


def test_accepted_documents_text_and_identity_are_detached_without_file_digest(frozen):
    provider = bootstrap.Bootstrap(frozen.settings, accepted_snapshot=snapshot(frozen))
    assert provider.profile().id == frozen.settings.client_profile
    for name, value in frozen.docs.items():
        document, identity = provider.frozen_document(name)
        assert document == value and identity == "c" * 64
        document.clear()
        assert provider.document(name) == value
    assert provider.text_document("cadpa_age") == frozen.text
    assert frozen_products(frozen.settings, bootstrap=provider) == (frozen.docs["sdk_products"], "c" * 64)


def test_bootstrap_and_auth_routes_use_the_bound_provider_and_preserve_version_gate(frozen):
    runtime = SimpleNamespace(settings=frozen.settings)
    runtime.bootstrap = bootstrap.Bootstrap(runtime.settings, accepted_snapshot=snapshot(frozen))
    with TestClient(app_for(runtime)) as client:
        for route, name in (
            ("/config/prod/official/network_config", "network"),
            ("/api/remote_config/1/prod/default/Android/network_config", "network_android"),
        ):
            assert client.get(route).json() == frozen.docs[name]
        assert client.get("/config/prod/official/Android/version").json() == {
            "clientVersion": "2.7.71",
            "resVersion": "synthetic-resource",
        }
        assert client.get("/config/prod/official/remote_config").json()["enableGameBI"] is False
        assert (
            client.get("/api/remote_config/1/prod/default/Android/remote_config").json()["enableGameBI"]
            is False
        )
        assert client.get("/app/v1/config").json()["data"]["app"]["enablePayment"] is False
        assert client.get("/protocol/cadpa-age.txt").content == frozen.text
        assert (
            client.post(
                "/u8/pay/getAllProductList",
                json={"appId": "1", "channelId": "1", "worldId": 1, "platform": 1},
            ).json()
            == frozen.docs["sdk_products"]
        )
        request = {
            "uid": "owned-fixture",
            "token": "invalid-local-fixture",
            "platform": 1,
            "clientVersion": "2.7.71",
            "assetsVersion": "wrong",
            "networkVersion": "7",
        }
        assert client.post("/account/login", json=request).status_code == 409


@pytest.mark.parametrize("side", ["candidate", "reference"])
@pytest.mark.parametrize("name", ["network.json", "sources.json", "cadpa-age.txt"])
def test_either_source_mutation_after_capture_is_refused_without_hash_fallback(frozen, side, name):
    provider = bootstrap.Bootstrap(frozen.settings, accepted_snapshot=snapshot(frozen))
    folder = (
        frozen.folder
        if side == "candidate"
        else frozen.reference / "client/bootstrap" / frozen.settings.client_profile
    )
    (folder / name).write_bytes(b"changed")
    with pytest.raises(DomainError) as failure:
        provider.document("network")
    assert failure.value.code == "BOOTSTRAP_INVALID"


def test_candidate_and_reference_must_be_independent_files_and_equal(frozen):
    with pytest.raises(ValueError):
        accepted.AcceptedBootstrapSnapshot(
            frozen.settings.data_dir,
            frozen.settings.data_dir,
            profile_id=frozen.settings.client_profile,
            expected_gamedata_hash=frozen.settings.gamedata_hash,
        )
    reference_file = frozen.reference / "client/bootstrap" / frozen.settings.client_profile / "network.json"
    reference_file.unlink()
    os.link(frozen.folder / "network.json", reference_file)
    with pytest.raises(ValueError, match="独立"):
        snapshot(frozen)


def test_reference_content_mismatch_is_not_a_newly_accepted_identity(frozen):
    (frozen.reference / "client/bootstrap" / frozen.settings.client_profile / "network.json").write_bytes(
        b"{}"
    )
    with pytest.raises(ValueError, match="不同"):
        snapshot(frozen)


def test_wrong_version_and_settings_bindings_refuse_before_runtime_SQL(frozen):
    current = snapshot(frozen)
    wrong = frozen.settings.model_copy(update={"gamedata_hash": "e" * 64})
    with pytest.raises(ValueError, match="不属于"):
        Runtime(wrong, accepted_bootstrap_snapshot=current)
    assert not wrong.database_path.exists()
    with pytest.raises(ValueError, match="绑定不符"):
        accepted.AcceptedBootstrapSnapshot(
            frozen.settings.data_dir,
            frozen.reference,
            profile_id=frozen.settings.client_profile,
            expected_gamedata_hash="e" * 64,
        )


def test_settings_mutation_after_capture_does_not_retarget_the_provider(frozen):
    provider = bootstrap.Bootstrap(frozen.settings, accepted_snapshot=snapshot(frozen))
    frozen.settings.gamedata_hash = "e" * 64
    with pytest.raises(DomainError) as failure:
        provider.document("network")
    assert failure.value.code == "BOOTSTRAP_INVALID"


def test_cross_runtime_provider_and_cash_catalog_binding_are_rejected(frozen):
    provider = bootstrap.Bootstrap(frozen.settings, accepted_snapshot=snapshot(frozen))
    other = frozen.settings.model_copy()
    with pytest.raises(ValueError, match="不属于"):
        bootstrap.runtime_bootstrap(SimpleNamespace(settings=other, bootstrap=provider))
    with pytest.raises(ValueError, match="不属于"):
        frozen_products(other, bootstrap=provider)


def test_default_verifier_remains_required_and_product_identity_uses_the_same_body(frozen, monkeypatch):
    reads = []
    identity = ["e" * 64]

    def verifier(body):
        reads.append(body)
        return SimpleNamespace(hexdigest=lambda: identity[0])

    monkeypatch.setattr(bootstrap, "hashlib", SimpleNamespace(sha256=verifier))
    provider = bootstrap.Bootstrap(frozen.settings)
    with pytest.raises(DomainError) as failure:
        provider.document("network")
    assert failure.value.code == "BOOTSTRAP_INVALID" and len(reads) == 1
    identity[0] = "c" * 64
    products, recorded = frozen_products(frozen.settings, bootstrap=provider)
    assert products == frozen.docs["sdk_products"] and recorded == "c" * 64
    assert reads[-1] == (frozen.folder / "sdk_products.json").read_bytes() and len(reads) == 2


def test_full_runtime_and_game_app_share_the_accepted_provider_without_gamedata_import(frozen):
    # The no-data server is intentional: this checks complete-app routing and
    # provider ownership, not a synthetic GameData import or game playthrough.
    frozen.settings.gamedata_hash = None
    for root in (frozen.settings.data_dir, frozen.reference):
        path = root / "profiles" / f"{frozen.settings.client_profile}.json"
        value = json.loads(path.read_bytes())
        value["gamedata_hash"] = None
        path.write_text(json.dumps(value), encoding="utf8")
    runtime = Runtime(frozen.settings, accepted_bootstrap_snapshot=snapshot(frozen))
    try:
        assert runtime.data is None and runtime.bootstrap.accepted_snapshot is not None
        with TestClient(create_game_app(runtime)) as client:
            response = client.get("/config/prod/official/network_config")
            assert response.status_code == 200 and response.json() == frozen.docs["network"]
            assert (
                client.post(
                    "/u8/pay/getAllProductList",
                    json={"appId": "1", "channelId": "1", "worldId": 1, "platform": 1},
                ).json()
                == frozen.docs["sdk_products"]
            )
            assert (
                client.post(
                    "/account/login",
                    json={
                        "uid": "owned-fixture",
                        "token": "invalid-local-fixture",
                        "platform": 1,
                        "clientVersion": "2.7.71",
                        "assetsVersion": "synthetic-resource",
                        "networkVersion": "7",
                    },
                ).status_code
                == 401
            )
    finally:
        runtime.database.close()


@pytest.mark.parametrize("fault", ["array", "duplicate", "nonfinite", "bad-source", "oversized"])
def test_invalid_accepted_documents_and_manifest_are_not_admitted(frozen, fault):
    for root in (frozen.settings.data_dir, frozen.reference):
        folder = root / "client/bootstrap" / frozen.settings.client_profile
        if fault == "bad-source":
            sources = json.loads((folder / "sources.json").read_bytes())
            sources["network"]["sha256"] = "unknown"
            (folder / "sources.json").write_text(json.dumps(sources), encoding="utf8")
        else:
            body = {
                "array": b"[]",
                "duplicate": b'{"value":1,"value":2}',
                "nonfinite": b'{"value":NaN}',
                "oversized": b"x" * (accepted.DOCUMENT_LIMIT + 1),
            }[fault]
            (folder / "network.json").write_bytes(body)
    with pytest.raises(ValueError):
        snapshot(frozen)
