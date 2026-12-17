# 危机合约第三季：三项事件写入来源与适配

完整目标ACTIVE。恢复基线源码7f3e9d8/public main688d60e；本轮不重复已过关卡或S2/S5结算，继续尚未准入的crisis_v2_03-01。当前处于实现/检查阶段，原版自然通关、新EXE与完整危机交付均未完成。

## 具体来源与研究边界

固定基础表所用a550f5e048bb94e7cdefc6eb97a4091f0c4c7add版本的第三季关卡和敌表确认enemy_1420_lrmm、enemy_1421_lrchld、enemy_1424_lrboom；主图覆盖StormAura.max_radius为3.2，不能把默认敌表的8.0直接用于本图。来源仅作研究，未导入或改写现用账号。

原APK基础敌人包与技能包未命中事件名；冻结资源清单实际另有36个enm_pfb逻辑包。首次取得本地缺少的这些公开资源，只记录取得回执，不执行文件SHA、签名/摘要、下载内容比较或下载恢复。第16号包具有三类敌人及一个lrboom外观变体，解析四个预制件的组件引用，追到bigstorm、stormcoord等效果模板。原始资源只在项目.cache，不进入源码或发行。

原APK内buff_template_data是BSON，8443项模板中三处动作直接含目标事件名。最初误按Lua加密包处理得到分组长度失败，随后识别BSON并独立解析；buff_table另一次BSON/AES假设分别失败，保留现场，不以该失败推断缺数据或继续猜解密。固定公开仓库excel/buff_table.json查询404，同样不作为玩法不存在证据。

复用既有REA完整M94598 Execute结果（.cache/crisis-20261127/mcp-s4-event-writer-20261127-v2/decoded-rpc-0005.c）及M66406累加证据，不重复运行已核方法或采页。字段偏移、native_rva查表确认GetStringOrDefault、GetIntOrDefault、Entity.get_id和日志累加调用；受界静态字面量阳性对照确认黑板键为key，SIMPLE格式为三个字段。loadKeyFromBlackBoard=true使用黑板key覆盖、缺省取模板_key；未声称所有运行时Hotfix或动态覆盖均已还原。

| 事件 | 实际模板/时机 | 记录意义 |
|---|---|---|
| lrmm_max_radius | enemy_lrmm[stormCtrl]的ON_BUFF_TRIGGER，半径当前值达到max_radius后 | BUFF_OWNER实体的累计触发次数，不是半径数值 |
| lrboom_slain | enemy_bigstorm[killLrboom]的ON_BUFF_START，检查目标特定标记后、InstantKill前 | 该效果的特定击杀次数，不以所有HP_ZERO替代 |
| lrchld_push | enemy_stormcoord[lock_hp]的ON_GAME_OVER，起止格曼哈顿距离至少3后 | 达标实体累计次数，不是位移格数 |

三项均SIMPLE、additionValue=1、目标BUFF_OWNER、countInHostIfToken=false。三季信息源实际组合为EventMore/lrmm_max_radius/1、EventLess/lrboom_slain/0、EventMore/lrchld_push/1，只开放这些已见组合。条件性不触发不会写该项；沿用明确本地政策，在已有COST结束标记后将这类条件事件缺席视为零，缺结束标记仍不可用，不冒称官方服务端源码。

## 实现与待验

新增selected-counters-v4，仅新第三季规则选用；v1/v2/v3旧选择集、指纹和封存收据解释保持。三项强制SIMPLE/非空实体/有界非负整数，按实体累计；拒绝重复键、超限、别池或空实体。未知事件和未见条件组合继续拒绝。适配检查及实际数据后台事务证据待补，不将源码加入白名单当作原版玩法已通过。

研究证据在.cache/crisis-20261217/s3-event-research-v1：关卡/敌表、enemy-bundles-v1各首次取得回执和解析、enemy-trees-v1、buff-templates-v1/v2与两个buff-table失败、action-literals-v1.json及各输出。没有Android/管理页面输入、新原版游戏、文件SHA或任何下载校验；当前保存/资源配置/旧发行/Git历史保持。

## 源码检查与实际后台结果

2026-12-17 第三季事件来源已定位并接selected-counters-v4：原APK BSON8443模板中的三处动作与既有完整REA M94598/66406相接，静态字面量核黑板key缺省和SIMPLE实体格式。lrmm是最大半径达标触发次数，lrboom是风暴特定击杀，lrchld是终局位移至少3格后的达标次数，不以半径/通用HP_ZERO/位移数替代。仅接实际EventMore两项/EventLess一项，严格实体/池/非负整数及总量，旧v1/v2/v3保持。44新/87相关共131不同检查全部通过，5Python Ruff/空白检查过；初次E731仅测试helper等价改def。实际隔离档1新S3会话/8ASGI（5正常、2预期400、1预期409）、三评语/完整delta/同新seq重试、3拒绝全111表回滚、全部旧行/回执保持和cold/新本地SQL Runtime恢复通过，94712/a3b700/0。三季规则准入14到15/15，不等于原版15图游玩。首次取得36逻辑包，第16定位目标，原始资源/数据仅本地；BSON/AES误判、buff_table两格式失败和GitHub路径404均保留，未据阴性猜规则。0新原版/Android/管理输入、新REA进程、EXE、文件SHA或下载校验。当前保存/旧失败/发行/Git历史保持，源码0057不变，完整原版/精确商店/其他模式与成熟交付未完成，完整目标ACTIVE。本批准备提交及时上传。

两份JUnit分别127及4，131不同/131执行，pytest零失败；有一项既有Starlette/httpx弃用提示。Ruff先出现测试helper的E731，等价改为def后五文件全部通过，不为样式变化重跑已过业务。实际三类拒绝为缺COST结束标记、空实体和已结算后修改计数；均核全部111表不变。旧S2/S5成功战斗及所有来源行没有改写，没有再开旧地图或重复旧游戏。当前候选尚未进入旧EXE或现用存档，上传回执后续单独登记。

## 公开检查点

2026-12-17 第三季事件源码bfd274a已上传Public MIT main857767b，tree23cae2e/父688d60e。25上传对象/1252自有源码文件/521完整开发历史、3854934字节历史包；27新Git对象/17新blob的路径与凭据样式扫描通过。blob批次/tree/commit/ref实际回执在.cache/crisis-20261217/public-checkpoint-storm-events-v1，单次非强制CAS成功。131不同检查、5Python Ruff、1新S3构造日志会话/8ASGI、15/15规则准入、111表本地恢复及全部研究失败/未完范围已上传。首次大体积本地Node读取桥返回Transport closed，后续小探针仍关闭；无远程mutation发生于该桥。改用已知本地CLI分306片收取终态再组装准备内容，未重试任何GitHub mutation或游戏。upload-latest保留旧raw后轮换，旧heartbeat/资源/保存/发行/Git历史保持。仅上传回执，无文件SHA、远程文件回读、下载校验或下载恢复，不冒称恢复通过；完整原版/精确商店/新EXE与全部成熟目标仍未完成，ACTIVE。晚到回执随下个实质点收录。
