# 制造房间与原版URL接线（2026-12-21）

联合版本的房间501已解除。新增匹配制造节点、排产/收取原版URL及账号范围防重，明确联合采用管理API带登录/CSRF/审计；空目标/零数量取消使用可重算CLEAR命令，同事务领取产物与退回未用原料。schema0072不变。这里只是后台协议范围通过，不宣称原版界面、全部后勤或成熟版本完成，完整目标ACTIVE。

## 明文依据与策略缺口

现有冻结客户端明文索引route_literals确认`building/changeManufactureSolution`与`building/settleManufacture`，DTO分别为roomSlotId/targetFormulaId/solutionCount与roomSlotIdList/supplement，响应change为bool、supplement为int。制造房间13字段及buff.speed/capacity类型已核对。`Torappu.BuildingBuffDisplay`实际字段为baseBuff/buff，旧投影base错误，制造/贸易共享空投影已更正。

现有索引只保存STOP/RUN名称，没有枚举常量；0/1沿公开兼容参考。processPoint表示下一份工点、saveTime取非负节省秒floor、completeWorkTime取下一自动停工的ceil时间、补货0/1请求与同值响应、change表示成功应用，以及空目标0清空，均是明确兼容契约，当前原版消费和精确语义仍未验，不冒称已读官方函数。后续若原版反例出现，保留失败并修正契约。

容量使用具体导入阶段的容积，按配方weight限制，不把排产数量当容量；buff仅含当前非涣散每人基础速度，不捏造技能效果。计时使用联合未来疲劳/停工边界而非一直沿当前速度；没有生产时ETA=-1。独立公开参考的库存/进度做法与当前表/DTO并不完全一致，没有整体照搬。来源仅本地现有明文、匹配GameData和前阶段已有公开参考，没有受保护方法解码或认证读取。

请求严格核对原生字段、数据上限、整数/布尔、房间与资格；账号范围收据在跨登录/并发重试不再次扣发，重用键改负载拒绝。运行时既有完整building重声明覆盖客户端较早时钟；新增无中间全量的收取增量检查确认了这点，没有为制造另补万能成功响应。

## 检查与保留失败

38项不同检查具通过证据（34新、1更新前阶段501检查、3受影响建造检查），38成功执行；1审计故障夹具错误保留：audit是create_admin_app内部函数，不能按模块属性替换，改为AuditLog写入事件注入故障后仅补失败项。其余7成功没有重跑。8Python Ruff过，初始1导入格式问题修正。未重跑未受影响的旧97持久化、46制造数学、20联合数学或39心情数学。

覆盖字段/计时、实际增量、补货、满仓、取消退料/领取、防重并发与新登录、冷启动收据/完整user、非法请求全库回滚、后台登录/CSRF/审计及异常后回滚。旧v1不因原版请求而静默采用联合版本，别的账号不能借相同槽名修改。训练/普通建造三项相关检查保持通过。没有Android输入或原版画面检查。

## 冻结V077实际HTTP

使用V077/77.6.0 Change123576/2026-09-17/client2.7.71的新项目内SQL副本，新QA四名持有干员明确600万AP、两名进驻、两厂3级及控制5/发电3/人力1和原料为明确准备。24次进程内ASGI请求：20游戏/4管理，18正常200及6预期401/403/409/422/404。两厂芯片/赤金排产、无中间全量的芯片领取、批量收取与免费补货、重试/重登录收据无写、取消、building/sync及拒绝检查有证据；最终6账号收据、10AP版本、1管理采用审计。

v1顺序完成18请求后，取消后的客户端影子比较失败：只差pushFlags.status与status.lastOnlineTs，制造/库存及其他字段一致。脚本以领域SDK登录后遗漏正常account/syncData初始化，未反向填充期望值。保留v1脚本/SQL/响应与只输出路径的诊断；v2从失败SQL新副本开始，完成新登录全量初始化并继续剩余6请求，没有重跑通过的排产/收取。取消业务增量与登录初始化缺口分别记录，不把v1比较写成全绿。

最终冷启动及新本地SQL副本137表/完整user一致，原始与失败SQL均保持，原始旧行除候选全局QA时钟保持。v2会话81541终态1f0e2f/exit0。actual-http-v2/verification.json保留18前缀与6继续的证据说明；不是重下载、远程恢复或原版客户端验收。Android/新战斗/新专精均0，旧发行物未覆盖。

## 下一步

继续明确无人机`building/accelerateSolution`（已定位，但未实现）、完整后勤技能/贸易/自然初始化和管理页面；复核计时/补货/空目标等兼容策略的原版消费。完整高级模式/活动、原版Golden/断网/两小时/完整性能/HarmonyOS及新EXE未完，旧EXE仍0042。原生Esc停止未归还，不操作Android或被阻止页面。

证据：`.cache/building-manufacture-wire-20261221/validation-summary-v1.json`、plain-contract/routes/display-v1.json、各独立检查目录、actual-http-v1/shadow-diff-paths-v1.json、actual-http-v2/verification.json、ruff-final-v1.txt。数据/存档/收据/凭据/私有响应及第三方工具仅本地；只提交自有代码、检查和文档，不计算文件SHA或做任何下载验收。


## 上传回执

制造协议源码6853036/schema0072已上传Public MIT main0dd90d5，treeee034cf/父c7c3f14；32上传对象/1492自有文件/553开发提交、4910792字节历史包，35新Git对象/24新blob路径及凭据样式审查过。原始blob/tree/commit/ref及单次非强制CAS回执在.cache/building-manufacture-wire-20261221/public-checkpoint-manufacture-wire-v1。制造房间501已解除、两原版URL/13字段/账号防重/取消退料/全量增量和管理采用登录CSRF审计已接；38不同检查（34新4相关）通过/38成功、1审计夹具错误修正保留，8Python Ruff过；V077明确AP/设施/原料两厂两人QA24ASGI含18前缀6继续、18正常6拒绝、6收据/10AP版本/1审计，无中间全量收取delta、跨登录重试无写、全137表拒绝回滚/cold及新本地SQL副本137表完整user有据；v1登录初始化缺口失败现场保持。计时/补货等为明示兼容策略，原版消费未验。无人机加速/全部技能/贸易/自然初始化/新EXE和完整目标未完ACTIVE，旧EXE0042。0Android/受保护解码，无文件SHA或下载验收，仅据上传回执，不冒称下载恢复通过。
