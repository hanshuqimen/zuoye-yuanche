# 会客室线索：匹配来源与明文接口研究

本轮开始源码目录接线：MeetingRules和可选clue_data导入校验/Runtime目录已在工作区，尚未验证或上传。已进一步核49条为7类型各7个number；类型的clueNumber与记录number分别保存，不强制相等或删除其余记录。以下研究起点保留，新的检查结果随后追加；玩家事务、领取及共享计时尚未实现。

完整目标ACTIVE。普通新基建联合消费者源码6fcb1bb已据实际回执上传Public MIT main3413991，办公室保存9d024ce/main068fda2检查点保留。本阶段继续会客室线索及技能消费者；当前只有研究和来源取得，尚未增加游戏接口、玩家线索钱包、迁移或联合时钟消费者，不称玩法完成。

## 已确认的当前缺口

当前玩家配置为V077/77.6.0、Change123576/2026-09-17，导入23表的既有来源为local-pinned-a550f5e-retro-schema-v1。其manifest没有clue_data，gamedata_const亦未提供本批查找的线索参数。building_data中正确字段是meetingData：basicSpeedBuff为0.05，三个阶段gatheringSpeed均100、maxVisitorNum均10，friendSlotInc分别10/20/35。先前读取顶层clueData得到null，只是键不存在，不能据此推断整个会客室没有规则。

现有Building.clues仅为旧聚合映射，由push flags读取；原版MEETING目前主要投影空房间对象，未发现收集/摆放/领取/赠送的领域事务或路由。旧映射不能作为原版逐条线索库存和来源的替代。已有普通助战信用来源另见[social-credit](social-credit-2026-12-18.md)，其中30/20不能推广为线索奖励。

## 新取得的明文数据来源

沿[兼容记录](compatibility.md)已有的不可变revision，从[同一revision的clue_data.json](https://github.com/Kengxxiao/ArknightsGameData/blob/a550f5e048bb94e7cdefc6eb97a4091f0c4c7add/zh_CN/gamedata/excel/clue_data.json)取得候选明文表：49条clues、7条clueTypes，inventoryLimit=10、cluePointLimit=7200000。该文件属于新来源取得，保存在项目.cache下，未计算文件SHA、未做下载比较/下载恢复验收，也未导入当前已接受运行配置。

其他字段包括receiveTimeBonus、outputBasicBonus/outputOperatorsBonus、expiredDays、transfer/recycle/expiredBonus、communicationDuration、initiator/participantsBonus、commuFoldDuration及留言板常量。字段名不能独自证明完整结算语义、干员附加速度、类型抽选概率或各项奖励资格，需继续核完整记录与匹配规则。原文件及明文索引不随自有源码上传。

## REA既有明文索引确认的合同

只读`.cache/client-metadata/official-index.sqlite3`的types、fields、route_literals，未启动受保护方法恢复或读取认证。BuildingRequest在该索引无自有字段；下表路由字符串均为索引实际记录，路由表无前导斜杠。领域与原版消费仍未实现。

| 路由字符串 | 已确认请求自有字段 | 已确认响应自有字段 |
| --- | --- | --- |
| building/deleteOwnClue | clueId:string | Delta继承 |
| building/deleteReceiveClue | clueId:string | Delta继承 |
| building/getClueBox | 无 | box:List<Clue>及Delta继承 |
| building/getDailyClue | 无 | Delta继承 |
| building/getMeetingroomReward | type:List<int> | rewards:List<ItemBundle>及Delta继承 |
| building/putClueToTheBoard | clueId:string | Delta继承 |
| building/putClueToTheBoardAuto | 无 | count:int及Delta继承 |
| building/receiveClueToStock | clues:List<string> | Delta继承 |
| building/sendClue | friendId:string、clueId:string | Delta继承 |
| building/sendClueAuto | 无 | count:int、soptAdd:int及Delta继承 |
| building/takeClueFromBoard | type:string | Delta继承 |

类名涉及信息交流、访客和领取奖励的其他请求/响应也存在，但本次11条直接路由不证明它们的实际URL，不能按类名猜路径。PlayerBuildingMeeting含ownStock/receiveStock逐条线索、board、dailyReward、socialReward、received、infoShare、lastUpdateTime等；PlayerBuildingMeetingClue的id/type均string，number/uid/inUse为int，ts为long，chars保存charId/level/evolvePhase。箱内Clue等嵌套对象仍需单独核查。类型索引不提供状态枚举数值、奖励type编号或官方抽选算法，未从默认对象推导其意义。

## 下一步与证据

先核49条/7类型的结构、引用及嵌套明文合同，建立不可变目录和与冻结版本绑定的来源接线，保留23表旧配置与旧保存；运行验证继续避开会计算文件SHA的普通导入入口。随后实现逐条库存/积分/首次采用与真实新建房间来源，再接联络/制造/贸易/充能共享心情边界和线索事务。好友接收、信用奖励与信息交流分别绑定其资格及来源，不用万能成功响应。

来源及研究证据：`.cache/building-meeting-20261223/source-facts-v1.json`、`contracts-facts-v2.json`、`source-acquisition-v1.json`和`source/clue_data.json`。本次.cache扫描句柄35691已实际终态，无匹配clue JSON；随后才读取已有兼容记录定位公开固定revision。公开取得文件已由git check-ignore确认排除。无Android/浏览器/新EXE或玩家存档操作，539技能、全部模式及最终原版/性能/断网/两小时/HarmonyOS目标仍未完成。


## 不可变目录及限定验证

会客室MeetingRules不可变目录、可选clue_data导入结构校验及Runtime开库前加载在工作区已验证，待提交上传。类型展示号与记录number独立，全部声明字段/信用/房间舱位/阶段/类型和记录引用严格校验；缺可选表不生成能力。45新+2受影响旧不同检查通过，共47成功/0失败，5Python Ruff终态a991a5/0，不为保存回执重跑。V077基于同一a550f5e明文候选49条/7类型，42条异于类型展示号的记录完整保留，三阶段/slot_36核对，当前已接受23表及全部138表/源SQL保持无写；实际只是候选目录，未导入当前运行配置或覆盖目录属性。0HTTP/Android/新EXE，玩家库存/领取/赠送/计时未实现，不能称线索玩法完成。全部539技能/其他消费者/全部模式和原版、性能、断网、两小时、HarmonyOS及成熟交付目标未完ACTIVE。

MeetingRules保存全部类型/记录及独立编号、接收奖励次数映射、留言板文本和数字、完整常量、精确速度/折叠时间与逐级容量。冻结dataclass和只读映射，definition返回独立副本，规则身份沿既有领域对象fingerprint，不对源文件计算SHA或作下载验收。可选clue_data声明后缺建造/信用/字段或坏引用在开库前拒绝；没有该表保持旧能力，无新表/迁移或默认库存。

45新检查包括独立编号/全部变体、不可变输入输出、记录排序、28种非法来源、10类有效规则变化、缺可选表、开库前哨兵保护、Runtime绑定及无基建初始化。两项旧建造/办公室加载边界因公共加载器改动复验，其余旧检查未重跑。5个Python文件Ruff工具终态a991a5/0；本次直接记录该实际输出，不为生成日志重跑。

V077候选目录编译保留49条及7类（每类1至7的全部number），其中42条number不等于类型展示号；不能强制相等后只保留7条。验证逐条定义、三个阶段、slot_36、上限10和积分7200000，确认运行属性仍None、manifest仍23表、全部138表和源SQL不变。该目录尚未导入或启用玩家轨迹；后续仍需数据版本接线、库存/来源/领取等事务及共享计时，不宣称原版或新EXE通过。


## 实际上传回执

会客室不可变目录/可选clue_data校验及Runtime开库前加载源码2a601d5已据实际回执上传Public MIT maine95fe32，tree6c4f2a1/父3413991；28上传对象/1620自有文件/568源码历史提交、4152942字节历史包，30新Git对象/20新blob审查过，单次非强制CAS成功。45新+2受影响旧不同检查通过，共47成功/0失败，5Python Ruff终态a991a5/0，不为保存日志重跑。V077同一a550f5e明文候选49条/7类型全部保留，42条独立number不按类型展示号误删，三阶段和slot_36核对；当前23表配置及全部138表/源SQL保持无写，候选未注入Runtime能力或导入当前配置。REA明文已核11路由和请求字段，原资料/官方候选仅本地；0HTTP/Android/新EXE，玩家库存/领取/赠送/生产尚未接。其他539技能/全部模式及原版、性能、断网、两小时、HarmonyOS和成熟交付未完ACTIVE。回执.cache/building-meeting-20261223/public-checkpoint-meeting-catalog-v1；无文件SHA/下载比较或下载恢复验收，仅据实际上传回执。
