# 危机助战战斗接入：当前依据与缺口

前置[助战发布/候选列表](friend-assist-contract-2026-12-18.md)源码6b36cab已经上传Public MIT mainc3cea1e；39定向检查和实际V077隔离档20ASGI的范围保持。本阶段继续战斗依赖，没有移除CRISIS_V2_ASSIST_UNSUPPORTED，没有新增原版输入、战斗、发行或重复旧检查。

## 本阶段新增静态事实

1. 复用既有REA恢复的同版方法页变换，补读32个有界默认/共享泛型方法。新增原始消费者、声明、调用边和候选汇编仅在项目.cache，不提交官方派生代码。完整字节数与路径由assist-battle-research-summary-v1.json登记；没有新REA进程、文件SHA或下载校验。
2. M107645 `_TryCreateAssistCharInst` 的参数名为squadCountForFakeInst；实际共享object实例为方法规格20110、generic_functions行16946，对应native_rva132739456，体1276字节。研究标签1020110是本地标签，不是官方方法ID。生成AdvancedCharacterInst时在0x7e975ec调用M29532，传入类型数值1；M29532默认公式为0x800000+(instType<<16)+abs(bias)，不是出借账号的数据库干员ID。
3. M107644共享实例规格20109在0x7e96edc调用CollectionExtensions.SafeCount，随后将结果传入泛型上下文调用。其参数确为advanced charList；仍须把相应运行时泛型上下文槽、日志复制字段和具体危机模式调用绑定起来，不能仅凭参数名宣称完整战斗身份已验证。M76977对内部唯一ID另加0x20000000/0x40000000/0x80000000标记；内部唯一ID与日志charInstId不能混为一谈。
4. M119985 ConvertToSquadFriendData读取选中的技能和模组覆盖，写到修改副本，再调用M31000 ApplyModifiedCharData提交覆盖，组装SquadFriendData。开战输入可以与初始发布的选择不同，不能做整份JSON盲等，也不能直接信任客户端修改后的等级/技能/模组。
5. M33194 CheckAllSkillAndEquipData处理复制数据、技能解锁/专精/通用等级和装备；参数声明含maxExolvePhaseAndLevel、isFriend。但当前有界默认体中这两个输入只明确传入Hotfix分支，后续寄存器被覆盖，不能从字段名推广为本版危机接收方的E2/等级上限公式。实时Hotfix未读取，最大值来源及具体危机调用仍待核定；不借记忆或其他模式默认对象下结论。
6. 当前replay_codec把日志编队限制为12，危机开战/日志、历史战绩和快照也按普通拥有者编队设计，detail.assistFriend和simple.assistSkinId仅支持None。接入借用时需要独立候选授权、不可变助战快照和日志身份，不能把外部干员加入拥有者集合或为通过解析而全局放宽所有模式。

## 已定位而未推广的消费者

- M33198/33199/33200为技能解锁、通用技能等级、专精逐级条件；M107473/107602/120136/120142为普通编队的最大阶段/等级投影。其模式范围尚未证明覆盖当前危机V2。
- M119916是ExternalRuneChecker.CheckIsFriendAssistExcluded；发现旧RuneSquadHomeState/V1类型，不把这个名称直接当作危机V2的实际路径。以模式、关卡、导入版本、开放状态继续核对。
- 旧[普通战斗使用记录](ordinary-battle-usage-2026-12-03.md)已经分析过M66393日志复制，并保留异常路径误落相邻代码的失败。本阶段应先复用其界内字段证据，再补确实缺失的日志身份关联，不重新重跑旧关或把异常尾段当完整方法。
- 三条精准网页查询找到的[旧战斗模拟样例](https://github.com/Wirowo/ArknightsBattleSimulator/blob/main/main.py)从本地编辑档返回固定助战；它不能证明本版危机的自然匹配或等级限制，因此没有照抄为规则。另一搜索结果属于其他游戏，未使用。没有新增远程文件验证或下载恢复。

## 可重复的下一步

本地证据位于.cache/crisis-20261218/assist-battle-{metadata-v1,consumers-v1,limits-consumers-v1,generic-consumers-v1,generic-callers-v1,availability-consumers-v1}/。泛型研究使用SQLite中的方法规格/函数入口及所有已索引泛型入口作边界，不把共享object体冒称危机专有实现。

先将日志charInstId与FakeInst身份、具体危机编队/修正来源关联；然后实现账号及会话绑定的持久候选、拥有权和修正校验、助战独立开战快照、结算/战绩及冷恢复，保留旧版本快照与哈希。对于原版尚未证明的限制继续明确记录；原版输入仍停止，整个成熟服务端目标ACTIVE、未完成。

## 实际危机路径、槽位身份与新版本规则

2026-12-18 危机助战实质依据续核：沿既有REA保护变换、已接受静态metadata表片和只读索引，类16286的RGCTXData+0x48实际绑定spec20098/M107645，补上泛型调用缺口。但该通用实例不是危机专属：本版危机入口M162862组普通编队options和CrisisV2StartServiceConfig，M119831开战调用M33192→M33193修正，M33279实际以BattleStartOption.squadSlots数组长度传给M29532的类型1。故危机临时ID应据提交槽位数组长度0x810000+len(slots)，不能照通用插件的有效干员数，也不能用发布者DB ID或内部唯一ID。M66393只复用界内日志复制及标志剥除，不使用越界异常尾段。新读12布局/泛型41槽及模式/启动/修正方法，不重复游戏或测试。

版本规则另获两条官方原文依据：2025-11-30预告news/9605明确12-05起按出借原等级/模组/专精，移除本方最高等级及好友身份限制；12-04更新维护news/4947再次确认上线。本冻结2.7.71/V077（2026-09）在其后，历史QA游戏时钟不把客户端降回旧规则。此前“接收方E2/非好友专精压制尚待实现”的待查假设撤回，不添加旧压制；具体危机符文/角色资格仍独立核。M33193仅修正来源阶段内有效技能/模组的默认体与此相符，未声称读取活动Hotfix。

研究失败保留：首直接ELF模块名非ASCII1fd211/1，沿既有静态表片后a84ce3/0；只查方法token未找到类泛型范围，转类token57e98e/0、槽绑定b752f9/0。三处旧报告/猜测路径不存在、一次Windows rg通配符错误以及PRTS助战页不可读均不作事实依据；随后用实物列表/索引和官方页，不补造原版捕获。旧/有冲突的社区攻略与异游戏结果未用于当前规则。0059源码802d9fa/Public66f426d已上传，下一写基于授权的选择/不可变借用快照并接危机日志/结算；危机借入仍501，完整目标ACTIVE，无新Android/管理输入、文件SHA或下载校验。

来源：[官方活动预告（2025-11-30）](https://ak.hypergryph.com/news/9605)，第“四、线索功能优化&助战系统优化”部分；[官方更新维护（2025-12-04）](https://ak.hypergryph.com/news/4947)。仅保存自有事实摘要与链接，不公开原始客户端代码或官方全文。研究证据：`.cache/crisis-20261218/assist-rgctx-v{1,2,3,4}/`、`assist-mode-{metadata-v1,globals-v1,consumers-v2}/`、`assist-start-checks-v1/`、`assist-growth-impl-v1/`、`assist-launch-consumers-v1/`和`assist-capture-fields-v1/`。泛型槽数据、直接开战M33279和BattleStartOption字段声明分别核对，不能把不同模式的ID偏置混用。

## 后台实现续记

2026-12-18 危机助战实际V077隔离流程已续验完成5e270d/0（同一41563会话终态，非重启）。沿原9请求只补6新HTTP，共15请求/11正常200/3预期拒绝回滚/1保留的意外400；12自有E0Lv1加1非好友原E2Lv80/技能7专精3，临时ID0x81000c、第四先锋评语、发布者撤销并删除后的结算、重复结算、战绩、末端503全113表回滚、完整delta、冷重放/战绩及新本地SQL副本过。旧源113表完全不变；候选40旧QA日历切入/切出各增1revision、24目录绑定正常升级及37空赛季/地图逐字段核，其余旧业务单元/收据保持，不称全部旧行逐字不变。先前诊断打开Runtime会初始化，原no_http_or_mutation=true标记不准确，本次明确纠正且保留原JSON。71d3e1/1为人工战报缺两终局计数，212957/1为误要求日历派生行也不变；两失败/请求均保留，没有为验收放宽产品规则或重发已成功开战/奖励。34新捕获/14新危机/15关联63不同检查与13Python Ruff既有通过保持，本阶段不重跑。源码待审查提交及时上传，公开仍802d9fa/main66f426d；schema0059、旧EXE0042。0原版/Android/管理输入、新EXE、文件SHA或下载校验；原版自然流程、具体符文资格及完整成熟目标仍未完成，ACTIVE。

见[助战交易与精确恢复](crisis-assist-transactions-2026-12-18.md#实际v077续验与精确恢复范围)。
