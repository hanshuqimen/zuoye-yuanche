# 当前状态与按需入口

2026-12-02 已接原版POST /crisisV2/getSnapshot。随后原版反例定位到无模组currentEquip空字符串：客户端只判null后读不到模组导致NullReferenceException。已分离保存/线上DTO，新捕获null，旧空字符串仍兼容且不重写原战绩/摘要，输出统一null。187不同最新检查（77受影响复验、110未影响不重跑，29快照）/Ruff；真实source7776eec八人旧捕获的开始/通关/HP收据SHA保持。[实现、反例与限制](../crisis-native-snapshots-2026-12-02.md)

原版S4代表已见八人队伍、C级0分、HP3/日期并实际返回回顾页；37请求200/getSnapshot82.76ms。使用一场自有合成战绩，0新原生战斗；仅默认模板/无模组/无助战。600行有限诊断NullReference/Lua nil均0，其他Java/资源告警及入口白色图片占位保留，不宣称全客户端无异常。v4实际12914退出0，回调SHA/旧档/源/index0保持，index1已停和55426监听0独立回读；收尾48次瞬时ADB重试保持。

快照累计25不同REA函数14784字节。新8方法从同一已校验进程四代码页只读捕获/0对象认证Hotfix读取或挂钩，v5实际30134退出0；v6补2方法/324字节，55075实际1（provider0、public close cleanup未确认），独立核所报PID496及runtime root已不存在，无kill/delete，原失败及纠正摘要保留。v1 APK8秒超时、v2原版反例、v3输入检测拒绝后重新观察及正常收停均留证。当前无这些控制器/REA活动。

本次null修复待提交/公开。下一先保存实质源码的新公开检查点及匿名新恢复，再推进season.coin、入口/旧季资源及其余玩法；不重打已过旧关或恢复取消的剿灭，所有新路径限本项目。旧v1两新副本57源文件保持、S4/614实际20表永久图10TLS/冷启/新恢复已过，不为补记录重跑。

最新完整公开source7776eec→mainae18dcd130763db027c4df518b851ce93507cdfb/tree34c1ad100502c8b89ff24ade234fa88d035d03e6；25对象/独立tree/24新blob扫描，883公开/803源码408历史匿名全SHA/Git/双fsck/干净新恢复，58301实际0。两latest实证后轮换、旧件保持；本回执及当前null修复晚于该源码包。[检查点](CHECKPOINTS.md)

完整原版后台、全部列举模式、成熟Windows/断网Golden/两小时/性能/HarmonyOS目标仍ACTIVE、未交付。真实危机战斗/购买、season.coin/旧季entry/atlas、其他模式与成熟发行仍有缺口。仅控制index1/0063090c，APK/资源/硬件/TLS/离线/8秒命令守卫保持，未读官方认证或被阻止管理页面。本轮没有新EXE，旧721a26e发行保持。

S4后台先前203检查/10图编译/五图9批任务与22兑换473TLS/冷恢复未为记录重跑；原版300币领奖/地图1-14及模组令牌4有证据，实际购买/战斗未过。[资源/原生](../crisis-season-resources-2026-11-27.md) · [输入限制](../android-input-probe-2026-11-28.md)。22目录已迁.cache/moved/，80926文件/2910429928字节/六Junction与Git引用已核，不重复搬动；前版STATE已归档。
