# 贸易原版接口与房间投影（2026-12-22）

状态：五条原版URL、贸易房间投影及账号事务/同步已实现，有下述限定检查和V077进程内HTTP证据；原版客户端消费仍未验。本批源码666e4ae已提交，上传回执对应Public main81782b4，完整目标ACTIVE。

## 已核对的依据

沿用已有REA明文索引导出的`.cache/building-trade-20261221/plain-data-contract-v1.json`，本次仅重读所需请求/响应及房间类型，未启动新的受保护方法解码。冻结基线仍V077/77.6.0 Change123576/client2.7.71，已导入三阶段贸易目录和普通两策略；只在明确准备的QA设施上有局部证据，不推广为全部技能、特殊订单或自然初始化。

- deliveryOrder/deleteOrder：slotId为string、orderId为long，响应无字段。
- changeStrategy：slotId为string、strategy为OrderType，响应无字段。现有明文仍不证明全部数值枚举/序列化映射，O_COMPOUND没有可用资格依据。
- accelerateOrder：slotId:string、orderId:long、cost:int，响应result:int；完整官方取值语义仍缺。
- deliveryBatchOrder：slotList为字符串列表，delivered为房间到ItemBundle列表的字典。
- PlayerBuildingTrading有buff/state/lastUpdateTime/strategy/stockLimit/apCost/stock/next/display/presetQueue十字段，没有制造投影的completeWorkTime。不能直接复用带额外字段的制造节点。
- 订单有instId/type/delivery/gain/buff/extraCost/specGoldTag。extraCost是bool；specGoldTag是activated:bool/from:string对象，不能猜成整数。next有order:long/processPoint:double/speed:double/maxPoint:int。BuildingBuffDisplay沿用已明确的baseBuff/buff。

本次通过已授权GitHub连接器只读[独立Java参考的固定版本building.java](https://github.com/loongling/LocalArknights/blob/217e76c1725e293ada213ccd8ccb78ec2fdc8400/src/main/java/com/hypergryph/arknights/game/building.java)，用于接口行为线索，未把第三方代码加入源码。它的next.processPoint用剩余时间乘速度，与本项目核心记录的累计完成工点不同，后续适配需要明确换算并保留原版消费缺口。其accelerateOrder错误分支设置result=1、正常分支未设置该字段，不能据此证明当前官方所有result语义。其display.base与本地明文baseBuff冲突；占位时长/源石订单、从现存库存最大编号生成身份等也不能整体照搬。通用网页检索返回无关同名接口，没有作为游戏规则依据。

本次原始工具事实：cbdef3只读所需类型及现有制造适配；a0e885定位注册点/联合时钟，连接器实际读到固定参考；随后只在工具内存筛取相关方法/字段，未回读发布文件或下载校验。宽范围缓存文件名检索会话46286已收终态e9e8a0/exit0，输出截断不作为类型缺失依据；后续改读已知契约文件，不重搜整个缓存。0新业务检查/HTTP/Android/现用保存/新EXE操作，无文件SHA。

## 实施前步骤（历史）

1. 使用真实保存投影全部已声明订单、明确普通无技能字段及暂停/满单状态，保留累计与剩余工点、速度/时间取整及result语义的来源与策略边界，未知部分不以万能成功掩盖。
2. 制造投影目前的未来截止时间计算只调用旧制造纯时钟；为v3开放整份用户同步前，需改用包含贸易停工/疲劳边界的联合时钟，再做针对性检查。当前v3投影门控尚在，不宣称已观察到原版错误画面。
3. 接四种订单操作及无人机路由、账号范围收据、同键并发/跨登录重试、全量/增量；管理采用/逐站初始化要有登录、CSRF和审计，不能要求用户手工改数据库。
4. 使用新的隔离副本验证上述协议及重启，原版消费待工具停止状态归还后另验；不重复旧关卡/取消的剿灭。自然初始化、全部技能/特殊订单、最新EXE及完整交付仍未完成。

[贸易存档证据](building-trade-persistence-2026-12-21.md) · [统一账本](project-ledger/README.md)


## 源码与兼容策略

新protocol/building_trading.py投影已采用v3账号的实际订单，十房间字段、七订单字段及next四字段均按已有明文类型接；不会把私有选择来源/种子发到游戏端。原版五路由分别接交付、删除、策略、无人机与批领领域事务，账号范围收据由既有Runtime统一提交；严格int64订单身份/整数成本/布尔与浮点拒绝，未声明/不足/已删除/非法批领不写观察、库存或收据。服务入口对非法批领明确409/404，不把用户请求问题报成损坏状态503。所有成功均经过实际业务事务，不使用万能成功。

remaining工点按规则work减去核心累计progress投影，speed在停工时0，普通订单无extraCost、specGoldTag未激活；空且未声明的真实房间只显示O_GOLD，不生成订单。枚举名、state0/1、这些时间/普通tag策略及加速成功ack0均标明原版消费未验。ACK0也符合当前服务器通用响应封装，不能从DTO或独立Java缺省值冒称恢复了官方所有语义。未知复合订单/技能不开放为假成功。

制造未来截止时间在v3上使用包含贸易/心情的联合纯时钟；保留旧v2实现路径。自编20,000工点长配方场景在59,995秒仍运行、59,996秒满仓停止，并跨贸易满单和疲劳，重复同步不预先重抽；这不是官方配方数值或原版画面证据。管理新增显式采用/逐站初始化API，拥有登录/CSRF、int64账号边界、严格启用布尔和事务内审计；账号详情提供贸易来源状态，无需手工改库。普通新账号仍需来源明确的准备，未宣称自然初始化。

## 限定自动检查和失败

45不同检查具通过证据：36新贸易协议/管理/边界检查、9受影响旧投影/制造/无人机检查；46次成功执行，3次历史夹具失败保留。九个Python文件Ruff最终通过。未重跑旧贸易纯时钟/寻访/主线或取消剿灭。

新增覆盖真实stock/next类型与私有状态隔离、五路由及全部delta、跨登录/同键并发只扣一次、异负载冲突、批领实际收益/空批领、未初始化与外账号拒绝、int64未截断、库存不足/溢出/无人机不足、事件故障和管理审计失败全事务回滚、暂停/原版assignChar撤出后的冻结、无中间全量的到期交付、cold及新本地SQL副本完整user/收据。旧501负例按本批新功能改为实际库存只读投影检查，旧提交及历史证据保持。

三次失败均属新自编夹具：最初两次把通用响应result/revision/ts也误当DTO业务字段，完整delta尚未到达，依源码封装修正断言后仅补该项；一次尝试从模块替换实际为闭包的audit，改用AuditLog SQL插入事件故障后验证全事务回滚。没有改通用响应或放宽产品规则来过检查。初始与后续各一次导入排序错误已修正。先前定位admin/schemas.py不存在只属路径检索错误，未当成功能缺失。

证据：.cache/building-trade-wire-20261222/validation-summary-v1.json、八次独立检查summary/results及ruff-final-v1.txt。聚合332388/exit0；原始检查061648、918ab8、af5653、23edfb、64b33e、5cbff9、13bede、253cf8均有实际终态，918ab8混合命令尾部读取不能覆盖summary中pytest exit1。原始诊断仅私有缓存，不输出测试登录字面值。

## 冻结V077真实ASGI

SOURCE为旧贸易领域v2检查的新SQL副本，另建新账号；六室四人/AP/原料是明确QA准备，非自然养成。实际32 ASGI：28游戏（含cold及新本地SQL副本）和4管理，27正常200、3预期409、1预期422、1预期404。管理采用一站/初始化另一站计2审计，v2制造/新贸易/新制造三笔无人机共享序列1/2/3共3架；两策略纯预估七天各10单后，不做中间全量直接交付并验证整份delta，随后策略/删除/批领/空批领和5次缓存重试均有证据。

所有预期拒绝全137表回滚；cold及新的本地SQL副本全部137表、完整user及账号收据一致，源SQL及旧行（除候选全局时钟）保持。缓存旧响应不重新扣发，不把它重用于已前移的客户端影子。field/policy兼容和原版消费边界独立于这些ASGI证据。脚本会话27320已收终态96631e/exit0，首次实际场景通过，目录.cache/building-trade-wire-20261222/actual-wire-v1/verification.json及private输出/逐请求记录保持。没有Android输入或现用存档操作。

## 剩余范围

本阶段消除“贸易路由未接/同步501”的后台缺口，不代表原版游玩已验。原版停止状态未归还，字段消费/策略/图标/计时原生表现仍待独立验收。自然新账号的基建/心情/设施来源、全部基建技能、特殊订单、完整离线链、最新EXE及完整高级模式/Golden/断网/两小时/性能/HarmonyOS仍未完成。下一审计新账号基建初始来源与入口，继续关闭正常使用所需的缺口，而非继续增加QA默认数据。


## 上传回执

贸易原版URL/房间同步源码666e4ae/schema0073已上传Public MIT main81782b4，treee70f8ef/父87344f2；33上传对象/1532自有文件/558开发提交、5251101字节历史包，36新Git对象/25新blob已审查。实际blob/tree/commit/ref及单次非强制CAS回执在.cache/building-trade-wire-20261222/public-checkpoint-trade-wire-v1。五路由/十房间字段真实订单和next、账号范围收据/同键并发/跨登录防重、全量增量已接；v3贸易501解除，制造ETA用联合边界，管理采用/初始化有登录/CSRF/审计。45不同检查（36新9相关）通过/46成功3历史夹具失败、9Python Ruff；V077六室四人明确QA32 ASGI含28游戏4管理、27正常200/5预期拒绝，两策略七天、无中间全量交付delta、3混合无人机/2审计/5缓存重试，全137表拒绝回滚、cold和新本地SQL副本137表完整user/收据一致，源SQL及旧行保持。剩余工点/字符串枚举/停工speed0/普通tag/ack0为明示兼容策略，原版消费未验；0Android。自然初始化/全技能/特殊单/完整离线/新EXE及全部模式最终目标未完ACTIVE，旧EXE0042。无受保护解码/文件SHA/下载验收，仅据上传回执。
