# 指定击杀关卡模组任务（2026-12-05）

本阶段实现 EquipmentEventStageMore 中已核实的 DEATHDETAIL 子类。匹配的两版本各106条规则，同作用域初始模组基础、ADVANCED且非特殊模组均验证；不把同模板的全部114条写成已完成。7项坠落描述只要求编入，另1项束缚要求上场，8项SIMPLE仍未接其独立生产与资格合同。完整服务端交付目标保持。

## 依据与实现

[前阶段REA](module-death-counter-research-2026-12-05.md)核实类型1计数、死亡来源真实形态ID、任务配置与覆盖后缀、快照extraBattleInfo和加法；KILL_COUNT不能替代。106项描述均要求非助战本人上场，105项通常来源键及1项技能覆盖后缀均保持表中完整字面键，不切割重写、替换演员/敌人或从中文描述生成算法。每版本关卡条件统计为ACTIVITY/NORMAL/NONE34、MAIN/NORMAL/NONE59、MAIN/NORMAL/NORMAL7、SUB/NORMAL/NONE6，不能据此宣称全部关卡当前开放。

新增独立版本化事件准入，开战绑定实际数据、关卡、完整自有编队、保存形态与同作用域成长/时间。初始展示成长/时间仍是已登记的本地政策，不冒称官方任务后台实现。角色页选择与保存编队分开；代理使用已保存回放形态。事件子类只在普通自有编队/代理、非演习中准入，原版演习501、助战拒绝保持。旧开始没有新准入时不追补。

独立不可变BattleEvents，不改旧BattleUsage v1：仅选择准入键，缺失/null与明确空池分开；extraBattleInfoStats不是传输回退。ListDict和对象等价是明确本地codec准入，尚无本阶段原生报文。4096行、键512字符、选中总计100000、整数和重复检查是本地预算；无关键经基础格式核验后丢弃。存储选中事实和哈希，结果哈希继续只含结算事实。语义一致的列表/对象重试成功，选中计数变化409。

本人部署使用主角色ID，任务事件使用完整字面键；星级、阈值与冻结的阶段/形态/时间满足后，目标只置1、记录实际观察数与唯一来源，和理智/奖励/增量同步同一事务。完成后新战斗保留最初来源。已有0042表复用，无DDL。只读预检验证活跃/空准入、所有已存事件收据及正进度来源，重新签哈希不能掩盖语义篡改。普通REST结束原生开始没有事件事实，不补记；后续原生结算拒绝冲突，冷恢复仍可读取这个未知状态。

## 检查与失败记录

本地JUnit导出7阶段596次执行，当前422个不同用例均具通过证据：114新、308关联。历史3次失败、2个setup错误均保留，不能写成一次全套全绿。before-v1两setup错误是自有夹具账号名EventDoctor与登录助手Doctor不一致，修正夹具；before-v2两例实际返回200但任务0，证明待修功能。after-v1两例通过；boundaries-v1 102通过；extra-v1 10通过；related-v1 307通过1失败；precedence-v1最终170通过，33535实际0/1ede48。

关联失败是空事件准入提前检查，改变了旧技能任务的编队损坏错误码。现在仅在空准入时推迟事件池消费，事务中的事件credit、重复分支与启动预检仍完整校验；旧技能错误顺序保持。增加了删除准入条目后HTTP结算503且全库回滚的两例，不以空准入绕过资格。其余252个关联例未受此错误顺序修正影响，沿用该批实际通过证据。

覆盖原/替代形态、技能覆盖后缀、缺失/null/空/不足/错误敌人及形态/普通击杀/错误部署/运行时错池/两星及失败/错误关卡，恶意池原子拒绝；并发唯一、等价重试/变化冲突、不保留无关键、晚期响应500在事件已存在后注入并全库回滚、备份真恢复、18种重签坏档与两活跃空准入、角色页独立、成长/调时冻结、旧开始和普通REST不追补、代理及账号隔离。8项SIMPLE明确未授予进度。

第一次Ruff发现2个导入排序问题，手工修正。该组合shell块末尾git检查退出0，不作为Ruff通过证据；独立Ruff ac8949实际0才是当时通过依据；最终Ruff及git空白400c06实际0。一次apply_patch因多余空hunk拒绝，未改文件，随后纠正。部分聚合读取被截断，改为限量实读，不以截断输出推断验证通过。

## 两套匹配数据接口验证

新项目内隔离副本分别为19/21表，数据hash a90541b4310f3578e370526865ad2a56eef4a579c11fc42000f8233092249d2a、acbfb7ad1496613c75df7f89b0ba5cb3f526e8ca9ad49d7ef7ea4397661f2ed5。与旧f2d39bf比较各956规则，106事件规则改变、850其他规则不变。

近卫阿米娅、main_02-10（MAIN/NORMAL/NONE，无预置、补丁、AP保护）的具体前置由新QA档按表准备，包括前章及形态PASS条件。每版本三条ASGI写接口200：编队、开始、一次自编加密三星结算；任务uniequip_002_amiya2_2达到1/1，累计技能战斗仅1/5。随后解锁409 MODULE_MISSIONS_PENDING，材料不变且未生成高级模组拥有。共6个200、2个正确409，不重复构造五场以制造解锁完成。

每次成功delta与完整sync一致；cold sync一致；两个独立新备份实际恢复后的85张表逐行一致，integrity/FK通过；源与副本20/22文件SHA不变。88309实际0/22edfb，汇总审计567f83实际0。本次后续错误码顺序修正不改变该正常结算路径，未为记录重跑这些接口。

成长、材料、PASS、空掉落与统计均为QA准备；未手写模组任务进度、事件或高级模组拥有。未操作官方/现用存档、原版客户端、Android、浏览器、网络/TLS或EXE，用户Esc后的控制停止保持。原始GameData、计数研究、数据库、备份、所有收据及运行输出仅本地。

## 证据与下一步

.cache/crisis-20261205/module-events-v1/{check-summary,matched-catalog-audit}.json、module-events-*.xml、module-events-real-api-v1/verification.json和verify_module_events_real_api_20261205_v1.py保存可重复步骤。源码尚待本次检查点公开及匿名新项目目录恢复核对，旧公开f2d39bf和发行物保持。

下一研究SIMPLE的具体生产、坠落编入与束缚上场资格；EquipmentEventTotal等累计事件独立推进，不能套用关卡目标1。main_14-20 MAIN/NORMAL/ALL、初始模组自然拥有、完整自然解锁、原版画面与断网Golden/两小时/性能/HarmonyOS及新EXE仍未完成。

## 公开检查点实际恢复

2026-12-05 指定击杀任务源码262200fd478722b9132c6b13bb88e0d392ba02ee已公开到MIT main7e61980a80edf7a664376a7ddea6a8470600c022/treea22b044c52d10771e288f9b552a27f1b4c5f25d1（父3032b79）。31上传对象/35新Blob/55新Git对象扫描；独立Git目录树、每Blob ID及Public-MIT-ref-父实读过，单次create-tree/create-commit/非强推expected-SHA更新，无GitHub变更重试。1112公开文件/960源码/463完整历史匿名新项目目录全SHA/Git/双strict fsck/干净恢复，81048实际0/efb46e；两个latest实际退出0后轮换，34da50实际0，原raw指针保留。source-updates-262200f.bundle 2246417字节，SHA f2addf30cb87372d9e69f95048bc42fe4ce634f8cc718dc6b6260a5e3fa94f80，Git blob e0f529d4347cf705870fa581937dff1c65a46df4，仅需原d40基包，旧包/失败/存档/发行/Git历史保持。Node因闲置重置明确说明首次FS读取未执行，记录完整返回后仅重试纯FS读取一次成功；未重试远程变更。正常源码分支push未尝试，用已授权连接器。包含a627db4回执及ede1c48研究记录；本次公开回执晚于包，下个实质点收录，不递归纯回执发布。

证据根.cache/crisis-20261205/public-checkpoint-262200f-20261205-v1/：prepared、expected-tree、uploaded-031、created-commit（完整响应）、remote-readback、readback-verification、verifier-exec-result、latest-rotation-verification、preparation-events/publication-events，及anonymous-public-clone和restored-development。所有路径仍在项目内；Windows候选字段保持旧版，不含当前源码。本次公开回执由4234cfb本地提交，晚于其源码包，后续实质检查点收录。
