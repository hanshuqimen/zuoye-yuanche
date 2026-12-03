# 模组路由与完整字面量的静态还原（2026-12-03）

当前已在冻结2.7.71文件上还原全部36,250条托管字面量，补齐此前不能解析的2,048条定义，并把M117522的发送常量绑定到`/charBuild/unlockEquipment`。新增[自有只读工具](../tools/research/inspect_client_literals.py)及[34项自有夹具检查](../tests/test_client_literals.py)，没有新增服务器成功路由。模组解锁/选择/升级的领域事务、编队/战斗/助战及原版消费仍未实现，完整交付目标保持ACTIVE。

## 本阶段已核结果

原始metadata、当前APK提取的libtprt和冻结libil2cpp分别为SHA bf14421bbafe9c71d944ba4f97b31ecd666232640eac0829db3d84ac716ac8b8、29e7f0ffc2544370e1160bacfdfe33c5d942607c30c39a6edda299c9e1d11f8a、3ece1e7b34165233fe8c3c919cf55dfcb4406b6bbc2725def2b1242b4c0a6259。实际命令运行后这三个输入SHA全部保持；未覆盖APK、资源、旧metadata/index、存档或发行物。完整派生视图只在私有缓存，SHA aeeab25b2ce64d291809c17758901906643e770e1d5c362b590c95f62ab2b213。

REA确认本版mmap处理函数检查文件标记0x12724394，调用当前库的文件变换。对这个冻结的大文件，变换保留前8字节，处理8..0x1000、特殊0x1000..0x5000，以及0x11000之后的分块和尾部；特殊16KiB区按八个2KiB块各自重置AES-CBC上下文。种子取自经过指纹及指令形态校验的库内调用参数，格式及IV只读映射自同一ELF，工具不嵌入或输出原始密钥。文件变换材料不是账号认证信息，也不读取认证对象。小文件分支和种子字节为零的回退另有自有夹具覆盖，未冒称实际APK使用这两条分支。

规范Ghidra地址为处理函数0x23239c、文件变换0x235d94、格式函数0x235f00、分块包装0x21e784、CBC入口0x21f598；它们等于本版ELF RVA加0x100000。反编译遗漏了部分寄存器参数，已用实际指令核对种子重复传入格式函数及每块传递的key指针/长度，未据不完整原型猜测参数。库不被加载执行，分析也未启动游戏。

全部定义连续、有界且UTF-8可解。字面量堆声明1,385,340字节，实际内容1,385,339字节，最后一个零字节是4字节对齐填充。首原型在“内容必须占满整个section”的过严断言失败，原型、失败和填充调查均保留；v2只接受准确的0..3个零填充及向上4字节对齐，不放宽为任意缺口。最终全部section的offset/size与旧独立结构读取器一致；前8字节不伪装成标准metadata magic/version。

先前REA的M117522 EventOnConfirmClick读取slot0xc16c528并构造UnlockEquipmentRequest。当前冻结ELF中slot指向0xc5de470，其未初始化字符串tag为0xa0000e69，对应字面量1844，实际内容为`/charBuild/unlockEquipment`；请求三个字段charInstId/templateId/equipId沿用上轮声明/构造依据。1843和1847实际分别为`/charBuild/setEquipment`与`/charBuild/upgradeEquipment`，目前只有完整表中的字符串身份，尚未绑定受保护的发送方法，不能写成选择/升级协议全部已核或可用。

## 工具与验证

工具强制metadata/保护库的当前SHA，读取ELF时仅允许唯一文件后备段，检查ARM64/ELF形态、种子指令、段和表边界。默认只输出摘要；显式`--literal`才显示指定字面量。可选`--output`只允许项目.cache内的新JSON文件，拒绝覆盖；失败不新建输出目录。运行不依赖服务器或数据库，也不替换已有结构读取器或111条旧候选索引。

本项目内加载tools/env.ps1后，可复现本阶段三个索引的检查：

```powershell
. .\tools\env.ps1
.venv\Scripts\python.exe tools/research/inspect_client_literals.py --library .cache/crisis-20261203/module-route-research-v1/libtprt.so --literal 1843 --literal 1844 --literal 1847
```

34项检查实际退出0，Ruff通过。自有夹具覆盖1MiB分支边界、完整64KiB块和不同长度尾部、独立CBC重置、相邻明文不改、零种子回退、UTF-8/空串/NUL/对齐、错误表/指针/tag、BSS/歧义映射、指纹拒绝、工作区输出及不覆盖。一个连续CBC上下文的反例明确不能恢复后七块的首块。只用自有测试字节，未提交官方加密数据、密钥、全字符串表或代码页。既有49项模组目录检查未受影响、不为记录重跑；TestClient弃用提示继续保留。

实际CLI退出0，报告与stdout一致；工具全视图SHA与先前独立原型相同，完整header section与旧结构读取器一致，实际tag绑定成立，三个源输入SHA逐项保持。此为静态和命令行证据，没有原生UI、HTTP、存档事务或发行验收。本轮0 Android/原版/管理页面输入，未恢复用户Esc停止的Computer Use；只读ldconsole list2当次显示两个实例均停止，后续仍须重新核实而非沿用该标志。

## 会话收尾与失败

实际89296会话完成63条命令/65个RPC，有三次明确查询失败：原RVA未重定位、mmap/mprotect同名歧义，随后在同一会话用规范地址继续。实际保存10个工具schema，最初控制台selected_tools=4是旧日志常量，不能当成实际工具数。

会话到1,800秒上限关闭stdin，未及时发送public status/close；wrapper和子进程实际均退出1，public_close_succeeded为null。REA报告清理因“观测命令java与预期完整路径不同”而拒绝确认；不能标记public close成功。随后当前Windows进程与WSL完整进程清单均无本次wrapper/child或REA、Java、Ghidra分析进程；保留原stderr、completion及post-time-limit审计，没有凭旧PID强杀、重启同一目标或改工具边界。输入库SHA保持。早期进行中记录保留如下，实时状态以本节和事实账本为准。

下一以已证实的解锁请求继续核所有权、模板资格、任务/信赖/材料事务与幂等，再接编队/战斗/助战；其他模式、离线Golden、两小时、性能及HarmonyOS均未完成。旧Windows候选不含本次研究工具或上一轮模组目录改动。

## 本阶段证据

证据根.cache/crisis-20261203/：metadata-literal-decoder-v1保存首失败及padding-investigation；v2保存成功视图及verification。metadata-literal-tool-tests-v1/junit.xml和exit-code.txt为34项真实退出；metadata-literal-tool-real-v1/verification.json及cli-summary/stdout/stderr为真实CLI、输入SHA和解锁绑定。module-route-research-v1的analysis-summary、metadata-handler-instructions、decoded-module-route-literals、rea-post-time-limit-audit及report-before-literal-recovery保留当前依据和旧稿；mcp-module-protection-20261203-v1保存完整命令/ACK/RPC、伪代码/指令、失败和退出。所有官方材料、完整派生视图、原始代码/工具及日志只本地，不进Git。

## 较早进行中记录

承接[模组数据合同](module-data-contract-2026-12-03.md)，继续确认选择/解锁的真实路由及请求约束。当前服务器源码没有因此新增成功接口；完整后台、全部模式和成熟发行目标保持未完成。没有恢复用户Esc停止的界面输入，也未启动模拟器或访问管理页面。

## 已核事实

原始APK SHA为0b79b85383e21a6343283bc6bfd7a9d24eb4134abf901115f757da6a5d50f6db，IL2CPP与metadata沿用原冻结指纹。APK提取的metadata与原cached文件逐字节相同，43,646,828字节/SHA bf14421bbafe9c71d944ba4f97b31ecd666232640eac0829db3d84ac716ac8b8，排除本地缓存副本损坏的假设。36,250条字面量定义中，2,048条不能由现有plain/XOR66规则还原，文件范围准确为0x1000至0x5000。字符串数据区1,385,340字节，XOR66视图含14个charBuild路径候选，其中三个包含Equipment；没有用候选位置替代请求类型与地址的绑定证明。

上轮静态slot/间接tag试探未恢复解锁路由，当前明确保留未知；线性指令解码完整也不能单独证明保护代码已还原或导出名称真实语义。

公开[Arknights-RE作者说明](https://github.com/djpadbit/Arknights-RE#decrypting-the-global-metadatadat-without-dumping-it)讨论24.2.21的独立保护库及同一大小的特殊区块，并注明完整离线解法未完成。该资料只提供调查方向，不沿用其地址或假定算法兼容。当前APK没有libanort/libanogs；本版本libil2cpp和libmain的DT_NEEDED均直接列出libtprt.so。

本地只读提取当前libtprt.so，1,692,296字节，SHA 29e7f0ffc2544370e1160bacfdfe33c5d942607c30c39a6edda299c9e1d11f8a。它目前只是待核的保护路径，不凭依赖关系宣称已找到元数据解密器。

## 当前REA会话

使用当前整库进行REA/Ghidra静态分析，不执行该原生库。专用拥有句柄89296已实际返回ready及查询答复；绑定输入保持，输出在.cache/crisis-20261203/mcp-module-protection-20261203-v1/。Ghidra将ET_DYN映像重定位到0x100000，JNI_OnLoad规范地址为0x12641c；第一次用原RVA0x2641c查询失败，改用实际规范符号后成功，沿用同一会话。mmap/mprotect名称同时对应外部项、PLT和GOT，首次名称查询明确报歧义，随后只采用提供者返回的明确入口和引用地址。

已查看JNI加载、四个初始化器及其部分下游。依据当前REA的常量字符串解码函数0x21cf80，独立只读恢复了一条JNI类名，证明这条局部字符串路径可复现；它不是游戏协议地址，也不是特殊16KiB元数据块的解密证明。源码中的模组解锁、选择和战斗仍未完成。

下一沿当前mmap/mprotect的真实交叉引用核实元数据路径，继续确认具体输入、返回值与范围。会话是否仍运行及是否关闭，以89296实际工具句柄、最新回复和最终public status/close为准；本节不凭live文件声明当前进程状态。尚未取得完整算法或客户端原生验收。

## 本地证据

.cache/crisis-20261203/module-route-research-v1/保存literal-row-probes、literal-heap-search、metadata-source-comparison、protection-source、apk-native-members、native-protection-dependencies、tprt-export-survey、tprt-initializers、il2cpp-export-probes及tprt-class-literal-decoded。rea-module-protection-20261203-v1保存绑定整库与种子摘要；mcp对应目录保存文档化工具声明、命令/ACK/RPC及反编译输出。官方库/元数据、原始代码和工具只留本地并排除Git，不将研究候选标为服务器能力。

## 源码公开与完整新恢复

2026-12-03 source05dfc079a40d55838143275b32f39e31725c1747已完整公开至main8757d88b7d5a78b8e2bf4107ff29ca7123813bd4/treec5303958094f7ce7be9036dffd3693f53091b2c3（parent35a9ba4）。22对象/独立Git tree/19新Blob格式扫描、Public/MIT/ref/commit及非强推CAS核过；932公开/834源码420历史实际匿名全SHA/Git/双fsck/干净新恢复，53439实际0。增量1495931字节/SHA0aff994e11f6fe978b5a76854e792f61ddccaa8709e444dfb6fcf391d886371e，仅需原d40完整包；两latest恢复后轮换、旧索引原bytes/包保持。含只读字面量工具、34检查/实际CLI和解锁绑定、失败/REA超时未public close边界，不含官方表/原始库/派生视图或二进制。Node首次空闲重置明确未执行、一次纯文件重试过；update_ref实际返回success:true，包装器误按object.sha断言失败，后续ref/commit/Public/MIT回读证实更新成功，未重复提交/更新。本回执晚于源码包，下一实质检查点收录，不做纯回执递归发布。
