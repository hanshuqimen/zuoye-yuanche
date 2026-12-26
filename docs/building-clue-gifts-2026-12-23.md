# 线索赠送、收赠奖励与好友会客室投影

2026-12-26实际上传更新：0083手动线索赠送、收赠信用及SendClue任务源码88b51b2已据39个blob/tree/commit/新分支和PR #3正常合并回执公开，main0c7a40d/treeef5da24，检查点1d9de0e/codex/clue-transfers-88b51b2保留，父9412bf7，未强推。1704自有文件/578源码历史提交/4860793字节历史包，43新Git对象/31新blob审查过。42新+13受影响旧共55不同检查通过；16Python分批静态覆盖、3初始导入告警已修。V077核心22 ASGI加guide_42补充4共26，22正常200/4预期409（含1注入失败），149表拒绝/失败回滚，赠20/收15、10、5、0/次日15/期限10天；完整delta、三用户cold/新本地SQL、旧146表加3表和原源SQL保持过。guide_g_5/main_02-08的前4组与关卡明确QA，5旧发送不补算、第6合资格发送计1；信用不冒充商店领取。房间和原自有线索明确QA，正常每日/搜索供给、自动赠送/上板、回收/过期信用、留言板周奖、虚拟好友、完整名片、539技能、其他模式及所有最终验收仍未完ACTIVE，0Android/新EXE，旧EXE0042不含0083。只记录真实上传/合并和下一基线Git元数据，无文件SHA、文件下载校验或下载恢复。本次晚到上传回执文档留工作区，随下一实质源码检查点保存，不冒称已在88b51b2历史包内。回执.cache/building-clue-gifts-20261223/public-checkpoint-transfers-v1/publication-result.json。首次本地回执整理因引用不存在的repo-before-upload文件名失败，旧脚本保留；v2改读实际repo-before/ref-before元数据后继续，未重复上传或合并。


2026-12-26实际上传更新：好友真实线索投影修复源码9414eae已按25个blob/tree/commit/新分支及PR #2合并回执公开至MIT仓库main9412bf7，tree799d79f，检查点59ce2e4/codex/peer-clues-9414eae保留，父23faebf，未强推。1694自有文件/577源码历史提交/4828766字节历史包，26新Git对象/17新blob已审查。4新+1受影响旧共5不同检查与V077副本5次只读ASGI、146表保持有既有证据，本次未重跑。仅上传回执和下一基线Git元数据，没有文件SHA、文件下载校验或下载恢复。旧EXE0042不含近期0082，0Android；真实赠送、收赠信用、正常供给、自动操作、其余模式及最终验收仍未完ACTIVE。用户盘点文档及本次晚到回执留在工作区，随下一实质源码检查点上传，不冒称已在9414eae包内。回执.cache/building-clue-gifts-20261223/public-checkpoint-peer-clues-v1/publication-result.json。


2026-12-26盘点纠正：线索字段修复已提交本地9414eae，发布内容已准备但尚无上传成功回执；最近成功公开回执仍为9ab05e2/main23faebf。下文“未提交工作区”保留为旧阶段状态，不覆盖当前Git。实际赠送及收赠信用仍未实现，无新增原版或EXE验收，详见[全系统盘点](function-summary-2026-12-26-current.md)。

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


## 2026-12-26 实际手动赠送、收赠信用与任务

0083手动线索赠送、接收信用及SendClue任务已在源码实现并验证，待本阶段提交上传。独立转移来源与双方会客室/好友切点、原库存退役、完整接收实例、赠送信用及双方revision同事务；收赠按CN04日排名永久记账，旧领取只作为排名基线不补信用，零奖励也留收据。42新+13受影响旧共55不同检查全部通过，包含并发、全表回滚、同秒容量/交流切点、旧146表加3表迁移与DDL回滚、坏保存只读拒绝、账号删除归档、cold与新本地SQL、任务资格/伪造事件/回滚；16Python分批静态覆盖，3初始导入告警已修。V077核心22 ASGI及任务补充4共26（22正常200/4预期409，含1注入失败），赠20/收15、10、5、0/次日15/期限10天，149表失败/拒绝回滚及完整delta，三用户cold/新本地SQL和原源SQL保持通过。guide_42/guide_g_5/main_02-08匹配，前4组与具体关卡明确QA准备，先前5发送不补算，只有第6次合资格发送计1。房间和自有线索仍明确QA，未称每日/搜索正常供给；0Android/新EXE，自动赠送/上板、回收/过期信用、留言板周奖、完整名片、虚拟好友、539技能、其他模式与所有最终验收仍未完ACTIVE。证据.cache/building-clue-gifts-20261223/transfer-validation-summary-v1.json；此前9414eae已据PR #2合入main9412bf7。无文件SHA、下载校验或下载恢复，不重复已过且未受影响检查。

新增BuildingClueTransfer、BuildingClueReceiveBaseline、BuildingClueReceiveReward三个独立表。转移冻结原来源/领取、双方房间、实际好友变更切点和完整接收实例；发送双方事件与奖励原子提交。赠出实例从后续库存、上板、交流及容量重放中退役，原始来源和领取不删除；领取切点/上板切点/交流切点区分同秒操作。好友后来删除不撤回已投递线索；账号删除保留来源UID与转移/信用事实，并阻止UID重新分配。

收赠库独立于自有库，按照待领来源顺序领取。奖励来自匹配receiveTimeBonus，按CN04日排名，新来源开始记账时捕获既有领取切点，不补发旧奖励；全部后续领取均有永久收据，包括第4次起的0奖励。received字段来自同日真实领取数，待领通知由有效未领取来源计算，peer写入后通过增量和轮询重申。固定nickNumber=0001是既有本地展示约定；待领/已领未使用赠予类型范围仍是具名本地策略，完整原版统计及UI未验。

guide_42是实际V077唯一SendClue定义，GUIDE/guide_g_5/参数[0,1]/main_02-08，未推广到其他版本、周期任务或未开放玩法。只有当前账号、当前时刻、已保存并经完整来源校验的BuildingClueSent事件推进一次；收赠信用不冒充信用商店领取。前置4组和关卡、房间、原始自有线索均明确QA，不能把这次成功标为正常养成/生产闭环。

产品检查无失败；初次Ruff有1未用导入和2导入排序告警，已修且晚改文件复核。数次研究路径定位错误改按rg --files/目录实物定位，不作为功能缺失证据。FastAPI现有TestClient弃用提示属于工具依赖提示，本次未换依赖或扩测无关系统。原始输出/响应/凭据/SQL/官方匹配数据只在.cache，公开只含自有源码、测试、文档及脱敏验证摘要。

尚缺：每日/搜索正常供给及资格、自动发送/上板、回收和过期信用、daily/search信用领取类型与时机、留言板周奖励、虚拟好友、旧非数字UID完整兼容、原版客户端和最新发行物及完整目标。
