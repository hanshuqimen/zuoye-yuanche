"""Full frozen control-to-Karlan-trade penalty and capacity, never partial."""
import copy
import json
import re
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType

from terralocal.server.domain.building_morale_math import normalise
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.building_training_skills import NUMBER, ratio
from terralocal.server.gamedata.repository import fingerprint

SCHEMA='cn-2.7.71-control-trade-team-source-v1'
POLICY={'provider':'working-control-and-above-matched-fatigue',
    'targets':'same-frozen-Karlan-members-stationed-per-trading-room-even-if-fatigued',
    'effects':'full-negative-speed-and-positive-capacity-together',
    'identity':'explicit-term-membership-shared-with-control-group-source',
    'capacity_bound':'all-qualified-working-control-providers-including-currently-fatigued',
    'unimplemented_clauses':'whole-skill-rejection','native_verified':False}


def _shape(raw):
    text='进驻控制中枢时，每个进驻在贸易站的谢拉格干员，订单获取效率-#%，订单上限+#'
    match=re.fullmatch(re.escape(text).replace(r'\#','('+NUMBER+')'),plain(raw['description']) or '')
    if (match is None or raw['roomType']!='CONTROL' or raw['targets']!=[] or Fraction(str(raw['efficiency']))!=0
            or set(re.findall(r'<\$([^<>]+)>',raw['description']))!={'cc.g.karlan'}):
        return None
    penalty,capacity=map(Fraction,match.groups())
    if not 0<penalty<=100 or capacity.denominator!=1 or not 0<capacity<=1000:
        raise ValueError('完整谢拉格贸易规则需要正百分比及正整数容量')
    return -penalty/100,int(capacity)


def bad():
    return DomainError('BUILDING_CONTROL_TRADE_INPUT','中枢贸易联动需要完整同版设施、位置及资格',409)


@dataclass(frozen=True)
class TradeQuote:
    speed: object
    capacity: object
    target_counts: object
    providers: tuple


@dataclass(frozen=True,init=False)
class ControlTradeCatalog:
    data_hash: str
    staff_hash: str
    morale_hash: str
    hash: str
    grouping: object
    rules: object
    members: frozenset
    _definition: str
    _morale: object

    def __init__(self,staff,morale,grouping):
        if (grouping is None or grouping.data_hash!=staff.data_hash or grouping.staff_hash!=staff.hash
                or grouping.morale_hash!=morale.hash or 'KARLAN' not in grouping.members):
            raise ValueError('贸易联动与群体身份、资格及心情来源不一致')
        rules={ident:rule for ident,raw in staff.buffs.items() if (rule:=_shape(raw)) is not None}
        if not rules:
            raise ValueError('没有完整中枢谢拉格贸易来源')
        definition={'schema':SCHEMA,'data_hash':staff.data_hash,'staff_hash':staff.hash,'morale_hash':morale.hash,
            'group_catalog_hash':grouping.hash,'policy':POLICY,'Karlan_members':sorted(grouping.members['KARLAN']),
            'sources':{ident:staff.buffs[ident] for ident in rules},
            'rules':{ident:{'trading_speed_per_member':ratio(speed),'capacity_per_member':capacity}
                for ident,(speed,capacity) in rules.items()}}
        raw=json.dumps(definition,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':'))
        for key,value in {'data_hash':staff.data_hash,'staff_hash':staff.hash,'morale_hash':morale.hash,
            'hash':fingerprint(json.loads(raw)),'grouping':grouping,'rules':MappingProxyType(rules),
            'members':grouping.members['KARLAN'],'_definition':raw,'_morale':copy.deepcopy(morale)}.items():
            object.__setattr__(self,key,value)

    def definition(self):
        return json.loads(self._definition)

    def active(self,char_id,*,phase,level,room='CONTROL'):
        return self.grouping.active(char_id,phase=phase,level=level,room=room)

    def quote(self,frame,qualifications,*,potential=False):
        if type(potential) is not bool:
            raise bad()
        frame=normalise(self._morale,frame)
        if type(qualifications) is not dict or set(qualifications)!=set(frame['workers']):
            raise bad()
        selected,seen={},set()
        for ident,worker in frame['workers'].items():
            qualified=qualifications[ident]
            if type(qualified) is not dict or set(qualified)!={'phase','level'}:
                raise bad()
            selected[ident]=self.active(worker['char_id'],**qualified)
            if worker['slot_id']:
                if worker['char_id'] in seen:
                    raise bad()
                seen.add(worker['char_id'])
        counts={slot:sum(worker['slot_id']==slot and worker['char_id'] in self.members for worker in frame['workers'].values())
            for slot,room in frame['rooms'].items() if room['kind']=='TRADING'}
        providers=[]
        for ident,worker in frame['workers'].items():
            room=frame['rooms'].get(worker['slot_id'])
            if (room is None or room['kind']!='CONTROL' or room['status']!='WORKING'
                    or not potential and worker['ap']<=self._morale.tired_threshold):
                continue
            providers.extend((ident,buff) for buff in selected[ident] if buff in self.rules)
        speed={slot:sum((self.rules[buff][0]*count for _,buff in providers),Fraction(0)) for slot,count in counts.items()}
        capacity={slot:sum(self.rules[buff][1]*count for _,buff in providers) for slot,count in counts.items()}
        return TradeQuote(MappingProxyType(speed),MappingProxyType(capacity),MappingProxyType(counts),tuple(sorted(providers)))

    def capacity_bounds(self,frame,qualifications):
        return self.quote(frame,qualifications,potential=True).capacity


def catalog(data):
    staff=getattr(data,'building_staff_catalog',None) if data is not None else None
    if staff is None or not any(_shape(raw) is not None for raw in staff.buffs.values()):
        return None
    return ControlTradeCatalog(staff,data.building_morale_rules,data.building_control_group_catalog)
