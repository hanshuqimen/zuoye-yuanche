# 资源检查“客户端已过时”排查

## 用户现象与当前结论

用户报告提示“客户端已过时”，明确出现在检查/下载资源时；尚未取得完整错误码或本次提示画面。当前未完成旧/新环境原版A/B，不能归因为新功能或客户端坏包，也不能认定重装/强制改版本能够修复。

前一回合只核对了新QA环境，没有先确认上次能跑通的环境当前仍可用。助手此前关于连接未恢复的说明是已知环境缺口，不是这条提示的已证根因。当前优先固定同一APK/资源，比较旧与新环境的配置、版本响应与请求证据；原存档/发行物保持，使用独立副本。

## 已发生的实际准备与失败

冻结Cash/f441的18表V077数据已经通过新完整Runtime准入；act2autochess使用mode_training_1及同表定义的共享stage act1autochess_m01，不能按赛季名称改写。创建了一个独立Sandbox QA存档，未复制旧账号，固定时钟1773478800明确为QA活动窗口，未自动开放原保存活动。CA公开字节与设备现有同一，使用既有本地CA副本，无官方认证复制。

native-v1真实HTTPS监听及严格CA/主机名验证的health200通过。随后新私有ADB发现设备前，观察脚本将EMULATOR_NOT_READY误当终态，主动退出并关闭自有服务；属于观察脚本的就绪处理错误，保留failure.json，游戏未被该脚本启动。

native-v2沿用同一QA保存，不重建账号，先等待同一私有ADB发现硬件及boot，再开始ClientConnection。真实HTTPS health200再次通过；控制器完成至少40/57 APK块时，Computer Use报告用户物理Escape停止。随即仅向自有观察器投递stop命令，自动连接/自有监听和私有ADB正常清理；会话10115实际exit0，connected_once=false，无launched.json。不恢复自动游戏输入。另一次会话41289已因v1错误实际exit1；无仍活跃句柄。

本次请求日志仅两个health200，没有游戏版本/SDK/登录请求。它只证明新测试服务当时未观察到这些请求，不证明客户端具体错误来源、旧环境当前可用或已发生认证失败。新的真实Android TLS路由、完整离线、训练消费、完整资源完整性和新EXE均未验收。

## 公开检查点

已接受APK准入源码f41421c已由PR40合入公开main3f8e6ed，30项上传/30成功响应、1树、提交/分支/PR合并和双父Git元数据已核；2039自有文件/615源码提交，110632字节历史增量只追加本轮1源码提交，依赖保留1161fc7及前置历史。此前3次连接器传输失败已恢复，失败回执保持；upload-latest已按实际回执更新。无文件SHA、下载校验/下载恢复或强推，不能把Git元数据核对称下载恢复验收。

实际回执.cache/apk-admission-20261231/public-checkpoint-apk-v1/publication-result.json及.cache/github-checkpoints/upload-latest.json。上传范围是f41421c提交，后续原版准备、用户错误报告和本文件晚于该提交，不冒称已在PR40内。

## 下一步

先定位上次真实可用的启动配置/日志/发行物，核对新旧资源版本端点、API版本与回调合同；只读既有REA明文索引/普通版本业务，不运行保护读取器或变换异常偏移。后台合同对照不能替代旧环境当前原版可用性；缺少原版证据继续保留待验。保留所有失败、原账号、发行和Git历史，不重复旧关卡，完整游戏目标仍ACTIVE。


## 旧新对照与手动接线实际结果

用户补充：只点击模型已启动、署名TerraLocal的模拟器内明日方舟，没有先启动另一个服务启动器；错误在检查/下载资源阶段出现。

手动连接源码已接auto_launch=False，完整设备/版本/路由/有限期回调仍准备，游戏的stop/launch由用户决定；默认自动行为保持。13不同定向检查/13执行（10新/3受影响旧）及2Python静态通过。旧/新两路由搭配旧/新两配置的8次版本HTTP均200且相同，旧08d34bb版本函数AST体与当前相同；这不是完整旧代码或旧EXE原版复验。旧CrisisSnapshotNative1存档独立副本由当前完整Runtime真实TLS完成7个200（health、版本、SDK、grant、U8、登录、sync），原源82表列/行保持。先前U8响应error字符串被观察脚本误当字典的失败保留，v2沿同一副本继续；不是U8接口500。

旧QA独立副本的手动连接已实际准备好：S4/614、原服务端口55426，57/57 APK块/1882326158字节、TLS/hosts/reverse/NAT/双栈UID规则和有限期回调全过，原index0行保持；会话78488最近实际poll仍活跃。GuardedManualTransport禁止game stop/launch及模拟器launch/quit/reboot，0原版UI输入，不绕过用户Escape。当前等待用户手动重开后的现象和新的客户端请求，尚未证明过时提示消失或旧环境当前原版可用；不凭准备好标记完成。

根目录默认cn-android-2.7.71-display仍预期SDKv2，而既有完整安装字节证据是SDKv3；上次有原版成功记录的cn-android-2.7.71-crisis-s4-qa与新Cash均预期SDKv3。这是配置区别，不能自动归因为用户本次提示。未改根目录设置、原账号、APK或资源，也未升级旧发行物。

版本矩阵中，旧08d34bb只是可查旧路由源码，不冒称已确定最后原版进程使用的精确源码提交；完整旧EXE未执行。8次ASGI及7次TLS都是后台合同，不等于原版当前资源检查/登录已经成功。

connection-only-v1的首轮日志读取从0开始，曾输出同一QA副本在前一后台检查阶段的4条历史版本/登录/同步记录。这些不是刚发生的原版请求，不作为原版成功证据；后续观察按本次connection-ready时刻及原始请求timestamp划分，保留原events.jsonl不删改。服务和设备控制只使用项目子目录内的新副本/暂存，不读取官方认证或浏览器凭据。没有计算文件SHA、下载校验、保护读取或新EXE。

检查命令只运行新manual测试文件，三条旧自动/凭据合同用显式合成已接受数据fixture承载，没有执行默认文件校验导入；没有重跑无关旧关卡。首次13通过后仅去除一个不参与断言的多余mock/import，静态复核通过，无行为改动。标准游戏认证哈希处理的是有限本地凭据字符串，并非文件SHA。

证据.cache/client-version-20261231/{manual-v1.xml,manual-v1.log,ruff-manual-v1.json,validation-summary-v1.json,matrix-v1/verification.json,previous-runtime-v1/failure.json,previous-runtime-v2/verification.json,connection-only-v1/connection-ready.json}。既有REA明文索引已读取207类型/989声明及59字段定位热更新VersionInfo等，声明只证明字段名，不证明具体错误分支；未执行保护变换或第三方代码。所有完整模式、原版自然训练与最终交付仍ACTIVE。


## 用户确认主页及新QA后台复查

用户已手动重开并确认进入主页；ready之后的新请求确有网络配置、资源版本、游戏登录、syncData200，与早先打印的合成历史请求分开。运行仍为当前最新服务端源码，并未回滚旧代码；旧QA S4/614副本、完整接线/回调和手动重开一同变化，不能据此单独认定新功能或客户端版本为根因。客户端固定2.7.71/190、API V070、资源V077/26-09-22-07-47-20_6c71fa。

另外对新Cash/f441 QA存档只做独立后台复查：真实TLS的health/版本/SDK/grant/U8/游戏登录/sync共7次200，新QA源保存155表列/行保持；与旧QA完整后台链合计14次200。两QA版本响应一致、当前代码均能走完后台登录同步，但新QA原版完整接线后的资源检查仍未做，不把后台结果扩写为新QA原版通过。当前模型0Computer Use/游戏stop/launch输入，旧QA已接线服务继续保持，未打断用户主页。

按ready时刻与原请求timestamp过滤的新范围共有52条请求，非200数量0；只记录该范围，不从HTTP200证明其他系统无bug。证据native-home-confirmed-v1.json、new-QA-runtime-v1/verification.json及validation-summary-v2.json。原来validation-summary-v1的未确认状态保留为历史。

当前总结：已恢复当前代码下的旧QA原版主页；未发现版本端点被新代码升级的证据，也未证明所有新增业务正确。首轮新QA尚无完整接线即被手动打开，且没有版本/登录请求到达该QA服务，这构成明确的启动前置证据缺口。原提示的精确分支、新QA原版同条件复查及完整资源变化仍保留未完成。


手动连接及固定版本复查源码4e21ea9已由[PR41](https://github.com/hanshuqimen/zuoye-yuanche/pull/41)合入公开mainf11834a/treeea284ba，29项上传/29成功响应、1树及双父合并Git元数据已核；2047自有文件/616源码提交，38159字节历史增量只追加本轮1提交，依赖f41421c及前置历史。13不同检查/13执行（10新/3受影响旧）、2Python静态、8版本对照与两QA各7真实TLS请求有据；旧QA用户手动确认主页和ready后新版本/登录/sync200有据。精确过时分支与新QA同条件原版仍未验，不因恢复旧QA缩减全部模式/最终交付目标。无文件SHA、下载校验/下载恢复、保护读取、强推或新EXE。

本轮已对既有会话78488实际poll，随后新投递0001-status并取得connected/null错误/57块/listener_alive=true/game_app_actions=0的新响应；服务继续保持，不凭旧标记启动或停止。Computer Use及模型游戏输入保持0，用户自己控制当前主页。新源码/回执已保存，晚到本段随下一实质检查点收录，不递归制造纯回执提交。
