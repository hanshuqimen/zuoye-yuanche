"""Explicit, source-bound collection adoption; draws and grants are separate."""
import copy
from types import SimpleNamespace

from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_meeting_work as work
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain.errors import DomainError


def adopt(ctx, *, reason, extras):
    from terralocal.server.persistence.migrations import (
        BUILDING_MEETING_COLLECTION_REVISION,
        revision_at_least,
    )

    if type(reason) is not str or not reason.strip() or '\x00' in reason or len(reason) > 500:
        raise work.bad()
    stamp = ctx.session.connection().exec_driver_sql('SELECT version_num FROM alembic_version').scalar_one()
    if not revision_at_least(stamp, BUILDING_MEETING_COLLECTION_REVISION):
        raise DomainError('BUILDING_MEETING_SCHEMA_REQUIRED', '采集轨迹需要先完成数据库迁移', 503)
    last, point, frame = manufacture._point(ctx)
    if production.is_meeting(point.production):
        raise DomainError('BUILDING_MEETING_ALREADY_ADOPTED', '已有采集来源不能重复采用或重填进度', 409)
    if not production.is_hire(point.production):
        raise DomainError('BUILDING_MEETING_JOINT_SOURCE_REQUIRED', '采集采用需要已有完整联合生产来源', 409)
    rules, _ = work.source(ctx.data)
    if work.slots(frame) != {rules.slot_id}:
        raise DomainError('BUILDING_MEETING_REQUIRED', '采集采用需要当前匹配的已完成会客室', 409)
    binding = skills.context(ctx.data, last.definition['members'])
    qualified = {ident: {key: row[key] for key in ('phase', 'level')} for ident, row in binding['qualifications'].items()}
    declared = work.initial(ctx.data, frame, extras, qualified)
    action = {'op': 'ADOPT', 'reason': reason, 'context': declared}
    projected = skills.meeting_action(ctx.data, frame, point.production, action)
    last = morale._freeze_observation(ctx, last, point, frame)
    definition = morale._definition(last.definition['bindings'], projected.frame, last.definition['members'],
        last.definition['reason'], {'meeting_work': copy.deepcopy(action)}, data=ctx.data, production=projected.production)
    morale._append(ctx, last, 'INPUTS', definition)
    morale.history(ctx)
    return {}


def current(ctx):
    last, root = morale.history(ctx)
    if last is None or not production.is_meeting(last.definition.get('production')):
        return None
    point, frame = cursor.read(ctx, last, root)
    at = max(ctx.now, point.observed_at)
    projected = cursor.project(ctx.data, last, frame, at - point.observed_at, point.production)
    return SimpleNamespace(version=last, point=point, at=at, frame=projected.frame, production=projected.production)


def inspect(ctx):
    rules, identity = work.source(ctx.data)
    point = current(ctx)
    result = {'adopted': point is not None, 'catalogHash': rules.hash, 'sourceIdentity': identity,
        'naturalGenerationImplemented': False, 'nativeAcceptanceVerified': False}
    if point is not None:
        result.update(projectedAt=point.at, context=copy.deepcopy(point.production['meeting_context']),
            frame=morale._pack(point.frame), policy=dict(skills.MEETING_POLICY))
    return result
