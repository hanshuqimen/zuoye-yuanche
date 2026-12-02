# 客户端提示资源命令（2026-12-02）

资源准备已从开发脚本移入`terralocal.server.services.bootstrap_texts`，可由现有程序入口打包；开发脚本的原导入继续兼容。GET文本接口仍只读本地冻结资源，不在请求中下载。当前类别只覆盖12+提示纯文本，不表示全部图片、关卡或客户端资源已准备。

## 使用与输出

```powershell
TerraLocal.exe --data-dir D:\CODE\VibeCoding\test\TerraLocal\已准备的数据目录 resources check-texts
TerraLocal.exe --data-dir D:\CODE\VibeCoding\test\TerraLocal\已准备的数据目录 resources prepare-texts --dry-run
TerraLocal.exe --data-dir D:\CODE\VibeCoding\test\TerraLocal\已准备的数据目录 resources prepare-texts
```

源码入口把`TerraLocal.exe`替换为`.venv\Scripts\terralocal.exe`。当前新Windows候选的7条真实EXE命令已通过，[构建及范围](windows-resource-cli-candidate-2026-12-02.md)；旧发行未自动更新。命令保留已有全局参数顺序，使用指定目录的客户端配置和冻结manifest，不打开游戏、管理页面或迁移数据库。

成功输出JSON到stdout，含client_profile、scope=bootstrap_texts、texts、ready、network_used；准备额外含dry_run。check返回0表示本类别齐备，1表示缺失/无效；合法预演返回0并逐项would-download/would-restore-frozen或retained-frozen，写入、网络或配置错误返回2且只在stderr输出error.code/message，不泄露传输错误、响应原文或凭据。未知参数由现有argparse返回2。

已有有效文件直接复用，不下载；损坏文件保留并报错。新下载仅唯一公开HTTPS源，TLS校验开启、无环境认证/代理或重定向，64KiB/UTF-8边界。若冻结文件丢失但收据尚在，先验证收据，再下载并按原大小/SHA核对；不重写原manifest，若CDN内容已变化则拒绝。预演和检查不访问网络、不创建缺失数据目录或初始化存档。

## 验证与范围

18受影响检查实际通过，19未影响的先前文本/SDK检查沿用，合并37不同当前用例（9新）；Ruff过。新增只读缺失目录、预演、重复准备无下载、保留坏文件、脱敏JSON错误、帮助、按旧摘要恢复和CDN变化拒绝。Python console入口在项目内新子目录执行help/check/dry-run/有效文件prepare四命令全部0，46源文件SHA相同。

证据`.cache/crisis-20261202/resource-text-cli-tests-v1/junit.xml`、resource-text-cli-smoke-v1/verification.json、resource-text-cli-summary-v1.json。4真实HTTPS/两冷进程的先前通过范围不受此次CLI接线影响，没有重跑无关检查。[实际文本接口](crisis-native-battle-2026-12-02.md)。原版文本展示和自然战斗尚未验；新EXE仅命令已过，用户Esc后未再启动Computer Use；完整后台和全部模式目标保持。

## Windows候选补验

2026-12-02 新Windows候选已构建并验证资源命令：sourcebc2167f、build20261202T110805.430392Z-c9ef655b，构建61365实际0。1083发行文件/全部SHA及边界校验过，旧包保持；去Python PATH/环境后7次真实EXE命令过，中文/缺目录只读/预演/公开HTTPS下载/指纹/复用均过，46源SHA保持、0DB初始化且发行物不变。候选EXE SHA485ba1792177afc892f3997a8203146a641754e5eb5156ee665e86bb3b741784；窗口/游戏未启动，原版展示和自然战斗仍未验，非全游戏成品。v1检查环境键大小写错误在0EXE命令前失败、此前工具字符串转义失败0写入均保留，v2实际0。下一公开当前源码/发行证据并新恢复，不重复37检查或旧关。

## 本次公开回滚点

2026-12-02 资源命令与Windows候选记录source7ba6b4e43a57317eff2c9b0ab2b7fd32cc710ffe已完整公开main ea99d44105f5a0423a12aef5ff77fe360bf949d8/tree0cd4a0026037cebe2272b06f5ad751a880cbd02e，父89085f8。29Blob与独立tree一致、37新增Blob格式扫描、Public/MIT/ref/commit/非强推CAS通过。908公开文件匿名下载、819源码415完整开发历史在项目新目录恢复，全SHA/Git/双fsck/干净通过，21275实际退出0。增量1,354,259字节，SHA-256 ab8151e9782ca8a87be73bab7edd2e5a12b5a245be6ef7c0a9ad497e94ebde8c，只需原d40完整包；恢复后才轮换两latest、旧索引原字节和旧包保持。候选源码bc2167f与所发源码terralocal/tools/tests无差异，7真实EXE命令/1083发行文件校验在记录中；二进制及官方数据仅本地。37当前检查/4HTTPS及历史通过结果未重跑，原版展示/战斗和完整交付仍未验。本回执晚于源码包，下次实质检查点纳入，不发布纯回执递归包。
