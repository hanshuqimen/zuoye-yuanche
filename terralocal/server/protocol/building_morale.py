"""Project explicitly prepared base AP into the frozen character wire shape.

No initial AP, favor collections or visit-only costume preferences are invented.
The private bubble key follows the public wire reference; visit appearance follows
the owned operator's equipped costume as an explicit local compatibility policy.
"""
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_morale_math as maths
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m

WIRE_POLICY = {'scope': 'explicit-base-only', 'visit_skin': 'equipped-operator-skin',
    'no_pending_favor_add': -1, 'private_bubble_key': 'private',
    'ap_integer': 'floor', 'change_scale': 'nearest-ties-towards-positive-infinity',
    'native_consumption_verified': False}


def snapshot(ctx, *, with_projection=False):
    last, root = morale.history(ctx)
    if last is None:
        return (None, None) if with_projection else None
    point, frame = cursor.read(ctx, last, root)
    at = max(ctx.now, point.observed_at)
    forecast = cursor.project(ctx.data, last, frame, at - point.observed_at, point.production)
    owned = {str(row.id): row for row in ctx.read_rows(m.Operator)}
    if set(owned) != set(forecast.frame['workers']):
        raise DomainError('BUILDING_CHARACTER_SOURCE_INVALID', '基建心情干员与持有名单不匹配', 503)
    result = {}
    for ident, worker in forecast.frame['workers'].items():
        skin = owned[ident].skin
        if type(skin) is not str or not skin:
            raise DomainError('BUILDING_CHARACTER_APPEARANCE_INVALID', '基建干员缺少明确的已装备外观', 503)
        result[ident] = {'charId': worker['char_id'], 'lastApAddTime': at,
            'ap': worker['ap'].numerator // worker['ap'].denominator,
            'roomSlotId': worker['slot_id'], 'index': worker['index'],
            'changeScale': maths.wire_rate_compat(forecast.rates[ident]),
            'bubble': {kind: {'add': -1} for kind in ('normal', 'assist', 'private')},
            'skinIdInVisit': skin}
    return (result, forecast) if with_projection else result
