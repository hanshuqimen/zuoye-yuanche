"""Request-transaction memoization of unchanged, fully validated row graphs.

Every mapped column and tracked lookup (including missing rows) is compared
with its saved copy. This is not a checksum-only or cross-request cache.
"""
import copy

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


def _cache(ctx):
    scope = (ctx.session.get_transaction(), id(ctx.data), type(ctx.account_id), ctx.account_id)
    if getattr(ctx, '_validation_scope', None) != scope:
        ctx._validation_scope = scope
        ctx._validation_memo = {}
        ctx._validation_serial = 0
    return ctx._validation_memo


def evaluate(ctx, name, inputs, validate):
    cache = _cache(ctx)
    current = snapshot(inputs)
    previous = cache.get(name)
    if previous is not None and same_json_value(previous['inputs'], current):
        if all(same_json_value(old, snapshot(ctx.session.get(model, ident)))
               for model, ident, old in previous['dependencies']):
            return previous['value']
    cache.pop(name, None)
    frozen_inputs = copy.deepcopy(current)
    dependencies = {}

    def get(model, ident):
        row = ctx.session.get(model, ident)
        key = model, ident if type(ident) is tuple else (ident,)
        dependencies[key] = (model, ident, row)
        return row

    value = validate(get)
    ctx._validation_serial += 1
    cache[name] = {'inputs': frozen_inputs, 'value': value, 'serial': ctx._validation_serial,
        'dependencies': [(model, ident, copy.deepcopy(snapshot(row)))
                         for model, ident, row in dependencies.values()]}
    return value


def witness(ctx, name):
    return _cache(ctx).get(name, {}).get('serial', 0)


def value(ctx, name):
    return _cache(ctx).get(name, {}).get('value')
