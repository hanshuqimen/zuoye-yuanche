"""Cross-linked paid work, immutable initial due and fail-closed role boundaries."""

import copy
from fractions import Fraction

import pytest
from training_journal_fixture import NOW, World, ident

from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_production_validation as replay
from terralocal.server.domain import building_training_clock as clock
from terralocal.server.domain import building_training_journal as journal
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m


def test_idle_adoption_and_helper_assignment_preserve_all_AP_and_old_inputs():
    world = World()
    before = copy.deepcopy(world.last.definition)
    world.append("ADOPT")
    world.append("ASSIGN", trainer=1)
    last, events = world.validate()
    assert last is world.records[-1] and len(events) == 2
    frame = morale._unpack(world.data.building_morale_rules, world.last.definition["frame"])
    assert {key: value["ap"] for key, value in frame["workers"].items()} == {
        key: value["ap"] for key, value in world.base_frame["workers"].items()}
    assert before["bindings"]["training"] == {"slot_id": world.room.slot_id, "trainee_id": 2}


@pytest.mark.parametrize("legacy", [False, True])
def test_paid_root_retains_new_initial_due_or_legacy_remaining_time(legacy):
    world = World()
    job, paid = world.start(legacy=legacy)
    original = copy.deepcopy((job.definition, paid.definition))
    world.validate()
    assert paid.initial_due_at == NOW + 200
    job.due_at = NOW + 199  # A mutable projection cannot rewrite its initial source.
    journal.validate_job(world.data, paid, job, world.get)
    assert (job.definition, paid.definition) == original
    assert paid.definition["initial_work"]["remaining_work"]["numerator"] == (200 if legacy else 260)


@pytest.mark.parametrize("key,value", [
    ("trainer_id", True), ("trainer_id", "1"), ("trainee_id", -1), ("job_id", "bad"),
    ("version_id", "BAD"), ("slot_id", ""), ("schema", "unknown"),
])
def test_noncanonical_binding_is_rejected(key, value):
    world = World()
    version = world.append("ADOPT")
    binding = journal.binding(version)
    binding[key] = value
    with pytest.raises(DomainError):
        journal.positions(binding)


def test_same_operator_cannot_occupy_both_roles():
    world = World()
    value = journal.binding(world.append("ADOPT"))
    value["trainer_id"] = value["trainee_id"]
    with pytest.raises(DomainError):
        journal.positions(value)


@pytest.mark.parametrize("field,value", [
    ("account_id", 2), ("uid", "other"), ("data_hash", "other"), ("sequence", True),
    ("previous_id", "bad"), ("event_id", "bad"), ("origin", "PREPARE"),
])
def test_bad_version_identity_is_rejected(field, value):
    world = World()
    version = world.append("ADOPT")
    setattr(version, field, value)
    with pytest.raises(DomainError):
        world.validate()


def test_recomputed_source_checksum_does_not_hide_AP_fabrication():
    world = World()
    world.append("ADOPT")
    world.last.definition["frame"]["workers"]["1"]["ap"]["numerator"] += 1
    world.last.definition_hash = fingerprint(world.last.definition)
    with pytest.raises(DomainError):
        world.validate()


def test_running_assignment_cannot_reset_work_or_replace_the_learner():
    world = World()
    world.start()
    world.append("ASSIGN", trainer=3, work=clock.Work(0, 0, Fraction(259)))
    with pytest.raises(DomainError):
        world.validate()


@pytest.mark.parametrize("field,value", [("initial_due_at", NOW + 201), ("mode", "LEGACY"),
    ("account_id", 2), ("version_id", "missing"), ("adopted_at", NOW + 1)])
def test_paid_mapping_is_not_a_free_pass_for_changed_payment_or_work(field, value):
    world = World()
    _, paid = world.start()
    setattr(paid, field, value)
    with pytest.raises(DomainError):
        world.validate()


def test_duplicate_sequence_missing_root_or_orphan_mapping_is_rejected():
    world = World()
    _, paid = world.start()
    world.records[1].sequence = 1
    with pytest.raises(DomainError):
        world.validate()
    world.records[1].sequence = 2
    world.paid.clear()
    with pytest.raises(DomainError):
        world.validate()
    world.paid.append(paid)
    paid.version_id = ident()
    with pytest.raises(DomainError):
        world.validate()


def test_every_v9_observation_requires_the_same_source_bound_roles_and_paid_work():
    world = World()
    world.start()
    journal.validate_bound_state(world.data, world.last, world.get)
    world.last.definition["bindings"]["training"]["job_id"] = None
    with pytest.raises(DomainError):
        journal.validate_bound_state(world.data, world.last, world.get)


def test_recomputed_job_checksum_cannot_make_mastery_cost_free():
    world = World()
    job, paid = world.start()
    job.definition["source"]["levelUpCost"] = []
    job.definition_hash = fingerprint(job.definition)
    paid.definition["job_definition_hash"] = job.definition_hash
    paid.definition_hash = fingerprint(paid.definition)
    with pytest.raises(DomainError):
        world.validate()


@pytest.mark.parametrize("change", ["remove_consumer", "remove_binding", "unrecorded_adoption"])
def test_generic_input_cannot_bypass_explicit_training_adoption_or_drop_the_consumer(change):
    world = World()
    source = world.append("ADOPT")
    before = world.get(m.BuildingMoraleVersion, source.definition["before_morale_id"])
    after = copy.deepcopy(world.last)
    after.definition["command"] = {}
    if change != "unrecorded_adoption":
        before = world.last
        after.previous_id, after.observed_at = before.id, before.observed_at
        if change == "remove_consumer":
            after.definition["production"].pop("training_context")
        else:
            after.definition["bindings"]["training"] = None
    current = morale._unpack(world.data.building_morale_rules, before.definition["frame"])
    with pytest.raises(DomainError):
        replay.step(world.data, before, current, after, [], [], [], get=world.get)


@pytest.mark.parametrize("legacy", [False, True])
def test_a_running_job_cannot_be_hidden_by_removing_both_its_mapping_and_versions(legacy):
    world = World()
    _, paid = world.start(legacy=legacy)
    root = world.get(m.TrainingAssistVersion, paid.version_id)
    world.records.clear()
    world.paid.clear()
    if legacy:
        world.last = world.get(m.BuildingMoraleVersion, root.definition["before_morale_id"])
        world.append("ADOPT")
    with pytest.raises(DomainError):
        world.validate()
