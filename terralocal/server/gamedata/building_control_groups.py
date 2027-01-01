"""Independent frozen LGD/Karlan/alter morale rules; older R6 owns its rules."""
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

SCHEMA = 'cn-2.7.71-control-group-recovery-source-v1'
GROUPS = (('LGD','cc.g.lgd','龙门近卫局'),('KARLAN','cc.g.karlan','谢拉格'),('ALTER','cc.g.sp','异格'))
POLICY = {'population':'all-same-control-stationed-group-members-including-fatigued',
    'provider':'working-control-and-strictly-above-matched-fatigue',
    'recipients':'all-workers-in-provider-control-room',
    'multiple_providers':'sum-complete-per-provider-offers-no-highest-clause',
    'group_identity':'explicit-term-enumeration-or-isSpChar-boolean-never-battle-affiliation',
    'R6_and_student':'separate-existing-consumer-not-consumed-here',
    'unknown_effects':'whole-skill-rejection','native_verified':False}


def _shape(raw):
    if raw['roomType']!='CONTROL' or raw['targets']!=[] or Fraction(str(raw['efficiency']))!=0:
        return None
    for group,term,label in GROUPS:
        text='进驻控制中枢时，控制中枢内每个'+label+'干员可使控制中枢内所有干员的心情每小时恢复+#'
        match=re.fullmatch(re.escape(text).replace(r'\#','('+NUMBER+')'),plain(raw['description']) or '')
        if match is None or set(re.findall(r'<\$([^<>]+)>',raw['description']))!={term}:
            continue
        amount=Fraction(match[1])
        if not 0<amount<=1:
            raise ValueError('群体心情恢复需要完整正数来源')
        return group,amount
    return None


def bad():
    return DomainError('BUILDING_CONTROL_GROUP_INPUT','中枢群体恢复需要完整同版房间、角色及资格',409)


@dataclass(frozen=True)
class GroupQuote:
    by_room: object
    by_provider: object
    contributions: tuple


@dataclass(frozen=True,init=False)
class ControlGroupCatalog:
    data_hash: str
    staff_hash: str
    morale_hash: str
    hash: str
    rules: object
    members: object
    _definition: str
    _assignments: object
    _limits: object
    _morale: object

    def __init__(self,staff,morale,terms,characters):
        if staff.data_hash!=morale.data_hash:
            raise ValueError('群体恢复需要同版心情及资格来源')
        rules={ident:rule for ident,raw in staff.buffs.items() if (rule:=_shape(raw)) is not None}
        if not rules:
            raise ValueError('没有完整中枢群体恢复来源')
        resolved,term_sources,flags={},{},{}
        for group,term,label in GROUPS:
            if not any(rule[0]==group for rule in rules.values()):
                continue
            value=terms.get(term)
            if (type(value) is not dict or value.get('termId')!=term or value.get('termName')!=label
                    or type(value.get('description')) is not str):
                raise ValueError('中枢群体缺少完整身份术语')
            term_sources[term]=copy.deepcopy(value)
            text=plain(value['description']) or ''
            if group=='ALTER':
                if text!='包含所有异格干员':
                    raise ValueError('异格术语不是明确的角色标记语义')
                for char in staff.characters:
                    flag=characters[char].get('isSpChar')
                    if type(flag) is not bool:
                        raise ValueError('所有可进驻角色需要明确isSpChar布尔标记')
                    flags[char]=flag
                resolved[group]={char for char,flag in flags.items() if flag}
            else:
                if not text.startswith('包含以下干员\n'):
                    raise ValueError('中枢群体需要明确角色枚举')
                selected={}
                for name in text.removeprefix('包含以下干员\n').split('、'):
                    matches=[char for char in staff.characters if characters[char].get('name')==name]
                    if not name or name!=name.strip() or name in selected or len(matches)!=1:
                        raise ValueError('群体成员缺失、重名或不能进驻')
                    selected[name]=matches[0]
                resolved[group]=set(selected.values())
            if not resolved[group]:
                raise ValueError('中枢群体成员集合为空')
        assignments={char:tuple(tuple((row['phase'],row['level'],row['buff_id'],staff.buffs[row['buff_id']]['roomType'])
            for row in group) for group in source['groups']) for char,source in staff.characters.items()}
        definition={'schema':SCHEMA,'data_hash':staff.data_hash,'staff_hash':staff.hash,'morale_hash':morale.hash,
            'policy':POLICY,'terms':term_sources,'isSpChar':flags,'members':{key:sorted(value) for key,value in resolved.items()},
            'sources':{ident:staff.buffs[ident] for ident in rules},
            'rules':{ident:{'group':group,'hourly_per_member':ratio(amount)} for ident,(group,amount) in rules.items()},
            'assignments':assignments,'limits':staff.level_limits}
        raw=json.dumps(definition,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':'))
        for key,value in {'data_hash':staff.data_hash,'staff_hash':staff.hash,'morale_hash':morale.hash,
            'hash':fingerprint(json.loads(raw)),'rules':MappingProxyType(rules),
            'members':MappingProxyType({key:frozenset(value) for key,value in resolved.items()}),
            '_definition':raw,'_assignments':MappingProxyType(assignments),
            '_limits':MappingProxyType({key:tuple(value) for key,value in staff.level_limits.items()}),
            '_morale':copy.deepcopy(morale)}.items():
            object.__setattr__(self,key,value)

    def definition(self):
        return json.loads(self._definition)

    def active(self,char_id,*,phase,level,room='CONTROL'):
        limits=self._limits.get(char_id) if type(char_id) is str else None
        if (limits is None or type(phase) is not int or not 0<=phase<len(limits)
                or type(level) is not int or not 1<=level<=limits[phase]):
            raise bad()
        result=[]
        for group in self._assignments[char_id]:
            eligible=[row for row in group if row[:2]<=(phase,level)]
            if eligible and eligible[-1][3]==room:
                result.append(eligible[-1][2])
        return tuple(result)

    def quote(self,frame,qualifications):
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
        counts={(slot,group):sum(worker['slot_id']==slot and worker['char_id'] in members for worker in frame['workers'].values())
            for slot,room in frame['rooms'].items() if room['kind']=='CONTROL' for group,members in self.members.items()}
        by_room,by_provider,contributions={},{},[]
        for ident,worker in frame['workers'].items():
            slot=worker['slot_id']
            room=frame['rooms'].get(slot)
            if room is None or room['kind']!='CONTROL' or room['status']!='WORKING' or worker['ap']<=self._morale.tired_threshold:
                continue
            for buff in selected[ident]:
                rule=self.rules.get(buff)
                if rule is None:
                    continue
                group,per_member=rule
                count=counts[slot,group]
                amount=per_member*count
                by_room[slot]=by_room.get(slot,Fraction(0))+amount
                by_provider[ident]=by_provider.get(ident,Fraction(0))+amount
                contributions.append((ident,buff,slot,amount,count))
        return GroupQuote(MappingProxyType(by_room),MappingProxyType(by_provider),tuple(sorted(contributions)))


def catalog(data):
    staff=getattr(data,'building_staff_catalog',None) if data is not None else None
    if staff is None or not any(_shape(raw) is not None for raw in staff.buffs.values()):
        return None
    return ControlGroupCatalog(staff,data.building_morale_rules,data.constants['termDescriptionDict'],data.characters)
