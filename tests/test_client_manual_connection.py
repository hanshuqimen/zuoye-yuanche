"""Manual application lifetime with real local binding and finite SDK sessions."""
import json
import threading
import time
from types import SimpleNamespace

import pytest
from conftest import miniature
from sqlalchemy import select
from test_client_connection import FakeAndroid
from test_client_connection import (
    test_bind_healthy_poll_and_cold_boot_preserve_progress_and_finite_session as automatic_contract,
)
from test_client_connection import (
    test_expired_sdk_is_still_rejected_then_replaced_automatically as expiry_contract,
)
from test_client_connection import (
    test_rotation_has_overlap_without_restarting_active_game as rotation_contract,
)

from terralocal.config import Settings
from terralocal.launcher.client_connection import ClientConnection
from terralocal.launcher.client_session import ClientConnectionError
from terralocal.server.domain import accounts
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.repository import ROOTS
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def runtime(tmp_path):
    """Explicit synthetic accepted bytes; never import or hash fixture files."""
    data_hash = "1" * 64
    tables = miniature()
    manifest = {"schema": 1, "adapter": "cn-json-v1", "version": "synthetic-accepted-v1",
        "hash": data_hash, "source": "owned-synthetic-accepted-fixture", "client_verified": False,
        "tables": {name: "2" * 64 for name in tables},
        "counts": {name: len(table[ROOTS[name]] if name in ROOTS else table) for name, table in tables.items()}}
    directory = tmp_path / "data/cache" / data_hash
    reference = tmp_path / "accepted" / data_hash
    for folder in (directory, reference):
        folder.mkdir(parents=True)
        for name, value in {"manifest": manifest, **tables}.items():
            (folder / (name + ".json")).write_text(json.dumps(value), encoding="utf8")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=data_hash, tls=False)
    value = Runtime(settings, accepted_snapshot=AcceptedDataSnapshot(directory, reference, expected_hash=data_hash))
    with value.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 1_800_000_000
        accounts.create_account(session, value.data, "Doctor")
    yield value
    value.database.close()


def manual(runtime):
    return ClientConnection(runtime, transport_factory=FakeAndroid, auto_launch=False, poll_seconds=.01)


def sdk_count(runtime):
    with runtime.database.transaction(write=False) as session:
        return len(list(session.scalars(select(m.LocalSession).where(m.LocalSession.kind == "sdk"))))


def test_bind_poll_and_cold_device_repair_leave_application_lifetime_to_user(runtime):
    connection = manual(runtime)
    connection.transport.game_running = True
    connection.request("bind", 1)
    connection.tick()
    credential = connection._credential
    assert connection.transport.routes and connection.transport.game_running
    assert json.loads(connection.transport.remote["terralocal-login.json"]) == credential.callback()
    assert connection.transport.stops == connection.transport.launches == 0
    connection.tick()
    connection.transport.boot += 1
    connection.transport.routes = connection.transport.game_running = False
    connection.transport.remote.clear()
    connection.tick()
    assert connection.transport.route_repairs == 2 and connection.transport.routes
    assert not connection.transport.game_running
    assert connection.transport.stops == connection.transport.launches == 0
    assert connection._credential == credential and sdk_count(runtime) == 1
    assert connection.snapshot()["phase"] == "connected"
    assert "手动" in connection.snapshot()["message"]
    connection.stop()


def test_manual_rebind_keeps_account_tokens_isolated_without_restarting_active_game(runtime):
    with runtime.database.transaction() as session:
        second = accounts.create_account(session, runtime.data, "Second")
        second_id = second.id
    connection = manual(runtime)
    connection.transport.game_running = True
    connection.request("bind", 1)
    connection.tick()
    first = connection._credential
    connection.request("bind", second_id)
    connection.tick()
    assert connection._credential.account_id == second_id
    assert connection._credential.code != first.code
    assert connection.store.load().account_id == second_id
    assert json.loads(connection.transport.remote["terralocal-login.json"]) == connection._credential.callback()
    assert connection.transport.game_running and connection.transport.stops == connection.transport.launches == 0
    assert sdk_count(runtime) == 2
    connection.stop()


def test_manual_delivery_failure_reuses_pending_finite_credential_then_recovers_without_app_input(runtime):
    connection = manual(runtime)
    connection.transport.fail_delivery = True
    connection.request("bind", 1)
    with pytest.raises(ClientConnectionError) as failure:
        connection.tick()
    assert failure.value.code == "CLIENT_FILE_DELIVERY_FAILED"
    credential = connection._credential
    assert connection.snapshot()["phase"] != "connected"
    assert connection.transport.stops == connection.transport.launches == 0
    connection.transport.fail_delivery = False
    connection.tick()
    assert connection._credential == credential and sdk_count(runtime) == 1
    assert connection.snapshot()["phase"] == "connected"
    assert connection.transport.stops == connection.transport.launches == 0
    connection.stop()


def test_manual_rotation_and_callback_repair_preserve_running_game(runtime):
    connection = manual(runtime)
    connection.transport.game_running = True
    connection.request("bind", 1)
    connection.tick()
    previous = connection._credential
    with runtime.database.transaction() as session:
        row = session.scalar(select(m.LocalSession).where(m.LocalSession.account_id == 1))
        row.expires_at = int(time.time()) - 1
    connection.tick()
    assert connection._credential.code != previous.code
    connection.transport.remote["terralocal-login.json"] = b"corrupt owned callback"
    connection.tick()
    assert json.loads(connection.transport.remote["terralocal-login.json"]) == connection._credential.callback()
    assert connection.transport.stops == connection.transport.launches == 0
    assert connection.transport.game_running and sdk_count(runtime) == 2
    connection.stop()


def test_manual_worker_stops_cleanly_without_application_operations(runtime):
    connection = manual(runtime)
    connection.request("bind", 1)
    connection.start()
    until = time.monotonic() + 3
    while connection.snapshot()["phase"] != "connected":
        assert connection.thread.is_alive() and time.monotonic() < until
        threading.Event().wait(.01)
    connection.stop()
    assert not connection.thread.is_alive() and not connection.transport.lease.held
    assert connection.transport.stops == connection.transport.launches == 0


@pytest.mark.parametrize("value", [None, 0, 1, "false"])
def test_manual_mode_requires_explicit_boolean_before_creating_transport(value):
    with pytest.raises(ValueError, match="auto_launch"):
        ClientConnection(SimpleNamespace(), auto_launch=value,
            transport_factory=lambda *_args: pytest.fail("No transport before configuration validation"))


def test_existing_automatic_bind_and_cold_boot_contract_with_accepted_fixture(runtime, token):
    automatic_contract(runtime, token)


def test_existing_sdk_expiry_contract_with_accepted_fixture(runtime, client):
    expiry_contract(runtime, client)


def test_existing_automatic_rotation_contract_with_accepted_fixture(runtime, client):
    rotation_contract(runtime, client)


def test_manual_mode_retains_client_admission_before_any_callbacks_or_app_input(runtime):
    connection = manual(runtime)
    connection.transport.reject_client = True
    connection.request("bind", 1)
    with pytest.raises(ClientConnectionError) as failure:
        connection.tick()
    assert failure.value.code == "UNSUPPORTED_CLIENT_APK"
    assert not connection.transport.remote and sdk_count(runtime) == 0
    assert connection.store.load() is None
    assert connection.transport.stops == connection.transport.launches == 0
    connection.stop()
