# 线索赠送、收赠奖励与好友会客室投影

完整目标ACTIVE。上阶段正常好友源码9ab05e2已通过PR #1合入公开main23faebf，旧源码、失败及回执保留。本阶段继续赠送到待领箱、领取及奖励的双账号事务；自然每日/搜索供给、虚拟好友和原版验收仍未完成，不把QA来源改称自然生产。

## 当前接口和匹配数据

既有REA明文1702/1703声明sendClue只传friendId:string与clueId:string，响应只继承player delta；1711/1712收赠领取传clues:string[]。明文字面量同时明确building/sendClue、building/sendClueAuto、building/receiveClueToStock；自动赠送请求为空且响应带count/soptAdd，不能把手动接口参数硬套给自动接口。1617 BuildingRequest没有额外字段。

V077的clue_data来自已经绑定的meeting_source.json：赠送20、收赠第1/2/3次15/10/5、自有库10、失效天数10。基础building_data没有clueData，本轮首次读取因此KeyError；失败脚本和inspection-failure-v1.json保留，改读同一绑定来源后成功，不据缺基础字段推断功能不存在。见.cache/building-clue-gifts-20261223/clear-contracts-v2.json。

2732 PlayerBuildingMeetingSocialReward的daily/search均为bool，1706/1707收信用请求为type:int[]、响应为rewards:ItemBundle[]。因此不得把公开参考中把search累计加20、按请求数组长度无限发20的做法当作正确规则。领取计数、来源及实际发奖时机必须分别核对，未知奖励类型不能默认成功。

固定[独立参考building.java](https://github.com/loongling/LocalArknights/blob/217e76c1725e293ada213ccd8ccb78ec2fdc8400/src/main/java/com/hypergryph/arknights/game/building.java#L5920-L6084)的赠送会吞掉投递异常，投递缺少type/number等完整实例字段，收赠还会混入ownStock；这些逻辑不沿用。该参考仅辅助路由/流程定位，不复制源码。

## 好友字段审计

继续核对同版明文8097 BuildingMeetingSession.Peer：m_info为FriendDataWithNameCard，存在m_hasCard:int[]、m_hasClueFromMe:int[]、HasCard(category)、HasAllTypesOfClue()以及_ConvertClueTypeToNum(typeName:string)。8120的UpdatePeers回调明确接GetFriendListResponse。这是会客室需要线索类型的直接声明依据；上阶段按公开NameCardBuilder评论把FriendData.board当作六个干员阵营兜底的假设缺乏该客户端依据，当前重新审计并撤回，不继续推广。不能因为六项填充让一个断言通过就证明实际字段正确。

clueReceiveFromMe的字符串须与Peer的线索类型转换对应，不应填库存实例ID或无关干员groupId。其具体可用池范围及clueSendToMe计数范围仍须区分，不能用单一空列表推断全部语义。明文声明/签名仅读取既有SQLite的字段及参数类型，不读取native地址或受保护方法体：clear-friend-view-declarations-v1.json、clear-friend-signatures-v1.json、clear-meeting-peer-v1.json。

## 保存和验证要求

发送必须核对真实本地好友、双方会客室、自有且未上板/未消费实例，完整转移来源并原子处理发送奖励和通知。接收必须来自可验证待领来源，保持接收库独立，逐日奖励次数不能因重试、重启、删除或调时被重置；赠出库存必须在以后上板、交流和容量重放中退役。保留旧来源/领取、旧收据、失败和发行物，不回写历史赠送或无依据补发旧奖励。

当前仍在依据核对，尚未实现或验收本阶段赠送路由。所有新增限项目内，无文件SHA、下载校验或下载恢复，0Android/新EXE；完整交付目标保持。


## 真实线索投影源码及验证

赠送前置审计已纠正好友线索字段：撤回从干员groupId拼六阵营的board及旧len=6断言，改投影会客室真实已上板且有效的线索type，空板保持空；领取前/已领未消费/到期/交流消费状态分别来自保存。8097 Peer的HasCard/HasAllTypesOfClue/_ConvertClueTypeToNum及8120 GetFriendList回调为直接明文声明依据，不再用不可靠公开参考的填充板推导规则。clueReceiveFromMe输出真实赠予线索type而非实例ID，当前可见未过期等待/接收库为明确本地投影策略，clueSendToMe同池计数；精确官方池/统计口径仍未原生核实。4新+1受影响旧共5不同检查通过，3Python静态覆盖/1未用导入已修。V077新本地副本5 ASGI全200且146表只读无写，RHINE2的type RHINE/记录number2/展示号1分别保留，PENGUIN3赠予type不泄露实例ID；QA来源、领取和上板/取回、cold及原源SQL保持有据，不称自然赠送或供给完成。代码在未提交工作区，完整发送/接收信用、退役、过期处理及原版/新EXE和其余目标仍未完ACTIVE。

证据.cache/building-clue-gifts-20261223/peer-validation-summary-v1.json、peer-clues-v1/summary.json、actual-peer-fields-v1/verification.json、clear-contracts-v2.json、clear-reward-containers-v1.json、clear-meeting-peer-v1.json。来源读取KeyError及v1脚本保留，改读已绑定meeting_source；未重复已过且未受影响的检查。当前核心赠送路由仍未实现，明文参数不代表业务完成，收到/等待池范围和计数只标兼容策略。

接下来采用独立转移事实和原来源/领取/房间/好友资格绑定，记录发送时的领取、上板与交流切点，保证已赠出实例不能重新上板或被交流重复消费，并按切点回放容量释放。接收信用须独立记录领取及当日排名，旧已领取记录保持，不按启动/刷新补发旧奖励。保存格式尚未升级，不把本节设计记作实现。
