# 原版成绩快照实现与验收范围

已新增 `POST /crisisV2/getSnapshot`，采用冻结2.7.71的空请求和 `simple` / `detail` 响应。它与本地分页历史接口分别保留。源码、后台事务和冻结数据验证已完成本节范围；随后原版S4无模组历史详情及返回代表通过，详情见文末反例修复。采用自有合成战绩，未游玩危机合约战斗，不代表全部模式或成熟发行已完成。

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


## 本次源码公开回执

2026-12-02 source7776eec3dafd199f5c4fc84a753ea64817acf1ad已公开mainae18dcd130763db027c4df518b851ce93507cdfb/tree34c1ad100502c8b89ff24ade234fa88d035d03e6（parent96a4365）；25对象与独立Git tree一致，24新blob凭据格式扫描、Public/MIT/ref/commit/非强推CAS核过。883公开/803源码408历史匿名全SHA/Git/双fsck/干净新恢复，58301实际0。1183551字节增量SHA9de6a65bdf60ad0892a5a22074cb6198bef3adfef70e5e13f8219133767f6a25，仅需原d40完整包；两latest实证后轮换、旧索引和包保持。命令行dry-run因没有既有登录128，未取凭据，改授权连接器。独立tree初次Windows CRLF及Node缺文件错误保留，LF新目录重建后通过。回执晚于本源码包，下一实质检查点收录，不造纯回执递归包。


## 原版反例：未选模组的空字符串

首次原版S4回顾已真实请求getSnapshot（200/74ms），显示C级0分和评饰，但点击“回顾焦点”后未进入详情。受控日志只提取519行中的异常/类型摘要，见NullReferenceException及FromSharedCharacter、_GenSkillEquipPatchBuilder、ConvertToCharacterCardViewModel链；没有保存原始日志或把HTTP200当作详情通过。

纯冻结v4准备在M28669的200字节中解码前缀0即拒绝，另有受保护体，失败原文保持。v3使用同一已校验测试实例和拥有者transport，按进程/启动tick/硬件/ELF/资源/TLS/离线/每命令8秒守卫，仅从匹配进程读取四个预先限定代码页16,384字节，一次取得八完整函数2168字节，无挂钩、玩家/认证/活动Hotfix对象读取。随后模拟器正常收停；旧档、index0及两回调保持。

REA v5八方法28669/28670/30991/30992/30994/30995/30996/33196，容器SHA-256 `6b070dd509d5a6f5c8c70f23dd9eeb9c8ed329c13d2dfd74abd0ff84e5d54961`，30134实际退出0，公用close及输入保持。v6补31003和30988两方法324字节，容器SHA-256 `6d0f29b2ba51fb64eaf82274078e86a11aa2904837646f6ca40ff46ad313da9d`，两分析的主体/入口/结果均核，但55075实际1：provider退出0，公用close报cleanup_incomplete（当时launcher身份只见java）。独立当前审计所报PID496和项目内runtime root均已不存在，未杀进程、删除或重复分析；原错误、初版摘要及纠正事实均保留。累计快照25不同函数14,784字节，不能称完整客户端逆向。

根因明确：RawGet在无override时原样返回m_selectEquip；BasicDataBuilder对这个ID只判是否null。传空字符串会进入模组读取分支，而GetSelectEquipInfo对空字符串返回null，随后读取其字段触发异常。SafeTmpl则显式处理空模板映射；没有依据把模板改成默认对象。

修复将保存模型与线上SharedChar DTO分开：新无模组捕获使用null；早期v1捕获里的空字符串继续接受，不重写开始/通关/HP收据或其摘要；组装线上DTO时统一为null。实际支持范围仍是默认模板、未选择模组、无助战的已有开战流程。部署时重新连接客户端以丢弃旧内存快照；本轮已重启客户端和本地连接。原始战斗日志的uniequipId是另一个接口字段，不依此改其语义。

新增针对原始空字符串捕获的回归先实际失败，修复后77受影响检查全部通过，29项为快照检查；与先前186合并去重187个当前不同检查，110个未受影响检查未为记录重跑。Ruff通过。实际source7776eec八人旧捕获冷启/新getSnapshot200，开始上下文、通关和snapshot收据原始摘要全部保持。

## 修复后的原版代表及收尾

同一CrisisSnapshotNative1、S4/614/20表、固定历史时刻1755182228，原版详情已显示八人队伍（山、煌、艾雅法拉、能天使、塞雷娅、闪灵、推进之王、蓝毒）、C级0分、剩余生命值3及日期；Android返回按钮通过Computer Use实际返回赛季回顾页。没有重打战斗、抽卡或购买，仍仅一场自有合成战绩。详情/返回图片只保存在项目.cache，不进入Git。

最新一次原版游戏登录后37个请求均200，getSnapshot一次82.76ms。新进程600行有限诊断中NullReferenceException计数0、Lua nil计数0；Java/资源等其他摘要告警仍保持，未声称全客户端没有异常。赛季入口仍有白色图片占位，旧季入口/资源问题未被此代表解决。

v1首次APK指纹8秒超时失败保留，v2/v3用于实际反例和限定代码读取；v4实际12914退出0，两个回调SHA恢复、源和旧档保持、index1已停/index0保持，并有独立当前清单/55426零监听核对。v4收尾经历48次瞬时ADB重试后才完成，不以最后空cleanup_errors掩盖这段不稳定性。

证据：`.cache/crisis-20261202/no-module-regression-before-v1/`、`no-module-regression-after-v1/`、`no-module-final-summary-v1.json`；`no-module-real-capture-before-v1.json` / after-v1.json；`crisis-snapshot-native-controller-v1/v2/v3/v4/`（v4的verification.json、native-visual-verdict.json、两张私有jpg和diagnostic-summary.json）；`rea-shared-snapshot-builders-20261202-v4/preparation-failure.json`、v5/v6的static-methods和mcp对应analysis-summary。下一公开本次修复及实证恢复，再推进season.coin/入口资源和剩余玩法，完整交付目标保持。

## 公开修复与恢复回执

2026-12-02 source7aa1b2d03d40da6592c7d0fedbc4bde077242224已完整公开至maince33f693821880b3e11c7121603b3b5a4610bd0f/tree40ea139fe3d7e5f7fcaa54530466b49252aa7181，父ae18dcd；22上传Blob及独立tree匹配、23新增Blob格式扫描，Public/MIT与非强推CAS/ref/commit核过。887公开文件及804源码/410历史已匿名下载、新项目目录恢复，全部SHA/Git、双fsck及干净工作区通过。1,294,455字节增量SHA-256 0214c912ec8e9e7fafc02bd15273a4f0dc2e9d46798477c8170f57d8d975b6fe，仅需原d40完整包。两latest在恢复后轮换、旧索引原字节及旧包保持。最终20270句柄已丢失，未保留该包装器退出码；已回读完成证明及两库HEAD/干净状态，无运行中验证进程，未重跑下载或已过检查。含无模组null修复及原版八人历史详情/返回证据；187当前检查中77受影响复验、110未影响沿用，不等于全模式或新EXE完成。本回执晚于该源码包，下次实质检查点收录，不造纯回执递归包。
