# 含召唤物伤害任务（2026-12-06）

完整后台目标ACTIVE。公开46c12e0→7f2ddab及匿名完整恢复已完成，本批从本地纯回执9b80346继续；旧102求值器/762检查及4实际模式缺口保持，不把目录或纯codec当原版成功。所有新文件Root内，full access/never有效；0原版/Android/管理输入，保留Esc控制边界、保存/发行/失败与Git历史。

## 数据与REA来源

原两版本manifest的固定来源是Kengxxiao/ArknightsGameData a550f5e048bb94e7cdefc6eb97a4091f0c4c7add。先试excel/extra_battlelog_table.json得到404，随后实读该提交gamedata与battle目录取得真实路径[固定伤害日志表](https://github.com/Kengxxiao/ArknightsGameData/blob/a550f5e048bb94e7cdefc6eb97a4091f0c4c7add/zh_CN/gamedata/battle/extra_battlelog_table.json)。69020字节/Git blob7ed94d0cf512fced554fdcc286048f06390bd6d9/SHAa11d0846def169f3d897da5e779f0a1a08dfa23e0ea30e201eea8809e73e225a逐字节核对；连接器fetch git/blob直接返回解码文件而非API blob包装，首次误判后保存全响应并核byte/hash，没有重复网络下载。原始表只在本地，不入Git。

表有12个OUTPUT_DAMAGE_TOTAL来源，分别精确匹配凯尔希/霜华/琳琅诗怀雅/温蒂/维什戴尔/多萝西及各自Token；6条任务目标150000/100000/60000/100000/120000/120000，两实际表逐一相符。sourceMode/敌人/标签/弹体/能力/alias都null。实际琳琅诗怀雅displayTokenDict=None：只核任务actors、角色存在与对应日志配置，不将展示字段当归属硬条件。首次私有审计脚本直接.get(None)失败（Python1，后续只读命令导致shell0），已保留错误并改为记录真实字段类型，非产品失败。

复用29978的66438/39与40731的77545：Filter按type3对每个角色outputDamageTotal进行带符号四舍六入五成双取整为Int32，然后FetchLoggerIds按配置sourceId、GetTaskLogStr按枚举名称/逗号/配置来源（非空alias优先）生成键，LogExtraBattleInfo加到extraBattleInfoStats并经TakeSnapshot进入extraBattleInfo。普通charList仍保留原float，不把两条通道及取整层次混用；官方后台合并/资格算法仍未知。

29142实际0/ed9909，wrapper8524/child28744、artifactcdfaca10594ea76c12d7b9972c53ca215e7e4e3ad9dc91dc7d3ea33ea59b9049，1668字节两候选/公开status-close/输入保持。77546新500字节确认sourceId用System.String.op_Equality（237086/0x8686f44）精确匹配，不按子串猜；77543 OnInit1168字节与10-28已成功65582同body SHA3303a93d984444bccd8e168438d0f9ade901a9f9d617d1fc652d5d4bd6b18db0。开始查询后才在旧生命研究发现它，本次重复保留但不算新唯一方法；没有重开在途会话。原先受保护offset、未执行Hotfix与未知虚调用限制保持。

## 当前源码与检查

独立BattleOutputDamage只接受已选完整OUTPUT_DAMAGE_TOTAL键与有符号Int32，保留unknown/null与empty，允许大于旧100000预算的真实伤害；不从charAdvancedStats、charStats或charList伪造Token。45检查实际1a9fb5/0。可选OutputDamageLogs严格校验当前已证source-only配置、字符引用、重复及6任务覆盖，未知alias/其他选择器拒绝导入；旧数据不强制补表、旧缓存保留。19新目录+22旧目录+45codec共86过（2a0325实际0）。

82701实际0/cc5209：两独立复制导入20/22表，hashd2eb4be8e5482e865ce1660553600a06cd296a3d5cdd4d7100e5037d365961c8及fe97d07bcf6122828617628380748bd5e632f72d59d0700cf8ecafdce26a73a0；旧全部表hash、版本和源20/22输入保持。该记录在Token接线之前，当时956当前规则hash都不变；不能冒称接线后还不变。现用配置/保存未改，后续按实际新源码核只有6新增规则。

结算接线使用独立TOKEN_POLICY/log表hash/两来源键；普通自有根形态+匹配日志数据才准入，旧缺表保持不支持。根float事实与额外整数日志分别hash/重试/保存，各任务只用相应池。含Token数量按被准入日志的有符号和取减少方向、最小0，是明确本地合并政策；成功普通清关/初始成长/时间沿用明确政策，不称官方后台全复刻。复用精确贡献父链和事件标记1，无DDL。26 HTTP/持久化/冲突/回滚检查通过（65780实际0/bb9a26）；未知/错池/外Token/根或Token单独/正负抵消、同总量不同事实409、旧开始不补计、8类重签坏档只读拒绝都有独立夹具。

当前混合池与119旧伤害回归82679、569关联66192在途；尚未实际6项导入数据HTTP或新Windows/原版验收。源码未提交/发布，不把26个QA归纳为6任务完整可用。下一收取终态、用两新数据版本逐项真实参数验证、冷恢复/真备份及旧hash，再保存公开源码检查点。4指定关模式及全部最终验收仍未完成。

## 本地证据入口

.cache/crisis-20261206/module-token-damage-research-v1/含固定目录/表/完整回读、matched-six-task-log-contracts-v2、oninit-repeat-reuse-proof-v1、首失败；mcp-/rea-module-token-damage-db-20261206-v1为REA制品/规范化代码/完成；token-damage-matched-import-v1/verification.json为实际导入，相关JUnit在同阶段.cache。原始资源、制品、认证、数据库与运行日志都不入Git。

## 双池结算与最终源码验证

已接六含Token规则的普通自有根准入，仅在matching extra_battlelog_table存在时启用；没有表的旧数据不补默认、不发进度。每规则存TOKEN_POLICY、canonical日志表hash及两个固定键，和原五族policy/字段严格区分；FACTS普通float和OUTPUT_FACTS signed Int32分别hash与重试，记录原始选定池而非伪造charList合计。Token取准入日志有符号和的减少方向最小0，是明确本地合并政策；客户端逐source取整和后台策略不混称官方全复刻。共用精确贡献父链/标记1，无DDL；源/Token任一单独伤害可被任务计数，正负抵消、不同事实同合计409、缺池/错表/外Token/错形态/失败不计、晚期500回滚及重签坏档只读拒绝有QA。

本批93新不同检查有通过证据（45codec/19目录/27TokenHTTP/1混合/1旧缺表），另119原伤害、569关联、22旧目录及74未改float codec复用，当前合计877不同；不把重复的45次codec执行多算，不重跑未变的74。新pytest0失败，旧13失败保持，初期Ruff2I001+1unused修正。初26过65780/0/bb9a26；120混合与旧伤害82679/0/75fc9c；569关联66192/0/8934a4；材料/旧数据2过dfce6f/0；目录/codec86过2a0325/0。pytest均独立basetemp。

36784实际0/ee0c98：20/22表两新隔离档各6实际任务、42请求、共84 ASGI200/delta-full sync。root目标四分之一后部分cold，再Token剩余量至目标、语义重试只保留2来源、最终cold及两85表真备份逐行/integrity-FK/源与副本SHA通过。956规则仅新6Token变，其余950不变，原102伤害规则保持。main_03-08 MAIN/NORMAL/NONE、具体前关/前章/开放时间核对；成长/信赖/PASS/空掉落/统计全QA，不手写任务进度或高级模组拥有，0原版/Android/管理/新EXE。先前82701是接线前导入记录，不延用其956不变结论。

当前源码尚未提交或公开；旧source46c12e0/main7f2ddab不含本批。准备新实质源码检查点及匿名Root完整恢复。4实际指定关模式及完整交付继续未完，既有来源/失败/资源/保存/发行/Git历史完整保留。


## 本批公开和完整恢复

2026-12-06 Token源码57c6134已公开MIT maina0eebf1556b6d2cfd3897f5f48de2ebbd1e78216/treead4408a275ca6ecc40dd02374e9781a2b692965b（父7f2ddab）。33上传对象/31新Blob/47新Git对象扫描、独立tree/每Blob/仓库Public-MIT-ref-父回读及单次非强推CAS过。1183公开/1013源码/475完整历史匿名新Root目录全SHA/Git/双strict fsck/干净恢复，90558实际0/951b6e。增量2633699字节/SHAb40f5fd0f4e175a4a81c42989c6b48c4c65eabc143114710bb3c435ef4a385a6，仅需原d40基包。两latest先保存原raw后同一时间戳轮换，Windows原字段保持且不含本批；旧包/保存/失败/发行/Git历史保留。Node首次纯FS闲置重置明确未执行，完整返回保存后仅纯FS重读一次；GitHub mutations无重试。本回执晚于包，后续实质点自然收录，不递归发布纯回执。
