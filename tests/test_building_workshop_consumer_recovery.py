"""Reject unsupported skills, forged sources and v8 downgrades before startup writes."""

import copy

import pytest
from natural_building_fixture import command
from test_social_shop import rows
from workshop_consumer_fixture import make_runtime, tables

from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain import building_workshop_adoption as adoption
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import CLUE_RECYCLE_REVISION
from terralocal.server.services.runtime import Runtime


def test_unknown_workshop_condition_is_not_ignored_and_stationing_rolls_back(tmp_path):
    values = tables()
    values["building_data"]["buffs"]["workshop-fixed"]["description"] += "，同时未知条件使其失效"
    runtime = make_runtime(tmp_path, staffed=False, values=values)
    try:
        frozen = rows(runtime)

        def action(ctx):
            staffing.assign(ctx, "function_a", [3])
            morale.refresh(ctx)

        with pytest.raises(DomainError) as raised:
            command(runtime, action)
        assert raised.value.code == "BUILDING_SKILL_RULE_UNAVAILABLE"
        assert rows(runtime) == frozen
    finally:
        runtime.database.close()


def test_failure_after_input_append_rolls_back_every_source_and_retry_can_adopt(tmp_path):
    runtime = make_runtime(tmp_path, adopted=False, staffed=False)
    try:
        frozen = rows(runtime)

        def action(ctx):
            adoption.adopt(ctx, reason="Explicit attempt with injected later failure")
            raise RuntimeError("Injected after workshop consumer append")

        with pytest.raises(RuntimeError, match="Injected"):
            command(runtime, action)
        assert rows(runtime) == frozen
        command(runtime, lambda ctx: adoption.adopt(ctx, reason="Retry after rolled-back attempt"))
        assert (
            command(runtime, manufacture._point)[0].definition["schema"]
            == production.WORKSHOP_TRAJECTORY_SCHEMA
        )
    finally:
        runtime.database.close()


@pytest.mark.parametrize(
    "damage", ["catalog", "policy", "qualification", "missing-context", "stamp", "downgrade"]
)
def test_forged_source_or_downgrade_is_rejected_readonly_even_with_updated_event_and_definition_hash(
    tmp_path, damage
):
    runtime = make_runtime(tmp_path, staffed=False)
    command(runtime, lambda ctx: morale.set_activity(ctx, {"output_a": "STOPPED"}))
    with runtime.database.transaction() as session:
        row = session.query(m.BuildingMoraleVersion).order_by(m.BuildingMoraleVersion.sequence.desc()).first()
        altered = copy.deepcopy(row.definition)
        context = altered["production"]["workshop_context"]
        if damage == "catalog":
            context["skill_catalog_hash"] = "other"
        elif damage == "policy":
            context["policy"]["unknown_active_skills"] = "ignore"
        elif damage == "qualification":
            context["qualifications"]["3"]["level"] = 3
        elif damage == "missing-context":
            altered["production"].pop("workshop_context")
        elif damage == "downgrade":
            altered["production"].pop("workshop_context")
            altered["schema"], policy = production.descriptor(altered["production"])
            altered["policy"] = copy.deepcopy(policy)
            assert altered["schema"] == skills.HIRE_TRAJECTORY_SCHEMA
        else:
            session.connection().exec_driver_sql(
                "UPDATE alembic_version SET version_num=?", (CLUE_RECYCLE_REVISION,)
            )
        row.definition, row.definition_hash = altered, fingerprint(altered)
        session.get(m.DomainEvent, row.event_id).payload = morale._payload(row)
    runtime.database.close()
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    assert rows(runtime) == frozen


@pytest.mark.parametrize("powered", [False, True])
def test_v4_and_v5_modes_accept_explicit_workshop_without_forcing_office_or_trade_adoption(tmp_path, powered):
    runtime = make_runtime(tmp_path, staffed=False)
    try:
        _, point, frame = command(runtime, manufacture._point)
        frame["workers"]["1"].update(slot_id="", index=-1)
        queues, enabled = production.unpack(runtime.data, point.production)
        binding = point.production["skill_context"]
        kwargs = {"power_context": point.production["power_context"]} if powered else {}
        legacy = skills.pack(runtime.data, production.pack(runtime.data, queues, enabled), binding, **kwargs)
        members = command(runtime, manufacture._point)[0].definition["members"]
        action = {
            "op": "ADOPT",
            "reason": "Explicit pure old-mode QA",
            "catalog_hash": runtime.building_workshop_skill_catalog.hash,
        }
        result = skills.workshop_action(runtime.data, frame, legacy, members, action)
        assert production.descriptor(result.production)[0] == production.WORKSHOP_TRAJECTORY_SCHEMA
        assert production.is_power(result.production) is powered
        assert not production.is_hire(result.production) and not production.is_trading(result.production)
        assert result.frame["workers"]["3"]["ap"] == 3000
        assert (
            production.normalize(runtime.data, result.frame, result.production).production
            == result.production
        )
    finally:
        runtime.database.close()
