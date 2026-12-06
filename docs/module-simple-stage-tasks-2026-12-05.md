# SIMPLE关卡任务：生产、选择器与兼容（2026-12-05）

此阶段继续完整后台目标；源码262200f、公开7e61980及本地回执4234cfb均已实读，Git原先干净。上一goal轮属有实质进度，106指定击杀事务、422当前检查及匿名恢复并非等待或完整交付。当前新增仅项目内，自有QA和冻结静态REA；用户Esc后的Computer Use未恢复，0原版/Android/管理输入。

## 研究依据

新冻结REA会话v1：M66405、66406、66409、66415，共1780字节，60743实际0/2e90f4，artifact21955fbb9a001f7003db2d7d5ceecc701dcd4f6d4822e390c2a218063325c2e1，wrapper3884/child35400，公开status/close成功且制品不变。v2：Entity.OnFinish/M66072和LogExtraBattleInfoWithNoTarget.Execute/M94625，共1200字节，19219实际0/239e5c，artifact54f2e6d24e52e4ed071dfbab63adab6d6716b937f502f4b38f231d466d56f420，wrapper43232/child43124，同样实际终态。共6不同方法2980字节，不是完整原游戏逆向。

M66409非空参数格式SIMPLE,{0},fall_down后调用M66406加1；格式用冻结literal17087/受验证tag及ELF槽实读，不凭方法名。M66406写runtime extraBattleInfoStats@50并对已有整数加法；重载M66405可显式覆盖，当前坠落调用使用非覆盖重载。M66415伪代码仍缺分支表，不能说它已完整解开；实际坠落路径另由M66072核实：死亡判定成立且reason3时，直接以自身Entity.get_id写M66409，来源角色和其是否部署不是此键的维度。Enum3/FALLDOWN与此前IfReasonIsDeath、id getter证据相接，不读取Hotfix/玩家对象。

76条静态分支只用于定位，不能替代执行或伪代码。旧完整REA M94598（2026-11-27的真实限定分支表捕获与68776终态）case1按Entity.id和固定/黑板回退key构造三字段SIMPLE。当前新M94625另核无目标写法使用两个逗号，不能误当星号。相关frozen literal为key、,,、{0},{1},{2}；具体槽与tag保存在本地。

本地固定a550f5e048bb94e7cdefc6eb97a4091f0c4c7add的buff_template_data.json实读27996217字节，Git blob a94bbb391fded80e59db38ad7c3ded89e25fd682，SHA b119917318c464f92d28fc5eb40b2069e3644674d26cace165f17bf9044e00ff，与原下载回执相同。talr_s_2[dmg]的ON_BUFF_START含SIMPLE/output_unmovable、BUFF_OWNER、additionValue1、loadKeyFromBlackBoard=true。GetStringOrDefault参数的黑板键是key，默认值为配置事件名；并非把配置名直接当黑板键。实际技能表黑板没有配置名不能据此推断事件不写。

7项坠落只要求非助战编入，1项束缚明确上场。表中的SIMPLE,*,output_unmovable与真实分实体生产者对应，不能只等字面星号。只为这个已核实选择器汇总合法非空实体ID的同名事件，空实体/字面星号/错误格式不纳入；这是匹配任务和生产者导出的显式本地后台解释，不宣称取得官方服务器任务算法或原生报文。

## 首次实现时的状态（最终检查见后文）

新增准入v2与事件codec v2，同时保留旧v1准入重建、codec和106条旧规则hash，不能因为更新支持8 SIMPLE而使旧空准入突然出现条目。坠落不要求SPAWN，束缚要求本人主角色ID部署；事件保留选中分实体事实，重试对事实做比较，不能仅凭聚合总数掩盖来源改变。完整边界、旧回执、匹配版本接口和公开恢复仍待本阶段验证。

初始4个正向自有原/替代形态例全部实际返回200但任务0，57993e实际1。实现后坠落2过、束缚2因旧codec按“行数不超过选择器数”的约束拒绝（901b06实际1）；改为有界4096个唯一原始事件行后4例实际过，bee11a实际0。旧codec精确选择语义仍保留，未用空成功消除失败。

首次检索将Windows通配符作为路径、一次读取误找REA制品目录而非MCP导出目录，均已定位纠正；聚合输出截断改为限量读取，未据此判断成功。只读查技能误用不存在的GameData.skill一次AttributeError，改用已存在的table接口。全部失败和旧源材料保留。

## 本地证据与下一步

.cache/crisis-20261205/rea-module-simple-events-20261205-v1/v2及mcp对应目录保存完整制品、RPC、公开关闭、规范化伪代码和实际会话摘要；module-simple-research-v1保存字面量/动作引用；module-simple-*.xml为阶段检查。新原始数据、伪代码、存档和运行输出均不提交Git。

下一补边界/反例、v1旧空准入与既成回执、原子回滚/并发/冷恢复/坏档及双匹配数据。完整自然前置/初始模组拥有、MAIN/NORMAL/ALL、原版、成熟EXE、断网Golden/两小时/性能/HarmonyOS和完整目标仍未完成。

## 当前实现及最终阶段证据

8条SIMPLE已接入：每匹配版本7个fall_down只编入、1个output_unmovable需本人部署；当前EquipmentEventStageMore共114条有相应规则实现。准入v2按版本重建，旧v1仍仅DEATHDETAIL，即使当前数据已支持SIMPLE，旧空准入不会新增条目。两种规则分别使用旧死亡规则policy和新SIMPLE规则policy，106旧规则哈希不改。旧v1既成死亡事件的codec、同战斗重试和cold均有新增2例验证。

事件codec v2保留选中分实体事实，只有明确的SIMPLE,*,output_unmovable选择器可匹配合法非空实体，其他键仍精确相等；不把字面星号和无目标空实体充作该计数。旧codec v1保持精确选择，不静默升降级已保存回执。选择器聚合与非空实体约束是已记录的本地后台解释，原生消费仍待验。动作日志case1与ExtraLogType.DEATHDETAIL=1属于不同枚举，不相互代用。未引入GameData默认值补全或新DDL。

本批6阶段536次执行，当前524个不同用例具通过证据：新102、原有422。boundaries-v1 128通过（88 SIMPLE/40 codec，其中32旧codec）；related-v1 392通过（原有390及新旧v1死亡兼容2），33689实际0/2a8f81；proxy-v1新4通过，a9a810实际0。历史6次失败/0 setup错误保持：初始4例缺功能，之后2例多实体行预算错误。不是一次全套或完整游戏零bug。

覆盖两形态、部署缺失/null/零的不同语义、星级/失败/阶段/事件池/错误名称、错误保存形态、多个实体事实/等价集合/并发/重复冲突、旧v1空准入不追补、v2不能伪装v1、20个重签语义坏档、事件已存在后注入响应500并全库回滚、四个独立备份真恢复，代理用回放保存形态而非当前编队。新代理4例结束后即停止，无原版关卡游玩或重复游玩。

Ruff首次10问题为1个导入排序和9个导入fixture遮蔽（F811），通过显式fixture别名赋值与导入合并修正；独立9675e4实际0，最终含新proxy的Ruff和空白60f404实际0。没有通过放宽实际任务断言消除失败；原先“未实现SIMPLE”的测试改为未支持事件名，已支持8条用新正反例覆盖。

## 两个匹配版本、四个独立HTTP档案

数据版本仍为a90541b4310f3578e370526865ad2a56eef4a579c11fc42000f8233092249d2a（19表/20输入文件）及acbfb7ad1496613c75df7f89b0ba5cb3f526e8ca9ad49d7ef7ea4397661f2ed5（21表/22输入文件）。每版各新建暗索main_03-03和裁度main_05-08档案，均核MAIN/NORMAL/NONE、无预置/补丁/AP保护、前章开放时间及具体前关。成长/信赖与PASS为QA准备；不向现用或官方保存写入。

共12条ASGI 200（每档编队、开始、一次自编加密三星结算），暗索不部署、坠落计数1使任务1/1；裁度部署、两个明确标为QA的实体7+5达到表阈值12使任务1/1。没有手写任务进度、事件或高级模组拥有，未自动解锁模组。每次delta与full sync一致，cold一致，四个独立备份实际恢复85表逐行一致、integrity/FK通过，所有源及副本20/22输入SHA不变。45867实际0/21f3e9。

每版956条任务哈希比较仅8 SIMPLE改变、948不变（含106旧DEATHDETAIL），当前支持114指定关卡事件规则。审计加载262200f的旧module_missions及旧module_event_missions，两者依赖明确绑定，避免“旧入口调用新规则”伪造不变结果。表目录/QA通关不代表其余活动当前开放或账号自然前置已满足。

新REA只用于上述生产合同；冻结表/动作、有限自动接口、统计夹具与原版消费分开。无新原版/Android/管理/TLS/EXE验收，成熟Windows、Golden、两小时、性能/HarmonyOS、其他完整模式、MAIN/NORMAL/ALL及初始模组自然拥有仍未完成。下一核累计EquipmentEventTotal及其选择器/资格，不能把指定关卡目标1套入累计任务。

证据：module-simple-v1/check-summary.json（60f404实际0）、module-simple-real-api-v1/verification.json、verify_module_simple_real_api_20261205_v1.py及各阶段JUnit；先保存本批源码检查点，再作公开匿名新项目目录恢复。此前262200f公开7e61980和所有旧包、存档、失败、发行及Git历史保持。

## 公开检查点实际完成

2026-12-05 SIMPLE关卡任务source0160265d23aa2452e7435e26314c532edd22fd69已公开MIT mainb2a2731d7b317df73656952529a4fc4ab08deb22/tree2c26e91648b6d8f6ea5ba5dc78b93fa080451fef（父7e61980）。28上传对象/27新Blob/42新Git对象扫描，独立Git tree/逐Blob SHA/Public-MIT-ref-父实读及单次非强推expected-SHA更新过；1121公开文件/966源码/465完整历史匿名新项目目录全SHA/Git/双strict fsck/干净恢复，97897实际0/03c841。两latest实际0后轮换，e26fff实际0，旧raw指针与旧所有包/存档/失败/发行/Git历史保持。source-updates-0160265.bundle为2276174字节，SHA 39e69edba3aac245ed32f7007507f144513e59771353ea900210eb29ce409dfe，Git blob 1afa188d16df156b166907e2adbf6fb3a4dbc8ac，仅需原d40基包。Node闲置重置明确首次纯FS代码未执行，完整返回保存后仅纯FS重读一次；本批create-tree/create-commit/CAS-ref各一次，无GitHub变更重试，正常源码分支push未尝试，使用授权连接器。包含此前4234cfb回执；本次回执晚于包，下个实质点收录，不递归纯回执发布。

证据根.cache/crisis-20261205/public-checkpoint-0160265-20261205-v1/：prepared、expected-tree、uploaded-028、created-commit完整响应、remote-readback、readback-verification、verifier-exec-result、latest-rotation-verification、preparation-events/publication-events，以及anonymous-public-clone、restored-development。此回执作为后续本地独立提交保存；旧Windows字段全部保持，不含当前源码，未冒称新发行。
