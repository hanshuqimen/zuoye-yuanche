"""A different form must not earn the base form's still-pinned module tasks."""

from types import SimpleNamespace

import pytest
from test_module_unlock import unlock_runtime as unlock_runtime

from terralocal.server.domain import module_cumulative, module_missions
from terralocal.server.domain.context import Context


@pytest.mark.parametrize("unlock_runtime", ["second-task", "battle-count-task"], indirect=True)
def test_alt_form_does_not_inherit_base_stage_or_cumulative_admission(unlock_runtime):
    runtime = unlock_runtime
    with runtime.database.transaction(write=False) as session:
        ctx = Context(session, runtime.data, 1)
        op = ctx.operator(1)
        source = SimpleNamespace(practice=False, started_at=ctx.now, stage_id="test_1",
            native_context={"formation_mode": "PLAYER_SQUAD"}, squad_snapshot=[{
                "charInstId": op.id, "charId": op.char_id, "evolvePhase": op.evolve_phase,
                "level": op.level, "skillIndex": 0}])
        # Both existing rule types genuinely qualify for this actor/growth.
        stage = module_missions.freeze(ctx, source)["value"]["entries"]
        cumulative = module_cumulative.freeze(ctx, source)["value"]["entries"]
        assert stage and cumulative
        source.squad_snapshot[0]["tmplId"] = op.char_id
        assert module_missions.freeze(ctx, source)["value"]["entries"] == stage
        assert module_cumulative.freeze(ctx, source)["value"]["entries"] == cumulative
        # Only the effective identity changes. A skill index shared with the
        # base does not establish the unresolved alternate-form entitlement.
        source.squad_snapshot[0]["tmplId"] = "authored-owned-alt-form"
        assert module_missions.freeze(ctx, source)["value"]["entries"] == []
        assert module_cumulative.freeze(ctx, source)["value"]["entries"] == []
