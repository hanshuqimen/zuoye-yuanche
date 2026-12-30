# 卫戍协议初始玩家状态与局部同步

完整后台目标仍ACTIVE。本阶段在9536efb的LOCAL训练开始/同步/明确放弃上补齐初始玩家状态，使全量同步及原族syncInfo能提供一致的卫戍字段。**正常训练胜负、完成记录、模式解锁与原版消费仍未完成，不能称卫戍已完整可玩。**

## 依据和边界

核对实际导入V077/77.6.0的activity_table两季、既有REA明文类型/字段索引及[公开玩家字段声明](https://github.com/baiqwerdvd/torappu-excel/blob/d342ad83464aa39ab8c6fb76e11f81465a16a343/src/torappu_excel/torappu/player_activity.py)。当前PlayerActAutoChessActivity为11字段；公开新版新增team及永久seasons等字段没有推广到冻结版。AUTOCHESS_SEASON/autochessPerm的线名参考公开声明，当前客户端JsonProperty/getter及实际消费尚未原版确认，不声称已还原所有函数或保护层。

本地策略cn-autochess-initial-local-profile-v1只投影没有已核正常结果的初始状态：两季分别7/9模式，只有来源完整的LOCAL训练在自身开始至赛季结束窗口内可用，其余前置字符串尚未编译，保持未开放。训练完成次数、认证、里程碑和每日进度均为0；策略和永久训练完成映射为空，不添加可能靠键存在性授予资格的零值键。预置训练NPC不等同玩家自有棋子池。

每日目标200认证、奖励300等表中事实不足以证明玩家已累计获得或可以领取，因此未接任务奖励，钱包余额也不作为累计进度。内部v1 QA CLEAR/FAILED和明确主动放弃不转为原版通关。已存v2正常结果及旧profile/通用活动进度没有独立迁移来源时明确拒绝投影和启动，避免把旧进度覆盖成空对象。

## 源码行为

- 新增严格的同版玩家状态DTO及只读领域投影。数字、布尔、时刻和未知字段有边界校验，返回对象与领域输入分离。
- SyncDataAssembler.activities保留原签到/登录/头像分支，再追加activity.AUTOCHESS_SEASON及autochessPerm；不因卫戍目录存在而强制初始化其他活动。
- syncInfo只更新请求赛季和永久初始状态，保留其他活动组与未请求赛季；changed为空、battleInfo为空，不伪造在线地址或多人状态。
- 启动与候选存档恢复预检先执行完整训练历史准入，再检查旧玩家进度；schema仍0089/155表，无新存档列或隐式进度迁移。恢复钩子已接，未执行带文件散列的BackupService恢复。

## 自动检查

33项不同检查全部通过，32项新检查及1项受影响的既有syncInfo检查；33次执行，0失败、错误或跳过。覆盖同版字段、时间窗口、只读和分离对象、QA结果不提升、未知正常结果/旧进度拒绝、账号隔离、局部delta、可选目录缺失及严格类型。

初次Ruff有两项导入排序和两项未用导入，已修正并保留原报告；8个相关Python文件最终静态检查无告警。仅格式化三个本阶段新文件；未重复运行已经通过且未受影响的检查。

## 实际V077数据与完整应用

从上一阶段保留的默认旧QA存档及独立已放弃原族训练存档创建新的本地SQLite副本，不开启新战斗，不修改原件或原QA时钟。

旧存档使用9536efb的原activities方法产生基线，在相同固定时刻切换新方法；除新增的活动组及永久字段外，完整user的类型和值保持，155表在新增投影期间保持。旧v1内部QA结果未转为通关，原先关闭的两季仍关闭。

独立副本中原有的一次ABANDONED保持；训练次数、策略、每日进度与里程碑仍零。完整create_game_app执行两个游戏ASGI请求：account/syncData和activity/autochessSeason/syncInfo均200。全量user与服务视图一致，局部delta只更新请求赛季，保留其他赛季及登录/签到组，155表保持。重新打开Runtime及另一本地SQL副本后，完整user与155表仍一致，两个原始SQL来源保持。

这是服务端完整应用/本地存档核对，**0新增训练、0结算、0原版输入、0原版客户端消费验收、0新EXE**。读取现有GameData时沿用已接受副本入口，没有计算文件SHA、下载校验或执行保护层读取器。

本地证据：.cache/sentry-state-20261230中的clear-state-source-v1.json、clear-state-more-v1.json、state-v1.xml、ruff-v1.json/ruff-v2.json，以及actual-v1/old-full-verified.json、http-verified.json、verification.json。实际数据、SQL、登录资料和原始日志仅本地，不进入公开源码。

## 后续

先保存本阶段自有源码检查点，再继续核对正常训练gameWin/finishRound的同版报文及完成语义，接通真实完成记录和后续准入。普通单人/多人、完整奖励任务和所有其他未完成玩法仍保留完整目标；新EXE、Golden、整机断网、真实两小时、性能/内存及HarmonyOS尚未完成。


## 实际公开检查点

卫戍初始同步源码45d2b38已由[PR #36](https://github.com/hanshuqimen/zuoye-yuanche/pull/36)合入公开main7c65cfe。33不同定向检查/33执行全过、8Python静态无告警，4初始导入问题已修正保留；V077两季7/9模式、完整旧user仅增新字段、2游戏ASGI均200、155表只读/冷启/新本地SQL及两原源保持有据。35项上传/35成功响应、1树及双父合并Git元数据已核；2004自有文件/611源码提交，39051字节历史增量只追加本轮1提交，依赖保留9536efb及其前置历史。0新训练/结算/原版输入/新EXE；正常胜负/完成记录/解锁/奖励/多人及原版消费仍未完成。仅实际上传与Git元数据，无文件SHA/下载校验/下载恢复或强推。

回执目录为.cache/sentry-state-20261230/public-checkpoint-state-v1；本段在合并后登记，随下一实质源码检查点收录，不冒称已存在于本次提交。
