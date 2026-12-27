"""Same-account concurrency, shared elapsed time and first-adoption rejection boundaries."""

from concurrent.futures import ThreadPoolExecutor

from natural_building_fixture import command
from test_building_workshop import process
from test_friend_relations import full, post
from test_social_shop import rows
from workshop_player_fixture import UNIT, make_room

from terralocal.server.domain import accounts
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.persistence import models as m


def test_concurrent_distinct_keys_cannot_spend_the_same_last_ap(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, ap=2 * UNIT):
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda key: process(person, key=key), ["last-ap-a", "last-ap-b"]))
        assert sorted(response.status_code for response in responses) == [200, 501]
        assert len(command(person.runtime, workshop.history)) == 1
        assert command(person.runtime, manufacture._point)[2]["workers"]["3"]["ap"] == 0


def test_craft_closes_elapsed_joint_work_before_only_debiting_its_own_worker(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path):
        _, point, frame = command(person.runtime, manufacture._point)
        expected = production.forecast(person.runtime.data, frame, point.production, 60)
        with person.runtime.database.transaction() as session:
            session.get(m.ServerClockState, 1).fixed_at += 60
        assert process(person).status_code == 200
        _, after, actual = command(person.runtime, manufacture._point)
        wanted = expected.frame
        wanted["workers"]["3"]["ap"] -= 2 * UNIT
        assert actual == wanted and after.production == expected.production
        record = command(person.runtime, workshop.history)[0]
        before = command(
            person.runtime,
            lambda ctx: ctx.session.get(m.BuildingMoraleVersion, record.definition["before_morale_id"]),
        )
        assert before.origin == "OBSERVE" and before.observed_at == record.processed_at
        assert before.definition["frame"] != morale._pack(actual)


def test_invalid_first_native_assignment_cannot_commit_automatic_adoption_or_foreign_operator(tmp_path):
    for person in make_room(tmp_path, adopted=False, staffed=False):
        with person.runtime.database.transaction() as session:
            other = accounts.create_account(session, person.runtime.data, "AnotherWorkshopDoctor")
            foreign = session.query(m.Operator).filter_by(account_id=other.id).first().id
        full(person)
        frozen = rows(person.runtime)
        for index, ident in enumerate((foreign, 2_147_483_647)):
            response = post(
                person,
                "/building/assignChar",
                {"roomSlotId": "function_a", "charInstIdList": [ident]},
                "bad-first-" + str(index),
            )
            assert response.status_code == 404 and rows(person.runtime) == frozen


def test_rewound_clock_cannot_repeat_or_reverse_a_successful_craft(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path):
        assert process(person).status_code == 200
        with person.runtime.database.transaction() as session:
            session.get(m.ServerClockState, 1).fixed_at -= 1
        frozen = rows(person.runtime)
        response = process(person, key="earlier-craft")
        assert response.status_code == 409 and rows(person.runtime) == frozen
