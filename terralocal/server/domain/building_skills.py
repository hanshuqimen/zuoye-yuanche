"""Opt-in fixed-skill trajectories; adoption never refills AP or rewrites old rows."""
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as state
from terralocal.server.domain.errors import DomainError


def adopt(ctx, *, reason):
    from terralocal.server.persistence.migrations import BUILDING_SKILL_REVISION, revision_at_least

    stamp = ctx.session.connection().exec_driver_sql('SELECT version_num FROM alembic_version').scalar_one()
    if not revision_at_least(stamp, BUILDING_SKILL_REVISION):
        raise DomainError('BUILDING_SKILL_SCHEMA_REQUIRED', '技能联合结算需要先完成数据库迁移', 503)
    last, point, frame = manufacture._point(ctx)
    if production.is_skilled(point.production):
        raise DomainError('BUILDING_SKILLS_ALREADY_ADOPTED', '已有技能轨迹不能重新采用或重填状态', 409)
    source = state._catalog(ctx.data)
    action = {'op': 'ADOPT', 'reason': reason, 'catalog_hash': source.hash}
    projected = state.adopt(ctx.data, frame, point.production, last.definition['members'], action)
    last = morale._freeze_observation(ctx, last, point, frame)
    definition = morale._definition(last.definition['bindings'], projected.frame, last.definition['members'],
        last.definition['reason'], {'skills': action}, data=ctx.data, production=projected.production)
    morale._append(ctx, last, 'INPUTS', definition)
    morale.history(ctx)
    return {}


def inspect(ctx):
    last, root = morale.history(ctx)
    source = state._catalog(ctx.data)
    if last is None or not production.is_skilled(last.definition.get('production')):
        return {'adopted': False, 'catalog': source.inspect(), 'nativeAcceptanceVerified': False}
    point, frame = cursor.read(ctx, last, root)
    projected = cursor.project(ctx.data, last, frame, max(0, ctx.now - point.observed_at), point.production)
    return {'adopted': True, 'catalog': source.inspect(), 'policy': dict(production.descriptor(projected.production)[1]),
        'observedAt': point.observed_at, 'projectedAt': max(ctx.now, point.observed_at),
        'production': projected.production, 'frame': morale._pack(projected.frame),
        'nativeAcceptanceVerified': False}
