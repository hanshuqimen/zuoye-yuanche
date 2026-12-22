# 当前状态与按需入口

2026-12-22 贸易联合存档验证完成（仅后台范围）：0073新轨迹嵌套旧制造状态，显式采用/逐站初始化、订单/选择/观察游标、交付/删除/策略/批领、库存及共用无人机事务、正常/启动重放已接。54不同检查（40新14相关）通过，57成功/7历史失败，13Python Ruff过。修复启动漏读贸易无人机与畸形定义未受控异常两根因；夹具失败均保留。V077六室四人明确QA、两策略七天各10单，跨v2/v3无人机序列、交付/批领/回滚、137表cold及新本地SQL副本领域视图一致有据。实际v1溢出误预期409而既有400，保留副本后v2只续验剩余步骤，不重做已过交易；源/失败副本及旧行保持。原版投影/路由仍501/未接，HTTP/Android为0；原版收据、防重加速请求及完整user未验。自然初始化/全技能/特殊单/新EXE及完整目标未完ACTIVE；当前待提交上传，旧提交fff16e9/Public7c42dd4。无文件SHA/下载验收，仅本地SQL功能验证。

[贸易存档报告](../building-trade-persistence-2026-12-21.md)；[全部系统摘要](../function-summary-2026-12-22.md)。证据.cache/building-trade-save-20261221/validation-summary-v1.json、actual-save-v2/verification.json及原始失败/检查目录。上一提交上传回执.cache/building-trade-clock-20261221/public-checkpoint-trade-clock-v1，upload-latest仍指fff16e9/7c42dd4，本阶段暂未上传。

下一先保存本阶段自有源码检查点，再接原版贸易投影/路由/账号防重/全量增量；不能把领域防重复交付当成新HTTP加速收据。全技能/自然初始化/其他模式、原版Golden/断网/两小时/性能/HarmonyOS和新EXE未完。仅已准备index1，Esc停止未归还，不操作Android或被阻止页面；不重跑未受影响已过检查。所有新增文件仅项目内，旧存档/失败/发行/Git历史保持。
