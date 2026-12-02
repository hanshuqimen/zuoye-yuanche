# Windows候选真实游戏服务（2026-12-02）

使用sourcebc2167f/buildc9ef655b候选EXE，在全新`.cache/crisis-20261202/frozen-game-service-v1/data`复制的自有QA存档运行serve。S4/614实际20表、固定1755182228，旧源和发行物保持。未恢复用户Esc停止的Computer Use，没有启动原版客户端、Android或访问管理页面。

## 实际通过范围

17次真实HTTPS（16正常200、1刻意无效会话401），验证本地CA与ak-gs-gf.hypergryph.com SNI，关闭环境代理/认证；均只连接loopback，不使用官方账号或官方认证服务。实际EXE完成本地SDK登录、grant、U8 token、游戏版本门控登录、完整429干员同步、编队换位写入和相同seq首次答复复用、危机信息/合法空历史快照，以及1747字节冻结提示文本读取。

关闭再启动新的EXE进程后，原本地game secret仍有效，429干员与编队一致，重放原seq/body返回完全相同的首次答复；无效本地凭据401。SQLite integrity_check=ok、foreign_key_check为空，battle_sessions/crisis_v2_battles均0；这些是后台接口检查，未产生自然战斗或原版画面通过。

首进程通过专用PTY发送Ctrl+C，两个ASGI应用日志均完成shutdown、两个端口关闭；外层PowerShell工具退出1，未直接保留EXE退出码，不能写成EXE0。冷进程由持有Popen的私有wrapper启动，去除Python路径/环境；同一私有控制台Ctrl+C后直接记录EXE20736退出0，外层PTY仍1。只停止自有控制台任务，未用未知PID或宽泛结束命令。

46源文件SHA保持，发行物1083文件再次完整校验、二进制SHA不变。首次/冷启执行分别是68329与1152；原生输入0。3次sync墙钟样本38.23/59.39/65.06ms仅为小样本，不代表P95、两小时、全部模式或原版消费。

## 证据与后续

本地根`.cache/crisis-20261202/frozen-game-service-v1/`：preparation.json、first-requests/first-verification/first-stop-readback.json、cold-requests/cold-verification/cold-child-completion.json、verification.json与cold-server.log。session-private/reference-private.json只含自有本地QA令牌/答复，始终排除Git；原始数据/日志/证书私钥不发布。

后续在另一个新副本完成了[危机开战、人工结算、战报保存与冷启](windows-crisis-service-2026-12-03.md)。本报告副本保持零战斗。这不是游玩或重打原关，不以人工payload证明原生战斗。完整后台、所有模式、成熟发行/离线Golden/两小时/性能/设备目标保持未完成。
