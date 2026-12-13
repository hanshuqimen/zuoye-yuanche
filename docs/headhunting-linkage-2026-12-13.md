# 联动寻访：实现与验收范围

完整目标 ACTIVE，未成熟交付。本阶段在 119 期既有及 26 期限定之后接入冻结的 9 期 LINKAGE。源码已加入三种明确规则、独立卡池保底、原版嵌套同步、普通/专用券支付及只读存档准入；原版画面、自然赠券和新 EXE 尚未验收。

## 依据及规则边界

按具体池 ID、规则 ID、导入配置和开放窗口绑定，不能用同名原期公告覆盖复刻。九期均明确首十抽保障，详情中五星/六星提升各占对应稀有度一半；不产出限定寻访契约，不附加每日免费或300次额外领取。

| 实际池 | 冻结规则 | 业务依据 |
|---|---|---|
| LINKAGE_17_0_1 | LINKAGE_R6_01 | [2021 灰烬原期](https://ak.hypergryph.com/news/2021037150.html)：首次120次内目标、首次联动五星后下一名五星为另一位，仅一次 |
| LINKAGE_36_0_1 | LINKAGE_MH_01 | [2023 夜刀原期](https://ak.hypergryph.com/news/2023033630.html)：首次120次目标，仅一次；单五星提升 |
| LINKAGE_48_0_1 | LINKAGE_R6_01 | [2024 艾拉](https://ak.hypergryph.com/news/2024021707.html)：首次120次及双五星一次保障 |
| LINKAGE_48_0_3 | LINKAGE_R6_01 | [2024 灰烬复刻](https://ak.hypergryph.com/news/2024031976)：本期独立首次120次及双五星保障 |
| LINKAGE_54_0_1 | LINKAGE_R6_01 | [玛露西尔](https://ak.hypergryph.com/news/4964.html)：首次120次及双五星保障 |
| LINKAGE_65_0_1 | LINKAGE_R6_01 | [丰川祥子](https://ak.hypergryph.com/news/0721.html)：首次120次及双五星保障 |
| LINKAGE_74_0_1 | LINKAGE_LOOP6_NEW5 | [焰狐龙梓兰](https://ak.hypergryph.com/news/7377)：循环120，每次获得目标后重计；前50次未获提升五星，下一名五星必为提升 |
| LINKAGE_74_0_3 | LINKAGE_LOOP6_NEW5 | [2026 夜刀复刻](https://ak.hypergryph.com/news/9699.html)：采用循环120及50次五星规则，不能复用2023一次规则 |
| LINKAGE_77_0_1 | LINKAGE_LOOP6_NEW5 | [结城理](https://ak.hypergryph.com/news/1457)：循环120、50次五星及双五星一次保障 |

50次规则不把第51抽强制变为五星；只影响下一次实际抽出的五星。自然获得目标六星会重置循环计数，普通非目标六星不会。六星递增概率沿既有抽选器，每个具体联动池独立，不按共享 rule ID 合并，不把复刻继承为旧期进度。九期当前日历均已关闭，实档检查只能使用明确历史 QA 时钟。

## 客户端消费者

复用既有 REA 恢复的 libtprt 页面转换，在缓存的冻结 ELF/元数据中定向读取消费者；没有新 REA/Ghidra 进程、文件 SHA、APK 重验、原版进程或当前用户存档访问。这些是既有候选代码页依据，不能冒称本轮已验证运行时热修复或原版画面。

M116166 先以 pool ID 读取 PlayerGacha.linkage，再以该定义 offset0x88 的 linkageRuleId 读取内部对象。旧版 M137252/M137260 读取 must6，并用 guaranteeTarget6Count 减 M116171 的 normal.cnt 得剩余次数；因此只对 LINKAGE 保留完整 cnt，不再截到首十抽计数。R6 的 next5 在初始为空状态时为真，首次提升五星后给另一位 next5Char，兑现后隐藏。

新版 M137274/M137280 读取 must6Count、must6Char、next5、next5Char；空状态的计数/目标来自 loopTarget6Count/guaranteeTarget6Char。next5Char 实际按逗号分割，线上传字符串，不传数组。M137271 恒显示循环面板，不使用 HasMust6；没有官方对象快照证明该未使用布尔的服务器语义，当前省略 must6，M219145 缺键默认 false。后续若取得运行时反例，按独立版本处理。

字段常量通过实际字段 token、默认值区及 XOR66 后的压缩长度串相互核对。记录在 `.cache/gacha-20261213/linkage-research-v1/decoded-keys.json`；消费者证据为 linkage-{helpers,count,legacy-callers,loop-callers}-v1。官方九页在 linkage-sources-v2/acquisition.json；v1 的404与同名复刻误匹配候选保留，不作为最终依据。

## 实现、事务和存档

新增 LinkageProgress 独立领域对象，从账号按顺序的 GachaHistory 恢复目标次数、首位提升五星、第二位保障及六星尾计数；沿用持久化 HeadHuntingBanner 的完整规则绑定和每池独立 GachaPity。schema 仍0049，没有 DDL 或向旧保存补造已抽/已领进度。

抽取复用普通获得、单/十连扣款、限时联动券来源、收据、事件与增量事务。启动前以只读连接核对历史/池/保底/绑定/时间，拒绝丢失记录和变更过的规则；同一事务失败会回滚资源、干员、历史和保底。倒序追加历史的拒绝是明确本地时钟策略，不冒称官方服务端实现。随机算法继续使用既有版本化本地策略。

## 检查与阶段状态

当前51个新增不同检查有通过证据：26规则/序列、23事务，再补2个首十抽参数拒绝；严格收紧后定向复验4个受影响的有效目录。另2个限定寻访共享流程通过，未重跑全部旧测试或游玩。证据：linkage-rules-v1.xml（846772/0）、linkage-transactions-v1.xml（8009最终4adce8/0）、linkage-first-ten-and-shared-v1.xml（adce45/0）。Ruff已通过此前7文件及新事务文件，提交前补最终受影响集合。

两份实际21/23表配置编译均154期、9联动，旧145期完整绑定逐对象保持，38e22c/0。实档v1首档已完成9详情、4普通十连、专用单/十连和一次重试共16 ASGI请求，51条抽取/6收据，随后恢复工具误访问21表档没有导入的 crisis_v2_server_table 而退出1（35b473）。该错误在验收工具，不增加产品默认危机表；v1目录与脚本保留。下一仅续首档恢复，再处理尚未执行的第二档，不重放首档请求。

### 实档续验完成

v2 只读分叉首档失败现场，21表档按实际未导入危机数据处理，没有补默认表；0新请求完成原51抽/6收据、冷启动与99表新Runtime恢复，所有表列完整相等。随后第二个23表档执行尚未运行的16请求/51抽/6收据；危机数据实际存在，按当前时钟准确派生全部旧日历字段和相应账号revision加一，完整99表比较，不跳过表或列。74621最终e3bd58/0；总计32个ASGI请求（每档9详情/4普通十连/专用单及十连/一次重试），没有重打关卡或重放首档已过请求。当前实际数据证据为 `.cache/gacha-20261213/linkage-runtime-v2/verification.json`，v1失败现场完整保留。

两个实际档加入规则时旧99表所有行保持，原145期编译规则完整相等；仅新QA账号获得明确测试余额/券，联动抽取不生成LIMITED来源或契约。原生输入、现用用户保存和旧发行均未修改。源码没有DDL，schema仍0049。自然赠券未实现，显式QA发券不能记作活动正常赠送。

随后增加受影响普通单UP的150次未中、待兑现及下一六星兑现检查，7391d6/0；当前共52个新增不同检查（51联动专用及1共享单UP回归），另2个既有限定检查，合计54个不同当前检查有分阶段通过证据。4个目录检查只因首十抽参数收紧而必要复验，不重复计数。最终8文件Ruff d8e822/0及新增单UP检查后的事务文件Ruff7391d6/0通过，未重跑未受影响旧检查。

记录的其他研究工具失败包括不存在路径的定向读取（未改文件）、两个错误PRTS标题访问及旧同名原期候选；最终9页均取得对应官方来源，不用这些失败结果填规则。没有计算文件SHA、下载校验或下载恢复；本地SQL存档恢复是隔离验收，不是远程下载验收。

本阶段源码准备及时公开，只按实际上传回执登记。仍缺自然事件/登录赠券、原版动态提示和画面、新 Windows 发行及全部其他模式/最终稳定性验收；REA未完整逆向全部游戏函数。

已准备本地独立目录 `data/prepared-headhunting/20261213-linkage154/{1,2}/headhunting_rules.json`，保留旧145目录与现用配置。目录含本地名单，不进Git；上传只含自有实现、合成测试、研究结论与完整自有源码历史。

## 公开检查点回执

源码876b88c8284960b4cf92b29476ac8afd17b16bee已上传[Public MIT main3a902cec373e5b2553f0a9ac77efb6b8a2286d2a](https://github.com/hanshuqimen/zuoye-yuanche/commit/3a902cec373e5b2553f0a9ac77efb6b8a2286d2a)，tree95a9b0c4f13fee546798448a5c82aae0a989c8c5/父68d05f4。29上传对象、21新blob/32新Git对象扫描，1172源文件/510完整历史，增量history/source-updates-876b88c.bundle为3176426字节，单次非强制CAS。证据.cache/gacha-20261213/public-checkpoint-linkage-v1/publication-result.json；upload-latest旧raw保留后更新，02b0f6/0。只有实际对象创建与分支更新回执，无远程文件回读/文件SHA/下载校验/下载恢复，不宣称远程恢复已验证。旧最后验证指针、旧包/保存/失败/发行/Git历史保持；这段晚到回执随下一实质检查点收录，不递归发布纯回执。
