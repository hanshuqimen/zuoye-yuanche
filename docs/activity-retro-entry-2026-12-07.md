# 归档入口、关卡资格与未游玩状态

在已公开恢复的[钱包源码 3452d71](activity-retro-wallet-2026-12-07.md)后继续。当前已按所选定义统一归档所有权及开放检查，并在解锁后投影满足前置的未游玩关卡。归档战斗与奖励补领仍未实现；原版客户端、管理页面和新版 EXE 未验。

## 冻结客户端与实际表依据

本阶段两个离线 REA 会话均完成 status、close、子进程退出和容器保持，未访问 Android、Hotfix 运行对象或认证数据。

| 会话 | 方法及有界字节 | 实际结果 |
| --- | --- | --- |
| v1 | 33904 TryGetAvailStage / 33982 CheckIfStageUnlocked / 190429 SetGameData，共 3140 | 64225/0、f9f541；artifact SHA `b062d73aa330281a102ea4038336b9d6acb2877cd51f0bda34cdc3a8c38dbfbe` |
| v2 | 33903 CheckIfPlayerStageAvail / 33976 TryGetStageWrapper / 190441 GetStageMeta，共 752 | 17512/0、98e317；artifact SHA `6d901873f727a72821fbf3d2b8876939e52457e9db2d3a25187adbd3c7c1135d` |

33982 按当前时间取得 StageDataWrapper；归档分支先通过所选 zone 查 RetroDB，再查玩家对应 block.locked，只有找到且未锁才进入玩家关卡可用判断。33903 查 dungeon.mainlineBannedStages，再对 dungeon.stages 做 ContainsKey；33904 在同一禁用检查后 TryGetValue。对应泛型 MethodSpec 239253、263676、239213 及 Singleton<RetroDB> 的 269555 已单独绑定，非仅按函数名推测。

全局槽先指向 unresolved token，再取 usage/index。最初直接把槽字当 token 的只读初探得到 usage=0，是少了一层间接寻址；v1 保留，v2/v3 已更正并核对方法实例和字段类型，不能把该初探用作“无引用”证据。StageViewModel 部分保护元数据偏移未解，未直接用于规则。

33976 转发到已核 33977 选择器。190429 构造显示模型及掉落模型，190441 处理其及时掉落元数据；两者没有证明 noCostCnt 的服务端增减。之前 19 个 PlayerStage 类型参数候选也不是完整字段交叉引用，首次失败保护仍待证据。

两个实际同版本 21/23 表档 SHA `755d4366fce2c14ef848b5a27555096ecb5a96217d1b4997554936a6ce16b9b8` / `93031bf334423678e94575e837c8f8fdfb0174b96eba68de520542c01aa1a749`：本次固定时刻 1796601600 的 1466 个归档定义均实际选到 retro_table，包含 MAIN、SUB、ACTIVITY、SPECIAL_STORY。按 difficulty、storyOnly、保护次数再分为 9 个表形状组，其中 713 条普通 ACTIVITY 的 apProtectTimes=1，不能由一个空槽或无保护关推广全部活动。

## 修改

`StageAccess` 在单个动作或快照中统一执行当前定义选择、归档开放及绑定账户所有权检查。对 MAIN/SUB 等名称相同的模式也检查所选 source；旧的 StageProgress.unlocked 不再绕过归档区块。只读视图缺可选归档数据时不投影虚假的可用关，实际请求仍明确返回缺数据或未开放错误。

`battle.unlocked` 按完整所选定义检查关卡前置和章节时间；SyncData 使用同一资格生成未游玩 state=0 条目，读取不创建开始/通关记录。跨日刷新使用先前持有时间计算旧视图，使新开放关卡的增量能够出现。现有历史通关记录保留，入口资格仍单独检查。

归档所有权在单个快照内读取一次，随后 retro 分支独立读取一次，不对每个关卡查询。缓存只活在该动作/快照，不跨写入或事务复用。

两种普通开战路径均在扣费、恢复旧战斗或生成收据前检查所选源。已解锁归档暂明确返回 RETRO_BATTLE_UNSUPPORTED，未解锁返回 RETRO_STAGE_LOCKED；不能把旧原活动的退款和保护流程误用于 MAIN/SUB 归档，也不能靠发送 isRetro=false 绕过。

## 检查与保留的失败

18 个新增检查通过：14 项 be23d5/0，新增日历/活动开点 4 项 d95ab1/0；覆盖三种主要 stageType、精确源、所选前置、旧 unlocked 位、开放时间、缺数据、两个开战路径、原子拒绝、增量和批量查询。

关联初批 40125/1、071513：170 项通过，1 项失败。旧条件测试在首次查找冻结定义后，把同一版本的 completeState 从 PASS 改成 COMPLETE，期待缓存定义也改变；改为两个独立静态参数场景，099d66/0、2 项通过。保留原失败，不为通过测试改为读取可变旧行或删除 COMPLETE/三星断言。本阶段当前共 190 个不同通过用例（18 新增、170 初批已过、替换旧测试的 2 场景），不与钱包阶段 249 项重复相加。未受影响的旧目录家族检查不重跑。

## 两个实际表档的完整归档解锁流程

89593/0、51ed1b；每档新建 Vanilla 保存，通过 21 次正常按周登录领取补充币，逐个调用全部 44 个区块解锁，没有直接修改币或领取记录。每次应用完整响应增量，并核对余额及区块。另用 MAIN/SUB/ACTIVITY 三个锁定代表和 8 类归档模式代表，发送 isRetro=false 检查拒绝前后整个数据库不变。

两档合计 **110 个 API 请求：88 个解锁 200、6 个预期未解锁 409、16 个预期尚未适配战斗 501**。这 501 是明确保留的功能缺口，不列为正常游戏流程通过。每档全解锁后投影 47 个符合前置的未游玩归档关，全部 state=0；StageProgress 和 BattleSession 仍为空。完整快照只有两次区块读取；两次实际备份、89 表逐行恢复和冷启动均相同，原与复制的 GameData SHA 保持。

本地证据：`activity-stage-contract-research-v1/{archive-entry-data-audit-v1,entry-player-membership-bindings-v3}.json`，`mcp-retro-entry-contract-20261207-v{1,2}`、`rea-retro-entry-contract-20261207-v{1,2}`；`retro-entry-*.xml`；`retro-entry-real-api-20261207-v1/{verification,wrapper-exit}.json`。原始客户端代码页、伪代码、资源及 QA 保存不提交。

## 玩家体验与后续

0 新原版输入、Android/管理操作、战斗或 EXE。旧保存、失败、资源、发行和 Git 历史保持；Computer Use 的既有停止未归还。没有重复游玩关卡，未恢复剿灭。

归档入口与钱包已接源码/隔离 API；尚不能称所有活动可玩。下一接零理智剧情关的精确触发和通关奖励，再完成实际冻结战斗定义/退款、首次失败计数、演习/掉落及原版消费；奖励补领、完整模式、成熟 Windows、离线 Golden/两小时/HarmonyOS仍未交付，完整目标 ACTIVE。
