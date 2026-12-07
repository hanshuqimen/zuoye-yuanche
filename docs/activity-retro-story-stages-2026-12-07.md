# 归档剧情关的进度、首通与历史修复

在入口本地源码 `30a31e7` 后继续。完整后台目标 ACTIVE；本阶段接精确剧情提交、归档剧情关通关、一次性奖励及增量，不代表归档战斗、演习、保护计数或奖励补领已完成。最近完整远程恢复点仍为钱包 `3452d71`，本批阶段后另行公开恢复。

## 依据和数据范围

复用[主线剧情协议研究](mainline-story-stages-2026-10-21.md)：M54831 的无 Hotfix 默认路径检查可提交和首次阅读，构造 storyId 请求；M189629 面板尾调用仍只有 partial 证据。结合本次[所选源和区块资格](activity-retro-entry-2026-12-07.md)，使用 `/story/finishStory`、匹配表的精确 BEFORE_BATTLE/useRegex=false/key 绑定及 isStoryOnly，不按文件名猜关卡，不把普通战前剧情当成战斗通关。没有重新执行未变化的旧 REA，未声称观察了官方服务端内部实现。

两个实际 21/23 表档 `755d4366fce2c14ef848b5a27555096ecb5a96217d1b4997554936a6ce16b9b8` / `93031bf334423678e94575e837c8f8fdfb0174b96eba68de520542c01aa1a749` 各有 130 个归档剧情关，全部唯一绑定可提交剧情：116 ACTIVITY、9 MAIN、5 SPECIAL_STORY；对应 diamondOnceDrop 合计 125，不能给所有剧情固定发一颗。116 条 ACTIVITY 剧情的 canPractice=true，因此分类依据是精确触发、所选 isStoryOnly、环境和实际消耗/结算字段。

## 实现

静态剧情规则按当前时间取得完整所选 StageData。ACTIVITY/SPECIAL_STORY 只在已适配的归档入口范围内接通，当前活动的其他入口仍明确未适配。关卡本身的前置、归档所有权与开放时间由同一 StageAccess/battle.unlocked 检查；旧 unlocked 位不能绕过区块。

新完成在一个事务内写剧情阅读、StageProgress 三星/通关一次/首通标记、表定源石、任务进度和收据；下一关可在同一个增量中出现。剧情不生成 BattleSession、代理或 BattleFinished，不扣理智、不增加虚构的开始次数。StoryStageFinished 审计绑定 `retro-story-stage-v1`、完整 GameData、所选源及定义 SHA；原有主线策略标签保留。

旧阅读记录属于明确的本地恢复策略：未授权归档不据此生成通关；区块解锁时在同一事务修复可证明的阅读进度，形成解锁响应增量，不等原版再次提交首次阅读。历史奖励来源未知，所以只修进度，不补发源石。已完成故事在关闭期重复提交也不重发；未完成故事在关闭期明确拒绝。Runtime.sync 仍可补修旧 flags，不删除旧保存。

零消耗校验还核对额外掉落、固定阵容、关卡资源与战斗收益。票券依据原版是否启用对应物品字段来判断，有效的额外费用明确拒绝；未启用的字段保留其原始值。

## 自动检查和真实数据组件验收

新增 22 项初批通过，0b6f6b/0；既有主线剧情/阅读/钱包/入口/首次奖励关联 76 项通过，8368/0、9331f4。覆盖三个实际 story stageType、全选定义、锁定拒绝、首通/同收据/新序号重试、并发只发一次、失败后全库回滚、关闭期、新旧阅读、零奖励、普通战前剧情、冷启动及 89 表物理恢复。

票券规则修正后，25 个当前剧情用例及 9 个既有主线剧情用例重新验证，79197/0、42d33c，34 项通过。两项新增检查分别覆盖 etItemId=null/-1 和空字符串/非零但未启用的字段；原票券负例修为物品字段实际启用且费用非零。按当前用例 ID 去重，本阶段 101 个不同检查通过（25 个新增及 76 个关联，其中 9 个在最终复验重合），不与入口/钱包检查简单相加。

真实数据组件 v2 的 5886 进程已完成，bf8611，shell wrapper 明确记录 0；每档 18 个 ASGI 请求，合计 36（30 正常 200、6 预期锁定 400）。代表为：

| 关卡 | 类型 / 表定源石 | 前置现场 |
| --- | --- | --- |
| st_15-01 | MAIN / 1 | 由新存档自然起点、付款解锁后提交；未手工写前置 |
| a003_st01 | ACTIVITY / 1 | 明确标注的隔离 QA 前置 1 行，未实际打过该前置战斗 |
| spst_16-01 | SPECIAL_STORY / 0 | 明确标注的隔离 QA 前置 1 行，未实际打过该前置战斗 |

ACTIVITY 和 SPECIAL_STORY 的实际剧情都有战斗前置，不能把合成空前置夹具推广为新档自然入口。QA 准备写审计，仅供检查剧情事务；它们不是已打通的自然玩法链，也不证明未实现的战斗。每档另有一个独立账号的显式旧阅读夹具，核对解锁增量修复及不补发奖励。两档均核首次/重复源石数、通关与次数、完整增量、定义审计、账户隔离、89 表全行备份恢复及冷收据相同；原与复制的 GameData SHA 保持。新保存没有 BattleSession。

首版真实 API 工具 cab623/1 把 AuditLog 的 created_at 写成 occurred_at，在准备 QA 前置时出错。保留 v1 现场；v2 仅修工具列名并创建新输出目录，服务器模型未为适应工具改变。

## 票券校验反例和纠正

第一次新增 etCost 必须为 0 的保护性校验，其独立负例 48e87a/0 通过；随后真实主线目录扩查 936e67/1 发现 34 个普通 MAIN 剧情的 etCost=-1，造成实际兼容回归。它们原来的 NORMAL/NONE 或 ALL 环境已支持，不能误归因为未知模式。未提交原型和全部失败已保留，07f788 撤回了无条件守卫。早期只读初探对失败的归因已由 v3 报告按实际行更正；测试通过不能代替匹配全量数据校验。

新增有界 REA 会话 74222/0、6d4dc5，33916 GetStageApCost / 190410 get_apCostGroup / 190417 get_styleCost 共 460 字节；status-close、子退出/独立 wrapper=0、artifact 保持，SHA `05799d041c17666c3eaf8b687e6cfc815d46b4702a9d1dd70bb55ba591c3d28f`。结合先前 190429 的赋值以及 StageData 原型绑定：etItemId 在 0x98、etCost 在 0xa0；模型启用位来自 !String.IsNullOrEmpty(etItemId)，只有该位为真时 styleCost 才读 etCost。其无 ET 分支返回 1，不等于普通理智费用；AP 另走 GetStageApCost/apCostGroup。未将这两个显示/资源路径混为同一个成本。

最终分类保留未启用 ET 的 -1，已启用且非零费用则明确不支持；同时校验字段类型与零费用物品引用。最终只读核验 9de938/0：双实际档全部 130 归档和 43 MAIN 剧情均通过完整当前规则，MAIN 的当前源为 34 base / 9 retro。34 个 base 主线的 etCost=-1 且 etItemId=null，130 个归档中 116 条 canPractice=true；这些真实反例都已纳入当前规则和记录。36 个组件 API 的所选归档行均未启用 ET，最后规则不改变这些已验事务路径，未为补记录重跑。

## 玩家体验与证据

本阶段 0 原版输入、Android 命令、管理页面、战斗或新 EXE；所有 QA 和缓存均在本项目内，旧保存/失败/发行/Git 历史保持。Computer Use 既有停止未归还。

本地证据：`retro-story-*.xml`、`retro-story-real-api-20261207-v{1,2}`、`mcp-story-ticket-contract-20261207-v1`、`rea-story-ticket-contract-20261207-v1`、`activity-stage-contract-research-v1/{retro-story-stage-audit-v1,retro-story-stage-audit-v2-failure-reviewed,story-stage-et-review,retro-story-stage-audit-v3}.json`。原始官方表、伪代码、账号保存、运行收据和日志不提交；公开记录只包含自有实现、脱敏事实与未完成范围。

下一保存本批源码并公开匿名恢复，继续归档冻结战斗、退款/首次失败和掉落。完整模式/原版消费/成熟 Windows/离线 Golden/两小时/HarmonyOS仍未交付。

2026-12-07 归档入口/剧情/费用选择source74c02d78d8c31eb8d8cdd410b9ae0fae559ca2c3已公开MIT maine4d01a58e7edcea74a8ac07b3a28871e2986774f/tree4f3637676ec9ed782fe439336a6016537740bc26（父3a91d54）。33上传对象/33新Blob/53新Git对象扫描，每Blob/独立tree/Public-MIT-ref-父实际核对及单次非强推CAS过；1257公开/1063源码/486历史匿名新Root全SHA/Git/双strict fsck/干净恢复。verifier48255已结束/3f3743，工具漏exit但独立shell捕获实际0，原文件保留不补造工具字段。增量2698828字节/SHAe4149e32572e6ef96ee14e529860efa03fd418e2a583308485a838bc0e885ffe，仅需原d40基包；全部旧备份/保存/失败/发行/Git历史保持。两latest旧raw保存后同UTC轮换，旧Windows已验字段保持且contains_current_source=false；GitHub mutations无重试。入口190、剧情101去重228/新特性43（另旧条件1场景拆2），双档入口110+剧情36组件ASGI，真实模式/QA前置/明确501/未完成边界和ET失败纠正均已公开。本回执晚于包，下一实质点自然收录，不递归发布纯回执。完整目标ACTIVE。
