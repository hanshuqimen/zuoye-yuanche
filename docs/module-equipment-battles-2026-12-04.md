# 模组选择、战斗与不可变回放（2026-12-04）

在已公开4f594f4和本地回执aad0b08上继续原版setEquipment、保存编队、战斗与回放/危机合约快照。本轮已完成下述普通已拥有模组源码及自有检查；原生验收、升级/初始/模板/特殊分支和完整目标保持未完成/ACTIVE。沿用[材料解锁](module-unlock-transactions-2026-12-04.md)、[累计任务](module-cumulative-progress-2026-12-04.md)，不把已通过350相关检查推广成选择/战斗功能已完成。

## 新静态证据

冻结2.7.71的三组REA/Ghidra静态片段共20方法/12,404字节全部线性解码、返回伪代码；每组status/close成功，输入SHA保持，所持wrapper/child均0；实际句柄96467、66636、50473均已观察终态0。它们是候选局部函数，Hotfix/未知下游限制保持，不能称完整原版全部逆向。没有启动或控制模拟器、管理页面，没有读取玩家/认证/Hotfix对象。

M33014 FromPlayer直接取PlayerCharacter的charId和currentTmpl到CharQuery，后者为空时保持空。M117489请求中的templateId来自UniEquipSelectList内嵌CharQuery的tmplId；metadata slot0xc1099a0→0xc4f4e00/tag0xc0072153识别methodSpec233641的BindProperty<UniEquipSelectList>.GetValueNotNull，实例ID字段0x38、模板字段0x20与发送代码一致。没有据未知模板构造器填入基角色ID。

M28653 GetEquipLvl、M28663 GetCurEquipLevel在缺少等级记录时回退1，实际存在记录则返回其level。这是客户端消费者容错，不授予已拥有/可装备/免费升级资格，不能把缺表、缺费用或未知模组补默认成功。M28661/28662区分普通与模板字典/当前ID；模板仍须独立所有权，不能由主角色拥有推出。

M111666/111667保存装备选择与默认选择的独立字段；M111674从保存编队与玩家数据构建两者，M111678对玩家更新作UI同步。源码后续应区分默认选择、编队显式选择和不可变开战快照，不凭界面回调猜测服务器批量改写所有编队。

M33279/33281/33283/33284绑定真实CreateBattlePlayerData流程。M33283在isAutoBattle且找到日志角色、日志uniequipId非空时使用日志里的ID/level；否则从开战槽位取ID，并通过玩家GetEquipLvl查询等级。角色其他成长数据另从玩家读取。尚未凭这条分支扩大到模板/助战或其他模式；旧日志无模组的回退不能一概当成永远无模组或自动换全部当前默认。

旧已核[危机快照反例](crisis-native-snapshots-2026-12-02.md)保持：SharedCharData的无选择线上ID应是null，空字符串会导致BasicDataBuilder读取null模组信息。选中时必须有对应equip字典条目及level；SharedCharData.CharEquipInfo为locked/level，PlayerCharEquipInfo另有hide。原CharInfo日志的uniequipId是另一个字段，不能全局替换空字符串语义。

## 初始研究边界（当时状态，保留）

本批尚未接入所有权/资格校验、事务选择、编队保存/开战模块、回放一致性或Crisis历史模块；初始模块、特殊模式、模板/助战、升级亦不凭缺费用或level回退直接发放。先用已拥有普通ADVANCED分支接三字段原版请求、source/delta/cold和坏档守卫，再继续所有列明能力，不能用局部闭环缩减完整目标。

原版UI仍因用户Esc停止而未恢复；静态/自有API检查不能当作原生通过。旧Windows候选仍不含本阶段或后续源码，APK/资源/数据/保存/发行物保持。所有新增文件仅项目内，Python先tools/env.ps1，每pytest新阶段basetemp。

## 证据入口

.cache/crisis-20261204/的prepare/session_equipment_selection_20261204_v1..v3与rea/mcp-module-equipment-selection-20261204-v1..v3保存冻结输入、种子、完整RPC/伪代码/限制/退出；module-equipment-contract-v1保存字段/方法/调用者选择。若干过宽查询输出被截断后已收窄，未据未读截断部分构造业务规则；formation.py旧猜名查询失败后用实际squads.py定位。原始官方代码/元数据/完整派生视图/工具及运行证据仅本地，公开仅自有源码、检查、报告。

## 实现与阶段核对（初步历史，保留）

新增module_equipment分离玩家默认/保存编队/开战快照，三字段setEquipment使用既有事务/增量/幂等；选择不重复收费或重新解释已解锁任务/时间。仅持久化已拥有普通ADVANCED，初始、模板、特殊仍明确未实现。保存编队验证独立选择，无选择槽位只接受已核当前默认回退，不改写所有编队。开战保存非空ID/等级，普通和剿灭附版本化整队指纹，Crisis复用完整start_hash；旧无模组不新增字段或重写原哈希。

回放保存必须与原战斗ID/等级一致；代理非空日志使用旧等级、拥有等级至少支持旧值，空日志才使用请求槽位的合法已拥有选择及当前等级。Crisis共享字典为locked/level，选择必须有未锁定条目。正模组使用新equipment-v2捕获，旧v1无模组空字符串保存可读、仅出站归一null，不覆盖正ID。

实际前测1失败（501 NOT_IMPLEMENTED），接线后5通过；扩展24通过，跨Crisis/剿灭自有场景11通过。另发现在线恢复只验既有其他模式，未检查模组任务/所有权/历史：新增3反例（默认未知ID、来源哈希损坏、进度与来源不符）均真实DID NOT RAISE ValueError，证据equipment-online-restore-before-v1。已在候选initialize和激活之前补两项只读预检查，成功恢复与坏档拒绝仍由正在运行的相关全批核对。没有将未完成全批标记通过。编辑中插入位置造成的缩进异常在运行前静态查看发现并纠正；原失败目录保留。

两个实导配置f44199/18表、614abf4e/20表同源v077/rel77.0 Change123576（2026-09-17）/VC77.6.0，各486普通ADVANCED定义的三级形状和版本化快照绑定通过；按优先级排除396 INITIAL、2非INITIAL模板、21特殊（不是全表仅2模板）。单干员最多4条，32是本地接收预算。具体main_00-01为MAIN/NORMAL/NONE、zone main_0，未证明账号拥有、任务完成、当前开放或自然装备效果。只读，无数据库/原生输入，七原SHA和六语义指纹保持，未重跑完整导入校验。证据.cache/crisis-20261204/module-equipment-real-v1/verification.json。

## 当前验证与修正

588个不同当前检查ID均有通过证据（42新、546既有相关），八阶段677次执行；当前集合单独只收集不执行。585关联批次实际20428退出1：583通过，2失败。其一为真实0006旧存档缺native_context列时新增预检查误读SQL，现按0007实际引入版本区分合法旧历史与当前损坏，不凭旧无上下文制造新上下文；其二为旧带模组伪造记录仍期待REPLAY_MODULE_UNSUPPORTED，现在精确不匹配为409 REPLAY_MODULE_CONFLICT，更新预期。随后8项针对回归/首项回退通过，最终40（含全部新battle检查/编队）实际15788退出0；不是588一次全跑。所有失败和自有副本保持。

初始1败；选择5过；扩展24过；跨模式11过；在线恢复3败；关联585中583过2败；定向8过；最终40过。唯一外部库警告为现有Starlette对httpx TestClient的弃用提示，未在本功能改依赖。Ruff修正5处导入/未用符号，最终以独立quality回执为准。Windows文本行尾在本轮文档写入后被diff检查标为CR空白，当前文档改LF，原STATE bytes单独留存，不改历史原件。

M107083的已核字典首项回退也已接入：无持久化默认时只接受首条未锁定的已拥有普通模块；首项锁定不能跳到第二条。这是读取原版回退结果，无默认/编队批量改写，无新授予，不把客户端level=1容错当拥有。新增两个自有反例分别核对首项可用与锁定首项；有默认时只用该默认，已明确保存的编队仍独立。

在线恢复先只读检查模组任务来源和所有权/当前/编队/历史，再初始化候选和激活；三种原会激活的坏备份均已拒绝，候选初始化未调用、活跃保存/坏备份bytes保持、未产生before-restore激活备份。有效在线恢复复原默认、编队和开战绑定，并保留旧当前状态的回滚备份。独立恢复和cold保存原moduleLevel，带模组Crisis结算/历史保留开战字典的locked/level，剿灭保存匹配的结束日志；剿灭奖励/模式支持范围未借此扩大。

原生验收仍因此前用户Esc停止未恢复，0新UI/Android/管理输入，无新EXE。选择/战斗是源码和自有交互检查通过，不称自然玩法或全类玩法完成；初始模块自动拥有、升级、模板/助战、特殊21、其他任务与完整模式继续。所有原始代码、库、派生元数据、GameData、保存和运行日志仅本地，公开范围为自有MIT源码/测试/文档。

## 玩家体验审计与下一步

已解锁普通模组可被原版三字段请求选为默认，响应只带增量；编队可独立保存另一已拥有模组。开战固定其ID/等级，改默认或后续升级不改旧来源；保存回放必须匹配，代理消费原记录等级。Crisis成绩在有正确加密HP和合格通关时能返回有对应字典条目的历史模组，并保留旧无模组null输出。以上是自有HTTP夹具体验，没有原版手动点击通过结论。下一先将源码检查点公开并匿名恢复，随后研究升级及初始拥有的真实构造器和系统剩余分支，不重新游玩已通过同类关卡。

复核命令先加载tools/env.ps1，再对新变更选择相关tests，以新.cache/crisis-20261204/<phase>/pytest-temp显式basetemp运行。当前集合/每阶段JUnit、实际退出码与缺口列表见module-equipment-check-summary-v1.json；不为了记录重跑通过且未受影响的项目。

## 公开源码与新恢复（实际完成）

source8b2f8f7f57135bc54a58915e0f437a922b85abdf已完整公开至MIT main 1b114768b8b17684bfc3c3ea83d306b32e41685c/tree95950769d0c293c9ca58b63bb7d80b2806f4a729（parentd1e1ff6f）。41对象/39新Blob及55新Git对象扫描、独立tree/非强推CAS/Public-MIT-ref-commit真实回读通过；1012公开/890源码/438历史在项目内匿名新目录全SHA/Git/双strict fsck/干净完整恢复，59724实际0。1744461字节增量SHA05d53dbf0dedfb0d66545b4003af34c21e862881deec61c18defaec690760abd，Git Blob141c62ae0bae4495aab9c16366c1a5b14c2d9e4a，只需原d40完整包；两latest在真实恢复后轮换，旧原bytes/包/保存/失败/发行保持。正常分支推送本次未尝试，采用授权GitHub连接器。第一次Node空闲重置明确未执行，一次纯文件重读后才上传。第一次create_commit仅返回sha，包装器错误期待tree/parents，在更新分支前停止且未保留第一次未引用对象SHA；实际重读旧ref未变后再创建一次并读完整Git提交核对树/父提交，最终只进行一次非强推ref更新，没有重复分支提交或删除旧对象。本回执晚于源码包，下一实质点收录，不递归纯回执发布。

[公开检查点](https://github.com/hanshuqimen/zuoye-yuanche/commit/1b114768b8b17684bfc3c3ea83d306b32e41685c)；完整源码分支在history/source-updates-8b2f8f7.bundle与原d40完整包中，GitHub main是已核公开映射树，不冒称正常codex/development推送成功。
