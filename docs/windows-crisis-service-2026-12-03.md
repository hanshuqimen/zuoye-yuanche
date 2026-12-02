# Windows候选危机合约结算与冷启（2026-12-03）

沿用source bc2167fd915bd9994c3a3a74234d76db7cc3321d、build 20261202T110805.430392Z-c9ef655b的候选EXE。在全新项目子目录复制自有QA存档，显式启用原始战报归档；源存档与旧发行物不变。上一阶段[17次真实游戏服务请求](windows-game-service-2026-12-02.md)的副本保持零战斗，本阶段另建副本，不混写证据。

## 实际验证

- 匹配cn-android-2.7.71-crisis-s4-qa，GameData 614abf4eac4598de28f7ac425cd17f91c2c116b750c4d1b493ffc1491895bce6、20表。固定历史时间1755182228对应第四季开放期；永久图crisis_v2_04-01、stage level_crisis_v2_04-01、level Obt/Crisis/V2/level_crisis_v2_04-01，图的startTime/rewardEndTime均为-1，不推广到其他图、季节或当前官方开放状态。
- 16次真实loopback HTTPS，校验本地CA、ak-gs-gf.hypergryph.com SNI与TLS1.3；14正常200、2预期冲突409，后台元数据日志同为16条、未知路由0。未调用管理页面、Android或原版客户端，未连接官方认证。
- 新副本只产生一场人工开战/加密结算：默认模板、无模组、无助战、一名已有干员、空词条、0分/HP3。AES统计与ZIP journal来自自有测试夹具，不是自然游玩，也没有重打原关。
- 首次和不同seq重试的原生结算字段、奖励与ts完全一致；不同seq产生新的框架revision及空playerDataDelta。相同seq则复用完整首次响应，跨冷启也完全相同。没有再次发奖或新增战绩。
- getSnapshot返回该季详情，HP3、六维0分、12队伍槽位，首位正确干员且currentEquip=null，其余11位null。原始journal完全读回，原生结算回执及journal各一条；playableReplay=false，不能称为可播放录像。
- 改HP2的重复结算在首进程、冷进程均以CRISIS_V2_SNAPSHOT_CONFLICT/409拒绝；每次请求前后所有业务表的逻辑摘要完全相同。战斗、危机账号/赛季/地图、库存、原生与journal收据在正常重试/查询/冷启中保持。shop_coin与零战斗源副本一致。
- 两个拥有Popen句柄的wrapper分别直接记录EXE38688、25020实际退出0；专用PTY86049、95014外层因Ctrl+C退出1，两者不混同。每个进程的两个ASGI应用均正常shutdown、无Traceback，两端口52767/52768已关闭。
- 44个源文件SHA保持，源副本仍零战斗；新副本SQLite integrity_check=ok、无外键违规。发行物1083文件全部SHA/成员边界再核通过，EXE SHA仍为485ba1792177afc892f3997a8203146a641754e5eb5156ee665e86bb3b741784，未覆盖旧包。

## 失败与纠正

首次私有检查器实际退出1：它把不同seq的整个响应也要求完全一致，而Runtime.mutate明确为新的命令生成revision和当前增量。实际只有playerDataDelta/revision两个字段有差异，全部原生字段与ts相同。保留原脚本、首次失败、原战斗及数据库；修正后续检查口径，沿用同一已结束战斗继续5次请求，再冷启检查6次，没有重开战斗或修改产品掩盖失败。continuation/cold检查器均实际退出0。读取模型路径的一次定位命令也因旧目录名失败，随后从实际persistence/models.py读取；未产生产品修改。

测试夹具导入时的Starlette TestClient弃用提示保留；这些请求实际使用httpx连接冻结EXE，未运行TestClient。当前证据不证明自然战斗、可播放录像、模组/助战、全季/全模式、两小时、离线Golden或性能P95。完整交付目标保持未完成。

## 本地证据与下一步

根为.cache/crisis-20261202/frozen-crisis-battle-v1/。preparation.json、first-probe-failure.json、first/continuation/cold-requests.json、continuation/cold-verification.json、first-stop-readback.json、first/cold-child-completion.json、verification.json保存真实范围；两份server日志及私有reference/响应只留本地，全部排除Git。当前阶段以verification.json为最终核对，不根据旧PID推断正在运行。

下一按REA及匹配GameData核实并扩展危机合约的模组/助战边界。用户Esc停止的Computer Use不自行恢复；服务接口、冻结代码和数据检查继续，不能以人工payload代替原版验收。
