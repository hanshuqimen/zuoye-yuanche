# 原版邮件接口与自然赠券的前置研究

本报告首节保留研究起点；原版基础邮件路由的后续实现和限定验证见末节。完整目标保持 ACTIVE；活动外观源码5df7660已上传公开MIT mainf54191f。本阶段在本项目内只读已有冻结元数据、ELF和已REA恢复的保护变换，未读取官方认证、启动原版/Android/管理页面、修改现用保存、计算文件SHA或做任何下载校验。

## 现有源码事实

`domain/mail.py`仅有本地邮件列表和批量领取，`main.py`注册的是`/local/v1/mail`与`/local/v1/mail/claim`，原版`/mail/...`尚未注册。现有`mails`表保存标题、正文、发件人、奖励、创建/到期时间和read/claimed布尔；没有具体领取时间、删除墓碑、原版分类或自然活动投递来源。不能把本地GM邮件基础称为完整原版邮件或自然赠券。

`push_flags`目前从未读且未过期的本地邮件投影hasGifts；与原版邮件领取/删除、未来创建时间及调时后的语义需一并审计。原本local claim直接用ctx.rewards发奖励；后续应按物品类型证明支持范围，不把活动理智药/外观的独立拥有来源写成普通库存。

## 已核对的冻结协议

ServiceCode字段35534–35538及35540的原始默认值确认如下；其中后两条邮件操作原始字符串没有前导斜杠，应由HTTP根路径规范化，而非猜另一条路由。

| 常量 | 真实字符串 | 请求/响应事实 |
|---|---|---|
| LIST_MAIL_BOX | `/mail/listMailBox` | common请求mailIdList；扩展类还有sysMailIdList、surveyMailIdList。响应mailList、surveyMailList，继承PlayerDeltaResponse |
| RECEIVE_MAIL | `/mail/receiveMail` | common请求mailId；扩展类type。响应result:int、items:MailGet列表，继承PlayerDeltaResponse |
| MAIL_GET_METAINFO_LIST | `/mail/getMetaInfoList` | 请求from:long；响应result为MailMetaInfo列表，直接继承object |
| RECEIVE_ALL_MAIL | `mail/receiveAllMail` | common请求mailIdList；扩展类sysMailIdList。响应items，继承PlayerDeltaResponse |
| REMOVE_ALL_RECEIVED_MAIL | `mail/removeAllReceivedMail` | common请求mailIdList；扩展类另有sysMailIdList、surveyMailIdList。响应PlayerDeltaResponse |
| MAIL_ARCHIVE_GET_LIST | `/mailCollection/getList` | 独立收藏邮件响应unlockIdList、extraData；不能用空对象假装收藏玩法完成 |

元信息result列表不是通用result=0：143158在0x3c1cd98从response+0x10取列表。元信息类2040继承object，而列表/领取类2027/2032/2037继承PlayerDeltaResponse，已查明真实父类及消费者，不将统一成功信封直接覆盖result。

MailMetaInfo字段：mailId、surveyMailId、state、createTime、hasItem、type。MailItem字段：mailId、type、uid、items、from、subject、content、createAt、expireAt、receiveAt、state、style、collectionId。MailGet字段type、id、charGet、count；MailReward字段type、id、count。选定DTO字段无额外JsonProperty别名；两种奖励type字段有JsonConverterAttribute，其参数通用读取器仍未验证，尚不凭它猜所有枚举序列化。

MailState默认数据确认NotRecieve=0、Recieved=1；MailFromInfo为FROM_PERSON=0、FROM_SYSTEM=1、SURVEY=2；MailRoute为NORMAL=0、TO_MONTHLYSUB=1。这只是协议枚举，不授予所有本地邮件官方分类或月卡权益。

28261–28264构造器根据VersionCompat.FuncVersion(string requireVersion)选择common/扩展请求类型，版本要求字面量尚未解析。不能从单一普通邮件槽位直接推出所有版本都发送扩展字段。142322在0x3bec698调用DateTimeUtil.get_timeStampNow，并在0x3bec69c写GetMetaInfoListRequest.from；因此不能按字段名猜成“仅创建时间大于from的邮件”，否则客户端发送当前时间会漏掉已有邮件。

DateTimeJsonConverter.ReadJson 32801读取JToken并转整型，正值调用TimeStampToDateTime，非正值映射DateTimeUtil.EMPTY_DATETIME；WriteJson 32802在非空日期调用DateTimeToTimeStamp，否则写0。MailItem的三时间字段和元信息createTime是DateTime。该转换器在实际网络序列化器的注册位置、永久邮件expireAt=0的UI消费仍需进一步对应，不能仅有这个类就宣称全部网络日期格式已验。

## 证据与下一步

本地`.cache/gacha-20261214/mail-contract-research-v1/`包含members、route-candidates、service-constants、wire。mail-consumers-v1读取16方法、9920字节；mail-time-v1读取9方法、1008字节，均沿此前REA变换，终态9de2ba/0、46ade5/0。这里只是相关构造器/消费者静态候选证据，没有新REA进程、协议抓包或原版画面。第一次元数据输出选入过多UI方法导致工具输出截断，完整JSON已落盘；后续改为按ID和调用目标取摘要。两次只读测试路径误拼也未修改产品或保存。

下一先解析版本字面量与网络日期注册/永久邮件消费，再接真实元信息、列表、领取、批领、已领删除，保存删除墓碑和领取来源，处理原seq重试、账号隔离、到期/调时、全事务回滚和恢复。自然活动邮件需具体匹配版本/活动/开放窗口及可核来源，不能从LOGIN_ONLY或签到目录猜出服务器投递清单；原版显示、收藏邮件、问卷/链接跳转、邮件理智药/外观及完整发放范围保留未完成。


## 后续协议确认、实现与验证

邮件版本要求的字面量槽0xc1181e8经间接0xc6036a8解析为V002（literal20869）；FuncVersion219803对服务版本字符串CompareTo(requireVersion)>=0。mail-version-literal-v1结果ea3b3d/0。协议适配明确接受common和V002扩展字段，不从发件人文字推断分类。MailMetaInfo的hasItem以1/0输出，状态/分类仍整数枚举。

PlayerDataRequestHandler.get_serializeSettings29583及静态初始化29593已经对应，29593于0x402ce14构造DateTimeJsonConverter32803，并注册BoolToInt/ListDict等；mail-json-settings-v1两方法1116字节，f66243/0。此前32801/32802的时间戳/EMPTY_DATETIME行为现在有网络注册依据。两个邮件Render/InitData及FuncVersion共3方法4056字节在mail-render-v1；所选渲染路径直接计算expireTime-currentTime，没有从0自动得出永久语义。

明确本地策略：旧永久本地邮件expires_at=None保持原存档，原版展示expireAt用既有客户端支持上界MAX_TIMESTAMP（UTC+8的9999-12-31最后一秒），不把0伪装成永不过期；旧已领邮件未知领取时间保持None，线端receiveAt=0。它们是本地兼容策略，不是官方永久信封快照，原版日期表现未验。客户端from是时间提示，实际投递/过期依据服务器时间，不按from猜创建下限。每类列表每请求最多1000为本地边界。

0053仅加mail_lifecycle_states空表，来源定义/数据身份/普通或系统分类、领取时间、旧已领标记、删除/到期墓碑独立保存；旧mails全部列行保持，不伪造历史领取时间。新领取/删除/过期与独立DomainEvent双向核对：删除来源行不能伪装成旧已领记录，删除事件也会在迁移前拒绝；坏外键、错误内容或时间及缺表只读拒绝。成功同步、元信息查询、首页推送和UNREAD_MAILS状态刷新均可确认过期；确认后的到期和删除不因回拨恢复。失败请求的事务仍整体回滚。

已接真实/mail/getMetaInfoList、listMailBox、receiveMail、receiveAllMail、removeAllReceivedMail。元信息result列表单独组装；其他按PlayerDeltaResponse返回，领取items包含实际获得/重复获得的干员结果。普通/系统分类只引用账号拥有记录；空选择不会变成领取/删除所有邮件。单封与批量的账号级收据按具体邮件集合隔离，重登复用序号处理另一封不会冲突；源状态再防原版/本地接口交叉重复发奖。local/v1旧过期MAIL_EXPIRED/400保留，且能领取本账号已有系统分类邮件。

邮件普通物品、货币、干员、服装、家具和匹配限时寻访券使用共享获得服务；邮件券与活动券来源合并核最低信用，不能一份信用重复支撑两种来源。AP药、头像/背景/名片及固定包邮件仍缺独立来源或期限合同，明确501回滚资格；不作为普通永久库存发出。问卷及收藏邮件独立玩法同样明确501，没有空列表假装收藏解锁已完成。实际官方活动投递清单未接，不能从签到/LOGIN_ONLY自动推断。

管理账号接口新增邮件领取/删除/确认到期时间；邮件页显示状态及对应时间，旧邮件和删除记录保留。11相关Python文件Ruff与Node --check通过83b1bb/0；管理浏览器页面视觉仍未验，后台检查不代替画面。

当前46新增用例与27受影响旧用例共73不同通过，六阶段89执行、88成功；不是一批73全绿。1个新增包装用例复用两项旧推送/状态合同，不额外重复计数。首批29过1败（85811终态749ad5/1）：测试把真实随机本地UID错当1，已按syncData.status.uid定向修正1过e16f3b/0，未修改用户ID迎合测试。独立来源/事件准入15过ce173a/0；通知到期/系统分类/空集合/非法奖励等13过24ea59/0；本地兼容2过24bb17/0；25 LOGIN_ONLY、2外观迁移/恢复及1新收藏未实现分支共28过46222终态ca90e4/0。当前原单一到期检查已扩为meta/status/push三个参数用例，旧无后缀通过ID不重复计入当前集合。完整聚合在.cache/gacha-20261214/native-mail-checks-summary-v2.json。

实现首个大补丁因同一路径同时Delete/Add被apply_patch验证拒绝，所有文件均未落盘，e2335e只读Git/文件核对后改为单次Update；没有声称原补丁已应用。一次错误读取services/admin.py未改文件，实际目录由rg定位为terralocal/admin。Ruff一次导入排序已修正。以上失败/首次UID测试目录均保留。

两实际21/23表配置从上一105表外观副本复制，迁移仅变版本并加一空表，全部旧105表业务列/行不变。每档13 ASGI：元信息/正文、单领及重登原seq、批领券/券支十连、本地重复、外国账号404、未实现药501、删除、首页状态确认过期、回拨元信息及领取过期409；合计26请求（20正常200，2预期404/2预期501/2预期409）。每档实际邮件供券十连10次、不手工补钱包；但邮件本身是明确本地QA夹具，非官方自然投递。领取/删除/确认到期的管理字段核过，旧原包/外观来源不改。各106表全部列/行及两个完整用户视图cold与新项目内SQL完整Runtime恢复相等，51415终态2153c0/0，mail-runtime-v1/verification.json。晚加本地系统分类/旧错误兼容仅定向2用例，未重领上述邮件。

0原版/Android/管理浏览器输入、0重打旧关、0现用保存/旧发行修改；没有新REA进程、文件SHA、远程文件回读、下载比较或下载恢复。下一及时上传本批源码/失败/验证，再继续具体官方活动邮件投递、药/外观/包/收藏来源、专用管理与新EXE及其他完整模式。完整交付、断网Golden/两小时/性能/HarmonyOS仍未完成。


邮件聚合器v1因ElementTree的Element真假判断把无子节点failure当False，导致阶段列表把首批误写30过0败；声明的88成功/1 UID失败及实际XML不变。现v2明确检查failure/error是否存在，独立重读全部XML证明首批29过1败、总88成功/1败和当前46用例均已有通过，原v1摘要保留，未重跑测试。权威聚合native-mail-checks-summary-v2.json。


2026-12-14 原版基础邮件源码8167dea87cba9439ca74b208d269f4f0c46976fc已上传Public MIT main095953d90f46b15c79e60b9e172b2d4d6990cd14，tree9ed8620e8cfc7b714bb8007c27a02fc0c8fea48c，父f54191f。33对象/25新blob/39新Git对象扫描，1205源码/514完整历史、3631501字节增量，单次非强制CAS成功。原始批次与tree/commit/ref及publication-result.json在.cache/gacha-20261214/public-checkpoint-mail-v1；upload-latest保留旧raw后轮换。46新/27关联73不同通过、88成功/1历史UID夹具失败、聚合器v1失败识别修正且原v1保留、双档26ASGI/106表完整本地恢复、QA非官方投递及药/特殊拥有/包/问卷/收藏/原版/新EXE/完整目标缺口均已公开。只有实际上传回执，无文件SHA/远程文件回读/下载校验/下载恢复，不冒称远程恢复通过；旧最后验证指针/旧包/保存/失败/发行/Git历史保持。此晚到回执下个实质检查点收录，不递归纯回执发布；完整目标ACTIVE。
