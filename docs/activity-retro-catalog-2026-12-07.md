# 活动归档数据导入与时间选择器

已实现可选 `retro_table` 的完整关卡目录校验、不可变定义、独立版本导入，以及显式 `GameData.select_stage(stage_id, at)`。这是后续归档玩法的基础，当前活动战斗、玩家解锁、归档币发放、记录修复和首次失败保护尚未接通。完整交付目标继续 ACTIVE。

## 依据与选择顺序

[前序 REA 研究及失败](activity-retro-stage-contract-research-2026-12-06.md)保留原始来源。REA v3 90820 实际 0 / 89fce2，v5 8132 实际 0 / af2b82，均取得 status、close 和子进程 0；原输入和容器保持。33975 通过实际 8 字节 `ldr` / `b` 分支岛回到原 continuation；补齐真实代码页后 Ghidra 仍输出薄 wrapper，不能称已完整展开它。33977 的有界实现提供选择顺序，Hotfix 分支没有运行证明。

342124 实际 0：两个 usage6 MethodRef 分别解析为 `ConstTable<StageTable, StageDB>.get_data` 和 `ConstTable<RetroStageTable, RetroDB>.get_data`。父类 object、引用字段次序与实现使用的 base stages / stageValidInfo、retro stageValidInfo / stageList 对应；没有把 MethodRef 当成 TypeInfo。源码使用本地来源字符串，不把尚未独立验证的枚举默认值当作线协议常量。

1. 原表没有该关卡有效期，或原有效期成立：只查原表，查不到不回退。
2. 原有效期明确失效：要求归档有效期存在且成立，再查完整 `stageList`。
3. 时间 start 包含、end 排除；end 为负数表示无上界。start 为负数直接成立，包括有限 end 已过的情况；非正当前时间和空有效期对象也成立。有效期整数严格限制为 signed int64，布尔与浮点数拒绝。

选择的是定义，不授予账号资格。1466 记录包含 MAIN、SUB、ACTIVITY、SPECIAL_STORY 和不同难度，不能按关卡名或 ACTIVITY 类型全局覆盖。`GameData.stage()` 的旧静态入口继续服务现有消费者；战斗入口尚未改成归档入口。原活动已关闭而没有可选归档表时，显式选择器返回 `RETRO_DATA_MISSING` / 503，不能用空对象掩盖资源缺失。

## 实现与导入边界

新增 `stage_validity.py`、`retro.py`、`stage_selection.py`，在 repository 注册 `retro_table.stageList`、可选校验和缓存访问者。表的旧 `stages` 必须为 null，新 `stageList` 每条必须与对应原关卡具有完整字段集，检查主键、模式、消耗与退款、布尔标志、前置、区域、归档活动和原活动关联。保留含撇号的精确归档 ID。目录绑定原 `stage_table` 指纹，不允许跨版本混用；嵌套定义和活动数据每次读回独立副本，映射与规则不可变。

归档币初值、每周量、消耗和等级上限只是已验证的静态定义，不执行发放或周刷新。记录修复与 customData 的未消费内容原样保留，不宣称内部奖励/自定义活动已经验证。`gamedata diff` 对本表新增 `metadata_changed`，能显示仅有效期、区域、币定义等元数据变化，避免只比较关卡体而漏报版本差异。

同提交 a550f5e048bb94e7cdefc6eb97a4091f0c4c7add 的 retro_table 原始文件 5,436,139 字节，Git blob bdf6463fe70567de722c6aff1a98212371bf238a，SHA-256 30d80abcc7d25445a1d52c7d0dc2fcfb3396133482b0b592de46e2a278ebd759。只存本地，不发布官方数据。

实际建立两份新兼容档，version 均保持 v077/rel77.0、Change123576、77.6.0：

| 旧档 | 新档 | 表数量 |
| --- | --- | --- |
| d2eb4be8e5482e865ce1660553600a06cd296a3d5cdd4d7100e5037d365961c8 | 755d4366fce2c14ef848b5a27555096ecb5a96217d1b4997554936a6ce16b9b8 | 20 → 21 |
| fe97d07bcf6122828617628380748bd5e632f72d59d0700cf8ecafdce26a73a0 | 93031bf334423678e94575e837c8f8fdfb0174b96eba68de520542c01aa1a749 | 22 → 23 |

两档均逐条核对 1466 完整定义、44 活动、107 区域；旧表全部哈希及旧目录文件字节保持。新文件在项目 `.cache` 的新目录，现用配置与保存未修改。各自核两指定 ACTIVITY 关卡原活动起始/结束、归档前一秒/起始/当前五个时点及全新 GameData 对象重载。当前归档 act19side_03 / act16side_07 的失败退款为 12 / 21，旧复刻为 11 / 20；这里只核定义选择，没有战斗扣费或发奖证明。

## 检查、反例与实际结果

最终 77 不同检查通过：50 新目录/选择器检查和 27 既有 GameData / integrity 关联检查，JUnit 无失败；163f4d 实际 0，并有五文件 Ruff 通过。涵盖时间边界和负数语义、当前原表优先、缺数据显式失败、精确 ID、嵌套不可变、跨版本绑定、坏引用/字段/布尔数量、导入失败不创建缓存、旧档保持、元数据差异、重载及已缓存后的磁盘篡改校验。最早的 50 次中间通过不重复累计。

实际首次导入 6d0c44 退出 1：初实现把 `practiceTicketCost` 与其他数量一同限制非负，真实表有 99 个 -1。1c541e 的全目录核对确认其他已消费数量非负，该字段范围 -1..3；已撤回错误约束，单独保留 -1 和 `canPractice`，新增正/负代表。未知 -2 仍拒绝；不因费用 sentinel 开放演习。失败 source 和证据原样保留。修正后的 v2 导入会话 3798 最终 0 / 4bc62a。其他阶段的连接器 Transport closed、旧 `stages=null` 投影错误、REA v2 cleanup_incomplete 及 Ghidra 薄 wrapper 限制均在前序报告保留。

按 security-best-practices 技能及 Python/FastAPI 输入校验参考复核本批：数据只作 JSON 解析、精确 schema 与引用校验，不作路径/命令/模板执行；无运行时联网、权限开放或新写入路由。本阶段未提出全站安全审计完成结论。官方原表、C/代码页、工具运行输出、数据库和缓存均不提交。

本地证据入口：`.cache/crisis-20261206/retro-catalog-20261207-v2.xml`、`retro-matched-import-20261207-v2/verification.json`、`activity-stage-contract-research-v1/{selector-reference-binding-v1,nonnegative-amount-counterexamples-v1}.json`。读取检索先误用不存在 loader.py / Windows 路径 glob，后改实际 repository.py 与目录 `-g`；未用错误输出推断产品缺陷。

## 玩家体验审计与下一步

本阶段 0 原版/Android/管理输入、0 新战斗、0 新 EXE；没有重复旧关，也没有恢复取消的剿灭验收。玩家的归档入口和账户资格仍未验收，ACTIVITY 原有明确拒绝保持。77 检查和实际表导入不等于归档模式已可玩。

下一步用 REA 核玩家 block 的 locked/open、unlock 请求与路由、归档币周期及 noCostCnt / isApProtect，再以独立领域事务接入持久化与增量；冻结战斗所选定义和来源，避免跨时间结束时使用旧复刻退款。前置训练/剧情、自定义活动插件、掉落资格、记录修复各自保留未完成。已有 Windows 候选未含普通模式和本批目录，完整模式、原版消费、离线 Golden、两小时、完整性能与 HarmonyOS 继续未完成。

2026-12-07 归档目录/选择器source1cc56f6ecb2a2fcc429645365fd96d23429a3b46已公开MIT main469fcdee8f049b7f921e03924a502d45596df6b1/tree db152edb0077fff7f135aa3af1051baa599d4f50（父ecfef6b）。30上传对象/21新Blob/30新Git对象已扫描，独立tree/每Blob/Public-MIT-ref-父实读和单次非强推CAS过；1229公开/1044源码/482完整历史匿名新Root全SHA/Git/双strict fsck/干净恢复，10080实际0/b69e01。增量2771728字节/SHA cb44d01d5747d57b5e03c197981d21c6840296989fab7e67bcb5e18072b2da06，只需原d40基包，旧包/发行/保存/失败/Git历史保持。两latest原raw保存后同一时间戳轮换，Windows已验旧字段保持且当前source不在旧EXE。首次本地verifier沿用旧指针在下载前245ae4实际1；v2仅改新指针后完整通过，失败保留，GitHub mutations没有重试。77检查、双21/23表导入、99个-1反例与先前REA失败已公开；本回执晚于包，下一实质点自然收录，不递归发布纯回执。归档账号/战斗/原版仍未完成。
