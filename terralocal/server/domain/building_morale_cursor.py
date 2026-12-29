"""Bounded observation state backed by immutable AP input trajectories."""
import copy
import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_math as maths
from terralocal.server.domain import building_production_state as production_state
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

SCHEMA = 'building-morale-observation-v1'
FIELDS = ('account_id', 'uid', 'data_hash', 'catalog_hash', 'version_id', 'observed_at', 'frame')


def _bad():
    return DomainError('BUILDING_MORALE_CURSOR_INVALID', '基建心情观察余额、时刻或版本不匹配', 503)


def _hash(values):
    body = {'schema': SCHEMA, **{key: values[key] for key in FIELDS}}
    if values.get('production') is not None:
        body['schema'], body['production'] = 'building-production-observation-v2', values['production']
        if production_state.is_trading(values['production']):
            body['schema'] = 'building-production-observation-v3'
        if production_state.is_skilled(values['production']):
            body['schema'] = 'building-production-observation-v4'
        if production_state.is_power(values['production']):
            body['schema'] = 'building-production-observation-v5'
        if production_state.is_hire(values['production']):
            body['schema'] = 'building-production-observation-v6'
        if production_state.is_meeting(values['production']):
            body['schema'] = 'building-production-observation-v7'
        from terralocal.server.domain.building_workshop_state import enabled

        if enabled(values['production']):
            body['schema'] = 'building-production-observation-v8'
        from terralocal.server.domain.building_training_state import enabled as training_enabled

        if training_enabled(values['production']):
            body['schema'] = 'building-production-observation-v9'
    return fingerprint(body)


def adoption_values(version, base, *, observed_at=None, frame=None, production=None):
    """Clone a verified trajectory endpoint; never infer balances from caps or elapsed wall time."""
    if (base is None or version.account_id != base.account_id or version.uid != base.uid
            or version.data_hash != base.data_hash):
        raise _bad()
    at = version.observed_at if observed_at is None else observed_at
    powered = production_state.is_power(version.definition.get('production'))
    morale._int(at, version.observed_at, at if powered else base.last_observed_at)
    values = {'account_id': version.account_id, 'uid': version.uid, 'data_hash': version.data_hash,
        'catalog_hash': version.catalog_hash, 'version_id': version.id, 'observed_at': at,
        'frame': copy.deepcopy(version.definition['frame'] if frame is None else frame)}
    if production_state.is_joint(version.definition):
        values['production'] = copy.deepcopy(version.definition['production'] if production is None else production)
    elif production is not None:
        raise _bad()
    return {**values, 'state_hash': _hash(values)}


def project(data, version, frame, seconds, production=None):
    if production_state.is_joint(version.definition):
        return production_state.forecast(data, frame,
            version.definition['production'] if production is None else production, seconds)
    result = maths.advance(morale._source(data), frame, seconds)
    return SimpleNamespace(frame=result.frame, rates=result.rates, production=None)


def validate(data, base, version, row, root_frame=None):
    if version is None or row is None:
        raise _bad()
    rules = morale._source(data)
    if root_frame is None:
        root_frame = morale._unpack(rules, version.definition['frame'])
    morale._int(row.observed_at, version.observed_at, base.last_observed_at if base else -1)
    projected = project(data, version, root_frame, row.observed_at - version.observed_at)
    expected_frame = projected.frame
    expected = adoption_values(version, base, observed_at=row.observed_at, frame=morale._pack(expected_frame),
                               production=projected.production)
    actual = {key: getattr(row, key) for key in (*FIELDS, 'state_hash')}
    if production_state.is_joint(version.definition):
        actual['production'] = getattr(row, 'production', None)
    elif getattr(row, 'production', None) is not None:
        raise _bad()
    if row.catalog_hash != rules.hash or not same_json_value(actual, expected):
        raise _bad()
    # Keep canonical rational encoding even when a corrupt row supplies a recomputed checksum.
    morale._unpack(rules, row.frame)
    return expected_frame


def read(ctx, version, root_frame=None):
    from terralocal.server.domain import validation_memo as memo

    try:
        row = ctx.session.get(m.BuildingMoraleCursor, ctx.account_id)
        base = ctx.session.get(m.NativeBuildingAccount, ctx.account_id)
        construction = memo.value(ctx, 'construction')
        proof = construction[4] if construction is not None else None
        def check(get):
            if (proof and same_json_value(proof['cursor'], memo.snapshot(row))
                    and same_json_value(proof['version'], memo.snapshot(version))
                    and same_json_value(proof['native'], memo.snapshot(base))
                    and (root_frame is None or same_json_value(proof['root_frame'], root_frame))):
                return copy.deepcopy(proof['cursor_frame'])
            return validate(ctx.data, base, version, row, root_frame)
        frame = memo.evaluate(ctx, 'morale-cursor', {'row': row, 'base': base, 'version': version, 'root_frame': root_frame}, check)
        return row, copy.deepcopy(frame)
    except (DomainError, ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError) as error:
        raise _bad() from error


def _write(ctx, row, values, *, sync_wallet=True):
    if row is None:
        row = m.BuildingMoraleCursor(**values)
        ctx.session.add(row)
    else:
        for key, value in values.items():
            setattr(row, key, value)
    ctx.session.flush()
    if sync_wallet and production_state.is_power(row.production):
        from terralocal.server.domain.building_power_ledger import sync_wallet as sync_power_wallet

        sync_power_wallet(ctx, row)
        ctx.session.flush()
    return row


def bind(ctx, version):
    """Move the cursor to a committed-in-this-transaction immutable boundary."""
    base = ctx.session.get(m.NativeBuildingAccount, ctx.account_id)
    previous = ctx.session.get(m.BuildingMoraleCursor, ctx.account_id)
    if previous is None:
        if version.sequence != 1 or version.previous_id is not None or version.origin != 'PREPARE':
            raise _bad()
    else:
        if previous.version_id != version.previous_id or previous.observed_at > version.observed_at:
            raise _bad()
        validate(ctx.data, base, ctx.session.get(m.BuildingMoraleVersion, version.previous_id), previous)
    from terralocal.server.domain.building_manufacture_labor import is_acceleration

    return _write(ctx, previous, adoption_values(version, base), sync_wallet=not is_acceleration(version))


def observe(ctx, version, root_frame):
    row, frame = read(ctx, version, root_frame)
    if ctx.now < row.observed_at:
        raise DomainError('BUILDING_MORALE_CLOCK_BACKWARDS', '服务器时间早于已观察心情，不能重复计算', 409)
    if ctx.now == row.observed_at:
        return False
    after = project(ctx.data, version, frame, ctx.now - row.observed_at, row.production)
    values = adoption_values(version, ctx.session.get(m.NativeBuildingAccount, ctx.account_id),
                             observed_at=ctx.now, frame=morale._pack(after.frame), production=after.production)
    _write(ctx, row, values)
    return True


def preflight(data, path):
    """Run after immutable-morale preflight and before any startup/restore migration."""
    if not path.is_file():
        return
    from terralocal.server.persistence.migrations import (
        BUILDING_MEETING_COLLECTION_REVISION,
        BUILDING_MORALE_CURSOR_REVISION,
        BUILDING_POWER_REVISION,
        BUILDING_PRODUCTION_REVISION,
        BUILDING_SKILL_REVISION,
        BUILDING_TRADING_REVISION,
        revision_at_least,
    )

    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        stamp = db.execute('SELECT version_num FROM alembic_version').fetchone() if 'alembic_version' in tables else None
        declared = stamp is not None and revision_at_least(stamp[0], BUILDING_MORALE_CURSOR_REVISION)
        joint_declared = stamp is not None and revision_at_least(stamp[0], BUILDING_PRODUCTION_REVISION)
        trading_declared = stamp is not None and revision_at_least(stamp[0], BUILDING_TRADING_REVISION)
        skill_declared = stamp is not None and revision_at_least(stamp[0], BUILDING_SKILL_REVISION)
        power_declared = stamp is not None and revision_at_least(stamp[0], BUILDING_POWER_REVISION)
        meeting_declared = stamp is not None and revision_at_least(stamp[0], BUILDING_MEETING_COLLECTION_REVISION)
        entity = m.BuildingMoraleCursor
        present = entity.__tablename__ in tables
        if not present and declared:
            raise ValueError('基建心情观察缺少已声明的状态表')
        if present:
            columns = {row[1] for row in db.execute('PRAGMA table_info(building_morale_cursors)')}
            required = {column.name for column in entity.__table__.columns}
            if not joint_declared:
                required.discard('production')
            if not required <= columns:
                raise ValueError('基建心情观察表缺少声明字段')

        def convert(model, raw):
            if raw is None:
                return None
            values = dict(raw)
            for column in model.__table__.columns:
                if column.type.__class__.__name__ == 'JSON' and values.get(column.name) is not None:
                    values[column.name] = json.loads(values[column.name])
            values.setdefault('production', None)
            return SimpleNamespace(**values)

        try:
            records = [convert(m.BuildingMoraleVersion, row) for row in db.execute(
                'SELECT * FROM building_morale_versions ORDER BY sequence')] if 'building_morale_versions' in tables else []
            latest = {row.account_id: row for row in records}
            if not power_declared and any(row.definition.get('schema') == production_state.POWER_TRAJECTORY_SCHEMA for row in records):
                raise ValueError('充能联合观察来源未由数据库版本声明')
            if not skill_declared and any(row.definition.get('schema') == production_state.SKILL_TRAJECTORY_SCHEMA for row in records):
                raise _bad()
            if not joint_declared and any(production_state.is_joint(row.definition) for row in records):
                raise _bad()
            if not trading_declared and any(row.definition.get('schema') == production_state.TRADING_TRAJECTORY_SCHEMA for row in records):
                raise _bad()
            heads = {row['account_id']: convert(entity, row) for row in db.execute('SELECT * FROM building_morale_cursors')} if present else {}
            if not meeting_declared and any(production_state.is_meeting(row.production) for row in heads.values()):
                raise _bad()
            if (heads and not declared or not set(heads) <= set(latest)
                    or declared and set(heads) != set(latest)):
                raise _bad()
            for account, version in latest.items():
                raw = db.execute('SELECT * FROM native_building_accounts WHERE account_id=?', (account,)).fetchone()
                base = convert(m.NativeBuildingAccount, raw)
                if declared:
                    validate(data, base, version, heads[account])
                else:
                    # Legacy adoption is deterministic. Check its temporal bound read-only first.
                    adoption_values(version, base)
        except (DomainError, ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError, sqlite3.Error) as error:
            raise ValueError('基建心情观察余额、时刻或版本不匹配') from error
