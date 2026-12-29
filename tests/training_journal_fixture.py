"""Authored boundary graphs; no native capture, wallet or production-save claim."""

import copy
import uuid
from types import SimpleNamespace

from test_building_training_state import members
from training_clock_fixture import SLOT, data, frame

from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_training_clock as clock
from terralocal.server.domain import building_training_journal as journal
from terralocal.server.domain import building_training_state as state
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m

NOW = 1_800_300_000


def ident():
    return str(uuid.uuid4())


class World:
    def __init__(self):
        self.data, self.objects, self.records, self.paid = data(), {}, [], []
        self.owner = self.put(m.Account, id=1, uid="1")
        self.base_frame = frame(trainer=None)
        room = {**self.data.training_catalog.room(SLOT, 3), "preparation": "Authored journal-only QA"}
        self.room = self.put(m.NativeTrainingRoom, account_id=1, uid="1", slot_id=SLOT,
            data_hash=self.data.training_catalog.data_hash, definition=room, definition_hash=fingerprint(room),
            level=3, trainee_id=2)
        owned = members(self.data, self.base_frame)
        for key, member in owned.items():
            self.put(m.Operator, id=int(key), account_id=1, char_id=member["char_id"])
        self.member_data = owned
        underlying = skills.pack(self.data, production.empty(self.data, self.base_frame), skills.context(self.data, owned))
        bindings = {"room_cut": 0, "staff_cut": 0, "diy_cut": 0, "training": {"slot_id": SLOT, "trainee_id": 2}}
        self.last = self.put(m.BuildingMoraleVersion, id=ident(), account_id=1, uid="1",
            data_hash=self.data.training_catalog.data_hash, origin="INPUTS", observed_at=NOW, sequence=1, previous_id=None,
            definition=morale._definition(bindings, self.base_frame, owned, "Authored journal-only QA",
                data=self.data, production=underlying))

    def put(self, model, **values):
        row = SimpleNamespace(**values)
        keys = list(model.__table__.primary_key.columns)
        key = tuple(getattr(row, column.name) for column in keys)
        self.objects[(model, key[0] if len(key) == 1 else key)] = row
        return row

    def get(self, model, key):
        return self.objects.get((model, key))

    def append(self, origin, *, trainer=None, trainee=2, work=None, job=None, version_id=None):
        before = self.last
        key, after_id = version_id or ident(), ident()
        station = clock.Station(SLOT, str(trainer) if trainer is not None else None,
            str(trainee) if trainee is not None else None, work)
        context = state.pack(self.data, station, 3, skills.context(self.data, self.member_data)["qualifications"])
        frozen = journal.definition(before.id, after_id, context, trainer_id=trainer, trainee_id=trainee,
            job_id=job.id if job is not None else None, room_definition_hash=self.room.definition_hash)
        version = self.put(m.TrainingAssistVersion, id=key, account_id=1, uid="1", data_hash=self.room.data_hash,
            sequence=len(self.records) + 1, previous_id=self.records[-1].id if self.records else None,
            origin=origin, observed_at=NOW, definition=frozen, definition_hash=fingerprint(frozen), event_id=ident())
        self.put(m.DomainEvent, id=version.event_id, account_id=1, event_type=journal.EVENT,
            occurred_at=NOW, payload=journal.payload(version))
        bindings = {**before.definition["bindings"], "training": journal.binding(version)}
        old_frame = morale._unpack(self.data.building_morale_rules, before.definition["frame"])
        candidate = journal.placement_frame(old_frame, before.definition["bindings"]["training"], bindings["training"])
        value = copy.deepcopy(before.definition["production"])
        value["training_context"] = context
        result = production.normalize(self.data, candidate, value)
        after = self.put(m.BuildingMoraleVersion, id=after_id, account_id=1, uid="1", data_hash=self.room.data_hash,
            previous_id=before.id, sequence=before.sequence + 1, observed_at=NOW, origin="INPUTS",
            definition=morale._definition(bindings, result.frame, self.member_data, "Authored journal-only QA",
                {"training": {"version_id": key}}, data=self.data, production=result.production))
        self.last = after
        self.records.append(version)
        return version

    def start(self, *, legacy=False):
        if not legacy:
            self.append("ADOPT")
            self.append("ASSIGN", trainer=1)
        root = ident()
        source = {**self.data.training_catalog.skill(self.member_data["2"]["char_id"], 0, 0),
            "room_definition_hash": self.room.definition_hash}
        job = self.put(m.TrainingJob, id=ident(), account_id=1, uid="1", data_hash=self.room.data_hash,
            char_id=self.member_data["2"]["char_id"], room_slot=SLOT, operator_id=2,
            skill_id=source["skill_id"], skill_index=0, initial_level=0, target_level=1,
            started_at=NOW - 60 if legacy else NOW, state="RUNNING")
        work = clock.Work(0, 0, 200 if legacy else 260)
        version = self.append("ADOPT" if legacy else "START", trainer=None if legacy else 1,
            work=work, job=job, version_id=root)
        due = NOW + 200 if legacy else journal.deadline(self.data, self.last)
        if not legacy:
            source["assistance"] = {"schema": journal.JOB_SCHEMA, "source_version_id": root, "initial_due_at": due}
        job.definition, job.definition_hash, job.due_at = source, fingerprint(source), due
        frozen = journal.job_definition(self.data, job, version, mode="LEGACY" if legacy else "NEW", initial_due_at=due)
        paid = self.put(m.TrainingAssistJob, job_id=job.id, account_id=1, uid="1", data_hash=self.room.data_hash,
            version_id=root, mode="LEGACY" if legacy else "NEW", adopted_at=NOW, initial_due_at=due,
            definition=frozen, definition_hash=fingerprint(frozen))
        self.paid.append(paid)
        return job, paid

    def validate(self):
        jobs = [row for (model, _), row in self.objects.items() if model is m.TrainingJob]
        return journal.validate(self.data, self.owner, self.records, self.paid, self.get, jobs=jobs)
