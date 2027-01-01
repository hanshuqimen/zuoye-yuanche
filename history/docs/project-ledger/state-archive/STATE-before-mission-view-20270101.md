# 当前状态与按需入口

卫戍DIY请求生产者/实际4槽已研究，完整候选与删除合同仍缺，未启用写入；[独立记录](../sentry-diy-2026-12-31.md)。当前在独立新QA测量完整sync延迟并定位热点，阶段.cache/sync-performance-20261231，不修改用户旧接线/保存或重玩关卡。

完整服务端及最终交付目标 ACTIVE，未完成。冻结官服 Android 2.7.71/190、网络 V070、资源 V077/26-09-22-07-47-20_6c71fa，不使用更高版本接口。[需求](REQUIREMENTS.md) · [全系统范围](../function-summary-current.md)。

本轮新增独立 Socket 帧解析/异步收发组件：两个大端uint32（正文长度、透明消息编号），8字节头；默认普通C#分支字节序有既有REA明文索引及未变换业务体依据。42新增不同检查/42执行、2Python静态、真实回环TCP双向及异常连接隔离通过。没有启用游戏端口、消息正文/编号、匹配成功或场景业务，没有新Runtime/数据库变更/原版/EXE。[当前阶段报告](../sentry-network-2026-12-31.md)。源码已由PR44公开，完整单人/多人仍未完成。

前阶段卫戍部署及初始池已公开：PR42源码0e0b32b部署事务/0091加法迁移，PR43源码f85534b初始OWN/BACK_UP/PRESET投影；3个V077来源可见95/112项，119可见NORMAL计划。前两阶段分别70不同检查/76执行（含5已修正夹具失败）、27不同检查/27执行（5项旧检查重叠）；完整Runtime独立副本/回滚/增量/冷启有据。其他模组仍501，固定备用外观/最低培养是本地兼容策略；DIY/助战/奖励任务及原版消费未验。[单人阶段](../sentry-single-2026-12-31.md) · [模组依据](../sentry-modules-2026-12-31.md)。

本轮协议研究还未取得CommonJoin消息编号/正文写入器依据，原始方法范围未能给出完整普通业务体；停止在缺口，不做保护层处理、不猜包或地址。下一继续同版已明文协议与SoloMatch查询→场景生产者/消费者；不能用4轮LOCAL替代9/15轮普通玩法。详见当前阶段报告及.cache/sentry-network-20261231。

真实运行：会话78488本轮poll仍live；最近实际0004响应waiting/EMULATOR_NOT_READY、ready_once=true、57块、listener_alive=true、game_app_actions=0。保持旧0090/S4/614独立保存与接线，不热更新新0091、不自动重开游戏或调时间。Computer Use因用户Escape保持停止，0新增模型游戏输入。用户手动重开并确认主页的事实保留；当时4e21ea9配旧QA/完整接线通过，无源码回滚。新QA同条件原版/精确“客户端已过时”分支仍未证明，不能先归因新增游戏代码。[版本排查](../client-version-recovery-2026-12-31.md)。

最近公开PR44：f59edbc/mainf9f35b2/tree0749852，25项上传/成功回执及1树/双父Git元数据已核；2068文件/619源码提交。本次晚到发布回执随下一实质源码点收录，旧检查点保持。索引.cache/github-checkpoints/upload-latest.json，阶段回执.cache/sentry-network-20261231/public-checkpoint-frames-v1/publication-result.json。仅上传与Git元数据，不做文件SHA/下载校验/下载恢复。

未受影响的通过检查不重跑，不恢复旧剿灭游玩。完整其他模式、新EXE（旧发行物0042，源码0091）、Golden/整机断网/真实两小时/P95内存/HarmonyOS均未完成。全部新增限本项目，Python先tools/env.ps1；仅index1/0063090c，index0及旧保存/失败/发行/Git历史保留。APK/资源/数据/TLS/双栈离线及8秒Android门槛保持，不读取官方认证/浏览器凭据或绕过被阻止页面。
