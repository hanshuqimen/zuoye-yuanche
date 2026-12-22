"""Real SQLite charging phase and shared debits, isolated from player saves."""
from fractions import Fraction as F

from power_persistence_fixture import clock, command, create

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_power_ledger as power
from terralocal.server.domain import building_power_state
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime


def wallet(ctx):
    construction.history(ctx)
    native = ctx.session.get(m.NativeBuildingAccount, ctx.account_id)
    point = ctx.session.get(m.BuildingMoraleCursor, ctx.account_id)
    battery = building_power_state.unpack(ctx.data, point.production['power_context'])
    return native.labor_value, native.labor_progress, battery, point.production['power_context']['debit_cut']


def test_shared_wallet_preserves_fractional_charging_through_observation_and_cold_open(tmp_path):
    runtime = create(tmp_path)
    clock(runtime, 1)
    command(runtime, lambda ctx: power.current(ctx, observe=True))
    value, progress, battery, debit = command(runtime, wallet)
    assert value == 50 and progress == 1 and battery.progress == F(5, 4) and debit == 0
    settings, accepted = runtime.settings, runtime._natural_reference
    runtime.database.close()
    cold = Runtime(settings, accepted_snapshot=accepted)
    try:
        assert command(cold, wallet) == (value, progress, battery, debit)
    finally:
        cold.database.close()


def test_manufacture_debit_uses_the_projected_shared_wallet_and_keeps_its_exact_phase(tmp_path):
    runtime = create(tmp_path)
    try:
        clock(runtime, 1)
        command(runtime, lambda ctx: manufacture.accelerate(ctx, 'output_b', 1))
        value, progress, battery, debit = command(runtime, wallet)
        assert (value, progress, battery.progress, debit) == (49, 1, F(5, 4), 1)
        command(runtime, morale.history)
    finally:
        runtime.database.close()
