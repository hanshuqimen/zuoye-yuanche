"""Authorized explicit adoption and native stationing consume a durable v8 source."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from fastapi.testclient import TestClient
from natural_building_fixture import command
from sqlalchemy import event
from test_friend_relations import full, post
from test_social_shop import rows
from workshop_consumer_fixture import make_runtime

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_workshop_adoption as workshop
from terralocal.server.domain.errors import DomainError
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply

ADOPT = "/api/accounts/1/construction/workshop/adopt"
INSPECT = "/api/accounts/1/construction/workshop"


def test_admin_adoption_requires_csrf_is_audited_once_and_inspection_never_writes(tmp_path):
    runtime = make_runtime(tmp_path, adopted=False, staffed=False)
    try:
        with TestClient(create_admin_app(runtime), base_url="http://127.0.0.1:8080") as admin:
            csrf = admin.get("/api/session").json()["csrf"]
            frozen = rows(runtime)
            body = {"reason": "Explicit instant workshop consumer"}
            assert admin.post(ADOPT, json=body).status_code == 403 and rows(runtime) == frozen
            assert admin.post(ADOPT, json=body, headers={"x-csrf-token": csrf}).status_code == 200
            frozen = rows(runtime)
            assert admin.post(ADOPT, json=body, headers={"x-csrf-token": csrf}).status_code == 409
            assert rows(runtime) == frozen
            view = admin.get(INSPECT)
            assert view.status_code == 200 and view.json()["adopted"] is True
            assert view.json()["staffedSynthesisImplemented"] is True
            assert view.json()["supportedProcessingScope"] == 'fixed-skills-positive-full-budget'
            assert rows(runtime) == frozen
        with runtime.database.transaction(write=False) as session:
            assert (
                session.query(m.AuditLog).filter_by(account_id=1, action="adopt-building-workshop").count()
                == 1
            )
    finally:
        runtime.database.close()


def test_native_stationing_full_delta_cached_retries_and_unstationing_keep_the_source(tmp_path):
    runtime = make_runtime(tmp_path, staffed=False)
    try:
        with TestClient(create_game_app(runtime)) as client:
            person = SimpleNamespace(runtime=runtime, token=runtime._test_token, client=client)
            before = full(person)
            body = {"roomSlotId": "function_a", "charInstIdList": [3]}
            assigned = post(person, "/building/assignChar", body, "workshop-assign")
            assert assigned.status_code == 200
            assert apply(before, assigned.json()["playerDataDelta"]) == full(person)
            frozen = rows(runtime)
            retry = post(person, "/building/assignChar", body, "workshop-assign")
            assert retry.json() == assigned.json() and rows(runtime) == frozen
            source = command(runtime, manufacture._point)[1].production["workshop_context"]
            before = full(person)
            released = post(
                person,
                "/building/assignChar",
                {"roomSlotId": "function_a", "charInstIdList": [-1]},
                "workshop-release",
            )
            assert released.status_code == 200
            assert apply(before, released.json()["playerDataDelta"]) == full(person)
            assert command(runtime, manufacture._point)[1].production["workshop_context"] == source
    finally:
        runtime.database.close()


def test_concurrent_explicit_adoption_has_only_one_new_source(tmp_path):
    runtime = make_runtime(tmp_path, adopted=False, staffed=False)
    try:

        def adopt(_):
            try:
                command(runtime, lambda ctx: workshop.adopt(ctx, reason="Explicit racing adoption"))
                return 200
            except DomainError as error:
                return error.status

        with ThreadPoolExecutor(max_workers=2) as workers:
            assert sorted(workers.map(adopt, range(2))) == [200, 409]
        with runtime.database.transaction(write=False) as session:
            versions = session.query(m.BuildingMoraleVersion).all()
            assert sum("workshop" in row.definition["command"] for row in versions) == 1
    finally:
        runtime.database.close()


def test_late_admin_failure_does_not_leave_an_adopted_source_without_its_audit(tmp_path):
    runtime = make_runtime(tmp_path, adopted=False, staffed=False)
    try:

        def fail(*args, **kwargs):
            raise RuntimeError("Injected after adopted source before admin audit")

        event.listen(m.AuditLog, "before_insert", fail)
        try:
            with TestClient(
                create_admin_app(runtime), base_url="http://127.0.0.1:8080", raise_server_exceptions=False
            ) as admin:
                csrf = admin.get("/api/session").json()["csrf"]
                frozen = rows(runtime)
                assert (
                    admin.post(
                        ADOPT, json={"reason": "Must roll back"}, headers={"x-csrf-token": csrf}
                    ).status_code
                    == 500
                )
                assert rows(runtime) == frozen
        finally:
            event.remove(m.AuditLog, "before_insert", fail)
    finally:
        runtime.database.close()
