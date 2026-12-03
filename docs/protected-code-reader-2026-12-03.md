# 受保护代码的离线分块阅读工具（2026-12-03）

新增自有[client_code_blocks.py](../tools/research/client_code_blocks.py)，供继续REA时读取分块保护区。它根据本版libtprt实际变换方法实现纯字节操作，返回新副本；不加载原生库、不读取进程、没有网络、文件写入或服务器调用。任务统计研究见[当前报告](module-mission-stats-2026-12-03.md)。不是完整游戏逆向、全库解密或模组任务已可用。

## 已核操作与调用边界

完整64KiB块只变换前16KiB。非零排列字从高位到低位取八个半字节，表达源块到目标块的方向；只对每八个完整块重排，剩余不足八个的完整块在原位处理。最后不足64KiB的尾段全部处理。变换字节取seed的第16至23位，零时按实际帮助函数使用备用字节。排列为零表示不重排，不能误当八个零目的槽。首AES区、输入指针调整、ELF描述记录和运行时种子由调用者另外绑定，本工具不猜测。

本地工具额外拒绝重复/越界目的槽、非严格32位参数、可变输入和超过128MiB的单区；这是离线研究限制，不冒称原版验证规则或游戏业务上限。所有分块移动从原输入读取，防止原位覆盖后复制错块。没有给未知调用生成成功返回或代码桩。

## 验证及限制

24项新自有检查和Ruff通过。夹具使用不同块字节，分别验证排列方向/高位顺序、两组互不串块、未满组保持原位、普通未保护区、整段尾部、零排列/显式恒等、种子选择、不可变输入和非法参数/研究限额；未复跑未受影响的91项信赖与GameData检查、34项字面量工具检查。TestClient依赖弃用提示保留。

在冻结原ELF与保护库的SHA校验后，新工具处理候选规则的118,096,296字节常规区，与两个独立启动、明确仅文件代码且绑定SDK-v3指纹的既有快照全部16KiB逐字节一致；另与独立按页推导得到的9方法/9,024字节SHA全部一致。原文件的前后SHA保持，派生完整区域仅在内存中生成，官方材料不进入Git。此处只确认seed的有效中间字节，不声称已取得完整运行时seed；描述记录与全范围/首AES区的绑定仍未完成，不能用检查数推广全部方法或不同客户端。

证据.cache/crisis-20261203/code-blocks-check-v1含24项实际pytest0/junit/弃用提示；code-blocks-real-v1/verification.json含新工具与两个既有代码文件及9方法的比较、两输入前后SHA和范围限制。原REA分块帮助函数、向量顺序、上游分支与独立页证据见module-mission-stats报告索引。无新增游戏成功接口、DB/客户端操作或Windows发行物，完整后台与所有模式仍未交付。

## 公开与新目录恢复

2026-12-03 sourced5a19b0a71003c115108f482ce177a25fe0c3236已完整公开main31c0bcc692de0be23a5fc992bf85f9ed44204216/treedfc0d9267faa0769dc0a51d648d0e0f0f9663b42（parent27f99203）；27对象/独立Git tree/39新Blob格式扫描、Public/MIT/ref/commit及非强推CAS实际回读过。953公开文件匿名下载全SHA/Git核对，849源码/426历史在项目内新目录完整恢复、全SHA/Git/两库严格fsck/干净，41882实际0。history/source-updates-d5a19b0.bundle为1317119字节、SHA a3ae22b73e77e06243de0ecd99530200a2412521aae62b8922126ad3d0fd7f3e、blob26a7d8283e0d21ca297f95ecbbc48f11c2a151a6，仅需原d40完整包；两latest在实际恢复后轮换，原索引字节/旧包/失败/保存/发行均保持。

本包包含自有常规分块阅读工具/24检查、两个旧启动16KiB及9主体独立比较、12统计主体REA/12220字节，以及保护链59860真实关闭确认失败和首准备RVA错误的记录。0新游戏成功接口/DB/Android/UI/EXE，完整游戏与模组任务结算仍未完成；官方库/代码页/派生视图/表/第三方工具不进Git。Node首次空闲重置明确没有执行代码，一次纯文件重试成功后才上传；正常分支推送本次未尝试，使用已授权连接器，无重复ref更新。证据.cache/crisis-20261203/public-checkpoint-d5a19b0-20261203-v1/{prepared,expected-tree,upload-progress,published,remote-readback,readback-verification,verifier-exec-result,latest-rotation-verification,preparation-events}.json及anonymous-public-clone/、restored-development/。本最新回执晚于源码包，下一实质源码检查点收录，不重复纯回执包。
