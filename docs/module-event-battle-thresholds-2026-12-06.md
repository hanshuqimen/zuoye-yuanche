# 按单场事件阈值累计战斗次数（2026-12-06）

完整后台目标ACTIVE，未交付。起点ea3bdc2工作区干净，上轮c74f030源码公开0c77fb0并匿名恢复1135文件/977源码/467历史，回执已保存。宿主完全访问/never实际生效，全部新增仍限项目内，原版Computer Use的Esc停止未归还，本批0客户端/Android/管理输入。

## 数据与依据

实际a90541b...19表及acbfb7ad...21表各10个EquipmentEventBattleMore：8 SIMPLE,*,fall_down（七阈值2、一阈值3）、1刻刀DEATHDETAIL无人机阈值3、1雷狼龙S空爆retrigger_skill阈值3；除应变目标2外其余9项目标5，当前全根形态。逐项原始目录保存在本地module-event-battle-more-research-v1/matched-task-catalog.json，不提交官方表或原始代码。每一场需独立达阈值，只增加一场；低于阈值的数不能跨战累加，当前成功普通2/3星及初始E2成长/时间准入仍为明确本地政策，官方失败/演习/其他模式资格未证。

REA会话60331实际0/9cc0b8，wrapper25972/child31144、artifact412c0099aef13c3cd16adeea2d22db91a42b76c9d827977ea287bf374f0b33c4，3方法1504字节，公开status/close和输入不变通过。M72310→72314分支，在指定日志标志下用owner/Entity.get_id(65764)与retrigger_skill拼成SIMPLE,{0},{1}，通过LogExtraBattleInfo(66406)加1；不是Character.OnSkillRetriggered本体直接打此日志，也不能用普通技能释放计数代替。M75172和后续技能/增益通知另有Hotfix/虚调用路径，不宣称本批覆盖所有应变控制流。slot0xc0271b0→0xc5fc0a0/tag0xa0008583/17089为格式，0xc07f3e0→0xc61a3d0/tag0xa000fe5f/32559为retrigger_skill，冻结指纹及独立字面读证保存在retrigger-literal-proof.json。沿用此前坠落/死亡生产者REA，不为相同方法重复运行。

## 源码与基础阶段验证（当时）

新增独立module_event_battles规则/准入/事实与只读预检；每个唯一达标战斗保存实际观察数，但progress只加1，满目标后不增加新进度来源。坠落只要求自有编入，死亡/应变另需自身SPAWN部署事实。根应变生产者以Entity.get_id为源，仅当前根形态有依据；合成形态只验证坠落/死亡。保留旧26累计总量与114指定关事件哈希；使用新namespace，不把原总量或单关模型混用，无DDL。

primary after-v2：25过，40669实际0/5143ff，包括高计数只记1、跨战低计数不加、部分冷恢复、2/3星边界和部署差别。边界、代理、材料解锁、回滚、只读坏档、真备份及双版本8隔离档尚在推进，未标完成。下一核规则hash仅10变及具体main_03-08 MAIN/NORMAL/NONE/开放前置；统计、成长/PASS/空掉落均是QA，不证明坠落地形、自然全链或原版消费。

## 失败保留

before-v1五失败（288526实际1）是测试错用开战前快照与仅结算delta比较；保留原测试副本，改为开战后快照。before-v2五失败（b09493实际1）明确为HTTP200但任务0，确认实现缺口。after-v1二十五失败（83806实际1/2e0093）为本轮生成源码时文本锚点误中_kind内部、删除supported/_rule/_values所致，未改变现用保存或发行，失败源保留。按函数边界恢复后Ruff修1处导入且25过，未把此前失败隐藏。原始伪代码、片段、GameData/存档和输出仅本地。


边界135例已实际通过，72977实际0/4f301e；单独覆盖缺失/错误池、畸形计数原子拒绝、并发/语义重试、材料、晚期500全库回滚、九类重签坏档只读拒绝、旧开始不补计、真备份和保存代理阵容。当前合计160新例通过，双表8档与664关联仍在原句柄27893/61829运行，未推断整批完成。一次记录写入使用Windows默认CRLF导致git diff --check失败，随后Ruff0并不代表空白通过（101611）；常规文本已修复为原有LF，历史STATE原始字节继续保留，不为记录重跑测试。


## 本批最终检查与匹配数据复验

10项EquipmentEventBattleMore任务已接入（8坠落/1无人机击败/1技能应变），单场独立达阈值只加1场，低于阈值不跨战累加；独立自有准入/事实、冷恢复/只读预检，无DDL。824当前不同检查有通过证据（160新/664关联、859执行、35历史失败保留）。双匹配数据8隔离档24 ASGI、cold/八85表真恢复及输入SHA通过，956规则仅10变、946不变，含旧26累计总量及114单关事件。REA3方法1504字节核指定应变日志分支和Entity.get_id字面拼接，不代替所有Hotfix/虚调用路径。普通成功通关与初始成长准入为本地政策，统计/成长/PASS/空掉落为QA，坠落地形/自然全链/原版消费和新版EXE未验证，完整交付未完成。

实际终态：72977边界135过/0/4f301e、61829关联664过/0/7f37be、27893数据复验0/d5cc8e。两版本各4新档：薄绿阈值2、可颂阈值3、刻刀无人机阈值3、空爆应变阈值3；单次各记1，保留真实目标5/2，不反复造通关强行完成真实表。main_03-08 MAIN/NORMAL/NONE、前关/前章/开放时间及无预置/补丁/AP保护逐档核对，但坠落事件是QA，不证明该关地形或自然原版消费。24请求均delta/full sync/cold一致，八85表备份恢复/integrity-FK、源/副本20/22输入SHA均通过；956规则仅本批10变、其余946不变。

本地证据module-event-battles-final-summary-20261206.json、module-event-battles-*.xml、module-event-battles-real-api-v1/verification.json；公开摘要不带原始表/代码/存档。常规源码/文档空白已核，历史STATE原字节有Windows CRLF，检查仅对CR-at-EOL做明确允许，不删改历史字节。本批尚未公开及构建新EXE，完整目标仍ACTIVE。


## 公开与匿名完整恢复完成

2026-12-06 单场事件阈值source d87d71f6f54f7b090e6f97ca1db3ca7560785ac2→公开MIT main f905ee3980d03d2101648fa0c7c0f9a0dfeb08e5/tree b63dfd6102779e4de56a93149ce3795f1f24b80d（父0c77fb0）。30上传对象/29新Blob/46新Git对象扫描、独立tree/逐Blob/Public-MIT-ref-父实读及单次非强推expected-SHA更新过。1148公开文件/987源码/469完整历史匿名新项目目录全SHA/Git/双strict fsck/干净恢复，64207实际0/178852。增量2361347字节，SHA 5e9f7c18240eb2d6fee3664c62ce01c873826dac68010dbeddb6a1f4f74c5e18，Git blob 7ea00ed55facad432e0027b5af559a380e77206e，仅需原d40基包。两latest实际恢复后保留旧raw并轮换；旧包/失败/保存/发行/Git历史保持。Node纯FS读、无重置重试，GitHub tree/commit/CAS-ref各一次、无变更重试，正常源码push未尝试，使用授权连接器。ea3bdc2旧回执与本批源码均已收录；本回执晚于包，下个实质点收录，不递归纯回执。

824当前检查和24数据接口保持，不为记录重跑。尚未新构建Windows候选，完整原版/自然前置/离线Golden等仍未交付。
