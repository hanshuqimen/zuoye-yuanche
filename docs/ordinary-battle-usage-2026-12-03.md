# 普通战斗的使用计数与结算隔离（2026-12-03）

普通/quest/battleFinish此前解码了嵌套BattleStats，却只把结果、击杀和时长交给领域层，部署及技能计数没有持久记录。新实现把选定计数以独立版本保存在该BattleSession.native_context中，与结算在同一事务提交，为后续模组任务提供可恢复的事实来源。另修复已结算缓存路径未检查危机模式边界的问题。没有新增路由、修改原版响应结构或自动发放模组进度/奖励。

## 冻结依据及纠正

本版ARM64 ELF和metadata仍为账本冻结指纹。新REA 43655实际退出0/所持子0/public status-close及片段SHA保持，3目标共1,676初始化字节；M66416 OnSkillTrig选择非空模板标识、否则角色标识，并将技能ID写入SkillTrigStatsKey，再交给ListCounterPool.Push。原索引将共享引用类型实例记为object，不能把这个共享体误称为专用SkillTrigStatsKey的独立原生实现。M66413另写角色死亡计数；M66393的异常分支反编译落入相邻代码，该尾段和额外签名不能证明相邻方法。这里只使用声明范围内的编队信息复制和已核计数写入，不读取实时Hotfix/玩家/认证对象。

.rodata也有同型分块保护。对选定字段表按只读候选还原后，22个命名字段与已取回代码偏移相符，其中CharInfo八元素依次为phase、level、skillIndex、skillLvl、potentialRank、favorBattlePhase、uniequipId、uniequipLevel。值类型偏移需扣实际16字节对象头，实例/本机尺寸同时核对；不能继续使用旧索引的0x646464xx大偏移。此为选定布局和指令的交叉证据，不是全.rodata/全部运行时字段已验证。首调查按指定字数读取不代表字段数量，正式版按metadata定义核到BattleStats44字段。首交叉清单把charList/idList的引用方法错记为M66437，v2改为实际M66440，旧清单保留，数值比较未变。

匹配来源本轮只重读主配置f44199a7d34a82bdbb232674db3a3cdf9d7958230217fce3960ccafd351b7406的uniequip_table，SHA684ac26f743bfaf866ac07af0bb35c95219be33f4758a8de72ee7d416380525d，仍956声明/32模板。本次没有新游戏表验证、具体关卡/模式开放或任务分配证据，不能把目录数当进度已支持；旧614版本结果保持，未为记录重跑。

## 实现

[领域事实](../terralocal/server/domain/battle_usage.py)保存不可变且排序的角色计数和技能计数。角色SPAWN/DEAD/WITHDRAW复用既有原版观察对应的解析；技能键保留模板或角色标识和skillId。标识不是玩家干员实例ID，不因收到一个Key就认定其为本账号、非助战或有任务资格。缺失/null池保持未知，明确空列表才是已知没有记录；不读取其他统计或把未知当零。

[协议适配](../terralocal/server/protocol/battle_usage.py)在身份与战斗所有权检查、原始结算解码后，提取两个Key/Value池。行形状、整数/布尔区别、标识、重复键及每池4,096行/100,000总计数受限；这是本地准入预算，不冒称官方上限。access/hash/package、反作弊快照及任意额外遥测不进入保存、回执或玩家增量。

[普通结算](../terralocal/server/domain/battle.py)独立保存usage_stats/usage_hash，规范化排序使原IV、键顺序、池行顺序及未选字段变化不影响同一事实。新的不一致计数返回SETTLEMENT_CONFLICT，禁止覆盖旧事实或重复奖励；保存已损坏则明确503。旧已完成战斗没有本版记录时，重试仍可返回原结算，且不从新请求倒填事实。原有结果hash继续保持旧格式；不更改旧保存、DB schema或迁移版本。

普通native_finish在读取已验证上下文之后、读取缓存结算之前调用已有非危机守卫。这样保留旧危机上下文错误的优先级，又阻止带有效普通上下文的危机标记绕过模式检查。重登录恢复仍可用没有统计的服务器放弃结果，不捏造计数。

## 失败与实际检查

两个先行自有HTTP回归分别真实复现usage_stats缺失KeyError、缓存危机标记仍返回200（期望501），均实际退出1。首修复后的128例中127通过，旧危机用例因错误码优先级变化失败；保留首源码/日志，调整守卫顺序而非修改旧断言。随后只复验受影响两个用例和新增的不同计数并发竞争用例，3例实际0。两个JUnit按完整类名去重，共129个当前不同用例全部有通过结果：47新、82受影响既有；实际共131次执行，不冒称一次129例全绿，也不复跑未受影响24/91/34检查。

47项新检查含不可变/未知与空池、模板身份保留、排序与重复/数量预算、坏版本/保存、加密HTTP持久化、冷启新IV、不同计数冲突的全表不变、坏池全表不变、保存后故障全表回滚、旧回执不倒填、坏保存拒绝以及六并发两种计数只保存一种/通关一次。82项既有普通结算/恢复/危机退出验证受新的解析与守卫影响，因此本轮复验。均为隔离自有夹具和进程内HTTP，不能证明真实Windows服务或原版已消费新行为。

Ruff首次仅一处测试import空行错误，修后对变更文件通过，其余文件先前已通过；聚合器首次误用不含tests前缀的类名而断言失败，改按真实JUnit类名读取后129/47/82/131核对，无产品或检查重跑。TestClient依赖弃用提示保留。

证据.cache/crisis-20261203/：module-stat-layout-v1保存选定原始布局、只读候选、field-code-crosscheck-v2与旧v1、Push共享callee及具体表指纹/模板；rea/mcp-module-mission-stats-20261203-v5保存三片段/RPC/限制/终态。battle-usage-before-v1/v2保留两真实反例和原源；battle-usage-after-v1保留127/1和修复前守卫/测试源，after-v2保存三复验、JUnit聚合与source SHA。原始官方材料、反编译/数据、工具/日志、QA保存仅本地；Git只含自有源码/检查/文档。

## 未完成范围

本次没有Android/模拟器/原版/管理输入，没有打开现用或官方保存，没有新发行物。旧bc2167f Windows候选不含本实现。模组任务target、所有权/模板/助战及模式资格、成功/放弃/演习累计条件与材料事务尚须独立接通；伤害/击杀/额外事件/顺序等其他统计不由这两个池代替。下一基于保存的编队与数据版本核这些准入，再实现明确任务族的持久进度，不把计数可存视为任务完成。全部模式、离线Golden、两小时、性能和HarmonyOS交付目标保持未完成。

## 公开检查点与完整恢复

2026-12-03 source51fe140d368ac6d58533fc19e2e15246bfae0230已完整公开main04a5c42d14070a210f368f3fb72b7843de712b16/treeee5a1837196e1893796dd8e784959ae1e5c4ce19（parent31c0bcc692de0be23a5fc992bf85f9ed44204216）；26对象/独立Git tree/24新Blob格式扫描、Public/MIT/ref/commit及非强推CAS实际核过。963公开文件匿名全SHA/Git核对，856源码/428开发历史在项目内新目录完整恢复、全SHA/Git/双库严格fsck/干净，44380实际0。增量history/source-updates-51fe140.bundle为1429688字节、SHA91eb334616a0fe7ecdfaa0b7d7517c5b3bf22018673d51cbf09225aaabb20d36、blobaf97016c14daa55606ddee54f9122af39b25064e，仅需原d40完整包；两latest在实际恢复后轮换，旧索引原字节/全部旧包/保存/失败/发行物保持。

本包包含普通战斗两个使用池的版本保存/规范hash、缓存模式守卫修复与旧上下文错误优先级，129不同相关检查具通过证据（47新/82受影响，首127/1后仅3相关复验，总131执行）及两真实前置失败、格式/聚合错误；3新REA/1676初始化字节、22选定字段与偏移依据及相邻异常路径限制保持。没有模组任务资格/进度/材料实现、新路由/schema、原版输入或新EXE，完整目标仍未完成；官方数据/原始或派生代码/工具/QA保存/日志不进Git。Node首空闲重置明确未执行，一次纯文件重试后才上传；正常分支推送本次未尝试，授权连接器无重复ref更新。

完整证据.cache/crisis-20261203/public-checkpoint-51fe140-20261203-v1/{prepared,expected-tree,upload-progress,created-tree,created-commit,published,remote-readback,readback-verification,verifier-exec-result,latest-rotation-verification,preparation-events}.json与anonymous-public-clone/、restored-development/；previous-heartbeat-latest.json和previous-local-latest.json为原始旧bytes。本回执晚于源码包，下一实质检查点收录，不为纯回执再上传。
