# 贸易站订单与交付（2026-12-21）

状态：基础目录与纯计算核心已实现并有下节验证证据，玩家存档/协议及可玩贸易闭环尚未完成。完整目标保持ACTIVE。制造无人机源码4966491已上传Public MIT mainef7a434；不把该制造功能推广为贸易也已实现。

## 当前实物与匹配基线

仅研究已接受的冻结V077/77.6.0 Change123576/2026-09-17/client2.7.71。当前源码有建造/进驻和TRADING基础心情类型；`protocol/building_state.py`的贸易房间仍是stock空列表、next为None的默认投影，没有实际订单领域服务。研究开始时，本地搜索没有找到生成/交付/策略/删除/订单无人机业务实现，不把空房间投影当作完成。

既有building_data明确三个阶段的orderLimit为6/8/10、orderRarity为1/2/3、orderSpeed为1、basicSpeedBuff为0.01；tradingLaborCostUnit=1、tradingReduceTimeUnit=180、tradingStrategyUnlockLevel=3。阶段参数不提供每笔基础订单的完整耗时、交付、收益、分布，也不能据此推断技能/特殊订单规则。后续需要独立匹配其来源；具体设施等级、策略资格与当前状态分别核对。

## 明文接口与字段

现有明文route_literals确认：

- `building/deliveryOrder`：BuildingTradingDeliveryRequest的slotId:string、orderId:long；响应类型无字段。
- `building/changeStrategy`：BuildingTradingChangeStrategyRequest的slotId:string、strategy:OrderType；响应类型无字段。
- `building/deleteOrder`：BuildingTradingDeleteOrderRequest的slotId:string、orderId:long；响应类型无字段。
- `building/accelerateOrder`：BuildingTradingLaborAccelRequest的slotId:string、orderId:long、cost:int；响应result:int的精确语义仍待核实。
- `building/deliveryBatchOrder`：BuildingDeliveryBatchOrderRequest的slotList:List<string>；响应delivered为房间到ItemBundle列表的字典。

PlayerBuildingTradingOrder有instId:long、type、delivery数组、gain、buff数组、extraCost与specGoldTag；房间有buff/state/lastUpdateTime/strategy/stockLimit/apCost/stock/next/display/presetQueue。next有order:long、processPoint:double、speed:double、maxPoint:int。它们证明字段类型，不证明完整函数体或取值语义。

OrderType明文只有O_COMPOUND/O_GOLD/O_DIAMOND名称和底层int，没有数值/序列化属性证据。匹配描述字典只见O_GOLD/O_DIAMOND，不将O_COMPOUND自动开放为可用策略。全量基建技能、特殊订单触发、当前实际开放资格及原版消费仍未验证，不补默认分布或万能成功响应。

## 下一步

核对匹配基础订单的耗时、交付/收益、策略/等级权重及特别订单来源；再设计不可变订单身份、生成/交付防重、库存扣发和有界离线生成。贸易生成状态须与制造/AP的疲劳/满仓边界联合推进，扩展既有版本时保留旧v1/v2来源和存档，不直接给旧账号补默认订单。贸易无人机必须延续可重放资源账本，不能只改余额。原版输入仍停止，不绕过该状态或管理页面阻止。

证据：`.cache/building-trade-20261221/plain-data-contract-v1.json`及inspect_plain_v1.py（280c6b/exit0）；运行时类型筛选范围较广，原始输出曾截断，后续只读已保存结果的所需类型，不重跑或凭截断补结论。代码定位93d748/exit0。首次rg将Windows通配路径当文件导致os error123（38d09f内），后改用目录和`-g building_*.py`完成搜索；该混合命令最终exit0不能抹去前面的搜索错误。0业务测试/HTTP/Android，无受保护解码、文件SHA或下载验收。


## 基础规则来源与范围修订

[PRTS贸易站](https://prts.wiki/w/%E8%B4%B8%E6%98%93%E7%AB%99)与[PRTS基建数据](https://prts.wiki/w/%E5%9F%BA%E5%BB%BA%E6%95%B0%E6%8D%AE)给出普通赤金2/3/4份换1000/1500/2000龙门币，基础8640/12600/16560秒；源石碎片2份换20合成玉，7200秒。基础赤金等级1分布100/0/0、等级2为60/40/0、等级3为30/50/20。计时开始已确定订单，策略变更作用于下一次开始。这些是独立社区规则，不冒称从building_data或受保护函数获得；更新日期早于冻结V077，但没有原版逐项回读或所有技能证明。目录将来源/规则/概率、具体data身份、阶段和物品引用共同绑定；不把新版本自动当验收通过。

匹配物品/生产链：F_GOLD唯一输出3003 MATERIAL，F_DIAMOND两配方均输出3141 MATERIAL；GOLD唯一4001，DIAMOND_SHD唯一4003。不能将源石碎片替成赤金或将合成玉替成其他资源。[独立Java参考](https://github.com/loongling/LocalArknights/blob/217e76c1725e293ada213ccd8ccb78ec2fdc8400/src/main/java/com/hypergryph/arknights/game/building.java)的makeOneTradingOrder明确把源石订单的需求/报酬标为占位；该数值未采用。没有通过解码受保护方法或读取认证资料获得这些结论。

## 基础目录与纯核心验证

贸易基础目录/纯核心工作区已验：匹配阶段/唯一物品引用和4普通订单、等级概率/策略门槛、开始时确定订单/切策略不改当前单、精确进度/满单停工/不存空闲、独立交付扣发/删除、单笔无人机及规范身份序列已接；GameData准入和Runtime只读目录接入，订单选择需显式整数来源，不能把QA流当自然供给。38不同检查（37新1受影响）通过/38成功0失败、5Python Ruff过；V077四等级策略组合覆盖4普通规则，新目录/core载入与计算前后全137表及原SQL保持，0玩家领域事务/HTTP/Android。基础订单耗时/价格/概率来自PRTS独立版本化规则，非客户端表或官方函数恢复；具体V077物品合成玉4003/DIAMOND_SHD，公开Java参考的源石订单占位不采用。schema0072保持，玩家队列存档/随机来源/AP联合时钟/协议/无人机扣款尚未接。原版/全技能/特殊单/O_COMPOUND/自然初始化/新EXE和完整目标未完ACTIVE；无受保护解码/文件SHA/下载验收。

新核心只接显式0到99选择流；重复零时间观察不重新取值，完成边界若有空位立即确定下一单，满单不提前取下一单。生成身份为房间范围单调int64、缺选择来源拒绝，分段结算与一次结算一致；保存编码只验证结构/唯一分数，不替代未来历史重放。取满、停工、无人/涣散、容量减少、策略切换、独立交付、删除和单笔基础无人机均有自编检查。订单不预扣交付货品；实际余额检查/全事务扣发、批领及账号防重尚在下一领域层，不把纯quote当已发奖。

本批V077只读目录/纯core场景没有新增账号、玩家订单、HTTP或原版输入，所有137表和源SQL保持；四阶段策略组合及4规则证明本批计算，不证明自然供给/原版消费。制造旧检查仅补1个受准入影响的代表，未重复44无人机或其他无影响检查。下一必须建立可重放的选择来源及贸易/制造/AP共同疲劳/满单时钟，再接领域存档与原版接口；旧v1/v2及旧保存保持。


## 基础核心上传回执

贸易基础目录/纯核心源码0c582a2/schema0072已上传Public MIT main2f915bc，treefb3b03f/父ef7a434；27上传对象/1505自有文件/555开发提交、5231051字节历史包，30新Git对象/19新blob审查过。实际blob/tree/commit/ref和单次非强制CAS回执在.cache/building-trade-20261221/public-checkpoint-trade-core-v1；28次blob含1终态Action failed保留后新回执重试成功，local写02会话4977已收exit0，成功对象未重复发，提交/ref各1次。4普通规则/匹配阶段物品、等级概率/策略保持当前单、精确进度/满单停工/独立交付quote/删除/单笔基础无人机及规范身份已接，GameData准入与Runtime目录有据。38不同检查（37新1相关）通过/38成功0失败、5Python Ruff过；V077四等级策略组合覆盖4规则，载入/纯core前后137表和源SQL全保持。0玩家领域事务/HTTP/Android，选择仍为显式QA流；玩家存档/自然随机来源/联合AP时钟/库存与无人机事务/协议尚未接，不是可玩贸易闭环。普通价格/时间/权重为PRTS独立规则，不称官方函数恢复；原版/全技能/特殊单/O_COMPOUND/自然初始化/新EXE和完整目标未完ACTIVE。无受保护解码/文件SHA/下载验收，只据上传回执，不冒称下载恢复。


后续[联合时钟](building-trade-clock-2026-12-21.md)已接本地可重放选择和共同疲劳/满单纯结算，56不同检查及V077两策略有据；本页早期显式整数QA流的限制已在纯计算来源层推进，但玩家存档、自然采用、事务/协议仍未接。
