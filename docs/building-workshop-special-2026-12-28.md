# 剩余加工技能与原始成本概率条件

当前休谟斯原始成本规则源码23ec933已由PR #19合入公开main116a1fb：38新3关联旧共41不同检查全部成功，20Python静态；V07713游戏/3管理ASGI四加工、精零→精一/原始2与4AP边界、151表回滚/cold/新本地SQL通过，旧26收据和原源保持。上一已公开源码08ef264/main d13ffb4/PR #18及旧保存/失败/发行/Git历史保持，完整目标ACTIVE。以下初期/在途段落保留各自阶段范围。

匹配V077 105条WORKSHOP技能中，82固定及独立2成本/8家族/5宿舍/3指定副产物之外剩余5条：workshop_formula_rub[000]（休谟斯精一）、workshop_formula_recovery[000]（棘刺精二）、workshop_formula_frost[000]（霜华精二）、workshop_formula_bonus1[000]/bonus2[000]（九色鹿精零/精二）。各自完整描述、实际角色/解锁与workshopBonus/ws_bonus1_40/ws_bonus2_80资料在`.cache/building-workshop-special-20261228/clear-special-sources-v1.json`。只读本地明文资料及既有REA声明，没有恢复受保护方法。

本轮先接休谟斯：精一增加一条F_EVOLVE且原始配方心情消耗2的相对概率+40%规则，和精零任意类材料+50%独立组合；不按减费后的成本改变资格，不改AP、金币或产物。明确独立来源和显式新版本输入，不能改写已发布固定82/23或旧v1至v5的身份。玩家接线/概率/引用/保存及原版验收仍需分别完成。

公开辅助来源：[休谟斯](https://prts.wiki/w/Humus)、[加工站](https://prts.wiki/w/%E7%BD%97%E5%BE%B7%E5%B2%9B%E5%9F%BA%E5%BB%BA/%E5%8A%A0%E5%B7%A5%E7%AB%99)。仅采用与冻结数据一致的技能资格及加工基础规则；网页当前内容不覆盖冻结版本，网页也没有证明不足心情/过载的完整扣除算法。棘刺返还的跨批/连续口径、九色鹿累计/重置/品质及霜华来源不能仅凭方法名、默认零值或单一空槽位推断。

本次还发现原始building_data中的workshopRarities列表；先前quality探针的字段过滤没有覆盖Rarities复数，空结果不能证明表中不存在品质分组。指定副产物实际判断一直使用ItemRarity.TIER_3和对应物品字段，既有实现未使用该阴性结果，暂不需要改动或重跑已过处理；显示分组后续可直接核对该明确来源，不能补造字段。

无原版/Android/新EXE、文件SHA或下载校验，所有新文件仅项目内。

实现阶段已接独立original-cost概率来源和显式context/plan/receipt-v6；先前v1至v5不自动升级，旧哈希/政策不重写。38项新增来源/事务/恢复检查通过，实际V077及受影响旧检查尚待执行，不标整阶段完成。初次跨文件补丁因simulation真实policy使用removesuffix而非预想追加形式，校验失败且没有写入；重读实际文件后按准确上下文修正。初次静态检查仅新测试导入格式I001，已修，待最终静态回执；不把这些工具/格式问题记成产品规则失败或抹掉历史。

后台验证续记：original-source-v1为19新增、original-player-v1为19新增、original-legacy-v1为3受影响旧，共41不同检查/41执行全部成功；新旧规则任意解锁顺序、减费不影响原始资格、精确分数/概率票、全delta/钱包/AP、并发/回滚、伪造同产物旧计划拒绝、坏档启动前拒绝、cold和新本地SQL有据。20个改动Python文件ruff-final-v2.json为空，初次I001已修，不为格式变化重跑业务。actual-original-v1真实复制旧26加工收据的数据副本，204条真实角色计算矩阵已落盘，玩家事务还在运行，不提前标已验完。

REA声明独立补核：clear-workshop-declarations-v1.json只读既有明文SQLite，2727为PlayerBuildingWorkshopBuff.Frate的fid/rate，2728有rate/apRate/frate/goldFree/cost/costRe/costFormula/costForce/costDevide；7741的apCost/moodCost、7798的MaxWorkCount/GetMoodCostByCount/GetGoldCostByCount、1666/1667的请求响应字段已记录。7749实际为DisplayClass62_0闭包，不能把其ID泛称整个模型算法。没有读取方法体、恢复代码或运行新REA进程；这些声明不证明过载/返还或frate量纲，完整预览仍未完成。

## 实际玩家事务与完成边界

actual-original-v1已exit0收取。源为已验指定副产物actual-v1/data的独立只读SQL副本，151表初值及26旧加工记录保持。当前账号经只读SQL确认此前没有休谟斯；明确QA获得精零等级1角色及材料，初始AP为0，经普通宿舍进驻和45474秒虚拟全局调时恢复，无直接AP回填。精一等级1在岗变更明确为QA资格准备，不冒称正常培养或真实两小时游玩。

13游戏ASGI（11正常200、额外originalCost字段422、注入晚故障409）和3管理ASGI通过；四笔新加工为精零配方26一次、精一26两次批次、精一58一次及晚故障26同key重试成功。配方26概率从3/20到19/100、58仍3/20，原料/金币/AP/主副产物/完整delta准确，在岗解锁没有回填AP；副产物原加权池和数量不改，精一批次同时核最后成功票与第一失败票。热及冷缓存不重抽/不重复发奖，晚AP输入后全151表回滚重试、cold和新本地SQL的完整用户/全部表保持，旧26收据及其他账号和原源SQL保持，明确QA全局clock为例外。

实际三资格×68配方204计算核对原AP/金币不变；68报价中只有6配方符合F_EVOLVE及原始2心情，其余62不匹配。报价不替代房间/关卡准入，不据此称全部配方已解锁，实际玩家仅处理已通过准入的26/58。固定82/23、独立成本/家族/宿舍/指定副产物目录及旧v1至v5不重写；显式v6保存同版原始成本/选中/概率报价并与前后AP及事务双向校验，普通进驻、在岗养成、登录/CSRF管理采用有据，读取/启动不自动采用。

业务41不同检查/41执行全部通过，无业务失败；初次补丁拒绝及导入格式问题已修、证据保留。其他4特殊技能（棘刺返还、霜华跨房间、九色鹿双累计）、零/不足心情/过载、任务、完整buff/原版、新发行及全部未完模式和成熟目标仍未完成。schema0086/151表和旧EXE0042不变，0Android/新EXE/文件SHA/下载校验。

证据`.cache/building-workshop-special-20261228/validation-summary-v1.json`、3个独立run的summary/JUnit/私有输出、ruff-v1及ruff-final-v2、actual-original-v1/verification.json、actual-source-matrix.json、clock-preparation.json、calls-1至13、私有响应/收据、data与copy。原始GameData/官方材料、保存、令牌和缓存仅本地；新本地SQL是局部持久化证据，不是下载恢复验收。源码23ec933已由PR #19合入公开main116a1fb。

## 实际上传与合并回执

休谟斯原始成本概率源码23ec933已据41项blob/tree/commit/分支及PR #19实际合并回执公开至main116a1fb/treec0bb2dd，检查点f8eb153/codex/workshop-original-23ec933保留，父d13ffb4，无强推。1843自有文件/594源码提交/5716994字节历史包，45新Git对象/32新blob经路径和凭据样式审查，41blob及树均一次成功，PR新元数据clean且head/base一致后按期望head合并。38新3关联旧共41不同检查/41执行全部通过，20Python静态通过；补丁前上下文拒绝和初次I001修正均保留。V077三资格68配方204计算/68报价（6适用62不变），13游戏ASGI（11正常200/1来源字段422/1晚故障409）和3管理ASGI四加工，精零15%→精一原始2AP19%/原始4AP仍15%，在岗解锁无AP回填。完整钱包/AP/产物/delta、防重、151表回滚重试/cold/新本地SQL及旧26收据/其他账号/原源保持，全局clock为明确QA例外；资格/材料及45474秒普通宿舍恢复调时为QA，不称自然养成或真实两小时。显式v6可保留或后增旧成本/家族/环境/副产物来源，旧v1至v5和全局216/539、固定82/23身份保持；4其他特殊技能、零/不足心情/返还/过载、任务、完整buff/原版、新EXE及全部未完模式/成熟目标仍ACTIVE。workshopRarities复数字段已核，旧空探针不能证明不存在，旧T3消费不依赖该阴性；只读7类型REA明文声明，不恢复受保护体。0Android/新EXE，schema0086/151表、旧EXE0042保持；仅实际上传/合并及Git元数据，无文件SHA/下载校验或下载恢复，晚到回执随下一实质检查点收录。

回执.cache/building-workshop-special-20261228/public-checkpoint-original-v1/publication-result.json。
