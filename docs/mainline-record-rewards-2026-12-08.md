# 主线笔记本奖励：冻结客户端合同与实现记录

## 2026-12-12 核对公开回滚点 fb931c2

源码 fb931c2 对应[公开 MIT 检查点 9bae18a](https://github.com/hanshuqimen/zuoye-yuanche/commit/9bae18a2ad73b1ba711f5921f8434799d44ceeea)。连接器回读 32 个更新文件及 1 个基包，新目录恢复 1,110 个源码文件和 496 条提交，文件字节和历史一致。 本地证据位于 `.cache/crisis-20261208/public-checkpoint-fb931c2-v1/`，包括 `readback-verification-bytes-v1.json`、`restored-development-bytes-v1/` 和 `pointer-rotation-byte-complete-v1.json`。

发布时 Node 会话闲置重置，初始化未执行，随后两次写入缺少 fsMainline。准备工具 948513 因缺 repo-before.json 退出 1，尚未修改远程。重新初始化并保存回读后 010d86 退出 0。首个 blob 创建成功，但错误地解析了不存在的 content 字段。复用已返回的对象标识，未重复上传首个对象。分支仅以非强制方式更新一次。源码提交 `fb931c2bd28300a7687607df5d17e48f82620ffa`，公开树 `b6e3b4477ef01a3abb097dd6a7c48dcc4c0abbd7` 共 1,325 个文件。恢复使用 `history/source-history-d40aee9.bundle` 和 `history/source-updates-fb931c2.bundle`。恢复 62d943 和指针更新 865a21 的工具与包装进程均退出 0。保留旧指针及 33 个 Windows 字段。未新算文件 SHA，未验证匿名下载，未重新下载所有未变文件或执行严格 fsck。


本阶段目标是主线笔记本领奖，不是关卡首次通关奖励，也不以章节收藏奖励填补 EASY 首次奖励数量。完整服务端目标仍未交付。

## 依据与限制

- 冻结客户端元数据索引：`.cache/client-metadata/official-index.sqlite3`。既有 ELF/元数据身份只读引用，没有重算文件 SHA。
- 原版 `ZoneRecordRewardRequest.stageId` 是 `string[]`，字段名为单数；响应 `ZoneRecordRewardResponse.items` 为 `List<ItemGet>`，继承玩家增量响应。候选代码 M191951 将数组写入此请求字段并发送。
- 原版路径 `/quest/getMainlineRecordRewards` 在冻结元数据字符串中存在，也与两个独立公开项目的固定提交声明相符：[DoctorateTs 路由声明](https://github.com/Tsuikyuu/DoctorateTs/blob/744ea14305ee4453b13eb91a7e387f2ec51b01fb/app/game/router/quest.ts)、[LocalArknights 字符串清单](https://github.com/loongling/LocalArknights/blob/90401cccfe71183808c1dfbc5e3ab9c91dbc6ecf/api_paths_raw.txt)。它们不是官方服务器行为证明，未复制其实现。
- `PlayerDataModel.playerMainlineRecord` 的 JsonProperty 构造参数为 `mainline`。当前缓存属性载荷与已接通的 `campaignsV2` 控制项格式一致，构造方法参数为 string。证明 `mainline-json-field-attributes-v1.json`；未重新认证元数据身份。
- 候选 M191821：没有附加任务时读取 `PlayerStage.state > 1`，并不是只认三星；有任务时读取 `additionalMission[stageId].state > 0`。M191822 判断 `record.ContainsKey(stageId)`，不读取 int 值。M191815 收集可领取且未领取的关卡 ID，并去重；M191803 只调用当前记录页的该方法。
- `record` 的值类型为 int，但当前证据只证明键是否存在；不得声称已确定官方 int 的全部语义。服务端若使用固定领取标记，须单独标为本地策略。
- `GetMainlineCacheRequest` 无字段；响应为 `List<ItemBundle>`，M190063 检查 `mainline.cache` 的 SafeCount 后发送空请求。缓存的产生与旧高环境补领条件未解决，不能实现为任意指定关卡领物品。
- M188672 的 `OnRewardClick` 是状态跳转调用；仅凭名称不能认定为补领网络接口。受保护字符串索引两次猜法产生无关活动文本，已排除，不能写成路由映射证据。

候选代码来自先前 REA 恢复的 regular 格式变换。此次两个 APK 原始成员与既有缓存逐字节相等，四个既有独立捕获代码页与当前候选页相等；仅解读新增有界方法，不启动会计算文件 SHA 的旧 REA/NativeTypes 入口。不是新的运行时对象、热修复或原生消费验证。私有证据为 `.cache/crisis-20261208/diff-reward-callers-bytes-v1` 至 `v7`，v5 wrapper0、v6 5f9794/0、v7 84dde7/0；旧片段与失败现场保留。

## 匹配数据的实际反例

实际导入版本为 v077/rel77.0，Change 123576，77.6.0；21/23 表档使用既有已验独立副本，不新增计算文件或整表 SHA。

`zone_table.zoneRecordGroupedData` 只有 main_10、main_11、main_12、main_13 四组。它们共有 35 页、75 个奖励展示行，其中第十一章 `main_11-17` 同时用于 EASY/NORMAL/TOUGH 三个 PREDEFINED 展示行，只有 NORMAL 行含实际奖励；服务端领奖清单去重后为 73 个 ID。不能按展示行重复发放，也不能要求所有 bindStageId 唯一而拒绝这个真实版本。

`zone_table.zoneMetaData.ZoneRecordMissionData` 包含 tough_12-06、tough_12-11、tough_12-18 三项保护特定暗探的附加任务。先前看到 `stage_table.recordRewardData = null` 不代表本版本没有任务；本阶段实际核对了专属数据与客户端字段偏移，撤回这种推广。任务事件来源未接通前，不能以普通三星或人工任务状态代替。

奖励包含 CARD_EXP、MATERIAL、GOLD、CHAR、PLAYER_AVATAR、FURN、LIMITED_BUFF。头像不在普通 item_table.items 中，须核对 display_meta_table 的头像目录；干员及家具分别依赖真实角色/家具目录。八个展示行包含后勤许可证，当前没有验证其活动期内发放/过期转换合同；不能无依据丢弃或当永久材料发放。

第十至十三章的具体关卡、所属 MAINLINE 区域、当前开放时间及各自前置均需独立核对，不能由一个空槽位或默认对象推广为整个主线规则。

## 当前实施范围

已实现 `/quest/getMainlineRecordRewards`、匹配目录、`mainline.record` 同步和两个独立持久化实体。0044 迁移只添加空领取/头像账本，不倒推旧存档已经领过什么；0043 及更晚仍要求完整归档表，损坏表不能靠新迁移补空掩盖。GameData 完整验证和启动预检都会核对目录，既有默认校验功能保持。

同一关卡只支付一次；原幂等键保留原响应，新序号只处理尚未领取项。先验证整批具体关卡、章节/关卡/头像开放时间、该账号通关、物品类型与数量，再在同一数据库事务中发奖、写领取/头像记录与幂等收据。库存溢出、后续奖励失败或收据插入失败会回滚先前干员、家具、头像与材料。附加任务/特殊限时奖励未完成时整笔拒绝，不部分支付。

材料、货币、作战记录、干员及家具沿用已有发放服务；本阶段头像所有权独立保存，投影为 `avatar.avatar_icon` 的 ts/src 结构，属性载荷和公开固定提交模型均支持该别名，私有属性证明 `avatar-json-field-attributes-v1.json`（4ac75e/0）。该 named-attribute 载荷没有被冒称成完整属性语法的新认证。当前领取标记值 1、头像 src 空字符串及重复领取返回空 items 属本地策略；不声称完整掌握官方 int/source/重试错误语义。头像选择、其他来源头像和完整头像系统未由此完成。

真实 73 个 ID 中目前可以领取 65 个。另 8 个包含未适配的后勤许可证，其中 3 个也有暗探附加任务，因此阻塞并集为 8，而不是 11。main_12-15 的摩根奖励也在该限时组合中，不能把四组目录中所有四名干员都说成本次已经发放。缓存补领路由/来源、许可证的活动及过期规则、附加任务战斗事件来源、missionArchive/explore/clue 仍未完成；空缓存/任务字典只表示本地当前没有相应记录，不表示这些系统已实现。

## 已完成检查及保留失败

- 最终 32 新检查与 39 已验副本加载回归，共 71 项通过：f4c8e4 实际0/独立 wrapper0；11 个修改 Python 文件 Ruff：586246 实际0/wrapper0。此前 v4 的 28 项通过及单独 39 回归结果保留，不累加成额外独立用例。
- 覆盖六并发同请求、同/新序号与冲突、批量错误整笔回滚、账号隔离、完整/增量相等、干员/头像/家具/材料溢出回滚、收据故障回滚、章节/具体关卡/头像开放时间、0043 加表保留所有原行、坏策略/奖励/头像关系/缺表启动前拒绝、移除目录拒绝及更晚版本仍要求完整归档表。合成身份/物品/资格为自有 QA，不冒称自然通关或官方完整规则。
- 两个冻结 21/23 表档各 65 个实际奖励 ID 的批量领取，共 12 个 ASGI 请求（含预期拒绝）。每档实际发放 5 个头像、3 名新干员，并保留具体类型/数量；材料/货币/家具合并数量与匹配目录相等，main_11-17 没有重复领取。未改关卡进度或理智。全 73 个资格均由审计 QA 写成两星/一次通关，不能冒称真实战斗产生或高环境自动补低。
- 实表 v1 281297/1：首档正向领取、数量/增量/进度/理智/头像检查已过，但工具错误预期“四名已支持干员”而停止；实际摩根在阻塞包中。只更正工具，首档 v2 从原 QA 数据库继续，不重发正向奖励；新登录后的冷请求核对的是新序号空奖励收据，旧正向响应仍逐字保留在原收据。第二档完整验证正向奖励原收据冷重试。v2 会话98789最终 30c126 实际0/wrapper0，不能用它覆盖 v1 的真实失败。
- 每档 91 表 SQL 快照在新的完整 Runtime 中恢复相等；最终源码完成目录校验/坏资格保护后，只做无新领奖的重新准入，两档 65 领取/5 头像/91 表全部不变，25196 最终40b1ee实际0/wrapper0。既有客户端/表/源副本字节保持，无文件或整表 SHA。不是新备份归档 CLI 或新发行验收。
- 初次合成夹具漏主页目录导致 v1 3失败/6通过/18错误，09775f/1；补齐夹具，不放松产品校验。v2 11通过后缺认证请求因没带序号先被400拒绝，错误预期401，48b64d/1；补序号后验证真实未认证拒绝。v3 2通过后未来关卡在缺归档目录的夹具中正确报503，错误预期409，b9d8a9/1；更正工具并验证错误代码/无改动。Ruff首次仅多余 json 导入，ca7cb6/1，移除后过。数据探查中 len(null)/误取 validInfo、无匹配 rg/猜错路径等辅助读命令失败没有写成服务器故障或权限拒绝，旧现场保留。

证据入口：`.cache/crisis-20261208/mainline-record-runtime-bytes-v2/verification.json`、`mainline-record-final-admission-v1/verification.json`、`pytest-mainline-final-v5.log` 及对应 wrapper。原生消费与新发行仍未验证；71 项及 HTTP200 不证明零 bug。

本阶段 0 新原版/Android/管理页面输入，0 现用存档修改，0 新 EXE；Computer Use 先前 Esc 停止未归还。不重打旧关，不恢复取消的剿灭。
