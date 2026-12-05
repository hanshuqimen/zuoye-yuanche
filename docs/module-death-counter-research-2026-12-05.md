# 指定敌人任务的计数来源（2026-12-05）

当前职业排除任务f2d39bf已公开完整恢复，回执a627db4。此阶段核清下一类任务的数据来源，尚未增加EquipmentEventStageMore结算或授予新任务进度。原先四请求失败及资源查询失败完整保留，不以新成功覆盖旧失败。

## 实际静态研究

在旧PID514及唯一runtime Java进程已实读缺失后，改为较小冻结制品。五个新REA会话v2至v6均有规范化伪代码并实际退出0、公开status/close及制品SHA不变：16956/d8cf3d（204字节）、40731/60c9aa（1656）、59646/c2f7e7（4144）、54915/8a7925（648）、32108/82626f（240）。共11个不同成功方法、6892个初始化完整字节；不是完整客户端逆向。各方法的单来源、完整指令线性解码及原始三输入指纹检查保持。未知callee无伪造桩，未执行原生ELF或读取Hotfix/玩家对象。

15个静态候选直接分支只用于选点（bf94fb实际0），随后用REA核对重要链：Enemy.FinishMe→ExtraBattleLogDB.FetchLoggerIds→BattleLogger.LogExtraBattleInfoAddCount→BattleStats._FilterBattleInfoStats→GetTaskLogStr→BattleStats.LogExtraBattleInfo。候选图本身不证明执行过这些路径。

## 计数和身份合同

LogExtraBattleInfoCharacterKillCount的真实格式是KILL_COUNT,{0}，只处理普通击杀计数，不能代替DEATHDETAIL。格式和GetTaskLogStr的逗号分隔符经冻结ELF文件映射、指针槽、受验证的managed literal tag及完整metadata变换读取，未按函数名猜测。

任务先按ExtraLogType和任务整数索引累加。GetTaskLogStr按配置生成字符串，非空覆盖后缀优先，否则按来源、来源模式、敌人及其余配置选择器生成；FetchLoggerIds逐项匹配同一配置，标签选择器有独立匹配。字段命名以参数对应和代码操作为依据；原ELF字段offset表仍受保护，不把其大数值或声明顺序直接当布局证据。

完整冻结metadata文件变换后读取默认值，ExtraLogType得到SELECTOR0、DEATHDETAIL1、PROJECTILEBORN2、OUTPUT_DAMAGE_TOTAL3、OUTOUT_ELEMENT_DAMAGE_TOTAL4、OUTOUT_EP_BREAK_CNT5、E_NUM6；不是早先对原保护字节的raw解释。此结果与实际编译分支交叉核对，其他未研究默认值/布局不因此变成已验证。Enemy.FinishMe实际向类型1提交日志。

击杀来源使用Entity.realId：非空tmplId优先，空值回退id。Ghidra误推realId返回void，不能沿用这个原型；冻结metadata声明string，三个getter的同源ARM64指令另核真实尾跳和X0读取（c464c9实际0）。Entity缓存id位于0x148、tmplId位于0x150；这是实体缓存，不能与BattleEntityData的部署id@16/tmplId@32混为同一结构。没有声称所有初始化及Hotfix路径均已追完。

死亡原因默认值与IfReasonIsDeath代码分别核对，2 HP_ZERO、3 FALLDOWN、5 DEADLIKE_WITHDRAW、8 HP_ZERO_WITH_NO_SOURCE进入相关死亡分支，普通REACH_EXIT不进入；不要与enemyStats另一个计数枚举的名称混用。来源模式另取Unit.currentModeIndex并转字符串。

_FilterBattleInfoStats把正的任务索引计数转为任务字符串；类型1走加法，不使用SELECTOR类型0的MAX逻辑。最终字符串计数写入运行时extraBattleInfoStats@0x50，接续既有M66437的快照复制证据，游戏端字段是battleData.stats.extraBattleInfo。新的函数链没有取得原生报文；ListDict列表形状与显式转换器对象形状若均接纳，仍应标为本地codec准入政策。

## 实施要求与边界

后续从匹配GameData的具体关卡/任务/拥有形态与开战快照冻结字面事件键，只消费被该战斗准入的键。部署仍看主角色ID，指定敌人事件按实际字面键含义匹配。缺失/null池不得视作成功，KILL_COUNT、错误形态/敌人/关卡不能串记；重复/并发、旧开战不追补、结算冲突、晚期回滚、冷恢复与只读坏档校验须与现有任务相同。

当前两套数据114个EventStageMore中106 DEATHDETAIL、8 SIMPLE；SIMPLE的具体键仍逐项按匹配数据检查，不从一个事件推出其他事件的资格。目录不代表活动/账号开放。事件事务、持久收据、完整自然解锁、原版画面和断网Golden/两小时/性能/HarmonyOS、新EXE都未在此阶段完成。UI/Android仍由用户Esc停止，active不是归还控制。

本地.cache/crisis-20261205/module-death-research-v1/保存verified-counter-contract、referenced-literals、extra-log-type-decoded-defaults、finish-reason-defaults、getter-instruction-binding及声明；rea-/mcp-template-stage-conditions-20261205-v2至v6保存制品/规范化结果/实际终态。原始代码、页、metadata、常量、GameData与所有保存/收据仅本地，不收入Git。五个会话均实际终态，无新服务或Android输入；旧失败、旧保存、发行与Git历史保持。
