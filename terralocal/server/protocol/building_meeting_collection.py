"""Meeting wire fields from one saved clock; presentation policies are explicit.

The index declares int progress and float speed/buff. STOP/RUN 0/1, positive
progress flooring and relative running-only buff are compatibility policies,
not a claim of complete native enum/rounding verification. No grants are made.
"""
from terralocal.server.domain import building_meeting_collection as collection
from terralocal.server.domain import building_meeting_work as work
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain.errors import DomainError

POLICY = {'state': 'shared-public-stop-0-run-1-native-unverified',
    'process_point': 'floor-positive-exact-progress-to-wire-int',
    'buff_speed': 'relative-to-matched-phase-while-running',
    'time': 'shared-unix-seconds-projection', 'grants': 'separate-source-required'}


def snapshot(ctx):
    point = collection.current(ctx)
    if point is None:
        return None
    rules, _ = work.source(ctx.data)
    rooms = work.unpack(ctx.data, point.production['meeting_context'])
    if any(row['pool'] is None for row in rooms.values()):
        raise DomainError('BUILDING_MEETING_NOT_INITIALIZED', '会客室采集来源尚未初始化', 503)
    details = skills.details(ctx.data, point.frame, point.production, 0)
    result = {}
    for slot, row in rooms.items():
        pool = row['pool']
        running = point.frame['rooms'][slot]['status'] == 'WORKING'
        rate = details.meeting_rates[slot]
        base = rules.phase(row['level']).gathering_speed
        if base <= 0:
            raise DomainError('BUILDING_MEETING_WIRE_SOURCE', '采集速度缺少正的匹配阶段基数', 503)
        result[slot] = {'buff': {'speed': float(rate / base - 1) if running else 0.0},
            'state': int(running), 'processPoint': pool.progress.numerator // pool.progress.denominator,
            'speed': float(rate), 'lastUpdateTime': point.at}
    return result
