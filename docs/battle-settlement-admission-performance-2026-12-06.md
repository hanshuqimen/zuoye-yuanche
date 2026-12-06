# 战斗结算准入性能优化（2026-12-06）

完整后台目标ACTIVE。本阶段仅对已有源码中重复构造和深复制做有实测依据的优化，不新增游戏规则或原版字段假设；0原版、Android、管理输入，未访问当前或官方保存。最新已验Windows候选a5817c2a仍为业务57c6134，不含本批未提交优化；latest的contains_current_source已存raw后纠正为false。

## 场景与测量

冻结EXE上一阶段27请求仅暴露结算198–398ms、首次health1036.88ms，不是完整性能基准。本阶段从已通过12任务的自有11人已结束战斗restored-v2.sqlite3建立三个独立复制档，做新seq语义重试；不新开战、不重玩关卡。每轮一暖机、5次未插桩耗时、两次Runtime.mutate所在工作线程内cProfile。每轮核ModuleMissionProgress/Event、Currency、InventoryItem、Operator、StageProgress、BattleSession行与原始恢复档SHA保持；收据/修订可按新seq增加。

| 实际源码候选 | 5次耗时中位数ms | damage envelope | damage资格调用 |
| --- | ---: | ---: | ---: |
| baseline57c6134/dfe7记录 | 212.7879 | 6 | 6834 |
| damage合并准入与异角色预筛 | 81.0081 | 3 | 36 |
| 加旧事件预筛与职业标量读取 | 49.3361 | 3 | 36 |

v1函数过滤最初误把Root内stdlib算作项目函数，已从相同pstats重提实际terralocal前缀，不重复请求。原始过滤和修正JSON均保留。这是source ASGI/单场景/5样本，不能声称P95<50ms、内存达标、冻结EXE提速或全游戏零缺陷。

## 改动与语义边界

- damage两独立事实池在协议、准备和重试各共享一次局部准入重建；无跨请求缓存，旧选择/准备入口保留。
- damage及三旧事件族先完整构造/校验每条规则，再预筛必不匹配的character_id；原_eligible资格校验保持，编队仍完整验证。目标是同版本准入对象/规则hash完全相等。
- CharacterPatchCatalog新增只读profession标量访问，保留与character完全相同的owner/template键及归属校验；GameData保持None/显式基础形态/替换形态的既有分派，完整character返回仍深复制。编队只需该不可变字符串。
- 不修改DDL、持久化事实、舍入政策、配额、权限或响应DTO，不改原资料/日志/保存。

## 当前检查和失败

569关联（missions/cumulative/形态/职业排除/事件及边界/proxy/native start-finish-usage）29437实际0/38b5ad，240.30s。另182组80702实际1/b767a3，181过/1失败：新增职业标量断言用的合成基础character原夹具无profession，KeyError被严格保留；修正仅在该测试明确设置CASTER，替换形态MEDIC。不得以此给产品加默认职业或隐藏缺失数据。修正代表复验和真实准入等价比较待做。当前10文件Ruff实际0/06dec4。

初验JUnit已核182/1及569/0，保留原现场。两普通/token事实池、cold/冲突/parent-chain/事务回滚仍需以实际回归结果说明，不能只按耗时推断保持。公开检查点、新EXE和正式性能尚未完成。

## 本地证据与下一步

所有原始证据仅Root下`.cache/crisis-20261206/`：`damage-finish-profile-v{1,2,3}/verification.json`、各pstats、v1原始自有模块副本和corrected函数列表；`damage-admission-performance-v1.xml`、`damage-admission-performance-related-v1.xml`；`damage-admission-performance-v1/initial-checks.json`、pointer-correction及旧raw。没有把GameData、保存、认证或raw REA入Git。

下一以两实际版本的具体已有战斗逐项比较旧/新四类准入、规则hash与所有形态职业投影，核修正代表；全过后保存经扫描的公开MIT源码和新Root匿名恢复证明，再决定冻结候选与50ms/P95/RAM测量。四实际指定关模式、原版消费、Golden/两小时/HarmonyOS等完整交付缺口继续保留。

## 修正代表和独立等价核对

2026-12-06 结算优化验证完成本阶段范围：751不同检查已有最终通过证据（原750过/1夹具失败保留，修正单例18d110实际0；未重跑750）。同两实际20/22表只读26已结束QA战斗，130新旧准入比较/516规则hash比较/922职业标量投影全部精确一致，含两event policy、已存envelope及编队；7f25f6实际0，所有输入SHA保持。10文件Ruff0，最终测试变动另Ruff b8469b/0。没有新增或重放战斗/原版输入。5样本中位数约213→49ms仍非完整P95/RAM/冻结EXE证明，准备自有源码公开回滚点，旧发行不含本优化且保留。

同两实际导入版本分别258条受影响族规则：damage108、event totals26、stage events114、threshold battles10，合计516次新旧hash比较。两档各461次基础/显式形态职业投影，合计922。使用Git dfe7e5d逐字节核原自有模块副本后分别执行旧/新实现；旧模块显式绑定旧squad投影，没有把新标量函数当成旧实现。对26个已存战斗逐项比较四族及旧event policy共130次，兼核所有已存envelope/hash，全部相等；SQLite仅mode=ro，不启动Runtime或改写原档。原始表文件与三原QA恢复数据库SHA保持。

本地证据：`.cache/crisis-20261206/damage-admission-equivalence-v1/verification.json`、`damage-admission-performance-fixture-fixed-v1.xml`。当前无检查/服务/REA在途，待公开扫描、匿名新Root完整恢复；新EXE与完整性能仍待验。

## 公开回滚点

2026-12-06 结算准入优化source5e1a05b63b28e0d1d077463b31526e837567b195已公开MIT main695945bcab13141867b07d68f21970578edb2ca5/tree748060e2e0bcb8394b2eae848c7213e537acf5c1（父27b6463）。30上传对象/28新Blob/44新Git对象扫描，独立tree/每Blob/Public-MIT-ref-父实读及单次非强推CAS通过；1197公开/1021源码/479完整历史匿名新Root目录全SHA/Git/双strict fsck/干净恢复，52976实际0/7adc85。增量2505219字节/SHA46453d8bad8cbfc9daba0a4b4045d3f16cff26d2f5ad93e92eeb11e0695406dd，仅需原d40基包，全部旧文件/包保留。Node纯FS闲置重置明确未执行，保存完整返回后仅纯FS重读一次；GitHub mutations无重试。两latest原raw保存后同一时间戳轮换，已验Windows旧字段保持且contains_current_source=false。751检查/130准入/516规则hash/922职业投影及失败记录已公开；本回执晚于包，后续实质点自然收录。
