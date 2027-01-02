"""Ephemeral bulk loading for fully compared validation dependencies.

No row or absence survives this call. Loaded ORM fields still undergo the
original typed comparison; unresolved keys use the original get operation.
"""
from sqlalchemy import and_, inspect, or_, select
from sqlalchemy.orm import Mapper, Session

_GET = Session.get
_MAX_PARAMETERS = 500


def current_rows(session, dependencies):
    if (len(dependencies) < 4 or not isinstance(session, Session)
            or getattr(session.get, '__func__', None) is not _GET
            or session.new or session.dirty or session.deleted):
        # Pending writes and custom getters keep their original timing and
        # semantics. This gate never substitutes for checking field values.
        return None
    configurations = {}
    for model, ident, *_ in dependencies:
        if model not in configurations:
            mapper = inspect(model, raiseerr=False)
            if not isinstance(mapper, Mapper) or mapper.inherits is not None:
                return None
            columns = tuple(mapper.primary_key)
            if not columns:
                return None
            try:
                types = tuple(column.type.python_type for column in columns)
            except (AttributeError, NotImplementedError):
                return None
            names = tuple(mapper.get_property_by_column(column).key for column in columns)
            mapped = frozenset(attr.key for attr in mapper.column_attrs)
            configurations[model] = columns, types, names, mapped
        columns, types, _, _ = configurations[model]
        identity = ident if type(ident) is tuple else (ident,)
        if len(identity) != len(columns) or any(type(value) is not kind for value, kind in zip(identity, types, strict=True)):
            return None  # Preserve get() coercion/partial-key behavior.
    resolved, pending = {}, {}
    for model, ident, *_ in dependencies:
        identity = ident if type(ident) is tuple else (ident,)
        row = session.identity_map.get(session.identity_key(class_=model, ident=identity))
        mapped = configurations[model][3]
        state = inspect(row) if row is not None else None
        if state is not None and not state.expired_attributes and not mapped.intersection(state.unloaded):
            resolved[model, identity] = session.get(model, ident)
        else:
            pending.setdefault(model, []).append(identity)
    for model, identities in pending.items():
        columns, _, names, _ = configurations[model]
        width = max(1, _MAX_PARAMETERS // len(columns))
        for offset in range(0, len(identities), width):
            chunk = identities[offset:offset + width]
            condition = (columns[0].in_([identity[0] for identity in chunk]) if len(columns) == 1 else
                or_(*(and_(*(column == value for column, value in zip(columns, identity, strict=True)))
                    for identity in chunk)))
            for row in session.scalars(select(model).where(condition)):
                identity = tuple(getattr(row, name) for name in names)
                resolved[model, identity] = row
    result = []
    for model, ident, *_ in dependencies:
        identity = ident if type(ident) is tuple else (ident,)
        # A bulk miss is not proof of absence: database collations or key
        # coercions can differ from Python equality. Recheck it with get().
        result.append(resolved[model, identity] if (model, identity) in resolved else session.get(model, ident))
    return result
