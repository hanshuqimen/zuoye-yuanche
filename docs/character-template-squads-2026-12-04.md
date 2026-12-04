# 角色形态的编队协议与保存依据（2026-12-04）

当前角色页切换/0041源码4729c7f已公开并在新项目目录完整恢复。下一依赖是独立编队与战斗；本阶段仅查证被冻结客户端的编队声明和消费者，没有新增成功编队接口、DDL、原版输入、战斗或发行物。原版/Android仍按此前Esc停止保持，不能把目标active当成恢复操作。

## 冻结依据与实际会话

新REA stdio会话40436实际退出0，终态78e6dc；其wrapper35536持有child29724并实际wait为0，公有status/close成功，局部artifact保持。13段所选方法共2636字节完整线性解码并取得对应伪代码；不是整个客户端解码、官方服务端逻辑或Hotfix还原。分析种子是调用方断言，未知下游只保留上下文，没有成功返回stub，不执行原生ELF，也不读玩家或Hotfix对象。

artifact SHA-256为`6d1ac127a3c309497ead1aa4212f4499d21cb80bade2188896b4b803f07e0851`。冻结ELF、metadata、保护库三SHA后核保持（24e24c实际0），版本仍为当前冻结2.7.71来源；原表、客户端、保存与发行目录不改。初始化56.937秒、首反编译59.844秒为实际耗时，观察等待没有重启会话。

局部方法为28532/33/34/35四个ShouldSerialize、28536/37/38/39的读取、28540/Create、28626/28628/28629的PlayerSquad读取与111674/_CreateFromSquadProto。原始代码页、伪代码、属性及metadata仅本地保存，不收入公开源码。

## 请求与同步是独立结构

RequestSquadSlot含实例ID、主技能/主装备及currentTmpl/tmpl。其Patch只有skillIndex和currentEquip。PlayerSquadMemberProto也有主技能/主装备及currentTmpl/tmpl，PlayerSquadTmpl同样只有这两个字段。它们属于编队，不能用永久干员的current_template覆盖所有编队。

六个字段的JsonProperty别名已从本版属性记录核对：请求S_skillIndex、S_currentTmpl、S_tmpl、S_currentEquip分别为skillIndex、currentTmpl、tmpl、currentEquip；同步m_skillIndex/m_currentEquip分别为skillIndex/currentEquip。先核275697构造函数只收一个string propertyName，再核六个精确单字符串payload的参数数量、类型、长度和完整消费（0f351f实际0）；这不是通用属性解码器。SquadFormationRequest.changeSkill另有明确BoolToInt转换器。

四个ShouldSerialize直接检查请求对象currentTmpl字段的指针是否为null：

| 字段 | currentTmpl为null | currentTmpl非null |
| --- | --- | --- |
| currentTmpl | 不序列化 | 序列化 |
| tmpl | 不序列化 | 序列化 |
| skillIndex | 序列化 | 不序列化 |
| currentEquip | 序列化 | 不序列化 |

该条件不是字典条数，也不是字符串IsNullOrEmpty。Create另行调用已由原版方法地址核实的System.String.IsNullOrEmpty，因此不能把两个条件合并为Python真值判断；尤其不能据此宣称空字符串和null始终等价或自动转成主形态。

Create在形态分支复制ISquadMemberCompInfo中的额外形态技能/装备，然后确保当前query形态有记录，再写入这次所选技能/装备。普通分支写主技能/装备、清tmpl，并在适用时参考额外对象的默认装备。声明和代码只证明客户端构造行为，尚不能据此决定官方服务端如何合并缺少的非当前形态键、如何发放形态或如何校验账号资格。

请求GetSkillIndex/GetEquipId先从当前形态取Patch；PlayerSquad的相应读取在存在非空currentTmpl及tmpl时读取该条目，否则读主字段，未启用Hotfix分支时适用。111674从保存的编队读取技能/装备，负技能索引时另读永久角色默认技能；这不能直接推广为任何服务端请求都允许负值。

泛型槽0xc016798与0xc0eab48实读为ListDict.get_Item，分别绑定string→RequestSquadSlot.Patch及string→PlayerSquadTmpl；0xc0cc300/0xc16bf58是同请求字典的Add/set_Item。用既有0xc0d3218→methodSpec254192/218222作独立校准，并核三组具体泛型实参（44d2df、24e24c实际0）。不能把get_Item猜成Python dict.get，也不能从反编译尾调用被推成void得出它没有返回值。

## 当前缺口与可重复下一步

现有通用SquadSlot只接受charInstId/skillIndex/currentEquip，普通formation仍按主角色技能与装备保存，尚无每个编队槽位的独立形态记录；member_snapshot临时501保护仍在。Crisis共享快照的currentTmpl/tmpl也仍只允许None；肉鸽独立虚拟角色使用显式player_templates=False，不能因本编队协议而继承永久角色状态。

接线顺序为：单独的原版槽位适配和严格分支校验；按账号/编队/槽位保存形态及各形态技能/装备并做只读启动/恢复校验；effective角色定义及技能/皮肤/模组解析；带版本的不可变战斗、回放与Crisis共享快照。保持旧槽位/旧历史含义，不让通用schema的放宽泄漏到肉鸽或其他模式。收到的字典键必须核父角色、已拥有形态、实际导入版本及匹配技能/装备，不能从客户端提交的tmpl视为所有权；未知官方合并语义要作为明确本地政策记录。

目前没有完成这些写入和玩法；不增加HTTP200空成功，不取消501保护来假装可玩。已通过且未受影响的300分阶段用例本阶段不重跑，旧Windows b836也未更新。main_14-20的ALL分组准入差异仍是独立未完成项，不强改数据；本阶段没有判定任何账号或活动当前开放。

本地入口为`.cache/crisis-20261204/template-squad-contract-v1/`及`rea-template-squad-20261204-v1/`、`mcp-template-squad-20261204-v1/`。关键文件：raw-attributes、field-alias-payloads、verified-field-aliases、consumer-methods、generic-slots-and-string-guard、verified-generic-arguments-and-inputs、static-methods、analysis-summary、completion、各RPC/ack和方法C文件。新脚本均在本项目.cache内；通过tools/env.ps1运行，保留原始失败和所有旧会话。

一次对尚未生成的rpc-0005.json的读取失败393aaa只是异步时序观察，不是反编译失败；等待原会话后收到全部13结果及正常终态。当前索引中的UISquadEditCharModel部分字段offset仍是受保护的异常大数，本阶段不将这些数当布局依据、不改旧索引；只用经方法读取支持的布局。完整后台、全部列举模式与成熟发行目标仍ACTIVE，未交付。

## 后续实现入口

独立槽位保存、严格请求和旧收据兼容已在后续源码接线；实际范围、所有失败、141分阶段检查与两真实数据14 ASGI/cold见[0042阶段](character-template-formations-2026-12-04.md)。本页较早的“尚无保存”是研究完成时状态，不能覆盖后续实物；形态战斗/回放仍待。
