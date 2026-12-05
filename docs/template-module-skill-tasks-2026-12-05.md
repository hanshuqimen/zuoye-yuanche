# 选中形态的模组技能累计任务（2026-12-05）

本阶段接通已拥有形态的 EquipmentSkillCast 与 EquipmentSkillCastBattle，采用独立版本的开战准入、来源统计、累计进度与只读存档校验，不新增DDL。普通角色继续原v1规则，旧形态战斗不追补新任务。完整后台、形态高级模组自然解锁链及原版验收仍未完成。

## 身份依据与适用范围

冻结客户端的静态REA确认：部署次数读取BattleEntityData.id，而技能次数优先读取tmplId、空值时回退id。构建角色数据时主角色键与选中形态分别保存，不能把两类统计都套用形态ID。本阶段分别绑定主角色部署、形态技能ID、永久干员序号及开战形态快照。

新分析分三个实际结束的REA会话：65395/908f0e、54547/87dcae、31652/d6e23a，均实际退出0并通过公开status/close。共6个不同成功方法、7,448个初始化字节；第二批76957返回provider_timeout，保留失败后在更小的新制品单独补查。76957的反编译器沿异常分支进入相邻方法并产生警告，只采用声明范围内非空分支，不采用相邻尾部推断。既有技能生产及角色构造方法只复用已核证据。没有执行原生ELF、读取玩家或Hotfix对象、启动模拟器。

准入限已拥有且数据指纹匹配的选中形态、明确INITIAL/ADVANCED作用域、匹配技能、开战成长与时间；E2/显示等级/开放时刻和成功2或3星范围继续属于显式本地政策，并非官方后台全规则证明。只支持普通永久PLAYER_SQUAD/AUTO_BATTLE，演习及其他模式不由本阶段授予累计。

## 实现与保存

module-skill-cumulative-owned-form-admission-v2与普通v1共存：只有存在形态条目时使用v2外层，混合编队内普通规则仍为原v1。v2规则额外绑定主角色/形态ID，校验唯一成员、技能序号/ID、模板快照和数据指纹；永久干员、已拥有形态、任务及来源事件必须一致。部署与技能池缺失不能当作零后随意授予，错误身份、技能或未部署均不计数。

结算与任务事件、进度、资源和响应收据共用事务；重试/并发只累计一次，冲突事实拒绝，晚期响应异常整笔回滚。冻结准入不因结算前成长或时钟回退改写。保存预检在可写初始化前检查规则、形态归属、实际计数、进度和事件和；备份恢复保留所有任务来源。旧v1形态开战在显式成功结算后仍不追补。

## 检查及保留失败

8阶段166次执行，对152个当前不同用例具通过证据：52新、100关联；并非一次全绿或全系统检查。原始JUnit及各阶段过程保留8次失败和4次setup错误。

| 阶段 | 通过 | 失败 | setup错误 |
| --- | ---: | ---: | ---: |
| before-v1 | 0 | 2 | 0 |
| after-v1 | 2 | 0 | 0 |
| boundaries-v1 | 20 | 6 | 0 |
| fixture-fixes-v1 | 8 | 0 | 0 |
| related-v1 | 100 | 0 | 0 |
| persistence-v1 | 22 | 0 | 2 |
| mixed-fix-v1 | 0 | 0 | 2 |
| mixed-fix-v2 | 2 | 0 | 0 |

初始实现遗漏形态条目；初版夹具也曾误用形态部署键，后按REA纠正。六个边界失败来自直接encoded调用省略state、默认战败1，修为成功3后仅补验受影响的六例及两个旧开战用例；旧用例在显式成功重验前不能作为成功不追补证据。混合编队新夹具先缺voiceLangDict，再缺charDefaultTypeDict，两次setup失败后补全自有目录，未放宽生产校验。一次文档字符串补丁按错误旧文本匹配失败、无文件修改，随后读取实际文件再修正文案。

覆盖部分累计/跨重启/达标后材料解锁、统计身份反例、未知池、失败战斗、根形态隔离、旧开战、并发、晚期回滚、调时成长、独立备份恢复、20个语义坏档和混合v1/v2。关联普通技能/指定关卡/旧形态准入保持。没有为补记录重跑已通过的业务检查。

原汇总写入调用的退出输出曾在上下文边界丢失，不能补造其退出码。本次85108c实际退出0，从全部8份JUnit重新推导152/166/8/4并核对聚合文件、旧STATE原字节及三冻结输入SHA；未重新运行这些用例。原始ELF/metadata/保护库指纹继续匹配已验收基线。

## 两套实际导入数据

19表a90541b4310f3578e370526865ad2a56eef4a579c11fc42000f8233092249d2a及21表acbfb7ad1496613c75df7f89b0ba5cb3f526e8ca9ad49d7ef7ea4397661f2ed5，均新复制至本阶段QA目录。每套比较956个任务规则：954完全保持，只有剑/医师两个形态技能累计规则更换v2哈希。源与副本全部20/22输入文件SHA保持。

实际helper46192实际退出0/b22a27；共16个ASGI请求，12成功200、4预期MODULE_MISSIONS_PENDING 409。每个形态一次代表性编队/开战/加密成功结算/解锁尝试；所用main_08-16核为MAIN/NORMAL/NONE，无预设/困难/保护分组。部署统计用主角色、技能统计用子形态，delta与完整同步一致，冷重启一致，SQLite完整性/FK通过。未反复运行同一任务到次数达标。

剑形态实际EquipmentSkillCastBattle要求5次，本阶段只累计1/5；医师EquipmentSkillCast要求5次技能，本阶段QA报告5次后为5/5。剑另需main_02-10的EquipmentEventStageMore，医师另需main_03-08的EquipmentSquadProEx，均未在此阶段实现。材料解锁正确继续拒绝，没有写入高级模组所有权。

E2/80/满信赖、PASS前置、理智/材料补足和显式空QA掉落是隔离夹具；统计也是作者构造，不能宣称原版操作、自然关卡前置或完整自然解锁。main_14-20的MAIN/NORMAL/ALL普通准入缺口保持，不改表为NONE。所有旧/官方存档与Android/UI/网络/TLS输入均未操作。

## 证据入口与下一步

本地`.cache/crisis-20261205/`：template-mission-{before-v1,after-v1,boundaries-v1,fixture-fixes-v1,related-v1,persistence-v1,mixed-fix-v1,mixed-fix-v2}.xml、template-mission-check-summary-v1.json、template-mission-retained-evidence-audit-v1.json、template-mission-contract-v1/、mcp-template-mission-stats-20261205-v1/v2/v3及template-mission-real-api-v1/verification.json。原始官方代码/页/metadata/GameData、数据库、收据均仅本地，不收入Git。

下一先保存自有源码/测试/报告的公开回滚点并匿名新目录恢复，再以具体数据/模式/开放状态和REA补EquipmentEventStageMore事件来源及EquipmentSquadProEx职业含义，不能按英文名猜条件。自然初始模组、其他任务/模式、ALL前置、原版/离线Golden/两小时/性能/HarmonyOS与新Windows发行仍有未完成项。当前旧EXE不含本批。本阶段实现及检查不等于完整复刻或零缺陷。

## 源码公开与匿名完整恢复

source2ef580aa9bde286aba9d96dc245b76d9d476a593→公开MIT maindd3f0e671fefefee09e63408289c00ceb064d858/tree9727bded9d04b8488509f86a5583b23cb63b19e2（parent5d4918a）。26上传对象/29新Blob/49新Git对象扫描、独立tree/全部Blob ID及Public-MIT-ref-commit-父实读、非强推expected-SHA更新通过；1086公开文件/940源码/457完整提交匿名新项目目录全SHA/Git/双strict fsck/干净恢复，69226实际0/终态2b14aa。增量2145493字节，SHA 76b7d93f4c0468bcb43fa51caa62d14756ba35bc87366dcedfbf7cac7cc4be51，blob cd613833fad5e24cb2a445153b9e057a343b4511，仅需原d40完整包。两latest实际恢复后轮换、旧raw指针及旧包/保存/发行/历史保持。正常源码分支push本轮未尝试，使用授权连接器；Node初次空闲重置明确未执行，仅重试一次纯文件读取，无Git变更重试。含1751f4f上轮回执及7ba5700目录记录；本回执晚于包，下个实质点收录，不递归发布纯回执。
