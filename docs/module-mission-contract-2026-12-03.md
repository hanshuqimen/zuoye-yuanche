# 模组任务参数与共享技能标识

本阶段修复普通战斗结算拒绝合法共享技能ID的问题，并为冻结数据的模组任务增加不可变定义、逐模板参数及引用校验。119项定向检查通过，两份实际GameData的完整verify通过。没有新增任务进度、模组解锁成功接口、数据库迁移或发行物；完整后台、所有模式与最终交付继续未完成。

## 实际缺陷与修复

此前选定技能计数沿用了角色ID的字符集合，拒绝带方括号的共享技能变体。这会使合法技能计数触发INVALID_BATTLE_USAGE_STATS，而不是正常保存战斗结算。本地自有加密夹具用`skill_authored[2]`先复现拒绝，修复后该ID原样进入usage_stats；没有去掉后缀、合并变体或因为ID格式有效而认定干员所有权。

共享校验只扩展技能ID，角色ID、计数边界、重复键、版本及规范hash检查保持。匹配主配置的skill_table有1,811个键，其中26个含方括号后缀，最长23字符；逐个通过新语法，三份调查输入SHA保持。空后缀、负数后缀、后缀后的额外文字及多重方括号仍拒绝。

此前GameData可接纳不可计算的模组任务阈值。先行自有坏阈值用例实际DID NOT RAISE/退出1；现在导入和verify经ModuleMissionCatalog核对已适配模板、参数数量/类型、计数、技能与关卡引用、任务所属、唯一反向引用、跳转一致性、描述和排序。失败导入保持原缓存逐文件字节，冷加载仍能读取上一有效目录。

## 参数、目标与反例

冻结uniequip_table共956条任务，声明32个模板。计数型模板按自己的target位置解析，指定关卡型按描述表达一次符合要求的通关，星级、技能次数等保留为条件。指定关卡target=1是本地定义对源任务描述的解释，尚无官方保存target的原生回读；不能把最后一个参数或三星要求统一用作累计目标。

首版解析器错误地把技能、部署对象、击杀对象及职业选择器当单一标识，并把部分选择器误当所属干员。实际614版本verify拒绝有效数据，调查保存22个参数反例、9个所属推断反例和3个复合技能引用。已撤回这两项假设：角色/召唤物/职业和技能的分号选择器分别保存为有序元组，特定击杀模板的逗号选择器单独解析；所属身份取模组声明的tmplId或charId，而非复合计数选择器。模板所有权的自有夹具也同步维护其任务参数，没有放宽模板引用校验。

技能、关卡、所属模组及显式owner引用有上述校验；事件键和尚未求值的复合限制保留原值，不宣称全部事件/召唤物业务规则已经绑定。目录解析不决定账号分配、当前开放状态、演习/放弃累计资格或奖励。

## 当前验证范围

最新module-missions-after-v3实际119通过、16个未受本次变更影响的普通HTTP用例不复跑：33条新任务目录用例、22条既有模组目录、2条GameData、25条完整性、36条计数解析及1条加密HTTP结算。相对阶段前新增39条，复验80条既有相关检查；Ruff通过。真实客户端、模拟器及现用存档没有操作，HTTP夹具均为自有合成数据。

两实际版本614abf4e/20表和f44199a7/18表完整verify及任务目录解析各956/32，21/19个源文件前后SHA保持。主配置79条EquipmentSkillCastStage分属31条MAIN/NORMAL/NONE、33条ACTIVITY、4条SUB和11条MAIN/NORMAL/NORMAL；这只是数据分类，不证明当前账号/时间可进入，也不把全部任务当成当前普通主线入口已经支持。

旧失败保留：首目录测试22过/1模板夹具失败，更新tmplId后也应同步任务owner；之后只复验相关3例通过，再扩展到上述119。实际数据首版误拒、共享技能旧规则拒绝及先行坏阈值未拒均保留。目录复核文档首次追加CRLF被git diff --check拒绝，修正新增行后通过；三个只读研究路径查找不存在的本地文件，未产生或改写对应文件，不能作为程序失败或验证结果。

## 客户端依据及未完成资格

冻结2.7.71元数据声明PlayerDataModel.equipment、PlayerEquipment.missions及PlayerEquipMission.value/target。既有REA的M117732读取任务记录比较value与target，缺失记录的UI行为不能用作服务端已完成证明。

本批admission-v1四个完整方法M27568/27569/27570/27571共1,936字节，REA正常退出、public status/close成功、片段保持。查询列表优先使用非空模板ID，IsValidEquipForChar比较模组声明身份；这些查询不证明任务时间或模式资格。

qualification-v2的M28650/117185/117186/117731四个方法共1,024字节成功，首M33078因provider_timeout没有结果；wrapper及REA子进程退出0、public close成功，失败请求原文保留，不能把会话正常关闭当成五个方法均成功。M28650读取装备可用状态的两个布尔字段，资料页预检与解锁任务列表构造各有独立消费者，尚未据此引入累计规则。

qualification-v3在v2实际终止后只重查失败目标M33078，取得该740字节候选边界的REA结果；8188实际退出0、子0/public status-close/片段SHA保持，无需会话内重试。尝试在v2关闭前加入重试时已发现队列越过预定位置，未修改旧队列或重启活会话。M33078的回退调用0x4416bc4未展开，结果不证明任务累计阶段或时间规则。当前没有本批拥有REA会话运行，前次超时不因此被改写为成功；本批共9个不同方法涉及3,700个候选边界字节，不代表全库或官方后台已还原。

官方公告检索取得[特限模组无解锁任务的说明](https://ak.hypergryph.com/news/0787)及[部分任务计数修复公告](https://ak.hypergryph.com/news/2024041098)，但未取得足以规定普通任务累计起点、演习/放弃和全模式资格的一手说明；本次不采用搜索结果中的玩家攻略作为实现依据。当前冻结hasUnlockMission仍以具体导入表为准，不因后续版本公告改变旧版目录。

下一继续绑定账号所有权、初始模组系统/模板资格、当前模式及开始时编队快照，接明确任务族的持久化、重试/并发和同步，再做解锁材料事务及选择/升级、战斗和助战。上述目录和计数保存不等于模组系统已可用，旧Windows候选不含本阶段修改。

## 本地证据

均在项目.cache/crisis-20261203：module-missions-before-v1、usage-skill-ids-before-v1、module-missions-after-v1/v2/v3（pytest、JUnit、退出码、全技能及测试分组摘要）、module-missions-real-v1（错误假设及真实反例、原文件）、module-missions-real-v2（两实际版本verify和SHA）、module-mission-admission-v1（完整模板参数调查/字段声明）；rea/mcp-module-mission-admission-20261203-v1、rea/mcp-module-mission-qualification-20261203-v2及后续v3为REA片段/原始RPC/失败/收尾。官方材料、完整或派生代码、GameData、日志及第三方工具仅本地，不入公开Git。

## 本阶段公开恢复点

源码6bbb7c85dbc78caeaeba12c71374e197bd4e6eed已发布到[公开MIT提交d461ae4](https://github.com/hanshuqimen/zuoye-yuanche/commit/d461ae44cb3cd27df39eaeab78251af572fb3f8c)，树19f40425033ec6d9875b5be258c9569a25e55595，父04a5c42。29对象逐一核Git blob、27新增源码Blob扫描、独立树与非强推expected-SHA更新及Public/MIT/ref/commit回读通过。973公开文件、863源码和430完整开发提交实际匿名下载到项目内新目录并恢复，逐文件SHA-256/Git、双strict fsck和干净工作区通过，44622实际退出0。

增量history/source-updates-6bbb7c8.bundle为1,530,725字节，SHA-256 da36de476f83f1178587045de3793718bac373847b25514f9d74ecb88cd6b920，Git blob75f92b20a4e4e7e8a19225d903d8984cd9fe7304，仅需原始source-history-d40aee9.bundle。证据.cache/crisis-20261203/public-checkpoint-6bbb7c8-20261203-v1/的remote-readback、readback-verification、verifier-exec-result及latest-rotation-verification；两latest在真实恢复后轮换，旧原字节/历史/发行物保持。正常分支推送本次未尝试，使用已授权连接器，当前无发布准备失败或重复ref更新。

本点包含解析修复及119项检查、两真实版本、首反例和研究限制；没有新增任务进度、模组解锁成功接口、原版/模拟器输入或新EXE。此回执晚于本源码包，下一实质检查点收录，不发布纯回执递归包。
