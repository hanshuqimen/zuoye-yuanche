# 模组伤害任务依据（2026-12-06）

完整后台目标ACTIVE，起点2e1b550干净，上一轮824相关检查、10事件阈值任务、新Windows候选2CLI/18HTTPS/cold及公开06b0d5f→5010e55匿名完整恢复均是实际进度，不重跑。全部新增限项目内，宿主full access/never；用户Esc后的Computer Use未归还，本批0原版/Android/管理输入，不读取认证或现用保存。

## 实际匹配数据

两版本a90541b...19表、acbfb7ad...21表各108项伤害任务，6模板84/4/10/6/3/1：DamageTotal、DamageStage、BattleCharDamage、DamageTotalWithToken、DamageTypeTotal、DamageTypeStage。普通DamageTotal参数0是总伤害、1是神经、4是凋亡；DamageType模板5是元素伤害，不能混用两种编号或将4当治疗。逐条原始数据仅本地matched-damage-tasks.json；具体关卡/模式/开放仍须逐项，不能由目录推断可玩。

## 已有REA复用与一次重复研究

先前29978/v3的9主体9024字节与44582/v4的3主体3196字节均有实际0、public close/输入保持证据。现已复用M66437、66440、66441、66447、66448、66450及66446的规范输出；原受保护字段offset仍不能直接使用。新会话40611实际0/ac5a06，5主体5668字节、artifact a99b479c1c0b20f4e892bc367a1c4ad88363564869daed8b70c02576f2ed3efc，wrapper4960/child26916、public status/close/输入保持。随后实读旧目录确认这5个都已在29978内验证且体SHA逐一相同：本次是重复静态查询，不算5个新唯一方法；以后先索引已有体再选新点，不再重复此5体。证据serialization-repeat-and-reuse-proof.json保留事实。

## 目前取得的协议结构

M66437调用GenerateCharList；普通路径在玩家/CharInfo匹配后用Int32.ToString生成charList键，不是把角色ID或直接charAdvancedStats当作当前快照。预置、助战、军团等分支分开，相关其他分支不据本次当普通自有编队。M66441返回7项：0/1来自ToListOutputDamageRange的两个Single装箱，2为快照列表，3为CharInfo八项，4为ToListElementDamage（总输出+元素列表），5为EP爆发计数，6为按DamageType列表。只读/忽略快照、access/hash/package、反作弊及其他无关字段；实际适配尚未实现。

M66446构造在EnumInt32ToInt.Convert(6)后为元素列表填6-1项、按DamageType列表填6项；ToListElementDamage在元素前加总输出，故两个输出子数组各6个元素。fa24a6查询到共享Convert方法spec222332，返回int，不把它误称反射枚举数量。值为float/Single装箱，不能直接套旧100000整数计数预算、按局部小数丢弃或把最终progress分母当伤害量。官方后台小数累计/呈现取整规则尚无依据，后续本地策略必须明确并保存完整事实，不冒称还原。

## 下一步

新选66398 LogModifier、66399 LogEpModifier、66401 LogCharacterSnapshot核写入侧（此前9+3没有此三体），进一步确认总伤害/各元素与Token所属。当前尚无新伤害结算实现；需要确定自有实例/形态/召唤物绑定、数值与部分进度、指定关和按场累计后再实现，并保留旧Hash/保存兼容。两个数值数组来源、普通与其他模式、当前开放及本地政策分别验；不将HTTP200或夹具当原版成功。


## 写入侧、正负号与实例归属（2026-12-06续）

18550实际0/bf53f8，66398/66399/66401共3688字节，artifact5721b50f50da06e84c1f6c17507aeff69ee53da9dbdd029c6e4d17524356a822，wrapper27888/child15464；78076实际0/621984，70130/70132/70150共856字节，artifactbd84aac764be450e7f98a3a1ef86a05caa23aff4773c7dc5c665603a851c373f，wrapper22932/child29988。两者public status/close及输入保持。

LogModifier将get_finalDelta转float，普通输出在isDamage时直接累加有符号值；DamageType列表则累加ABS。LogEpModifier只在targetType5及isElementDamage时累计elementType-1项；getter进一步确认isElementDamage需DeltaType2，finalDelta为TSMath.Max(0,value)乘DeltaType为1时+1、其他非0时-1。70804d元数据将Max/Multiply/Implicit及deltaType/value对上，不能按名字把凋亡、HP元素伤害或正负号混同。按角色data的get_characterId作运行统计键，但输出charList键由匹配CharInfo实例编号生成；根/形态/助战/召唤物还需各自冻结归属，不能收到一个键就判自有。

identity52056实际0/03020b、artifact9351b7dbf09363ec7e9fdcb2ec478e1b1fe4da22718d33a88c3a99f0dbf12091，2584字节三个候选体、wrapper15900/child8732、public close/输入保持。第一个29531请求provider_timeout，后两查询返回；不能由外层0称三方法全成功。66393和旧研究一样在异常边界进入相邻代码，不采该尾段为证明。66443构造确认charAdvancedStats为独立新字典，TakeSnapshot不能用运行时原始字典的假字段代替输出charList。当前37517先以已解析66443暖机后再读29531，这是一次根据retryable超时作的明确重试；未重复游戏或读取实时对象，后续按实际工具终态登记。

## 独立数值事实与当前检查

新增domain/battle_damage.py和protocol/battle_damage.py，尚未挂入普通结算。只选择给定自有实例的charList，取4/6两个6项数值向量，其他格子/快照/CharInfo及foreign实例内容不读不存。缺失/null池与明确空池、独立未知向量均区分；接受K/V列表和字符串键对象是明确本地集合策略，不冒称两种形状都经原版观察。数值以规范十进制字符串保留小数/符号，金额/精度/池和总幅度预算均是本地准入。DamageType按已证ABS源拒负数，而输出/EP保留负数。只建立事实，不做官方未知小数舍入推断或发进度。

初版7e9976实际0/72过；写入侧证据否定初版对按类型负数也允许的宽解释，已保留旧源码与测试，收紧该向量非负并增加两个反例；4190b4实际0/74当前过，Ruff过。覆盖未知/空/选定键、字段命名空间、只保留指定格、标准数值等价、小数精度、NaN/无穷/布尔/字符串拒绝、畸形及重复、额度/选择预算和坏收据恢复；没有用这些纯codec测试冒称任务、事务、重启、Windows或原版通过。旧824和新EXE18HTTPS未受路由改动，不为记录重跑。新解析器不在旧Windows候选，两个latest仅将contains_current_source标false，旧raw均保留。

## 未完成与下个实现点

108任务和全部模式目标保留：先将已证普通自有数值接到版本化冻结准入/事实/原子结算/冲突与只读预检，再评估102个非Token规则及6个含Token规则的完整来源；不能因根干员parser通过就将含召唤物的一类标完成。小数不能每场先截断；必须保存完整贡献，并在重启、回滚、备份和重复请求中保持。官方后台舍入与失败/演习/其他模式资格仍未知，任何本地显示/成功清关政策明确记录。现有module_mission_events.observed_count是0..100000整数、progress也是整数，不能把150000.25直接塞入它；需要明确的贡献事实/小数累计保存设计，不能偷偷丢弃或触发SQL错误。只读预检对零进度且有新小数来源也需专门核验，不能复用旧“零进度无来源”的假设。

## 五种求值器与实际验证（2026-12-06续）

已接EquipmentDamageTotal、DamageStage、BattleCharDamage、DamageTypeTotal、DamageTypeStage五求值器，实际两版本各102规则改为独立伤害policy/hash，其余854/956完全不变；6条DamageTotalWithToken保持未实现。规则映射不代表102条原版可玩：5个指定关实际只有main_07-02当前MAIN/NORMAL/NONE入口已支持。act19side_03、act16side_07为ACTIVITY且AP保护1，sub_05-4-3为SUB，main_14-06为MAIN/NORMAL/NORMAL。草案未证ALL已被数据反例否定并更正；四关分别预期501，全库保持，不能用合成test_1覆盖模式缺口。

native_start冻结版本/自有编队/形态/初始成长及时间；finish只选charList实例取独立Damage事实、hash与重试比较，不改变旧outcome/usage/事件hash。普通输出/EP取减少方向，DamageType用非负ABS；Stage核实际关卡/stars/阈值，按场阈值不跨战相加。成功普通2/3星、E2展示准入、floor(sum)显示和集合/数值预算均明确本地政策，官方舍入、失败/演习及其他模式未知。

无DDL：ModuleMissionEvent.observed_count=1表示贡献存在，不能解读为伤害量；真正数量和精确前后总数、parent_battle_id存独立hash的版本化native_context ledger。使用Fraction(Decimal)与无Decimal全局舍入的有限十进制格式，0.25显示0仍保留来源，后0.75可跨重启成1。读取上一收据进行新结算，启动只读重建全事件唯一父链/所有贡献，不能凭相同时间戳或随机battleID排序；孤立/循环/断链/完成后追加/错数量/错目标等拒绝。预检分派在旧零进度分支之前。没有把150000.25塞进0..100000整数计数，达到目标后不增加来源；旧无KEY/旧事实不追补。

762当前不同检查分阶段有通过证据：74纯codec、119新HTTP/持久化/边界/代理、569关联；不是一条总套件或全游戏零bug证明。首7正向HTTP复现真实缺口（26eea9实际1），接线后7过（29cfaa实际0）。扩展v2为95过/4失败（25241实际1/8065a4），4项是夹具错用既有备份函数签名，修正并真正逐行核对恢复库后4过（131fa4实际0）。边界16过/2失败（e52636实际1），原因是测试开始test_2却仍编码test_1，产品正确409；同步夹具关卡后2过（532311实际0）。代理2过（19fab5实际0）。13历史失败与所有现场/JUnit均保留，未受影响95/16不为更新记录重跑。关联569过（67647实际0/250965），Ruff9文件过（be4d08）；先前一次I001已修为多行导入。

新检查覆盖小数显示0的冷恢复与真备份/全85表、root/patch及录制代理形态、ordinary/EP/type命名空间和方向、指定关/星级、低于阈值不跨场、unknown/null/empty/foreign/错向量/失败不计、并发/语义等价重试/冲突全库保持、材料目标、晚期500全库回滚、畸形API400、外账号先404、14类重签坏档启动只读拒绝及零显示来源不能删。所有统计/战斗/成长/奖励配置皆自有QA，不是原版游玩。

87007实际0/f3ac43：两实际冻结版本各1新档，共60 ASGI（52预期200/8预期501），具体2个已支持关卡的模式/前关/前章/开放时间已核；六正向代表含总量150000.25、神经/凋亡0.25+0.75、HP元素、按场及指定主线，四未接模式明确拒绝。两85表真备份逐行恢复/integrity-FK、cold全sync、delta及源/复制20/22输入SHA保持。部分前关/PASS、成长/信赖、统计、空掉落为QA；未手写模组任务进度或高级模组拥有，不证明自然前置或全部关卡可玩。

37517实际0/189ae9，wrapper16860/child29608，artifact9351b7...保持，公开status/close，暖机后29531成功查询。方法返回静态字典查找或Hotfix分支，尚不足以证明召唤物映射；不会把6项Token补成根干员统计。旧timeout和66393错误尾段不抹去。第一次组合apply_patch因为向前锚点顺序而验证拒绝，核实无文件变动后分别按当前锚点成功应用；不是部分实施通过。

当前伤害源码尚未在旧Windows候选；当前公开基线source06b0d5f→main5010e55，准备新实质源码检查点，待实读和匿名新目录恢复后才登记完成。0新原版/Android/管理输入，全部新制品Root内；完整后台、6项Token、4指定关模式、Windows及最终验收继续未完成。


## 公开与完整恢复

2026-12-06 伤害源码46c12e0已公开MIT main7f2ddab93f27254b8b3aed219e33373cc6271135/tree41e3db22ede72829203afb0449b3cbde869b378c（父5010e55）。30上传对象/28新Blob/43新Git对象扫描、独立tree/每Blob/仓库MIT-ref-父回读及单次非强推CAS过。1169公开文件/1002源码/473完整历史匿名新Root目录全SHA/Git/双strict fsck/干净恢复，85650实际0/ca819e。增量2594981字节/SHA1c50955be04426fe3691c161572c781dc2f3e4c5a5993810295bdcc3d27ab0e4，仅需旧d40基包。两latest原raw保存后同一时间戳轮换，Windows原字段保持且不含本批；全部旧包/保存/发行/失败/Git历史保留。Node首次纯FS因闲置重置明确未执行，完整返回保存后仅纯FS重读一次；GitHub mutations无重试。本回执晚于包，下个实质点收录，不递归发布纯回执。权威heartbeat-latest与CHECKPOINTS。
