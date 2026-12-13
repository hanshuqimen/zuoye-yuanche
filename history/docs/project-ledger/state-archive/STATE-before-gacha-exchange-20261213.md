# 当前状态与按需入口

2026-12-13 用户要求总结已实现与未实现，当前[完整功能概况](FEATURES.md)已按实物更新。Git HEAD432a2ae/公开上传回执b23f9f0保持；119期既有寻访加26期限定共145规则、46条券物品规则不混同。限定/限时券后台检查与两实档本地恢复已过，但本批无新增原版/新EXE；契约及参数模型兑换所实际路由尚未实现，仍研究商品与消费者。高级模式/基建/社交及最终验收缺口保持。本次只核对记录与源码并更新汇总，没有新游戏功能、重复测试/游玩、文件SHA或下载校验；这次汇总在已上传源码之后，下一实质检查点收录。

限时券源码432a2ae已上传 [Public MIT mainb23f9f0](https://github.com/hanshuqimen/zuoye-yuanche/commit/b23f9f08295834762e3111f6b4375d32ff4cdabb)，树beba0eb/父0abf626，32对象、1151源文件/507提交、3113194字节增量，单次非强制CAS。a1f62d/0，证据.cache/gacha-20261213/public-checkpoint-timed-vouchers-v1/publication-result.json；upload-latest保存旧raw后更新。仅上传回执，无文件SHA/下载验证/远程文件回读/下载恢复；旧最后验证指针与旧备份/发行保持。本晚到回执下个实质点保存，下一契约交换所真实商品/协议；完整目标仍ACTIVE。

2026-12-13 当前[限时寻访券](../headhunting-vouchers-2026-12-13.md)0048独立发放/花费/作废来源，单抽useTkt4+itemId、十连combine9及混合、consumable投影/防回拨已接。33新+4受影响关联=37不同检查过，d21259/0、ebf62f/0；11Ruff0e293b/0。两实际档各46条（25限定十连、12专用、9联动），各6ASGI（5正常/1联动501）、0047加一空表/旧96表保持及97表cold/新目录Runtime恢复已过。第二档恢复v1仅因旧4账号日历刷新字段及revision发生明确预期变化而失败，全部失败保留；v2按当前时钟/目录精确派生完整97表并逐字段核对，e60ae1/0，0重跑第一档/原12请求。最终证据.cache/gacha-20261213/timed-voucher-recovery-v2/verification.json。本批待及时公开，联动抽取、自然赠券、交换所/原版/新EXE仍未完。完整目标ACTIVE，无在途进程；更新前state-archive/STATE-before-timed-vouchers-verified-20261213.md。

完整原版客户端本地后台目标 ACTIVE，尚未成熟交付。[功能概况](FEATURES.md)保留全部系统及未完成范围。full access/network/never 有效；新增文件仅在本项目，Python 先 tools/env.ps1，每个 pytest 新目录；禁止新算文件 SHA 或任何下载校验。旧存档/失败/发行/Git 历史保留，不恢复已取消剿灭，不重打旧关。原生旧 Esc 停止仍未归还。

当前[限定寻访](../headhunting-limited-2026-12-12.md#限定抽取交易消耗品与独立领取)已从目录推进到源码交易。0047 三表，独立保底、普通支付、每日04:00免费/useTkt3、每抽一契约、300次独立额外领取及增量已接；额外不改普通历史/保底/契约。每账号/池/日免费来源和计数防并发/丢行/回拨。契约按真实兑换期作为 consumable lot 同步，到期按实际 LMTGSToEPGSRatio=6 换 EPGS_COIN 一次；4006实际为采购凭证，早期误记已撤回。lot键1与新seq重复额外领取409为明确本地策略。

目录44、交易30、受影响缓存回归2，共76不同当前检查有分阶段通过证据，非单批76全绿。35目录+17 setup errors、17通过+1跨日全状态断言失败及其定向失败保留。跨日失败源于中间全同步更新理智时间戳；新/旧gacha都收敛，新实际基线完整相同。新增文本损坏/在线503和0046迁移三项2c0bb2/0，13文件Ruff8a6a78/0；缓存回归d3f082/0。具体XML及终态由阶段报告定位，不重跑未受影响检查。

两实际21/23表档各145规则，新26 LIMITED精确绑定窗口/币/权重/兑换期/比例，原119业务对象保持fff5f2/0。四具体配置 LIMITED_61_0_1（v1额外）、50_0_1（v0额外）、14_0_1（v0无额外）、16_0_1（免费0）各新QA档。各43 ASGI，普通抽取301/11/11/10，额外不变保底/历史/契约，模型1806/66/66/60；cold和各96表完整新目录Runtime SQL恢复通过。会话31308实证终态0/f1aa5b；证据.cache/gacha-20261212/limited-runtime-v1/verification.json。0新原版/Android/用户保存/EXE，没有文件SHA或下载验证。全26在当前日历关闭，测试使用明确历史QA时钟，不强改官方开放。

消费依据是既有REA恢复变换的选定静态方法和属性，不是新REA/Ghidra/Hotfix/原版输入。LMTGS33为消耗品，EPGS34走普通库存；ListDictConverter对象键值及shop ls别名已核，属性v1缺无属性项失败及v2修正保留。尚需专用券、兑换所商品、原版原生验收与新发行。下一继续这些真实寻访缺口，完整其他模式目标不缩减。

此前35普通单UP早已接，四类共119规则；早先“84/单UP未做”汇总已更正，未重跑旧89。主线四章73领取/三暗探、过期许可证过滤与明确本地GM缓存来源保持；官方旧高环境补偿/EASY数量/有效期许可消耗等仍缺。[缓存](../mainline-cache-claims-2026-12-12.md)、[暗探](../mainline-record-missions-2026-12-12.md)、[许可证](../mainline-expired-permits-2026-12-12.md)。

本轮源码820db5d已上传 [Public MIT main0abf626](https://github.com/hanshuqimen/zuoye-yuanche/commit/0abf626d2672e133e68a078f34808e0080185203)，树2165d7d、父812dad1，33对象/1144源文件/506源提交、增量3275463字节，仅单次非强制CAS上传回执。69f512/0，证据.cache/gacha-20261212/public-checkpoint-limited-transactions-v1/publication-result.json；upload-latest已保存旧raw后更新。没有下载/回读文件/下载恢复或新文件SHA；旧heartbeat/local latest保留历史最后验证点d175f99→a2762cb，不代表当前上传点。本段晚于包，下个实质点保存，不递归发布纯回执。

旧Windows仍dist/releases/20261206T100445.800684Z-cacf8679，业务5e1a05b/schema0042，不含后续源码。原版/管理视觉、断网Golden、两小时/完整性能/HarmonyOS和所有列举模式完整交付未完成。当前没有在途测试、REA或服务。更新前原文state-archive/STATE-before-limited-transactions-verified-20261212.md，更早证据/需求由INDEX定位；最新目标sources/objective-2026-12-12-no-download-verification.md。
