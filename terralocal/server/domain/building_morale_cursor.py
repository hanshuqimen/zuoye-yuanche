"""Bounded observation state backed by immutable AP input trajectories."""
import copy
import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_math as maths
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

SCHEMA = 'building-morale-observation-v1'
FIELDS = ('account_id', 'uid', 'data_hash', 'catalog_hash', 'version_id', 'observed_at', 'frame')


def _bad():
    return DomainError('BUILDING_MORALE_CURSOR_INVALID', '基建心情观察余额、时刻或版本不匹配', 503)


def _hash(values):
    return fingerprint({'schema': SCHEMA, **{key: values[key] for key in FIELDS}})


def adoption_values(version, base, *, observed_at=None, frame=None):
    """Clone a verified trajectory endpoint; never infer balances from caps or elapsed wall time."""
    if (base is None or version.account_id != base.account_id or version.uid != base.uid
            or version.data_hash != base.data_hash):
        raise _bad()
    at = version.observed_at if observed_at is None else observed_at
    morale._int(at, version.observed_at, base.last_observed_at)
    values = {'account_id': version.account_id, 'uid': version.uid, 'data_hash': version.data_hash,
        'catalog_hash': version.catalog_hash, 'version_id': version.id, 'observed_at': at,
        'frame': copy.deepcopy(version.definition['frame'] if frame is None else frame)}
    return {**values, 'state_hash': _hash(values)}


def validate(data, base, version, row, root_frame=None):
    if version is None or row is None:
        raise _bad()
    rules = morale._source(data)
    if root_frame is None:
        root_frame = morale._unpack(rules, version.definition['frame'])
    morale._int(row.observed_at, version.observed_at, base.last_observed_at if base else -1)
    expected_frame = maths.advance(rules, root_frame, row.observed_at - version.observed_at).frame
    expected = adoption_values(version, base, observed_at=row.observed_at, frame=morale._pack(expected_frame))
    actual = {key: getattr(row, key) for key in (*FIELDS, 'state_hash')}
    if row.catalog_hash != rules.hash or not same_json_value(actual, expected):
        raise _bad()
    # Keep canonical rational encoding even when a corrupt row supplies a recomputed checksum.
    morale._unpack(rules, row.frame)
    return expected_frame


def read(ctx, version, root_frame=None):
    try:
        row = ctx.session.get(m.BuildingMoraleCursor, ctx.account_id)
        frame = validate(ctx.data, ctx.session.get(m.NativeBuildingAccount, ctx.account_id), version, row, root_frame)
        return row, frame
    except (DomainError, ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError) as error:
        raise _bad() from error


def _write(ctx, row, values):
    if row is None:
        row = m.BuildingMoraleCursor(**values)
        ctx.session.add(row)
    else:
        for key, value in values.items():
            setattr(row, key, value)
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
    return _write(ctx, previous, adoption_values(version, base))


def observe(ctx, version, root_frame):
    row, frame = read(ctx, version, root_frame)
    if ctx.now < row.observed_at:
        raise DomainError('BUILDING_MORALE_CLOCK_BACKWARDS', '服务器时间早于已观察心情，不能重复计算', 409)
    if ctx.now == row.observed_at:
        return False
    after = maths.advance(morale._source(ctx.data), frame, ctx.now - row.observed_at).frame
    values = adoption_values(version, ctx.session.get(m.NativeBuildingAccount, ctx.account_id),
                             observed_at=ctx.now, frame=morale._pack(after))
    _write(ctx, row, values)
    return True


def preflight(data, path):
    """Run after immutable-morale preflight and before any startup/restore migration."""
    if not path.is_file():
        return
    from terralocal.server.persistence.migrations import BUILDING_MORALE_CURSOR_REVISION, revision_at_least

    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        stamp = db.execute('SELECT version_num FROM alembic_version').fetchone() if 'alembic_version' in tables else None
        declared = stamp is not None and revision_at_least(stamp[0], BUILDING_MORALE_CURSOR_REVISION)
        entity = m.BuildingMoraleCursor
        present = entity.__tablename__ in tables
        if not present and declared:
            raise ValueError('基建心情观察缺少已声明的状态表')
        if present:
            columns = {row[1] for row in db.execute('PRAGMA table_info(building_morale_cursors)')}
            if not {column.name for column in entity.__table__.columns} <= columns:
                raise ValueError('基建心情观察表缺少声明字段')

        def convert(model, raw):
            if raw is None:
                return None
            values = dict(raw)
            for column in model.__table__.columns:
                if column.type.__class__.__name__ == 'JSON' and values[column.name] is not None:
                    values[column.name] = json.loads(values[column.name])
            return SimpleNamespace(**values)

        try:
            records = [convert(m.BuildingMoraleVersion, row) for row in db.execute(
                'SELECT * FROM building_morale_versions ORDER BY sequence')] if 'building_morale_versions' in tables else []
            latest = {row.account_id: row for row in records}
            heads = {row['account_id']: convert(entity, row) for row in db.execute('SELECT * FROM building_morale_cursors')} if present else {}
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
