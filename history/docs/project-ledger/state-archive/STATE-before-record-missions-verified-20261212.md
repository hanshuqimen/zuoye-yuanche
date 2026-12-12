# 当前状态与按需入口

当前正在实现主线笔记本三项附加任务，尚未提交或公开。新目录解析具体 TOUGH 关卡的 reachExit 条件；开战冻结任务，原生结算读取敌人计数，三星+真正 REACH_EXIT 才落独立完成记录，迁移为 0045_mainline_record_missions。已接 additionalMission 与领奖资格，旧战斗不补造事件。35 新检查通过、10 修改 Python 文件 Ruff 通过，两个旧笔记本检查文件的 50 项受影响回归已通过。首次新夹具缺 mode/sources、其次缺 favor_table 的失败保留，未放松产品校验。下一仅用两份已验数据的 70 领取 QA 快照补三项具体任务，验证接口/事务/恢复后更新记录和公开回滚点。当前代码仍未原版验收或新 EXE。

用户于 2026-12-12 恢复完整原版客户端本地后台目标，ACTIVE，尚未完整交付。full access/network/never 有效，已授权非破坏性操作无需逐项确认。所有新增文件仅限本项目，禁止新算文件 SHA，Python 先 tools/env.ps1 并使用 .venv，各 pytest 新目录。旧存档/失败/发行/Git 历史保留，原生旧 Esc 停止未归还。

当前完成[过期许可证修复](../mainline-expired-permits-2026-12-12.md)。先前 REA 恢复变换新增 M191838/192083/191824 有界解读，匹配 EP12 活动窗口已结束，客户端会移除过期后勤许可证。服务端按具体物品/章节/窗口过滤，保留常驻奖励。新实发记录采用 expired-permit-v2，按领取时间验证，原 v1 不变，无新迁移。

18 新检查与 32 受影响笔记本回归通过，4 文件 Ruff 通过。两个既有 65 领取的 QA 快照仅各新增五包及摩根，总计 70/73，原 65 不重发。共 10 ASGI、全量增量一致、冷原收据与各 91 表完整 Runtime SQL 恢复相等；新资格仍来自既有人工 QA，0 新战斗/原生/EXE。首轮夹具缺 zoneId 的 3 失败/15 错误保留。证据 .cache/crisis-20261212/expired-notebook-runtime-v1/verification.json，最终工具/包装退出 0。

源码 fdc5d31 已公开为 [Public MIT main 8ef8614](https://github.com/hanshuqimen/zuoye-yuanche/commit/8ef861496fb15dc73b14c43c6ee0fc07dd292467)。26 更新文件+原基包共 27 文件直接回读，1333 远程文件条目与旧树继承/新对象相符。新项目内恢复 1115 源码文件/498 完整提交，字节/树/历史/干净工作区相等。恢复 be8cc9/0、指针 4b318e/0，两个 latest 一致，33 旧 Windows 字段保留。证明 .cache/crisis-20261212/public-checkpoint-fdc5d31-v1/readback-verification-bytes-v1.json。本次晚到回执和后续研究仅本地，不循环发布纯回执。

剩余三项暗探任务必须来自三星及指定 reachExit 敌人事件，事件生产者合同待解。活动内许可证、缓存补领、EASY 数量、含后续业务 Windows 和全部列举模式仍有未完成范围。暗探来源研究已定位 BattleLogger.OnEnemyFinish 写入 enemyStats 以及 TakeSnapShot 原样复制至请求统计，现有危机合约解析器也已有同一 EnemyStatKey 格式依据。下一接独立任务条件、会话绑定、持久化和同步，仍不能把普通三星或 extraBattleInfo 假键当成资格。已验副本与 431 规则、pry 103 组/291 定义沿用既有报告，不重跑未受影响的旧关或取消的剿灭。

旧 Windows 仍 dist/releases/20261206T100445.800684Z-cacf8679，业务 5e1a05b/schema0042。旧状态原字节在 state-archive/STATE-before-expired-permit-public-receipt-20261212.md，完整既有依据由该归档及 INDEX 定位。
