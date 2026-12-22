# 贸易原版接口与房间投影（2026-12-22）

状态：契约核对开始，尚未实现/开放原版贸易路由或解除v3房间投影501。上阶段领域存档源码205eb4a已上传Public MIT main87344f2；本页不把字段研究标成游戏功能通过。完整目标ACTIVE。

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

## 下一实施步骤

1. 使用真实保存投影全部已声明订单、明确普通无技能字段及暂停/满单状态，保留累计与剩余工点、速度/时间取整及result语义的来源与策略边界，未知部分不以万能成功掩盖。
2. 制造投影目前的未来截止时间计算只调用旧制造纯时钟；为v3开放整份用户同步前，需改用包含贸易停工/疲劳边界的联合时钟，再做针对性检查。当前v3投影门控尚在，不宣称已观察到原版错误画面。
3. 接四种订单操作及无人机路由、账号范围收据、同键并发/跨登录重试、全量/增量；管理采用/逐站初始化要有登录、CSRF和审计，不能要求用户手工改数据库。
4. 使用新的隔离副本验证上述协议及重启，原版消费待工具停止状态归还后另验；不重复旧关卡/取消的剿灭。自然初始化、全部技能/特殊订单、最新EXE及完整交付仍未完成。

[贸易存档证据](building-trade-persistence-2026-12-21.md) · [统一账本](project-ledger/README.md)
