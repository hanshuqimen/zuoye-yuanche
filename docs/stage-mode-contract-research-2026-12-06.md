# 普通关卡环境、支线及保护边界研究（2026-12-06）

完整后台目标ACTIVE。当前在公开9ba2daa/Windows业务5e1a05b之后推进既有伤害任务暴露的四种真实关卡准入缺口；没有新mode实现/原版验收。Computer Use先前Esc停止仍未归还，只读冻结文件/索引和自有QA；不访问现用或官方保存/认证。

## 已核具体版本与关卡

双实际独立20/22表指纹d2eb4be8e5482e865ce1660553600a06cd296a3d5cdd4d7100e5037d365961c8、fe97d07bcf6122828617628380748bd5e632f72d59d0700cf8ecafdce26a73a0，版本v077 rel77.0/Change123576/77.6.0。四关所取定义及章节前置在两配置完全相同。

| 指定关 | 类型/难度/环境 | 理智/失败返还 | 保护次数 | 已核额外边界 |
| --- | --- | --- | --- | --- |
| main_14-06 | MAIN/NORMAL/NORMAL | 21/21 | 0 | main_14保护表有1714536000–1715716799区间，早于2026当前及既有QA时点；前关main_14-05 |
| sub_05-4-3 | SUB/NORMAL/NONE | 18/18 | 0 | main_5区域，前关sub_05-4-2，mainStageId main_05-09 |
| act19side_03 | ACTIVITY/NORMAL/NONE | 12/11 | 1 | act19sre_zone1，前关act19side_tr01；活动开放与复刻/插曲归档独立待核 |
| act16side_07 | ACTIVITY/NORMAL/NONE | 21/20 | 1 | act16sre_zone1，前关act16side_06；活动开放与首失败保护独立待核 |

main_14-06是NORMAL，不是ALL；main_14-20的ALL是另一关，不能替代。现有native_start只接MAIN/NORMAL/NONE，并按zoneId存在apProtectZoneInfo整区拒绝；四关旧8个501已验证不重复运行。研究重点是匹配客户端时间/难度协议，不直接移除保护或把活动默认开放。

## 当前研究与未完成

只读official-index候选查询3a0a34实际0，索引前后SHA保持。候选包括StageDataUtil.FindStageDiffGroup/CheckIfZoneHasApProtect及若干UI消费者；方法名字和DTO字段不是实现语义。下一先筛精确消费者、复用已有已核方法，再用冻结代码、受限静态容器和REA核保护日期/环境选择；不访问活跃Android进程或重新采页。原libil2cpp/metadata保护层及Hotfix限制保持，原始代码/数据只本地。

本地事实`.cache/crisis-20261206/stage-mode-contract-research-v1/actual-four-stage-projection.json`、`static-method-candidates.json`。无源码模式改动、无DDL、无新测试成功宣称、无新开战/重玩；4模式及完整目标均未完成。

2026-12-06 模式REA第一批81049实际0/5cc620：5方法/940静态字节、4页/f2dbdfd4...实际伪代码、public status-close及子进程0/容器保持；不是全映像或Hotfix运行证明。M34003查区域后调用DateTimeUtil.timeStampNow和CommonDataUtil.CheckIfTimeValid遍历timeRanges，已否定“只按区域键存在”是客户端保护判断；M32631/32直读long end/start，M33917先由StageDB.GetNormalStageIdByRelatedStageId取normal键再查diffGroupTable。需核30771日期比较边界和27529映射，第二批82036在途；尚未移除guard或新增mode源码/原版输入。

2026-12-06 模式REA第二批82036实际0/14a0ee、public status-close/子进程0/容器保持：27529相关关→normal字符串映射方法实际伪代码过；30771 CheckIfTimeValid首次明确provider_timeout/retryable，13s工具观察与详情120000ms均保留，不称日期边界已核。17269第三会话仅请求30771，若再返回明确可重试timeout最多暖机重试一次；不重做已过27529等。实际两目标掉落来源本地公开快照已匹配：main_14-06 MAIN/21理智/6完整组合7样本，sub_05-4-3 SUB/18理智/43组合767样本，均有当前end=null时间段；源SHA保持，观察频次不是官方概率。当前模式未改源码。

## 实现、真实数据接口与修正

2026-12-06 标准环境与SUB普通后台已接，尚未提交/新EXE/原版验证。4产品文件/2测试：共享类型/关联引用/日历分类、nativeStart按服务端时间拒绝活动保护、掉落只准备不授权入口、SUB未游玩同步无落盘；ACTIVE保护/活动/EASY-TOUGH-ALL/负数未知日历仍拒绝。28本批新+167关联=195不同检查过，27组64515实际0/aacbdd（输出c65c59）、新增坏stageType单例及6文件Ruff efe4e6实际0，167关联25718实际0/25dc10；原22中间通过不重复计数，本批pytest0失败。日期边界含start、排除end与非正时钟回退通过。

REA共7不同方法1640字节：v1五个940/81049实际0/5cc620；v2的27529共252字节过、30771明确provider_timeout（详情120000ms/观察13s保留），82036实际0/14a0ee仅证明会话和close/子退出；v3仅30771再请求448字节成功，17269实际0/a8988c，无内部额外暖机重试。接口slot顺序GetStartTs/GetEndTs另实查44f7cf，long字段/DateTimeUtil/CheckIfTimeValid调用已绑定。三个public status-close/子进程0/容器及ELF/metadata/保护库指纹保持，不是全映像/Hotfix运行证明。

实际数据反例已纠正：easy/tough的mainStageId是各自ID，不是normal父ID；该额外假设未写入产品。第一草案要求三兄弟均非空，实际第九章18个toughId=null，已撤回该约束并补双环境代表；NORMAL仅需自身映射，所有非空关联必须实际存在且类型/难度/分组匹配，缺TOUGH不授予TOUGH。双实际102标准行全部引用校验过，不按名称推类型（sub_09-1-1实际MAIN/NORMAL/NORMAL）。保留探测JSON和旧22夹具范围，不用它推广全部真实环境。

双20/22表各新目录150→289（139新增），原150规则逐字典一致；Source/Catalog仅Root新路径，当前配置/原数据未改，观察频次不是官方概率。64043实际0/4f425d：2档各2真实指定关28 ASGI（24正常/4预期409），实际main_14-06 MAIN/NORMAL/NORMAL及sub_05-4-3 SUB/NORMAL/NONE，按具体前关/前章/开放/过期保护核对，未强制解锁目标；匹配统计掉落实际入库、伤害任务0→1、delta/原seq/新seq/冲突原子、cold及两85表真恢复/integrity-FK/源-复制-目录SHA过。4个新自有QA战斗会话，0原版/重玩；成长/前置通关/统计为QA，目标通关/模组进度不手写，无高级模组拥有。活动两指定关、ALL共享模式、自然原版/新包/完整目标仍未完成。

`ordinary_stages`的64时间段预算是本地资源上限；当前两表全部6区域/6区间均为已核正数有序long。空timeRanges依据M34003明确零次循环解释为空，缺结构的{}不能冒充已知空配置；负数边界和未知结构仍未实现。有效保护期的服务器退款规则未因此猜测实现，prepared drop catalog不授权进入保护期。NORMAL映射的nullable sibling与引用独立检查；不自动发放EASY/TOUGH或跨环境奖励。普通stageType SUB的公开统计要求SUB，既有MAIN/appearanceStyle SUB兼容映射保留。

28接口全部为ASGI，不是新EXE/自然客户端消费；只有两具体关及两数据版代表，不声称289逐关游玩。现有cacf8679 EXE仍为业务5e1a05b，不含本批，latest保存原raw后contains_current_source=false。下一保存本批公开回滚点，然后研究两ACTIVITY的当前开放/复刻归档入口及首失败保护，保留所有完整交付目标。

证据`.cache/crisis-20261206/stage-mode-contract-research-v1/validation-summary.json`、`group-reference-probe.json`、`time-range-interface.json`及三个REA会话；`ordinary-stage-mode-catalogs-v1/verification.json`、`ordinary-modes-real-api-v1/verification.json`及两restore目录，原始C/表/概率/保存/日志只本地。

时序补记：64043真实数据脚本在sync的stageType成员判断改为tuple前已加载模块；合法字符串行为等值，随后仅新增坏stageType单例覆盖该防TypeError变更并通过，未重跑未受影响的28真实接口。最终6文件Ruff efe4e6/0覆盖此变更；194旧通过加该1为当前195，不把167或22重复累加。

2026-12-06 普通标准环境/SUB source2ff0b3772b4543190a75ac90dd6a7129475f941f已公开MIT mainecfef6bc9ab33a57b86dc6511083505c87f624d3/treec88e5e3db0e1312d32f3ec4be880081404f99d81（父05cc6a2）。28上传对象/20新Blob/31新Git对象扫描，独立tree/每Blob/Public-MIT-ref-父实读及单次非强推CAS过；1214公开/1032源码/481完整历史匿名新Root全SHA/Git/双strict fsck/干净恢复，81286实际0/b6f543。增量2741165字节/SHA72b8d7a70021492b42f0a02319da4eca0e3c4c30fb2f9920aa6bba1356d5c3a9，只需原d40基包。两latest存原raw后同一时间戳轮换，Windows cacf8679已验旧字段及不含当前模式保持；旧包/发行/数据/失败/Git历史保留。Node纯FS闲置重置明确未执行，保存后仅纯FS重读一次；GitHub mutations无重试。195检查、28真实数据ASGI/85表恢复及REA timeout/反例修正已公开；本回执晚于包，下一实质点自然收录，不递归发布纯回执。
