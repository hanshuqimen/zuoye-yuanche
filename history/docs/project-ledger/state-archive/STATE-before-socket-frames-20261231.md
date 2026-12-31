# 当前状态与按需入口

本次goal续行核对f85534b/PR43已存在源码与上传回执，上一turn分类为progress（两次源码实现、独立Runtime证据及公开合并），非状态重述。会话78488本轮实际poll仍live，保持现场；继续冻结SINGLE场景/SocketNetwork声明，不重跑已过玩法或改变游戏/时钟。新阶段.cache/sentry-network-20261231，完整目标ACTIVE。

当前继续普通SINGLE场景/网络生产者与消费者的静态复核；其他模组限制尚有缺口，维持501。最新实现/公开点仍PR43 f85534b；本段新研究和发布回执尚未包含在该源码检查点内。

完整服务端与最终交付目标ACTIVE，未完成。冻结官服Android2.7.71/190、网络V070、资源V077/26-09-22-07-47-20_6c71fa；不升级客户端或采用更高版本接口。[需求](REQUIREMENTS.md) · [全系统范围](../function-summary-current.md)。

当前源码在PR42部署保存上新增可见初始OWN/BACK_UP/PRESET投影：同版第一季95项、第二季112项；不发永久角色/装备，默认皮肤/最低培养属明确本地策略。27不同定向检查（22新/5受影响旧）/27执行、6Python静态及完整Runtime旧配置/只读初始投影/新QA获得角色转OWN/2游戏ASGI/完整delta/冷启有据。源码0091/156表不变，初始池补充已由PR43公开；DIY/助战、其他模组、普通单人/多人、奖励任务和原版消费仍未完成。[阶段报告](../sentry-single-2026-12-31.md)。

70不同检查最终通过（33新/37受影响旧）、76执行含5已修正夹具/预期失败，12Python最终静态通过。3个V077来源各119可见NORMAL计划通过，旧训练身份保持；完整Runtime独立副本155→156表、4游戏ASGI（3正常200/1刻意409）、两次完整delta、晚回滚/原键重试/重复SQL稳定/冷启与原源SQL保持有据。没有原版游玩或新EXE，不把后台检查当全模式完成。

真实运行：手动接线服务会话78488的0004新响应是waiting/EMULATOR_NOT_READY，ready_once=true、57块、listener_alive=true、game_app_actions=0。该进程仍保留先前0090代码和旧S4/614独立保存，未热更新本次0091；不凭旧connected标记断言模拟器当前可用，也不自动重启游戏、调整时钟或重接存档。Computer Use因用户Escape保持停止，0新增模型游戏输入。

用户此前手动重开已确认进入主页；当时当前4e21ea9源码配旧QA与完整接线通过，未做源码回滚。新QA后台7真实TLS通过，但同条件原版/精确“客户端已过时”分支仍未证明，不能先归因新增游戏代码。[版本排查](../client-version-recovery-2026-12-31.md)。

最近公开：初始池源码f85534b，PR43 main913d27d/tree035db5b；26项成功上传/1树及双父Git元数据已核（仅上传回执，非下载恢复）。PR42及更早历史保持。阶段.cache/sentry-single-20261231/validation-summary-v1.json，既有上传索引.cache/github-checkpoints/upload-latest.json。仅上传及Git元数据，不做文件SHA/下载校验/下载恢复。

下一：PR43检查点已保存，优先核SoloMatch query到场景启动及SocketNetwork的同版协议，再接真实SINGLE；模组/DIY/助战缺口继续保留；不能返回虚构匹配地址或用4轮LOCAL替代9/15轮普通模式。已过且未受影响检查不重复、不恢复旧剿灭游玩。完整其他模式、新EXE（旧EXE0042）、Golden/整机断网/真实两小时/P95内存/HarmonyOS均保持未完成。

仅项目目录新增，Python先tools/env.ps1；仅index1/0063090c，index0及旧保存/失败/发行/Git历史保持。APK/资源/数据/TLS/双栈离线及8秒Android门槛保持，不读取官方认证/浏览器凭据或绕过被阻止页面。

实际回执.cache/sentry-single-20261231/public-checkpoint-pool-v1/publication-result.json；本段及晚到发布记录随下一实质源码点收录，不递归制造纯回执提交。

本阶段证据.cache/sentry-single-20261231/initial-validation-summary-v1.json及actual-initial-v1/result.json；PR42阶段70检查与本阶段27检查分别统计，有5项受影响旧检查重叠，不简单相加。

最新回执.cache/sentry-single-20261231/public-checkpoint-initial-v1/publication-result.json与.cache/github-checkpoints/upload-latest.json；晚到发布记录随下一实质源码点收录。

2026-12-31模组资格复核：默认C#分支使用棋子固定equipLevel构造临时装备信息，并比较showEvolvePhase/showLevel；89角色239索引含14特殊，只是候选。GetShopCharLimitEquipStr原始范围没有完整业务解码，未尝试保护层处理或据名猜规则；其他模组维持501，没有新增资格源码。[模组记录](../sentry-modules-2026-12-31.md)，证据.cache/sentry-modules-20261231。

2026-12-31普通启动复核：6个未变换业务入口（StartBattle/_StartBattle/_DoBattleStart/GetSceneParam/_IsMultiServiceMode/GetValidServiceTeamInfo）有界连续反汇编；_IsMultiServiceMode默认体对整数1/2为真，_DoBattleStart该支选StartMultiBattleServiceConfig/MultiBattleFinishServiceConfig，另一支选训练配置。清晰索引没有枚举常量表，枚举字段offset有异常大值，不能把该offset或字段顺序当取值。SINGLE完整场景与网络生产者/消费者仍未核全，不能只凭DTO断言每种模式架构，更不能用LOCAL替代普通模式。下一读SoloMatch query响应与SocketNetwork声明/序列化；没有新匹配成功或地址响应。证据.cache/sentry-single-20261231/single-start-branch-declarations-v17.json、single-start-raw-business-v18.json、single-start-call-context-v19.json、single-scene-param-v20.json。
