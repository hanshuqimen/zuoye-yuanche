# 主线笔记本过期许可证与常驻奖励

本次修复 EP12 后勤特别许可证过期后，常驻笔记本奖励仍被整包拒绝的问题。具体过滤范围为 `main_12` 的 `Logistics_Special_Permit`。两份已验冻结数据在当前 QA 时间均已超过有效期，只移除许可证，保留同包的干员、信物和养成素材。此次实际领取了原先受阻的五包，其中包括摩根。

用户于 2026-12-12 恢复兼容原版客户端的本地服务端开发，要求优先未完成玩法并使用 REA 依据，不重复已过且未受影响的检查。完整目标保持。此前模型将兼容开发整体排除的表述过宽，本次已纠正。

## 规则依据

匹配版本仍为 v077/rel77.0、Change 123576、77.6.0，21/23 表档的既有身份只读引用。`stage_table.overrideDropInfo.Logistics_Special_Permit` 明确记录 `itemId`、`zoneRange=main_12`、`startTs=1680753600`、`endTs=1681934399`。对应物品类型为 `LIMITED_BUFF`。没有将其他限时物品或其他章节套用此规则。

[官网 EP12 公告](https://ak.hypergryph.com/news/2023033313.html)说明许可证仅在 2023-04-06 16:00 至 04-20 03:59 获得，到期失效，部分笔记本记录另有指定任务。该说明与当前导入表的活动时间一致。

本轮使用先前 REA 恢复的 regular 代码变换，新增有界候选方法解读。两个 APK 成员与既有缓存直接字节比较相等，四份既有独立捕获代码页与本次候选页相等。没有启动会计算文件 SHA 的旧 REA/Ghidra 导入入口，也未进行新的运行时或热修复验证。

- M191838 `ZoneRewardBuffViewModel.LoadData` 读取匹配活动的起止时间。当前时间大于结束时间时 `isValid=false`，起止边界内有效。
- M192083 `Main12ZoneRecordPlugin.GetOutdateItemIdList` 在模型无效时把对应 `itemId` 加入待过滤清单。
- M191824 `_ProcessRewardItem` 复制记录奖励，排除插件清单中的物品。其余奖励仍保留。
- M191839 读取 `PlayerLimitedDropBuff.inventory` 与 `dailyUsage`。这些字段有助于后续在有效期内实现许可证库存和使用次数，未据此冒称已完成其消耗与三倍掉落。

私有方法片段与验证结果在 `.cache/crisis-20261212/notebook-permit-callers-bytes-v1/`、`v2/`。工具退出分别为 `7b7073/0`、`178298/0`，各包装退出 0。代码片段、官方表、客户端与存档均未加入公开源码。

## 实现与存档兼容

GameData 在加载笔记本目录时核对已知许可证的物品标识、章节、整数起止时间及先后顺序。缺少该窗口时保持拒绝相关限时奖励，类型、章节或数据错误不会被当成过期物品丢弃。有效期内和截止秒仍保留未支持响应，结束后的下一秒起才应用过滤。章节和具体关卡开放条件继续独立校验。

新领取记录仅在发生过滤时使用 `mainline-record-expired-permit-v2`，保存领取时间及实际发放清单。启动和同步按原领取时间重新验证，服务器时间回拨不会更改旧记录的解释。原 `mainline-record-presence-v1` 记录继续按原规则校验，不重写已经领取的 65 项。现有 0044 表结构足够保存此信息，本次没有新迁移。

整批请求先验证所有关卡、资格、奖励与窗口，再统一提交。原幂等收据保留原响应，新序号只领取未领取项。干员、家具、头像或后续物品失败时，全笔领取记录和所有权一起回滚。固定领取标记 1、头像空来源及新序号空奖励仍是此前明确记录的本地策略。客户端过滤证明支持本次规则，没有官方服务端报文证明每个错误响应和历史补偿细节。

## 实际验证

18 项新增检查覆盖截止秒、结束后下一秒、有效期前/内拒绝、时间回拨后的冷启动与原收据、常驻奖励类型及数量、物品不入永久库存、整包溢出回滚、错误窗口/其他物品/其他章节、篡改领取时间/实发清单/策略的只读准入拒绝。`187a37` 工具与包装退出 0。受修改影响的原笔记本 32 项通过，`1c64d7/0`。四个修改 Python 文件 Ruff 通过，`502039/0`。既有 39 项已验数据加载、旧战斗与已通过原生内容没有重跑。检查共用 Starlette/httpx 弃用提示，未进行无关依赖升级。

两份实表验证均从上阶段 65 项已领的独立 QA 快照新复制开始，仅领取 `main_12-03`、`main_12-06`、`main_12-11`、`main_12-15`、`main_12-18` 五包。实际物品类型/数量与过滤后的匹配表完全相等，各新得摩根一名，未新增头像或许可证库存。原 65 条领取记录不变，总计 70 条。资格沿用先前人工写入的两星/一次通关 QA，不冒称自然战斗资格。

每档五个 ASGI 请求，共十个，覆盖新增奖励、新序号空结果、暗探任务继续拒绝、其他账号无通关拒绝及冷启动原正向收据。全量与增量一致，关卡、理智、头像保持不变。91 表 SQL 快照在新的完整 Runtime 中恢复，所有行相等。原快照、源目录、独立参考和新加载目录的字节保持。会话 `63021` 最终 `3683e8` 工具与包装退出 0，证明在 `.cache/crisis-20261212/expired-notebook-runtime-v1/verification.json`。文件和整表 SHA 拦截保持。

## 失败与未完成

首次新增夹具直接读取基础关卡缺省的 `zoneId`，出现 3 失败/15 错误，`b0b1b9/1`。修正为仅迁移带对应章节标识的 QA 关卡，产品校验保持，再运行得到 18 通过。首次源码补丁因 repository 实际调用为 `self.stages` 而原子拒绝，没有部分应用，核对后修正。辅助路径搜索有 Windows 通配路径错误、猜错模块位置及一次范围过大的缓存搜索中止，均未当作产品故障。

还剩 `tough_12-06`、`tough_12-11`、`tough_12-18` 三项暗探附加任务。实际 `ZoneRecordMissionData` 要求三星及特定 `reachExit` 敌人事件，不能用普通通关代替。`extra_battlelog_table` 没有直接提供该事件的现成键，须继续核对战斗日志写入者和消费者。有效期内许可证库存/每天次数/消耗/固定三倍掉落、缓存补领、EASY 首次数量及其他完整列举玩法仍未完成。

本轮零新原生操作、战斗、管理页面、现用存档或认证访问，零新 EXE。旧 Windows 发行仍不包含此次修复。没有重算文件 SHA，没有把局部测试或 HTTP 200 当成系统完整。源码公开回读和新恢复完成后另行追加实际回执。

## 2026-12-12 公开回读及暗探来源续记

源码 `fdc5d318407c30160a533a98fcb353d15b6d0d77` 已公开为 [8ef861496fb15dc73b14c43c6ee0fc07dd292467](https://github.com/hanshuqimen/zuoye-yuanche/commit/8ef861496fb15dc73b14c43c6ee0fc07dd292467)，树 `304bb9a2bf4672e2f891bed5b8f7398d61da7f7b`，父 `9bae18a2ad73b1ba711f5921f8434799d44ceeea`。一次非强制 CAS，26 文件上传、27 文件逐字节回读含原 d40 基包，1333 公共文件条目核对旧树继承和新对象。新项目内目录恢复 1115 源码文件、498 条完整提交，文件字节、完整树/历史和干净工作区一致。完整增量包 `history/source-updates-fdc5d31.bundle` 为 2968080 字节，配原 `history/source-history-d40aee9.bundle` 恢复。

新 24 blob/40 对象检查未发现禁止路径或凭据标记。没有重新下载全部未变公共字节，没有新增文件 SHA、严格 fsck 或匿名下载证明。恢复 be8cc9、指针更新 4b318e 工具与包装均退出 0。两 latest 一致，保留 33 个旧 Windows 字段和指针原字节。权威证明 `.cache/crisis-20261212/public-checkpoint-fdc5d31-v1/readback-verification-bytes-v1.json`，新恢复目录同级 `restored-development-bytes-v1/`，原指针在 `pointers-before-expired-permits-v1/`。本段晚于公开包，保留为后续检查点的本地回执。

暗探事件的候选代码已从普通 GameMode/Enemy 出口路径跟进到 BattleLogger.OnEnemyFinish，继续检查 TakeSnapShot 的 enemyStats 复制。M75663/81292 及 M66415/66437 的新有界解读在 `.cache/crisis-20261212/notebook-mission-callers-bytes-v1`、`v2`，工具分别 5131d4/0、1ff555/0，包装均 0。M66415 对完成原因分支后向 runtime BattleStats +0x20 的 EnemyStatKey 计数池累加；M66437 将 +0x20 复制到快照 +0x20。既有[危机合约计数记录](crisis-comment-counters-2026-11-21.md)已有加载偏移和 StringEnumConverter 依据，当前解析器 `protocol/crisis_v2_counters.py` 读取 `enemyStats` 的 enemyId/counterType/isInvalidKilled。接下来应复用或抽取该格式，分别核对真实 REACH_EXIT 与 DEADLIKE_REACH_EXIT、三星、具体磨难关卡和任务的绑定及事务，不再搜索 extraBattleInfo 的臆造键。元数据中的 1684300xxx 保护值没有被解释成真实字段偏移。此阶段尚未增加任务资格或路由响应。
