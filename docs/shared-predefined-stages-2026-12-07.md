# ALL 固定阵容关卡

已接冻结 v077 数据的11个零费用固定阵容 ALL 关卡，含 main_14-20；源码和两档隔离 API 已验，原版客户端及新发行物未验。完整服务端目标继续 ACTIVE。

## 分类与依据

双实际21/23表的完整指纹为 `755d4366fce2c14ef848b5a27555096ecb5a96217d1b4997554936a6ce16b9b8`、`93031bf334423678e94575e837c8f8fdfb0174b96eba68de520542c01aa1a749`，版本 v077/rel77.0/Change123576/77.6.0，规则仍要求现代费用配置中的版本、stage_table和gamedata_const散列匹配。

在1796601600的所选定义中，36条 ALL 包含21剧情、15非剧情。非剧情不是同一规则：

| 分支 | 数量 | 本次处理 |
| --- | --- | --- |
| MAIN_PREDEFINED、固定阵容、0 AP | 4 | main_11-15、main_11-17、main_14-09、main_14-20 |
| TRAINING、固定阵容、0 AP | 7 | tr_19–tr_25 |
| MAIN_NORMAL、玩家阵容、0 AP | 1 | main_12-14，独立未实现 |
| SUB、玩家阵容、18 AP | 3 | sub_09-1-2/3/4，独立未实现 |

11个固定阵容分支的AP、退款、普通金币、经验和信赖收益为0，不能演习、代理或连续作战，没有可选固定技能、StagePatch或强制固定变体，首个三星源石为1；当前定义无 stageStartConds。按各关当前所选来源、前关、前章及开放核对，没有把 main_14-20 的零值推广成所有ALL零费用。原始记录在本地 `all-stage-contract-research-20261207-v1/`。

新REA静态候选共5方法/1748字节，artifact SHA `2c832299487ff9102855793876494276747ad769300eb69192f369ec0a5920d5`，仅冻结文件，不访问活跃Android。第一会话26896完成/e06cee，公共close、子退出和独立wrapper均0；32591首次 provider_timeout，另外4项得到伪代码，但 _GoToSquad 只有局部输出，入口及样式保留Hotfix/terminal-call限制，不能算完整组队或网络请求证明。

第二次单方法准备 d0d005/1 因没有未知外部调用而触发现有 helper 的非空参数要求，随后依赖报告未产生，未启动有效MCP；失败目录保留。第三会话复用未改的原artifact，仅请求32字节的32591，不重做其他已过方法，66250完成/5453be、wrapper0，50.015秒得到完整无terminal限制的条件输出，未触发额外重试；公共close/子退出/源SHA均保持。

原生字段偏移独立核验23dff6/0：StageData.stageType在0x10，isPredefined在0xea，appearanceStyle在0xf0。32591读取前两项，比较的整数为4。中间把0x10猜成appearanceStyle的解释被实际布局否定并撤回；受保护的枚举默认值仍标未验证，不把原始排列当常量证明。产品分类使用冻结表的字符串和布尔字段，不使用该整数比较，也不宣称重建了Hotfix网络分支。

## 实现

共享固定分支只允许 MAIN/NORMAL/ALL、mainStageId等于自身、isPredefined为true、外观为TRAINING或MAIN_PREDEFINED，并经过原有零费用/零收益、不可演习代理及确定奖励校验。新规则标记 `predefined-shared-stage-v1`；已有 NONE 训练保持原输出及散列。

开战沿用已实现的null squad固定阵容协议和CLIENT_PREDEFINED会话，客户端持有NPC关卡资源，服务端不伪造玩家拥有或编队。提供玩家阵容/代理时拒绝；演习由表定canPractice=false拒绝。此请求形式的原版消费仍待验证，不把隔离null squad请求当作真实UI已通过。

开始及结算使用完整所选/冻结定义，费用和数据身份采用此前现代记录，OP由diamondOnceDrop首个三星发放。没有加入空掉落成功兜底，没有将无经验来源的玩家阵容关当固定阵容。已有NONE训练奖池、首通干员及历史回放规则不改变，数据和存档schema未变。

## 检查与实际表档

新增9项合成检查与20项既有训练共29通过，eb087f/0。随后与现代费用16项、普通模式28项合并73项通过，35391完成/cf04bb及独立退出0；3修改Python文件Ruff133720/0。覆盖两种外观、首次OP不重复、空编队、零收益、版本绑定和额外费用/可选技能/玩家阵容等反例。每个合成数据档显式注册为测试版本，生产配置没有放宽。

双实际档的11条新规则准入和4条其他分支拒绝逐项核验通过。另逐对象比较此前支持的NONE训练规则，保持原字典；两档各21条，具体标识登记在 `legacy-training-rules-exact.json`，不靠新测试通过推断旧hash相同。

最终 `shared-predefined-real-api-20261207-v2` 的87496完成/31ea50、wrapper0。每档36个ASGI请求，合计72：22次开始/结算、11次同登录冷收据、3次预期非法模式拒绝。两档均逐一执行全部11个固定关，目标通关和奖励由接口产生，AP/金币/经验/等级保持，OP增加11，各关一次三星。前关/前章通关是明确审计QA准备，不是实际自然进度链；没有直接写目标通关、奖励或账户资源。

每档另验证演习400、代理409、玩家编队409，拒绝前后全库不变。重启保存状态一致、同登录原响应完全一致且不改变数据库；两个物理备份各89表逐行恢复相等，原/复制GameData SHA保持。

v1工具65437/1/cf1bec把旧收据的增量错误套到较新的全部11关快照，在冷收据断言处失败；这是已有账本提示过的验证范围限制。本次保留错误和保存，v2只修工具，在新目录分别核首响应增量、缓存响应相等及数据库不变，没有修改服务器使测试变绿。迟到的旧收据对任意较新客户端快照安全仍未验证，不能以此冒称解决全局网络乱序。

## 玩家体验与下一步

本阶段0原版输入/Android/管理/现用保存/新EXE，不重复实际游玩，不恢复剿灭。Computer Use既有停止未归还。旧源码、失败、存档、发行和Git历史均保留。

本地证据：`all-stage-contract-research-20261207-v1/`、`rea-all-stage-contract-20261207-v{1,2}/`、`mcp-all-stage-contract-20261207-v{1,3}/`、对应wrapper及退出、`shared-predefined-*.xml`、`shared-predefined-real-api-20261207-v{1,2}/`。客户端字节/伪代码、原表、QA保存/收据、日志、第三方工具均不提交。

下一保存自有源码公开回滚点，然后接ALL玩家阵容的3个SUB和独立零费用MAIN，核具体前置/共享进度与匹配掉落；主线全环境、其他活动模式/奖励补领、旧会话费用升级、迟到增量、原版消费、新Windows、离线Golden/两小时/全性能/HarmonyOS仍未完成。


2026-12-07 ALL固定阵容sourcea73a92abd186eedeea9609593dcecff5b8035178已公开MIT main5ed7f866bd857e54dd829ec2a67951870a5f405f/treee8c15bae84332b9add8bf534d2625e79f2715259（父dce0cd37）。23上传对象逐Blob/独立tree/Public-MIT-ref-父核对、单次非强推CAS；16新Blob/26新Git对象扫描。匿名HTTP1.1浅公开HEAD的全部1275文件全SHA/Git过，原d40基包+增量完整恢复1075源码/488历史，公开HEAD与完整源历史双strict fsck/干净；21420实际0/cb4a16，独立shell0。浅的是公开Git提交图，全部HEAD文件和完整开发历史均实际检查；旧公开父提交保留。前两匿名clone失败90e1b2/1、46192/1的curl56/earlyEOF及目录保留，不是源码失败，不重试GitHub mutation。增量2942434字节/SHAa5a8b32670de6c6303772132c9b6d676383bd1e292b6ae3c9d29e973f5f230a5；两latest旧raw后同UTC轮换，33个Windows已验字段原样保持且contains_current_source=false。11固定关/9新增/73关联/两档72 ASGI与89表恢复、QA/REA局部限制和其他ALL/原版/发行缺口均公开。回执晚于包，下个实质点收录，不递归纯回执发布。完整目标ACTIVE。
