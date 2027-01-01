# 同步任务前置查询优化与后台恢复

2027-01-01收尾本轮，阶段路径仍为开始时的.cache/sync-performance-20261231。固定官服Android2.7.71/190、V070/V077。采用performance-optimization技能的“先测量、定位热点、修改、同条件复测”流程；本阶段测CPU/SQL，未控制游戏画面或GPU。

## 修改和边界

完整同步测得永久任务前置的缺行查询反复执行。干员、房间、加工分配和CompleteAnyStage协调器本已读取该账号全部永久任务；现在在每次协调内部复用这些当前ORM行，避免逐个SQL补查。空字典也是明确的完整视图，不退回查询；行的账号/任务/周期须匹配。没有把视图放到Context、Session或GameData做跨请求缓存；普通领奖仍使用实时主键读取。现有行的claimed变更立即可见，下次协调重新加载新增/删除记录。

未改任务资格、奖励、GUIDE组独立收据/时间门槛、事务、SQLite写入序列化、客户端字段或0091结构。源码6个Python文件含5业务文件和1新增测试，静态检查通过；14不同新增检查/14执行通过，未重跑旧玩法。重复缺行前置从120次SELECT降到一次整体读取，空/改变/删除/账号隔离、周期、关卡门槛及GUIDE独立组奖励边界有针对性检查。

## 实测和保留失败

两个新V077完整Runtime副本分别为7干员、既有Sandbox预设429干员；未连接原版。首次与热缓存分开记录，旧“约7.428秒”只是旧阶段/不同环境样本，不能继续当本版当前延迟。429干员同进程使用Git中f59edbc的原始前置函数作对照，三个对照/三个优化样本均得到相同完整响应与SQL，SELECT由453降到326。完整游戏ASGI syncData为200，约102ms；冷启一致。v3优化样本之一约369ms，不能因此宣称所有延迟达标。

为追查尖峰，v6交错执行旧/新各10次并记录GC。旧实现中位约114.875ms、范围110.572–396.341ms；优化后中位约92.537ms、范围91.329–98.992ms，完整响应相同且采样期间SQL保持。旧实现cycle2的396ms请求与约283ms第二代GC重合；v3的369ms当时没有GC钩子，不冒称已证明其同一原因。未全局禁用GC或更改阈值。这些是特定存档的本机后台样本，不能证明普通API P95<50ms、全体syncData P95<300ms或两小时稳定。

v6测量完成后，新QA夹具错误要求存在已准备的SUB后继候选，断言失败，0领奖请求。满干员及五项明确关卡门槛夹具不足以证明任务组已开放；实际只有当前GUIDE任务就绪。保留失败、空候选及20次测量，不重跑已过采样。v8改用本版实际可领取的guide_6：刻意在领奖后组装阶段失败409，全SQL回滚；原键重试200、重复同键200、完整delta往返和冷启通过，GUIDE组未被单个任务隐式领取。所有关卡夹具仅在新QA，不是原版通关，也未改用户保存。

加载23表/429干员的独立进程一次暖态WorkingSet约452.72MiB、PrivateUsage约435.63MiB；只是当前加载数据点测，不代表idle<150MB或长期峰值通过。原始SQL/完整用户对象/日志/分析数据只留缓存。

## 实际后台现场

本轮重新检查时，旧78488句柄已不存在、旧控制脚本进程及55426监听均未发现；这是确认停止，非仅观察超时。旧previous-runtime-v1/data的155表经SQLite备份复制到新的resume-runtime-v3/data，列/行一致，旧源保持。新后台打开副本至0091/156表，保留S4、614数据、时钟、证书及本地账号。

后台隐藏启动，无控制台窗口：启动器PID31644、子Python PID29688（以实际本轮创建时间/进程树核对），127.0.0.1:55426由子进程监听，严格TLS health已通过。新connection-only-v3/0001响应为waiting/EMULATOR_NOT_READY、listener_alive=true、ready_once=false、APK_blocks=0；设备未就绪，硬件/版本/APK/路由/双栈离线准入须待worker验证，不能沿用旧57块或主页结论。手动模式保留全部门槛，未启动/停止模拟器或游戏、未输入画面。新后台等待用户手动准备的index1，index0保持。

用户此前手动确认旧QA主页的事实及新QA精确过时分支缺口继续保留。卫戍普通单人消息正文、DIY完整资格、其他全部未完成游戏系统、新EXE和完整Golden/断网/两小时/性能/HarmonyOS目标保持ACTIVE。

## 证据入口

.cache/sync-performance-20261231/validation-summary-v1.json、pytest-prerequisite-v1.xml、ruff-v1.log；baseline-v1及full-roster-baseline-v1/result.json；optimized-v3/result.json；latency-and-claim-v6/latency-samples.json、GC-events.json、failure.json；actual-claims-and-latency-v7.json；actual-claim-v8/result.json。后台复制回执.cache/client-version-20261231/resume-runtime-v3/prepared.json，现场日志console.log及connection-only-v3/0001-status-response.json。只收录自有源码/测试/说明，不上传上述缓存、原版资源、数据库或凭据；不计算文件SHA、不做下载校验/恢复。


任务前置优化源码3ed9718已由[PR45](https://github.com/hanshuqimen/zuoye-yuanche/pull/45)合入公开maincbfa139/treee4c037b；29项上传/29成功响应、1树及双父合并Git元数据已核。2074自有文件/620源码提交，32304字节增量只新增本轮1提交，依赖f59edbc及旧历史。14不同新检查/14执行、6Python静态、429干员完整Runtime SELECT453→326、完整响应/SQL一致及实际领奖回滚/重试/重复/delta/冷启有据；保留夹具失败与GC尖峰，原版/完整P95/长期稳定未完。后台手动模式等待index1；0原版输入/新EXE/文件SHA/下载校验/恢复，完整目标ACTIVE。
