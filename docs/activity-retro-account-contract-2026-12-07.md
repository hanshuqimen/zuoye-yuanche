# 归档玩家状态与解锁协议研究

在[目录与时间选择器](activity-retro-catalog-2026-12-07.md) source 1cc56f6 公开恢复之后继续。当前只新增已证明的等级币上限查询；归档账户初始化、周领取、扣币解锁、保护计数和战斗接入仍未完成。未新增成功响应占位，也没有原版/Android/管理操作。

## 已核的客户端证据

REA v1 会话 37060 实际 0 / 2c0b71，五个不同方法共 1932 字节；status、close、子退出 0、容器保持。120047 `get_isRetro` 在无 Hotfix 路径读取 state bean 布尔字段，不是“按方法名自动认定归档”的依据。189925 发送归档解锁，192326 取当前币上限，192705 刷新归档模型，196615 判断已解析区域模型的解锁布尔；最后一个不能直接解释为 PlayerRetroBlock.open。

REA v2 会话 9262 实际 0 / cdcb71，189924 `_OnUnlockRetro` 与 189926 `_UnlockRetroServiceProceed` 共 1468 字节；status、close、子退出 0、容器保持。前者要求当前模型 retroValid 且尚未 retroUnlocked，再比较玩家 coin 与表的 retroUnlockCost；不足不会发送解锁请求。后者无 Hotfix 分支刷新模型和本地提示，本体没有消费 response.result，不能由此推断官方 result 常量。Ghidra 异常路径的 no-return 和尾调用限制原样保留，不当作整个客户端运行证明。

通过现有离线 `inspect_client_literals.decode_frozen` 解出完整 36250 条字面量并核边界/UTF-8。解锁调用的全局槽是 usage5 / literal1963，实际为 `/retro/unlockRetroBlock`；请求类型是 RetroUnlockRetroBlockRequest，消息包装与 SendRequest<RetroUnlockRetroBlockResponse> 亦实际绑定。请求仅 retroId:string，响应 result:int。另两个奖励 DTO 分别为 retroId/rewardId、retroId/activityId，以及 items 列表；只是形状依据，尚未实现领取。

旧 index 的 route 正则没有 retro，且其旧局部 XOR 字符串读取还有 2048 条 unresolved；即便扩正则扫描为空，也不能宣称客户端没有归档接口。改用已经 REA 校验过的完整 literal reader后取得五条归档路径，再绑定当前调用槽，没有猜测路径或修改旧索引。

玩家形状：coin:int、supplement:bool、block:dict<string,PlayerRetroBlock>、trail:嵌套 bool 字典、rewardPerm:list<string>；block.locked 与 block.open 是独立布尔。字段/类型不证明其初始化或迁移规则。

192705 先清空 retroValid / retroUnlocked，再要求归档定义存在且 startTime <= 当前时间。只有 block 中存在当前精确 retroId 且 locked 为 false 才置 retroUnlocked；缺条目不默认解锁。open 的消费规则仍待确认，不擅自等同于 locked 的反值。

192326 的角色与字段独立绑定：Singleton<PlayerData>.instance → PlayerData.get_data 返回 PlayerDataModel，status 在 0x20、retro 在 0x60；PlayerStatus.level 在 0x48，RetroStageTable.retroCoinMaxOfLevels 在 0x58。遍历选择不超过玩家等级的最大等级键对应值，不是取所有 cap 中最大的数量。旧选择器两 MethodSpec 也与带加载静态表回执的独立 SQLite 索引一致；先前类型绑定没有仅凭方法名。

## 已实现与限定验证

`RetroCoinRules.cap_for_level(level)` 按上述规则查静态上限，拒绝布尔、浮点、字符串、负数或超 int32 等级。11 项新增检查通过，cf03cc 实际 0 / 两文件 Ruff：0、59、60、99、100、int32 最大值，乱序门槛及后续 cap 下降反例，另五个非法等级。先前 77 项未受影响不重跑，累计 88 个不同通过检查只指本目录/选择器/上限及其 GameData 关联范围。

双实际 21/23 表新档直接核等级 1/59 → 2、60/120 → 3，逐文件 SHA 保持，c2bc46 实际 0。没有发币、扣币或改用户保存，不能称等级变化后的账户业务已完成。

匹配的 retroDetail 说明提供了此前仅凭字段名不能得出的规则：周一 04:00 重置一次不可累积的领取机会；登录签到后、库存未达上限才自动领取；60 级前数量与自然领取上限为 2，60 级起为 3。表的 retroCoinPerWeek=3 只是静态定义，不能写成所有等级每周固定拿 3。初始 supplement 的取值、满库存是否保留机会、领取后布尔极性、具体签到时机及补偿/调时语义仍须核对，未据此预发资源。完整原文仅本地，不作为公开文案复制。

## 证据与下一步

私有本地：`.cache/crisis-20261206/activity-stage-contract-research-v1/{retro-request-field-types-v1,retro-account-route-binding-v1,retro-managed-route-literals-v1,retro-managed-route-literals-v2,selector-index-independent-spec-check-v1,retro-real-cap-lookup-v1}.json`；两个 `mcp-retro-account-contract-20261207-v{1,2}/completion.json`、对应 RPC 和 `rea-retro-account-contract-20261207-v{1,2}/static-methods.json`；11 项 JUnit 为 `retro-coin-cap-20261207-v1.xml`。容器 SHA 分别 be163094b5fefcc6fe9fdb37dcec8b66fbabf55b063104e91c871dfad46fa040 / 1b1c6c4cf264114bde57bc81c2f1cb28868c8518dab731b4b4a2871a0602ed15。官方原始字面量、C、元数据和输出均不提交。

v3 会话45525实际0/277bf4，190101 OnEnter 744字节和190433 ctor 240字节，status-close/子退出0/容器保持。OnEnter边界内读取supplement=false时走STAGE_RETRO_COIN_HAVE getter、true时走DONT_HAVE getter，槽位与字段已核；字幕实际文本尚未逐字绑定，不把名称当成完整语义。异常数组边界分支落入下一构造器，伪代码仅部分可靠，原失败边界保留；没有伪造no-return修复。之前计划把构造方法估作大函数，按实际边界更正为240字节，且不消费noCostCnt，不能据此实现保护。下一继续190431 RefreshData的有界追踪。之后才接初始化、持久化、周机会/登录领取、原子解锁及幂等、增量和当前时间的入口资格；归档战斗需保存所选定义与退款并单独处理保护计数。

玩家体验：本阶段 0 新战斗/原版输入/发行物；现用 Windows 候选不含本批。完整目标和所有模式继续 ACTIVE，未知资格继续明确拒绝。


2026-12-07 后续 v4 43994实际0/054ad5，190431 RefreshData 160字节只转发到190430 SetPlayerData；v5 31787实际0/415323，后者472字节设置玩家状态并向190455 SpecialStageHandler.UpdatePlayerData转发；v6 62980实际0/da24fc，该492字节方法通过ISpecialStageInfo接口slot3分派。三批均status-close/子退出0/容器保持，未因此推导noCostCnt的增减规则。接口实际类型与准备helper190454已绑定，唯一同名具体候选StageSixStarInfo.UpdatePlayerData不能凭名字认作普通活动保护。SQL过滤原先LIKE 'set_%'把下划线当通配符，漏了SetPlayerData，已按实际callee地址纠正；后续区分属性用GLOB或转义下划线，不用过滤结果宣称无方法。

两个字幕getter的有界ARM64各172字节已核，其fallback实际传给I18N.StringMap.Get的仍是STAGE_RETRO_COIN_HAVE / DONT_HAVE两个键；未绑定实际译文，因此补充机会布尔业务没有假称完成。原生OnEnter的异常伪代码越界限制保持。

原APK SHA与Lua bundle SHA重新核实，339份既有解码脚本逐份SHA一致，针对noCostCnt/解锁/币字幕词的本批检索无匹配，60d9e9实际0；只复用先前签名验收，没有重解包或运行脚本，也不能据此否定当前资源/Hotfix存在消费者。原APK、Lua与原始文字仍仅本地。

开放时间查询available_at另5个新检查bed37a实际0/两文件Ruff，明确区别预览与通用有效期的非正时间回退；累计本限定家族93不同检查（前77+新增16），未重跑前77。1fb453实际0：双实际21/23档各44个活动当前达到定义开放时间，逐项起始包含、前一秒关闭、零时钟全部关闭，源文件SHA保持。这里仍不授予账号资格，不代表44活动全部可玩。等级/开放静态辅助之外的初始化、周领取、扣币解锁、首次失败计数和活动战斗继续未完成。

六个会话总计12不同方法5508有界字节，REA全部正常终态只证明分析会话完成，不证明所有伪代码或整个原生消费正确。完整汇总本地activity-stage-contract-research-v1/account-phase-summary-v1.json，新增证据retro-real-opening-v1.json、retro-apk-lua-scope-probe-v1.json、retro-coin-caption-keys-v1.json、retro-special-handler-dispatch-v1.json。下一优先核实PlayerStage消费者/本地化实际文本与机会初始化，随后才写领域事务；不再沿无关SixStar名称泛化普通归档规则。

2026-12-07 归档等级/开放规则source470fea85e632e3b6c669ea35880db167e4c5a112已公开MIT main63cae5edff3920d0c9b76cb47e2f394c232a8974/tree2036996ecd7051cfd646212082ce0a5abe22de6c（父469fcde）。23上传对象/15新Blob/24新Git对象已扫描，独立tree/每Blob/Public-MIT-ref-父实读及单次非强推CAS过；1236公开/1048源码/483完整历史匿名新Root全SHA/Git/双strict fsck/干净恢复，37590实际0/15c901。增量2631305字节/SHA1fe04ce49506daa39e477a1de60f38ad5e6c556a32de50a143e67eb3274c597a，只需原d40基包；全部旧文件/备份/发行/保存/失败/Git历史保持。两latest存原raw后同一时间戳轮换，旧Windows已验字段及contains_current_source=false保持。Node纯FS闲置重置明确未执行，原返回保存后仅纯FS重读一次；GitHub mutations没有重试。16新检查/前77不重跑/限定累计93、双档规则与12方法/partial限制和未实现范围已公开。本回执晚于包，下一实质点自然收录，不递归发布纯回执。当前无REA/服务在途，完整目标ACTIVE。

2026-12-07 后续：真实本地化已绑定supplement=true为未领取；钱包/周补给/解锁/恢复已接源码和隔离QA，版本化本地策略、首次失败与奖励/战斗缺口、全部失败与实际验证见[钱包报告](activity-retro-wallet-2026-12-07.md)。本页较早未实现段落保留为当时状态。
