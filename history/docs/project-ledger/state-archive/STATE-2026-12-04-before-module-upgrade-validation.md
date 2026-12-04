# 当前状态与按需入口

2026-12-04 完整原版客户端后台及抽卡、战斗、集成战略、卫戍协议、剿灭、危机合约目标ACTIVE，未交付。成熟Windows、离线Golden、连续两小时、性能与HarmonyOS仍缺。22个外部目录已迁入项目.cache/moved/，不重复搬移；全新增仅项目内，Python先tools/env.ps1，每pytest独立新basetemp。

本轮已实现普通已拥有ADVANCED的setEquipment、玩家默认与保存编队独立选择、普通/剿灭开战模组ID等级及版本绑定、回放保存/代理（非空日志保留记录等级、空日志用请求槽位的当前拥有等级）、Crisis共享历史装备字典与快照v2。旧无模组字段/哈希及v1空字符串保存保留，仅SharedChar出站无选择转null；字典首项默认回退有冻结M107083依据，不跳过锁定首项、不授予所有权。复用0040，无DDL。功能源码8b2f8f7已完整公开并新恢复，[本轮报告](../module-equipment-battles-2026-12-04.md)。

588不同当前例有通过证据（42新/546关联），8阶段677执行；585关联批次583通过/2失败，之后定向8及40通过，不能说588一次全批通过。原501未实现1败、在线恢复3真实接受坏档反例、0006无native_context迁移回归1败、旧501错误码断言1败全部保留。在线恢复已补模组任务及所有权/历史只读预检，坏档先于候选initialize/激活拒绝、原bytes和活跃保存不变，有效恢复留回滚备份。旧迁移只给0007之前的无模组历史保留无上下文；当前版本缺列仍拒绝。证据.cache/crisis-20261204/module-equipment-check-summary-v1.json；最后15788实际0，完整相关20428实际1并已记录具体修正，不覆盖旧失败。

本轮20新REA方法/12404字节，三组实际96467/66636/50473终态0/public close、输入SHA保持，冻结2.7.71局部函数，不是完整原版逆向。两实导配置f44199/18表与614abf4e/20表各486普通ADVANCED三级形状及快照绑定、7原SHA/6语义指纹保持；396 INITIAL、2非INITIAL模板、21特殊按优先级排除，每干员最多4条。具体main_00-01 MAIN/NORMAL/NONE、main_0；没有账号拥有、解锁、当前开放、自然玩法或原生装备效果证明。私有入口module-equipment-real-v1/verification.json。

上一阶段累计任务source4f594f4已公开恢复；EquipmentSkillCast/EquipmentSkillCastBattle与旧指定关卡、材料解锁同事务。旧Stage规则与749旧非累计键保持，新207规则、205普通绑定/2模板排除，27只代表三种任务的前置结构，不代表27可玩。[累计报告](../module-cumulative-progress-2026-12-04.md) · [材料解锁](../module-unlock-transactions-2026-12-04.md)。升级、初始/模板/特殊模组、助战、其他任务/模式仍缺；Crisis season.coin语义及适龄、入口/atlas白图、购买、自然战斗仍待验。

用户Esc停止Computer Use后未恢复，本批0新Android/原版/管理输入，不因目标自动续转启动模拟器。只有准备index1/emulator-5556/0063090c可用，保留index0和APK/资源/数据/硬件/TLS/双栈离线/8秒守卫。不读认证或浏览器凭据、不绕管理阻止，不打开现用/官方保存，不reset/clean/强推或覆盖旧失败/发行。

最近完整公开source8b2f8f7f57135bc54a58915e0f437a922b85abdf已完整公开至MIT main 1b114768b8b17684bfc3c3ea83d306b32e41685c/tree95950769d0c293c9ca58b63bb7d80b2806f4a729（parentd1e1ff6f）。41对象/39新Blob及55新Git对象扫描、独立tree/非强推CAS/Public-MIT-ref-commit真实回读通过；1012公开/890源码/438历史在项目内匿名新目录全SHA/Git/双strict fsck/干净完整恢复，59724实际0。1744461字节增量SHA05d53dbf0dedfb0d66545b4003af34c21e862881deec61c18defaec690760abd，Git Blob141c62ae0bae4495aab9c16366c1a5b14c2d9e4a，只需原d40完整包；两latest在真实恢复后轮换，旧原bytes/包/保存/失败/发行保持。正常分支推送本次未尝试，采用授权GitHub连接器。第一次Node空闲重置明确未执行，一次纯文件重读后才上传。第一次create_commit仅返回sha，包装器错误期待tree/parents，在更新分支前停止且未保留第一次未引用对象SHA；实际重读旧ref未变后再创建一次并读完整Git提交核对树/父提交，最终只进行一次非强推ref更新，没有重复分支提交或删除旧对象。本回执晚于源码包，下一实质点收录，不递归纯回执发布。 权威.cache/github-checkpoints/heartbeat-latest.json与CHECKPOINTS。

Windows仍sourcebc2167fd915bd9994c3a3a74234d76db7cc3321d/build20261202T110805.430392Z-c9ef655b，EXE SHA485ba1792177afc892f3997a8203146a641754e5eb5156ee665e86bb3b741784，不含后续模组/信赖/使用次数等源码；旧33HTTPS/cold是自有人工场景。没有新EXE或原生通过结论。

下一按冻结REA核升级请求、逐级费用/信赖及初始拥有构造，再实现升级/初始/模板/特殊分支和剩余完整玩法；选择/编队/战斗检查未受影响不重跑。当前STATE更新前原bytes见state-archive/STATE-2026-12-04-before-equipment-final.md；更早阶段原bytes亦保留。

本最新公开回执之前STATE原bytes见state-archive/STATE-2026-12-04-before-equipment-public-receipt.md；回执所在提交晚于8b2f8f7包，下个实质点公开。

当前推进普通模组升级：元数据已核四字段upgradeEquipment；新8静态候选2808/2808线性解码，REA工具5119仍进行中，尚无新升级路由或原生/发行。本轮报告module-upgrade-transactions-2026-12-04.md；旧STATE bytes见state-archive/STATE-2026-12-04-before-module-upgrade-research.md。
