# 原版成绩快照实现与验收范围

已新增 `POST /crisisV2/getSnapshot`，采用冻结2.7.71的空请求和 `simple` / `detail` 响应。它与本地分页历史接口分别保留。此处完成的是源码、后台事务和冻结数据验证，尚未通过原版历史页面验收。

## 冻结依据

沿用[前六方法和七别名](crisis-native-snapshots-2026-11-28.md)。续四方法 M162582/162765/162766/162772 共1916字节，容器SHA-256 `0c3f0ef508be39ed256e911d60fe789452d0968098359419381c8f875d8b83bf`。恢复时63969句柄已不存在；实际completion证实provider退出0、公用close和输入保持，未凭观察超时重启。五新方法 M162951/162941/162769/162770/275697 共6848字节，六页容器SHA-256 `a36d08c1a5a6af5da8fbb85141efb221ce74195f4c13e0affa1f08b707bee37e`，93052实际退出0，主体、入口、公用status/close及输入保持已核。累计15个不同方法12292字节。

M162951枚举赛季，用赛季ID先查detail字典，再查simple；MethodSpec238396/238454分别绑定 `Dictionary<string,CrisisV2DetailSnapshot>` / `Dictionary<string,CrisisV2SimpleSnapshot>.TryGetValue`。M162941把该快照交给对应赛季模型，原版历史入口不是按临时地图ID读取。M162582比较wrapper.lastTs与玩家newRecordTs，前轮零分/同秒失效修复继续保留。M162766分派两个实际类型，简略读取使用-1表示没有血量详情。符文和评语分别由当前赛季地图或旧季achievement数据解析，后者资源/入口尚需独立验收。

SharedCharData五个私有字段通过字符串构造275697映射为 `skillIndex`、`skinId`、`skills`、`currentEquip`、`equip`；参数声明propertyName及REA存储位置0x70均核。忽略override字段。CommonFinishBattleRequest.BattleData.stats实际类型BattleLogger.BattleStats，其中leftHp无重命名属性。提取的是加密内部该字段，不采用外层字符串遥测或客户端当前干员数据。

## 保存与兼容

- 新开战在原BattleSession.native_context中增加明确版本的12槽SharedChar队伍，开始指纹覆盖它；保存等级、技能、专精、潜能、信赖和皮肤。当前开战仍明确拒绝模组和助战；模板选择未适配，快照限定已接受的默认模板编队，不冒称这些能力已完成。
- 通关在同一事务增加独立snapshot-receipt-v2，只保存leftHp（可缺失）及开始/通关摘要绑定。主结算/原生首响应版本保持；不存其他遥测、加密提交或认证。读取时由不可变开始/结算重建展示对象。显式HP须为非负32位整数，布尔、字符串、空对象等被拒绝并整笔回滚。
- 每赛季只输出永久图最佳单场纪录；严格更高总分替换，同分保留首次来源。该规则沿用已明确标记的本地通关策略，并非声称恢复了官方服务器内部算法。旧v1首次零分虽然没有newSingleRecord标志，其不可变map_before仍证明首次通关，无须按UUID或回拨后的时钟猜顺序。
- 新队伍捕获且有HP才输出detail；旧开战或缺HP使用真实simple。缺失的历史血量不填0，不以当前养成反推过去。旧收据/开始上下文不回写或重算摘要。新收据的HP冲突重试409，旧版原来忽略的字段继续忽略。
- 所有查询按登录账号约束；新快照缺失、孤儿、换主、版本/摘要错误在可写初始化前拒绝。已宣称的最佳进度缺少可靠来源时明确503，不伪造空成功或新战绩。

## 实际检查与失败

`snapshot-affected-v2/junit.xml`：186个不同当前检查全部通过，其中28个新增快照检查；覆盖严格请求/认证、空档、真实字段别名、稀疏槽、开战后养成/专精变化、加密HP来源、最佳/同分/临时/战败、账号/闭季、旧档与缺HP、类型拒绝、重试/并发、冷启/备份新恢复及只读损坏拒绝。六个相关文件Ruff通过。此数量不证明原版页面已消费或全游戏没有缺陷。

初稿将原生rune格式化接到核心clear，导致31个旧回归失败（127通过），有些合法领域夹具并未提供原生packedRune。已将不可变事实捕获与线格式组装分开，保留原生formatter原有错误及回滚路径，未更改旧夹具来掩盖回归。草稿snapshot receipt v1只存在隔离QA失败目录，未发布；最终最小事实格式为v2。首次新增检查另有两次夹具错误（重复插入已有技能、稀疏编队借用只支持首槽的helper），以及一次Ruff导入格式错误；全部失败保留，针对修改补验，格式改变后再跑受影响集合。

真实旧保存来源为零分修复前source7a16e96的两个v1档。第一次新副本读取遇到几日前本地QA登录过期401，保留失败目录；第二次另建新副本并通过本地登录取得新的自有会话，原生快照/首响应重试200，永久图只输出简略0分，临时图不混入，原开始/通关字节和57个源文件保持，不补建旧快照收据。

冻结S4另建新档：实际导入 `614abf4eac4598de28f7ac425cd17f91c2c116b750c4d1b493ffc1491895bce6` /20表、赛季crisis_v2_season_4_1、永久图crisis_v2_04-01、stage level_crisis_v2_04-01、level Obt/Crisis/V2/level_crisis_v2_04-01、固定QA时刻1755182228，startTime/rewardEndTime均-1。一次自有合成日志通过真实TLS开战/通关生成0分详情，HP3及12槽正确；之后QA养成不改历史，HP4重试409，冷启和新目录恢复一致。10请求（9成功、1预期拒绝），证书验证开启、trust_env关闭，三组服务正常停止，21个原导入文件SHA保持。属于后台HTTP验证，不是原版战斗或当前官方开放证明。

## 证据与下一步

本地限定证据：`.cache/crisis-20261128/mcp-native-snapshot-controllers-20261128-v2/analysis-summary.json`；`mcp-native-snapshot-selection-20261202-v3/{analysis-summary,selection-type-bindings-resolved,shared-alias-bindings}.json`；`native-snapshot-shared-v2/`保存字段/属性来源。新检查和全部失败在 `.cache/crisis-20261202/`：snapshot-tests-v1/v2/v3、snapshot-affected-v1/v2、snapshot-check-summary-v1.json、snapshot-legacy-upgrade-v1/v2和snapshot-frozen-s4-tls-v1/verification.json。原始客户端、官方表、数据库、日志及私有结果不进入公开源码。

下一先公开本次实质源码并完成回读/匿名新恢复，再做原版历史页面的一次新代表消费；season.coin、旧季entry/atlas、滚动/购买/危机战斗、全部其他模式及成熟Windows/断网Golden/两小时/性能/HarmonyOS仍未完成。本轮0 Android输入，没有新EXE。
