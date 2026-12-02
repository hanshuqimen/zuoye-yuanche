# Windows资源命令候选包（2026-12-02）

新候选来自`bc2167fd915bd9994c3a3a74234d76db7cc3321d`干净源码，构建前后Git一致；旧发行目录保留。只验证本轮命令和打包边界，原版窗口、文本显示、自然战斗、全部模式、离线Golden、两小时及性能等完整交付尚未完成。

| 项目 | 实际结果 |
| --- | --- |
| 候选 | `dist/releases/20261202T110805.430392Z-c9ef655b/TerraLocal/TerraLocal.exe` |
| 源码提交 | `bc2167fd915bd9994c3a3a74234d76db7cc3321d` |
| EXE SHA-256 | `485ba1792177afc892f3997a8203146a641754e5eb5156ee665e86bb3b741784` |
| 版本与清单 | 0.1.0 / schema2 / 1083文件，全部SHA核对 |
| 构建 | 61365实际退出0；所有新工作/发行/缓存限项目内 |
| EXE验证 | v2实际退出0，7条命令，未启动窗口或Android |

需要保留同目录`_internal`及运行文件。该包不含客户端、官方资源/GameData、个人存档、私钥或绑定文件；普通证书库为依赖的certifi数据。候选不同于已完整验收的成熟成品，旧721系列发行保持。

## 实际命令与隔离条件

在项目内新的中文目录，从其他工作目录调用实际候选EXE。子进程移除VIRTUAL_ENV/PYTHONHOME/PYTHONPATH，PATH只保留Windows系统目录；不调用Python解释器或游戏窗口。验证帮助、缺配置只读检查、有效配置缺文本检查、准备预演、一次公开HTTPS下载、完成后检查和再次准备复用，共7条命令。中文JSON为UTF-8，缺失目录未创建，0SQLite初始化。

明确下载1747字节官方公开纯文本，SHA-256 `860465582e825f2feead1a87a01e2c7f4956e33075d88ca255adb3167a2a01f3`；保留原sources文件备份，六个原配置记录保持。第二次准备status为retained-frozen且无网络；来源/大小/SHA/UTF-8策略和命令[见此](client-text-resources-2026-12-02.md)。这些结果只表示提示文本类别，不证明关卡/图集等全部资源已齐备。

下载与写入仅新的QA目录，46源文件SHA均保持；EXE操作后1083发行文件重新全部验证、清单原字节相同。没有访问被阻止管理页面、启动模拟器、修改系统安全/网络设置或读取官方账号凭据。

## 失败与证据

初次工具调用的补丁字符串转义错误使函数未执行，0文件写入。之后v1验证脚本将Windows环境复制到普通字典后误用SystemRoot大小写，在0条EXE命令前KeyError；候选及源文件未改，原目录/脚本保留。v2从os.environ读取规范键、核系统目录后，在全新目录完成7条命令。两次均未当成产品缺陷或通过证据。

`.cache/crisis-20261202/resource-cli-release-v1/{prebuild,build-result}.json`和build.log保留完整构建。`.cache/crisis-20261202/resource-cli-frozen-check-v1/verification-failure.json`保留首错误，v2/verification.json与progress.json为实际命令/清单/源一致性；子进程PATH不含Python是可携带运行证明，不表示卸载过系统Python。37不同自动检查与4HTTPS/两冷进程范围沿用未受影响结果，没有为了记录重跑。公开源码检查点应另行回读恢复，当前此报告晚于构建源码提交。

## 公开源码与完整恢复

2026-12-02 资源命令与Windows候选记录source7ba6b4e43a57317eff2c9b0ab2b7fd32cc710ffe已完整公开main ea99d44105f5a0423a12aef5ff77fe360bf949d8/tree0cd4a0026037cebe2272b06f5ad751a880cbd02e，父89085f8。29Blob与独立tree一致、37新增Blob格式扫描、Public/MIT/ref/commit/非强推CAS通过。908公开文件匿名下载、819源码415完整开发历史在项目新目录恢复，全SHA/Git/双fsck/干净通过，21275实际退出0。增量1,354,259字节，SHA-256 ab8151e9782ca8a87be73bab7edd2e5a12b5a245be6ef7c0a9ad497e94ebde8c，只需原d40完整包；恢复后才轮换两latest、旧索引原字节和旧包保持。候选源码bc2167f与所发源码terralocal/tools/tests无差异，7真实EXE命令/1083发行文件校验在记录中；二进制及官方数据仅本地。37当前检查/4HTTPS及历史通过结果未重跑，原版展示/战斗和完整交付仍未验。本回执晚于源码包，下次实质检查点纳入，不发布纯回执递归包。
