# 卫戍正常结果研究与回调字节核对

完整后台目标仍ACTIVE，上一阶段45d2b38/PR36初始玩家同步已公开。本阶段继续正常训练结果的证据调查，并修正实际客户端观察所需的一个前置问题。**正常训练胜负仍501，未实现通关记录、解锁或完整卫戍玩法。**

## 同版声明与参考项目

只读既有REA明文声明索引，选择7个类型、40个字段、114个方法签名。TrainingModeSettleData明确有gameWin:bool和finishRound:int，训练完成请求继承CommonFinishBattleRequest的数据与battleData，新增activityId；这些声明没有证明训练结果怎样进入序列化后的原族报文，也没有证明completeState可当作普通关卡星级。未恢复受保护方法体、执行保护层工具或修改既有报文解码器。

公开精确词搜索没有找到可用封包，泛词结果有无关内容；搜索阴性不证明接口不存在。GitHub新找到的[Stronghold-Protocol说明](https://github.com/2845086683/Stronghold-Protocol/blob/3a0907a6a77be06d3c2edc29ac7f50b436b7881c/README.md)面向Windows客户端并使用独立桥接，不承诺官方封包兼容；其[HTTP处理](https://github.com/2845086683/Stronghold-Protocol/blob/3a0907a6a77be06d3c2edc29ac7f50b436b7881c/src/server/http_service.py)包含专用退出确认路径。该项目为GPL-3.0，未把它的代码纳入本项目MIT源码，也未据其桥接规则实现当前Android原族胜负映射。

## 发现的实际观察前置

当前AndroidTransport.identify仍会调用安装APK的sha256sum，file_matches原来同时计算Android与宿主回调文件SHA；Bootstrap.document/text_document也有冻结文件SHA检查。用户已禁止计算文件SHA，因此没有执行这条启动链，不能宣称本轮取得原版请求或游戏画面。

本阶段先移除本地回调核对中的文件散列。安装APK及冻结启动文件的无散列准入仍待完成；不能为了启动而跳过既有版本、APK、资源、GameData、硬件、TLS、双栈离线或8秒命令边界。该发现不等同整个项目无路可做，其他未完成功能与完整交付范围保持。

## 修复范围

AndroidTransport.file_matches只允许既有terralocal-login.json及terralocal-update.json。宿主按64KiB上限读取，Android命令先核可读与字节数，再返回Base64；控制器在内部严格解码、检查规范编码并比较原始字节，不修剪JSON正文的换行或空白，不读取官方认证数据，不打印本地回调内容。64KiB是明确的本地回调策略，不称官方游戏封包上限。

投递仍先写原有临时文件、重命名后复核；不一致继续返回CLIENT_FILE_DELIVERY_FAILED。Android命令继续走已有私有ADB、固定测试实例和8秒超时，不修改TLS、网络规则、安装APK或既有游戏存档。安装APK及其他模块的既有SHA功能未被静默移除，本轮未执行它们。

## 检查与失败

19项不同合成检查最终通过，两文件静态检查通过。覆盖两种回调、UTF-8与Base64折行、正文首尾空白、截断/不同/缺失内容、无效及非规范编码、宿主与设备结果大小、固定文件名和投递失败；检查中把SHA入口替换为会立即失败的钩子，确保回调核对不调用该入口。

第一轮19项中18项通过；一个65KiB参数的自动用例名过长，导致Windows PYTEST_CURRENT_TEST环境变量超过32767字符，留下同一用例setup/teardown两条错误。产品断言没有失败。改用短显式用例名，只补跑该失败项并通过；合计20次用例尝试，没有重跑已通过的18项。初次错误XML/日志保持。

这是合成传输检查，0真实ADB命令、0模拟器启动、0原版输入、0新战斗/结算/EXE，没有本轮实际GameData或游戏SQL验收；上一阶段服务端证据不计作本轮新增结果。Android实际Base64命令与完整启动链仍需有界验收。

本地证据在.cache/sentry-result-20261230：clear-result-signatures-v1.json、callback-v1.xml/callback-v2.xml、ruff-v1.json/ruff-v2.json及相应日志。只公开自有代码、合成检查和记录，实际客户端、资源、索引、凭据和缓存不发布。

## 下一步

保存本阶段源码检查点，再继续建立保留既有身份边界的无文件SHA客户端观察入口，取得同版正常训练结果证据后接通胜负与完成记录。训练余11、其他完整模式、新EXE、Golden、断网、真实两小时、性能/内存与HarmonyOS仍未完成；不下载校验、不计算文件SHA，不将有限检查称为全游戏零bug。


## 实际公开回执

本地回调字节核对源码32b02b3已由[PR #37](https://github.com/hanshuqimen/zuoye-yuanche/pull/37)合入公开main93b441c。19不同合成检查最终通过/20用例尝试，1超长参数名导致同例setup/teardown两错误，短显式名后只补失败项；2Python静态通过。REA明文7类型/40字段/114签名及Windows桥接候选边界有据，未导入第三方代码或推断原族正常胜负。25项上传/25成功响应、1树及双父Git合并元数据已核；2010自有文件/612源码提交，21299字节增量仅追加本轮1源码提交，依赖保留45d2b38及前置历史。0真实ADB/原版输入/游戏ASGI/本轮实际GameData或SQL检查/新EXE；正常训练仍501，APK及Bootstrap无散列准入未完成。无文件SHA/下载校验/下载恢复、保护层读取或强推，完整目标仍ACTIVE。

回执目录为.cache/sentry-result-20261230/public-checkpoint-result-v1；本段在合并后登记，随下一实质源码点收录，不冒称已存在于本次提交。
