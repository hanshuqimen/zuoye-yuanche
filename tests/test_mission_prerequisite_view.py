"""Current transaction views remove repeated missing-row SQL, not claim gates."""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from terralocal.server.domain import mission_roster, missions
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m


@pytest.fixture
def world():
    engine = create_engine("sqlite://")
    m.Base.metadata.create_all(engine, tables=[m.Account.__table__, m.MissionProgress.__table__,
        m.StageProgress.__table__, m.Operator.__table__])
    with Session(engine) as session:
        session.add_all([m.Account(id=ident, uid=str(ident), name="QA" + str(ident), preset="Vanilla", created_at=0)
                         for ident in (1, 2)])
        session.flush()
        parent = {"id": "parent", "type": "SUB", "template": "UpgradePlayer", "templateType": "0",
            "param": ["0", "2"], "missionGroup": "parent_group", "periodicalPoint": 0,
            "countEndTs": -1, "preMissionIds": None, "unlockCondition": None, "unlockParam": None, "rewards": []}
        child = {**parent, "id": "child", "missionGroup": "child_group", "preMissionIds": ["parent"]}
        groups = {ident + "_group": {"id": ident + "_group", "type": "SUB", "missionIds": [ident],
            "preMissionGroup": None, "rewards": None, "period": None, "startTs": -1, "endTs": -1}
                  for ident in ("parent", "child")}
        table = {"missions": {"parent": parent, "child": child}, "missionGroups": groups}
        data = SimpleNamespace(stages={"stage_gate": {}}, constants={"maxPlayerLevel": 100},
            roster_mission_catalog=SimpleNamespace(rules={"child": {}}), table=lambda _: table)
        def context(account_id=1):
            return SimpleNamespace(session=session, account_id=account_id, data=data, now=100,
                profile=SimpleNamespace(level=2), rows=lambda entity: session.scalars(
                    select(entity).where(entity.account_id == account_id)).all())
        yield SimpleNamespace(engine=engine, session=session, table=table, parent=parent, child=child,
            group=groups["child_group"], ctx=context(), context=context)
    engine.dispose()


def add(world, ident="parent", *, account=1, period="permanent", claimed=True):
    row = m.MissionProgress(account_id=account, mission_id=ident, period=period, progress=2, claimed=claimed)
    world.session.add(row)
    world.session.flush()
    return row


def locked(world, *, permanent=None):
    with pytest.raises(DomainError) as error:
        missions._prerequisites(world.ctx, world.table, world.child, world.group, permanent=permanent)
    assert error.value.code == "MISSION_LOCKED"


def test_empty_preloaded_view_removes_repeated_missing_row_queries_without_unlocking(world):
    statements = []
    def observed(_conn, _cursor, statement, _params, _context, _many):
        if statement.lstrip().upper().startswith("SELECT") and "mission_progress" in statement:
            statements.append(statement)
    event.listen(world.engine, "before_cursor_execute", observed)
    try:
        for _ in range(120):
            locked(world)
        assert len(statements) == 120
        statements.clear()
        view = {row.mission_id: row for row in world.ctx.rows(m.MissionProgress) if row.period == "permanent"}
        for _ in range(120):
            locked(world, permanent=view)
        assert len(statements) == 1
    finally:
        event.remove(world.engine, "before_cursor_execute", observed)


def test_current_ORM_view_sees_claim_changes_and_default_path_uses_live_rows(world):
    row = add(world, claimed=False)
    view = {"parent": row}
    locked(world, permanent=view)
    row.claimed = True
    missions._prerequisites(world.ctx, world.table, world.child, world.group, permanent=view)
    row.claimed = False
    locked(world)  # No reconciliation view is cached into a subsequent claim.
    row.claimed = True
    missions._prerequisites(world.ctx, world.table, world.child, world.group)


@pytest.mark.parametrize("account,ident,period", [(2, "parent", "permanent"), (1, "other", "permanent"),
                                               (1, "parent", "daily:1")])
def test_supplied_view_cannot_cross_account_mission_or_period(world, account, ident, period):
    row = add(world, ident, account=account, period=period)
    with pytest.raises(DomainError) as error:
        missions._prerequisites(world.ctx, world.table, world.child, world.group, permanent={"parent": row})
    assert error.value.code == "INVALID_MISSION_PROGRESS" and error.value.status == 503


@pytest.mark.parametrize("state,stars,allowed", [("2", 0, False), ("2", 1, True), ("3", 2, False), ("3", 3, True)])
def test_stage_gate_remains_independent_from_preloaded_claims(world, state, stars, allowed):
    row = add(world)
    world.session.add(m.StageProgress(account_id=1, stage_id="stage_gate", stars=stars))
    definition = {**world.child, "unlockCondition": "StageCondition", "unlockParam": [state, "stage_gate"]}
    if allowed:
        missions._prerequisites(world.ctx, world.table, definition, world.group, permanent={"parent": row})
    else:
        with pytest.raises(DomainError) as error:
            missions._prerequisites(world.ctx, world.table, definition, world.group, permanent={"parent": row})
        assert error.value.code == "MISSION_LOCKED"


@pytest.mark.parametrize("claimed_at,allowed", [(None, False), (101, False), (100, True)])
def test_GUIDE_group_reward_receipt_and_time_are_not_bypassed(world, monkeypatch, claimed_at, allowed):
    from terralocal.server.domain import mission_groups

    row = add(world)
    world.table["missionGroups"]["parent_group"].update(type="GUIDE", rewards=[{"id": "authored"}])
    world.group["preMissionGroup"] = "parent_group"
    claims = {} if claimed_at is None else {"parent_group": SimpleNamespace(claimed_at=claimed_at)}
    monkeypatch.setattr(mission_groups, "history", lambda ctx: claims)
    if allowed:
        missions._prerequisites(world.ctx, world.table, world.child, world.group, permanent={"parent": row})
    else:
        locked(world, permanent={"parent": row})


def test_reconciliation_unlocks_after_claim_and_rechecks_account_and_deleted_rows(world):
    row = add(world, claimed=False)
    assert not mission_roster.reconcile(world.ctx)
    row.claimed = True
    assert mission_roster.reconcile(world.ctx)
    child = world.session.get(m.MissionProgress, (1, "child", "permanent"))
    assert child.progress == 2 and not child.claimed
    assert not mission_roster.reconcile(world.context(2))
    world.session.commit()
    world.session.delete(row)
    world.session.delete(child)
    world.session.commit()
    assert not mission_roster.reconcile(world.ctx)
    assert world.session.get(m.MissionProgress, (1, "child", "permanent")) is None


def test_empty_predecessor_group_and_non_GUIDE_reward_rules_keep_old_failures(world):
    world.child["preMissionIds"] = None
    world.group["preMissionGroup"] = "parent_group"
    world.table["missionGroups"]["parent_group"]["missionIds"] = []
    locked(world, permanent={})
    world.table["missionGroups"]["parent_group"].update(missionIds=["parent"], rewards=[{"id": "authored"}])
    with pytest.raises(DomainError) as error:
        missions._prerequisites(world.ctx, world.table, world.child, world.group, permanent={"parent": add(world)})
    assert error.value.code == "MISSION_GROUP_UNSUPPORTED"
