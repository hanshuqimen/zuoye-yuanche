# 基建训练室契约与实施记录

2026-12-20 提交前源码审查补一处准备入口边界：已有孤立基建派驻、但无房间行时也必须在写准备事件前409拒绝，避免提交后才被同步预检拒绝。新增一项全表保持检查通过f4bc05/0，仅运行新项；累计44新/4关联48不同检查具通过证据，53成功执行与1旧夹具失败保留，晚改两Python Ruff过。最终摘要.cache/building-training-20261219/validation-summary-v2.json；实际13HTTP/两管理只读及129表证据不受该前置守卫影响，没有重跑。

## 2026-12-20 当前实际验证与交付范围

2026-12-20 标准训练0065工作区验证完成：独立房间/计划、四building接口、标准材料/时长、单并发/活动学员锁定、离线专精及一次完成事件、GUIDE操作次数、全量/增量、防重/并发/账号隔离、冷预检及候选恢复保护已接。管理干员页新增训练状态/记录和有原因/审计的本地准备入口，已到期管理视图只读，不冒充自然建造；全干员GM不能覆盖活动训练。43新/4关联47不同检查有通过证据，52成功执行和1历史布尔篡改未落盘夹具失败保留；14Python最终Ruff及JS语法过。实际V077同一新隔离候选129表，394干员2775段定义核对，13HTTP/9正常200/4预期409全表回滚；一次28800秒标准训练按QA调时离线完成，完成事件1次，运行中/完成后cold及新本地SQL副本、旧127表业务行/收据（版本戳和隔离时钟除外）、另账号和源底稿保持；管理追加2次只读账户检查不改129表。首次目录审计在0账号/0HTTP时遇char_4195_radian九段时间0/材料null，保留该失败并逐项列为未支持，未核其开放状态、没有补默认值；沿同一候选续验，未重发成功请求。房间/E2技能7/材料及时间推进均QA，非原版自然游玩。协助Buff/心情、形态训练、自然建造/电力、原版数字状态消费/页面视觉和新EXE未完，完整目标ACTIVE。源码准备及时公开，已上传仍7e0fd03/Publicd6e6074；旧12-06/schema0042发行/现用保存保持。全部新增仅项目内，0Android或浏览器/被阻止页面输入、保护代码解码、文件SHA和下载/下载恢复验收。

管理页面源码在干员页增加训练记录/准备表单；仅ASGI授权/CSRF/审计/只读业务与JS语法验证，未操作浏览器或确认视觉。只有标准无协助训练按上述范围通过，不称全基建或全部角色专精完成。原始未支持九段数据只保留本地，公开摘要给数量/依据缺口。

以下保留实施/初次检查和失败过程；较早“实际未执行”等表述仅代表当时。

## 2026-12-20 标准训练源码与定向检查

工作区新增0065_building_training及独立房间/计划两表，接入building/assignChar、upgradeSpecialization、completeUpgradeSpecialization、sync四路由和全量/增量同步。无协助者按匹配材料/时长扣费、单并发、活动学员锁定、到期/离线完成、专精加一级和SkillMasteryCompleted一次事件已接；GUIDE操作次数只消费真实完成事件，等级状态沿用独立来源。完成截止时间与离线观察/入账时间分别记录，不回拨全局事件时钟。回调时间期间读视图冻结至上次观察时间，改动计划409；不会重新计时或重复完成。

房间须明确本地准备并写GM审计，不能把它称作已自然建造。协助位当前明确501，未近似加速或心情；形态训练开始尚未接。准备房间、原版非零字段显示、完整基建UI/建造/电力及原版验收未完成。训练中全干员GM预设现在409，避免覆盖活动计划。原版候选状态数字仍来自已记录的非官方实现，不能称原版消费通过。

房间/计划绑定UID、具体数据、舱位、技能、费用时间及独立事件，冷启动和恢复候选在迁移/替换前只读检查；已完成技能的悬空时间、缺表/缺列、降版本但残留训练事件和重算快照后篡改材料均明确拒绝，不静默修复。旧0064仅加两张空表/升级版本，不自动采用旧基建或旧training_complete_at。

检查证据：.cache/building-training-20261219/checks-v1与checks-v2。首轮31项30过、1项布尔篡改夹具没有落盘：SQLAlchemy默认JSON比较把1与True判等，实际SQLite仍为整数1；因此并未构造声称的坏档。改成显式Core更新后只复验该项及受新增守卫影响范围，12项全部通过。累计37个不同检查有通过证据，42成功执行、1历史夹具失败保留。覆盖扣费/截止/三段专精、完整delta、防重/并发/跨登录、账号/UID/SDK隔离、回调时间、全部表回滚、冷重启、0064加表、坏档只读和恢复候选业务保护。恢复候选检查桩禁止文件SHA，不冒称完整备份文件验收。初次Ruff的1排序/2未用导入已纠正，13个Python文件最终Ruff通过。

还发生一次误猜gamedata/importer.py不存在，改为rg列举后核对实际repository.py；只确认合成目录的规范对象身份路径，不调用真实文件SHA入口。当前尚未执行实际V077新训练；下一用独立已接纳本地副本核对具体根技能/三段目录及一个标准训练，保留源保存和全部旧业务行，不重玩旧关。已上传仍7e0fd03，当前工作区未上传或打包。

## 实施前研究与计划（历史保留）

完整目标 ACTIVE。本批正在实施，训练交易尚未通过检查，不把研究、类型字段或第三方服务器代码当作已可用功能。已验源码仍7e0fd03/schema0064，旧EXE仍12-06/schema0042。开发和证据均在项目内。

## 明确依据

既有REA明文元数据及V077/77.6.0本地GameData确定：BuildingAssignCharRequest有roomSlotId和charInstIdList；building/upgradeSpecialization的UpdateSpecializationRequest仅有skillIndex；building/completeUpgradeSpecialization为空请求。响应只继承玩家增量。charBuild/upgradeSpecialization另有charInstId、skillIndex、targetLevel，不能据字段相似就当成同一路由。

匹配building_data.trainingData.phases给出各房间等级的专精上限；材料来自具体技能levelUpCostCond[].levelUpCost，时长来自lvlUpTime。它和普通技能升级的lvlUpCost键不同。房间还受具体布局舱室、容量和建造前置限制，不能由默认对象推断已经建成。

[训练室规则](https://prts.wiki/w/%E8%AE%AD%E7%BB%83%E5%AE%A4)交叉确认无协助者也能训练，只有协助位消耗心情；活动中的学员不能移出，同一时间只有一个计划。协助位有基础加速及额外技能效果，不能只填固定速度冒称全部加速已实现。该页公开修订448313与本地冻结版本资料分开，原版非零字段消费仍待验证。

只读[Rhine历史包装](https://github.com/Rhine-Department-0xf/Rhine-DFramwork/blob/0909d49dc3077e499c6656750e19fa1b59068bf1/client/data_model/building.py)交叉房间桶使用TRAINING等类型字符串；[LocalArknights训练实现](https://github.com/loongling/LocalArknights/blob/217e76c1725e293ada213ccd8ccb78ec2fdc8400/src/main/java/com/hypergryph/arknights/game/building.java)作为非官方参考。后者有静默修复/缺表默认值、不同版本及额外字段，不能直接移植或作为原服响应证明。未在读取的charBuild.java找到对应独立upgradeSpecialization方法，保留该路由语义缺口，不猜别名。DoctorateTs所读building文件没有训练实现，不以此推断整个仓库没有。

## 本地证据及研究纠偏

.cache/building-training-20261219/plain-input-shape-v1.json、plain-training-fields-v1.json、plain-assignment-layout-v1.json记录匹配表和明文类型。没有读取受保护函数体、执行新解码、Android或管理界面输入，也没有文件SHA或下载校验。

布局舱室不直接包含TRAINING字符串，需按房间类别和尺寸核对；单次字符串过滤为空不能推出没有训练室舱位。humanResourceLimit为4320000，不能凭字段名当成全部干员心情上限；现阶段不据它改写旧morale保存。trainingBonusMax同样不替代明确的phases[].specSkillLvlLimit。元数据只记录枚举字段名，没有常量值表；状态码候选来自公开非官方实现，原版消费仍待验。

研究时一次误猜services/management.py路径不存在，已改用实际文件清单。一次搜索误命中无关造船文章已排除。一次完整第三方源码输出过长，后续只取与本批契约有关片段，不把它收进项目源码或公开记录。

## 实施范围及下一步

先实现匹配目录、明确绑定的训练室/训练记录、无协助者标准计时、费用/解锁条件、单并发、完成一次且只发一次事件、重试/账号隔离、冷启动及候选恢复保护。房间先采用有审计的本地准备入口供隔离验收，不能把它称作自然建造；完整建造/升级/电力、派驻、协助Buff/心情和全基建UI继续作为完整目标推进。

运行测试前加载tools/env.ps1，每次新basetemp；实际数据使用已接受本地副本，不计算文件SHA、不做任何下载校验。旧保存、发行物、失败和Git保持。验证前所有实现仍为未验工作区。
