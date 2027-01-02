"""Request-transaction memoization of unchanged, fully validated row graphs.

Every mapped column and tracked lookup (including missing rows) is compared
with its saved copy. This is not a checksum-only or cross-request cache.
"""
import copy
import io
import pickle
import re
from fractions import Fraction

from terralocal.server.domain.validation_lookups import current_rows
from terralocal.server.json_values import same_json_value


def snapshot(value):
    if hasattr(type(value), '__mapper__'):
        return {'entity': type(value).__name__, 'columns': {
            attr.key: snapshot(getattr(value, attr.key)) for attr in type(value).__mapper__.column_attrs}}
    if type(value) is dict:
        return {key: snapshot(item) for key, item in value.items()}
    if type(value) in (tuple, list):
        return [snapshot(item) for item in value]
    return value


class _UnsupportedState(Exception):
    pass


def _model_state(*_args):
    raise TypeError('Validation state is compared as bytes, never loaded')


def _fraction_state(*_args):
    raise TypeError('Validation state is compared as bytes, never loaded')


class _StateWriter(pickle.Pickler):
    def reducer_override(self, value):
        if hasattr(type(value), '__mapper__'):
            return _model_state, (type(value).__name__, {
                attr.key: getattr(value, attr.key) for attr in type(value).__mapper__.column_attrs})
        if type(value) is Fraction:
            return _fraction_state, (value.numerator, value.denominator)
        if value is _model_state or value is _fraction_state:
            return NotImplemented
        # Do not execute arbitrary objects' reducers or collapse their equality
        # contracts into a byte representation. The original comparison remains.
        raise _UnsupportedState()


# Protocol 3 has no frames between BINFLOAT's G opcode and its IEEE payload.
# Every nonfinite float has this exponent prefix. Incidental bytes can also
# match, which only selects the original comparison; never a false cache hit.
_NONFINITE = re.compile(rb'G[\x7f\xff][\xf0-\xff]')


def _state_key(value, *, ignore_aliases=False):
    """Exact typed state bytes, not a digest or a deserialization format.

    Container ordering may cause conservative cache misses; alias topology
    also participates by default. A hit includes every mapped field and
    current mutable JSON value, including when aliases are ignored.
    No pickle loads operation is used anywhere in this path.
    """
    output = io.BytesIO()
    writer = _StateWriter(output, protocol=3)
    if ignore_aliases:
        # Value-only evidence inside one calculation. Cycles and unsupported
        # objects retain the original comparison; no pickle loads is used.
        writer.fast = True
    # A fresh writer reads current objects on every call. The default mode's
    # internal memo only avoids visiting aliases twice within this encoding.
    try:
        writer.dump(value)
    except (_UnsupportedState, pickle.PicklingError, TypeError, ValueError, OverflowError, RecursionError):
        return None
    raw = output.getvalue()
    return None if _NONFINITE.search(raw) else raw


def _cache(ctx):
    scope = (ctx.session.get_transaction(), id(ctx.data), type(ctx.account_id), ctx.account_id)
    if getattr(ctx, '_validation_scope', None) != scope:
        ctx._validation_scope = scope
        ctx._validation_memo = {}
        ctx._validation_serial = 0
    return ctx._validation_memo


def evaluate(ctx, name, inputs, validate):
    cache = _cache(ctx)
    previous = cache.get(name)
    current_key = _state_key(inputs)
    same_inputs = False
    if previous is not None:
        if previous['state_key'] is not None:
            same_inputs = current_key is not None and current_key == previous['state_key']
        else:
            same_inputs = same_json_value(previous['inputs'], snapshot(inputs))
    if same_inputs:
        dependencies = previous['dependencies']
        loaded = current_rows(ctx.session, dependencies)
        def unchanged(dependency, row):
            model, ident, old, key = dependency
            return (_state_key(row) == key if key is not None
                else same_json_value(old, snapshot(row)))
        current = (loaded if loaded is not None else
            (ctx.session.get(model, ident) for model, ident, *_ in dependencies))
        if all(unchanged(dependency, row) for dependency, row in zip(dependencies, current, strict=True)):
            return previous['value']
    cache.pop(name, None)
    frozen_inputs = copy.deepcopy(snapshot(inputs)) if current_key is None else None
    dependencies = {}

    def get(model, ident):
        row = ctx.session.get(model, ident)
        key = model, ident if type(ident) is tuple else (ident,)
        dependencies[key] = (model, ident, row)
        return row

    value = validate(get)
    ctx._validation_serial += 1
    captured = []
    for model, ident, row in dependencies.values():
        key = _state_key(row)
        captured.append((model, ident, copy.deepcopy(snapshot(row)) if key is None else None, key))
    cache[name] = {'inputs': frozen_inputs, 'value': value, 'serial': ctx._validation_serial,
        'state_key': current_key, 'dependencies': captured}
    return value


def witness(ctx, name):
    return _cache(ctx).get(name, {}).get('serial', 0)


def value(ctx, name):
    return _cache(ctx).get(name, {}).get('value')
