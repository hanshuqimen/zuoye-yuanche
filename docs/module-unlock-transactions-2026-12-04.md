# 模组材料解锁事务（2026-12-03 至 12-04）

新增原版`/charBuild/unlockEquipment`领域事务与已保存装备视图。仅普通干员非特殊ADVANCED分支；选择、升级、初始/模板/特殊模组、带模组编队/战斗/助战及其他任务仍缺，完整目标继续ACTIVE。这是源码与隔离自动检查阶段，尚无真实原版消费证明。

## 客户端依据

M117522解锁发送与charInstId/templateId/equipId沿用[路由报告](module-route-research-2026-12-03.md)，信赖双方换算与阶段等级条件沿用[资格报告](module-eligibility-contract-2026-12-03.md)。可空templateId只接默认分支，非空值仍明确未适配。不能据此宣称全部形态可用。

新增REA/Ghidra静态会话4方法/1,808字节完整线性解码。M117489读取slot0xc0a4ca0→0xc5de468/tag0xa0000e67/字面量1843，绑定setEquipment；M117474读取slot0xc0aae80→0xc5de488/tag0xa0000e6f/1847，绑定upgradeEquipment，构造还写targetLevel。请求声明分别三个/四个字段，响应均继承PlayerDeltaResponse且没有自有字段。M116643构造器只调基类；M117504为界面刷新回调。字段与客户端发送证明不等于官方后台业务已还原；本批没有选择/升级成功接口。

REA实际句柄23561终态0；status/close成功、wrapper/child退出0、片段输入SHA保持。冻结ELF、metadata、完整派生视图指纹及两route slot独立读回匹配。只是局部候选还原，不是整个原版全部逆向。没有游戏/Android/管理输入，未恢复用户Esc停止的Computer Use，不读认证/浏览器凭据、玩家或Hotfix对象。

## 事务和持久化

[领域实现](../terralocal/server/domain/modules.py)复用OperatorModule表和0040，不新增DDL。校验所属干员、展示/解锁阶段等级、信赖双方档位、此模组全部当前任务及明确费用；一次合并检查/扣材料并保存等级1。缺失费用或信赖规则不能推导免费；未实现任务保留0并阻止解锁。getTime作为明确本地准入策略，没有把有符号showEnd当成有效期。

已保存所有权阻止新seq、重新登录及并发重试重复扣费，已有待解锁行原位更新、不覆盖旧等级。材料、装备、领域事件、回执和delta组装在同一事务，晚期响应故障整笔回滚。equip只展示已保存hide/locked/level，不凭目录自动发初始模组；不自动改当前选择或保存编队。这是本阶段本地分离策略，官方自动装备行为仍待核。原版选择、属性/回放与各模式资格继续独立接线。

启动/备份恢复前只读检查所属、等级/解锁标志、关联账号、孤立/重复行及列完整性；0040及已知后继版本缺表拒绝写入。无装备的旧配置不要求模组表数据；已有装备缺匹配GameData不静默丢弃。未改现场保存或覆盖旧发行物。

## 检查、失败与范围

before-v1自有代表真实501，证明旧路由缺失。after-v1为10通过、1断言失败、2夹具setup错误：库存表名误写inventory、模板任务末参数仍指基角色、累计技能任务参数少一项；三项均为夹具问题，保留完整旧输出。修正after-v2为13通过；新增严格请求、账号隔离、原位更新/重登/时间回退、7种坏档及独立恢复后integrity-v1为31通过、保存wrapper退出0/JUnit一致。恢复工作时80662工具句柄缺失，不能补造其最终工具返回。相关同步/恢复/战斗回归仍待本批实际结果。

当前31项覆盖任务前置/第二未实现任务、信赖档位反例、阶段等级/材料不足、重复同物品合并、并发/cold/delta、晚期回滚、7类坏档在Database.initialize前拒绝且源bytes保持、独立SQLite恢复。TestClient弃用提示保留。检查数量与HTTP200不能证明原版消费或全游戏无bug。

读取中保留不存在路径的旧猜名、错误Windows glob、favor层级和测试名失败；随后用实际清单定位，无产品改动。instance-query筛选空结果不当作默认形态证明。记录更新首patch对STATE同时Delete/Add，被工具按重复目标拒绝；除已明确完成的逐字节STATE归档外，无该patch内容落盘，改用单次写入，失败不覆盖。shell末命令0不等于前面查询全部成功。

## 实际数据与下一步

主f44199a7…/18表和S4 QA614abf4e…/20表各905定义、486普通非特殊ADVANCED、476有明确一级费用/信赖规则。**476中没有任何一个只要求当前实现的EquipmentSkillCastStage任务族。** 所以真实自然解锁链仍没有通过，不能将自有31项当作476个可用。下一继续累计任务等真实前置，接初始/选择/升级和战斗，不以默认完成绕过缺口。

每版manifest及6相关表SHA前后保持；只做目录调查，不重跑未受影响全verify。源仍v077/rel77.0，具体关卡/模式/账号/当前开放资格未由计数证明。旧Windows候选不含本批代码，无新EXE、原生验收、两小时、离线Golden、性能或HarmonyOS交付。

## 证据

`.cache/crisis-20261203/`的prepare/session_module_unlock、rea/mcp-module-unlock-20261203-v1、module-unlock-contract-v1及before-v1/after-v1/after-v2/integrity-v1保存全过程。`.cache/crisis-20261204/module-unlock-contract-v1/route-bindings.json`保存新增路由/冻结SHA复核，`module-unlock-real-v1/verification.json`保存两实际版本、全部任务族和7源文件SHA。官方代码/表、库、全派生视图、原始工具与运行证据仅本地，公开只收自有源码/检查/报告。


## 2026-12-04 最终相关验证

新增31与既有277共308不同当前例，在独立阶段目录单批全部通过，90612实际退出0，Ruff/空白通过。七阶段共644执行，原失败不删除。新增断言明确战后17点小于19要求、双方同50%档仍可解锁；cold新seq并发后只留1条解锁事件。原关联277实际过；但同时启动新增反例误用tools/env.ps1的全局pytest-tmp，发生FileExistsError和rm_rf临时清理警告，属于执行失误，不是产品缺陷，也未访问现场保存。等32001真实终态0后，用全新的module-unlock-final-v1/pytest-temp单批308复验；以后每个pytest必须显式指定新的本阶段basetemp，不能共享或重用失败目录。两实际版本各6语义表指纹与manifest再绑定，7个原始文件SHA继续保持；只补版本证据，不重跑全verify。首次STATE重复目标patch拒绝的全部内容未落盘，后使用独立归档及单次写入纠正。验证汇总脚本首次把JUnit的tests.test_module_unlock误认短名，断言先于任何输出写入失败；核实真实classname后仅重读XML纠正，未重跑检查。完整阶段证据和每个test模块数量在module-unlock-check-summary-v1.json，原生/自然完整解锁及所有完整交付缺口保持。


## 2026-12-04 模组材料解锁公开与新恢复

source527cc44e40dca85e9afb8b97a25255a2ea5c91a6已完整公开至MIT main e0878f1ecee7ac5f82c497435f3331f5e99787f7/tree54071b5850d9e9dd206d0456f612346416c86329（parentc4d99bf1）。26对象/24新Blob扫描/独立Git tree/非强推CAS及Public-MIT-ref-commit实读通过；991公开/875源码/434历史在匿名新目录全SHA/Git/双strict fsck/干净恢复，14620实际0。1527987字节增量SHA ed84ef17d85391baaf967f5867d28955deafbc6eb8a363d6e08a9114664b946b，Git Blob598bc8487ce75d1ff1564d73e260cabcdb881d0d，只需原d40完整包。两latest恢复后轮换，旧指针原bytes/包/发行/保存均保留；正常分支推送本次未尝试，采用授权GitHub连接器。首Node对象显示误按JSON解析，纯文件读取已成功、改JSON.stringify后才上传，无提前或重复ref更新。本回执晚于源码包，下一实质点收录，不递归纯回执发布。

证据.cache/crisis-20261204/public-checkpoint-527cc44-20261204-v1/的remote-readback、readback-verification、verifier-exec-result及latest-rotation-verification；源码31新/277关联单批308过，真实476个普通一级规则仍需要其他任务，原生/选择升级/带模组战斗未完成，无新EXE/现场保存改动，完整目标保持ACTIVE。
