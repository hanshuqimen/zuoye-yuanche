# Windows模组候选（2026-12-04）

## 初始准备记录（当时尚未构建）

在已公开并完整恢复0151e6e的业务源码上准备新Windows候选，带信赖、任务计数/来源、材料解锁、选择/编队/历史及升级。先保存本次回执/准备记录为干净构建源，检查与0151e6e的terralocal/tools/tests实现无差异。tools/build.ps1→tools/build_release.py按唯一build_id新建build/releases和dist/releases，不覆盖旧发行物，不使用Clean。

当前尚无本阶段新EXE或实际启动验证。沿用旧bc2167f候选的已记录33次自有HTTPS/cold范围，只补新变更和打包证据缺口，不重复旧原版关卡。准备隔离数据副本、Python路径隔离、game loopback HTTPS及冷进程检查，原生/Android仍按此前Esc停止保持，不访问被阻止管理页面、不改系统防火墙/安全/网络、不读官方认证。

仍区分候选、后台夹具与成熟交付；新候选不能代替完整模式、离线Golden、两小时、性能/HarmonyOS及原生验收。所有新增数据/日志/构建/缓存/临时文件仅项目子目录，官方客户端/资源/GameData/保存/私钥不进入发行物或Git，旧Windows候选保持。

## 实际构建与隔离后台验收

干净源码b8364545dae8f4b5b165e6bcd8bbe5ce3eb1e721构建成功；terralocal/tools/tests/依赖与已公开0151e6e完全一致，新增仅先前回执和准备文档。实际构建会话13620终态0；唯一新目录dist/releases/20261204T075920.787318Z-556fc1a0/TerraLocal，EXE 14262745字节，SHA-256 `4e6533943927217c8fd46132e24c398e040828ab60cd02d42741971548c65bfb`。schema2清单1083项成员/SHA通过，旧bc2167f发行目录及其EXE/manifest构建前后和验收后保持。缺少可选pysqlite2/MySQLdb的构建警告保留；实际SQLite后台已通过下述检查，未修改依赖或重建。

在新windows-module-service-v2中仅复制冻结f44199/18表的19个输入文件，新建自有账号，明确放置char_128_plosis/uniequip_002_plosis已拥有一级、目标信赖及精确二/三级费用；固定QA时间。此为人工前提，不证明自然解锁/账号开放。新数据目录无launcher-client绑定，emulator_dir指向项目内不存在的路径；核对ClientConnection.tick缺binding立即返回、AndroidTransport/OwnedAdbServer构造和无进程close不执行Android调用。无bind请求、无ADB/UI/管理页面访问，没有使用现用保存或官方认证。

实际EXE从新的空Unicode工作目录运行，去除VIRTUAL_ENV/PYTHONHOME/PYTHONPATH，PATH仅Windows/System32，TMP/TEMP/构建/字节码目录保持项目内。两个CLI探针--version/--help实际0且空目录无新增。由EXE在新QA目录生成CA，HTTPS客户端严格验证CA、hostname和官方canonical SNI/Host，但连接地址仅127.0.0.1高端口，trust_env=False。首进程11个请求、cold新进程5个请求：一级→二级→三级、同seq原响应、目标bool422、无效本地session401、旧目标新seq单调不降级/不重复扣费；完整delta与sync一致。cold维持全部sync、同seq旧响应及已达三级新seq幂等。不存在原版客户端输入或新游戏战斗。

两个子EXE均通过持有Popen句柄的私有PTY包装器退出，实际child_exit均0；各自外层PowerShell会话因Ctrl+C终态1，这是控制台状态，未写成EXE失败或隐藏。只向自有会话发送Ctrl+C，无通用PID终止。之后game/admin两端口关闭，日志含正常ASGI shutdown且无Traceback/500；数据库integrity/fkey通过，恰好两次升级事件及原版本绑定，逐物料恰好支付二/三级费用；全部19源文件SHA、1083发行成员/SHA、EXE、空Unicode目录及未绑定状态保持。实际核验5b526c终态0；未为文档重跑未受影响的122例或旧SDK/资源/原版关卡。

第一准备v1于f75860实际1：验收断言错误要求--version包含TerraLocal，实际stdout为0.1.0、stderr空；尚未启动serve。原脚本、数据及failure.json保留；v2只按参数区分版本和help断言并记录真实进程码，在新目录完成2探针。没有把夹具错误计为产品修复或重建理由。

证据仅本地.cache/crisis-20261204/{windows-module-candidate-v1,windows-module-service-v1,windows-module-service-v2}/、windows-module-build-v1.log及v1/v2私有验证脚本。build-result、prebuild、CLI/请求/child-completion、verification-with-preservation给出可重复依据；本地测试session/CA私钥/原表/保存不进Git。权威latest的Windows候选字段仅在上述实际验证完成后从旧bc2167f轮换，raw旧指针另存；这不改变已完成源码公开0151e6e的SHA，也不声称b836文档已进入该旧包。

这是后台候选：未新验双击GUI、原版消费/初始/模板/特殊/助战、全部模式、物理断外网Golden、连续两小时、性能或HarmonyOS，不称成熟发行或完整目标完成。用户Esc停止Computer Use后仍未恢复。下一保存本阶段证据公开检查点，然后从冻结REA继续研究尚缺的初始/模板分支，不从缺失同步字段推断免费所有权。

## 源码与实证已公开恢复

sourcebb439f175cd68546b816aec9833a0fc5fc5b9e8e→MIT mainc6bdab619b422e75e1f13751d6032acaad5d58e1/treede450d1d6bd8ceee6c86b7f33a149e303b7eb1d8（parenta6086ba）。19对象/18新Blob/28新Git对象扫描、独立tree及非强推expected-SHA更新、Public/MIT/ref/commit实读通过；1026公开/898源码/442历史匿名新目录全SHA/Git/双strict fsck/干净完整恢复，56252实际0/终态5fc6d3。增量1796756字节/SHA199c81881f9be5976f3b16b8a1ac44528939de566ec9630c069f8dc074314cbc，blob54d333812dcba5217911a0dc081cde44e3c391f1，仅需原d40完整包。两latest在实际恢复后轮换并保留raw旧指针；旧包/保存/发行保持，Windows候选b836454和16HTTPS/2CLI证明保持。正常分支push本轮未尝试，授权连接器发布；Node首次空闲重置明确未执行，只一次纯文件重读，无Git变更重试。回执晚于源码包，下一实质检查点收录，不递归纯回执发布。
