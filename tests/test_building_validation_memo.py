"""Validation reuse must detect changed fields and newly visible dependencies."""
import pytest
from power_persistence_fixture import command, create
from test_social_shop import rows

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m


@pytest.mark.parametrize('case', ['inline-room', 'cursor-boolean', 'new-training-row', 'orphan-room-event', 'orphan-ap-event'])
def test_validation_memo_rechecks_changed_rows_and_missing_dependencies_in_the_same_transaction(tmp_path, case):
    runtime = create(tmp_path)
    try:
        frozen = rows(runtime)
        def damage(ctx):
            construction.history(ctx)
            morale.history(ctx)
            construction.history(ctx)
            morale.history(ctx)
            if case == 'inline-room':
                ctx.rows(m.BuildingRoomVersion)[0].definition['unexpected'] = True
            elif case == 'cursor-boolean':
                point = ctx.session.get(m.BuildingMoraleCursor, 1)
                point.production['power_context']['debit_cut'] = False  # Retain the untracked JSON instance through the read.
            elif case == 'new-training-row':
                base = ctx.session.get(m.NativeBuildingAccount, 1)
                ctx.session.add(m.NativeTrainingRoom(account_id=1, uid=base.uid, data_hash=base.data_hash,
                    slot_id='output_a', level=1, trainee_id=None, created_at=ctx.now, last_observed_at=ctx.now,
                    preparation_event_id=base.preparation_event_id, definition={}, definition_hash='authored-invalid-link'))
            elif case == 'orphan-room-event':
                ctx.emit(construction.STARTED, room_version_id='authored-orphan')
            else:
                ctx.emit(morale.CHANGED, morale_version_id='authored-orphan', sequence=-1)
            if case == 'orphan-ap-event':
                morale.history(ctx)
            else:
                construction.history(ctx)
        with pytest.raises(DomainError):
            command(runtime, damage)
        assert rows(runtime) == frozen
    finally:
        runtime.database.close()
