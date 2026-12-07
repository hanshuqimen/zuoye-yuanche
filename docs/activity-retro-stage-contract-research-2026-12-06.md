# 活动与常驻归档的关卡合同（2026-12-06）

完整后台目标ACTIVE。本阶段在已公开2ff0b37的普通标准环境/SUB之后推进两个尚被拒绝的ACTIVITY指定关；当前只是研究，没有活动/归档/保护状态实现，没有新兼容GameData导入。0原版/Android/管理，不读官方认证或保存；所有资源/临时目录只Root。


2026-12-06 当前转活动归档研究，无新活动实现或GameData导入。现有20/22表含activity_table但无retro_table；两目标旧复刻act19sre/act16sre均已结束。固定a550f5e...目录确认retro_table，连接器blob读取Transport closed（原因未知，不记作大小限制）；同提交raw HTTPS实际下载5436139字节，Git blobbdf6463fe70567de722c6aff1a98212371bf238a/SHA30d80abcc7d25445a1d52c7d0dc2fcfb3396133482b0b592de46e2a278ebd759匹配，6b113a实际0，仅Root。初投影假定旧stages为dict，实际stages=null导致8cefef实际1，原错误保存；新stageList为1466完整StageData，不能据单空字段否定归档。

34caad实际0：act19side_03归档区域permanent_sidestory_15_zone1/retroid permanent_sidestory_15_Dorothy's_Vision，act16side_07为permanent_sidestory_13_zone1/retroid permanent_sidestory_13_Guiding_Ahead；归档失败返12/21全额，原复刻返11/20，apCost12/21、apProtectTimes仍1。两个stageValidInfo均start已到/end=-1，归档起始1690833600/1678132800；仍需玩家block/open/资源资格，不能仅据时间默认开放。资源表init2/每周3/cap等级0为2与60为3/解锁成本1/预览604800，是定义而非已实施发放。

35218实际0/4790fc，REA四RPC/public status-close/子退出0/容器保持；119832及27462有界伪代码把stage选择后的区域映射到retroid，27465修改字串成员但具体字段/时机未核。大119831有type-propagation warning，异常分支越入下一119832，按部分证据保留，不称完整请求构造已逆向。下一核StageDataUtil.GetStageOrNull、StageDB选择与RetroDB.OnInit，需独立确定普通/归档数据选择和wire isRetro/自定义插件；然后实现可选目录/新兼容档，保留20/22与旧保存。无新Native/活动路由成功宣称，完整目标保持。


`PlayerRetro`已核字段coin:int、supplement:bool、block:dict<string,PlayerRetroBlock>、trail:嵌套bool字典、rewardPerm:list<string>；block有locked/open布尔。`PlayerStage.noCostCnt`为int。字段形状不证明初始化、解锁事务、周重置或失败消耗规则；这些仍待实现/验证。旧全局stages为null，新stageList是完整StageData；旧OverrideInfo不能拿缺失字段的默认0覆盖实际完整表。当前sync尚无retro领域输出，不用空默认对象假装归档可玩。

原始表、C、资源规则、RPC及错误只本地：`.cache/crisis-20261206/activity-stage-contract-research-v1/`中的retro_table.source.json、retro-connector-result.json、retro-target-projection-v1-failure.json、retro-top-level-shapes.json、target-retro-full-stages-v2.json、native-field-types.json、rea-phase1-summary.json及stage-selection-candidates.json；REA原证据在rea-activity-stage-contract-20261206-v1/mcp-activity-stage-contract-20261206-v1。不可将官方数据或原C放入Git。

下一先还原正确的数据访问者/插件绑定，所有协议明确区分当前活动与常驻归档及其资格/奖励/理智来源；195普通模式检查与28 API不为本研究重复运行。已有完整Golden/两小时/原版/性能/HarmonyOS及完整模式目标继续未完成。

2026-12-06 活动选择REA第二批11221实际1/8d9c7a：33971 GetStageOrNull、27524 StageDB.OnInit、27461 RetroDB.OnInit三个RPC成功，close返回cleanup_incomplete/owned launcher identity observed java vs expected绝对路径，子进程实际0/容器保持；不改写为public close成功。7baa44实际0的8秒只读WSL观察确认本批Linux493/548/550及Root唯一项目rea-ghidra-FV0u0F均不存在，未发信号/未删文件/未重启WSL。新增Getter33971以DateTimeUtil.timeStampNow调用33975 TryGetStage(stageId,curTs,out stage)，需继续核其实际选择顺序；不按方法名或时间推断base/retro优先级。1466归档记录中还含64 MAIN/12 SUB及其他难度，不能全局按ACTIVITY或名称替换。无新产品源码/配置/原版输入。

2026-12-07 恢复先核账本、Git与文件：HEAD仍2ff0b3772b4543190a75ac90dd6a7129475f941f，工作区仅后续记录，宿主full access/network/never有效；没有要求逐次授权，不新增沙箱参数。未恢复Computer Use/Android/管理。活动归档研究继续：REA v3 90820实际0/89fce2与v5 8132实际0/af2b82，status/close/子退出0、输入/容器保持。33975的真实8字节island为ldr+b回原continuation，补真实代码页后Ghidra仍将island作独立函数，保留薄wrapper限制；33977实现已取得有界伪代码。342124实际0解析两个usage6 MethodRef为ConstTable<StageTable,StageDB>.get_data与ConstTable<RetroStageTable,RetroDB>.get_data，非误作TypeInfo。两表父object且前部字段均引用，字段次序对应base0x10/0x58及retro0x18/0x38。选择顺序：base有效期缺失/有效→仅base查找；base明确失效→须retro有效期存在且有效→retro.stageList；base路径查不到不回退。通用时间规则保持start包含/end排除、end<0无上界、start<0直接有效、非正时间/空info有效；Hotfix未运行。当前开始可选retro_table导入、不可变目录与显式选择器；尚无活动账户解锁/周币/保护次数或战斗接入，不把目录支持标为活动可玩。

2026-12-07 当前已推进可选完整目录导入和显式时间选择器，详见[实现与77检查](activity-retro-catalog-2026-12-07.md)。本报告更早的“无新产品/导入”只代表当时阶段；账号/战斗未实现仍保持。两次实际导入首次1/修正后3798实际0，以及99个-1反例均保留。
