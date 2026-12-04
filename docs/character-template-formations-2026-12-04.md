# 角色形态独立编队保存（2026-12-04）

0042_squad_templates已接：每个SquadSlot追加SQL NULL兼容的template_state JSON原子值，使用独立不可变Selection/TemplateSkill领域值；包含版本policy、GameData hash、currentTmpl及每形态技能/装备。0041仍属已知增量路径，不重建肉鸽父表；旧列/旧行/旧战斗含义保留。原版NativeSquadSlot与肉鸽/本地通用槽位分开，严格验证null分支、选中键、字典、嵌套类型和上限；同步按PlayerSquadMemberProto的独立状态组装。

账号/母角色/已拥有形态/实际数据版本、每形态技能解锁及已拥有普通模组作用域均验证；不根据客户端tmpl授予所有权。角色页current_template、每个编队及其技能/装备互不覆盖；changeSkill只修改当前所选形态的永久默认技能，不改其它默认或角色页形态。完整提交map替换该槽位map，未提及的主形态后备列保留旧同实例值，新槽位参考实际主角色默认；这些是明确本地政策，非官方后台逆向结论。空装备归一化None，独立INITIAL只接受显式已拥有一级，未自动发放/解锁/升级。新增变更事件按完整formation hash记录，重试/同内容新序号不重复写事件；收据、技能、槽位、事件与delta同事务。

141不同当前例具通过证据（39新/102关联），9阶段179执行，3失败/33setup ERROR完整保留，不是单批141全绿。前测2ec29c真实422拒currentTmpl/tmpl；首实现207039单例过。expanded-v1为1过/33夹具初始化错，模组误挂主角色charEquip索引，导入正确拒绝；仅改夹具为真实模板索引，生产校验未放宽，49644实际0/7bc605修后33过。67913关联104中103过/一新认证断言失败：请求漏seq，既有REQUEST_ID规则先返400；补序号32ad69实际0，401/外账号404/未拥有409/零写通过，未改认证顺序。

后续审查新增旧收据实测956991真实409 IDEMPOTENCY_CONFLICT：模型扩展让普通槽位hash多了两个None字段。现按NativeSquadSlot.wire的实际字段计算统一指纹，老三字段收据原样重试；两个定向过，46422最后9ec44e实际0同时证明真实数据v2 helper成功。新增删账号引用及重算校验和的坏形态备份拒绝/不发布恢复目标/源与现用自有QA不变，84e83a两例实际0。其余范围含两编队及角色页选择、选中/非选中默认技能、partial map政策、模板模组串用/未拥有、严格9分支、10坏档preflight先于Database.initialize且bytes保持、六并发/四收据/一事件、晚期500全回滚、备份/cold、0041新增列及DDL中断回滚。所有失败/修正都留，Ruff/空白bd004d实际0。

两个新真实19/21表a90541b4/acbfb7ad QA各7次ASGI请求，当前v2共14：独立两编队、主/两个替换形态的3/2/2技能选择、角色页切换、changeSkill、精确delta、冷启、旧请求回执及新序号同内容均过，三编队事件/两永久形态记录、20/22源与副本文件SHA、数据库完整/FK和资源/模块行保持。46422实际0/9ec44e。先前v1同14执行16916实际0/994385保留，因修正请求hash重新在新v2目录验证；两批共28次执行，不称28不同业务能力。不读官方/现用保存；关卡PASS和phase2是明确自有QA前置，不证明自然通关、当前开放、原版显示或战斗。

当前仅编队后台读写已接；形态编队进入旧战斗暂仍501（并核未扣费/未建会话），原版battleStart的形态槽位/有效定义/独立技能皮肤/装备快照、代理回放、Crisis共享捕获仍待继续；未取消保护或用主形态假成功。main_14-20的ALL准入差异保持，未篡改为NONE。0新增原版/Android/管理/REA/EXE，复用上轮40436的13方法2636静态字节依据；原版Esc停止保持。旧b836 EXE不含本批，成熟Windows、断网Golden/两小时/性能/HarmonyOS及完整目标均未完成。

原版消费者依据见[静态编队协议](character-template-squads-2026-12-04.md)，角色页保存见[0041阶段](character-templates-2026-12-04.md)。本地证据为.cache/crisis-20261204/template-formation-check-summary-v1.json、template-formation-*.xml、template-formation-real-api-v1/v2/verification.json；raw GameData、QA数据库及令牌只留本地，不进入Git。两个猜测测试文件名的读取失败已改用rg文件清单定位，没有执行这些不存在的检查，也不计入通过数。

## 本阶段源码已公开并完整恢复

source1af77d575c0d9f80bc201a2d210c60c14657866f→公开MIT main037bbaed4acbccd78a6cae4c5c9fba090ebb8cde/treea970732f9c871907195ff74a352e32f7c5b7ae9b（parent88a84ec）。40上传对象/45新Blob/67新Git对象扫描、独立tree与全Blob ID、Public/MIT/ref/commit/父项实读及非强推expected-SHA更新过；1059公开文件/922源码/450完整提交匿名新项目目录全SHA/Git/双strict fsck/干净恢复，72161实际0/终态0a24e1。新增量2048593字节，SHA e276fd3795a1ef735da2d70df98b27b94cf783a0c488b80bbfdb33292bd633fe，blob a0d4a6001909e0900feb4eb669dc8cd31e7e2258，仅需原d40完整包；旧检查点/包/保存/发行保持，两latest在实际恢复后轮换，旧raw指针保存在pointers-before-rotation。正常源码分支push本轮未尝试，授权连接器发布。Node首次空闲重置明确未执行，仅纯文件读取重试一次，无Git变更重试。上轮b65c9b8回执、168d1dd编队研究与本批0042均已收录；本回执晚于源码包，下个实质点收录，不递归发布纯回执。
