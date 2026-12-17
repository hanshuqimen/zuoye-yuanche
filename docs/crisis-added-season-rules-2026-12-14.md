# 新追加赛季：地图任务与计分准入

完整目标ACTIVE，上一轮b414224/public5455c65完成邮件药品和S2/S3/S5信息追加、同刻同步/用药修复并上传，本轮继续具体玩法规则。按实际代码和新增赛季逐图核对，不把info可读当可开战，不重玩已过旧关。

首轮只读准入检查cd5669/0，证据.cache/crisis-20261214/added-season-rules-research-v1/inspection.json。23表冻结身份93031bf…及上一轮已准备补充信息不改；实际15图中11图能编译全部任务/评语。S2的crisis_v2_02-02因PassWithRunes两组相同引用顺序不同被拒，S2/S3/S5三张永久图因新战斗事件名尚未适配被拒。新三季共有45挑战、27个HIGHEST_TOTAL_SCORE指标集及66条评语；商店文件在该QA副本未配置，不能自动补空商店冒充可用。

## 符文任务顺序

S2临时图keypoint_3的missionParamList为node_3;node_7;node_8、数量3，slotIdList为node_3,node_8,node_7。引用和数量一致，当前实现却以有序列表比较导致503。已验证的领域模型本来用frozenset计算实际携带数量；同一槽重复带入不多计。修复只放宽引用排列，不放宽重复、缺失、不同集合、无效节点或数量规则；底层地图/挑战来源指纹保持。这是当前具体版本/图的反例和既有集合语义修正，不推广所有列表都无序。

## 三张永久图剩余事件

S2为creep_tile、character_on_creep_tile；S3为lrmm_max_radius、lrboom_slain、lrchld_push；S5为act49side_end_cnt_highland、act49side_end_cnt_camp、act49side_end_cnt_fortune。不能只加名字或用空统计默认零。下一核具体客户端写入及池/键/overwrite语义，再决定受版本约束的codec和评语准入，旧已封存计数及回执解释保持。现有一般SIMPLE/ATTRIBUTE日志、节点和评分依据来自既有REA研究；当前没有新增原版输入/代码采页、REA/Ghidra进程、文件SHA或下载校验。研究中几次路径/通配符查找失败未改变源文件或保存，改用实际文件清单定位。

本轮修复与实际开战验证仍在进行；尚未标为完成。新来源原文仅在本地，不随自有MIT源码上传。

## 已接来源与版本政策

沿既有REA恢复变换读取92304/68062/66405/66406四个具体默认方法，共2832字节，d1583a/0；无新Ghidra/REA进程或Android采页，不称运行时Hotfix已核。M92304 CreepTileLogAbility._LogOnGameOver遍历格子，在目标类型匹配时向M66406累计写入；M68062 Act49SidePrintingManager._OnGameOverLogWordTileSnapshot在通关/黑板开关条件下统计三类格子，向M66405以overwrite=true写入最终计数。原REA M66405伪代码明确overwrite=false累加、true替换；M66437证明该池进入extraBattleInfo快照。

静态受界元数据指针/字面量eeea26/0，以已核crisisV2/battleStart作阳性对照：S2记录SIMPLE,,creep_tile和SIMPLE,{0},character_on_creep_tile，另有SIMPLE,creep_tile,cnt辅助值不参与当前评语；S5为SIMPLE,,act49side_end_cnt_camp/highland/fortune。三项快照都是空实体，干员统计必须有实体。源代码、原字面量和解码页只在本地.cache。S3专用名字未在所选有界静态字面量流程定位，xref工具dd7afc/1，不能由阴性结果推断无该事件或按别名猜测，S3仍未接。

新增selected-counters-v3，仅接已证明的S2/S5事件，保留v1/v2原始选择/丢弃与回执解释。v3严格SIMPLE/实体形状、整数/非负/总量/重复键，恢复时禁止降版解释。S2为累计聚合和按干员实体求和；零匹配格子不写入该事件，借既有结束标志处理事件缺席的零值，是默认写入实现与现有本地准入政策，不声称Hotfix或官方后台算法。S5写入器明确覆盖写入包括零值，缺快照不得当零；缺任一所需快照返回计数不足，整个结算回滚。其余公共计数保持旧格式。

## 检查与实际数据

51新增/46受影响既有共97不同检查一次全部通过，0失败。符文引用12（10新/2相关）a1e76b/0；新计数41加旧计数/评语44共85，b9ee3a/0；新增文件一次导入排序由Ruff整理，未改变规则。旧游戏流程未重玩，旧242项未为记录重跑。三季15图首轮11可编译，经具体反例修复为14；S3永久图仍被明确拒绝，不能称所有三季完整支持。

实际后台v1在S2临时图5个请求均成功、已完成原版路由开战/结算和两种重试后，验收脚本误把不同传输的revision当业务响应比较，66100/6176a5/1。只读SQL fbb2d1/0核实唯一差异是revision4/5，唯一战斗已FINISHED。原现场保持，v2复制该保存继续，启动前恢复受支持FINAL时钟以免改动旧账号。首图5请求完整继承、不重开或重复结算；只核保存的两传输业务字段与原版回应缓存相同。

v2追加S2/S5永久图各一次新开战/构造通关日志、完整delta与同seq/新seq重试；S5先证缺最终计数返回400且111表原样，然后使用显式0/3/0通过。S2用33格/3干员，正确记录对应评语；两主图封存counter codec v3，旧账和回执解释保持。另S3同步成功但开战503 CRISIS_V2_RULES_UNSUPPORTED且全表回滚。共18请求=5继承+13新（16正常200、1预期400、1预期503），58153/93047d/0；三个新已结算会话、四QA账号视图，111表全部旧行保留、cold和新本地SQL副本Runtime恢复及四完整视图相等。日志为自有构造、零符文选择，不是自然游戏通关、也不证明S2三符文挑战在原生战斗中消费成功。

证据.cache/crisis-20261214/added-season-validation-summary-v1.json、added-season-transactions-v1/v2、added-season-rules-research-v1（inspection、native-writers、literal-bindings和失败xref）、两份JUnit。无新EXE/原版界面输入、文件SHA、下载完整性或下载恢复验收。商店和S3事件仍未完成；下一继续S3实际写入源及精确商店供给，完整目标ACTIVE。本阶段源码准备提交及时上传。

最终5个本批变更Python文件Ruff及git diff --check通过，d4864a/0。

## 2026-12-17公开检查点

2026-12-17 新赛季规则源码7f3e9d8已上传Public MIT main688d60e，treef941498/父5455c65，26对象/1247自有源码/520完整历史、3839601字节增量；28新Git对象/18新blob与路径/凭据样式扫描过。blob/tree/commit/ref各批实际回执在.cache/crisis-20261217/public-checkpoint-added-season-rules-v1，单次非强制CAS成功，upload-latest保留旧raw后更新，旧heartbeat和全部发行保持。51新/46相关97不同检查、5Python Ruff、18请求含5继承/13新、三个构造通关QA会话、111表本地恢复/4视图范围已上传，旧工具revision比较失败和S3拒绝/缺快照回滚证据保持；完整原版/新EXE/S3事件/商店及全部目标仍未完成。首次本地分片把运行句柄误当失败，随后逐个收取实际八会话；三片回收，丢失初段输出的已结束片仅作本地重读，后续按实际句柄续收，没有重试远程mutation或游戏流程。过宽本地文件枚举会话61169已主动停止a477e8/1，无输出不当作文件不存在证据。无文件SHA/远程文件回读/下载验证或下载恢复，只据上传回执；晚到回执下个实质点自然收录，不循环发布纯回执，完整目标ACTIVE。
