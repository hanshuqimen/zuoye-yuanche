"""Avoid re-decoding unchanged morale JSON within one request transaction.

Every read still selects every stored column and current row membership. The
raw JSON text is compared in full, never by a digest, version or dirty flag.
Domain validators still inspect the original live ORM values and references.
"""
from sqlalchemy import JSON, Text, cast, inspect, select
from sqlalchemy.orm import Session

from terralocal.server.persistence import models as m

_MODEL = m.BuildingMoraleVersion
_ATTRS = tuple(_MODEL.__mapper__.column_attrs)
_RAW = select(*(cast(getattr(_MODEL, attr.key), Text)
    if isinstance(attr.columns[0].type, JSON) else getattr(_MODEL, attr.key) for attr in _ATTRS))
_ID = next(index for index, attr in enumerate(_ATTRS) if attr.key == 'id')
_SCALARS, _EXECUTE, _GET_BIND = Session.scalars, Session.execute, Session.get_bind


def _same(left, right):
    return len(left) == len(right) and all(
        len(a) == len(b) and all(type(x) is type(y) and x == y for x, y in zip(a, b, strict=True))
        for a, b in zip(left, right, strict=True))


def _loaded(session, rows):
    return all((state := inspect(row)).session is session and state.persistent
        and not state.unloaded and not state.expired_attributes for row in rows)


def read(ctx):
    """Preserve ordinary Session.scalars semantics for the one heavy history."""
    session = ctx.session
    query = select(_MODEL).where(_MODEL.account_id == ctx.account_id)
    if (not isinstance(session, Session)
            or getattr(session.scalars, '__func__', None) is not _SCALARS
            or getattr(session.execute, '__func__', None) is not _EXECUTE
            or getattr(session.get_bind, '__func__', None) is not _GET_BIND
            or session.dispatch.do_orm_execute):
        return session.scalars(query).all()
    dialect = session.get_bind().dialect
    if dialect.name != 'sqlite' or dialect._json_deserializer is not None:
        return session.scalars(query).all()
    scope = (session, session.get_transaction(), type(ctx.account_id), ctx.account_id)
    previous = getattr(ctx, '_morale_read', None)
    probe = _RAW.where(_MODEL.account_id == ctx.account_id)
    if previous is not None and previous[0] == scope and _loaded(session, previous[2]):
        # ORM column selects keep ordinary autoflush, including no_autoflush.
        raw = tuple(tuple(row) for row in session.execute(probe))
        if _same(previous[1], raw) and _loaded(session, previous[2]):
            # A fresh list preserves the query API; the live entities are the
            # same ones an ordinary identity-map read would return.
            return list(previous[2])
    rows = session.scalars(query).all()
    # A second probe must not flush objects added by ORM load listeners. Its
    # only role is to establish a full stored-column witness for a later read.
    raw = tuple(tuple(row) for row in session.execute(probe.execution_options(autoflush=False)))
    if (_loaded(session, rows) and len(rows) == len(raw)
            and all(type(row.id) is type(value[_ID]) and row.id == value[_ID]
                for row, value in zip(rows, raw, strict=True))):
        ctx._morale_read = (scope, raw, tuple(rows))
    else:
        ctx._morale_read = None
    return rows
