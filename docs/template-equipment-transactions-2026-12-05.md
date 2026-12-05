# 形态模组选择与材料事务（2026-12-05）

## 当前实现与界限

从已公开并实际匿名恢复的形态战斗source661d119及回执6defadd继续；上一阶段是实际进度。当前接通显式已拥有形态的默认模组选择、ADVANCED材料解锁与逐级/跨级升级，复用0042既有状态，无DDL。完整后台、全部玩法和成熟发行目标保持ACTIVE，尚未交付。

本阶段119个当前不同用例具通过证据（27新/92关联，8阶段127执行，8次历史失败保持），不是单批119全绿。两套实际导入数据12次ASGI中8次成功、4次正确拒绝未完成任务，精确delta/资源及cold核对通过。原版按用户Esc停止保持，本批0Android/原版/管理输入、0新网络/TLS、0新EXE，未打开官方/现用存档或认证。本报告首次登记时源码尚未提交/公开，后续以Git、CHECKPOINTS及实际恢复为准。

## 冻结客户端与实际数据

冻结2.7.71 ELF/metadata/保护库SHA分别仍为`3ece1e7b34165233fe8c3c919cf55dfcb4406b6bbc2725def2b1242b4c0a6259`、`bf14421bbafe9c71d944ba4f97b31ecd666232640eac0829db3d84ac716ac8b8`、`29e7f0ffc2544370e1160bacfdfe33c5d942607c30c39a6edda299c9e1d11f8a`。本轮再次逐文件核对相同；只读索引和静态文件，不运行ELF、不读玩家/Hotfix内存，不控制模拟器。

复用已核M117489/117522/117474的选择、解锁和升级请求，三字段charInstId/templateId/equipId与升级targetLevel不变。M117489发送形态ID来自CharQuery；M28661/28662对非空形态使用独立装备字典/当前ID。它们的缺参null会读取玩家当前指针，显式空字符串则走根字段，这只是客户端getter行为，不能推广成所有服务器请求的隐式改写。服务端保留原null请求根分支，显式基础形态别名只在匹配形态目录下接受，不让角色页切换偷换请求目标。

新增REA静态9方法5156字节：117728/117729/117731/117732/117733的解锁数据/任务/条件，117659/117660的升级数据/要求，以及170739/170741的角色页重置/发送。所持会话95259实际退出0/终态1aa880，wrapper30172/child28476 wait0，公开status/close成功，所有九个查询及规范化伪代码已核；artifact `47d4c91c7f885b4267f1b7001ab5d893a5c83323f7ef035c0777ce4a9be4deb4`保持。仍是派生候选局部/冻结非Hotfix分支，不是完整镜像或官方后端逆向。

117731按指定query和equipId取得该模组定义及其missionList，117732从装备任务进度字典检查已存在记录的value/target；记录缺失的客户端提示分支没有把它标为失败，服务端仍要求每个声明任务具备已验证的达标来源，不把缺失进度当达标，这是明确本地完整性政策。117733逐项检查阶段、信赖、材料要求；117659/660沿用所选query、模组与当前成长刷新要求。170739只恢复本地展示的默认装备；170741另构造三字段setEquipment请求。未据重置方法新增空equipId的后台清除操作。

CultivateViewModel的按offset字段索引查询本轮未命中，保留空结果；不据受保护字段offset猜名称。请求三个字段已直接核声明，选择scope依据沿用已证实的117489。原始代码、页、RPC、元数据和GameData全部仅本地。

实际19表`a90541b4310f3578e370526865ad2a56eef4a579c11fc42000f8233092249d2a`/21表`acbfb7ad1496613c75df7f89b0ba5cb3f526e8ca9ad49d7ef7ea4397661f2ed5`中，两种替换形态各有一INITIAL和一ADVANCED。剑形态高级任务是EquipmentSkillCastBattle及main_02-10的EquipmentEventStageMore；医师形态是EquipmentSkillCast及main_03-08的EquipmentSquadProEx。不能把普通基础形态任务准入推广到这四项；自然任务链尚未全部接通。

## 事务、存档与玩家体验

`module_equipment.selection_owner`验证显式形态的归属、已拥有记录和数据绑定，将基础别名投影到原Operator，替换形态投影到OperatorTemplate.current_module。装备所有权仍是原OperatorModule行，按模组目录的template_id严格分域；没有因主形态拥有而赋予子形态拥有。默认选择不改变角色页指针、其他形态、已保存编队或旧战斗/回放快照。

unlock按相同scope核对目录，仍检查发布时刻、show/unlock阶段等级、精确信赖曲线、每项任务、明确一级费用；先验证全部余额，再一次扣费/写拥有/发事件/收据与delta。upgrade要求真正已拥有的对应形态ADVANCED，累计每个跨越等级的明确费用，并使用目标信赖；重复/延迟的较低目标不降级、不重复扣款。任务、费用、信赖映射缺失不会变成免费成功。

角色页选择、解锁和升级均沿用同一Runtime事务，事件在显式形态请求中记录template_id；旧null请求事件与收据形状保持。缺形态目录返回503、形态/模组错域返回409、未拥有拒绝；特殊/初始解锁及初始升级仍未被推断支持。以前以一律501代表形态未实现的旧负向断言已更新为实际缺数据或错域拒绝，保留原失败。

实际解锁费用/跨级费用在明确自有无任务夹具上通过；实际导入的阿米娅高级任务未完整实现时正确返回MODULE_MISSIONS_PENDING。真实数据升级以手动构造已拥有一级为QA前置，不能声称自然获得高级模组。先前形态战斗v1、装备v3及Crisis共享v3不重写，无本批DDL或旧保存迁移。

## 验证与失败保留

| 阶段 | 结果及必要说明 |
| --- | --- |
| equipment-before-v1 | 1失败，真实原501尚不接受形态选择 |
| equipment-after-v1 | 4通过/1失败；断言把内部null选择与wire基础形态ID混同，改为核请求前后指针不变 |
| equipment-boundaries-v1 | 11通过；冷启、错域/未拥有/账号、并发、后置异常全表回滚 |
| equipment-rules-v1 | 8通过/1失败；名为无信赖曲线的QA仍继承miniature.favor_table，实际允许升级正确，修夹具显式删除该表 |
| equipment-related-v1 | 87通过/5失败；旧普通选择/解锁/升级/初始用例仍断言形态一律501 |
| equipment-fixes-v1 | 仅1通过、28未选；全局-k同时过滤了五个显式旧节点，不能写成六项复验 |
| equipment-regression-fixes-v1 | 仅补五个受影响旧节点，5通过，不重复87个既过例 |
| equipment-preflight-v1 | 3通过；已选择后篡改为跨域/无拥有/锁定默认，在可写初始化前拒绝且原DB字节保持 |

当前27新/92关联共119不同用例。旧初始选择参数从501改503使历史ID变化，汇总显式映射`changes0-501-equipment`到`changes0-503-equipment`，不把历史失败多算一项成功功能。8次失败及全部原JUnit、失败目录保留；所有pytest使用新独立basetemp。Ruff两次导入顺序问题已修，最终受影响七份Python及空白检查819088实际0。

另保留一次实际数据定位helper误用GameData的两个位置参数，退出1、未写结果，修为实际关键字expected_hash后只读核对成功。没有把失败或空索引当协议证据。未为更新记录重跑既过检查。

本地入口：`.cache/crisis-20261205/template-equipment-check-summary-v1.json`、八份`template-equipment-*.xml`、`template-equipment-contract-v1/`、`mcp-template-equipment-20261205-v1/analysis-summary.json`以及`rea-template-equipment-20261205-v1/`。可重复测试文件为`tests/test_template_equipment.py`及四个关联文件；每次新设项目内basetemp，Python前加载tools/env.ps1。

## 两套实际数据的独立QA

两套输入各复制到新的项目内目录，未激活现用配置。每套选择两个形态各自INITIAL、拒绝各自未完成任务的高级解锁、在显式已拥有高级一级前置上升级到3，共6请求/套；合计8个200及4个预期409。所有成功delta和完整sync一致；拒绝不改变资源/拥有；跨级每个材料的消耗与实际cost_for(2/3)总和相等，升级不改变已选INITIAL和其他形态默认。角色页与主形态默认保持，cold完整sync、SQLite完整/FK及20/22个源/副本文件SHA均一致。

helper51596实际0/终态d6ed42，`.cache/crisis-20261205/template-equipment-real-api-v1/verification.json`。精英2/80级/满信赖、PASS形态前置、材料补足、INITIAL已拥有一级及ADVANCED已拥有一级全部为明确自有QA。发布时刻按具体模组与固定QA时刻核对；不据此证明真实账号当前开放或自然完成。没有真实网络、TLS、原版画面、当前存档或官方认证结论。

## 下一步与完整目标

先保存本批公开回读及新项目目录完整恢复点，然后继续替换形态任务准入：技能次数/逐战次数需绑定有效形态和实际统计键；EquipmentEventStageMore与EquipmentSquadProEx还需核指定关卡/模式/当前数据/开放、击杀归因和编队职业条件，不能拿空计数、主形态或QA解锁代替。main_14-20的ALL准入仍独立未完。

全主题集成战略、卫戍协议、完整剿灭/危机合约、生息/保全、成熟Windows、离线Golden、连续两小时、性能及HarmonyOS继续保留完整范围；本批不等于它们完成，不宣称零bug。旧发行目录、保存、失败副本、Git历史和旧公开检查点均保持。


## 源码公开与匿名完整恢复

sourcea6477f61497be080c6b8bf680ba02e7e9e7b74a4→公开MIT main5d4918abe0a280603b83677801ddd4c28f3494f8/tree492c1598332a7631ca9a3b100edbc76ebd4023e5（parent5f4ea78）。26上传对象/24新Blob/38新Git对象扫描、独立tree与全部Blob ID、Public/MIT/ref/commit/父实读及非强推expected-SHA更新通过；1076公开文件/933源码/454完整提交匿名新项目目录全SHA/Git/双strict fsck/干净恢复，14047实际0/终态305247。增量2247432字节，SHA 45d6dd3cd3954c7ffaa5216ae0475bd52119c3a11370afd3dabeea83522e0c19，blob 4705b97e2ca1069d167aad8c801409269e104ed7，仅需原d40完整包。两latest在实际恢复后轮换，旧raw指针在pointers-before-rotation，旧包/保存/发行/历史保持。正常源码分支push本轮未尝试，授权连接器发布；本轮Node无重置/重试，无Git变更重试。上轮6defadd回执和本批事务均已收录；本回执晚于包，下个实质点收录，不递归发布纯回执。
