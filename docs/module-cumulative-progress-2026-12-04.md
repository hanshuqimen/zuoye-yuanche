# 模组累计技能进度（2026-12-04，进行中）

在已公开527cc44及本地回执aad13f0上继续EquipmentSkillCast和EquipmentSkillCastBattle。新源码已接独立准入封套、逐战来源、累计/封顶、equipment.missions及只读来源汇总；两种自有场景部分进度冷启后继续并完成全部任务，再通过已实现材料解锁。首批160相关检查通过，尚须异常/重试/恢复等补验，尚未提交或公开本阶段。完整游戏目标继续ACTIVE，原版/发行验收未完成。

## 依据与本地策略

沿用冻结2.7.71的REA M66416技能日志、两个统计池字段/身份、选定技能与Formation的既有证据，见[普通使用计数](ordinary-battle-usage-2026-12-03.md)和[任务合同](module-mission-contract-2026-12-03.md)。本批没有为未受影响统计路径重开REA。SkillCast的actor/skill/target/owner与SkillCastBattle的target/skill/threshold/owner分别按各自数据解析，后者没有actor字段，不能按同一个索引猜测。

f44199/18表初步组合调查显示21个普通明确一级规则模组同时需要累计技能与指定关卡技能；这是具体组合的结构统计，不是21个当前账号可用或自然原版通过。累计部署大量包含召唤物，本轮未假定召唤物归属或借用普通干员计数代替。其他主题/模式/当前开放及全体目录仍须独立核对。

新policy为module-skill-cumulative-initial-admission-v1，只累计当前拥有的普通PLAYER_SQUAD/AUTO_BATTLE成功2/3星结算；按初始模组展示阶段等级及getTime冻结开始资格。演习、失败/放弃、模板、助战和其他模式仍无官方后端资格证明，此阶段成功通关范围是明确本地策略，不能冒称官方全模式一致。原版客户端/数据不能反推缺失后台全部业务。

## 保存兼容

复用0040的ModuleMissionProgress/Event，不新增DDL。旧EquipmentSkillCastStage的policy和rule_hash不变，旧开始不追认累计资格；新规则独立封套保存完整规则/目标/开始条件、数据/阵容哈希及所选技能/索引。每次来源保留观察次数；累计次数加观察量、场次达阈值加1，进度封顶。每battle/mission/rule唯一来源，事务包含旧指定关卡进度、新累计、结算奖励与回执。

只读启动/恢复对新行按全部来源重建有界总量，验证所属、冻结条件、hash、上场和实际所选技能；最近来源不靠最大时间推导，以支持服务器时间回退。退休规则按保存的完整规则保留，不应用到新规则。旧指定关卡验证路径保留。

## 已有验证与失败

两自有代表修复前分别value0而预期3/1，真实失败2例；首实现后部分进度已能冷启，但新的冷启战斗未重新安装仅存在内存的自有掉落夹具，DROP_RULE_MISSING 503，两失败保留。修正夹具而未放宽产品守卫后，2新+158相关共160过，42143实际退出0，Ruff过。真实材料事务仍使用既有扣除规则，任务不手工赋完成。

组合调查首统计脚本误对无actor字段的Battle模板读取actor，KeyError保留；当时完整组合/原行文件已写成功，随后只读该文件修正统计，没有改生产表。原始描述、官方表、派生数据、所有QA与运行输出只本地，不进Git。每pytest都用新阶段basetemp，无共享全局临时目录。

## 证据入口与未完成

.cache/crisis-20261204/module-cumulative-contract-v1/保存初步组合/原行；before-v1、after-v1、after-v2保存JUnit/输出/实际退出，完整源文件及GameData版本仍以独立指纹核对为准。本阶段还要补来源损坏、封顶/重试、规则变化、版本/实际组合与备份恢复。无新成功路由、原生/Android/管理输入、现场保存或新Windows发行；未恢复用户Esc停止的Computer Use。


## 2026-12-04 累计任务阶段验证

350不同当前例通过（42新/308关联），348相关批次14800实际0后仅补2时钟回退例；不是350一次全跑，七阶段552执行。修复了新分派对非对象上下文.get抛AttributeError的真实回归，旧两失败/栈与后续只读拒绝原bytes保持证据分开保留。最初两0进度反例、两cold掉落夹具503和统计actor KeyError仍保留；无共享pytest临时目录。

当前覆盖部分进度冷启/独立恢复、连续独立战斗、并发新seq/IV不重加、累计封顶/完成后无新来源、低于阈值/未上场/无池/错误技能/失败不累计的本地策略、较早来源损坏、退休规则/缓存不追认、旧开始无新资格、回应故障整笔回滚以及时钟倒退后实际最近来源。复用0040无新DDL或游戏路由。失败/演习和其他模式是否应累计、起点与解锁不自动装备等官方行为仍未证实，不能冒称完全复刻。

两实际版本（f44199/18表、614abf4e/20表）各207新policy键，205普通实际技能绑定、2模板资格明确排除；749其他旧键（含79Stage）与已完整恢复527源码逐条一致，956键跨两配置一致。每版7原文件SHA与6语义表指纹保持，不重跑全verify；旧源码参考文件Blob已核。三种已实现模板覆盖27个普通模组的前置结构：21累计技能+Stage、6累计场次+Stage。配对Stage有15 MAIN/NORMAL/NONE、9 ACTIVITY/NORMAL/NONE、2 MAIN/NORMAL/NORMAL、1 SUB/NORMAL/NONE；当前账号/开放状态和自然原版未验证。main_00-01只是自有上下文绑定场景。

证据.cache/crisis-20261204/module-cumulative-check-summary-v1.json及module-cumulative-real-v1/verification.json；before-v1/after-v1/after-v2/context-before-v1/integrity-v1/final-v1/clock-v1均保存。统计日志沿用原已核REA M66416及字段记录，不重开会话；本批无游戏/Android/管理输入、现场保存或新发行。完整目标继续ACTIVE。下一公开本次实质点并做新恢复，再推进其余任务及选择/升级/战斗，不能由27结构绑定推导可玩。


## 2026-12-04 累计技能任务公开与新恢复

source4f594f4afd260e7976ab9bdb35237af6f63f3b67已完整公开至MIT main d1e1ff6f5541f1839b5206efa94d85321e06dce9/tree621b0cc6b1b30d175351cd6f7dc4068e30bd71de（parente0878f1e）。25对象/23新Blob扫描/独立Git tree/非强推CAS及Public-MIT-ref-commit实读通过；1000公开/881源码/436历史匿名新目录全SHA/Git/双strict fsck/干净完整恢复，51965实际0。1553251字节增量SHA 2c5f0dc4818949233dacc208a3d4f50f89daba0b6d1904e94722c6767c3a8ffe，Git Blob5d6ce54000f5a2e7d3ba002370897995e6bff94b，仅需原d40完整包。两latest在实际恢复后轮换、旧指针原bytes/包/存档/发行保持。正常分支推送本次未尝试，使用授权GitHub连接器。首Node空闲重置明确未执行，一次纯文件重读后才上传，无重复ref更新。本回执晚于源码包，下一实质点收录，不递归纯回执发布。

源码350不同相关例通过（348批次+2时钟补验、42新/308关联），552阶段执行及全部失败保持。两实际版本205普通绑定/2模板排除、749旧键含79Stage保持，27个前置结构不是当前账号/开放或原生可玩证明。无新游戏路由/DDL/REA会话/原生输入/EXE，完整目标保持ACTIVE；下一选择与编队/战斗字段，再推进其余完整功能。完整证据.cache/crisis-20261204/public-checkpoint-4f594f4-20261204-v1/的remote-readback、readback-verification、verifier-exec-result及latest-rotation-verification。
