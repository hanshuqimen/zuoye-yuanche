# 昨夜圆车

本地服务源码、存档工具与开发进度。当前源码检查点为 `ce9a4ec`（原始历史基线 `d40aee9`），项目的入口命令保留为 `terralocal`。

## 运行

使用 Python 3.12 和项目的 `uv.lock`。在仓库目录运行以下命令。

```powershell
uv sync --locked
uv run terralocal --data-dir .\data serve
```

服务和管理接口默认在本机监听，端口分别为 8443 和 8080。首次运行后可用 `uv run terralocal --data-dir .\data doctor` 查看配置、存档、证书和静态数据。需要数据的接口使用自行准备的匹配表。自动检查使用项目自有的合成数据。使用 `uv run pytest -q` 运行仓库中的检查。首次完整检查为 3,187 项通过、15 项失败、1 项跳过。随后原 15 个失败已定向复验通过，211 项相关检查通过，详见[发布验证](VALIDATION.md)。

代码支持事务写入、增量同步、请求重试、备份、独立恢复和启动诊断。此公开版本按独立后端运行。原版客户端接入、各玩法完成度和发行物的实际边界见[开发进度](PROGRESS.md)。

历次阶段报告与项目账本收录于[开发记录](history/README.md)。完整源目录的公开路径、哈希和本次发布调整见 [SOURCE-MANIFEST.json](SOURCE-MANIFEST.json)。

全部 665 个原始跟踪文件均有公开路径，历史辅助源码见[历史源码参考](history/source-reference/README.md)。

自有源码采用 [MIT 许可证](LICENSE)，带有第三方声明的历史文件沿用对应声明。

## 完整开发历史

[Git 历史包](history/source-history-d40aee9.bundle)包含 353 个原始开发提交和当时的全部 665 个跟踪文件。校验摘要见[历史包清单](history/source-history-d40aee9.json)。可在新目录恢复原始开发分支。

```powershell
git clone --branch codex/development history/source-history-d40aee9.bundle restored-history
```

历史包保留原始开发目录和当时配置。当前可运行入口以此仓库 main 分支说明为准。

公开访问、匿名下载、历史恢复及旧仓库迁移的实际结果见[发布核对](docs/publication-2026-11-19.md)。

后续备份与旧迁移修复见[修复记录](docs/backup-domain-validation-2026-11-19.md)。[历史增量包](history/source-updates-9ea5f81.bundle)在上述完整包基础上恢复至 9ea5f815abd2e6ef3b43e7a3476013914000ba7f，共 356 个提交、668 个跟踪文件。先按上文恢复，再执行：

```powershell
git -C restored-history fetch ../history/source-updates-9ea5f81.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## Windows 修复和工作区迁移检查点

2026-11-19 Windows 包的备份恢复、UTF-8 管道、冷启重试及启动窗口备份已在合成存档实际验证，并进入本机新的独立发行目录。1,080 文件和 MIT 清单匹配，27 份旧 EXE 保留。用户指定的22个目录已完整迁入项目，所有新增开发及恢复文件限于工作区；旧私有仓库已按当次确认删除。完整玩法、原生客户端、断网和 HarmonyOS 验收仍未完成。

[Windows 验证范围](docs/windows-backup-release-2026-11-19.md) · [22目录迁移](docs/workspace-directory-move-2026-11-19.md)。发行物和本地数据不随源码仓库上传。

[新增历史包](history/source-updates-f7b08f8.bundle)及[摘要](history/source-updates-f7b08f8.json)在原始完整包基础上恢复674个源码文件和361次开发提交；不需要先应用旧增量：

```powershell
git -C restored-history fetch ../history/source-updates-f7b08f8.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 危机合约V2地图规则检查点

2026-11-20 危机合约V2节点、连接/互斥接纳与六维计分组件已实现。38项定向合成检查及Ruff通过，五实际地图配置和六组合成投影通过；四临时图空默认节点的首次过严校验已撤回，失败保留。仅验证规则组件，尚无新模式路由、玩家授予、战斗结算或原生可玩结论；完整服务端仍未完成。

[依据和反例](docs/crisis-contract-2026-11-19.md) · [合成验证摘要](validation/crisis-v2-map-rules-20261120.json)。

[本次历史增量](history/source-updates-a264118.bundle)只需原始完整包，不需要先应用旧增量；保留全部旧包和历史：

```powershell
git -C restored-history fetch ../history/source-updates-a264118.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 危机合约V2信息与存档检查点

2026-11-20 危机合约V2已接版本绑定的信息源、getInfo事务、0038账号/赛季/地图及current/nst同步。210个不同定向检查最新通过，包含旧行/回滚、认证、损坏缺表写入前拒绝、并发及恢复；独立20表首季五图包9次真实HTTPS、两进程退出0、冷启重试及新目录恢复通过。原配置/旧历史保持；日历为明确本地政策，原生、开战/结算、解锁/商店、其他赛季及新EXE仍未完成。

[实现与实际范围](docs/crisis-information-2026-11-20.md) · [本次验证摘要](validation/crisis-v2-information-20261120.json)。

[本次历史增量](history/source-updates-48e71eb.bundle)只需原始完整包，不需要先应用旧增量；保留全部旧包和历史：

```powershell
git -C restored-history fetch ../history/source-updates-48e71eb.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 危机合约V2战斗合同与研究工具检查点

2026-11-20 继续危机合约V2战斗合同：开战8个方法范围与结算5个默认方法经REA查询，三辅助Hotfix分支保护仍保留；五实际地图的stageId不在普通stage_table。新增自有研究配置工具，选择REA已有认证本机TCP并要求项目内短运行路径；原件/失败保留。两次public close的清理竞态分别记录，实际进程/目录随后消失；不称全流程无错误。游戏服务仍为48e71eb信息阶段，未新增战斗路由、原生、产品测试或EXE。

[依据与未完成项](docs/crisis-battle-contract-2026-11-20.md) · [研究结果摘要](validation/crisis-v2-battle-research-20261120.json)。

[本次历史增量](history/source-updates-e54cee2.bundle)只需原始完整包，不需先应用其他增量：

```powershell
git -C restored-history fetch ../history/source-updates-e54cee2.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 危机合约V2主结算合同及挑战条件

2026-11-20 取得主结算/地图/编队/缓存五个默认消费者的加载依据（2,960字节），确认runeCount为旧/当前两个数量，新增九字段响应模型。按匹配数据实现首季五图15项挑战条件，保留二选一、通关和源指纹门槛。221个不同定向检查的最新结果通过；本批无全量重跑、新战斗会话/发奖路由、原生游玩或新EXE。独立冻结包未改动，首季观察时已按绑定本地日历关闭，不能把条件覆盖当成当期可领取或完整模式。

[依据和实际支持范围](docs/crisis-battle-contract-2026-11-20.md) · [本批验证摘要](validation/crisis-v2-challenges-20261120.json)。

[本次历史增量](history/source-updates-c06199f.bundle)只需原始完整包：

```powershell
git -C restored-history fetch ../history/source-updates-c06199f.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 危机合约V2持久化开战会话

2026-11-20 新增危机合约0039内部持久化开战/上下文，绑定地图、版本、选择、编队及本地登录；普通结算、恢复和代理增加模式保护，修复同步非法编队槽位越界。本批291个不同定向用例最新记录通过，原失败保留；冻结首季五图各独立QA账号的三进程/82表恢复通过。QA使用显式历史时钟，首季观察时已关闭，未开放原生战斗路由、发奖或重建EXE。

[保存与实际验证范围](docs/crisis-battle-sessions-2026-11-20.md) · [验证摘要](validation/crisis-v2-battle-sessions-20261120.json)。

[本次历史增量](history/source-updates-4228e95.bundle)只需原始完整包：

```powershell
git -C restored-history fetch ../history/source-updates-4228e95.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 危机合约结算日志与只读绑定

2026-11-20 危机合约结算准备新增15个REA默认方法/9,712字节，确认日志调用链、符文完成及任务状态消费者。新增专用解码和自有保存/关卡/编队只读绑定，74个不同定向检查通过；冻结五图自造请求核对，82表保持。原生APK校验首次8秒超时及后续三页成功捕获分别保留；两REA会话关闭/退出0，index1已停且index0/宿主保存保持。本批未分类通关、写入进度/奖励、开放原生路由或重建EXE。

[依据、失败和支持边界](docs/crisis-finish-logs-2026-11-20.md) · [验证摘要](validation/crisis-v2-finish-logs-20261120.json)。

[本次历史增量](history/source-updates-8dcbcd5.bundle)只需原始完整包：

```powershell
git -C restored-history fetch ../history/source-updates-8dcbcd5.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 危机合约任务事务组件

2026-11-21 危机合约新增绑定地图的任务进度事务组件：符文/挑战、指标集和同场宝藏，保留领取态、空0/0单列。89个不同当前定向检查通过；冻结首季五图人工给定clear，82表冷启/新目录恢复一致且现用/源数据保持。REA两个方法中一个588字节正常路径完成，另一个超时保留；公共关闭/退出0。本批不分类原生通关，不写分数/评论，不领奖或结束战斗，原生路由与完整成品仍未完成。

[规则、验证和失败](docs/crisis-objectives-2026-11-21.md) · [验证摘要](validation/crisis-v2-objectives-20261121.json)。

[本次历史增量](history/source-updates-af686f3.bundle)只需原始完整包：

```powershell
git -C restored-history fetch ../history/source-updates-af686f3.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 危机合约失败与退出回执

2026-11-21 危机合约新增失败/退出版本化回执、终态重试与只读保存预检，任务组件拒绝终态再写进度。102个不同当前定向检查最新通过；冻结五图人工加密请求、三实际进程和82表冷启/新恢复一致，现用/源数据保持。三个新REA方法3048字节补写入器/构造器及ListDict对象格式，先前超时保留，公共关闭/退出0。通关候选仍明确拒绝，分数/全部评论、领取、原生路由及成熟成品尚未完成，无新EXE。

[结果、依据和支持范围](docs/crisis-exits-2026-11-21.md) · [验证摘要](validation/crisis-v2-exits-20261121.json)。

[本次历史增量](history/source-updates-ab461ec.bundle)只需原始完整包：

```powershell
git -C restored-history fetch ../history/source-updates-ab461ec.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 危机合约快照计数与评语条件

2026-11-21 危机合约快照计数已核对应extraBattleInfo，新增选择性计数、首季22条/8种评语条件及只读通关准备。169个不同当前定向检查通过，冻结五图人工请求可计算资格，82表不变、现用和源数据保持。受控读取4代码页及1只读偏移页共20480字节；三个新REA方法2896字节，公共关闭/退出0。实际原生计数格式未观察；一条评语导入110与社区220差异保留。尚未接原子通关、分数/历史、领取或原生路由，未重建EXE，完整成品仍未完成。

[结果、依据和支持范围](docs/crisis-comment-counters-2026-11-21.md) · [验证摘要](validation/crisis-v2-comment-counters-20261121.json)。

[本次历史增量](history/source-updates-1e07741.bundle)只需原始完整包：

```powershell
git -C restored-history fetch ../history/source-updates-1e07741.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 危机合约原子本地通关

2026-11-21 危机合约已接原子本地通关纪录、共享任务投影、评语、终态回执和只读重放。197个不同当前定向检查最新通过；冻结五图三实际进程退出0，82表冷启/新恢复全行一致，源和现用保持。本批无新模拟器/REA读取。纪录合并为显式本地策略，不冒称恢复官方后端；原生路由/九字段映射、领取/解锁、原始回放、资料差异及成熟成品仍待完成，无新EXE。

[结果、依据及未完成范围](docs/crisis-atomic-clears-2026-11-21.md) · [验证摘要](validation/crisis-v2-atomic-clears-20261121.json)。

[本次历史增量](history/source-updates-adefbe5.bundle)只需原始完整包：

```powershell
git -C restored-history fetch ../history/source-updates-adefbe5.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 危机合约原生战斗路由

2026-11-21 危机合约原生开战/结算路由、九字段本地展示及持久首次响应已接。196当前定向检查通过（22新/174关联）；冻结五图40真实HTTPS、三服务退出0，82表冷启/新恢复一致。新增8KiB读取和9方法1980字节REA；真实数据否定packedRune.key，按原版id及147条证据纠正，失败副本保留。原版客户端画面、领取/解锁/商店/原始回放及成熟成品仍待验，无新EXE。

[结果、依据及纠正](docs/crisis-native-battles-2026-11-21.md) · [验证摘要](validation/crisis-v2-native-battles-20261121.json)。

[本次历史增量](history/source-updates-ec9f1a6.bundle)只需原始完整包：

```powershell
git -C restored-history fetch ../history/source-updates-ec9f1a6.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 危机合约本地功能与原版联调

2026-11-26 危机合约独立配置、本地领奖/符文/显式商店/战报及默认关闭日志归档已整理。原版已到信息/主地图导览，79请求全200但0新战斗；旧赛季entry/atlas在当前清单和APK缺失，未冒充补齐。按原版反例修复符文提前解锁，需关联图全部任务；61相关检查及首季六符文30次HTTPS/冷重试通过。REA1140字节确认confirmMissions，close身份检查失败但后续进程/目录实际已无；旧失败保持。官方领奖/商店、原版战斗与完整成品仍未完成，无新EXE。

[原版联调和修复](docs/crisis-native-client-2026-11-26.md) · [本地功能边界](docs/crisis-local-extras-2026-11-25.md) · [验证摘要](validation/crisis-v2-native-client-20261126.json)。

[本次完整历史增量](history/source-updates-8fe508c.bundle)只需原始d40完整包，旧包和精选回滚分支保留：

```powershell
git -C restored-history fetch ../history/source-updates-8fe508c.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 原版危机合约宝藏领取

2026-11-26 原版危机合约宝藏批量领取、账号/版本绑定业务回执及恢复准入已接。89相关检查和冻结首季三宝藏18HTTPS/冷启/新恢复通过，资格预置，不是自然通关。原版实际一次家具获得弹窗和任务1/14，库存1，冷会话30请求全200、0新战斗；正常收尾恢复两回调/index1关闭/源现用保持。REA默认任务类型0/1/2及rewards消费者已核，首timeout/误补查地址/包装器1保留，不伪称public close成功。符文组/挑战币、旧季图集、原版战斗/商店/回放和完整交付尚缺，无新EXE。

[本批实现和原版证据](docs/crisis-native-missions-2026-11-26.md) · [验证摘要](validation/crisis-v2-native-missions-20261126.json)。

[本次完整历史增量](history/source-updates-f3fc441.bundle)仅需原始d40完整包，保留所有旧包与分支：

```powershell
git -C restored-history fetch ../history/source-updates-f3fc441.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 原版危机合约符文组与挑战领奖

2026-11-26 原版危机合约符文组0/挑战1及混合宝藏2批次已接，密封回执核账，旧宝藏回执保持。18新增/107不同当前检查、冻结首季五图9预置QA方案162HTTPS、三次有序服务组/冷启/新目录恢复通过。18处12916字节REA消费者支持真实商店路由、限时物品显示和余额字段依据；到期发奖为已明确的本地策略。原版任务币弹窗、原生商店/购买、未知season.coin、其他赛季、旧季图集、新EXE与完整交付仍未完成。包含目录迁移当前回读及前批公开恢复/换行纠正记录，保留失败和全部旧历史。

[本批实现和依据](docs/crisis-native-coins-2026-11-26.md) · [验证摘要](validation/crisis-v2-coin-missions-20261126.json)。

[本次完整历史增量](history/source-updates-89e3dee.bundle)仅需原始d40完整包，保留所有旧包与分支：

```powershell
git -C restored-history fetch ../history/source-updates-89e3dee.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 原版危机合约商品交易

2026-11-27 原版危机合约getGoodList/buyGood、严格来源目录、剩余/唯一库存、正常/无限和显式有限分档、charGet及购买流水已接。余额在任务信用及本地/原版消费间共同核对，启动和在线/离线恢复拒绝目录或保存漂移。38新/162不同当前检查（160成组＋2准入补验），冻结14457902参考重建47QA/67永久兑换、742TLS含4预期拒绝、冷启和新目录恢复通过。15新REA方法4288字节及三页12KiB受控读取，失败和旧历史保留；原版UI、首季限时可靠目录、season.coin、新EXE及完整交付仍未完成。目录为本地参考重建，未证明官方新账号库存，未发布第三方或官方数据。

[本批实现和依据](docs/crisis-native-shop-2026-11-27.md) · [验证摘要](validation/crisis-v2-native-shop-20261127.json)。

[本次完整历史增量](history/source-updates-b638093.bundle)仅需原始d40完整包，保留所有旧包与分支：

```powershell
git -C restored-history fetch ../history/source-updates-b638093.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 第四季与原版实体事件计数

2026-11-27 第四季独立20表614abf4e与profile、按原版Entity.id的SIMPLE计数和三新事件评语已接；原有v1回执保留，新结算使用明确v2。203不同当前检查（33新事件），10图编译、第四季五图9任务窗口及22限时兑换共473次实际TLS（1次预期拒绝）、冷启和新目录恢复通过。REA4不同方法5340字节，20KiB限定代码/分支页；撤回空实体假设、保留缺分支表和QA失败。原版界面/战斗、entry/atlas、season.coin、官方初始库存、新EXE及完整交付仍未完成；参考目录和所有客户端数据只在本地。

[本批实现和依据](docs/crisis-season-four-2026-11-27.md) · [验证摘要](validation/crisis-v2-fourth-season-20261127.json)。

[本次完整历史增量](history/source-updates-5da18f5.bundle)仅需原始d40完整包，保留所有旧包与分支：

```powershell
git -C restored-history fetch ../history/source-updates-5da18f5.bundle codex/development
git -C restored-history merge --ff-only FETCH_HEAD
```

## 原版危机合约独立QA与启动配置

2026-11-27 新增独立原版危机合约QA准备工具，精确20表/profile、复用SDK3、六项无奖励指南和可领奖/首次指南冲突准入；遗漏SDK商品清单导致真实503，补六文档指纹/建库前验证后原版清单、登录与同步200。两项真实冻结输入故障注入拒绝无输出，Ruff通过。Coin1真实领取300但首次指南返回未过；S4主页/商店、season.coin、entry/atlas、完整模式及新EXE在本源码检查点仍未完成。6个不同指南方法6808字节REA，专门Tutorial间接分支缺表未冒称完整链；清理超时失败和冷恢复实证保留。

[本批实际范围和失败](docs/crisis-season-resources-2026-11-27.md) · [验证摘要](validation/crisis-native-qa-20261127.json)。

[本次完整历史增量](history/source-updates-216e8b4.bundle)仅需原始d40完整包，保留旧检查点及全部历史。

## 原版任务返回与商店静态核验

2026-11-27 新增锁原APK/资源/完整清单hash的原版商店预制体只读工具，真实冻结包与Ruff通过；主视图和常设列表引用同一启用的纵向滚动组件。11新函数2520字节REA/两页稳定捕获及正常关闭完成，标题缺失有空数据回退，未以推断改后台。新S4冷启动主页、300币发放/弹窗退出/任务1-14与商品列表/余额实际通过，91新HTTP200、0战斗。滚轮/两拖无可见滚动，buyGood请求0，运行时滚动/实际购买仍未过；旧Coin1失败、其他模式、季节素材、season.coin和成熟新EXE范围保持未完成。

[本批依据和保留失败](docs/crisis-season-resources-2026-11-27.md) · [验证摘要](validation/crisis-shop-inspector-20261127.json)。

[本次完整历史增量](history/source-updates-0750ac2.bundle)仅需原始d40完整包，全部旧包与回滚点保持。

## 类型检索修正与原版输入对照

2026-11-28 修正冻结元数据研究工具完整/嵌套名称静默空结果，新增明确未匹配列表和声明父链接守卫；13当前reader检查/Ruff、四个真正冻结类型对原生注册和两CLI实际0通过，旧字段及枚举负载未验证边界保持。新4基础滚动方法1212字节REA、主体/方法核验/公用关闭和实际0通过。无注入S4仍300币/0购买/0战斗，普通干员长列表拖动也无可见位移；手动对照未答，未认定输入或后台根因。调试失败/旧保存与资源缺口保留，完整模式、真实购买、新成熟EXE和全部交付继续未完成。

[本批依据和保留失败](docs/crisis-input-2026-11-28.md) · [验证摘要](validation/crisis-input-metadata-20261128.json)。

[本次完整历史增量](history/source-updates-2e71f59.bundle)仅需原始d40完整包，全部旧包与回滚点保持。

## 被动输入反例与赛季字段消费者

2026-11-28 新增复用已准入transport的被动触摸计数研究工具及22项解析检查；设备timeout实测142，显式校准并设5+1秒上限。原版成功点击打开干员列表，但同时间窗event2全零，故输入正对照失败，未据此判游戏或工具故障、未继续拖动或改变币和排序；过期拒绝、三次正常收停/回调与源保持均保留。新4赛季消费者2572字节REA/主体与入口、公用status/close和两个实际0通过；season.coin语义及总分委托仍未证。原版滚动/购买、新成熟EXE、全部模式和完整交付均未完成。

[被动计数及反例](docs/android-input-probe-2026-11-28.md) · [赛季消费者](docs/crisis-season-coin-2026-11-28.md) · [验证摘要](validation/passive-input-season-20261128.json)。

[本次完整历史增量](history/source-updates-072032b.bundle)仅需原始d40完整包；所有旧检查点保持。

## 零分纪录修复与原版快照合同

2026-11-28 修复危机合约首个零分未建立纪录及同秒/回拨时钟未使缓存失效：新通关回执v2单调更新标记，原v1投影/首次原版响应/日志保持，未知版本与溢出明确拒绝。190不同检查（11新）最新通过/Ruff；修改前两真实合成v1保存新目录冷启/重试200、原57文件保持，匹配614实际20表当前开放永久04-01及临时01-03_b均核无指标0分。8新方法4232字节REA及getSnapshot真实路由/泛型、七别名/两控制已核，原版快照路由仍未接通。所有失败、旧档和发行保持；原版滚动/购买/危机战斗、全部模式、新成熟EXE和完整交付仍未完成。

[零分纪录修复](docs/crisis-zero-records-2026-11-28.md) · [原版快照合同](docs/crisis-native-snapshots-2026-11-28.md) · [验证摘要](validation/crisis-zero-record-20261128.json)。

[本次完整历史增量](history/source-updates-428f991.bundle)仅需原始d40完整包；所有旧检查点保持。

## 原版成绩快照与历史队伍

原版危机合约成绩快照已接入：冻结消费者确认赛季ID/detail优先/Shared别名/leftHp来源，新开战捕获历史队伍，最小事实收据v2支持旧档简略回退和HP冲突重试拒绝。186当前相关检查（28新）/Ruff、真实旧v1两新副本57源文件保持、S4实际614/20表永久图10TLS/冷启/新恢复通过。初稿31回归已纠正，夹具及过期QA登录失败保留。原版历史页面/真实危机战斗/购买、season.coin、全部模式成熟Windows/断网Golden/两小时/性能/HarmonyOS尚未完成，本轮0 Android输入且未构建EXE。

[实现与失败范围](docs/crisis-native-snapshots-2026-12-02.md) · [冻结合同](docs/crisis-native-snapshots-2026-11-28.md) · [验证摘要](validation/crisis-native-snapshots-20261202.json)。

[本次完整历史增量](history/source-updates-7776eec.bundle)仅需原始d40完整包；所有旧检查点保持。

## 历史详情空模组修复与原版代表

修复原版危机合约历史详情的空模组崩溃：SharedChar线上currentEquip使用null，保留已保存的空字符串捕获及开始/通关/HP收据摘要。187不同最新检查（77受影响复验、110未影响未重跑，29快照）/Ruff通过；同一合成战绩在原版S4已显示八人编队、C级0分、剩余生命值3并返回，37原版请求均200/getSnapshot82.76ms。新增10函数2492字节REA；公用关闭一次失败的独立无进程审计、48次收尾ADB重试和入口白图均保留。未游玩新战斗或构建新EXE，完整后台/全部玩法/成熟断网交付目标继续。

[实现与失败范围](docs/crisis-native-snapshots-2026-12-02.md) · [冻结合同](docs/crisis-native-snapshots-2026-11-28.md) · [验证摘要](validation/crisis-no-module-wire-20261202.json)。

[本次完整历史增量](history/source-updates-7aa1b2d.bundle)仅需原始d40完整包；所有旧检查点保持。

## 原版12+文本读取与资源准备

补齐原版12+说明页cadpa-age.txt的明确纯文本接口，校验来源、大小、SHA与UTF-8，并接显式资源准备和QA复制；服务器运行不联网，官方原文仅本地。26项启动/SDK定向检查（17新）和Ruff通过，7函数1844字节REA及公开源1747字节文本取得。修复前原版501和两预期回归失败、首次编码名/pytest目录及导入排序错误均保留。用户Esc停止原版输入后正常收尾，59源文件SHA、两回调、index0保持，index1停和HTTPS监听0；四次瞬时重试保留。原版文本显示和危机自然战斗尚未验，未更新旧基线或Windows发行；完整后台/全部模式/成熟断网交付目标保持。

[实现与失败范围](docs/crisis-native-battle-2026-12-02.md) · [冻结合同](docs/crisis-season-coin-2026-11-28.md) · [验证摘要](validation/crisis-age-text-20261202.json)。

[本次完整历史增量](history/source-updates-8a9b019.bundle)仅需原始d40完整包；所有旧检查点保持。

## 资源命令与独立Windows候选

提示资源准备已进入可打包核心模块及resources check-texts/prepare-texts命令，含无网络/写入预演、显式准备、有效文件复用及按原SHA恢复丢失文件；CDN变化拒绝，旧清单保留。37不同文本/SDK/CLI检查（18本次受影响、19未影响沿用、9新）/Ruff，4真实HTTPS与两冷进程0保持存档。新Windows候选sourcebc2167f/buildc9ef655b构建实际0，去Python PATH后7条真实EXE命令及公开文本下载过，1083发行文件SHA/边界与46源文件保持，旧发行不覆盖。原版窗口、文本显示、自然战斗及全部模式成熟交付仍未验；用户Esc后未继续电脑操作，失败记录完整保留。候选和官方数据只在本地，公开源码、工具、测试及发行验证记录。

[实现与失败范围](docs/client-text-resources-2026-12-02.md) · [冻结合同](docs/windows-resource-cli-candidate-2026-12-02.md) · [验证摘要](validation/client-text-cli-20261202.json)。

[本次完整历史增量](history/source-updates-7ba6b4e.bundle)仅需原始d40完整包；所有旧检查点保持。

## 独立Windows游戏服务与危机结算冷启

新Windows候选sourcebc2167f在两个独立QA副本完成17次游戏服务HTTPS与16次危机HTTPS：本地SDK/U8/游戏登录、429干员、编队和同seq冷启保留；唯一人工AES/ZIP危机结算、HP3零分null队伍快照、原始战报及跨进程恢复。两次预期409冲突前后全表逻辑摘要相同；跨seq原生结算及ts不变，只有框架revision/空增量更新。44/46源SHA、1083发行文件、SQLite及外键均保持。保留首次跨seq整响应比较检查器失败及首游戏进程退出码未直接捕获的界限；危机两个Popen子EXE实际0、外层PTY均1。0原版/Android/管理页面调用，人工payload与原始归档不能证明自然战斗、可播放录像、全模式或成熟成品；原版操作仍停在用户Esc处。

[实现与失败范围](docs/windows-game-service-2026-12-02.md) · [冻结合同](docs/windows-crisis-service-2026-12-03.md) · [验证摘要](validation/windows-game-crisis-20261203.json)。

[本次完整历史增量](history/source-updates-5d23cec.bundle)仅需原始d40完整包；所有旧检查点保持。

## 模组数据导入校验与冻结合同

修复模组费用引用不存在物品仍可导入的问题，新增不可变目录、逐级费用/信赖与材料/任务/索引校验。49定向检查/Ruff及614/20表和主配置f44199/18表只读校验过，21/19源SHA保持；19不同REA/9308字节、两会话实际0与public close过，12不完整候选排除。保留首回归、夹具错误和真实4模板反例，撤回模板ID必须是干员主键的过严假设。905定义/406空费用/4模板/21特殊及负时间均保留，不把缺失费用当免费或据目录推断开放资格。选择、解锁、模组战斗及助战仍未完成；现有bc2167f候选EXE不含本轮代码，完整目标保持未完成。

[数据合同与实际反例](docs/module-data-contract-2026-12-03.md) · [验证摘要](validation/module-data-20261203.json)。

[本次完整历史增量](history/source-updates-1a371e8.bundle)仅需原始d40完整包；所有旧检查点保持。

## 完整字面量还原与真实模组解锁地址

已为冻结2.7.71新增自有只读托管字面量工具：完整36,250条及此前2,048条特殊定义还原，34项自有夹具检查/Ruff、真实CLI退出0，三输入SHA保持。M117522已按静态slot/tag确认/charBuild/unlockEquipment；选择/升级仍仅字面量，未新增游戏成功接口、未更新旧EXE或完成全游戏逆向。首对齐断言失败及REA超时清理未确认保留；当前无该分析进程，0原版/Android/管理输入。

[静态依据、工具和失败](docs/module-route-research-2026-12-03.md) · [验证摘要](validation/literal-recovery-20261203.json)。

[本次完整历史增量](history/source-updates-05dfc07.bundle)仅需原始d40完整包；所有旧检查点保持。

## 信赖曲线校验与模组资格依据

新增不可变FavorCurve及GameData导入/verify校验，修复乱序信赖表可导入；按当前客户端REA核实的端点/区间选择及双方百分比比较，保留原始点数。91相关检查/Ruff（42新、49受影响复验）和614/f44199两个实际版本通过，各25,571点/76,713阈值比较、21/19源SHA保持。13新REA/4,700字节，五子进程0/public close；一个外层缺码、异常路径限制及未完整候选/夹具错误/原失败保留。0DB/Android/原版/管理操作，未新增游戏成功接口或EXE，任务来源和完整目标仍未完成。

[静态依据、工具和失败](docs/module-eligibility-contract-2026-12-03.md) · [验证摘要](validation/module-favor-20261203.json)。

[本次完整历史增量](history/source-updates-9778234.bundle)仅需原始d40完整包；所有旧检查点保持。

## 常规保护块阅读工具与统计代码研究

新增自有离线常规分块阅读工具，24新自有检查/Ruff通过；新工具复现两个独立旧启动4页16KiB，与9主体9024字节独立按页结果一致。两统计REA会话12主体/12220字节、外层/子0与public close；保护链59860真实cleanup_incomplete/外1/子0/当前进程已无及首准备RVA错误均保留。完整描述/种子/AES首区、字段布局/身份、模组任务与全部游戏目标仍未完成；0新增游戏成功接口/DB/Android/UI/EXE。旧源码/历史/失败/发行物保持，仅自有源码/工具/测试/文档公开，原官方材料只本地。

[静态依据、工具和失败](docs/protected-code-reader-2026-12-03.md) · [验证摘要](validation/code-blocks-20261203.json)。

[本次完整历史增量](history/source-updates-d5a19b0.bundle)仅需原始d40完整包；所有旧检查点保持。

## 普通战斗计数保存与缓存模式校验

普通结算新增不可变选定角色/技能计数与独立版本/hash保存，修复缓存返回漏非危机守卫，并保持旧上下文错误优先级；旧结算不倒填。129不同相关用例具通过结果（47新、82受影响既有，首127/1后仅3相关复验，总131执行）；Ruff过，前置两真实反例/优先级与聚合/格式错误保留。新REA三目标1676字节正常退出/关闭，22选定字段与代码偏移相符；不读实时对象。0新路由/schema/原版输入/发行物，现用保存不动，模组任务资格/target/进度/材料仍未完成，完整目标保持。

[静态依据、工具和失败](docs/ordinary-battle-usage-2026-12-03.md) · [验证摘要](validation/battle-usage-20261203.json)。

[本次完整历史增量](history/source-updates-51fe140.bundle)仅需原始d40完整包；所有旧检查点保持。

## 模组任务参数与合法共享技能计数

修复普通战斗结算拒绝合法方括号共享技能ID的问题，保留后缀及原有角色、计数、幂等和hash边界。新增冻结32模板模组任务的不可变参数、目标和引用目录，接入GameData导入/verify，失败导入保持原缓存。最新119项定向检查/Ruff通过（39新、80受影响既有；16个未受影响HTTP例不复跑），两实际数据版本各956任务/32模板及21/19源SHA保持；1811个技能键中26个方括号变体均通过语法校验。首坏阈值未拒、旧技能误拒、模板夹具错误和真实数据反例均保留，过严标量/所属推断已撤回。本批9不同REA方法涉及3700候选边界字节，首M33078超时与后来单目标取得结果分开保存；会话已正常关闭，回退调用仍未绑定，不能据显示消费者推断累计资格。22个旧目录当前迁入核对已记；没有新增任务进度、数据库迁移、游戏成功路由、原版/模拟器输入或新EXE，完整全部玩法、离线Golden、两小时、性能和HarmonyOS目标仍未完成。仅发布自有MIT源码、测试、工具和文档；官方数据、代码/派生视图、存档、日志和第三方工具不进入仓库。

[静态依据、工具和失败](docs/module-mission-contract-2026-12-03.md) · [验证摘要](validation/module-mission-contract-20261203.json)。

[本次完整历史增量](history/source-updates-6bbb7c8.bundle)仅需原始d40完整包；所有旧检查点保持。

## 指定关卡技能任务进度与保存恢复

指定关卡技能任务已接入开始准入、事务进度/唯一来源和equipment.missions同步，新增0040两表。当前327不同相关例有通过证据（58新、269既有，分阶段475执行，非一次最终全套），Ruff通过。只读启动/恢复核来源/归属/计数hash，坏档拒绝保持原bytes，备份恢复和DDL失败回滚已验。功能引入下界保留旧版本守卫并兼修0037/0038遗漏；无技能无关队员误拒已真实复现后修正。两实际配置各956规则键相同/互异、79技能任务在自有上下文绑定、各4源SHA保持；结构分类不证明当前开放或原生可玩。初始模组E2/1/getTime作为本地累计准入解释，尚无官方后台/原生累计证明。其余任务族、模板/其他模式、模组材料与选择升级、原生及新EXE仍未完成；全部模式、离线Golden、两小时、性能和HarmonyOS完整目标继续。只发布自有MIT源码、工具、测试和文档，官方材料/派生视图、保存、日志和第三方工具仅本地；旧检查点/存档/发行物保持。

[静态依据、工具和失败](docs/module-skill-progress-2026-12-03.md) · [验证摘要](validation/module-skill-progress-20261203.json)。

[本次完整历史增量](history/source-updates-1c1c9fd.bundle)仅需原始d40完整包；所有旧检查点保持。

## 模组材料解锁事务与持久所有权

普通非特殊模组材料解锁已接入原版请求，含所属、阶段等级、信赖双边档位、全部任务、明确费用、持久所有权、增量与重试事务；复用0040，不自动选择装备。31新增/277关联当前检查在独立目录单批308过，保留首501、夹具错误、临时目录冲突与全部失败。新增REA绑定选择/升级发送，但两接口/带模组战斗未实现。两真实版本476具备明确一级规则的普通模组均仍要求其他未实现任务，真实自然解锁和原生消费未通过。完整原版后台、全部模式、成熟EXE、离线Golden、两小时、性能与HarmonyOS目标保持未完成。只公开自有MIT源码/检查/工具/记录；官方材料、保存、原始工具、派生代码和缓存仅本地，旧备份/发行保留。

[静态依据、工具和失败](docs/module-unlock-transactions-2026-12-04.md) · [验证摘要](validation/module-unlock-transactions-20261204.json)。

[本次完整历史增量](history/source-updates-527cc44.bundle)仅需原始d40完整包；所有旧检查点保持。

## 模组累计技能与逐战来源

新增累计技能次数/达阈值战斗场次的独立准入和逐战来源，含部分进度/封顶/重试/冷启、退休规则、旧开始不追认、整笔回滚/恢复及时间回退；复用0040，旧指定关卡规则保持。350不同相关例通过（42新/308关联，348完整批次后仅补2时钟例，非350一次全跑），七阶段552执行，全部失败保持。两实际版本205普通统计绑定/2模板排除、749旧规则含79Stage哈希保持；27个模组的任务模板前置结构已接，账号/活动开放、自然原版与带模组战斗未通过。失败/演习/其他模式及官方累计起点仍未知，成功2/3星准入为明确本地策略。选择/升级/初始和特殊模组、其余任务与全部玩法、成熟EXE/离线Golden/两小时/性能/HarmonyOS仍未完成。仅发布自有MIT源码、工具、检查和记录；官方数据/库/派生代码、认证、保存、日志和第三方工具只本地，旧备份/发行保持。

[静态依据、工具和失败](docs/module-cumulative-progress-2026-12-04.md) · [验证摘要](validation/module-cumulative-progress-20261204.json)。

[本次完整历史增量](history/source-updates-4f594f4.bundle)仅需原始d40完整包；所有旧检查点保持。

## 模组选择、战斗与不可变回放

新增原版setEquipment、已拥有普通ADVANCED模组的默认/编队独立选择、普通/剿灭开战装备指纹、固定原记录等级的代理与空日志请求回退、Crisis模组字典历史及在线恢复来源保护。588不同当前例有通过证据（42新/546关联，八阶段677执行）；585批583过2败后定向8和40过，非588一次全跑，失败副本保持。20新REA方法/12404字节/3静态会话已真实终态0；两实导版本各486普通定义三级形状绑定、7原SHA/6语义指纹保持，只证明源码/自有交互与结构。UI仍按用户停止保持，原生装备效果/账号资格和当前开放未证明，无新EXE。升级/初始/模板/特殊/助战、其余任务及完整模式、成熟Windows、离线Golden/两小时/性能/HarmonyOS仍未完成。仅发布自有MIT源码/工具/检查/文档，官方资源/代码页/派生元数据/GameData/凭据/保存/日志和第三方工具保留本地。

[静态依据、工具和失败](docs/module-equipment-battles-2026-12-04.md) · [验证摘要](validation/module-equipment-battles-20261204.json)。

[本次完整历史增量](history/source-updates-8b2f8f7.bundle)仅需原始d40完整包；所有旧检查点保持。

## 模组逐级与跨级升级

新增四字段upgradeEquipment事务：已拥有普通ADVANCED按跨越等级累计材料、目标信赖双边百分比、单调幂等/并发防重复收费、晚期回滚、cold/独立/在线恢复和旧战斗回放等级保持；复用0040无DDL。122相关单批通过（31新/91关联，四阶段153执行，实际20133退出0），原501与夹具前置战斗缺信赖表503保留。两新REA会话11方法3952字节实际终态0/public close；双导入版各476二/三级明确规则。具体plosis在两新QA副本各升二/三级、核原表实扣/完整delta/cold，全部19/21源文件SHA保持；已拥有一级是夹具前提。原生仍按停止状态保持，账号自然解锁/当前开放或装备效果未验证，无新EXE。初始/模板/特殊/助战、其余任务和完整模式、成熟Windows/离线Golden/两小时/性能/HarmonyOS仍未完成。只发布自有MIT源码/检查/文档，官方资源/代码/派生视图/GameData/保存/认证/日志和第三方工具仅本地，旧备份保持。

[静态依据、工具和失败](docs/module-upgrade-transactions-2026-12-04.md) · [验证摘要](validation/module-upgrade-transactions-20261204.json)。

[本次完整历史增量](history/source-updates-0151e6e.bundle)仅需原始d40完整包；所有旧检查点保持。

## Windows模组候选的实际后台验收

2026-12-04 Windows候选b836454（业务等同0151e6e）已构建到新的发行目录，1083成员/SHA、2个独立CLI及16次真实loopback HTTPS/cold检查通过；两子EXE实际0，精确升级费用/两事件/全量delta/旧seq回执/数据库完整性及原始输入保持。首版本输出断言错误与外层Ctrl+C状态完整保留，无Android/UI/管理/新战斗，不重跑未变化的122例。候选不是成熟交付，完整游戏、自然/原生、初始/模板/特殊及离线Golden/两小时/性能/HarmonyOS仍未完成。

[静态依据、工具和失败](docs/windows-module-candidate-2026-12-04.md) · [验证摘要](validation/windows-module-candidate-20261204.json)。

[本次完整历史增量](history/source-updates-bb439f1.bundle)仅需原始d40完整包；所有旧检查点保持。

## 显式已拥有一级初始装备

2026-12-04 显式已拥有一级INITIAL已接选择/独立编队/普通战斗回放、Crisis完整拥有字典历史及剿灭自有中途日志；不自动发放，不支持初始解锁/升级、模板或特殊。150不同当前例具通过证据（24新/126关联，186执行/4失败保持，149批次+1定向补验，并非单批150全绿），两个真实版本8HTTP/零扣费/cold、8局部REA方法4852字节及输入保持已核。快照v2保留旧高级v1，0040无DDL；0原版/Android/管理/新EXE，现有b836候选不含本批。完整后台、自然所有权、全部模式和成熟发行仍未完成。

[静态依据、工具和失败](docs/module-initial-ownership-2026-12-04.md) · [验证摘要](validation/initial-equipment-20261204.json)。

[本次完整历史增量](history/source-updates-9dc0ff2.bundle)仅需原始d40完整包；所有旧检查点保持。

## 角色替换形态状态与切换

0041角色替换形态独立保存与changeCharTemplate已接，共享成长、独立技能/皮肤/模组视图、明示关卡及时间的本地AND发放政策、原子delta/收据/事件和严格只读保存检查。修复肉鸽虚拟序号与永久实例混用；300不同当前用例分阶段具通过证据，全部失败保留。两个冻结版本12次ASGI请求及cold/源SHA核对，原HTTP helper退出码未观察，独立只读核验实际0。形态编队/战斗、模板模组/外观操作、原版验收和新EXE尚未完成；完整目标保持未交付。

[静态依据、工具和失败](docs/character-templates-2026-12-04.md) · [验证摘要](validation/character-template-20261204.json)。

[本次完整历史增量](history/source-updates-4729c7f.bundle)仅需原始d40完整包；所有旧检查点保持。

## 独立形态编队保存

0042独立角色形态编队已接：版本化单槽位保存、严格原版请求、账号/形态/技能/装备所有权、sync、选中默认技能、原子事件/delta与收据、只读坏档及恢复验证。修复旧普通编队收据重试409。141不同用例分阶段具通过证据（39新/102关联），失败全部保留；双冻结版本14 ASGI请求/cold/源SHA验证实际0。字典合并及默认技能规则明确为本地政策；形态战斗/回放/Crisis共享捕获、原版验收和新EXE未完成，完整目标保持。

[静态依据、工具和失败](docs/character-template-formations-2026-12-04.md) · [验证摘要](validation/template-formation-20261204.json)。

[本次完整历史增量](history/source-updates-1af77d5.bundle)仅需原始d40完整包；所有旧检查点保持。

## 有效形态战斗与共享历史

本次接有效形态战斗/代理及危机合约共享历史，保持旧记录与旧收据；修复职业评语串主形态和替换形态串记base模组任务。442当前不同例具分阶段通过证据（36新/406关联，446执行，3历史失败保留）；双实际导入数据18 ASGI/delta/cold通过。两静态REA会话共13不同方法1900字节，首次provider_timeout保留后仅补缺项。0新增原版/Android/管理页面/网络/TLS/EXE，QA前置不冒称自然通关，ALL分组及形态装备资格等完整范围仍待。

[静态依据、工具和失败](docs/character-template-battles-2026-12-04.md) · [验证摘要](validation/template-battle-20261204.json)。

[本次完整历史增量](history/source-updates-661d119.bundle)仅需原始d40完整包；所有旧检查点保持。

## 形态模组选择与材料事务

已接显式已拥有形态的模组独立默认、ADVANCED材料解锁与跨级升级，保持角色页/其他形态/保存编队/旧快照。119当前不同例具分阶段通过证据（27新/92关联，8阶段127执行，8历史失败保留），两实际导入版本12 ASGI中8成功/4正确任务未达标拒绝，cold/精确材料/源SHA过。新静态REA9方法5156字节实际退出0；自然高级任务链、初始自动拥有及完整目标仍待。0新增原版/Android/管理/网络/TLS/EXE，QA已有装备不冒称自然解锁。

[静态依据、工具和失败](docs/template-equipment-transactions-2026-12-05.md) · [验证摘要](validation/template-equipment-20261205.json)。

[本次完整历史增量](history/source-updates-a6477f6.bundle)仅需原始d40完整包；所有旧检查点保持。

## 形态模组技能累计任务

已接已拥有形态的两类模组技能累计任务：主角色部署与形态技能分别计数，v2准入与旧v1共存、不追补旧开战。152当前不同用例有分阶段通过证据（52新/100关联，166次执行，保留8失败/4setup错误）。静态REA三会话实际结束，6不同成功方法7448字节；双实际数据16个ASGI请求（12成功、4正确任务未达标拒绝），956规则中954保持。当前仅QA，剑1/5、医师5/5，高级模组自然任务链与原版、离线Golden、两小时、性能、HarmonyOS和更新EXE仍未完成。原始官方代码/资源/GameData、数据库、收据、认证及缓存不发布。

[静态依据、工具和失败](docs/template-module-skill-tasks-2026-12-05.md) · [验证摘要](validation/template-skill-tasks-20261205.json)。

[本次完整历史增量](history/source-updates-2ef580a.bundle)仅需原始d40完整包；所有旧检查点保持。

## 指定关卡编队职业排除

已接指定关卡EquipmentSquadProEx职业排除：按保存编队的有效形态分类、本人免除、其他未部署同职业成员也排除，含多职业选择器、部署/星级/关卡/本地成长时间准入、原子结算与活跃准入只读恢复。226当前不同用例有分阶段通过证据（74新/152关联，242次执行，保留11失败）。双实际数据8个ASGI请求完成医师两任务后精确扣材料解锁，冷重启及两个85表全行恢复一致；87本模板哈希变更、其他869保持。所有成长/PASS/材料/统计为隔离QA，尚无原版/离线Golden/两小时/性能/HarmonyOS和新EXE验收，演习与助战仍明确拒绝。原始官方代码/资源/GameData、数据库、收据、凭据和缓存不发布。

[静态依据、工具和失败](docs/module-profession-tasks-2026-12-05.md) · [验证摘要](validation/module-profession-20261205.json)。

[本次完整历史增量](history/source-updates-f2d39bf.bundle)仅需原始d40完整包；所有旧检查点保持。

## 指定击杀关卡任务

106项指定击杀关卡任务已接入冻结的自有编队/形态、extraBattleInfo字面键、原子结算、不可变事实及只读恢复；8项SIMPLE独立未实现。422个当前不同用例分阶段通过（114新/308关联，596执行，3历史失败/2setup错误保留）。双实际版本8 ASGI含6成功/2正确任务未达标拒绝、cold/两个85表真恢复/输入SHA通过。统计及成长/PASS/材料是QA，0原版输入、无新EXE，完整目标未交付。

[静态依据、工具和失败](docs/module-death-detail-tasks-2026-12-05.md) · [验证摘要](validation/module-events-20261205.json)。

[本次完整历史增量](history/source-updates-262200f.bundle)仅需原始d40完整包；所有旧检查点保持。

## SIMPLE指定关卡事件任务

8项SIMPLE指定关卡事件任务已接入，7坠落只编入、1束缚部署并按选定事件聚合分实体事实；准入/codec v2保留v1旧解释，当前114事件规则。524当前不同例分阶段通过（102新/422原有，536执行、6历史失败保持）。双实际数据4新档12 ASGI、cold/四85表真恢复及输入SHA过。6方法新REA含1未解switch明确保留；统计及成长/PASS是QA，0原版/新EXE、完整目标未交付。

[静态依据、工具和失败](docs/module-simple-stage-tasks-2026-12-05.md) · [验证摘要](validation/module-simple-20261205.json)。

[本次完整历史增量](history/source-updates-0160265.bundle)仅需原始d40完整包；所有旧检查点保持。

## 累计事件模组任务

26项EquipmentEventTotal累计任务已接入：24击败明细、1医疗弹、1召唤；冻结所属干员/形态准入、按实际数量累加并钳目标、冲突/冷恢复/只读预检。664当前不同例有分阶段通过证据（140新/524关联，676执行、8历史失败保持；旧92例只从完整JUnit恢复，原工具终态缺失不补造实际0）。双匹配版本6隔离档18 ASGI、cold/六85表真恢复及输入SHA通过；956规则仅26变、930不变。三会话8方法REA保留1坏指令伪代码限制。成功普通通关与初始模组成长准入为本地政策，统计/成长/PASS为QA；0原版输入/新EXE，完整目标未交付。

[静态依据、工具和失败](docs/module-event-total-tasks-2026-12-05.md) · [验证摘要](validation/module-event-total-20261206.json)。

[本次完整历史增量](history/source-updates-c74f030.bundle)仅需原始d40完整包；所有旧检查点保持。

## 单场事件阈值模组任务

10项EquipmentEventBattleMore任务已接入（8坠落/1无人机击败/1技能应变），单场独立达阈值只加1场，低于阈值不跨战累加；独立自有准入/事实、冷恢复/只读预检，无DDL。824当前不同检查有通过证据（160新/664关联、859执行、35历史失败保留）。双匹配数据8隔离档24 ASGI、cold/八85表真恢复及输入SHA通过，956规则仅10变、946不变，含旧26累计总量及114单关事件。REA3方法1504字节核指定应变日志分支和Entity.get_id字面拼接，不代替所有Hotfix/虚调用路径。普通成功通关与初始成长准入为本地政策，统计/成长/PASS/空掉落为QA，坠落地形/自然全链/原版消费和新版EXE未验证，完整交付未完成。

[静态依据、工具和失败](docs/module-event-battle-thresholds-2026-12-06.md) · [验证摘要](validation/module-event-battles-20261206.json)。

[本次完整历史增量](history/source-updates-d87d71f.bundle)仅需原始d40完整包；所有旧检查点保持。

## Windows事件任务候选

新Windows候选20261206T031727.640807Z-dc66e06c已构建并完成本批独立服务验收：源4a87ce6、全部业务与公开d87d71f一致，EXE 14372205字节/SHA4c32283193f11d2158708ecc7734146bb5bd1569ceb1889fcc3a7c71281158b9，schema2/1083成员。2 CLI从无Python PATH的空中文目录实际0；18真实HTTPS（16正常、1预期409、1预期401）验证CA/hostname/SNI、六代表任务/delta/语义重试/冲突/cold及旧seq收据。两个EXE实际0，两个控制台wrapper预期CTRL-C后为1，如实保留。旧发行/表/存档/历史保持；824源码检查和24 ASGI证据复用，不为文档重跑。成长/PASS/空掉落/计数为QA，0原版/Android/管理输入；EXE仅本地，原版自然前置/地形、离线Golden/两小时/性能全套及HarmonyOS均未完成，完整目标保持。

[静态依据、工具和失败](docs/windows-event-tasks-candidate-2026-12-06.md) · [验证摘要](validation/windows-event-tasks-20261206.json)。

[本次完整历史增量](history/source-updates-06b0d5f.bundle)仅需原始d40完整包；所有旧检查点保持。

## 普通自有伤害任务

五种普通自有伤害任务求值器已接，双实际冻结版本各映射102规则，其余854/956规则hash保持。精确十进制事实/分数累计/显示0来源、独立贡献父链、原子结算、冷恢复、重试冲突及自有形态/代理已有检查；无DDL，事件整数1仅贡献标记。74 codec+119新接口/存档+569关联共762个当前不同检查分阶段通过，13历史失败及修正保留。两新档双实际19/21表60 ASGI（52预期200/8预期501）、cold/两个85表真恢复与源/副本输入SHA过。成功普通通关、初始成长/时间准入与floor(sum)为明确本地政策；统计/成长/PASS/空掉落皆QA，0原版/Android/管理输入。6条Token归属与4个实际指定关模式仍未完成，main_14-06实际diffGroup=NORMAL，不能称102全可玩。旧Windows候选不含本批；完整后台、成熟发行、Golden/两小时/性能/HarmonyOS仍未交付。

[静态依据、工具和失败](docs/module-damage-tasks-2026-12-06.md) · [验证摘要](validation/module-damage-20261206.json)。

[本次完整历史增量](history/source-updates-46c12e0.bundle)仅需原始d40完整包；所有旧检查点保持。

## 含召唤物伤害任务

六项自有干员与召唤物合计伤害任务已接：固定提交a550f5e的日志表12来源逐一匹配，新增可选严格目录、独立signed Int32 extraBattleInfo事实、TOKEN_POLICY/表hash/两来源键，与原charList float池分别保存/比较，复用原子贡献父链，无DDL。只有匹配日志表存在时准入，旧缺表不编造默认。877当前不同检查分阶段有通过证据（93新、119原伤害、569关联、22旧目录、74未改codec证据复用），新pytest0失败，上一伤害13失败及研究/夹具错误完整保留。双实际新20/22表两新档逐项六任务84 ASGI200/delta-full sync、root部分贡献冷恢复/Token余量/满额/语义重试、最终cold及两85表真备份与源/复制SHA过。956规则仅新6Token变，其余950（含原102伤害）不变。所有成长/PASS/空掉落/统计是QA，0原版/Android/管理输入；Token有符号合计减少方向、普通floor(sum)、成功普通清关与初始成长/时间为明确本地策略，官方后台合并/资格未知。四个实际指定关模式、含本批的新EXE与全游戏/Golden/两小时/性能/HarmonyOS仍未完成，完整目标继续。官方表/原始REA/保存/发行二进制仅本地，开源仅自有代码与文档。

[静态依据、工具和失败](docs/module-token-damage-tasks-2026-12-06.md) · [验证摘要](validation/module-token-damage-20261206.json)。

[本次完整历史增量](history/source-updates-57c6134.bundle)仅需原始d40完整包；所有旧检查点保持。

## Windows伤害任务候选

Windows伤害新候选20261206T091343.570736Z-a5817c2a已构建并完成本批冻结服务验证：源41d1fba、业务/工具/测试/锁与已公开57c6134一致，EXE14406765字节/SHAdefd1044df1025751538432acf338e3abb428140fd432b7436192c9bb116a6dc，schema2/1083成员。空中文CWD/无Python PATH的2CLI实际0；27真实EXE HTTPS（23正常、2预期409、2预期401）核CA/hostname/SNI、11自有干员12代表任务、普通float小数显示0与signed Token部分进度后cold、目标/重试/冲突/旧seq收据及85表真备份恢复。两EXE实际0、最终恢复wrapper0，最初停止helper WinError5导致harness1、第二恢复误用Settings.load导致1完整保留；修正helper仅分离自身并核目标隐藏console全部成员，再局部CtrlC，按映像/创建时间回收原首进程而不重跑首轮。旧EXE/manifest/全部发行与源及副本表SHA保持。877源码检查、84 Token/60普通ASGI证据复用，不为文档重跑。统计/成长/PASS/空掉落为QA，0原版/Android/管理；EXE仅本地。cold首次health1036.88ms、部分finish198-398ms是已观察样本缺口，完整P95/RAM、4指定关模式、断网Golden/两小时/HarmonyOS和完整交付均未完成。

[静态依据、工具和失败](docs/windows-damage-tasks-candidate-2026-12-06.md) · [验证摘要](validation/windows-damage-tasks-20261206.json)。

[本次完整历史增量](history/source-updates-272336b.bundle)仅需原始d40完整包；所有旧检查点保持。

## 战斗结算准入优化

战斗结算准入优化已完成源码验证：两事实池同一步共享准入、异角色候选预筛及相同归属校验的职业标量读取，无跨请求缓存。11人已结束自有QA复制档5次未插桩中位数212.79→81.01→49.34ms，非完整P95/RAM或冻结EXE达标。751不同检查已有最终通过证据，原夹具缺职业失败保留，仅补该QA数据复验单例。两实际20/22表的26已结束战斗只读比较130个旧新准入、516规则hash和922职业投影全部一致，含两event policy及已存envelope，原表/三个QA来源数据库SHA保持；没有新开战、重玩或原版/Android/管理输入。现有已验Windows业务57c6134不含本批优化并保留。四实际指定关模式、原版消费、完整模式/Golden/两小时/性能/HarmonyOS及最终交付仍未完成。

[静态依据、工具和失败](docs/battle-settlement-admission-performance-2026-12-06.md) · [验证摘要](validation/damage-admission-performance-20261206.json)。

[本次完整历史增量](history/source-updates-5e1a05b.bundle)仅需原始d40完整包；所有旧检查点保持。

## Windows结算优化候选验收

Windows结算优化候选cacf8679完成本批限定验收：干净source/业务5e1a05b，EXE14407533字节/SHA913cad23d8c04badbb78bed9756108b155e6a366c7eb98e623ab608478f1260a，schema2/1083成员，构建7666实际0。两CLI已0后v1重复进入httpx错误60078实际1，仅首health200；EXE正常0/端口关闭/源SHA保持，原失败保留。v2仅用contextlib.closing，复用CLI，1285实际0/f5f1c2，418真实可信CA/hostname/SNI HTTPS，两个EXE正常0/cold精确收据与业务行/源和复制表SHA保持；含v1共419HTTPS。400顺序warm样本中100health/syncData/200已结束战斗新seq重复结算P95为4.04/19.38/39.88ms，retry最大223.70ms未裁剪；加载private301–303MB低于1GiB，不是卸载idle150MB或首次结算/并发/完整性能证明。751源码/130准入/516规则hash/922职业投影证据复用，0新开战/重玩/原版/Android/管理，旧a581 EXE/manifest和全部发行保持。四实际指定关模式/原版消费/完整模式/Golden/两小时/HarmonyOS与最终交付仍未完成。EXE仅本地。

[静态依据、工具和失败](docs/windows-admission-performance-candidate-2026-12-06.md) · [验证摘要](validation/windows-admission-performance-20261206.json)。

[本次完整历史增量](history/source-updates-9ba2daa.bundle)仅需原始d40完整包；所有旧检查点保持。

## 标准环境与SUB普通关卡

标准环境与SUB普通关卡后台已接：共享类型/关联引用/服务端保护日历、原版开始结算/保存/同步及匹配掉落编译；有效保护期、ACTIVITY、EASY/TOUGH/ALL及未知负数日历仍拒绝。7不同REA方法1640静态字节与接口顺序核start包含/end排除，30771首次provider_timeout保留，v3单次再请求成功；三会话status-close/子退出0、容器及ELF/metadata/保护库保持，非完整映像或Hotfix运行证明。195不同检查（28新/167关联）过，旧22中间通过不重计；先前强制三个兄弟非空被真实第九章18条null toughId否定，已撤回并补双环境代表与非空引用校验，双实际102标准绑定均过。两20/22表各目录150→289，原150逐规则完全一致；两真实指定关main_14-06 MAIN/NORMAL/NORMAL、sub_05-4-3 SUB/NORMAL/NONE各2档28 ASGI（24正常/4预期409），按具体前关/前章/开放/过期保护核对，未强制解锁目标；经验统计掉落入库、伤害任务0→1、delta/原seq/语义重试/冲突原子/cold/两85表真恢复与SHA过。成长/前置通关/伤害为QA，不手写目标通关/任务进度或高级模组拥有；4自有QA会话、0原版/重玩，不是289关自然原版验收。当前配置/原资源/所有旧保存发行保持，旧cacf8679 EXE不含本批。两个ACTIVITY的开放/复刻归档/首次失败保护及完整模式/原版/Golden/两小时/性能/HarmonyOS与最终交付未完成。

[静态依据、工具和失败](docs/stage-mode-contract-research-2026-12-06.md) · [验证摘要](validation/ordinary-stage-modes-20261206.json)。

[本次完整历史增量](history/source-updates-2ff0b37.bundle)仅需原始d40完整包；所有旧检查点保持。

## 活动归档目录与时间选择器

活动归档已接可选完整stageList导入、不可变目录与按服务端时间的显式定义选择；按REA确认原表有效优先、原表失效才回退有效归档。77不同检查通过（50新+27关联），两实际档20→21/22→23，逐条核1466定义/44活动/107区域，旧表哈希和原字节保持；两指定关当前退款12/21而旧复刻11/20。首次实际导入因99条practiceTicketCost=-1而退出1，已纠正并补代表，失败保留。当前仅数据/选择器，归档账号解锁/周币/保护次数/战斗及原版仍未完成，0新API/原版/EXE；全目标ACTIVE。

[静态依据、工具和失败](docs/activity-retro-catalog-2026-12-07.md) · [验证摘要](validation/retro-catalog-20261207.json)。

[本次完整历史增量](history/source-updates-1cc56f6.bundle)仅需原始d40完整包；所有旧检查点保持。

## 归档开放与等级币上限

按REA接归档币等级上限与独立开放时间查询，16新增检查全过（11等级+5时间），旧77未受影响不重跑，累计93只指目录/选择器/规则家族。双21/23实际档等级1/59取2、60/120取3，两档44活动开点/前一秒/零时钟与源字节均核。6个REA会话12不同方法5508字节完成status-close/子退出0；真实解锁路由及DTO已绑定，OnEnter异常越界partial与本地化/计数未知保留。没有发币、解锁、活动开战、原版输入或新EXE，完整目标ACTIVE。

[静态依据、工具和失败](docs/activity-retro-account-contract-2026-12-07.md) · [验证摘要](validation/retro-account-20261207.json)。

[本次完整历史增量](history/source-updates-470fea8.bundle)仅需原始d40完整包；所有旧检查点保持。

## 归档钱包、周补给与原子解锁

归档钱包/周补给/原子解锁已接schema0043四表（总89）与/retro/unlockRetroBlock；精确带撇号ID、同/新seq幂等、并发、回滚、跨日、会话ID重用、回退防重发、只读准入/恢复均有自有QA。JUnit最终249不同通过，含36钱包；初次夹具1 error/2 failure及API harness1失败均保留。双21/23实际表档20 ASGI（16正常/4预期拒绝），两次89表全行物理恢复相同，21031/0/9a3794。字幕真实资源已绑定supplement=true未领取。初始机会/满库存保留/登录时机/open=false/调时规则是有版本本地策略，不冒称官方账户快照；活动战斗/保护计数/奖励补领仍未接，0原版/Android/管理/新EXE，完整目标ACTIVE。

[静态依据、工具和失败](docs/activity-retro-wallet-2026-12-07.md) · [验证摘要](validation/retro-wallet-20261207.json)。

[本次完整历史增量](history/source-updates-3452d71.bundle)仅需原始d40完整包；所有旧检查点保持。

## 归档入口、剧情通关与费用选择

归档剧情按完整所选定义接精确提交/关卡三星/首通源石/任务和增量，MAIN/ACTIVITY/SPECIAL_STORY共130绑定；旧读flags仅授权后修进度且不补未知奖励，区块解锁同一增量修复。25新增+76关联去重101通过，最终34复验79197/0/42d33c；与入口190合并为228不同通过，不能与钱包249重复相加。双档组件36 ASGI（30正常/6预期锁定），89表全行恢复/冷收据同，5886完成/bf8611/shell0；ACTIVITY与SPECIAL各1行前置、旧读账号为显式QA夹具，0实际战斗，非自然玩法链。未提交ET零值守卫曾误拒34主线，936e67/1保留且撤回；460字节REA74222/0/6d4dc5及字段赋值确认仅非空etItemId启用etCost，最终允许未启用-1，双档130归档+43MAIN当前规则全部通过9de938/0。v1 API工具AuditLog列名错误cab623/1保留，v2只修工具与新现场。0原版/Android/管理/新EXE，归档战斗/保护/奖励补领仍未完成，完整目标ACTIVE。

[静态依据、工具和失败](docs/activity-retro-story-stages-2026-12-07.md) · [验证摘要](validation/retro-story-20261207.json)。

[本次完整历史增量](history/source-updates-74c02d7.bundle)仅需原始d40完整包；所有旧检查点保持。

## 现代战斗全额退款、无限演习与归档掉落

现代普通战斗费用按冻结v077版本和两表指纹启用：新会话全额失败/放弃退款、无限且无奖励演习、精确归档标记、完整冻结定义和费用、来源绑定掉落及回放、启动和在线/离线恢复准入。33新增/关联去重264检查、双实际21/23表40 ASGI（38正常/2预期锁定）和两89表全行恢复通过；每档5自有会话，前置与理智500为显式QA。343经验目录为245基表/98归档，CLI正负0/2、目录相等和数据库SHA保持。前三版工具断言/前置错误及Ruff/patch失败保留，未改服务器适应工具；0原版/Android/管理/现用保存/新EXE。旧v1会话、实践计数官方语义、ALL模式、缺掉落/其他玩法、成熟Windows/离线Golden/两小时/全性能/HarmonyOS仍未完成，完整目标ACTIVE。

[静态依据、工具和失败](docs/modern-battle-fees-and-archive-drops-2026-12-07.md) · [验证摘要](validation/modern-battle-20261207.json)。

[本次完整历史增量](history/source-updates-80703c5.bundle)仅需原始d40完整包；所有旧检查点保持。

## ALL固定阵容关卡与确定结算

冻结v077下11个ALL固定阵容关已接：main_14-20等4个MAIN_PREDEFINED和tr_19–25；精确版本/两表/完整定义、0AP/常规收益、null squad、首次OP1和禁用演习代理。9新增/73相关检查、双实际21/23表72 ASGI、两89表逐行恢复、同登录冷收据/源SHA及各21条既有NONE规则原字典保持已验。前关/前章为审计QA，0原版/Android/管理/现用保存/新EXE。ALL另1个MAIN玩家阵容和3个18AP SUB未实现，不能把ALL当同一规则。REA五方法含首次provider_timeout和入口Hotfix/terminal局部限制；32字节getter另会话成功并绑定真实字段，受保护枚举默认值不作常量证明；工具失败/旧保存保留。完整目标ACTIVE，迟到增量/原版消费/全部玩法/成熟Windows/离线Golden/两小时/全性能/HarmonyOS仍未完成。

[静态依据、工具和失败](docs/shared-predefined-stages-2026-12-07.md) · [验证摘要](validation/shared-predefined-20261207.json)。

[本次完整历史增量](history/source-updates-a73a92a.bundle)仅需原始d40完整包；所有旧检查点保持。

## ALL玩家阵容、付费支线与表定零费关卡

已接v077的ALL玩家分支：3个SUB各18AP，普通编队/冻结定义/完整统计/退款/演习/代理；main_12-14严格全零资源与完整首次OP对象匹配，不依赖缺失统计、不用万能空成功，显式已校验自定义优先。与已公开11固定ALL合计15个非剧情ALL后台类型有实现。14新增/247限定不同检查、公共路径157复验、两档SUB36组件与MAIN20组件及各89表逐行恢复/冷收据/源SHA通过。SUB后两关目标前置由前关API自然产生，外部前章/前关/代理门槛/200理智是审计QA；0原版/Android/管理/现用保存/新EXE。目录343→346且旧343与默认v1的289逐对象保持。两个夹具理智不足失败/旧文档patch拒绝和先前Git网络失败/自动清理记录保留，未为通过放宽生产规则。NORMAL/EASY/TOUGH自然联动、完整高级模式/奖励补领、旧会话升级/迟到增量、原版消费、成熟Windows/离线Golden/两小时/全性能/HarmonyOS仍未完成，完整目标ACTIVE。

[静态依据、工具和失败](docs/zero-cost-player-stage-2026-12-07.md) · [验证摘要](validation/all-player-20261207.json)。

[本次完整历史增量](history/source-updates-7947b39.bundle)仅需原始d40完整包；所有旧检查点保持。

## 显式环境兼容、分组结算与恢复守卫

显式pry兼容后台已接：冻结v077版本/两表/显式难度组与真实进度，合并参与AP、全退、分组PryResult奖励及独立进度/后续解锁；旧pry0/v2/收据保持，新兼容v3及只读恢复守卫。26新增/237限定不同检查、4次REA11方法/11792字节及两档18组件/各89表恢复通过。每档103组291定义来源/掩码核对；main12-13→easy12-13→main12-14进度由接口产生，只有外部前章/前关/200理智为QA。EASY7材料/23金币明确QA配置，官方数量仍缺，不冒充官服奖励或291关可玩。缺数量在恢复旧会话/扣款前503；错误mask、空首奖、GM进度改变、规则变更、并发与重启有检查。撤回pry0控制被误判为通用结算bug的推断，保留所有工具/测试路径/保护字段误读失败，未为通过放宽规则。0原版/Android/管理/现用保存/新EXE。官方EASY数量、TOUGH缺失策略、历史低奖励补领、原版消费、全部高级模式、成熟Windows/断网Golden/两小时/完整性能/HarmonyOS仍未完成，完整目标ACTIVE。

[静态依据、工具和失败](docs/mainline-difficulty-compatibility-2026-12-07.md) · [验证摘要](validation/explicit-pry-20261207.json)。

[本次完整历史增量](history/source-updates-7082d1c.bundle)仅需原始d40完整包；所有旧检查点保持。

## 已加载数据与磨难目录候选

已增加消费预加载对象与既有来源身份的编译入口，不读取输入文件或重算文件SHA，旧文件入口保持。双冻结数据各新增84个TOUGH及11-20标准SUB环境1条，共431候选规则，旧346保持/248基础逐项相同。tough_13-15缺完整样本明确排除，未知首次奖励数量不猜1，不按TOUGH标签放宽19个H关。39项纯对象检查、两档具体定义/物品/数量检查与2文件Ruff通过，14相关数据文件与已验副本直接字节相等。来源身份沿用旧记录，未重验来源SHA；这是数据准备，尚未Runtime/结算/原版/新EXE验收。保留工具/夹具/类型分类失败，修正重复相加times的样本指标。0原版/Android/管理/现用保存，完整目标未交付。

[实现、具体数据与保留失败](docs/loaded-tough-drop-catalogs-2026-12-08.md) · [验证摘要](validation/loaded-tough-20261208.json)。

本阶段不计算文件SHA，清单对新内容记录直接字节比较方式；旧指纹仅保留历史。[完整开发历史增量](history/source-updates-5d37e52.bundle)配原d40基包使用，旧检查点与旧发行均保留。

## 已验副本完整加载与磨难结算

已接显式已验副本的GameData/StartupInputs/Runtime直接字节校验，默认SHA入口保持。独立副本/捕获字节/完整结构引用计数及归档绑定均检查，23表合约结构校验复用经内容核对的既有身份。39新增+39已加载目录共78检查和8文件Ruff通过。双冻结21/23表档各431策略，11-20磨难24AP共10 ASGI，活动会话/完成后cold、重复不发奖、原响应、两89表SQL快照新Runtime恢复与篡改后已有DB保持通过。前置/已完成低环境/200AP为QA，目标进度奖励来自API；0原版/Android/管理/现用保存/新EXE。隐藏整表SHA在计算前被guard拒绝的v1失败保留，仅复验受影响第二档，未重打第一档。官方EASY数量、旧补领、缺样本关、全模式和发行仍未完成，不算完整复刻或零bug。

[实现、具体数据与保留失败](docs/accepted-data-runtime-2026-12-08.md) · [验证摘要](validation/accepted-runtime-20261208.json)。

本阶段不计算文件SHA，清单对新内容记录直接字节比较方式；旧指纹仅保留历史。[完整开发历史增量](history/source-updates-83f4654.bundle)配原d40基包使用，旧检查点与旧发行均保留。

## 主线笔记本领奖与原子恢复

已接主线笔记本stageId数组、mainline同步、独立领取/头像账本和0044加表。匹配四章35页75展示行去重73ID，当前65可领、8限时包阻塞含3暗探任务；EP11共用ID只付一次。32新增+39已验加载回归共71检查和11文件Ruff通过。双21/23表档共12ASGI，每档65真实奖励/5头像/3新干员及91表SQL快照完整Runtime恢复、最终无新奖再准入相等。资格为两星一次通关QA，非自然战斗。v1错误预期四干员失败保留，首档原QA保存续做不重发奖励，首档空收据cold与第二档正向原收据cold分开记录。0文件SHA/原版/Android/管理/现用保存/EXE。摩根所在许可包、暗探事件、缓存补领、EASY数量、全模式及新版发行仍未完成，不承诺零bug。

[实现、具体数据与保留失败](docs/mainline-record-rewards-2026-12-08.md) · [验证摘要](validation/mainline-records-20261208.json)。

本阶段不计算文件SHA，清单对新内容记录直接字节比较方式；旧指纹仅保留历史。[完整开发历史增量](history/source-updates-fb931c2.bundle)配原d40基包使用，旧检查点与旧发行均保留。

## 过期许可证与常驻笔记本奖励

修复EP12过期后勤许可证阻塞常驻笔记本奖励。新增有界REA派生方法解读与匹配活动窗口，按具体物品/章节/原领取时间过滤。旧65领取不变，两个QA档仅新增五包含摩根，各70/73。18新增及32受影响回归通过、4文件Ruff、共10ASGI、91表SQL快照完整Runtime恢复通过。资格沿用人工QA，零新战斗或原生。3暗探任务、有效期内许可消耗、缓存补领/EASY数量、全模式及新版Windows仍未完成。没有新文件SHA计算或新EXE，不承诺零bug。

[实现与证据](docs/mainline-expired-permits-2026-12-12.md) · [验证摘要](validation/mainline-expired-permits-20261212.json)。

[完整开发历史增量](history/source-updates-fdc5d31.bundle)配原d40基包恢复，旧检查点保留。

## 主线笔记本暗探任务

接通匹配版本三项磨难暗探任务，同战斗三星+指定enemyStats/REACH_EXIT，开战冻结、0045独立任务表、事实/任务/结算/收据事务和additionalMission同步、领奖及只读准入。旧三星/旧战斗不补造任务，正向事实存在但任务记录丢失时拒绝恢复。38新增+50受影响检查、十文件Ruff通过。两个旧70领取QA快照各补三项，当前四章笔记本73/73，32ASGI/6个模拟战斗及92表完整Runtime SQL恢复，最终无新请求再准入相等。原版自然事件/UI、新EXE、活动内许可、缓存补领/EASY数量及完整游戏仍未完成。0文件SHA。

[实现与实证范围](docs/mainline-record-missions-2026-12-12.md) · [验证摘要](validation/mainline-record-missions-20261212.json)。

[完整开发历史增量](history/source-updates-ddeea41.bundle)配原d40基包恢复，旧检查点和发行目录保留。

## 主线缓存领取与本地补发

接通主线缓存空请求、ItemBundle、增量与0046持久化补发/原始审计。生产者仅为明确编号/原因/数量的本地GM，不猜官方历史高环境补偿。同/不同序号及补发编号防重、回滚、冷启、数据版本与损坏准入均已检查。33新增不同用例加4受影响回归、八Python Ruff和JS语法过。两21/23冻结QA档16ASGI和93表完整Runtime恢复，旧各73笔记本领取及3任务保持。后勤许可证REA已确认代理资格/自动使用，固定数量及分组仍缺；官方补偿/EASY数量、原版显示、新EXE与完整游戏未完成，0新原版操作/文件SHA。

[实现与实证范围](docs/mainline-cache-claims-2026-12-12.md) · [验证摘要](validation/mainline-cache-20261212.json)。

[完整开发历史增量](history/source-updates-d175f99.bundle)配原d40基包恢复，旧检查点和发行目录保留。

## 限定寻访目录阶段

新增26期LIMITED明确目录，参数版本0/1、当期提升/历史五倍权重、具体免费0/1窗口及本期契约。新增freeze_loaded不读文件/不算来源文件SHA，使用已记录来源标识。35新增目录检查/六文件Ruff过，两21/23档各145规则且原119业务对象保持。纠正先前漏报：35普通单UP早已实现，旧四类合计119。限定抽取交易/免费消耗/300独立领取尚未接，有效期内明确501未扣款，不冒充double。12方法8900字节沿用REA变换，0新Runtime/DB/原版/EXE。遵用户新规：及时上传，仅记录上传回执，不下载或做下载恢复/文件SHA校验；完整目标未完成。

[阶段范围](docs/headhunting-limited-2026-12-12.md) · [验证摘要](validation/limited-headhunting-catalog-20261212.json)。

[源码历史增量](history/source-updates-eebdb56.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 限定寻访交易阶段

实现限定普通/每日免费交易、独立保底、每抽契约、300次独立额外领取，0047三表/只读准入。LMTGS消耗品lot、具体兑换期和实际6倍EPGS转换，防重复/回拨、溢出/收据失败原子回滚。44目录+30交易+2关联=76不同当前例分阶段有通过证据，不是单批76；全部真实失败保留。两实际21/23表各43ASGI/四具体配置、cold及各96表完整新目录Runtime恢复过，原119规则保持。既有REA变换静态消费者，未新完整逆向；0原版/Android/用户保存/EXE。专用券/兑换所/原版与新版发行及完整游戏目标未完成。仅及时上传回执，不做文件SHA/下载校验/下载恢复；旧历史/备份/发行保持。

[阶段范围](docs/headhunting-limited-2026-12-12.md) · [验证摘要](validation/limited-headhunting-transactions-20261212.json)。

[源码历史增量](history/source-updates-820db5d.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 限时专用寻访券阶段

新增0048限时寻访券独立发放/花费/作废来源、单抽useTkt4与十连combine9/混合付款，消耗品投影和回拨保护。两实际21/23表各46条明确目录；限定券不猜池号，专用/联动券严格匹配明示池。33新增+4受影响回归=37检查过、11文件Ruff过；两实档各6ASGI（5正常/1联动501）。0047加一空表保留旧96表，97表cold/新Runtime恢复过；第二档旧4账号的日历刷新按具体时钟派生逐字段核对。父目录setup/import排序及恢复原断言失败完整保留，未重跑成功第一档或旧请求。LINKAGE券库存不等于联动抽取；自然赠券、契约兑换所、原版和新EXE及完整游戏目标未完。仅及时上传回执，无文件SHA、下载校验或下载恢复，旧历史/发行/保存保留。

[阶段范围](docs/headhunting-vouchers-2026-12-13.md) · [验证摘要](validation/timed-gacha-vouchers-20261213.json)。

[源码历史增量](history/source-updates-432a2ae.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 契约与参数模型兑换交易阶段

新增0049契约/参数模型兑换目录与购买流水、四原版列表/交易路由、准确币价/期限/限购和普通获得，账号级重试/原子增量及只读坏档准入、CLI目录保留和doctor/备份接线。两实际版本各10期98干员/54材料；本地不透明LMTGS SKU/顺序/历史提示策略明确，另16期未完成。40新+3关联共43不同当前例分阶段有过、13Ruff过；两实际档各累计12ASGI/99表cold和新Runtime恢复过。保留全部失败及七商店DTO扩展撤回、同名trap纠正、标签/算术失败，首档只读分叉续验未重复前六请求。无原版/新EXE/管理专页完整验收；其他全部游戏目标保持ACTIVE。遵用户要求仅及时上传回执，无文件SHA、下载校验/恢复，保留旧历史和发行。

[阶段范围](docs/gacha-exchange-2026-12-13.md) · [验证摘要](validation/gacha-exchange-20261213.json)。

[源码历史增量](history/source-updates-81b8235.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 有明确日期约束的历史兑换目录

新增明确降价前制度/完整系列与解限事实约束的历史兑换编译器，拒绝缺池/身份、跨首次降价、系列日期权重矛盾或默认价。两个实际21/23档新增16期82商品，共26期180干员/54材料，旧11目录完整定义保持。16期是有来源的历史规则推导，不是当年服务器响应；2021地生五金采用复刻官方公告。18新检查及2Ruff过；双档各16新列表+1新购买、旧99表原行保持而仅追加16目录定义，cold和99表新Runtime恢复过。没有重复旧购买或未受影响检查，无DDL、原版/新EXE/文件SHA/下载校验。当前版门槛、自然赠券/历史补偿、联动、管理专页/原版/发行与完整游戏目标仍未完。仅及时上传并记录回执，不下载回读或恢复；旧保存、失败、发行与历史保留。

[阶段范围](docs/historical-gacha-exchange-2026-12-13.md) · [验证摘要](validation/historical-gacha-exchange-20261213.json)。

[源码历史增量](history/source-updates-75af655.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 联动寻访规则与交易

新增冻结9期联动及三规则：首次/循环120目标、双五星一次保障、新版前50次规则，按具体池独立保底。接入普通/限时联动券支付、普通获得/事务/重试及pool到rule嵌套同步；联动cnt保留完整抽数。新增坏档只读准入；从既有绑定/有序抽取历史恢复，不增DDL或补造旧进度，schema仍0049。52新增（含1共享单UP）及2既有限定关联检查分阶段通过，8文件Ruff及最后新增后文件Ruff过。两实际21/23档各154期，旧145规则及加入时99表原行保持；各16ASGI/51抽、cold/完整99表新Runtime恢复过。首档恢复工具误读未导入危机表的失败保留，续验0重放；第二档准确派生日历字段/revision，不排除表列。9对应官方公告与既有REA恢复消费者依据，未完整逆向全部函数；新版未被UI使用的must6省略而不猜语义。自然赠券/原版提示/新EXE及完整各模式和最终验收未完成。无新原版、现用保存、文件SHA或下载校验。仅及时上传及记录回执，不下载回读或恢复；旧保存、失败、发行和完整历史保留。

[阶段范围](docs/headhunting-linkage-2026-12-13.md) · [验证摘要](validation/linkage-headhunting-20261213.json)。

[源码历史增量](history/source-updates-876b88c.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 一次性登录活动自然领奖

新增冻结28个LOGIN_ONLY真实领奖：Lua请求activityId/响应reward及LOGIN_ONLY字段、正数可领/0已领和严格活动窗口。25个自然券来源与3普通礼包，正常入库专用券/金币/玉/招聘许可/家具及独立头像，与主线头像合并。0050增加两来源表，旧99表除版本戳外逐行保持，不从旧余额补造领取或自动赠送；坏档只读准入。47新增不同检查分阶段过，11Ruff及最后新增头像合并检查后的文件Ruff过。两实际21/23档各28自然领取/31ASGI/20自然券抽取，未手工补券币；cold及完整101表新Runtime恢复过。合成夹具背景字段错误和工具在首API前的max参数失败保留，新目录纠正，无已过API重放。当前28活动均关闭，使用明确历史QA时钟；累计签到/邮件/原版显示/管理专页/新EXE未完成。既有154期寻访范围保持，完整各模式/最终交付仍ACTIVE，未完整逆向所有函数。仅及时上传和记录回执，不文件SHA/下载校验/下载恢复；旧保存、失败、发行和历史保留。

[阶段范围](docs/activity-login-rewards-2026-12-13.md) · [验证摘要](validation/activity-login-rewards-20261213.json)。

[源码历史增量](history/source-updates-3aacb48.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 累计签到与限时理智药

新增63个CHECKIN_ONLY匹配目录/555日槽、5动态选择/1extra红包及9个专用券自然来源。原版真实路由/index/dynOpt/items与ex、history=1待领、严格活动/红包秒点、3207跨日有REA缓存依据。0051两空来源表，实际登录天数与领取独立、账号/活动/日幂等，AP实例/具体期限/使用/过期守恒并接useItem。65新增/25受影响检查分阶段过，15相关文件Ruff及晚到检查过；三夹具失败、重复源石反例及字面解析错误保留。双实际档各79ASGI/72自然领取/10AP源/20自然券抽取，旧101表业务保持及103表cold/新Runtime完整恢复。另各3日历/严格秒点接口，第二档cold全行断言因旧危机日历派生失败；保留现场并独立精确推导后0重放续核通过。三背景/名片奖励槽501、资格保留，未称全部63领奖完成；原版表现/特殊券使用/邮件/管理专页/新EXE仍未完成。完整模式和最终交付仍ACTIVE，没有完整逆向全部函数；无原版输入/现用保存变更。仅及时上传及记录回执，不文件SHA/远程文件回读/下载校验/下载恢复，旧备份/失败/发行/完整历史保持。

[阶段范围](docs/activity-checkin-rewards-2026-12-13.md) · [验证摘要](validation/activity-checkin-rewards-20261213.json)。

[源码历史增量](history/source-updates-498e5aa.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 活动外观、名片编辑与固定招聘包

活动签到三特殊奖励槽已续接：花圃背景、剧幕与圣境名片，拥有来源与编辑偏好独立持久化。0052两空表，真实nameCardStyle与/businessCard/editNameCard四位、原有背景切换和增量同步。新固定招聘包按完整固定内容发招聘许可10/加急许可10，旧0051原包和v1领取保持，不补发转换。可变名片编辑使用会话级序号，重登可复用；一次性签到仍账号/活动/日防重。44新增/28关联共72不同检查分五批75成功执行，17文件Ruff通过，首32夹具父目录错误保留。两实际21/23表档只续未支持的三槽，各11 ASGI/105表cold与新目录恢复；晚加拥有准入0HTTP续核。编辑会话另各4 ASGI/105表恢复，总30请求（28预期200/2冲突409），0重打关卡或现用保存变化。使用历史QA时钟，不代表当前活动开放或原版界面验收；进度完成标记和固定包响应有明确本地策略边界。自然邮件/特殊券使用/原版表现/专用管理页/新EXE及完整模式、最终稳定交付仍未完成。按用户要求只上传并记录回执，无文件SHA/远程文件回读/下载校验/下载恢复，保留全部旧历史。

[阶段范围](docs/activity-cosmetic-rewards-2026-12-13.md) · [验证摘要](validation/activity-cosmetics-20261214.json)。

[源码历史增量](history/source-updates-5df7660.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 原版基础邮件与持久化生命周期

原版五条基础邮件路由已接，0053独立来源和领取/删除/到期记录，双向DomainEvent准入。元信息result列表独立组装，common/V002字段和时间戳网络注册有REA缓存依据。按具体邮件集合的账号收据，原版/本地交叉防重复；成功元信息/首页推送/状态刷新确认过期，回拨不复活。旧已领时间不伪造、旧mails列行保持，永久本地信展示上界及from提示为明确本地策略；管理页新增对应时间。46新增/27关联73不同用例分阶段通过，89执行88成功，UID夹具失败定向纠正。聚合器v1 Element真假错误已用原XML修为v2，原v1保留，无重跑；11 Python Ruff及Node语法通过。两实际21/23档各13ASGI/邮件券支十连10抽/106表cold与新目录完整Runtime恢复。合计26请求含20正常200/2账号404/2药501/2过期409，邮件是明确本地QA，不是官方自然活动投递。药/头像背景名片/礼包邮件、问卷及收藏独立来源仍明确501，官方自然来源/原版画面/新EXE未完。完整游戏和最终稳定交付继续ACTIVE；0原版输入/重玩/现用保存变化。只上传并记录回执，无文件SHA/远程文件回读/下载校验/下载恢复，所有旧历史保持。

[阶段范围](docs/mail-native-contract-research-2026-12-14.md) · [验证摘要](validation/native-mail-20261214.json)。

[源码历史增量](history/source-updates-8167dea.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 公告邮件自然投递与来源

公告邮件4来源/13日槽已接：2026联动10日单抽券及2025通讯49/52/55。具体物品、发件人、池和独立期限匹配，0054新增投递来源及事件双向准入；仅游戏会话观察投递，启动/管理/恢复不补历史过期奖。投递不加钱包，领取经原版事务再用指定券抽取，重登/删除/到期/回拨不重复发放。联动注册资格、离线补齐、文案/发件人呈现和分钟截止半开转换是明确本地策略，非官方抓包。AP_ITEM已拒绝错误普通库存发放，正确即时恢复量尚未取得依据；投递前时钟领取明确409。37新增/46关联83不同检查已有过（86执行85成功/1历史券库存夹具失败定向修正），聚合器前缀断言失败/v2纠正保留。双实际数据各60ASGI/13自然邮件/10自然券单抽、107表全部列行cold和新Runtime本地SQL恢复、4完整用户视图相等。晚加双档各3ASGI/10离线邮件，409/实际AP_ITEM501均107表回滚及cold准入。合计126新ASGI（122正常200/2预期409/2明确501），0手工发券币/原版输入/现用保存变化。当前四来源已关闭，使用明确历史QA时钟；其他邮件附件/收藏/原版画面/新EXE及完整游戏交付仍ACTIVE未完成。9Python Ruff及晚改2文件Ruff/差异检查过；只上传记录回执，无文件SHA/远程文件回读/下载校验/下载恢复，旧历史保持。

[阶段范围](docs/mail-campaign-delivery-2026-12-14.md) · [验证摘要](validation/mail-campaign-delivery-20261214.json)。

[源码历史增量](history/source-updates-090431a.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 即时理智邮件及历史领取来源

邮件即时理智9已实装食物已接0055：逐项社区数值匹配具体导入物品，非原服务端代码或官方表恢复量。领取直接恢复、不入库存/实例，独立附件来源和恢复事件双向准入；普通附件领取也登记来源，删除来源不能降为旧领取。旧版已领只回填旧结果未知标记，保留原理智、库存及时间，不猜过去恢复量或补发。保留未来理智恢复锚点，管理端显示新恢复量和旧结果未明；通用非邮件AP_ITEM明确501，不能继续误库存。42新增/83关联125不同检查分批有过，126成功执行；12不同Python有当前Ruff证据，Node语法/差异检查过。双实际档各9食物/27ASGI（21正常200/5明确501/1账号404），108表全部列行cold及新Runtime本地SQL恢复、9完整用户视图相等。每档15旧已领仅标未知；首验收脚本缺Context导入在2成功HTTP后失败，v2复制保存继承结果，52新HTTP续完，没有重放成功发奖。另双档各2事务/0HTTP验证通用来源拒绝和108表回滚，不重跑54HTTP。消息是本地QA，不是官方自然历史投递；3未实装/未知AP_ITEM不开放，AP_SUPPLY期限、收藏及非邮件来源仍未接。邮件极高理智上限未有官方依据，不把手动999门槛推广；20亿为既有内部边界。原版画面/新EXE/所有模式及完整成熟交付仍ACTIVE未完成；只上传回执，不文件SHA/远程文件回读/下载校验/下载恢复，旧历史保持。

[阶段范围](docs/mail-instant-ap-2026-12-14.md) · [验证摘要](validation/mail-instant-ap-20261214.json)。

[源码历史增量](history/source-updates-7ce80de.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 收藏邮件与持久领取来源

收藏邮件0056独立信封/领取拥有来源与双向事件、原版collectionId及两列表读取已接。删除/到期保留收藏，读取不补奖；92静态目录/43当前可领附件定义引用已核，不称逐封原版验收。仅Persona十封已证盖戳来源自动关联；已有真实投递/领取只补收藏，动态ID/短文案为明示本地策略，静态GM重发是本地调试。42新/125关联167不同已有通过，195执行167成功28历史Host准备失败；只补28失败与1新保护29过，旧125未重跑。12Python Ruff/Node语法/diff通过。双实际每档18ASGI/110表全列行cold和新Runtime本地SQL恢复/3完整用户视图相同，各旧10收藏无补奖、新两封GM代表只领一次。v1脚本18成功请求后错误要求归档新登录绑定不变而失败；v2复制现场继承18成功HTTP，首档0新HTTP、次档18新HTTP续完；按精确登录列核实际绑定，其他旧行保持。完整收藏历史/生日、限时药/其他特殊附件、原版画面/新EXE及所有模式的完整交付仍未完。沿既有REA恢复变换核7个消费者4724字节并读枚举默认值0/1/2，无新原版输入或全逆向声称。仅上传回执，无文件SHA/远程文件回读/下载校验或下载恢复，旧历史保持，完整目标ACTIVE。

[阶段范围](docs/mail-collection-2026-12-14.md) · [验证摘要](validation/mail-collection-20261214.json)。

[源码历史增量](history/source-updates-8fe4acf.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 具体邮件药品来源与活动用药回拨

邮件限时药继续：双实际58种全部hasTs=true/43药品信封，10项2025/26新春食品逐项社区期限与具体原版目录引用、两官方公告范围/7天信封已绑定。分钟末秒为明示本地编码，计划时刻取匹配展示配置，不冒称原服捕获。新增可选mail_supply_sources编译，尚未启用药品邮件领取或自然新春投递，原4公告/43收藏可领能力保持，邮件药仍501。活动用药已修早于领取的新消耗和回拨未来恢复锚点，旧成功重试不再扣药。35新/6关联41不同已有通过，42执行41成功1测试错误读取error.code失败；只补该1项，5不同Python Ruff证据。双实际各5 ASGI/110表完整本地cold和新Runtime恢复/完整新QA视图；旧代码各2探针事务复现并全部回滚，所有旧原始行保持。沿既有REA恢复变换读7方法4184字节，药品仓库>=与通用IsValid>不同，不由通用谓词改药品到期秒。下一独立邮件药品实例/守恒/耗用/过期与具体投递；原版/新EXE及完整交付仍未完成。仅上传回执，无文件SHA/远程文件回读/下载验证或下载恢复，旧历史保持，完整目标ACTIVE。

[阶段范围](docs/mail-supply-sources-and-clock-2026-12-14.md) · [验证摘要](validation/mail-supply-sources-20261214.json)。

[源码历史增量](history/source-updates-1feb13d.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 邮件限时药及危机追加信息

0057邮件限时药接十封2025/26新春自然投递、独立实例/领取/使用/过期守恒、同物品跨来源同步及静态收藏。14公告来源23槽、92收藏目录53可领能力；旧来源/旧未知领取资源保持。212邮件检查保持，新增追加来源30不同过，合计242不同/247执行245成功2历史夹具失败。原实际第二档缺S3时全量同步和用药503的反例/失败保存保持；现严格追加S2/S3/S5完整信息，核心GameData和旧战斗/领奖绑定不改，进入新季才提升账号绑定；缺改已用来源写库前拒绝。首档42请求继承、第二档16继承加33新共49，总91请求；同一历史时刻同步/info/用药200及完整delta、两111表完整本地恢复/第二档4视图过，无重复领取或重玩旧关。24Python Ruff/差异检查过。追加来源是第三方固定配置，沿既有REA消费者合同，不称官方捕获或新原版验收。原版/新EXE、完整危机战斗/任务/商店与其余全部模式和稳定性交付仍未完成，旧EXE0042。仅上传回执，无文件SHA、远程文件回读、下载验证或下载恢复；完整目标ACTIVE。

[阶段范围](docs/crisis-additive-information-2026-12-14.md) · [验证摘要](validation/mail-supplies-and-crisis-sources-20261214.json)。

[源码历史增量](history/source-updates-b414224.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 新赛季符文任务与结算事件

新赛季规则：修S2临时图同一组符文引用顺序不同被误拒，重复/缺失/错误集合仍拒绝。沿既有REA变换四默认方法2832字节和明确静态字面量，核S2累计地块/干员事件及S5覆盖最终地块计数。新增counter codec v3，旧v1/v2回执解释保持；S5缺最终快照不得按零完成，整次结算回滚。三季15图完整规则准入11到14，不等于14图原版游玩；S3专用事件源未明，仍拒绝开战。51新/46受影响共97不同检查一次通过、5Python Ruff/差异检查过。实际18请求含首图5继承/13新，三个已结算QA会话、完整delta/重试、111表本地cold/新Runtime恢复与4视图过。初次验收工具误比较不同传输revision而退出；继承成功首图，不重复开战或结算，失败现场保持。日志为自有构造、零符文，非原版自然通关；旧242和未受影响游戏未重跑。原版/新EXE、S3事件/完整任务商店及其余全部模式与成熟交付仍未完成，源码0057不变。仅上传回执，无文件SHA/远程文件回读/下载验证或下载恢复，完整目标ACTIVE。

[阶段范围](docs/crisis-added-season-rules-2026-12-14.md) · [验证摘要](validation/crisis-added-season-rules-20261217.json)。

[源码历史增量](history/source-updates-7f3e9d8.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 第三季危机事件与封存计数

第三季危机合约事件：沿原APK BSON8443效果模板与既有REA Execute/Logger，核lrmm最大半径达标触发、lrboom风暴特定击杀、lrchld终局位移达标三项累计日志。新增counter codec v4，只接实际条件组合，严格SIMPLE/实体/整数；旧v1/v2/v3解释和回执保持。44新/87受影响共131不同检查全部过，5Python Ruff/差异检查过。新S3实际后台代表仅1战斗/8ASGI、三评语/完整delta/重试、3拒绝全111表回滚、cold与新本地SQL Runtime恢复。新增三季15图规则准入14到15，不等于15图原版游玩；构造日志、零符文、0新原版输入。首次取得逻辑包只是本地研究资料，不上传官方资源；格式误判/404及旧失败均保留。源码schema0057不变，旧EXE0042_squad_templates尚未包含本批；完整商店/原版与全部成熟目标仍未完成。只记录上传回执，无文件SHA/远程文件回读/下载验证或下载恢复；完整目标ACTIVE。

[阶段范围](docs/crisis-third-season-events-2026-12-17.md) · [验证摘要](validation/crisis-third-season-events-20261217.json)。

[源码历史增量](history/source-updates-bfd274a.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 危机商店供给时间修复

修复普通永久商品供给前可被直接请求提前扣币发货：原版七默认方法5972字节中，RefreshPlayerData使用正数未来itemSupplyTime设置首购限时标记，现服务端增加409拒绝。精确供给秒、-1/0既有值、赛季窗口和旧成功收据保持；时间回拨拒新意图为明示本地策略。单项旧行为200扣2币/发2材料的真实失败保留，修复后7新/2相关9不同检查和2Python Ruff/差异检查通过。PRTS S2/S3/S5三个固定修订各22商品、66项引用匹配实际93031版本；只是研究事实，运行目录/goodId/rarity/常设时序尚未完成。参考OpenBachelor商店实际空，旧EX目录只有S4，不复制或重命名冒充其他季。未重跑上一131检查或原版游玩；0新原版/Android/管理输入、REA进程、EXE、文件SHA或下载校验。源码schema0057不变，旧EXE0042未含本批；完整商店、原版及全部成熟目标仍未完成。仅实际上传回执，无远程文件回读/下载验证/下载恢复，完整目标ACTIVE。

[阶段范围](docs/crisis-shop-supply-sources-2026-12-17.md) · [验证摘要](validation/crisis-shop-supply-time-20261217.json)。

[源码历史增量](history/source-updates-b5e1cd0.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 危机商店追加供给与旧购买兼容

新增显式商店来源追加、严格旧目录证明、旧账本保留和成功新交易原子升级，新常设商品逐项引入时刻与备份配置前序兼容；离线准备仅写项目内新文件，不覆盖或自动激活。53新/3相关56不同检查和9Python Ruff通过，45旧批次读取现存结果，未重跑已过游戏。实际V077独立候选49常设/四季各22特设，第五季3新商品交易、18ASGI含2继承/16新，111表旧行/回执、完整delta、冷Runtime/新目录本地SQL恢复通过。赏金经S4/S5任务各2400，资格为QA种子。三季66项特设由固定PRTS资料编译；SKU/排序/颜色映射为明示本地策略，非官方SKU捕获。S2/S3和S4最初23828秒早于已知基线，实际旧季409全回滚，不冒称历史全商店完成。三处工具假设失败保留，继承成功请求未重复领奖购买；旧会话传输只核旧行保留，3新回执冷重放已验。0新原版/Android/管理输入、REA进程、EXE、文件SHA或下载校验；源码0057，旧EXE0042。完整危机、其他模式、基建社交和成熟交付仍未完成，完整目标ACTIVE。仅实际上传回执，不做下载恢复。

[阶段范围](docs/crisis-shop-additive-supply-2026-12-18.md) · [验证摘要](validation/crisis-shop-additive-supply-20261218.json)。

[源码历史增量](history/source-updates-903ca21.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 有据历史商店与首季特设供给

新增严格历史供给来源及首季22特设，原valid_from不改，历史从1700553600开放，已知时段后旧商品/价格/库存/分档和原购买绑定保持。五个当时主页面与官方11-24转入公告逐项匹配12/39/42/44/47常设；候选五季各22特设/49常设/4阶梯。SKU/排序/颜色/赛季显示为明示本地策略，非官方后端捕获。28新/3相关31不同检查均有通过，32执行31成功/1历史夹具系统时间误认；仅补失败和新增/关联，8Python Ruff过。实际V077隔离保存26ASGI/6新购买，S1/S2各2400币经实际任务发放，资格为QA种子；完整delta/三拒绝全111表回滚/6回执冷重放/历史首次账本及本地SQL恢复过，全部旧行及原S5账本保持。三个资料解析失败保留后按真实语法续完，无重复下载或原版关卡。0新Android/管理输入、REA进程、EXE、文件SHA或下载校验；源码0057、旧EXE0042，原版及全部成熟目标未完。仅实际上传回执，不做远程文件回读、下载校验或下载恢复，完整目标ACTIVE。

[阶段范围](docs/crisis-historical-shop-supply-2026-12-18.md) · [验证摘要](validation/crisis-historical-shop-supply-20261218.json)。

[源码历史增量](history/source-updates-71cd0bf.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 助战发布与本地候选列表

新增两真实原版助战发布/候选路由，拥有权、三槽稀有度、技能/模组/形态、social同步和冷恢复；0058加两列及独立刷新表，旧0057及较早已支持版本加列迁移，坏档只读拒绝。37新/2关联39不同检查具通过证据，44执行43成功1历史请求/返回夹具断言失败，9Python Ruff过；原版实际序列化器整数布尔/时间转换器和JSON别名已核，首版拒绝0/1的问题已纠正，旧阴性解释撤回。实际V077三个新QA用初始已有干员，20ASGI/14正常200与6预期拒绝全112表回滚，完整delta/三冷收据重放/原111表旧列业务行与回执、训练/模组/编队/币/库存保持，112表cold/新目录本地SQL恢复及完整视图过。全配置槽位开放、60秒主动冷却和候选排序为明示本地策略；好友申请/虚拟好友/接待室未完成，危机助战开战仍501，原版自然消费/新EXE/全部成熟目标未完。0新Android/管理输入、REA进程、文件SHA或下载校验；源码0058、旧EXE0042。仅实际上传回执，不做远程文件回读、下载校验或下载恢复，完整目标ACTIVE。

[阶段范围](docs/friend-assist-contract-2026-12-18.md) · [验证摘要](validation/friend-assist-discovery-20261218.json)。

[源码历史增量](history/source-updates-6b36cab.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 助战候选授权与不可变来源

0059新增实际返回助战槽位的账号/登录授权、拥有来源和不可变培养/技能/模组/形态/公开资料；缓存重试不续期，新登录不继承，成长保留旧版本，撤下/替换原子撤销且失败跨账号回滚，启动/恢复先只读预检。27新9关联36不同检查具通过证据，59执行36成功23历史时钟缺陷失败；纠正认证真实时钟与游戏时钟混用，保留原认证与未来测试夹具，6Python Ruff过。实际V077独立副本16ASGI/13正常200与3预期拒绝，全113表拒绝回滚、旧112表原行/收据及源副本保持、完整delta、版本/会话/到期/撤销/缓存、113表cold与新目录本地SQL副本及完整视图过，QA仅新发布者手设等级1至2，不称自然养成或原版验收。30游戏分钟/每登录1024份/64KiB与前置全槽/60秒刷新/排序均为明示本地策略，危机借入战斗仍501；32方法/16244字节静态研究仍缺具体危机等级/日志/快照/结算，基建社交/其他模式/当前发行/全部成熟目标未完。0新Android/管理输入、REA进程、文件SHA或下载校验；源码0059、旧EXE0042。仅实际上传回执，不做远程文件回读、下载校验或下载恢复，完整目标ACTIVE。

[阶段范围](docs/assist-offer-authority-2026-12-18.md) · [验证摘要](validation/assist-offer-authority-20261218.json)。

[源码历史增量](history/source-updates-802d9fa.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 危机助战战斗、结算与历史快照

已发助战候选的会话选择、不可变原练度快照、原版数组长度临时ID、危机开战/日志/结算/战绩和冷恢复已接。持有效借用快照才允许13人日志，普通代理仍12；借入者不污染自有阵容/模组资格，提供者后续撤销/删除不破坏历史。34新捕获+14新危机+15关联63不同检查具通过，75执行64成功11历史夹具/断言失败，13Python Ruff过。实际V077同一候选15HTTP含9继承6新：11正常200、3全113表预期回滚和1保留400夹具失败；12自有E0Lv1加1非好友E2Lv80/技能7/M3、第四先锋评语、删提供者后结算、完整delta、冷重放/战绩及新本地SQL副本过。源113表完全不变，候选40旧QA日历/revision、24绑定升级、37空季逐字段核，其余业务/旧收据保持；不称旧行全部逐字相同。诊断Runtime启动原被误记只读，已更正；缺终局计数和派生日历断言两失败保留，没有放宽业务规则或重发成功奖励。REA实际危机入口、开战选择、数组长度/空位、日志/SharedCharData及官方新版原练度依据已核，未完整逆向。具体符文资格/原版自然流程、其他模式、基建社交、全活动与当前发行仍未完成；源码0059、旧EXE0042。0新原版/Android/管理输入、新EXE、文件SHA、下载校验或下载恢复；仅记录实际上传回执，完整目标ACTIVE。

[阶段范围](docs/crisis-assist-transactions-2026-12-18.md) · [验证摘要](validation/crisis-assisted-battles-20261218.json)。

[源码历史增量](history/source-updates-226a0e1.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 普通玩家编队助战与代理保存保护

普通玩家编队助战已接TR-5/PASS准入、已发候选选择、原练度独立快照及数组长度临时ID。具体关卡排除/必须自有/首次限制豁免、开战/普通与演习结算、失败回滚/重试/重登恢复、冷预检及代理保存保护已接；职业排除模组v2计入借入职业但任务进度只给自有干员，旧v1保持。22新增及22关联44不同检查具通过，45执行/1保留测试错误URL失败；8Python Ruff及晚改2文件有通过证据。实际V077同一候选15HTTP含5继承10新、10正常200及5预期拒绝全113表回滚；普通/演习两会话、3自有加非好友E2Lv80/M3、12槽带空位、删提供者后结算、防重/完整delta/cold/新本地SQL副本通过。原113表旧行/收据保持；解锁/前章/练度/AP为QA种子，战报人工构造，不称原版游玩或全部关卡验收。准备缺目录、演习零行错误断言等失败保留，没有重发成功请求或修改产品迁就断言。REA Guide12跳表绑定TR-5、普通借入不可存代理及选定消费者依据已核，非完整逆向，当前无新REA或Android采集。助战信用次日领取/日周任务/好友请求/信用商店未接，不在战斗直接加信用；全部模式、基建社交、活动和成熟交付仍未完成。源码0059不加DDL，旧12-06 EXE0042未更新。0新原版/Android/管理输入、新EXE、文件SHA或下载校验；只记录实际上传回执，完整目标ACTIVE。

[阶段范围](docs/ordinary-assist-transactions-2026-12-18.md) · [验证摘要](validation/ordinary-assisted-battles-20261218.json)。

[源码历史增量](history/source-updates-8df567d.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 普通助战信用来源与次日手动领取

新增0060四来源表、普通成功助战的独立UID/编队快照、每日借用30/被借用20、次日原版领取路由及防重/并发。不在战斗直接发信用；演习、失败和危机不冒充普通成功来源，原练度、删除/复用数字账号ID及历史恢复不转移旧奖励。首次溢出余额保留与后续04:00截断、最大日期边界、时间回退和写库前预检已接；迁移只建当前基线不补造旧奖励。31新增和4关联35不同检查有通过证据，52执行35成功17历史失败；12Python Ruff及晚改2文件过。14源码遗漏session_binding、1演习QA未注册、2编队/冷夹具掉落准备失败已定向修复，失败现场保持。实际V077 main_01-03一新后台会话、16HTTP/11正常200/5预期全117表回滚，30/20各一次、完整delta/cold/新本地SQL副本通过。源保存及旧113表行/收据保持（版本戳除外），资格/练度/AP和历史QA时钟为明确准备，战报人工编写，不是原版游玩。首选main_01-02缺掉落来源在0请求/0新账号阶段停止，沿同一候选选实际有目录关卡，没有重发已过请求。原版路由由既有REA静态消费者字面量绑定，不称完整逆向；first非零与提醒邮件、宿舍氛围、信用商店/日周任务仍未完成。原版/新EXE及全部模式、基建/社交、活动和完整成熟目标未完成。旧12-06 EXE0042保持，当前源码0060未部署现用存档。0Android/管理输入、文件SHA、下载校验或远程文件回读，只有实际上传回执，完整目标ACTIVE。

[阶段范围](docs/social-credit-2026-12-18.md) · [验证摘要](validation/support-credit-20261218.json)。

[源码历史增量](history/source-updates-0d40758.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 信用商店每日供给与原版交易接口

新增0061三来源表、25普通商品组合/18合同档、原版信用列表/购买路由及每日10格。CN04:00刷新、未购合同保留、实际支付累计和次日合同资格、标准干员获得/重复信物已接。防重/并发/UID隔离、时间回退、只读冷预检及备份目录绑定/恢复候选信用预检已接。来源为匹配GameData与记录的社区修订，选品/SKU/折扣分布为明确本地策略，不称官方随机供给或完整REA。50新增/4关联54不同检查有通过，90执行54成功36历史夹具失败保留；14不同Python Ruff过。35新角色语音目录缺漏及1余额不足400/409误期望已定向纠正；首次Ruff缺括号亦保留，未放宽产品规则。实际V077独立存档18HTTP/12正常200/5预期409/1注入503，三天讯使保留/嘉维尔资格、普通发货、六次全120表回滚、完整delta/cold重放/新本地SQL副本通过；旧117表行/收据（版本戳除外）及源底稿保持。600信用/新角色和历史时钟为QA，不是原版游玩；备份检查只覆盖元数据和候选业务拒绝，不称完整备份文件验收。18混合请求样本P95约77.6ms，不称达到普通API全目标。slotItem非空/原版画面、新EXE、助战日周任务、first非零/提醒邮件、氛围、完整基建社交及其他模式和成熟交付仍未完成。旧12-06 EXE0042保持，源码0061未部署现用保存。0Android/管理输入、文件SHA或下载校验，只有实际上传回执，目标ACTIVE。

[阶段范围](docs/social-shop-2026-12-18.md) · [验证摘要](validation/social-shop-20261218.json)。

[源码历史增量](history/source-updates-bc8423f.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 日周任务日历与事件计数（领取未完成）

新增0062三来源表及匹配V077的25任务组/728周期任务/12日历/26奖励组严格编译。按CN04:00与周一刷新，独立来源接信用购买/收取、强化、公招完成、普通成功通关/击杀及已冻结好友助战。旧计数明确本地基线冻结，不追补历史积分；坏来源、身份和时间回退拒绝，旧池增量删除保留数据库历史。53新增/3关联共56不同检查有通过，57成功执行包含一次受产品守卫修复影响的跨日复验。1历史收集错误及1自动重建坏分配产品反例已定向纠正保留；14不同Python Ruff通过。实际V077隔离存档两批共17HTTP，通关/好友日周各1、击杀2、强化/购买/30信用次日领取及公招仅领取计数通过。预期501及注入503保持全123表，成功delta/cold/新本地SQL副本、旧业务行/收据及源底稿保持。好友关系、资格、练度、资源、历史时钟和人工战报为QA，不是原版游玩；非好友和其他模式资格没有推广。积分领取/分档发奖、非零奖励字典语义、首领/基建等来源、原版/新EXE及完整目标未完成。已修正全功能表，REA并未完整逆向，旧12-06/schema0042 EXE和现用保存保持。0Android/管理输入、文件SHA或下载校验；本次只记录实际上传回执，不冒称远程恢复通过，目标ACTIVE。

[阶段范围](docs/periodic-mission-counters-2026-12-19.md) · [验证摘要](validation/periodic-mission-counters-20261219.json)。

[源码历史增量](history/source-updates-d210b0d.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 日周积分领取与独立分档兑换

新增0063三来源表、日周任务单领/批领、独立分档兑换和未消费积分守恒。绑定UID/目录/周期/计数事件/前置领取与审计，旧claimed计数不追补未知积分。按targetRewardsId逐档扣点发物，药品独立实例/期限/使用/到期及候选恢复预检已接，不伪装活动或邮件来源。36新/4关联40不同检查有通过，50成功执行；2无效请求400/422误期望、1导入排序诊断和两次EOF格式拒绝均保留且修正。15Python Ruff过，SDK/跨账号、换会话/并发、防重、混合及批领故障全回滚、坏来源/缺表、0062加法迁移和重启通过。实际V077两新QA账号44HTTP/38正常200/6预期拒绝全126表回滚、61任务及日10/周13档、完整delta/cold/新本地SQL副本过。旧123表行和收据（版本戳除外）及源数据库行保持。5强化为实际业务API，其余计数含未实现自然来源的明确QA种子。两份药品独立实例总发2/用1/过期1；按CN游戏周+14天明确本地期限模型，不称周一凌晨原版边界已证明。三次Runtime.sync均值344.5到106.3ms，读取内复用分配后视图等于原交易响应，126表保持；不是全局API P95/内存达标。非零1的原版消费、全部自然来源、首领/基建/其他模式及完整游戏、专用管理页/新EXE未完成。只研究既有明文索引及公开历史封装，未做新保护代码解码、Android或管理输入。旧12-06/schema0042 EXE及现用保存保持；源码0063，全部新增仅项目内，0文件SHA或下载校验，目标ACTIVE。

[阶段范围](docs/periodic-mission-rewards-2026-12-19.md) · [验证摘要](validation/periodic-mission-rewards-20261219.json)。

[源码历史增量](history/source-updates-790d813.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 永久任务批领与见习独立组奖励

新增0064独立GUIDE组奖励及永久MAIN/SUB/GUIDE和已支持RETRO批领，日周原来源保持。严格72任务/8组及32明确模板目标，父组/关卡门槛、分配和部分养成/编队/公招/信用来源；未知自然来源不伪造。单领/批领不隐式领取组奖励，独立UID/数据/成员/父组/正常干员获得事件与快照，跨登录/并发防重、同步/回滚/冷预检及恢复候选保护。39新/7关联46不同检查具有通过证据，56成功执行和2历史夹具错误保留，17Python Ruff过。实际V077同一候选26HTTP/22正常200/4预期拒绝全127表保持，8组72任务及德克萨斯正常获得一次、2主线1支线、cold/新本地SQL副本过。原第二组响应遗漏guide_20候选关卡进度已保留；补mutation后候选任务归并及新回归，从第三组续20请求，无重发前两组奖励。不称原26请求全部delta过；后续正常增量一致。原126表旧业务行/收据（版本戳除外）及源底稿保持，另账号续验范围保持。任务进度和关卡资格为明确QA种子，不称全部自然来源或原版游玩；GUIDE编队布尔投影/形态资格及原版证据未完。只读既有明文元数据与已接受GameData，无新保护代码解码、Android/管理输入。旧12-06/schema0042 EXE和现用保存保持，新源码0064尚未打包；全基建社交/高级玩法/活动及成熟目标ACTIVE。所有新增仅项目内，0文件SHA和下载/下载恢复验收，只记录实际上传回执。

[阶段范围](docs/permanent-mission-groups-2026-12-19.md) · [验证摘要](validation/permanent-mission-groups-20261219.json)。

[源码历史增量](history/source-updates-080d731.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 永久干员状态与助战/信赖自然来源

新增永久干员状态来源目录，实际V077共80条SUB（70拥有干员/6精英/3已完成专精等级/1升级状态）与GUIDE共享。HasChar明确星级/职业/阶段等级筛选、技能/专精完成等级、潜能0到1起点换算、信赖查表百分比、有效自有助战非空槽位。启动验证前置和引用，Runtime/单领/批领/同步/冷恢复已接；未知专精操作次数不从现有等级伪造，形态职业完整资格未推断。23新增/6关联29不同检查一次通过，10Python Ruff过，2初始导入排序诊断纠正。实际V077同一新隔离候选14HTTP全200/127表，两个原版升级API、助战发布和一个main_01-05普通本地后台会话结算，5目标自然来源及完整delta过。目标sub_7/sub_21/sub_23/guide_11/guide_12不预置计数；资源/开局干员/关卡、main_1..5历史领取及首GUIDE组仍为明确QA前置，不称完整自然或原版游玩。信赖156经一次结算加6到162/10%，冷启动/新本地SQL副本、旧127表旧行和收据/另账号及原底稿保持。schema0064无新表/迁移，原版移除助战后的进度保留、形态职业及专精生产者/全部自然来源未完成。源码未部署现用保存，12-06/schema0042旧EXE保持；全基建社交/各高级模式/活动及新发行/最终验收和完整目标ACTIVE。全部新增仅项目内，0Android/管理输入、保护代码解码、文件SHA或下载/下载恢复验收，只记实际上传回执。

[阶段范围](docs/permanent-roster-missions-2026-12-19.md) · [验证摘要](validation/permanent-roster-missions-20261219.json)。

[源码历史增量](history/source-updates-7e0fd03.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 训练室标准训练与管理

新增0065标准训练独立房间/计划、四building协议、匹配材料/时长、单并发及学员锁定。无协助者离线完成、专精升一级和GUIDE实际完成次数、增量/幂等/并发/账号隔离、冷预检和恢复候选保护已接。管理干员页新增训练记录与有原因/审计的本地准备入口，到期管理视图只读；全干员GM不能覆盖活动计划。44新增/4关联48不同检查具通过证据，53成功执行、1历史布尔篡改未落盘夹具失败保留；14Python Ruff及JS语法过。实际V077同一隔离候选129表，394干员2775段定义核对；13HTTP/9正常200/4预期409全表回滚，一次28800秒训练离线完成、完成事件1次。运行中/完成后cold及新本地SQL副本、旧127表业务行/收据（版本戳/QA时钟除外）、另账号和源底稿保持，另2管理只读检查不改129表。首次目录审计在0账号/0HTTP遇1角色9段时间0/材料null，逐项列未支持，未核其开放状态；沿同一候选续验，无默认值或成功请求重放。房间、E2技能7、材料及时间推进均明确QA；不是自然建造或原版游玩。协助Buff/心情、形态、自然建造/电力、原版数字状态/页面视觉及新EXE未完。源码未部署现用保存，12-06/schema0042旧EXE保持；全部高级模式/活动/基建社交和最终验收及完整目标ACTIVE。全部新增仅项目内，无Android/浏览器/被阻止页面输入、保护代码解码、文件SHA或下载/下载恢复验收，只记实际上传回执。

[阶段范围](docs/building-training-2026-12-19.md) · [验证摘要](validation/building-training-standard-20261220.json)。

[源码历史增量](history/source-updates-0c6ac13.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 训练房间状态、角色位置与历史回执修正

修正训练室已建房间state由0到2，协助者为进驻位置0、学员为位置1。明文DTO/枚举名称与两个公开实现推翻原候选字段；三项新检查先复现真实产品反例，不能把上一批自身假设检查当原版验收。仅对明确绑定/已知旧形状的历史响应转换这两处投影，旧回执、请求身份、费用、训练计划、时间和事件保持；未知形状503、不同请求409。20新增/44受字段合同改变影响的训练检查共64不同具通过证据，65成功执行、3旧产品失败保留；5Python Ruff过，1导入排序纠正。实际V077新隔离候选7HTTP/5正常200/1预期409/1预期501，两个旧回复仅投影改变；旧129表行、全部旧回执/材料/计划/完成事件和源保存保持。只新增3回执及本账号revision加3，另账号/其他行保持，cold及新本地SQL副本通过。没有新训练或战斗，没有重做旧正向业务。schema0065无迁移。自然建造另核36阶段时间全部0、429角色心情容量及控制舱位供32容量，但初始可用无人机/FUNCTIONAL统计待核。自然建造/电力、协助Buff/心情、完整基建、原版字段消费/页面视觉与新EXE仍未完成；12-06/schema0042发行和现用保存保持。全部新增仅项目内，无Android/管理浏览器或受保护解码、文件SHA及下载/下载恢复验收，只记录实际上传回执；完整目标ACTIVE。

[阶段范围](docs/building-construction-2026-12-20.md) · [验证摘要](validation/training-wire-contract-20261220.json)。

[源码历史增量](history/source-updates-92db729.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 基建建造费用、前置与电力数据层

新增严格建造目录、同清理类型已清理数量阶梯、材料与布局引用、阶段/实例前置、容量及当前等级绝对电力计算；接入导入/GameData/启动预检，坏目录在打开数据库前拒绝。走廊/电梯类别明确映射，缺解锁条目不补NONE；FUNCTIONAL和自动交通授权501，尚未接自然建造交易。当前44不同检查具通过证据、63成功执行，1旧过严期望撤回；5Python Ruff过。实际V077主23表、第二21表均编译51舱位/12房间/36阶段，主档94普通实例条件/2交通阶段/51价格通过。首次实际v1错误拒绝三个明确空楼层电梯，撤回假设并保留失败，新增守卫后v2过；不按几何替空ID指定楼层。实际审计0DB打开/HTTP/原版输入；schema0065无迁移，旧保存/12-06 schema0042 EXE保持。自然清理/建造/升级、初始无人机余额/连通/FUNCTIONAL统计、协助心情/生产贸易、全部高级模式和最终交付未完成。仅项目内，无受保护解码、文件SHA或下载/下载恢复验收；实际上传回执不冒称远程恢复通过，完整目标ACTIVE。

[阶段范围](docs/building-construction-catalog-2026-12-20.md) · [验证摘要](validation/construction-catalog-20261220.json)。

[源码历史增量](history/source-updates-74d5409.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 基建房间版本与领域交易

新增0066基建账户/清理基线/追加房间版本、材料/无人机/电力/楼层与已知前置、即时建造/逐级升级/完成确认、标准无进驻恢复、管理只读和冷/恢复预检。32不同新增检查具通过证据，32成功执行、1遗漏0065快速迁移分支的产品失败修复和1管理未建会话夹具失败均保留；8Python Ruff过。实际V077同一新候选129到132表，15次领域入口含10正常建造升级、2预期电力/无人机拒绝、1QA缺前置拒绝及2重放；10库存delta通过。首次缺贸易站的计划补制造/贸易链后沿同一候选续行，没有重复成功建造。首次重登重放回复等于原回复，但额外sync混入全表检查导致失败；具体变表未捕获不补造原因，使用既有重登token隔离重放后全表保持。11版本/1完成确认/2管理HTTP，cold和新本地SQL副本132表一致；旧129表行（版本戳和明确QA时钟除外）与原底稿保持。45清理槽/216无人机/控制5/材料和调时均显式QA，不称自然初始化或最大容量。原版建造路由/节点、清理连通、FUNCTIONAL及旧专精接续未完；游戏HTTP/原版输入0。旧schema0042 EXE及现用保存保持，无受保护解码、文件SHA或下载/下载恢复验收，仅实际上传回执；完整目标ACTIVE。

[阶段范围](docs/building-construction-transactions-2026-12-20.md) · [验证摘要](validation/building-construction-transactions-20261220.json)。

[源码历史增量](history/source-updates-11daa54.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 训练室与不可变建造版本联结

训练室已明确联结不可变房间版本，专精开始时冻结等级/版本/时间段；升级保留旧任务、材料和回执，旧独立准备路径不自动转换。77不同Pytest有当前通过证据（10新/64受影响旧训练/3构建），另1已完成三段保存续验过，不把它写成原JUnit绿；11历史夹具/过期断言失败及1宽泛异常误过撤回保持，7Python Ruff过。实际V077同一新候选132表，3房间建造升级/2预期占用拒绝，12正常训练HTTP及1隔离重放、2管理HTTP。三段28800/57600/86400秒由QA调时完成、各绑定不同房间版本，联结事件1/完成事件3，旧任务/回执和cold/新本地SQL副本132表保持；旧132表行仅明确QA时钟例外，源底稿不变。38槽/200容量只为排除三种_P清理类型的QA选择，不代表官方初始/最大容量/开放证明；前置房间/E2技能7/材料均QA。schema0066不变，原版建造路由/完整节点投影/自然初始化/清理连通/FUNCTIONAL、协助心情和全目标仍未完。原版输入0，无新EXE、受保护解码、文件SHA或下载/下载恢复验收，只记录上传回执，完整目标ACTIVE。

[阶段范围](docs/building-wire-training-bridge-2026-12-20.md) · [验证摘要](validation/training-building-bridge-20261220.json)。

[源码历史增量](history/source-updates-a38f3ce.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 基建原版URL与空房间同步

三条建造/升级/完成原版URL与building/sync接原子领域交易；全量/增量补明确版本化基建的已清理舱位、未进驻空房间和标准无人机。等级容量/库存上限/招聘基础速度来自匹配表，不造订单/产物/满心情；旧训练与回执保持。63不同检查有通过证据（29新/32受共同同步改变影响的构建/2目录启动）、63成功执行，5共有夹具缺贸易前置的早期失败保留，仅补5失败，11Python Ruff过。实际V077新候选132表7HTTP含4正常/2预期409/1重放，新增两房间版本，材料/无人机精确、所有成功delta、cold/新本地SQL副本132表与完整视图一致；原132表旧行仅全局fixed_at一列QA时钟例外，源底稿不变。38槽/200容量/控制5/材料和361秒推进为QA，非自然初始化或开放证明。schema0066无新迁移，原版字段/页面、工人心情/生产贸易/清理连通与自然初始化及全部目标未完；原版输入/新训练/战斗0，无新EXE、受保护解码、文件SHA或下载/下载恢复验收，仅实际上传回执，完整目标ACTIVE。

[阶段范围](docs/building-native-wire-2026-12-20.md) · [验证摘要](validation/native-building-wire-20261220.json)。

[源码历史增量](history/source-updates-7562f53.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 清理来源、连通与原版清理接口

新增0067追加清理来源表、cleanRoomSlot、版本化方向连通与楼层/价格校验、扣料扣无人机后返还provideLabor和增加容量；仅零费用/时长/电力/进驻的交通建立自动版本，宿舍/活动室另付真实建造费用。清理序号+已有房间版本高水位处理同秒交错，旧基线/版本/训练/回执不改写。97不同检查有通过证据（34新/63因共有回放和迁移变化受影响的基建）、97成功执行，21夹具/过期断言失败及定向纠正保留，10Python Ruff过。实际V077新候选132到133表、13后台HTTP含9正常（6清理/3建造）/2预期409/1活动室域501/1隔离重放；六清理/三自动电梯/七总房间版本，材料和无人机精确，余额20/容量50，所有成功delta与cold/新本地SQL副本133表/完整视图保持。旧132表原行仅版本戳例外，源SQL原行不变，控制5/初始32余额/材料为QA且未调时。几何模型与原版图消费未验、FUNCTIONAL/自然初始化/活动室域/家具、工人心情生产与全目标未完。撤回确指当前250，搜索与打开快照250/235冲突，按冻结表及具体账号状态处理。原版输入/新战斗专精0，无新EXE、受保护解码、文件SHA或下载/下载恢复验收，只据上传回执，完整目标ACTIVE。

[阶段范围](docs/building-clearing-2026-12-20.md) · [验证摘要](validation/building-clearing-20261220.json)。

[源码历史增量](history/source-updates-70b5097.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 控制中枢功能设施统计与升级

新增明确FUNCTIONAL设施聚合v1，八类普通设施逐实例按导入等级/数量统计，排除控制中枢、走廊、电梯、活动室；未知新增类型/类别仍501。新升级版本冻结成员/排除规则，旧基线/房间/清理/训练/回执不改写，无新迁移。27不同相关检查有通过证据（24新控制模块/3相关或调整守卫），27成功执行、5Python最终Ruff过。首次选择器未执行、Ruff折行及审计时钟表名断言失败保留，后者在全部37请求结束后只续最终核对，没有重复升级。实际V077新候选133表37后台请求（31正常/5预期409/1隔离重放），控制2/3/4/5分别5/6/8/10合格设施，11当前房间/35历史版本。全部材料/无人机和delta精确，cold/新本地SQL副本133表及完整用户视图相同；旧133表原行仅明确QA时钟fixed_at例外，源SQL不变。38槽、前置房间、200无人机、材料和调时均为QA，社区交叉兼容规则不称官方函数体证明。自然初始化/初始余额、活动室/默认家具、工人生产贸易/心情、全部高级模式与完整目标未完。原版输入/新训练战斗0，无新EXE、受保护解码、文件SHA或下载/下载恢复验收，只记实际上传回执，完整目标ACTIVE。

[阶段范围](docs/building-control-upgrades-2026-12-20.md) · [验证摘要](validation/building-control-upgrades-20261220.json)。

[源码历史增量](history/source-updates-ec128cc.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 宿舍逐舱位初始配套

新增匹配宿舍初始配套目录、每舱位首次建造入库、显式跟踪高水位/发放事件及新版本规则冻结，家具和扣料/无人机/版本同事务，重试/并发不重发，未知目录501，坏来源或引用冷预检拒绝。旧基线/房间/清理/训练/回执不改写、不自动补偿旧宿舍，无新表/迁移，schema0067保持。32不同检查有通过证据（27新/5受共有回放影响的基建），32成功执行，7Python最终Ruff过；首批11奖励方法错误产品反例/1缺前置夹具失败及两格式诊断保留，仅补失败和新边界。实际V077新候选133表8后台请求含5正常（四宿舍/一次升级）/2预期409/1隔离重放；四舱位各12件共48件、1跟踪/4发放事件、7房间版本。费用与delta精确，cold/新本地SQL副本133表/完整视图相同，全部旧行及源SQL保持，无时钟例外或推进。38槽/控制5/发电3/200无人机/材料为QA；账号一次理解撤回，按每舱位首次，未泛化活动室/会客室。默认布局/舒适度和自然初始余额/清理集合未实现，完整生产心情、全部高级模式、新EXE和最终验收未完。原版输入/新训练战斗0，无受保护解码、文件SHA或下载/下载恢复验收，只据实际上传回执，完整目标ACTIVE。

[阶段范围](docs/building-initial-furniture-2026-12-20.md) · [验证摘要](validation/building-initial-furniture-20261220.json)。

[源码历史增量](history/source-updates-94397aa.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 普通宿舍物件布置与氛围

新增普通宿舍默认物件布局、changeDiySolution、跨房间占用、重复与套件氛围及等级上限，接全量增量和管理只读。0068追加DIY父版本/房间版本高水位/来源事件，旧房间不自动摆放，费用/家具/默认布局同事务，重试/并发不超占，坏启动或恢复候选拒绝，升级不改写旧布局。57不同检查具通过证据（49新/8共有受影响），57成功执行，12Python Ruff过；1恢复测试文字期望失败保留，具体拒绝已正确发生，仅修匹配并补该选择器。实际V077新候选133到134表、13后台请求含9正常/1预期409/1背景501/1DTO422/1隔离重放及3管理HTTP；四间各12件750氛围、最终7DIY版本/事件和7房间版本，占用释放复用、升级保留、费用及delta精确。cold/新本地SQL副本134表和完整视图相同，旧行除版本戳均保持，源SQL保持、无时钟推进。38槽/控制5/发电3/200无人机/材料为QA；壁纸地板/完整碰撞/自然初始化、生产心情、全部高级模式、原版消费和新EXE及最终验收未完，完整目标ACTIVE。原版输入/新战斗训练0，无受保护解码、文件SHA或下载/下载恢复验收，仅记录实际上传响应。

[阶段范围](docs/building-diy-2026-12-20.md) · [验证摘要](validation/building-diy-20261220.json)。

[源码历史增量](history/source-updates-6e6eb06.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 基建进驻与心情输入目录

新增严格进驻输入目录，按干员上限/房间等级人数、技能组及阶段等级取最新解锁再过滤房间，记录心情参数并接导入/GameData/启动预检；不把efficiency或说明当通用效果，不推自然初始心情。36不同检查通过（35新/1可选启动相关）、36成功执行及4Python Ruff过；初版误拒104明确空技能组反例和1排序诊断保留，已纠正。实际V077编译429干员/755技能/858组/921条件、全部干员最高阶段查询；新副本核364持有实例/48普通当前房间容量，3交通排除。134表全部原行、cold及新本地SQL副本保持，源SQL不变，无新表或迁移，schema0068保持。输入目录不等于实际进驻、755技能效果或心情结算已接；自然初始化、生产贸易离线、壁纸地板、所有高级模式、原版和新EXE/最终验收仍未完，完整目标ACTIVE。0HTTP/原版输入/新战斗训练，无受保护解码、文件SHA或下载/下载恢复验收，仅记录实际上传响应。

[阶段范围](docs/building-staff-2026-12-20.md) · [验证摘要](validation/building-staff-inputs-20261220.json)。

[源码历史增量](history/source-updates-5d1d698.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 基建进驻位置领域事务

新增0069位置版本/父版本/房间高水位/当次资格，跨房间自动清除原占位、训练释放及运行锁、升级容量保护、全量增量位置与管理只读；旧legacy和心情不自动采用，原版普通assignChar待AP/心情接齐后开放。43不同检查有通过证据（39新/4共有受影响）、43成功执行及9Python Ruff过；62夹具前置失败和1恢复漏预检真实反例保留并已纠正，仅补未过项。实际V077新候选134到135表，12领域调用含8正常/2预期409/1预期404/1隔离重放，另3管理HTTP；4位置版本含1训练释放、7房间版本。三人跨房间/闲置训练往返、升级保留、费用及全部delta/cold/新本地SQL副本135表和完整视图一致，旧行除版本戳均保持，源SQL保持、无时钟推进。38槽/前置房间/三干员/材料/200无人机为QA；0游戏HTTP/Android输入，训练分配往返两次但无新专精任务或战斗。心情/Buff/自然初始化/生产贸易、全部高级模式、原版/新EXE及最终验收仍未完，完整目标ACTIVE。无受保护解码、文件SHA或下载/下载恢复验收，仅记录实际上传响应。

[阶段范围](docs/building-staff-positions-2026-12-20.md) · [验证摘要](validation/building-staff-positions-20261220.json)。

[源码历史增量](history/source-updates-3e6275d.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 基建基础心情轨迹

新增0070基础心情轨迹、精确分数余额/父版本/输入高水位/资格/设施状态，先旧条件结算后冻结变化，事务/同步/冷启动和恢复预检、管理只读已接；不默认填余额，新增干员0和新设施停工为明示本地准备策略。84不同检查有通过证据（39数学/40持久化新项/5受影响共有），84成功执行和11Python Ruff过。1收集错误/4排序/2检查失败及1真实数据准备假设失败保留纠正，只补未过和新项；全干员预设推断撤回，实际新QA账号4人。实际V077新候选135到136表、4人明确600万AP/3人移动工作停工/6AP版本，10 Runtime调用（8事务含2预期409、1同步、1缓存重放）及3管理HTTP。190/-95/0闭式结果、delta/全库拒绝回滚/缓存无写/cold及新本地SQL副本136表和完整视图一致；旧行除版本戳/候选QA时钟120秒保持，源SQL完全保持。0游戏HTTP/Android输入/新战斗专精；稀疏普通事务149至202ms、同步约106ms未证明最终性能，观察存储/延迟规模待优化。普通原版进驻/技能/生产贸易/自然初始化、新EXE/所有高级模式和最终验收仍未完成，完整目标ACTIVE。无受保护解码、文件SHA、远程文件回读或下载/下载恢复验收，仅记录实际上传回执。

[阶段范围](docs/building-morale-2026-12-21.md) · [验证摘要](validation/building-morale-20261221.json)。

[源码历史增量](history/source-updates-42d710f.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 基建心情观察规模修复

新增0071独立心情观察记录，同步不再每次追加完整轨迹与事件，输入变化才保存旧结算端点及新条件；旧0070历史保持，迁移只复制已验最后端点，声明后缺失/损坏拒绝而不补写。72不同检查有通过证据（27新/40持久化受影响/5共有），72成功执行及7Python Ruff过。1新疲劳夹具错误假定CONTROL容量2被产品按数据1正确拒绝，明确新夹具2槽后仅补失败项；2排序修正保留，39数学不重跑。同V077/4人64观察前后：AP轨迹6到70改始终6，另1观察行810字节；旧轨迹JSON10010字节不变，SQL591到1221改589恒定。首/末8次中位111.290/223.775ms改103.203/102.700ms，64样本nearest-rank P95 225.898改111.366ms；仅Runtime隔离测量，不是完整原版API门槛。实际136到137表迁移旧行除戳保持；新SQL副本续1次两人中枢分配/120秒观察/缓存/409，6场景调用另2冷与新本地SQL副本验证同步及3管理HTTP。旧6AP版本保留，仅输入切换追加到8；-90闭式余额/完整delta/拒绝全137表回滚/缓存无写/cold及新本地SQL副本全137表与用户视图一致，测量源/原始源保持。普通原版进驻/技能/生产贸易/自然初始化、新EXE和完整目标未完，ACTIVE；0游戏HTTP/Android/新战斗专精。无受保护解码、文件SHA、远程文件回读或下载/下载恢复验收，仅实际上传回执。

[阶段范围](docs/building-morale-observation-2026-12-21.md) · [验证摘要](validation/building-morale-observation-20261221.json)。

[源码历史增量](history/source-updates-afd3960.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 普通进驻与明确心情协议

普通assignChar按房间分流、实际进驻目录最大人数及房间等级校验，保留训练事务和training-assign旧收据；无明确AP的普通房间501。已有轨迹账号投影全部持有干员AP/位置/速率/气泡和装备外观，不补初值、不移植旧ts/workTime。管理准备API带登录/CSRF/审计，GM前结AP后冻名单/资格，账号参数加SQLite int64边界。86不同检查有通过证据（39新/40持久化/3观察/4建造训练）、87成功执行/8Python Ruff过；一次有效路径因后加边界复核。4失败（1目录属性名app构造错误、1旧会话收据应补记账号断言、2全干员夹具缺基建定义）保留修正，仅补失败/新项；39数学不重跑。实际V077新候选仍137表、5人明确600万AP、五人宿舍60秒/一人发电30秒，16 ASGI HTTP含10游戏6管理、12正常及4预期401/403/404/409。另2冷/新本地SQL副本验证同步，新增4AP/2进驻版本及1准备审计；190/-100闭式余额/全delta/全137表拒绝回滚/缓存无写/cold及新本地SQL副本137表与完整视图一致。旧行除候选时钟90秒保持，源SQL保持；0Android/原版画面/新战斗专精。private别名来自公共参考而非索引属性证明，访问外观跟随装备和floor/round为明示兼容策略；原版消费/信赖生产/技能/生产贸易/自然初始化/新EXE及完整目标未完，ACTIVE。前版111ms性能数字不推广到本批；无受保护解码、文件SHA或下载验收，仅记录实际上传回执。

[阶段范围](docs/building-morale-wire-2026-12-21.md) · [验证摘要](validation/building-native-morale-20261221.json)。

[源码历史增量](history/source-updates-c821cc0.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 制造站配方与队列计算核心

制造站版本配方目录、GameData/Runtime准入、历史断面解锁、精确生产/容量/原料预留退还/领取变化和规范分数已接。46不同检查（43核心3加载）具有通过证据，46成功/2夹具失败及修正保留，6Python Ruff过，初始15风格错误修正。当前V07714配方/4免费10原料，28份纯计算制造收取及14半份往返；8双芯片实际1秒，历史高后低14解锁/仅1级2解锁。实际数据检查0Runtime/SQLite/HTTP/Android，不称玩家生产可玩。resize剩余份数、未领取产物先处理再switch为内部安全契约，非原版请求结论。schema0071保持，队列持久化/同事务扣发/原版制造接口、全部技能/贸易/自然初始化/新EXE及最终目标仍未完成，ACTIVE。未重跑已过且未受影响旧项；无受保护解码、文件SHA或下载验收，只记录实际上传回执，旧历史和保存保持。

[阶段范围](docs/building-manufacture-core-2026-12-21.md) · [验证摘要](validation/building-manufacture-core-20261221.json)。

[源码历史增量](history/source-updates-0324695.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 制造与心情联合时钟

新增制造/心情基础联合时钟，按精确疲劳/满仓/计划完成边界推进，停工即不继续扣AP，多厂/宿舍/中枢减免和分段一致性已验；启用/暂停映射必须明确，不猜自然工作状态。20不同新检查全过、20成功0失败/2Python Ruff过；旧46/39/86未重跑。实际V07714配方/28份及14停工/14分段纯计算通过，0Runtime/SQL/HTTP/Android。旧APv1游标未采用联合时钟，禁止先独立观察再补生产，需要有版本的联合观察来源、同事务原料/产物、防重及冷恢复预检。schema0071保持，队列存档/原版制造接口/全部技能/贸易/自然初始化/新EXE及全部最终目标仍未完成，ACTIVE。资料中的停工心情和改数量参考为历史社区规则，不冒称当前原版函数证明。无受保护解码、文件SHA或下载验收，只记录实际上传回执。

[阶段范围](docs/building-manufacture-clock-2026-12-21.md) · [验证摘要](validation/building-manufacture-clock-20261221.json)。

[源码历史增量](history/source-updates-1aacbf4.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 制造与心情联合领域存档

联合存档0072：旧v1历史/hash保持，明确ADOPT和队列/AP同观察、原料预留/退款/领取同事务、输入边界/有界观察及启动恢复预检已接。97不同检查（30新40受影响旧AP27受影响旧观察）全过/97成功0测试失败、10Python Ruff过；2实际辅助脚本缺导入失败保留，v3完成。V077仍137表、只加nullable production，14领域事务含10正常4预期DomainError，12芯片2免费产物/10AP版本，满仓和完成后AP闭式、全库拒绝回滚/空领取无写、cold及新本地SQL副本137表和联合AP/队列/库存视图一致，源SQL保持。明确QA4人600万AP/设施/原料、候选全局时钟6017秒，非自然来源。0HTTP/Android；联合账号原版房间暂明确501，不能空投影掩盖库存；制造路由/新请求收据/全量增量尚未验，不称原版可玩或完整user恢复。全部技能/贸易/自然初始化/新EXE及完整目标未完ACTIVE，旧EXE0042保持，无受保护解码、文件SHA或下载验收。

[阶段范围](docs/building-manufacture-persistence-2026-12-21.md) · [验证摘要](validation/building-manufacture-save-20261221.json)。

[源码历史增量](history/source-updates-bb5084d.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 制造房间与原版URL接线

制造房间联合501已解除；13字段、排产/收取原版URL、账号收据、CLEAR取消退料及管理采用登录/CSRF/审计已接，纠正display.baseBuff。38不同检查（34新4受影响）通过/38成功、1审计夹具错误保留修正，8Python Ruff过。冻结V077明确设施/原料/AP的两厂两人QA，24进程内ASGI含18前缀6继续、18正常6预期拒绝，6收据/10AP版本/1审计；无中间全量收取delta、跨登录重试无写、拒绝全137表回滚、cold和新本地SQL副本137表及完整user具证据。v1遗漏重登录后全量初始化导致仅两登录字段影子差异，失败SQL保留、新副本只续6请求，未重跑排产/收取。时间/补货等明确兼容策略的原版消费未验；0Android、无人机加速/全部技能/贸易/自然初始化/新EXE和完整目标未完ACTIVE，schema0072及旧EXE0042保持。用户功能总结已纠正旧501表述；只提交自有源码/测试/文档，上传回执不冒称下载恢复；无文件SHA/下载验收/受保护解码。

[阶段范围](docs/building-manufacture-wire-2026-12-21.md) · [验证摘要](validation/building-manufacture-wire-20261221.json)。

[源码历史增量](history/source-updates-6853036.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 制造无人机加速与来源账本

制造无人机accelerateSolution及与联合AP版本一一绑定的扣款事件/房间清理切点重放已接，schema0072/137表不变。按基础工点加速，产物留厂后独立收取，瞬时不推进时钟或额外扣AP；队列/原料/无人机/收据同事务。44不同检查（41新3相关）通过/44成功，3自编夹具失败保留修正，8Python Ruff过；同刻升级/清理夹两次扣款、缺失/重复/金额/时间/切点坏档拒绝、并发/跨登录/全库回滚有据。V07714配方新加速纯计算、两配方30 ASGI含9业务/14全量/2收据/5预期拒绝；4扣款/51架消耗和360秒恢复1架，cold及新本地SQL副本137表完整user一致，源SQL保持。实际v1缺shutil在Runtime/HTTP前失败，保留后v2新副本通过；旧行比较在执行前纠正为列和真实行Counter。slotId/roomSlotId单选、过量/不足拒绝是明示兼容边界，原版未验。0Android/受保护解码/文件SHA/下载验收，全部技能/贸易/自然初始化/新EXE及完整目标未完ACTIVE。

[阶段范围](docs/building-manufacture-acceleration-2026-12-21.md) · [验证摘要](validation/building-manufacture-acceleration-20261221.json)。

[源码历史增量](history/source-updates-4966491.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 普通贸易目录与精确订单核心

贸易基础目录与纯核心：匹配阶段/唯一物品引用和4普通订单，等级概率/门槛、开始时选定/切策略保留当前单、精确进度/满单停工/不存空闲、交付quote/删除/单笔基础无人机及规范身份编码已接。GameData准入和Runtime只读目录接入，普通价格/时间/权重来自独立PRTS版本化基础规则，不冒称官方函数恢复；明确选择流不称自然随机供给。38不同检查（37新1受影响）全过/38成功0失败，5Python Ruff过；冻结V077四等级策略组合覆盖4规则及新加速计算，现有137表与源SQL全保持。0玩家领域事务/HTTP/Android；玩家队列/随机来源/贸易制造AP联合时钟、实际库存/无人机扣款及协议尚未接，不是可玩贸易闭环。schema0072/旧EXE0042保持，全技能/特殊订单/O_COMPOUND/自然初始化/原版和完整目标未完ACTIVE，无受保护解码/文件SHA/下载验收。

[阶段范围](docs/building-trade-2026-12-21.md) · [验证摘要](validation/building-trade-core-20261221.json)。

[源码历史增量](history/source-updates-0c582a2.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 贸易制造与心情联合时钟

每站独立可重放本地选择来源与贸易/制造/AP联合纯时钟已接，标准库游戏序列结构编码不pickle，开始新单才前移，反复观察/分段不重抽。共享涣散/制造满仓结束/贸易完成满单/停工AP边界，旧v2辅助抽取保持。56不同检查（35新21相关）通过/56成功、1宿舍夹具错状态保留修正，5Python Ruff过。V077两策略各7天和五段一致，4人6室明确QA、控制AP=实际阈值100+1；10准备调用后所有预估137表无写、旧v2冷启一致，源/失败SQL及更早core旧行保持。v1控制AP1低于真实阈值，首事件预期失败；其10准备调用/SQL保留，v2不同账号/新副本用101验证新因果场景。0HTTP/Android，随机机制为本地策略而非官方恢复；贸易玩家存档/库存无人机事务/原版接口未接。schema0072/旧EXE0042保持，全部技能/特殊单/自然初始化/原版和完整目标未完ACTIVE，无受保护解码/文件SHA/下载验收。

[阶段范围](docs/building-trade-clock-2026-12-21.md) · [验证摘要](validation/building-trade-clock-20261221.json)。

[源码历史增量](history/source-updates-fff16e9.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 贸易联合玩家存档与共享无人机事务

0073贸易/制造/AP联合玩家存档已接，外层嵌套旧制造状态、显式采用/逐站来源、观察与交付/删除/策略/批领/库存及共享无人机同事务。54不同检查（40新14相关）通过/57成功7历史失败、13Python Ruff；修复启动漏读贸易无人机及null/list定义探测逸出两根因，夹具失败保持。V077六室四人明确QA、两策略七天各10单，跨v2/v3无人机序列1/2/3、制造收取和贸易交易/回滚，137表cold及新本地SQL副本领域一致有据。实际v1库存上限错误预期409而既有400，保留现场后v2新副本只续验剩余步骤，未重跑前段交易，源/失败副本及祖先旧行保持。0HTTP/Android，原版贸易投影/路由/新加速收据和完整user未验；全部技能/特殊单/自然初始化/完整离线/新EXE与全部目标未完ACTIVE。本地策略不称官方算法恢复，旧EXE0042保持；仅上传自有源码/测试/文档与历史，无文件SHA或下载验收，不冒称远程恢复。

[阶段范围](docs/building-trade-persistence-2026-12-21.md) · [验证摘要](validation/building-trade-persistence-20261222.json)。

[源码历史增量](history/source-updates-205eb4a.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 贸易原版URL与版本化房间同步

五条贸易原版URL、十字段真实订单/next投影、账号范围收据/同键并发/跨登录防重及全量增量已接；v3房间501解除，制造ETA采用贸易联合边界。管理采用/逐站初始化有登录/CSRF/事务审计，非法批领入口明确409/404。45不同检查（36新9相关）通过/46成功3历史夹具失败、9Python Ruff通过。V077新隔离账号六室四人明确QA，32 ASGI含28游戏4管理、27正常200/5预期拒绝；两策略七天、无中间全量交付delta、三笔混合无人机/2审计/5缓存重试有据。拒绝全137表回滚、cold及新本地SQL副本137表完整user和收据一致，源/旧行保持。剩余工点/字符串枚举/停工speed0/普通tag/ack0为明示兼容策略，原版消费未验，不称官方所有语义已恢复。自然初始化/全部技能/特殊单/完整离线/新EXE和全部模式及最终目标未完ACTIVE，schema0073及旧EXE0042保持。0Android/受保护解码/文件SHA/下载验收；仅提交自有源码/测试/文档与历史，只据实际上传回执，不冒称远程恢复。

[阶段范围](docs/building-trade-wire-2026-12-22.md) · [验证摘要](validation/building-trade-wire-20261222.json)。

[源码历史增量](history/source-updates-666e4ae.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 新账号普通基建入口与首次心情来源

普通0-11门槛、自动一级中枢、首次成员AP、空制造及新贸易站自然来源已接，旧显式基线不改。修复交通设施误入心情、运行期来源孤儿、恢复漏预检和SQLite只读句柄未关闭四处问题。109不同检查（37新72相关旧）通过/111成功10历史失败、15Python Ruff通过。V077隔离42 ASGI（40正常200/409与404各1）、5清理3建造、4初始成员/32无人机、12小时制造至贸易交付、完整delta、138表cold/新本地SQL一致。普通0-11计数、建材和后获干员为明示QA前置，原版消费/自然主线未验；v1时钟表名末尾检查失败保留，v2只续验余下比对，未重跑HTTP。schema0074；全技能/特殊单/完整基建及全部高级模式、原版Golden/断网/两小时/性能/HarmonyOS和新EXE未完，旧EXE0042保持。0Android/受保护解码/文件SHA/下载验收，仅上传自有源码、测试、文档和历史；完整目标ACTIVE，不冒称原版或远程恢复通过。

[阶段范围](docs/building-initialization-2026-12-22.md) · [验证摘要](validation/building-initialization-20261222.json)。

[源码历史增量](history/source-updates-2a794a7.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 固定基建技能目录和精确组合层

新增固定基建技能目录和精确组合层，尚未接入玩家计时/存档，不能称技能已在游戏中生效。V077全755技能中216条固定规则整体支持、539条条件/特殊/训练加工等明确unsupported；429最高养成查询无重复活动ID。普通输出相加、配方过滤、带符号容量/心情、同类宿舍全体最高/自身独立和控制全局最高、疲劳临界规则有据。32不同新检查通过/32成功13历史夹具失败、5Python Ruff过；实际四人纯计算和现有138表/完整user保持。不把efficiency当执行器、不应用未知复合前缀，旧v1/v2/v3轨迹及schema0074不改。下一必须接新版本联合计时、来源与同步，再补其余技能；原版/新EXE/全部模式和最终成熟目标未完ACTIVE。0HTTP/Android/受保护解码/文件SHA或下载验收；仅上传自有源码/测试/记录和历史，不冒称原版或远程恢复通过。

[阶段范围](docs/building-skill-effects-2026-12-22.md) · [验证摘要](validation/building-fixed-skills-20261222.json)。

[源码历史增量](history/source-updates-1d23754.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 固定技能联合计时与保存接线

固定技能接入schema0075/v4的制造/贸易/心情联合时钟、显式采用、资格来源、共享无人机、事务重放、预检及全量/增量。旧v1-v3保存逐版保持，升级不自动启用技能或补心情。259不同检查（41新218相关旧）通过，276成功/2历史夹具失败保留；21文件先前Ruff及最终两个修改测试文件Ruff过，未重跑无关检查。V077隔离20 ASGI、六小时生产交付、3混合无人机、完整delta及全138表拒绝回滚/cold/新本地SQL一致，原源SQL和旧行保持；房间/养成/AP是明确QA前置。216/755为固定规则组合覆盖，539仍unsupported；发电/人力/会客速度缺消费者、正工作AP、训练协助与特殊规则仍未完。同刻订单顺序是本地兼容策略，0 Android/受保护解码，原版消费未验、新EXE未产出。全部模式及最终成熟交付目标未完ACTIVE。仅上传自有源码/测试/记录及历史，不计算文件SHA、不下载校验或恢复，不把上传当恢复通过。

[阶段范围](docs/building-skill-clock-2026-12-22.md) · [验证摘要](validation/building-skill-clock-20261222.json)。

[源码历史增量](history/source-updates-a34d091.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 发电站充能精确核心

新增发电站充能匹配输入与精确相位核心，显式Battery消费者才启用POWER_POLICY，尚未接玩家钱包/账本或原版字段。一个全局基础加各站有效加成、疲劳切换、满仓整架溢出/保留分数相位、零/负速度及与制造贸易/AP同钟已接。25新+3受影响旧不同检查通过，28成功/3历史夹具失败保留，5Python Ruff过。V077三等级/三人明确QA、两小时纯预测及三段一致/疲劳边界/满仓继续扣AP，138表和源SQL保持；v1错误调用Runtime.close在预测后失败，v2只续SQL/回执尾段，失败现场保持。依据匹配明文表及REA明文字段和PRTS独立规则，非受保护方法恢复。0075/v4默认来源及消费者拒绝保持，0 HTTP/Android。下一仍必须绑定现有建造/清理/加速账本及新版本轨迹，再接原版投影，不能把预测充能当玩家余额。539技能/其他消费者和全部玩法/原版/新EXE及最终成熟目标未完ACTIVE。仅上传自有源码/测试/记录/历史，无文件SHA、下载校验或下载恢复，不冒称原版或远程恢复通过。

[阶段范围](docs/building-power-charging-2026-12-22.md) · [验证摘要](validation/building-power-core-20261222.json)。

[源码历史增量](history/source-updates-96f5178.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 发电充能共享账本与事务内验证复用

0076/v5将发电精确充能接共享无人机余额、建造/清理/制造/贸易事件和原版URL/全量增量，保留旧轨迹且只显式采用。疲劳、满仓分数相位、同刻顺序、管理员CSRF/审计、启动与恢复准入、回滚和防重已接。事务内逐字段及关联查询快照复用、纯资格校验减少重复重放和复制，不省略启动完整验证。45新+41受影响旧不同检查通过，共86，117成功执行/5历史失败保留，26Python Ruff过。V077隔离24 ASGI、六小时制造贸易、三笔跨版本无人机、完整delta/全138表拒绝回滚/cold及新本地SQL一致有据，房间/养成/材料/AP为明确QA。优化后21业务/8旧路径及资格优化35检查通过，两轮各五读五新QA加速有完整user/余额/相位/SQL证据。末轮同步中位295.231ms/P95样本588.427ms，加速631.520ms/958.283ms；仅小样本，完整性能目标仍未达到。0 Android/新EXE，原版消费/全部技能539缺口和其他消费者、全部模式及最终成熟目标未完ACTIVE。仅上传自有源码/测试/文档/历史，无文件SHA、下载校验或下载恢复，不冒称原版或远程恢复通过。

[阶段范围](docs/building-power-ledger-2026-12-22.md) · [验证摘要](validation/building-power-ledger-20261223.json)。

[源码历史增量](history/source-updates-7d5a142.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 办公室额外公招槽位与联络规则

新增办公室严格匹配规则、精确联络积分纯核心，以及完成办公室2/3级开放第3/4公招槽位。Runtime全量/修改及原版公招URL联动，保持初始0-2门槛/既有标签结果/账号隔离，未初始化槽不提前改写。38新+3受影响旧不同检查通过，共41成功执行，7历史夹具失败保留，8Python Ruff过。V077隔离18 ASGI（16正常200/两预期409）、第四槽开始加急领取、2解锁事件、完整delta/138表拒绝回滚/cold及新本地SQL一致，全部旧行和源SQL保持且无时钟例外。房间/0-2/材料许可是明确QA，不称完整自然主线。三阶段联络上限均3和基础12小时另做纯数学核对，实际没有填满refreshCount。夹具误把初始四空标签行当无槽、SQL元组当列对象及强行启用非零建造，均纠正；不放宽既有501，撤回旧进行中建造预期，不冒称其通过。联络钱包/标签刷新事务、AP与技能消费者尚未接，v4/v5缺消费者拒绝保持；原版/新EXE、539技能/其他模式及最终成熟目标未完ACTIVE。0 Android，无文件SHA/下载校验或下载恢复，仅据实际上传回执。

[阶段范围](docs/building-hire-2026-12-23.md) · [验证摘要](validation/building-office-slots-20261223.json)。

[源码历史增量](history/source-updates-67d6ad1.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 办公室联络与心情联合纯时钟

新增办公室联络纯联合时钟，显式全部联络池/开关才启用；满次精确停工和AP、疲劳变速、无人员/关闭/未初始化、制造贸易发电共享边界与独立选择流已接。19新+44受影响旧不同检查通过，共63成功，5历史夹具失败保留，2Python Ruff过。V077三名不同明确资格QA，正常/先疲劳两场14小时纯预测及6+8分段一致、满次AP边界、138表和源SQL无写有据。5夹具错误为Boundary字段名两项、空slot误用None两项、默认AP10000误认1000一项，保留后仅补5失败及1新边界，首轮13已过不重跑。初始联络2/3和房间/AP为明确纯预测QA，0HTTP/Android，不是玩家余额/标签刷新或原版消费；schema0076/旧轨迹保持。旧v4/v5默认仍拒绝未绑定HIRE技能，玩家联络钱包/刷新扣次、新来源回放、全部539技能及其他模式/原版/新EXE和最终成熟目标未完ACTIVE。无文件SHA/下载校验或下载恢复，仅据实际上传回执。

[阶段范围](docs/building-hire-clock-2026-12-23.md) · [验证摘要](validation/building-office-clock-20261223.json)。

[源码历史增量](history/source-updates-93ee549.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 办公室联络保存与标签刷新事务

新增0077/v6办公室联络池保存、显式0次采用/联合首充能源、新房间来源初始化、疲劳/满次AP边界、原版/gacha/refreshTags本地标签结果及扣1次事件，跨登录幂等/并发/回滚和管理CSRF/审计。50新+73受影响旧不同检查有通过记录，共123，124成功执行/4历史检查失败保留，21Python Ruff过。V077隔离累计41 ASGI、虚拟48/54/60小时、升级开槽、新干员0AP、三笔旧/新无人机和制造领取/贸易交付、完整delta/138表拒绝回滚/cold及新本地SQL一致有据，旧行除候选时钟/版本戳保持，源SQL未改。匹配v1因重新登录后旧预期快照两处时间字段而失败；v2从该SQL续剩余16请求，不重复已完成的25请求，原失败保留。QA房间/养成/AP/材料/许可/主线门槛明确，0Android/新EXE，原版显示部分仍兼容策略；自然采用/全部539技能/其他消费者/全部模式及最终原版、性能、断网、两小时、HarmonyOS未完ACTIVE。无文件SHA/下载校验或下载恢复，仅据实际上传回执，不称官方标签概率或完整逆向。

[阶段范围](docs/building-hire-persistence-2026-12-23.md) · [验证摘要](validation/building-office-save-20261223.json)。

[源码历史增量](history/source-updates-9d024ce.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 普通新基建自动采用联合消费者

普通新基建在匹配技能/充能/办公室目录齐全时自动追加空联合来源，旧准备/旧自然基线和缺可选目录数据保持原契约；事务失败不吞错降级，无新表或迁移，0077保持。9新+6受影响旧不同检查通过，共15成功/5历史夹具失败保留，2Python Ruff过。V077隔离累计71 ASGI、15清理/7建造/2中枢升级、一次真实共享充能虚拟等待、12小时联络及刷新保留216000积分、自然公招首次AP上限一次发放、完整delta/拒绝及缓存138表不变/cold及新本地SQL一致；旧行除候选时钟保持，源SQL未改。v1误以为一级中枢有两个普通功能舱而停，v2从保留SQL依B1/B2/B3的中枢1/3/4及加工站/会客室前置续验，已过入口不重做。主线计数、准确材料及许可是QA，无GM基建/AP/采用；会客室仅建造前置，线索玩法未完成。0Android/新EXE，原版消费、539技能及其他消费者、全部模式和性能/断网/两小时/HarmonyOS及成熟交付未完ACTIVE。无文件SHA/下载校验或下载恢复，仅据实际上传回执。

[阶段范围](docs/building-natural-consumers-2026-12-23.md) · [验证摘要](validation/building-natural-consumers-20261223.json)。

[源码历史增量](history/source-updates-6fcb1bb.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 会客室不可变线索目录与来源校验

新增MeetingRules不可变目录、可选clue_data导入引用校验与Runtime开库前加载；类型展示号与记录number独立，冻结全部声明常量/阶段/舱位/信用/接收奖励及留言板字段，不生成默认库存或概率。45新+2受影响旧不同检查通过，共47成功/0失败，5Python Ruff过且不为保存日志重跑。V077同一a550f5e明文候选49条/7类型全部保留，42条独立number不按类型号误删，三阶段/slot_36核对；当前23表配置及138表/源SQL保持无写，未将候选注入Runtime能力或导入当前配置。REA既有明文确认11路由和请求字段，资料及官方候选仅本地，不上传。0HTTP/Android/新EXE，玩家库存/领取/赠送/生产未接，其他539技能/全部模式及原版、性能、断网、两小时、HarmonyOS和成熟交付未完ACTIVE。无文件SHA/下载比较或下载恢复验收，仅据实际上传回执。

[阶段范围](docs/building-meeting-2026-12-23.md) · [验证摘要](validation/building-meeting-catalog-20261223.json)。

[源码历史增量](history/source-updates-2a601d5.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 会客室显式版本数据来源

新增显式meeting_source.json版本绑定输入，基础data_hash/data_version精确匹配，来源ID/revision及完整clue_data不可变，基础已含线索表时拒绝补充覆盖，坏JSON/引用/版本在开库前拒绝；基础manifest/校验及0077保持。23新+2受影响旧不同检查通过，共25成功/0失败，3Python Ruff及晚改测试通过，不为回执重跑。V077新本地配置实际加载49条/7类型供Runtime和领域使用，四次直接sync读、cold和新本地SQL来源/规则/完整user一致，旧23表manifest/全部138表与原源SQL/配置保持。公开参考奖励接口无资格校验按请求数量给信用及库存混扫问题只作研究，不采用为项目规则。0ASGI/Android/新EXE，玩家库存/领取/赠送/生产尚未实现；539技能/其他消费者/全部模式和原版、性能、断网、两小时、HarmonyOS及成熟交付未完ACTIVE。无文件SHA/下载比较或下载恢复验收，仅据实际上传回执。

[阶段范围](docs/building-meeting-source-2026-12-23.md) · [验证摘要](validation/building-meeting-source-20261223.json)。

[源码历史增量](history/source-updates-5bf5fc8.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 会客室线索实例与领取核心

新增明确来源的不可变线索实例及未上板库存纯核心，目录/来源/记录、整数uid/生产者快照、独立自有/接收/待领池、每日和搜索领取、容量保留、重复及整批赠送时间/过期保护已接。57新不同检查通过/57成功0失败、2Python Ruff过，无影响旧检查不重跑。V077全部49条/7类型均经明确QA来源待领→JSON读取→领取，42条独立number保留，满库及混合过期整批拒绝有据。0Runtime/SQL/HTTP/Android/新EXE；这是纯核心，未接玩家持久化或游戏路由，不生成随机池、每日资格或信用，上板/发送/生产/奖励及全部539技能/其他消费者/全部模式和原版、性能、断网、两小时、HarmonyOS及成熟交付未完ACTIVE。无文件SHA/下载比较或下载恢复，只记录实际上传回执。

[阶段范围](docs/building-meeting-inventory-2026-12-23.md) · [验证摘要](validation/building-meeting-inventory-20261223.json)。

[源码历史增量](history/source-updates-a55670f.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 会客室账号来源与领取事务

新增0078线索来源/领取两表，账号/UID/目录/来源/房间/事件和序号绑定，接getClueBox/getDailyClue/receiveClueToStock、全量增量、跨登录幂等/并发及启动保护。53新+4受影响旧不同检查通过，共58成功执行/2历史失败保留，夹具注册修改后仅补1个受影响cold代表；11Python静态检查分批覆盖，F811修正单文件过。V077明确新QA账号/房间/5线索来源，12 ASGI（7正常200/3预期409/2预期422）、4领取含内部搜索、完整delta/只读箱无写/140表拒绝及失败回滚、cold和新本地SQL完整user/来源一致，旧138表除迁移版本戳保持，旧用户及源SQL未改。发现hex UID不兼容int，修复新区数字字符串分配及冲突重试；旧非数字UID不改号、线索身份兼容仍未完成并明确拒绝，不猜别名。准备来源留审计，不称自然每日/搜索/好友供给，信用、上板、到期完整生命周期/原版/新EXE及539技能/其他消费者/全部模式和性能、断网、两小时、HarmonyOS及成熟交付未完ACTIVE。无文件SHA/下载校验或下载恢复，只记录上传回执。

[阶段范围](docs/building-meeting-save-2026-12-23.md) · [验证摘要](validation/building-meeting-save-20261223.json)。

[源码历史增量](history/source-updates-8b7fba2.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 会客室手动线索板

新增0079连续线索板记录及已领取实例/房间/事件引用，接手动上板/取回、board和原库inUse同步，上板不出库/取回不发新线索，拒绝类型占用/未领/跨账号/过期并原子回滚。会客室显式幂等键保持账号范围，原生seqnum绑定当前会话，修复新登录重置后重放旧上板/每日领取；旧回执不改写。44新+6受影响旧不同检查通过，共50成功0失败、9Python Ruff分批/晚改复核过，无影响项不重跑。V077明确QA来源七类型/十库存实例、12 ASGI（8正常200/2预期409/1预期422/1预期404）、5其余类型内部填板、完整delta及删除/141表拒绝和失败回滚/cold及新本地SQL完整user一致；旧140表迁移除版本戳保持，旧user及原源SQL未改。0Android/新EXE，inUse和deleted原版消费未验；自然供给、自动选取、发送/交流/信用/到期完整生命周期、旧非数字UID、539技能/其他消费者/全部模式和性能、断网、两小时、HarmonyOS及成熟交付未完ACTIVE。无文件SHA/下载校验或下载恢复，仅实际上传回执。

[阶段范围](docs/building-meeting-board-2026-12-23.md) · [验证摘要](validation/building-meeting-board-20261223.json)。

[源码历史增量](history/source-updates-1cb2bba.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 会客室信息交流

新增0080信息交流及唯一领取保存，完整类型板消费后释放容量但保留全部来源/领取/上板历史，到期按匹配目录发起者奖只发一次。修复第二套已预先领取时错误拒绝，切点可相等而新板与消费实例仍唯一。41新+8受影响旧不同检查通过，50成功执行，1个实际边界失败修正及1个验证器数量假设失败均保留，8Python Ruff过。V077新本地副本22 ASGI（15正常200/5预期409/1预期422/1未实现501），两次七类型交流、消费14实例、各210信用；18来源/17领取及1未领来源保留。旧141表加法迁移除戳保持，143表拒绝和失败回滚、cold及新本地SQL完整user一致，其他账号及原源SQL未改。来源明确QA，0Android/新EXE。访客来源未接故计数明确501，参与者奖、交流/信用任务进度、自然供给、发送/自动上板、旧非数字UID及全部模式/性能/断网/两小时/HarmonyOS和成熟交付未完ACTIVE。无文件SHA/下载校验或下载恢复，仅保存实际上传回执。

[阶段范围](docs/building-meeting-exchange-2026-12-23.md) · [验证摘要](validation/building-meeting-exchange-20261223.json)。

[源码历史增量](history/source-updates-5af823f.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 会客室交流任务

真实已保存完整板交流开启事件接StartInfoShare任务，校验账号/当前时间/交流来源并保留GUIDE组、前置任务及关卡门槛；交流奖不混入限定信用商店的ReceiveSocialPoint次数/金额。12新+2受影响旧不同检查通过，14成功执行，3Python Ruff及晚改文件复核过。保留12夹具空奖励错误、5工具错误（缺seqnum及嵌套写锁）、1实际准备缺候选关卡来源409和1提取漏SUB假设失败，未放宽产品校验。V077 guide_53/guide_g_6/main_03-04、143表新本地副本，前置未满足不分配，明确QA准备前5组及具体候选关卡后12 ASGI（10正常200/2预期409）、第三次七类型交流计1、完整delta/防重/cold及原源SQL保持通过。schema0080未变，资格/来源明确QA，0Android/新EXE，真实访客/参与者、自然供给/发送/自动上板、旧非数字UID及全部模式/性能/断网/两小时/HarmonyOS和成熟交付未完ACTIVE。无文件SHA/下载校验或下载恢复，仅实际上传回执。

[阶段范围](docs/building-meeting-missions-2026-12-23.md) · [验证摘要](validation/building-meeting-missions-20261223.json)。

[源码历史增量](history/source-updates-67e5ba3.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 基建访问、参与信用与任务来源

新增0081本地真实好友基建快照和逐次访问保存，按匹配表发交流参与信用、每场永久去重，按已注明兼容规则每日十次/04时刷新；真实访客/最近来访/发起者名单、visitedUser及GUIDE/日周任务来源已接，信用商店不混记。删除账号后冻结来源、已领奖和额度保留且旧UID不重分配；真实关系/建造/交流源及事件绑定，坏历史拒绝启动。73新+6受影响旧不同检查通过，79成功执行；2实际方法调用失败及3删除准备夹具失败和修正保留，17Python静态检查分批覆盖。V077新本地副本10 ASGI（7正常200/3预期403、409、422）、3访问仅1次30、主人到期210及真实名单、2实际访问任务、完整delta、144表拒绝/失败回滚、cold/新本地SQL双账号一致，旧143表迁移除戳及原源SQL/线索来源保持。关系和房间明确QA，快照音乐/名片等兼容投影原版未验；0Android/新EXE。自然好友申请/列表、虚拟基建、自然线索/发送/自动上板、留言板周奖、旧非数字UID线索、539技能及其余模式、性能/断网/两小时/HarmonyOS和成熟交付未完ACTIVE。只提交自有源码/测试/文档，实际数据及凭据仅本地；无文件SHA、下载校验或下载恢复，仅记录实际上传回执。

[阶段范围](docs/building-visits-2026-12-23.md) · [验证摘要](validation/building-visits-20261223.json)。

[源码历史增量](history/source-updates-0fac8ff.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 正常本地好友入口与关系历史

新增0082正常本地好友11路由，搜索、申请、同意/拒绝、列表、备注、星标、删除及基建入口；助战可申请标记、通知和空列表提示确认已联动。独立申请/关系历史、既有本地关系初始事实、双账号事务、同目标14400秒冷却、接受时双边容量复查及删除后来源/UID保留。62新+4受影响旧共66不同当前检查通过；69执行68原始成功/1复合主键查询失败修正，2早期通过断言已撤回（无依据星标时间门槛、非空选择即确认提示），17Python静态检查分批覆盖、4导入/未用告警修正。V077新副本19 ASGI（16正常200/2预期403/1注入409）、正常搜索→申请→同意→访问→删除没有手工插好友，初始115/三级150、完整delta、146表回滚、cold/新本地SQL三账号一致；旧144表除戳保持，原源SQL未改；提示纠正后仅补三用户/cold/本地SQL投影，不重放旧19请求。房间明确QA、枚举/路由及部分名片投影据注明独立参考，0Android/新EXE。虚拟好友、完整名片装备/生日/蚀刻章/待领赠送、自然线索/发送/自动上板、留言板周奖、539技能和其余模式/性能/断网/两小时/HarmonyOS及成熟交付未完ACTIVE。无文件SHA、下载校验或下载恢复，只记录实际上传/分支/合并回执。

[阶段范围](docs/social-friends-2026-12-23.md) · [验证摘要](validation/social-friends-20261223.json)。

[源码历史增量](history/source-updates-9ab05e2.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 会客室好友线索字段纠正

撤回从干员groupId拼六项好友board的错误假设，按8097 Peer的HasCard/HasAllTypesOfClue/_ConvertClueTypeToNum及8120 GetFriendList回调明文声明，改为真实有效已上板线索type；空板不伪造填充。clueReceiveFromMe用type而非实例ID，可见未过期等待/接收库为具名本地策略，clueSendToMe同池计数，精确官方统计口径未验。4新1受影响旧不同检查通过、3Python静态覆盖、1未用导入修正；初次基础clueData读取KeyError保留并改读同版绑定sidecar。V077新副本5 ASGI全200/146表查询无写、RHINE2的type/number/展示号独立、PENGUIN3赠予类型、领取与cold及原源SQL保持通过。来源明确QA，schema0082不变，0Android/新EXE；手动自然赠送、发送/接收信用、退役、自然每日/搜索供给、自动赠送、虚拟好友、其他模式及全部验收仍未完ACTIVE。公开参考投递吞错/混库/无来源发信用不沿用。无文件SHA、文件回读、下载校验或下载恢复，仅记录实际上传与PR合并回执。

[阶段范围](docs/building-clue-gifts-2026-12-23.md) · [验证摘要](validation/meeting-peer-clues-20261223.json)。

[源码历史增量](history/source-updates-9414eae.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 手动线索赠送及信用事务

0083真实本地好友手动线索赠送/接收及GUIDE SendClue已实现：独立来源、双方会客室/好友切点、原实例退役、双方事务和信用、通知、接收独立库与每日永久排名收据，旧领取只计基线不补发；同秒切点防重复上板、消费或容量复活。42新13受影响旧共55不同检查通过，16Python分批静态覆盖，3初始导入告警已修。V077核心22 ASGI加guide_42补4共26，149表回滚，赠20/收15、10、5、0/次日15/有效期10天；三用户cold及新本地SQL、旧146表加3表及原源SQL保持。guide_g_5/main_02-08前4组和关卡明确QA，先前5发送不补算，只有第6合资格发送计1；收赠信用不冒充信用商店领取。原始自有线索及房间明确QA，不称每日/搜索正常供给；自动赠送/上板、回收/过期信用、留言板周奖、虚拟好友、完整名片、539技能、其他模式及完整验收仍未完ACTIVE。0Android/新EXE，旧EXE0042。此前9414eae已由PR #2合入main9412bf7；本次仅自有源、测试、文档和Git历史，无文件SHA、文件下载校验或下载恢复，仅记录真实上传及合并回执。

[阶段范围](docs/building-clue-gifts-2026-12-23.md) · [验证摘要](validation/clue-gift-transactions-20261226.json)。

[源码历史增量](history/source-updates-88b51b2.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 会客室快捷操作及持有字段纠正

快捷上板及快捷传递已接REA空请求/count和count+soptAdd响应合同，复用真实库存、上板、双向好友及独立转移/信用/任务事务。上板选有效临近到期项且保留既有槽；传递只用未上板自有重复项并保留一份、按持有类型及永久当日投递标记筛选，优先不同好友。撤回好友字段仅上板的无充分依据推断及2旧通过断言，已领取未消费持有类型及当日发送事实分开投影；prepared回退、最近收到窗口及并列顺序仍明确本地策略或未原版验证。25新4受影响旧共29不同检查通过、8Python静态覆盖，4测试导入告警已修。V077新副本26 ASGI（25正常200/1预期422），七类型上板/实际收到到期优先/两不同合资格好友各得一重复项及40信用，149表/schema0083不变，完整delta/防重、四用户cold/新本地SQL与原源SQL保持。房间和原线索仍QA，V077基本加成0.05/各级gatheringSpeed100不被现攻略覆盖，49记录不含抽选概率；正常每日/搜索生成及联合技能心情、回收/过期信用、留言板周奖、完整名片/虚拟好友、539技能、其他模式及完整验收仍未完ACTIVE。0Android/新EXE，旧EXE0042。无文件SHA、下载校验或下载恢复，仅记录真实上传回执。

[阶段范围](docs/building-meeting-shortcuts-2026-12-26.md) · [验证摘要](validation/meeting-shortcuts-20261226.json)。

[源码历史增量](history/source-updates-03f21c3.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 会客室采集联合时钟与v7上下文

新增会客室精确单份封顶、疲劳和离线分段联合消费者，与制造/贸易/充能/办公室共用时间边界。v7规范上下文绑定版本、房间、人员、养成和明确附加率/疲劳资格，拒绝篡改、缺字段、降级丢失；新房间未初始化，旧进度和来源不可丢弃或跨换班静默沿用。30时钟+39上下文新检查及9受影响旧共78不同检查最终通过，79成功/4历史夹具和测试代码失败保留并补验；9Python静态覆盖，本次1导入排序告警已修。V077一/三级纯预测显式QA附加率0及禁止疲劳工作，速度105/到期480000/7/单份7200000，精确分段/AP/idle/JSON/Runtime重启解析及149表和原源SQL无写通过。资格/AP/房间/无人机和附加率均QA，0HTTP/Android/新EXE，schema0083不变。玩家v7采用/保存、正常每日搜索发放及抽选、官方额外率/资格来源、回收过期/周奖、539技能/其他模式/完整原版/断网/两小时/性能/HarmonyOS和成熟交付仍未完ACTIVE；旧EXE0042保持。无文件SHA、下载校验或下载恢复，仅记录真实上传回执。

[阶段范围](docs/building-meeting-clock-2026-12-26.md) · [验证摘要](validation/meeting-clock-context-20261226.json)。

[源码历史增量](history/source-updates-002b29b.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 会客室采集显式持久采用与重放

0084会客室采集显式采用已持久化，绑定实际版本/房间/人员/养成及具名附加率/疲劳资格，采用时刻从0进度开始，旧AP与制造/贸易/办公室/无人机余额保留，重复采用不能重填。管理CSRF/来源审计、只读检查和启动迁移前的完整重放/版本声明校验已接。33新+6受影响旧共39不同逻辑检查通过、40成功执行；3旧模块收集失败由新文件误覆同名旧夹具/测试引起，原件已按HEAD字节恢复，新内容独立命名，早期检查有明确别名证据，未冒充旧测试通过；9Python静态覆盖/3导入告警已修。暂停仅留下完整0083副本，恢复时确认无进程/句柄、0QA账号/调用，沿原副本续且未重放业务。V0778 ASGI（6正常200/1预期403/1预期409）、一小时378000/单份7200000/精确AP、不发库存或信用，cold/新本地SQL完整user与149表一致，旧行除戳和明确QA时钟保留，原源SQL未改。房间/资格/AP/附加率均QA，0Android/新EXE；正常发放/抽选、自动房间初始化、换班养成重绑定、游戏投影/领取、539技能/其他模式和完整原版/断网/两小时/性能/HarmonyOS及成熟交付仍未完ACTIVE，旧EXE0042。备份服务因含文件SHA未执行且未去除产品校验；无文件SHA、下载校验或下载恢复，仅实际上传回执。

[阶段范围](docs/building-meeting-persistence-2026-12-26.md) · [验证摘要](validation/meeting-collection-save-20261226.json)。

[源码历史增量](history/source-updates-16e2139.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 会客室采集全量和增量投影

会客室采集已从0084保存投影到现有游戏全量/增量building字段：int进度、float速度和加成、时刻与物理工作状态，精确分数保留在保存，停止归零速度/显示加成，未采用账号保持原路径，不增造完成时间或发线索信用。REA明文确认字段类型，STOP/RUN常量、floor取整、相对加成及Unix秒仍标明兼容约定，未称原版已验。11新+5受影响旧共16不同检查全部通过，4Python静态0告警，含完整增量/防重/只读/封顶/暂停恢复/疲劳/零速/库存合并/冷启动。V0775 ASGI全200，运行0/105/0.05、一小时378000和原生编队操作后的完整增量/缓存重试、封顶7200000及停止零速，库存信用标记保持、cold/新本地SQL完整user及149表一致，原源SQL无改，0084未变。建号/房间/资格/AP/率/采用只是QA前置，编队仅运输本次增量，不复验旧编队业务；0Android/新EXE。正常生成/抽选/领取与信用、自动初始化/换班养成重绑定、539技能/其他模式及全部最终验收仍未完ACTIVE，旧EXE0042保持。无文件SHA、下载校验或下载恢复，仅记录实际上传回执。

[阶段范围](docs/building-meeting-wire-2026-12-26.md) · [验证摘要](validation/meeting-collection-wire-20261226.json)。

[源码历史增量](history/source-updates-d680307.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 会客室自有线索回收

新增0085/150表自有线索回收：永久消费绑定原始发放和领取、房间、账号、数据版本及三种游标，库存移除与匹配信用同一事务，防重复、容量和板/交流/赠送历史重放均接入。REA1694至1697确认两独立删除入口及clueId/增量声明；匹配V077信用5、自有测试表2，收到线索及未知过期奖励不套用；上板先取回为明确本地保护策略。36新+5关联共41不同检查最终通过，50执行41成功9历史失败保留；8测试响应/422预期错误已修，1旧0079夹具保留新版收赠事实，经HEAD只读证明也拒绝，已仅修夹具不削弱保护。11Python静态0告警。V07718 ASGI（11正常200、5预期409、422/400各1），两次各5信用、完整delta、防重、同秒容量、错账号/上板/溢出及命令后注入全150表回滚，0084旧行保持、cold/新本地SQL完整user及全部表一致，原源SQL无改。初始账号/房间/线索均显式QA，非正常生成；0Android/原版/新EXE。正常生成/领取/权重、接收过期/周奖、539技能/其他模式和所有成熟验收仍未完ACTIVE，旧EXE0042保持。无文件SHA、下载校验或下载恢复，仅实际上传回执。

[阶段范围](docs/building-meeting-recycle-2026-12-26.md) · [验证摘要](validation/meeting-own-recycle-20261226.json)。

[源码历史增量](history/source-updates-0ef04d9.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 加工站无干员材料合成

新增0086/151表无干员材料合成：匹配68配方、18条2星关卡条件及当前设施数量/等级，原料和龙门币与主产物同事务，永久收据绑定版本/账号/房间和进驻切点及完整结果。REA确认formulaId/times、单ItemBundle及附加结果；家具为独立furniId入口。无干员零心情和副产物，有干员明确未接，不忽略技能。78新+3关联共81不同检查通过，83执行81成功2历史夹具失败保留；12Python静态0告警，空材料类型漏验已复现并修正。V07768报价逐项匹配，四类各一批times2、19 ASGI、完整delta/缓存防重/低星/溢出及命令后全151表回滚、cold/新本地SQL和完整user一致，原0085旧行和源SQL保持。初实际v1仅一发电站，在配方6报价时正确拒绝，0HTTP；6/9明确需两发电站，v2补正确QA来源，不放宽规则。v6共享制造/贸易/办公室/充能/AP集成通过：加工提交10秒观察后与只读预测一致，不改旧不可变AP版本，重启和全表保持；v1缺powerData夹具失败和修正版保留。审计后仅重开既有V077档，0新增HTTP。账号/房间/材料/通关为明确QA，0原版/Android/新EXE。进驻加工、家具、任务来源、正常线索抽选及其他未完模式和成熟验收仍ACTIVE，旧EXE0042保持。无文件SHA、下载校验或下载恢复，只记录实际上传/合并回执。

[阶段范围](docs/building-workshop-2026-12-26.md) · [验证摘要](validation/workshop-materials-20261226.json)。

[源码历史增量](history/source-updates-f7f4936.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 加工站独立固定规则与处理核心

新增独立加工固定技能来源和逐次处理纯核心，保持旧全局216/539身份及v4-v7保存。V077105条中82固定可解析、23历史/环境/指定材料规则明确拒绝；全部68配方的2次纯QA计划/JSON票据和完整结果重放通过，11基建/39精英/2技巧/16芯片，既有完整user及151表不变。78新检查+1受影响旧冷恢复共79不同检查通过，79成功0失败，8Python静态0告警。精确相对概率、原始成本门槛/类别、解锁替换、成本/金币、加权副产物、总额与净额、逐次心情及完整内算重放已接；补足批次中途涣散保护，10000随机记录为本地资源限制，不声称官方批量规则或随机算法。完整重放只验内部一致性，所有者/事件真实性待后续事务绑定；玩家心情历史/钱包/收据/同步未接，有干员仍501。零成本/不足心情/过载及多成本组合不猜，schema0086不变。0新HTTP/Android/新EXE，无原版验收；家具/正常线索/其他技能/全模式和完整成熟目标保持ACTIVE，旧EXE0042不含近期源码。无文件SHA或下载校验，仅记录实际上传回执。

[阶段范围](docs/building-workshop-staffed-2026-12-26.md) · [验证摘要](validation/workshop-fixed-processing-20261226.json)。

[源码历史增量](history/source-updates-154372e.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 加工消费者v8持久采用及共同结算

新增加工消费者v8显式采用、持久输入及管理采用/只读API；绑定独立目录和全实例资格，外层轨迹/观察v8，旧v4-v7内部模式/策略及216/539技能身份保持。采用不重填AP/无人机/联络/采集；已支持固定加工技能不作为小时效果，未知条件拒绝，v8不能降级丢弃来源。39新+3关联旧共42不同检查通过，44执行42成功2历史夹具失败保留并纠正，15Python静态0告警。V077新本地副本10 ASGI（8正常200/1预期403/1预期409），明确QA房间/角色/AP和旧生产消费者，管理CSRF/审计一次/重复拒绝，原版URL进驻完整delta与缓存重试，虚拟60秒预测/提交context和frame精确一致，cold/新本地SQL完整user与151表一致，全部旧行除明确QA时钟保持，原源SQL未改。观察句柄24328消失后由现存终态passed和0活进程确认完成，未重跑10请求或补造退出码。0Android/新EXE，普通账号/旧档不自动采用；瞬时加工心情/钱包/收据及副产物事务未接，有干员加工仍501。schema0086/旧EXE0042保持，家具/正常线索/其他技能/全模式和完整成熟验收仍ACTIVE；无文件SHA或下载校验，只记录实际上传回执。

[阶段范围](docs/building-workshop-consumer-2026-12-26.md) · [验证摘要](validation/workshop-consumer-20261226.json)。

[源码历史增量](history/source-updates-1c1d98e.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 玩家有干员材料加工事务

接通固定技能/正成本/整批足额的有干员材料加工：原料金币总额、精确AP、主副产物、事件与加工/协议收据同事务。STAFFED收据双向绑定前后v8版本/事件、房间与进驻切点、养成及完整内部随机计划；重试/重启不重抽，旧UNSTAFFED及后续换班/成长切点保持。普通首次原版URL安排加工站，在已有技能来源和匹配目录时同请求追加v8采用，不重填AP，启动/读取/取下不自动采用。47新+3受影响旧共50不同检查通过，53执行51成功2历史坏档夹具外键拦截保留并修正，13Python静态0告警。V077新本地副本10 ASGI（8正常200/1缺料400/1注入409），四类各times2和故障同键重试共5成功加工；准确扣款/AP/主副产物/完整delta、缓存不重抽、缺料不抽、AP提交后全151表回滚、cold/新本地SQL完整user与151表一致有据。旧不可变来源/事件/收据和其他账号行保留，现QA账号钱包/游标/进度/协议行按操作改变，原源SQL未改；房间/角色/AP/通关/固定票据明确QA。0Android/新EXE，additional逐次顺序和无恢复recoverCost0属兼容范围；不足心情/零成本/过载、23特殊技能、家具/任务来源和其他模式及最终成熟验收仍ACTIVE。schema0086/旧EXE0042保持。没有文件SHA、下载校验或下载恢复，仅实际上传回执。

[阶段范围](docs/building-workshop-player-2026-12-26.md) · [验证摘要](validation/workshop-staffed-player-20261226.json)。

[源码历史增量](history/source-updates-5843cbb.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 家具分解与闲置库存

新增独立家具分解目录及原版URL：匹配V0772850项家具中1052允许、1798禁止，数值按导入表。扣除闲置家具、发放零件、独立事件/收据及防重同事务；跨宿舍占用与历史DIY切点绑定，移走后归零不破坏旧收据。材料与家具共享序列但独立codec/事件，旧目录身份和0086/151表保持。67不同检查（63新4关联旧）通过，68执行67成功1历史bool坏档夹具失败已读回确认并仅补该失败；12Python静态通过。V07713游戏请求4分解/两种产出及3只读管理请求，准确库存/金币/AP/完整delta、占用及故障151表回滚、防重、cold/新本地SQL完整user一致有据。第一次真实选材误用人工枚举在0请求/写入前停，沿同一完整副本按匹配布置校验续，无重复操作；旧不可变及其他账号行、原源SQL保持。房间/角色/AP/家具材料为明确QA，0Android/新EXE，原版消费及网页视觉仍待验；23特殊加工技能、特殊心情、任务来源、其他模式及最终成熟目标ACTIVE。旧EXE0042不含近期0086。仅实际上传回执，不做文件SHA、下载校验或下载恢复。

[阶段范围](docs/building-workshop-furniture-2026-12-26.md) · [验证摘要](validation/workshop-furniture-20261227.json)。

[源码历史增量](history/source-updates-663cc3c.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 指定材料加工的独立来源

新增两条指定材料加工的独立不可变来源与纯报价：唯一材料身份、物品生产引用与配方实际输出双向核对，版本/显示单位/原始成本条件绑定。晶体元件实际无配方不补造；57/58晶体与26异铁组三条实际目标准确选择。玩家技能尚未启用，旧固定82支持/23未支持和v8身份保持。29新1关联旧共30不同检查通过，4Python静态通过。V077两规则乘68配方136纯报价仅3命中/133不命中/0零成本；26当前设施关卡合格，57/58关卡锁定，不从目录存在推断开放。旧完整user、全部151表和原源SQL保持，0HTTP/Android/新EXE。当前WORKSHOP buff固定效果预览仍缺，后续需版本化消费者、AP/钱包/收据及精确客户端投影；特殊心情/其他规则和全部玩法及成熟交付保持ACTIVE。schema0086、旧EXE0042保持。只读REA明文声明/匹配数据，不恢复受保护方法体；没有文件SHA、下载校验或下载恢复，仅记录实际上传回执。

[阶段范围](docs/building-workshop-selection-2026-12-27.md) · [验证摘要](validation/workshop-selection-source-20261227.json)。

[源码历史增量](history/source-updates-4e3609e.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 指定材料玩家事务与成本字段

将两条指定材料规则接入版本化玩家加工：v8内独立context-v2、processing/receipt-v2，普通首次进驻与养成新技能在同事务明确绑定，不在读取/启动采用、不重填AP；旧context/v1收据和82/23身份保持。扣料/金币/精确AP/主副产物/双向来源/协议防重同事务，CostFormula字段投影精确配方ID及内部减少单位。35新4关联旧共39不同检查、18Python静态通过，无失败业务检查。V077两实际角色初始0AP经普通宿舍和54000秒明确QA虚拟时钟恢复，14游戏/3管理ASGI完成57/58/26四笔加工，完整delta、防重、锁定/未知真实精二拒绝、故障全151表回滚及cold/新本地SQL完整user保持有据。272精零精一terms仅6指定命中/266不命中，真实精二附带未实现技能拒绝，不称角色全养成可用。原源SQL、旧不可变及其他账号保持，QA全局时钟为明确例外；角色/材料及后补关卡资格为明确QA。0Android/新EXE，原版客户端消费与完整buff预览仍未验或未完，其他21特殊规则/低心情/返还/过载/任务和全部未完模式及成熟交付ACTIVE。schema0086/151表、旧EXE0042保持；没有文件SHA、下载校验或下载恢复，仅实际上传回执。

[阶段范围](docs/building-workshop-selected-2026-12-27.md) · [验证摘要](validation/workshop-selected-player-20261227.json)。

[源码历史增量](history/source-updates-720b173.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 指定材料副产物概率玩家事务

8条指定材料概率规则接入版本化玩家加工，完整语义/材料身份与物品配方双向引用明确，6不可加工基础成员不补造配方。v8内独立context-v3/plan-v3/receipt-v3，可保留或后增明确成本源，旧v1/v2和全局216/539、固定82/23身份保持。普通进驻/在岗养成明确追加来源，不在读取/启动采用，不回填AP或重置其他消费者；扣料/金币/AP/主副产物/双向收据/协议防重同事务。49新4关联旧共53不同检查、20Python静态通过，无失败业务检查，初始导入/排序告警已修。V077 544家族报价19命中、9角色27资格1836terms通过；两实际精二等级1角色完成9游戏/3管理ASGI和三笔26/58加工。概率成功失败边界、完整钱包/AP/产物/delta、防重、故障全151表回滚重试及cold/新本地SQL有据，旧13收据和其他账号及源SQL保持。使用已有AP无补充/调时，折桠在岗精二为明确QA资格准备，不是完整自然养成。costFormula兼容新消费者，但完整rate/apRate/frate等buff显示仍未完成；其余13特殊技能、低心情/返还/过载/任务及原版消费未完成。0Android/新EXE，schema0086/151表、旧EXE0042保持，全部未完模式和成熟交付目标ACTIVE。没有文件SHA、下载校验或下载恢复，仅实际上传/合并回执。

[阶段范围](docs/building-workshop-family-2026-12-27.md) · [验证摘要](validation/workshop-material-probability-20261227.json)。

[源码历史增量](history/source-updates-abc9a92.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 宿舍条件与附带人数恢复

接通5条加工站宿舍人数/精确心情条件及1条同宿舍人数恢复，按完整同版文本/角色身份/房间容量绑定，v8内独立context/plan/receipt-v4保持旧v1/v2/v3和全局216/539、固定82/23及原成本/材料概率目录身份。普通加工/宿舍进驻与在房间内解锁明确追加来源，不在读取/启动采用，不回填AP，环境人员/组数保存进加工计划并与AP两端绑定。61新4关联旧共65不同检查最终通过，71执行含3夹具失败保留并定点修正，21Python静态通过，5508真实terms/81合法环境有据。实际v1发现芳汀附带恢复缺口已补，v2完成3准备请求后发现实际QA人数不足；失败副本均保留，v3承接前三请求、不重建/重复休息。V077三角色共18游戏/3管理ASGI四加工，10/9人、12/20阈值、白铁同宿舍、6心情固定组合、完整delta、防重、151表回滚/重试/cold和新本地SQL通过。旧16收据、其他账号及源/失败准备SQL保持，QA全局时钟为明确例外；10额外干员/资格/材料和86447秒虚拟时间是QA，不称自然全流程或真实两小时游玩。完整buff显示、其余8特殊加工规则、低心情/返还/过载/任务、原版消费、新EXE及全部未完玩法/成熟目标仍ACTIVE。0Android，schema0086/151表、旧EXE0042保持；无文件SHA/下载校验或下载恢复，仅实际上传/合并回执。

[阶段范围](docs/building-workshop-environment-2026-12-27.md) · [验证摘要](validation/workshop-dorm-environment-20261227.json)。

[源码历史增量](history/source-updates-e23c741.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 指定T3副产物玩家事务

接通洛洛/蚀清/莱伊精二3条指定T3副产物，按完整同版文本、唯一目标材料及ItemRarity.TIER_3绑定。只对精英配方实际触发的T3副产物替换身份；原成功概率、加权票、数量及主产物保持，原始/映射报价保存并与AP两端及事务交叉绑定。显式context/plan/receipt-v5可保留或后增成本/材料概率/宿舍条件，普通进驻及在岗养成自动追加，不在读取/启动采用、不回填AP，旧v1至v4及全局216/539和固定82/23身份保持。52新4关联旧共56不同检查最终通过，60执行含4夹具失败及定点修正保留，20Python静态通过。V077三角色9资格68配方612计算、2340报价（1323适用/1017不变）通过；独立SQL副本6笔新加工验证三目标、T2/T4和T3主产物不变、成功失败边界、完整delta、防重和晚故障151表回滚/重试/cold及新本地SQL。旧20加工收据、其他账号和原源SQL保持，全局QA调时为明确例外；角色资格/材料和正常宿舍恢复前置明确为QA，不称自然养成全流程或真实两小时游玩。其余5特殊加工规则、零/不足心情/返还/过载、任务、完整buff/原版消费、新EXE及所有未完玩法和成熟目标仍ACTIVE。0Android，schema0086/151表、旧EXE0042保持；无文件SHA/下载校验或下载恢复，仅记录实际上传/合并回执。

[阶段范围](docs/building-workshop-outcome-2026-12-27.md) · [验证摘要](validation/workshop-specified-outcome-20261227.json)。

[源码历史增量](history/source-updates-08ef264.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 原始心情成本概率条件

接通休谟斯精一原始2心情精英配方的额外40%相对概率，与原固定50%组合；以未修改的匹配配方apCost判资格，不因减费变更，AP/金币/产物不直接修改。独立来源及显式context/plan/receipt-v6可保留/后增原成本选择、家族、宿舍和指定副产物，普通进驻/在岗养成与受登录/CSRF保护的管理采用已接。38新3关联旧共41不同检查全部通过，20Python静态通过；一次补丁上下文拒绝在写入前停止、初次I001修正均保留。V077休谟斯三资格68配方204计算、68报价中6适用/62不变，旧全局216/539、固定82/23和v1至v5目录/保存身份保持。实际独立SQL副本四加工覆盖精零15%到精一原始2AP19%、原始4AP仍15%、成功/失败边界、准确钱包/AP/完整delta、防重、晚故障151表回滚重试/cold和新本地SQL。旧26收据、其他账号和原源SQL保持，全局QA时钟为明确例外；角色资格/材料/虚拟宿舍恢复为QA，无直接AP回填，不称自然养成或真实两小时。workshopRarities复数字段已核实，纠正旧空探针的潜在阴性误读；只读7个既有REA明文类型字段/签名，不恢复受保护体。棘刺返还、霜华跨房间及九色鹿两累计规则共4条仍未实现；零/不足心情/过载、任务、完整buff/原版、新EXE及全部未完模式和成熟目标仍ACTIVE。0Android，schema0086/151表、旧EXE0042保持；无文件SHA/下载校验或下载恢复，只记录实际上传/合并回执。

[阶段范围](docs/building-workshop-special-2026-12-28.md) · [验证摘要](validation/workshop-original-cost-probability-20261228.json)。

[源码历史增量](history/source-updates-23ec933.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## R6共同条件与正向控制室心情核心

新增8条完整明文R6条件/恢复/共同消费者独立来源，完整teamId彩虹8人和学生7人，不按国家或旧名单推断。显式标志下连接控制室正向心情和制造/办公室/会客室精确共同计时；阈值右侧激活视图不写余额或补epsilon，上限无溢出积累，冲突开关规则明确拒绝。本地计时策略与原版依据分别记录，其他正向工作AP/未知技能及旧模式拒绝保持，旧216/539与加工82/23身份不改。59新4受影响旧共63不同检查最终通过，88次执行含17历史失败保留，10Python静态通过。V077辅助v2先完成四段断言后因Recipe字段误用失败，v3仅续两段4预测成功；不把v2整轮标通过。实际旧存档启动/两次sync/cold的151表和完整user保持，R6采用0。来源/AP/房间/资格/线索附加率和疲劳政策是明确纯预测QA，不称正常玩家生产或真实两小时。当前玩家采用、霜华加工、AP来源/计划/收据重放、管理和原版仍待实现；全部高级模式及最终发行/Golden/断网/性能/HarmonyOS目标继续ACTIVE。0HTTP/Android/新EXE，schema0086/151表及旧EXE0042保持；无文件SHA、下载校验或下载恢复，只记录实际上传回执。

[阶段范围](docs/building-r6-conditions-2026-12-28.md) · [验证摘要](validation/r6-conditions-control-clock-20261228.json)。

[源码历史增量](history/source-updates-c33df16.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## R6玩家采用、加工和版本收据

接通R6显式context/plan/receipt-v7、普通跨房间进驻/在岗解锁及受保护管理采用；完整同瞬资格/房间/AP和条件报价随加工保存，旧五类可选来源保持或后增，旧v1至v6收据身份不改。霜华正成本整批足额范围已接同一钱包/AP/主副产物事务，固定216/539与加工82/23身份保持，独立增加1R6加工消费者。修复制造ETA直接索引固定技能目录导致R6 KeyError，容量有限上界按同帧实际学生人数推导，最终停工时刻仍由精确时钟求得。47新5受影响旧共52不同检查最终通过，60执行含8历史失败及定点修正保留，15Python静态一次通过。V077七新角色从0AP普通宿舍恢复，49372秒调时/资格/材料明确QA；实际13游戏/3管理ASGI四加工、15%到16.5%再16%、204计算、完整delta/钱包/AP、151表晚故障回滚重试/cold/新本地SQL及旧30收据保持。实际v1在首个游戏请求前本地旧会话过期，失败SQL保留；v2复制该准备正常登录续验，没有再次获得或直接补AP，原源和失败SQL均未改。双月正常会客室换班仍缺附加率/资格重绑，3其他特殊加工/零或不足心情/过载/任务/完整buff及原版和全部未完模式/成熟交付继续ACTIVE。0Android/新EXE，schema0086/151表、旧EXE0042不变；不称自然养成或真实两小时。无文件SHA/下载校验或下载恢复，只记录实际上传回执。

[阶段范围](docs/building-r6-player-2026-12-28.md) · [验证摘要](validation/r6-player-conditions-20261228.json)。

[源码历史增量](history/source-updates-5e41f16.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 九色鹿双累计来源与纯核心

新增九色鹿因果/业报完整明文来源目录与纯计数计划/重放，绑定技能、术语、同版配方/干员资格和workshopBonus有序键。正整数显示心情已足额支付的核心范围：自然成功保持累计，失败按适用成本累加，当步触发扣阈值保留余数，两个计数独立。来源接入GameData校验/惰性加载，不改变旧固定目录或玩家路径；缺计数/未知语义/错误映射/篡改重放明确拒绝。86不同新检查最终通过，172执行含72历史失败保留；字典/集合来源比较错误已修并完整复验，6Python静态无告警。V077 68配方3资格204报价，当前QA52开放/14关卡锁/2设施锁；开放11/12配方五纯计划10步和151表只读保持通过。当前QA账号未拥有九色鹿，资格/计数显式QA，0游戏请求/Android/新EXE，不称正常加工或玩家持久化已接。actual-v1验证脚本将definition字典误作方法，另存v2修正通过，失败保留；记录CRLF格式问题已修。全局216/539、加工固定82/23、旧context-v7/schema0086/151表及旧EXE0042保持。下一接玩家抽选/钱包/AP同事务、版本收据、采用/重绑及bonus投影；棘刺连续/跨批差异仍待证，3特殊加工玩家缺口及所有未完玩法和成熟交付继续ACTIVE。无文件SHA/下载校验或下载恢复，仅记录实际上传回执。

[阶段范围](docs/building-workshop-counters-2026-12-28.md) · [验证摘要](validation/workshop-counter-core-20261228.json)。

[源码历史增量](history/source-updates-2eca04d.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 九色鹿累计玩家事务与版本收据

新增九色鹿因果/业报玩家context/plan/receipt-v8，完整bank与内部自然抽选、同一步保底副产物、钱包/AP及双端收据同事务绑定。普通进驻和在岗解锁采用显式来源，旧六类能力可保留或后增；换班/休息/重启不重置，读取不采用、不默补计数，status.workshop.bonus按已拥有干员投影。受保护管理采用留单次审计，重复采用拒绝。旧v1至v7、全局216/539和加工固定82/23身份保持，独立增加2累计玩家规则，尚缺棘刺1规则及特殊预算/任务/完整buff。47新11受影响旧共58不同检查最终通过，82执行含18历史失败保留，18Python最新静态覆盖无告警。修正来源参数遮蔽与两种隔离夹具假设，失败记录保留。V077独立副本十加工，从0AP普通宿舍恢复；因果39自然成功保留后失败保底余3，精二业报第十次失败保底，完整delta/钱包/AP、151表回滚/重试/cold/新本地SQL及旧34收据保持。精零/精二68配方136实际来源计算、当前开放状态与各配方原概率核对；配方11为5%、1/12为10%，实际v1统一10%的验证假设已撤回，另存v2继续且失败副本保留。新角色、材料、精二资格和虚拟调时明确QA，不称自然养成或真实两小时。0Android/新EXE，schema0086/151表与旧EXE0042不变，原版验收及所有未完模式/成熟交付仍ACTIVE。无文件SHA/下载校验或下载恢复，仅记录实际上传回执。

[阶段范围](docs/building-workshop-bonus-player-2026-12-28.md) · [验证摘要](validation/workshop-bonus-player-20261228.json)。

[源码历史增量](history/source-updates-707711b.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 加工与房间任务来源

接入31项GUIDE/SUB加工任务及22项MAIN/SUB/GUIDE房间条件。材料任务按已验证合成收据的主产物数量，副产物任务按产出次数推进；家具拆解与普通入库不冒充合成。房间数量/最低等级来自当前已完成建设版本，保留组、任务和关卡前置。首次新加工建立既有进度本地基线，观察不采用、不追补旧历史；标志、基线和逐笔来源交叉绑定，合成、钱包/AP、任务进度同事务，单项/批领与完整同步已接。67新6关联旧共73不同检查最终通过，76执行含3测试工具/夹具失败保留，14Python静态无告警。同版31任务材料目标均有匹配配方，22房间条件的设施/等级均存在。V077实际13游戏ASGI（12正常200/1注入409）、5合成，GUIDE副产物/指定材料和SUB数量/家具零件、完整钱包/AP/delta、151表回滚/重试/cold/新本地SQL和旧44收据保持。actual-v1首个游戏请求前发现MAIN/SUB房间前置未适配，补整类后v2另复制保留准备，不重复前置领奖。源与失败SQL、其他账号和时钟保持；前置/材料准备明确QA，不称自然养成或原版验收。棘刺清零语义、特殊预算/完整buff及所有未完模式和成熟交付仍ACTIVE；0Android/新EXE，schema0086/151表和旧EXE0042不变。无文件SHA/下载校验或下载恢复，仅实际上传回执。

[阶段范围](docs/building-workshop-tasks-2026-12-28.md) · [验证摘要](validation/workshop-room-tasks-20261228.json)。

[源码历史增量](history/source-updates-888ba07.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 训练协助来源与精确分段核心

新增独立训练协助来源及精确工作量/AP时段核心。V077的108条训练技能中95条完整编译，含8条分支条件；另外13条累计、阵营/跨房间、人间烟火规则仍明确拒绝。完整说明与targets/efficiency/养成解锁组/同版分支交叉绑定，按目标专精、职业和分支计算加速及明确心情条件，非疲劳基础5%只加一次。精确分段处理疲劳阈值、耗尽、完成停工及换助手后的剩余工作量；只接收调用方已组合的恒定基础AP速率，未冒充完整基建联合时钟。77项不同新检查/78执行通过，6Python静态无告警。16匹配学员代表、6096资格报价/预测、816明确拒绝，全部95规则均有可资格化消费者，旧TrainingCatalog及staff身份保持。纯预测满AP/基本速率/工作量明确QA，0游戏请求/保存写入/Android/新EXE，不称玩家自然进驻或原版验收。玩家助手进驻/换班、联合时钟、版本保存/同步和13特殊规则仍待接；全局216/539、加工82/23、schema0086/151表及旧EXE0042保持。其他全部未完模式与成熟交付目标ACTIVE。仅上传回执，不计算文件SHA、不下载校验或下载恢复。

[阶段范围](docs/building-training-assist-2026-12-28.md) · [验证摘要](validation/training-assist-source-20261229.json)。

[源码历史增量](history/source-updates-610493d.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 训练协助共同时间轴与v9上下文

训练共同时间轴与v9上下文已验证，源码e1c0ada准备公开上传。训练剩余工作量和助手AP已并入控制室/制造/贸易/无人机/办公室/会客室共同边界，完成即停工，学员AP不扣，换助手保留剩余工作量，95普通规则/13特殊拒绝保持。新v9显式绑定标准训练/技能目录、角色/房间等级及精确剩余工作量，JSON来回/分段预测保持；旧v1至v8默认不启用，未连接付费专精任务及玩家保存。73新72受影响旧共145不同检查有通过记录，181测试执行含1历史夹具失败，另1产品加载错误已修，12Python最终静态无告警；原始失败保留，一个只改标签的检查保留原执行ID及映射，不为记录重跑。V077七设施三纯QA预测核闭式时间/AP：满心情288000/13秒、助手100秒疲劳28770秒、控制室疲劳时精确重算；学员AP123保持、v9 JSON工作量恢复一致。旧保存及新本地副本151表/Runtime启动保持，无新训练保存写入或实际游戏请求。脚本首次语法失败、漏会客室补充来源及失败实际v1保留，v2按既有Runtime补充来源加载后通过。角色/初始AP、房间/队列/联络/附加率/电池均明确预测QA，持有/付费/正常开放未验，不称玩家或原版可玩。全局216/539、加工82/23、训练95/13、schema0086/151表和旧EXE0042保持；全部未完模式和成熟交付ACTIVE。无Android/新EXE、文件SHA、下载校验或受保护代码读取。

[阶段范围](docs/building-training-joint-clock-2026-12-29.md) · [验证摘要](validation/training-joint-clock-20261229.json)。

[源码历史增量](history/source-updates-e1c0ada.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 训练协助来源与0087存档准入

训练协助来源与0087准入已验证，源码c9fa9a8准备公开上传。新增追加式协助版本及付费任务绑定，保留旧任务/开始事件/收据；严格关联账号、房间版本、角色、原始材料时长、共同时间轴和事件，防止重算散列后免费专精、增AP、重置工作量、绕过/移除消费者、漏接旧运行任务、删除表并降级版本掩盖来源。40新5受影响旧共45不同检查最终通过，136执行含1测试拼接NameError失败保留，11Python最终静态无告警。V077新本地SQL由151迁153表，仅新增两空表及版本号，旧行和原源保持；再次启动及改变任务集合预检后冷启动仍保持153表。无新训练保存/游戏请求/Android/新EXE，不能称玩家助手或v9玩家保存已验。95/13训练、全局216/539和加工82/23保持；派驻/付费任务/完成事件/同步的合法玩家写入路径、13特殊规则、全部未完模式及成熟交付仍ACTIVE。REA仅核明文状态名称，未含数值常量，不按字段顺序猜枚举。一次不存在夹具路径、内联脚本引号失败和初始静态告警保留；0文件SHA/下载校验或受保护体读取。

[阶段范围](docs/building-training-player-2026-12-29.md) · [验证摘要](validation/training-player-journal-20261229.json)。

[源码历史增量](history/source-updates-c9fa9a8.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 训练助手普通玩家事务与M2补证

训练助手普通事务及M2补证已验证，源码569c073准备公开上传。两角色派驻/双向换班、材料一次支付、旧固定任务接续、联合心情、一次完成、全量增量及只读管理已接；原始事件/回执保持。24新5受影响旧共29不同检查最终通过，31执行含2已纠正历史失败，7Python最终静态无告警。V077首轮8游戏ASGI含1注入409、5准备事务、12流程内服务同步，M1完整钱包/AP/153表回滚重试/冷启动/新本地SQL及53旧加工记录保持；首次成功发放由before观察服务sync先触发的范围限制已记录。另新副本M2两游戏ASGI直接在HTTP内部捕获前后快照，明确专精1→2及完整delta、助手自然耗尽至0、两任务旧行/其他账号保持、零AP完整user冷恢复通过。总10游戏ASGI（9正常200/1注入409），无AP回填；材料/等级技能前置和虚拟时间明确QA。带cProfile开训/完成约49/57秒，主要开销为94/95次验证缓存评估和千万级完整图快照/类型比较；纯训练deadline约0.028秒，不能把它当API性能。尚未优化重复物化，不宣称达标。95/13训练、全局216/539、加工82/23、schema0087/153表及旧EXE0042保持；活跃助手枚举1仍兼容策略待同版数值/原版确认，13特殊规则/完整原版/性能/新EXE和全部未完模式仍ACTIVE。0Android、文件SHA、下载校验或受保护体读取。

[阶段范围](docs/building-training-player-actions-2026-12-29.md) · [验证摘要](validation/training-player-actions-20261229.json)。

[源码历史增量](history/source-updates-569c073.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 基建校验缓存类型状态比较

源码84cc508准备公开上传。基建校验缓存改为完整类型状态字节比较，逐次读取每个映射字段及含缺失项的关联查询；普通状态首次捕获/复用不再制作额外整图快照。每次新建内存编码器，内部引用表只服务一次编码；不加载编码、不计算散列，不以dirty/版本号跳过字段。未知类型、非有限数值及偶然二进制前缀保守回退原比较。30新35受影响旧共65不同检查最终通过，123执行全部通过，2Python最终静态无告警。同一V077已完成M2/零AP存档的新副本，固定时间、完整user类型和值一致，首次新登录只改revision及归档登录绑定，此后全部153表及原源保持。普通同步三样本中位由10.599秒降至最终7.751秒；第一轮7.478秒，第二轮未证明额外延迟收益。分析器调用88692863降至40523522、带仪器28.433秒至15.989秒，不是正常P95。仍有大量冷历史校验/关联查询开销，远未达到sync P95<300ms，不能宣称性能达标。基线v1缺终态、v2新登录假设失败、一次原源对比忽略登录字段、probe-v1元组键写JSON失败均保留并纠正，未改产品签到规则。schema0087/153表、全局216/539、加工82/23、训练95/13和旧EXE0042保持；无新Android/原版/ASGI/EXE或新游玩，不计算文件SHA、下载校验或读取受保护方法体。完整模式、13特殊训练、原版/新EXE/Golden/断网/两小时/性能/HarmonyOS仍ACTIVE。

[阶段范围](docs/building-validation-memo-performance-2026-12-29.md) · [验证摘要](validation/building-validation-memo-20261229.json)。

[源码历史增量](history/source-updates-84cc508.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 加工历史进驻前缀验证

源码d597d6a准备公开上传。加工历史进驻前缀单次完整重放已接：每次重新验证最长相关历史的所有版本/事件/成员/资格，再逐笔检查并还原各前缀的房间边界、时间、布局、训练排除、材料/AP及双端收据；不按cut/版本/dirty/散列跳过字段，不跨请求复用，也不把后续进驻纳入旧加工条件。28新80受影响旧共108不同检查最终通过，112执行含4已修正夹具失败，4Python最终静态无告警。失败为两处事件弱引用丢失、两处改角色先撞唯一约束，已保留强引用/改为不冲突坏值后定向复验。原算法逐前缀对照、同刻房间升级/换班、零/重复前缀、类型/未跟踪JSON/缺失来源、未来排除和全表回滚有据；无干员与加工各独立消费者冷启动/新本地SQL、R6/九色鹿及晚故障回滚通过。同一V077已完成M2存档49加工/22历史前缀，新副本完整user类型和值一致，首次登录后153表与原源保持。三样本普通sync中位7.751→7.428秒，收益有限，不证明P95/显著性；仪器下进驻重放53→5、关联get24761→15979，加工validate约3.449→1.399秒，总profile约15.989→15.567秒/40523522→36569496调用，均非正常P95。schema0087/153表、固定216/539、加工82/23、训练95/13与旧EXE0042保持；原版/最新EXE/Golden/断网/两小时/性能/HarmonyOS及所有未完模式继续ACTIVE。0新Android/实际ASGI/新游玩，不计算文件SHA或做下载校验，不读受保护方法体。

[阶段范围](docs/building-workshop-prefix-validation-2026-12-29.md) · [验证摘要](validation/building-workshop-prefix-20261229.json)。

[源码历史增量](history/source-updates-d597d6a.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 训练继承独立来源与纯状态核心

源码6992962准备公开上传。两条训练继承独立来源与纯状态核心已实现：完整文案/targets/efficiency、提供者资格及全部活跃条件校验，未知其他技能仍整条拒绝；完整CarryOffer单独声明来源，普通速度分量保留旧目录身份，不能把分量当完整效果。精确单任务累计、五小时阈值、下一任务一次初始进度、重新累计、换角色/出入清除、已授予工作量保留、规范JSON/分数/版本加载和前态命令重放验证已接纯模型，不接受仅格式合法的伪造累计结果。66新174受影响旧共240不同检查通过，266执行全部通过；26来源项因完整报价与普通分量格式分离而复验，7Python静态无告警。V077当前普通目录身份与已保存v9完全一致，2428资格报价保持、4继承资格新识别、40其他未支持仍拒绝；两提供者使用匹配特克诺技能时长的纯M1/M2→M3各初始43200工作量，脱离保留与JSON往返通过，原153表保持。提供者精二/恒定满AP、角色ID和协助时段为明确纯QA，不验证持有、材料支付、疲劳/共同时间轴或玩家保存。普通95/13、全局216/539、加工82/23和schema0087/153表/旧EXE0042保持。继承来源/纯核心不等于两条玩家可用：共同时间轴、已付费任务/事件、SQLite持久化、同步、原版/新EXE仍未接；13特殊玩家范围仍未完成。应用save-systems的数据/版本/加载校验原则，没有因技能要求暂停或请求授权；本阶段不改生产保存写入。0新游戏请求/Android/实际玩家写入，不计算文件SHA、下载校验或读取受保护方法体。完整目标ACTIVE。

[阶段范围](docs/building-training-special-2026-12-29.md) · [验证摘要](validation/building-training-carry-core-20261229.json)。

[源码历史增量](history/source-updates-6992962.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 训练继承玩家事务与保存

源码4c53f7c准备公开上传。两条训练继承已接后台玩家事务、共同AP/时钟、一次初始工作量、完整材料支付、换班/离开、v2消费者/付费来源及v10轨迹、前态重放与保存/同步；旧95/v9和原始任务/事件/回执保持。保留SQLite四origin约束，启用为新版定义明确ENABLE_CARRY操作，不回填旧累计。29新232受影响旧共261不同检查最终通过，271执行含10历史失败修正保留；14Python最终静态无告警。V077独立副本9游戏ASGI（8正常200/1注入409），请求内两完整快照与delta一致，HTTP明确触发M1/M3发放；艾丽妮M3初始43200、逻各斯换班保留并后续M2初始28800，完整材料一次支付及153表晚故障回滚/冷启/新本地SQL一致。两旧任务/14645直接他账号行及499条他账号技能保持，原源153表保持。提供者获取/精二/材料和虚拟时间明确QA，AP走普通宿舍恢复，无填充；不称自然养成或真实两小时。普通目录95/13保持，独立2条有后台事务证据，其他11特殊仍未接。schema0087/153表、全局216/539、加工82/23和旧EXE0042保持。reduceTimeBd计数/显示、特殊疲劳/活跃枚举的原版确认、性能、新EXE及全部未完玩法/最终验收仍ACTIVE。无Android、文件SHA、下载校验或受保护方法体读取。

[阶段范围](docs/building-training-carry-player-2026-12-30.md) · [验证摘要](validation/building-training-carry-player-20261230.json)。

[源码历史增量](history/source-updates-4c53f7c.bundle)配原d40基包使用。本次不做下载或恢复验收，旧检查点保留。

## 卫戍赛季与LOCAL训练来源

源码4fbd431准备公开上传。卫戍协议赛季/模式与LOCAL训练来源已实现，仍无玩家闭环：不可变目录、完整地形/策略/领袖/角色引用、四轮候选及特殊准备、无奖励/不解锁策略条件、版本键/null原值和完整规范加载；GameData属性与通用导入预检已接。57不同新检查最终通过/58执行含1测试status属性错误修正保留，4Python静态无告警，无影响旧项0重跑。V077两季7/9模式、4版本条目、各4轮/3NPC及18明文类型/63字段已核；实际接受数据计划往返、开放边界、缺失地形通用导入拒绝及旧v10/153表冷启动保持，原源SQL未改。保存的fixed/1802694694两季均关闭，未自动改时或开放。路由未证、LOCAL会话/结算/记录、普通单人/多人实时及全部奖励未接；四个版本条目不等于恢复四份历史规则。0游戏请求/原版输入/新EXE；不执行保护层读取器，不计算文件SHA或做下载校验。训练余11、全部未完模式与完整交付仍ACTIVE。

[阶段范围](docs/sentry-source-2026-12-30.md) · [验证摘要](validation/autochess-source-20261230.json)。

[源码历史增量](history/source-updates-4fbd431.bundle)依赖已保留的4c53f7c检查点及其前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 卫戍LOCAL训练会话与存档

源码d9a53dd准备公开上传。卫戍LOCAL训练持久会话/内部结果已接：账号/来源/完整开始与完成事件绑定、连续序列、一个未结束训练、重试冲突和并发防重、失败/放弃分开保存、原子回滚和冷启动准入。schema0088只追加两表；60不同检查最终通过（53新/7受影响旧），62执行含2迁移失败修正保留，9Python最终静态通过。V077旧153表迁155表，迁移前后旧行保持；显式QA时刻/结果的3次训练/2结算/5事件、重复不改SQL、155表晚故障回滚、未完训练冷启动及新本地SQL副本保持，其他账号/钱包/干员和保存时钟不变。原QA时钟两季关闭，新开训仍拒绝；没有自动开放。第三季公开路由仅候选，未推广至同版。原版路由/胜负映射/玩家投影与解锁未接，0游戏请求/原版输入/新EXE；不发训练奖励或泛用任务进度。备份恢复准入钩子已接但未执行BackupService恢复，非下载恢复证明。训练余11、全部未完模式与完整交付仍ACTIVE；无文件SHA/下载校验或保护层读取。

[阶段范围](docs/sentry-training-storage-2026-12-30.md) · [验证摘要](validation/autochess-training-storage-20261230.json)。

[源码历史增量](history/source-updates-d9a53dd.bundle)依赖已保留的4fbd431检查点及其前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 卫戍原族开始同步与主动放弃

源码9536efb准备公开上传。卫戍原族开始/同步/明确主动放弃已接HTTP适配：私有登录时间/来源、旧v1与新v2事件、幂等及跨登录恢复、跨玩法未完训练互斥；schema0089只加可空上下文列，旧事件/行不补原版来源。原APK明文3路径锚点与公开原族清单相符，精确字面量长度/服务getter和原版消费仍未证，不运行保护层解析器。96不同检查最终通过（36新/60受影响旧），121执行含25个由夹具TTL导致的连锁失败修正保留，11Python最终静态无告警。V077完整应用7游戏ASGI（4个200、1个未核胜负501、2个故障注入500）与实际元数据一致，开始/放弃完整delta、观测结算写入后155表回滚、原键重试、旧登录上下文跨新登录、冷启/新本地SQL副本保持通过。actual-v1把注入500文本当JSON而中断，actual-v2复用原OPEN会话继续，没有重开训练；初始全程钱包原始行比较未完成，放弃前后钱包/干员/技能/关卡保持。独立新QA账号/历史时钟/合成结束报文明确，0原版输入/新EXE。正常训练胜负、trainingModeFin/解锁/玩家同步、完整卫戍及全部其他未完目标仍ACTIVE。

[阶段范围](docs/sentry-native-2026-12-30.md) · [验证摘要](validation/autochess-native-20261230.json)。

[源码历史增量](history/source-updates-9536efb.bundle)依赖已保留的d9a53dd检查点及其前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 卫戍初始玩家状态与局部同步

源码45d2b38准备公开上传。卫戍同版11字段初始玩家投影及syncInfo局部delta已接；全量保留既有活动/头像，旧QA结果和明确放弃不转为通关，旧进度/未核正常结果拒绝覆盖。33不同检查（32新/1受影响旧）全过，33执行0测试失败，8Python最终静态无告警，4初始导入告警已修正保留。V077两季7/9模式、旧activities基线完整user仅增新状态、155表只读、2游戏ASGI均200、局部delta保留其他赛季/活动、冷启/新本地SQL及两原源保持有据。0新训练/结算/原版输入/新EXE；正常胜负仍501，模式解锁/奖励/多人及完整目标未完ACTIVE。无文件SHA/下载校验或保护层读取，只按实际上传回执记录，不冒称下载恢复。

[阶段范围](docs/sentry-initial-sync-2026-12-30.md) · [验证摘要](validation/autochess-initial-state-20261230.json)。

[源码历史增量](history/source-updates-45d2b38.bundle)依赖已保留的9536efb检查点及其前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 卫戍结果研究及回调字节核对

源码32b02b3准备公开上传。卫戍正常结果明文调查7类型/40字段/114签名仍未证gameWin/finishRound到原族报文的映射，Windows GPL桥接候选未导入或当作Android封包。发现受控启动链仍算APK/回调/启动文件SHA，未执行启动。已改本地两回调为有界规范Base64及原始字节核对，保留临时写入/重命名/失败和8秒ADB边界。19不同合成检查最终通过/20用例尝试，1超长参数名引发2个setup/teardown错误，短名后只补失败项；2Python静态通过。0真实ADB/原版输入/游戏ASGI/实际GameData或SQL检查/新EXE；正常胜负仍501，APK及Bootstrap无散列准入待完成。无文件SHA/下载校验/保护层读取，完整模式及最终交付目标未完ACTIVE。

[阶段范围](docs/sentry-result-observation-2026-12-30.md) · [验证摘要](validation/autochess-result-observation-20261230.json)。

[源码历史增量](history/source-updates-32b02b3.bundle)依赖已保留的45d2b38检查点及其前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 已接受启动配置副本入口

源码12053ed准备公开上传。已接受启动副本入口已接：显式目录/配置/GameData绑定、独立文件逐字节复核、签名文档原值及默认校验保持，Runtime/配置认证路由/SDK商品共享提供者，商品对象与旧来源身份同次读取绑定。20不同新检查/20执行全过，6Python静态通过；完整应用无GameData夹具配置200/商品200/身份401。已有冻结配置组件11ASGI（9个200/版本409/刻意损坏503）、1747文本/原签名字段/重开及源文件保持通过。实际配置检查未加载GameData、创建游戏SQL、用完整Runtime/真实TLS或原版；0Android/新EXE。APK、资源及WebView等无文件SHA准入仍未完成，正常训练仍501，完整模式及最终交付ACTIVE。无文件SHA重算/下载校验/保护层读取，旧保存/失败/发行/Git历史保持。

[阶段范围](docs/bootstrap-accepted-local-2026-12-31.md) · [验证摘要](validation/bootstrap-accepted-local-20261231.json)。

[源码历史增量](history/source-updates-12053ed.bundle)依赖已保留的32b02b3检查点及其前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 卫戍默认LOCAL训练结束后台

源码1161fc7准备公开上传。默认LOCAL训练结束的版本化布尔事实、完成模式键与限定训练前置已接；41不同检查（21新/20受影响旧）全过、9Python静态，V077完整Runtime/155表/7游戏ASGI及晚回滚/原键重试/冷启/新本地SQL保持通过。0090只追加可空结果列，旧ABANDONED与回执保持，新未获胜原因未知。完成正标志明确本地兼容策略，原版UI/Lua与跨季自动解锁/普通单人多人仍未验收；0Android/TLS/新EXE，全部模式与最终交付未完成ACTIVE。无文件SHA、下载校验或下载恢复，只记录实际上传回执。

[阶段范围](docs/sentry-training-finish-2026-12-31.md) · [验证摘要](validation/autochess-training-finish-20261231.json)。

[源码历史增量](history/source-updates-1161fc7.bundle)依赖已保留的12053ed检查点及其前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 已接受APK流式准入与公开证书字节比较

源码f41421c准备公开上传。显式已接受APK参考、Windows安全ASCII输入及Android流式整包字节比较已接；41不同检查（35新/6受影响旧）69执行、5Python静态通过，真实index1冻结SDKv3 1882326158字节/57块完整一致，最长命令4.016秒且8秒上限保持，0 push/设备参考数据文件，原index0行保持。公开证书用规范DER比较，标准X509签名/链/密钥配对验证保持。device-v1/v2超时、二进制stdin截断和记录脚本断言失败保留。无文件SHA/下载校验/下载恢复/保护读取；0游戏输入/游戏SQL/真实TLS/新EXE，未证明全量资源/整机断网或卫戍原版消费。源码0090、旧EXE0042，全功能与最终交付未完成ACTIVE。

[阶段范围](docs/client-apk-accepted-2026-12-31.md) · [验证摘要](validation/accepted-apk-admission-20261231.json)。

[源码历史增量](history/source-updates-f41421c.bundle)依赖已保留1161fc7检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 手动游戏连接与冻结版本故障复查

源码4e21ea9准备公开上传。新增auto_launch=False手动游戏生命周期模式，完整版本/设备/路由/有限期凭据门槛保持；13不同检查（10新/3受影响旧）全过、2Python静态通过。旧/新版本路由及两套配置8次ASGI响应一致；当前完整Runtime在旧、新QA独立副本各7次真实TLS登录同步全200，两原源保存保持。57块APK和真实Android TLS/双栈离线接线通过后，用户手动重开确认旧QA主页，ready后新版本/登录/sync请求均200；0模型游戏stop/launch或Computer Use输入。未回滚服务端代码，精确过时分支未证明、新QA同条件原版未验；固定应用2.7.71/190、网络V070及资源V077/26-09-22-07-47-20_6c71fa。无文件SHA、下载校验/恢复、保护读取或新EXE；完整功能和最终交付仍ACTIVE。

[阶段范围](docs/client-version-recovery-2026-12-31.md) · [验证摘要](validation/manual-client-version-recovery-20261231.json)。

[源码历史增量](history/source-updates-4e21ea9.bundle)依赖已保留f41421c检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 冻结卫戍自有棋子部署前置

源码0e0b32b准备公开上传。卫戍普通对局前置新增自有NORMAL棋子局部部署：匹配来源/永久干员所有权、固定技能、默认模组或明确不装备、完整审计/来源绑定、账号与赛季隔离、并发/重试、同步与冷启动；0091只新增一张历史表，不改既有训练身份或发角色/装备/奖励。70不同检查最终通过（33新/37受影响旧）、76执行含5已修正夹具/预期失败，12Python最终静态通过。三个V077来源各119个可见NORMAL计划通过；初次3次因第二季sort=-1而失败的证据保留，按实表修正。完整Runtime独立副本155→156表旧行保持，4游戏ASGI含3个200与1个刻意409、两次完整delta、晚回滚/原键重试/重复SQL稳定/冷启通过，源SQL保持。当前仅投影明确保存的自有NORMAL；完整池初始化、预置/后备/DIY/好友助战、其他模组及单人/多人/奖励任务仍未实现，0新原版输入/新EXE。当前手动接线会话78488的新0003响应为waiting/EMULATOR_NOT_READY，但TLS监听仍活；不能把早先connected当当前状态。不自动重启游戏或调用户时钟；仅独立副本使用新代码，活跃手动服务未热更新。固定2.7.71/190、V070与V077，无文件SHA、下载校验/恢复或保护读取，完整目标ACTIVE。

[阶段范围](docs/sentry-single-2026-12-31.md) · [验证摘要](validation/autochess-owned-pool-20261231.json)。

[源码历史增量](history/source-updates-0e0b32b.bundle)依赖已保留4e21ea9检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 冻结卫戍初始棋子池

源码f85534b准备公开上传。卫戍初始棋子池新增OWN/BACK_UP/PRESET独立投影：同版三个V077来源均编译第一季95项（66NORMAL/29PRESET）、第二季112项（53NORMAL/59PRESET）；可见普通棋子按本账号永久所有权选择OWN或表内后备，PRESET固定，不补DIY/助战/隐藏项，不发永久角色/装备。固定备用外观采用资源0阶段默认映射、培养采用明确最低效果，是本地初始化策略，尚未原版视觉核对。旧部署/训练来源身份保持，0091/156表不变；22新加5受影响旧共27不同检查/27执行及6Python静态通过。完整Runtime独立新副本读取旧历史、初始投影全SQL只读、新QA获得干员转OWN、2游戏ASGI200、改一项保留其余111项、完整delta/冷启及原源SQL保持有据。普通单人多人/其他模组/DIY/助战/奖励任务与原版消费仍未完，0新原版输入/新EXE/文件SHA/下载校验/恢复/保护读取；完整目标ACTIVE。

[阶段范围](docs/sentry-single-2026-12-31.md) · [验证摘要](validation/autochess-initial-pool-20261231.json)。

[源码历史增量](history/source-updates-f85534b.bundle)依赖已保留0e0b32b检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 冻结客户端Socket帧组件

源码f59edbc准备公开上传。2026-12-31冻结Socket帧组件：确认默认普通C#分支8字节大端头、正文长度不含头，新增有界解析/async收发/整帧时限/取消和失败关闭。42不同新检查/42执行、2Python静态、真实TCP双向及异常连接隔离通过，0旧检查重复。无游戏Socket端点/消息正文或编号/匹配成功，无Runtime/数据库变更/原版/新EXE；CommonJoin普通业务体有缺口，未做保护处理或猜响应。本次准备及时公开上传，完整目标ACTIVE。

[阶段范围](docs/sentry-network-2026-12-31.md) · [验证摘要](validation/socket-frames-20261231.json)。

[源码历史增量](history/source-updates-f59edbc.bundle)依赖已保留f85534b检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 当前任务前置视图复用与同步测量

源码3ed9718准备公开上传。2027-01-01任务前置查询复用：14不同新检查/14执行及6Python静态通过，完整429干员Runtime SELECT453→326、响应/暖SQL一致；交错各10样本中位114.875→92.537ms，283ms第二代GC停顿仍保留，未宣称P95。实际guide_6晚回滚409/原键重试200/重复200、完整delta/冷启通过；v6错误要求本QA已开放SUB后继的夹具失败保留，0领奖请求，未重跑已过采样。旧后台句柄/进程/端口均停止后，从保留旧源新建一致SQL副本恢复隐藏后台；当前31644→29688、TLS55426健康，EMULATOR_NOT_READY且APK0/0游戏动作，设备准入未完成。源码待提交公开，完整目标ACTIVE。

[阶段范围](docs/sync-performance-2027-01-01.md) · [验证摘要](validation/mission-prerequisite-view-20270101.json)。

[源码历史增量](history/source-updates-3ed9718.bundle)依赖已保留f59edbc检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 冻结术语训练群体计算组件

源码c590b96准备公开上传。2027-01-01训练群体来源与纯组件：从冻结termDescriptionDict补齐六群体明确成员并编译9条规则；深海术语5与阵营候选6有反例，不以战斗阵营替代基建。武道累计1/2/3、上限3及AP0条件已明确，纠正旧数值缺口；生命周期/玩家消费者仍待接。41不同新增检查/41执行、4Python最终静态通过，三V077各9资格报价/旧普通95和继承2身份保持；5静态导入诊断已修正保留。无保存/HTTP/共同群体时钟/原版/EXE，其他11条玩家口径未缩减。另一次按报告简称误查production_state.py，改用rg列举后的building_production_state.py，未影响源码/保存。源码待公开，完整目标ACTIVE。

[阶段范围](docs/building-training-groups-2027-01-01.md) · [验证摘要](validation/training-group-component-20270101.json)。

[源码历史增量](history/source-updates-c590b96.bundle)依赖已保留3ed9718检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 群体训练玩家事务与共同时间轴

源码153d854准备公开上传。2027-01-01训练九条群体技能已有后台玩家消费者：显式v3/v11仅为服务器内部版本，客户端仍2.7.71/V077，旧v1/v2/v9/v10保持；其他房间换班切段、人数/速度/ETA重算、已付费工作保留，继承计时独立。28新增6受影响旧共34不同检查通过/60执行含26已修夹具失败保留，11Python静态通过。三V077各9提供者进入新共同时间轴；930独立Runtime10游戏ASGI（9个200含1重复/1注入409）、8完整delta、原键重试、真实HTTP M1/M2授予、额外心情消耗及自然耗尽到0、156表回滚/完整user冷启动通过。旧两任务/53加工/14645直接他账号行及499技能保持，来源153表不变；获取/资格/材料及虚拟宿舍恢复明确QA，无AP填充。训练特殊后台尚缺武道/人间烟火2条；原版/显示/完整P95/新EXE及完整最终目标未完。无Android/受保护解码/文件SHA/下载校验/恢复，完整目标ACTIVE。

[阶段范围](docs/building-training-group-player-2027-01-01.md) · [验证摘要](validation/training-group-player-20270101.json)。

[源码历史增量](history/source-updates-153d854.bundle)依赖已保留c590b96检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 人间烟火完整依赖来源与纯上下文

源码ef3b13a准备公开上传。2027-01-01人间烟火完整依赖来源/纯上下文：从冻结术语和完整文案编译9条依赖，五提供者、七岁成员，其他设施仅5类（不含训练/加工）、三具名取最高及实际公招开槽门槛明确；令的重置保留显式待消费指令，不只加训练倍率。42不同新增检查最终通过/76执行含24已修失败及8需因共同缺口重验的初轮负例，4Python最终静态通过、3导入诊断已修。三V077均给出明确QA排班95点、训练速度2/额外AP1和0.25恢复候选；普通95/继承2定义保持，5项其他活跃buff仍显式未消费。12以下按中文含等号作待原版确认策略；重置/恢复最高/12点方向切换/玩家事务未接，不能减少武道和人间烟火两条未完成口径。REA只读类型/字段未证明武道完整协助、离开寿命及瞬时完成是否再累计，不猜cnt。0实际Runtime/ASGI/Android/新EXE/受保护解码/文件SHA/下载校验，完整目标ACTIVE。收尾将全部资格矩阵/上限纳入来源身份，训练双方不可省略或替换；3新增+2受影响来源/JSON项定向通过，三源只补新绑定边界，未重跑95点报价。

[阶段范围](docs/building-worldly-source-2027-01-01.md) · [验证摘要](validation/worldly-source-20270101.json)。

[源码历史增量](history/source-updates-ef3b13a.bundle)依赖已保留153d854检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 同版人间烟火全局AP与玩家消费者

源码3d88543准备公开上传。2027-01-01人间烟火全局AP及玩家消费者：新增3完整恢复规则/15具名扩展，逐设施三者取最高，按自身技能来源重置正负修正并保留外来恢复和基础减耗，双向12点精确分界、余宿舍同类最高；显式内部v12仅改变服务器轨迹，客户端仍2.7.71/V077，旧上下文/工作不改写。31新增4受影响旧共35不同检查最终通过/40执行含5已修夹具失败保留，17Python最终静态通过、4早期诊断已修。三V077各3+15来源及实际数据独立时钟分段一致；930新Runtime/156表副本6游戏ASGI（5个200含1重放/1注入409）、3完整HTTP delta、原键重试、全库回滚、自然宿舍AP及完整user冷启动通过；旧4训练任务/14645他账号直接行及来源保持。QA获取/资格和虚拟时间明确、无AP填充，不冒充真实两小时。余训练付费消费者及武道仍未接完整；原版/12点含等号策略/重置解释/新EXE未验，旧后台未热更。0Android/受保护解码/文件SHA/下载校验/恢复，完整目标ACTIVE。

[阶段范围](docs/building-worldly-clock-2027-01-01.md) · [验证摘要](validation/worldly-global-20270101.json)。

[源码历史增量](history/source-updates-3d88543.bundle)依赖已保留ef3b13a检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 同版烟火训练付费玩家消费者

源码f85a269准备公开上传。2027-01-01烟火训练玩家后台已验证：内部v4/v13要求完整全局AP来源，继承/群体独立保留，付费工作/回执不改写，双向12点分界和训练速度读取共用精确方向；换班与资格解锁只改未来。22新增9受影响旧共31不同检查最终通过/34执行，1已修夹具失败保留；15Python最终静态通过，7早期诊断已修。三V077各95/2/9旧目录与Worldly定义保持，新v4继承+群体+烟火同时绑定完成工作且JSON分段一致。930新156表副本8游戏ASGI（7个200含1重放/1注入409）、6完整HTTP delta、晚支付全库回滚/原键重试、真实HTTP M3、额外AP1/h及自然耗尽/回宿舍恢复、只改未来ETA、完整user冷启动通过。旧4任务/14645他账号直接行及来源保持；新增边界依赖守卫定向复核实际冷准入与学员AP直接比较均过。1实际QA脚本房间返回类型失败和1生成守卫失败保留，公共源码未因此回滚；仅QA材料与虚拟时间、无AP填充。客户端仍2.7.71/V077、旧后台未热更，武道/原版/新EXE及完整目标未完成，ACTIVE；0Android/受保护解码/文件SHA/下载校验/恢复。

[阶段范围](docs/building-worldly-training-player-2027-01-01.md) · [验证摘要](validation/worldly-training-player-20270101.json)。

[源码历史增量](history/source-updates-f85a269.bundle)依赖已保留3d88543检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 同版中枢训练及LGD制造消费者

源码7394545准备公开上传。2027-01-01同版中枢训练消费者已验证：内部v14，三训练+5%同类最高与斩业星熊/LGD制造+3%伴随完整接入，LGD仅冻结明文陈/星熊/诗怀雅，与原固定2%取最高不叠加。27新增6受影响旧共33不同检查最终通过/37执行含4已修失败；14Python最终静态通过，4早期诊断已修。三V077各4新规则、普通95/继承2/群体9及烟火定义保持，无助手与疲劳助手/精确疲劳切段/制造实际标准工作/JSON分段/学员AP保持。930新156表副本累计12游戏ASGI（11个200含1重放/1注入409）、10完整HTTP delta、正常无助手HTTP M3、晚支付全库回滚/原键重试、换班只改未来、完整user冷启动通过；旧5任务原始SQL/14645他账号直接行/审计输入保持。仅明确QA资格/材料及虚拟时间、两段各3600秒宿舍自然恢复，无AP填充。首次采用门控为实际代码缺陷已修；晚建训练室为QA漏Runtime刷新、阴性夹具为未实际改变来源，均已修并保留；实际来源QA误选不存在第三技能的3条失败保留，修正索引后通过。实际QA的诗怀雅制造预期与旧任务JSON比较两次失败保留；诗怀雅实际贸易+7%，凯尔希精二为制造+2%对照；v2来源结果的3-vs-2独立证明已撤回并补只读来源/实际对照。两次陈群体AP未支持的矩阵失败保留，不默认成功。接续/最终审计0重跑已过游戏请求。武道/陈群体AP/原版/新EXE及完整目标未完成，ACTIVE；客户端2.7.71/190/V070/V077、旧后台未热更，0Android/受保护解码/文件SHA/下载校验/恢复。

[阶段范围](docs/building-control-training-2027-01-01.md) · [验证摘要](validation/control-training-20270101.json)。

[源码历史增量](history/source-updates-7394545.bundle)依赖已保留f85a269检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 冻结中枢群体恢复及玩家消费者

源码4b632bc准备公开上传。2027-01-01中枢群体恢复后台已验证：三条完整来源/显式内部v15，冻结LGD3/谢拉格10/可进驻异格38；R6/学生团旧所有权、旧v14中枢训练及v4烟火/继承/群体保持。33新增5受影响旧共38不同检查最终通过/39执行含1已修QA时机失败；16Python最终静态通过，无早期诊断。三V077各3来源/3+10+38及全局混合时钟、五中枢自然疲劳、JSON分段/学员AP有据。930独立156表实际副本累计10游戏ASGI（9个200含1重放/1注入409）、8完整HTTP delta，谢拉格精零灵知与银灰两人0.1/h、LGD3/异格2共0.25/h、付费银灰新M1、全库晚失败回滚/原键重试、未来AP/ETA改变但既有工作/支付不变、完整user冷启动通过。旧6任务原始SQL/14645他账号直接行/原源及失败副本保持。1实际QA误加原版星熊中枢技能的-45预期失败已保留并纠为-50；原版星熊本版仅训练技能，源码/游戏表不改，接续0重跑已过游戏请求。仅明确QA获取/资格/材料和虚拟时间、3600秒宿舍自然恢复，无AP填充。灵知精二额外贸易、吽额外派系恢复、武道/原版/新EXE与完整目标仍未完成，ACTIVE。客户端2.7.71/190/V070/V077不变、旧后台未热更，0Android/受保护解码/文件SHA/下载校验/恢复。

[阶段范围](docs/building-control-group-recovery-2027-01-01.md) · [验证摘要](validation/control-group-recovery-20270101.json)。

[源码历史增量](history/source-updates-4b632bc.bundle)依赖已保留7394545检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 灵知完整贸易联动及原生URL精二解锁

源码a13995f准备公开上传。2027-01-01灵知精二完整贸易联动后台已验证：每名进驻该站谢拉格成员同时-15%效率/+6容量，完整十人成员及群体依赖、显式内部v16；既有中枢训练/群体/烟火/训练继承等上下文保持。40新增2受影响旧共42不同检查最终通过/45执行含3已修QA准备失败，16Python Ruff通过、无早期诊断。三V077各1完整规则/十人成员、两站3/1成员、精确JSON分段、自然疲劳撤销、旧训练完成/学员AP保持有据。930独立156表实际副本累计12游戏ASGI（10个200含1重放/1跨登录精二不二次扣费/1晚注入409/1旧宿舍未支持501）、8完整HTTP delta与1完整HTTP sync；正常精二扣费、全库晚失败回滚/原键重试、6旧订单保留、扩容新7号订单正常交付一次、进行中8号在疲劳缩容时保留、撤出/返回仅改未来、完整user冷启动通过。旧7训练任务原始SQL/14645他账号直接行/原源与失败副本保持；1实际QA误要求工坊资格不更新的断言失败已修，实际仅灵知phase1→2/level80→1。首次实际初雪单人+自身宿舍恢复未支持，保留明确501及原副本，冻结表核对后换精零极光继续；0重跑已过游戏请求，不将代表选择冒称已支持初雪/崖心宿舍。仅明确QA获取/精一满级/材料和虚拟时间、7200秒宿舍自然恢复，无AP填充。吽额外派系恢复/武道/选定单人宿舍/原版/新EXE和全部模式完整目标仍未完成，ACTIVE。客户端2.7.71/190/V070/V077及数据库0091/156表不变，旧后台未热更，0Android/受保护解码/文件SHA/下载校验/恢复。 补记实际计时：6个接续ASGI含完整QA捕获，5个非重放约17546至43231ms、缓存重放8.386ms；非正式P95，性能问题保持未完成，下一定向剖析新v16操作。

[阶段范围](docs/building-control-trade-team-2027-01-01.md) · [验证摘要](validation/control-trade-team-20270101.json)。

[源码历史增量](history/source-updates-a13995f.bundle)依赖已保留4b632bc检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 共同计时重复效果计算优化

源码ac4bc23准备公开上传。2027-01-02 v16共同计时归一化性能优化已验证：同次完整右极限效果计算后，房间状态全未改变才复用，状态改变继续重算；首次来源/资格、每个未来边界及完整行/引用检查保持，无跨请求缓存。8新增8受影响旧共16不同检查/16执行全部通过，2Python Ruff通过，无静态诊断。三套V077与Git a13995f前身的完整投影/JSON分段、自然疲劳/学员AP和原训练/继承/烟火/群体/贸易来源完全一致。同一930实际156表源保存的两个独立副本串行对照，4个无QA捕获的原生策略URL ASGI均200、两对应完整响应一致；普通单样本23.1425→19.3075秒，带分析器47.1543→34.6811秒、93541515→80490075调用，同693次advance/1164次归一化下效果计算2328→1176次，保留12次必要重新计算。订单/选择/AP/训练/干员/仓库/货币原始SQL及原源保持，只新增本地登录、2收据和revision。初测另外2 ASGI已过成功与cursor断言，收尾QA误用inventory表名失败保留；只读按真实inventory_items/currencies补核，未重跑请求或重建未落盘的普通耗时，另一次workshop_jobs只读表名错误也保留。该比较每模式仅1普通/1分析器样本，性能目标与P95仍未达到；下一继续大的冷历史重放/类型依赖检查成本及全部未完功能，不能把19秒标为成熟性能。客户端2.7.71/190/V070/V077、DB0091/156表不变，旧后台未热更；0Android/新EXE/受保护解码/文件SHA/下载校验/恢复，完整目标ACTIVE。

[阶段范围](docs/building-control-trade-performance-2027-01-01.md) · [验证摘要](validation/control-trade-performance-20270102.json)。

[源码历史增量](history/source-updates-ac4bc23.bundle)依赖已保留a13995f检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 完整校验依赖的批量复核

源码d5e9c21准备公开上传。2027-01-02校验依赖批量读取已验证：同次缓存复核中仅普通映射主键依赖分块读取，随后全部映射字段/类型继续比较；批量未精确匹配仍get复核，缺失引用出现/变更/删除、排序/原键转换行为保持。待写/删除、自定义get及不支持映射回退原读取，无跨请求缓存，不按dirty/主键/旧散列跳过字段。14新35受影响旧共49不同检查/49执行全部通过，3Python静态通过，无诊断。同930实际156表源保存的两个新独立副本串行对照，4无QA捕获ASGI/两对应完整响应一致，普通单样本19.2238→16.4559秒、带分析器35.0749→30.9884秒，SELECT23652→7726；逐依赖字段比较20683次、冷验证get8824次均保持，未减少有效性检查。另外1表级诊断和3实际新v16删单ASGI：全库晚失败409回滚、原键重试200/缓存重放200、1完整delta、删6号一次并保留8号进行中订单/选择、原AP和完整来源保持，整份user冷启动通过；旧7训练任务/仓库/货币和14645他账号直接行、全部原源保持。合计8 ASGI（7个200/1预期409），仅性能空操作及受本次共享校验变更影响的新写入边界，无游玩关卡。每模式仅1普通/1分析器样本，16秒仍未达到性能目标或P95；下一继续主要冷历史重放与所有未完功能，完整目标ACTIVE。客户端2.7.71/190/V070/V077、DB0091不变，旧后台未热更，0Android/新EXE/受保护解码/文件SHA/下载校验/恢复。

[阶段范围](docs/building-validation-lookups-2027-01-02.md) · [验证摘要](validation/building-validation-lookups-20270102.json)。

[源码历史增量](history/source-updates-d5e9c21.bundle)依赖已保留ac4bc23检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 完整字段的同次心情历史读取

源码d9fef0a准备公开上传。2027-01-02心情历史读取已优化：仅同Context/事务/账号复用仍加载的历史ORM对象，每次仍SQL查询全部映射字段与行成员、完整比较原始JSON文本和其他字段/类型，变化/过期/分离/自定义查询或解码器回退标准路径；无跨请求缓存，不按散列/dirty/版本跳过校验。22新5受影响旧共27不同检查最终通过/43执行，含早期15项随扩充文件合跑重复及1修改观察器定向重跑，后续按节点选择新增受影响项；3不同Python文件静态通过、无诊断。同930实际156表源的两独立副本串行4无QA捕获ASGI、两完整对应响应逐类型一致，普通单样本16.6108→13.0158秒、带分析器31.0925→26.8286秒，SELECT7726→7475、JSON解析44281→30205次/5.7232→1.1749秒。215历史转移、693共同计时、1164归一化、20683依赖字段比较及8824冷校验get保持。另在前阶段副本的新5号删单3 ASGI验证156表晚失败409全回滚、原键200重试/200缓存重放、1完整HTTP delta和整份user冷启动；8号部分订单/选择/AP/完整上下文、旧7训练任务/仓库/货币、14645他账号直接行及原源保持。合计7 ASGI（6个200/1预期409）。实际默认解码路径验证后仅补自定义绑定/解码及非SQLite的保守回退门控，两定向检查通过、未重跑未受影响实际流程。13秒仍未达到成熟性能、P95/长期内存未验；下一继续大的冷历史工作及全部未完功能。客户端2.7.71/190/V070/V077与DB0091不变，旧后台未热更，0Android/新EXE/受保护解码/文件SHA/下载校验/恢复，完整目标ACTIVE。

[阶段范围](docs/building-history-reads-2027-01-02.md) · [验证摘要](validation/building-history-reads-20270102.json)。

[源码历史增量](history/source-updates-d9fef0a.bundle)依赖已保留d5e9c21检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 完整单人及自身宿舍恢复的独立来源，尚无玩家消费者

源码d758d6e准备公开上传。2027-01-02宿舍固定单人/自身恢复的独立来源目录已实现，尚无玩家消费者：完整19条（10单人/9含自身）匹配整句，未知附加目标/阵营/小节条件不执行已知前缀，Fraction数值、冻结资格组替换、不可变来源及GameData懒加载已接。27不同新检查/27执行全过，3Python静态通过无诊断，无关已过检查0重跑。三套已验V077各19条/429最高资格查询及初雪/崖心精零完整数值一致，旧固定目录216/539及身份完全不变；已验快照GameData真实加载及缓存属性通过，0SQL/游戏HTTP/新玩家行为。REA明文字段2752-2755确认single.target:string/value:int与all/single分离，仅证明结构、不证明选人算法。公开PRTS历史修订374217/2025-11-06早于资源冻结，确认单体目标与位置/进驻顺序有关，不能逐次投影重新选最低；公开资料并非官方方法恢复。本轮未采用当前网页较新玩法，未读取受保护正文。首次plain工具函数导入位置错误已更正；旧修订关键词被Wiki粗体拆开导致精确子串未命中，后按实际原文确认，未把空检索当无规则。web工具无法访问API/历史页，普通无登录公开API实际200取得元数据及该段，只保存派生事实与短片段，未保存整页。下一实现独立版本化目标锁定/位置变更/满AP边界、全部上下文保留、同步及实际事务闭环；当前初雪/崖心501并未修复，不把来源目录当已可用功能。旧v16、2.7.71/190/V070/V077、DB0091及旧后台保持，13秒性能/P95/长期内存和完整模式仍未完成，完整目标ACTIVE。0Android/新EXE/受保护解码/文件SHA/下载校验/恢复。

[阶段范围](docs/building-dorm-single-2027-01-02.md) · [验证摘要](validation/building-dorm-single-20270102.json)。

[源码历史增量](history/source-updates-d758d6e.bundle)依赖已保留d9fef0a检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 宿舍完整恢复、目标锁定及v17玩家轨迹

源码8c214f0准备公开上传。2027-01-02宿舍19条完整单人/自身恢复已接v17玩家进驻、精确满AP共同计时、保存与同步；旧初雪501在930实际156表副本的游戏URL关闭，崖心及其余同类仅实际目录纯计算覆盖，原版未验。39不同检查最终过（36新/3受影响旧）、44执行含2已纠正QA夹具/断言位置失败，19Python静态最终过；三V077各19规则/27资格、共81场景通过。实际4 ASGI含晚失败全库回滚/原键重试/缓存重放/60秒撤离，2完整delta、9父上下文/旧订单与选择/AP/7任务/货币/14645他账号及旧全局行/cold完整user和SQL保持。60秒Gnosis12600/初雪11100，无AP补给；60000秒纯预测4精确边界、分段相等/封顶/清目标。共享相邻AP预测避免新增一次历史重放；v16完整typed user一致，v17除正常新登录的lastOnlineTs及pushFlags.status前进60秒外全部一致，登录仅3表记账变化。QA尾审计误归属2条null账号日志、漏登录记账/双时间视图及脚本来源定位错误均已只读纠正、失败保留、不重复成功请求。v17单样本sync9.3178秒非性能前后对照/P95，仍慢。多提供者/并列/值单位为明确兼容策略，REA仅证字段类型，不冒称官方算法。目录v2更正highest元数据，19数值/旧216/539/v16不改；2.7.71/190/V070/V077、DB0091与旧后台保持。当前待源码提交及GitHub上传，完整目标ACTIVE；0Android/新EXE/受保护解码/文件SHA/下载校验/恢复。

[阶段范围](docs/building-dorm-target-clock-2027-01-02.md) · [验证摘要](validation/building-dorm-target-clock-20270102.json)。

[源码历史增量](history/source-updates-8c214f0.bundle)依赖已保留d758d6e检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 吽完整LDA恢复、v18与制造ETA接线

源码1c2254d准备公开上传。2027-01-02吽完整LDA恢复后台已验证：独立历史勘误/四人身份/两项数值来源及v18，按同室人数给全体0.05/h与LDA额外0.2/h，显式兼容政策，不冒称官方方法；旧v15/v17、216/539及客户端不改。43不同检查最终过（41新/2受影响旧），51执行含8早期失败：2来源API/中性基础夹具错误、1合法无joint的QA前置误判、5真实制造ETA枚举遗漏新消费者导致的503；完整跟踪后修复，未放宽未知整句规则；独立同路径诊断1次503保留。18Python静态最终过、3导入排序仅格式修正；三既有V077各完整1规则/四人成员报价/双人60秒时钟过，不把身份或报价当其他成员完整技能已支持。930独立156表实际副本5游戏ASGI（3正常200/1缓存200/1预期409）、3完整HTTP delta，60秒宿舍从0自然恢复吽到12600AP、完整进驻、晚失败全库回滚/原键重试/重放/撤出/cold过。10旧上下文/库存4单与8号部分订单选择/旧7训练任务/货币库存/所有旧干员/14647其他账号及原全局行/原源保持；新QA日志明确归属94，旧null全局日志也保留。两人中枢10秒吽-60/灵知-80原始AP每秒，吽离开后灵知-90；无AP补给，仅明确QA取得精二吽，不声称自然精二已验。实际sequence229新60000秒纯预测5精确边界，分段frame/production/rates相同，11上下文保留、自然耗尽/规范零投影通过；0重复已过实际请求。非重放ASGI含完整QA捕获约33.3–45.4秒，不是普通API/P95，性能仍未关闭；多成员完整原生/其他LDA技能和全部模式/新EXE/成熟交付未完成。2.7.71/190/V070/V077、DB0091及旧后台保持，当前待提交上传，0Android/受保护解码/文件SHA/下载校验/恢复，完整目标ACTIVE。

[阶段范围](docs/building-control-lda-source-2027-01-02.md) · [验证摘要](validation/building-control-lda-20270102.json)。

[源码历史增量](history/source-updates-1c2254d.bundle)依赖已保留8c214f0检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## v18同转换固定点复用与慢同步单样本优化

源码561a240准备公开上传。v18慢同步单样本对照已完成：同一关闭930/156表源的独立副本，普通sync 10.0355→9.2348秒（约7.98%），带剖析23.3718→21.6536秒；整份HTTP逐类型相同，230转换和4689 SELECT/逐表计数保持。瓶颈主要是Python重复历史/复制/计时，SQL execute约0.085→0.084秒。仅同一转换内复用实际已算且完整输入=输出的零时长固定点，完整typed bytes含全部字段而非digest；依赖get/嵌套/非零/改变输出失效，保留原完整计算回退，135重复规范计算省去、95仍执行，未加跨请求缓存。34不同检查/34执行（30新/4受影响旧）及7Python静态通过；0无关旧复跑。新增2冷启动坏历史检查与同事务AP/来源/缺引用等拒绝保持。另930实际独立副本3 ASGI验证吽离开后的返回、晚失败156表全库回滚/原键重试/缓存重放、1完整delta及cold整份user/SQL；11上下文/4库存单和8号部分订单选择/AP/旧干员/7任务/仓库货币/他账号/原源保持，无AP补给。准备脚本误把未进驻空字符串当None，首副本在0 HTTP时失败；只改QA前置并用新v2副本，失败完整保留。新cold测试插入位置问题在静态复阅时改正，未带错运行或改产品；无pytest失败。合计7游戏ASGI（4性能+3事务），不重玩旧关。仅各1样本，不是P95/长期内存或完整性能达标；9.23秒仍慢。2.7.71/190/V070/V077、DB0091/v18/旧后台保持；0Android/新EXE/受保护解码/文件SHA/下载校验/恢复。完整模式、原版和成熟交付未完成，目标ACTIVE。

[阶段范围](docs/building-zero-normalization-2027-01-02.md) · [验证摘要](validation/building-zero-normalization-20270102.json)。

[源码历史增量](history/source-updates-561a240.bundle)依赖已保留1c2254d检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。

## 中枢会客及同伴恢复v19与建造训练绑定修复

源码ce9a4ec准备公开上传。2027-01-02中枢会客/指定同伴5完整规则已接独立v19：老鲤25%与魔王15%会客加速取最高，老鲤同阿在中枢时全体0.25/h、魔王同阿米娅时双方0.05/h及精二替换0.1/h；旧216/539、v18与DB0091不改。三既有V077各5完整来源/明确身份和资格已核；新增语义宏守卫另核15实际项，未知整句不截取。48不同检查最终过（44新/4受影响旧）、54执行含6早期失败：4QA观察器/接口误用、2建造遗失教官的真实回归；21Python静态最终过。实际首建会客室409及1独立诊断定位power_ledger.finish_change仍用旧仅学员绑定，修为训练日志完整current_binding，严格位置校验不放宽；空闲/训练中/仅教官、晚失败回滚及错误日志拒绝5新检查过。930独立156表副本v2复用已取得的2个明确QA精二角色，正常建slot_36会客室扣3131×1/无人机10，60秒自然宿舍恢复、普通进驻和明确QA采集附加率后，完整采用/晚失败156表回滚/原键重试/缓存重放/10秒精确AP与采集进度/高档离开退15%/cold通过，v2共7 ASGI/5完整delta；计首失败共8游戏ASGI及1直接诊断，无重复已过玩法。采用瞬间12旧上下文、最终13上下文、4库存单/8号部分单与选择、旧7训练任务/货币/所有旧干员/14647他账号/原源保持，库存仅正常建造扣1材料，0AP补给。新进程60000秒纯预测8精确边界、分段frame/production/rates相同、13上下文及零投影通过，不是两小时原版游玩。REA仅既有清晰字段/类型（会客speed/buff.speed为float、progress为int），非数值算法恢复。同伴疲劳、最高族和wire为显式兼容政策；采集仍用明确QA零附加率，原生自然资格/首次初始化、阿的线索倾向及全LDA团队未完。本轮0Android/新EXE/受保护解码/文件SHA/下载校验/恢复，旧后台未热更；含QA整份捕获的非缓存API约21.9–57.1秒不是普通延迟，性能/P95/长期内存未关闭。客户端2.7.71/190/V070/V077不改，全部模式与成熟交付继续ACTIVE。

[阶段范围](docs/building-control-support-2027-01-02.md) · [验证摘要](validation/building-control-support-20270102.json)。

[源码历史增量](history/source-updates-ce9a4ec.bundle)依赖已保留561a240检查点及前置历史，本包只追加本轮新对象。本次不做下载或恢复验收，旧检查点保留。
