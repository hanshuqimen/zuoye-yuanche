# 日周积分领奖契约研究（尚未实现交易）

后续0063后台实现见[交易报告](periodic-mission-rewards-2026-12-19.md)。本文“尚未实现”描述研究阶段；当前实现、验证及待验边界以新报告和账本STATE为准，旧依据与冲突记录保留。

完整后台目标继续ACTIVE。本报告接续已经提交上传的0062日周计数，不把协议研究算作领奖实现。当前周期`confirmMission`仍拒绝，`autoConfirmMissions`和`exchangeMissionRewards`尚未接入；现用存档及0042旧EXE保持。

## 本次新增依据

匹配国服Android 2.7.71的既有明文元数据已确认：

- `ConfirmMissionRequest.missionId:string`；响应仅继承PlayerDeltaResponse。
- `AutoConfirmMissionsRequest.type:MissionType`；响应额外有`items:List<ItemBundle>`。
- `ExchangeMissionRewardsRequest.targetRewardsId:string`；响应仅继承PlayerDeltaResponse。
- `MissionDailyRewards`包含`dailyPoint:int`、`weeklyPoint:int`和分类/奖励ID的双层整数字典。
- `DailyMissionRewardTask.Data`另有`rewardState:int`、`completePoints:int`、`isGetable:bool`。这些名称不单独证明所有非零整数的含义。

本次使用既有只读SQLite索引，没有启动REA、Android或新内存采集，也没有执行保护代码解码。相关消费者方法在索引中标记为body-protected，未从地址或字段名称伪造完整函数语义。原数据及本地元数据证据不进入Git。

公开历史客户端封装[请求定义](https://github.com/Rhine-Department-0xf/Rhine-DFramwork/blob/0909d49dc3077e499c6656750e19fa1b59068bf1/client/api/game_server/mission.py)独立使用：

- `/mission/confirmMission`领取单任务。
- `/mission/autoConfirmMissions`接收分类字符串，如`DAILY`。
- `/mission/exchangeMissionRewards`接收`targetRewardsId`，逐档兑换后使用返回的playerDataDelta更新本地状态。

同一封装的[奖励模型](https://github.com/Rhine-Department-0xf/Rhine-DFramwork/blob/0909d49dc3077e499c6656750e19fa1b59068bf1/client/data_model/mission.py)分别读取分类积分和奖励整数状态：非零状态表示已兑换；兑换需要足够积分、未兑换且前一档已兑换。结合匹配表中逐档成本，支持下一阶段采用“未消费积分＋独立已兑换标记”的模型。值1的实际V077原版消费仍待验收，不能把历史第三方封装称作当前官服响应抓包。

## 参考冲突及排除

[DoctorateTs处理器](https://github.com/Tsuikyuu/DoctorateTs/blob/744ea14305ee4453b13eb91a7e387f2ec51b01fb/app/game/manager/mission.ts)在每日任务确认时自动扣点并把奖励置1，但周任务和独立兑换又不具有同等完整检查；不能直接移植其行为。

[LocalArknights处理器](https://github.com/loongling/LocalArknights/blob/217e76c1725e293ada213ccd8ccb78ec2fdc8400/src/main/java/com/hypergryph/arknights/game/mission.java)记录了较新2.8.01客户端在单独兑换路由消费积分的修正。该项目兼容多种请求别名，版本也不同，不据此接受当前契约没有的`rewardId/index/indexList`等字段。

[另一份公开API说明](https://github.com/Tim23333/Arknights_timer/blob/692131f58311e779a045643638893242eff10b77/ark_api_docs/13_mail_mission.md)把兑换请求写成`missionId`，与本地既有类型和历史客户端封装相冲突，已排除此字段示例；其中响应示例也不覆盖匹配类型，不作为新增响应字段依据。

[PRTS任务列表](https://prts.wiki/w/任务列表)说明奖励逐层达标后自动领取，这描述游戏体验，不单独证明服务端应该在`confirmMission`内部发完所有档位。客户端逐档调用兑换也能形成自动领取体验。当前不从这段文字推出后台自动兑换。

本次没有复制第三方实现或把第三方文件提交到MIT源码。

## 匹配GameData及药品依赖

已验V077/77.6.0原有GameData在本阶段固定历史时钟选择`reward_daily_g_71`10档、`reward_weekly_g_4`13档；23档包含AP_SUPPLY、CARD_EXP、DIAMOND_SHD、EXTERMINATION_AGENT、GOLD、LGG_SHD、MATERIAL及TKT_RECRUIT。目录覆盖不表示全部历史组当前开放。

周常第6档`reward_weekly_406`和第11档`reward_weekly_411`各发一份`ap_supply_lt_120`，另分别含材料和作战记录。领取需要独立药品实例、明确恢复量/期限、消耗与到期守恒、混合奖励原子提交及冷启动预检。现有Context明确拒绝把AP_SUPPLY发成普通库存；不得绕过该保护，也不把周常来源伪装为活动或邮件来源。

PRTS给出理智浓缩液期限为领取之日后第二个周一04:00。周一00:00—04:00的精确归属及最大客户端日期溢出仍需针对来源验证，不能把活动药的固定截止时间直接套用。恢复量应取匹配item_table.apSupplies，而不是从物品名猜值。

两次过滤空结果均已纠正：真实奖励组ID含`g_71/g_4`而非`g71/g4`；筛选`supply`不会匹配`apSupplies`。空结果不表示组/药品规则不存在。读取不存在的旧猜测文件路径仅作为检索失败保留，不作为游戏缺失依据。

## 可重复的后续实施

1. 接独立任务积分领取和分档兑换记录，绑定UID、GameData、周期分配、源计数事件、具体任务/档位及时间；旧claimed计数不追补未知历史积分。
2. 单领和批领按真实前置关系推进，已有累计事实不能因前置刚领取而丢失；积分只增加一次。任务响应、批领items与兑换响应分别按匹配类型组装。
3. 独立兑换验证当前分类、当前周期/开放组、前档和余额；扣点、标记、正常奖励和药品实例必须同事务。并发、换会话或新键重试均不重复发奖。
4. 药品接独立来源、原版useItem、同步、到期、只读预检及恢复候选保护。先证明周一边界再开放对应药品档，不能只把普通货币档通过写成周常完整。
5. 新增有意义的事务/反例检查及一次匹配真实GameData隔离流程；不重玩原版旧关，不重跑未受影响的检查。随后及时提交上传，仅记实际上传回执，不做文件SHA或下载校验。

本地入口：`.cache/social-missions-20261219/native-contracts-v1.json`、`reward-ui-metadata-v1.json`、`reward-tier-source-v1.json`。公开研究只保留本报告的协议事实、链接和局限；没有读取官方账号认证或浏览器凭据。
