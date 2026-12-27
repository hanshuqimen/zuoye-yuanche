"""Workshop coexistence with meeting and preserving adoption/acceleration boundaries."""

import copy

from natural_building_fixture import command
from workshop_consumer_fixture import make_runtime

from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain import building_trading as trading
from terralocal.server.domain import building_trading_state as trade_state
from terralocal.server.domain import building_workshop_state as workshop
from terralocal.server.services.runtime import Runtime


def test_v7_meeting_progress_and_ap_survive_v8_observation_and_cold_recovery(tmp_path):
    runtime = make_runtime(tmp_path, meeting=True)
    try:
        _, point, frame = command(runtime, manufacture._point)
        assert production.is_meeting(point.production)
        predicted = production.forecast(runtime.data, frame, point.production, 60)
        legacy = {k: copy.deepcopy(v) for k, v in point.production.items() if k != "workshop_context"}
        baseline = copy.deepcopy(frame)
        baseline["workers"]["3"].update(slot_id="", index=-1)
        expected = production.forecast(runtime.data, baseline, legacy, 60)
        assert {
            k: v for k, v in predicted.production.items() if k != "workshop_context"
        } == expected.production
        assert predicted.frame["workers"]["3"]["ap"] == 3000
        assert predicted.production["meeting_context"] != point.production["meeting_context"]
        token = runtime._test_token
        user = runtime.sync(token)["user"]
        runtime.database.close()
        cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
        try:
            assert cold.sync(token)["user"] == user
            assert command(cold, manufacture._point)[0].definition["schema"] == workshop.TRAJECTORY_SCHEMA
        finally:
            cold.database.close()
    finally:
        runtime.database.close()


def test_manufacture_drone_acceleration_keeps_workshop_source_and_instant_worker_ap(tmp_path):
    runtime = make_runtime(tmp_path)
    try:
        _, before, frame = command(runtime, manufacture._point)
        command(runtime, lambda ctx: manufacture.accelerate(ctx, "output_b", 1))
        _, after, updated = command(runtime, manufacture._point)
        assert after.production["workshop_context"] == before.production["workshop_context"]
        assert updated["workers"]["3"] == frame["workers"]["3"]
        assert after.production["power_context"] != before.production["power_context"]
    finally:
        runtime.database.close()


def test_trading_drone_acceleration_keeps_workshop_source_and_instant_worker_ap(tmp_path):
    runtime = make_runtime(tmp_path)
    try:

        def move(ctx):
            staffing.assign(ctx, "output_c", [2])
            morale.refresh(ctx)

        command(runtime, move)
        _, before, frame = command(runtime, manufacture._point)
        _, stations, _ = trade_state.unpack(runtime.data, before.production)
        ident = stations["output_c"].queue.pending.order.inst_id
        command(runtime, lambda ctx: trading.accelerate(ctx, "output_c", ident, 1))
        _, after, updated = command(runtime, manufacture._point)
        assert after.production["workshop_context"] == before.production["workshop_context"]
        assert updated["workers"]["3"] == frame["workers"]["3"]
        assert after.production["power_context"] != before.production["power_context"]
    finally:
        runtime.database.close()


def test_power_and_office_can_be_adopted_after_workshop_without_dropping_its_binding(tmp_path):
    runtime = make_runtime(tmp_path, staffed=False)
    try:
        last, point, frame = command(runtime, manufacture._point)
        frame["workers"]["1"].update(slot_id="", index=-1)
        queues, enabled = production.unpack(runtime.data, point.production)
        base = skills.pack(
            runtime.data, production.pack(runtime.data, queues, enabled), point.production["skill_context"]
        )
        adopted = skills.workshop_action(
            runtime.data,
            frame,
            base,
            last.definition["members"],
            {
                "op": "ADOPT",
                "reason": "Explicit pure lower-mode adoption",
                "catalog_hash": runtime.building_workshop_skill_catalog.hash,
            },
        )
        instant = adopted.production["workshop_context"]
        powered = skills.adopt_power(
            runtime.data,
            adopted.frame,
            adopted.production,
            last.definition["members"],
            {"op": "ADOPT", "reason": "Explicit power source", "context": point.production["power_context"]},
        )
        office = skills.hire_action(
            runtime.data,
            powered.frame,
            powered.production,
            {
                "op": "ADOPT",
                "reason": "Explicit office source",
                "catalog_hash": runtime.data.building_hire_rules.hash,
            },
        )
        assert office.production["workshop_context"] == instant
        assert (
            production.is_hire(office.production)
            and production.descriptor(office.production)[0] == workshop.TRAJECTORY_SCHEMA
        )
    finally:
        runtime.database.close()


def test_meeting_can_be_adopted_after_workshop_without_discarding_either_context(tmp_path):
    runtime = make_runtime(tmp_path, meeting=True, staffed=False)
    try:
        last, point, frame = command(runtime, manufacture._point)
        raw = copy.deepcopy(point.production)
        original_meeting = raw.pop("meeting_context")
        raw.pop("workshop_context")
        raw["schema"] = skills.HIRE_TRADING_SCHEMA
        adopted = skills.workshop_action(
            runtime.data,
            frame,
            raw,
            last.definition["members"],
            {
                "op": "ADOPT",
                "reason": "Explicit workshop before collection",
                "catalog_hash": runtime.building_workshop_skill_catalog.hash,
            },
        )
        result = skills.meeting_action(
            runtime.data,
            adopted.frame,
            adopted.production,
            {"op": "ADOPT", "reason": "Explicit collection after workshop", "context": original_meeting},
        )
        assert result.production["workshop_context"] == adopted.production["workshop_context"]
        assert result.production["meeting_context"] == original_meeting
        assert production.is_meeting(result.production)
        assert production.descriptor(result.production)[0] == workshop.TRAJECTORY_SCHEMA
    finally:
        runtime.database.close()
