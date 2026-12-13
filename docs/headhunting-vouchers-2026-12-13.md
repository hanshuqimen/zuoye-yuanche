# 限时寻访券

完整目标 ACTIVE。本阶段继续原版客户端后台寻访，不重复旧战斗或已过且未受影响检查。所有新文件仅在项目；无下载或下载校验、无文件SHA。上一限定交易源码820db5d已上传Public MIT main0abf626，仅上传回执。

## 匹配数据和消费者

冻结v077/rel77.0、77.6.0实际21/23表各46条券规则：25 LIMITED十连、6 EXCLUSIVE单抽/6十连、1 LINKAGE单抽/8十连。目录来自gacha_table.limitTenGachaItem、normalGachaItem、linkageGachaItem，类型来自实际item_table，具体endTime和后两类gachaPoolId/isTen必须一致。两档新目录读取通过52bfb3/0。没有根据LIMITED物品名数字补造池ID：原行无pool字段，GetValidLimitTenGachaTktEnumerator也无pool参数。

既有REA保护变换的六个新选定方法：M27408（188字节）、116160（924）、136618（996）、136620（784），6cc39d/0；M136615（340）、136619（568），274dc5/0。后者在序列化CombineGachaItem id/count后明确发送useTkt=9；前者从单抽policy.limitTktId发useTkt=4。请求字段沿用已核SingleRequest.itemId和TenRequest.itemList，不将支付策略枚举直接当wire值。冻结ItemType对应LIMITED_TKT_GACHA_10=35、LINKAGE十连39、EXCLUSIVE单83/十84、LINKAGE单94，同页金/玉/凭证控制和CONSUMABLE_ITEMS共同约束；五类均走consumable。证据.cache/gacha-20261212/limited-voucher-callers-v1、v2、voucher-enum-candidates-v1.json。未重新导入REA/Ghidra/验证APK成员、Hotfix或原版输入，不声称完整逆向。

## 源码实现

新增0048 timed_gacha_vouchers独立来源表，记录明确发放、花费、过期及具体版本/规则，不从旧余额推算登录/活动赠券。Context统一入库/余额；sync只在consumable的稳定本地lot键1投影，普通inventory排除这五类。到期清零并保存作废数，不兑换参数模型；时钟回拨不复活已作废券。旧非零平面余额无独立来源时，升级前只读拒绝，不能自动伪造赠送时间。

单抽useTkt4必须明确适用单抽券和itemId；十连useTkt9由服务端计算每项能支付的抽数，校验具体池/类型/有效期/总额/重复项，允许普通支付与有效专用单抽券组合。限定十连券只绑定LIMITED类型而不猜池号；EXCLUSIVE/LINKAGE严格匹配明示池。LINKAGE抽取规则本身仍未接，券库存支持不代表联动池可玩。自然登录/活动赠券来源与契约交换所仍未完成，本批只使用明确QA发放。

33新组件检查通过，309144/会话37676终态d21259/0；覆盖并发/重试、实际单/十连与混合付款、不同LIMITED池、错误池/类型/数量/重复项、精确到期边界/回拨、账号隔离、收据失败完整回滚、cold/新目录完整Runtime SQL恢复、五种只读坏档拒绝、0047加表及无自动赠券、目录损坏、库存溢出。11文件Ruff0e293b/0。首次pytest父目录尚未创建导致basetemp setup error 8cfad7/1，未运行业务；仅补项目内父目录后用新v2目录通过，失败XML保留。首次Ruff仅import排序dd0218/1，已修。

当前待实际双数据/0047旧保存加表保留和代表API、新共享回归、及时上传；0原版/Android/用户存档/新EXE。不得把33项QA或46条目录当全部原版寻访已验。

## 实际配置、旧保存和恢复

两实档各46规则，复制上一已验0047的QA备份后仅新增1表；96个旧表业务行严格保持，新的券表为空，不自动发券。实际新QA明确发放 LIMITED_TKT_GACHA_10_6101 于 LIMITED_61_0_1，SINGLE_49_0_1的单/十连专用券，以及LINKAGE_77_0_1的单/十连库存。每档6 ASGI（5正常含原seq重试、1预期联动抽取501）：限定券十连发10契约且不扣玉；普通单抽、券十连和2券+4800玉混合共21抽；到期库存归零，不产生模型。联动券库存可保存，不冒称联动抽取可用。

第一档cold与97表新Runtime SQL恢复直接一致。原v1完整执行先完成第二档6请求和cold的三个新账号视图，随后对备份原始97表与恢复后行做完全相等比较失败，9183实证0abfa9/1，失败现场完整保留。683ea9/0差异定位只有旧账号1–4的 player_profiles.revision 与 crisis_v2_accounts.next_refresh_ts，均无新增领奖/库存/历史/分数变化。实读 crisis_v2.initialize 与 StartupInputs.initialize_crisis_v2：启动会对所有账号按当前固定时钟刷新，原API流程只刷新正在使用的新账号。此处当前时钟1789675200，匹配历史合约目录current为空、next_refresh为0；旧四账号尚留1700553600，启动正好更新为0且revision各+1，不是券来源或SQL恢复丢失。

只补第二档恢复的v2，未重跑成功第一档或前面的12请求。依据具体时钟和目录计算完整预期97表，明确对这四行刷新字段和对应revision执行精确派生；没有跳过表或列。原cold数据库和新目录恢复后每个字段均与此完整预期相同，三个新账号投影、31新抽取/4真实收据也保持。85955实证e60ae1/0；最终两档结果.cache/gacha-20261213/timed-voucher-recovery-v2/verification.json，初次失败在timed-voucher-runtime-v1。旧96表“升级前后不变”与“恢复时按日历更新旧元数据”是不同步骤，不混淆为备份原始每个字段不变。

4项受影响共享回归ebf62f/0：限定普通十连/重试、每日免费/回拨、0046至当前加表保持，以及旧缓存并发领取。当前33新+4关联=37不同用例通过，未重跑此前76全批或旧关，11文件Ruff0e293b/0。全部源码和本轮真实失败准备及时公开；自然赠券、原版、联动抽取、交换所、EXE和完整游戏目标仍未完成。

源码432a2ae2cd4d71b9dc390c8524bc53a5f3e937e9已上传 [Public MIT mainb23f9f0](https://github.com/hanshuqimen/zuoye-yuanche/commit/b23f9f08295834762e3111f6b4375d32ff4cdabb)，树beba0eb7c5f853236f29fa575fe020c684686065、父0abf626。32上传对象/24新blob/37新Git对象扫描，1151源文件/507源提交，history/source-updates-432a2ae.bundle为3113194字节、配原d40基包。逐对象回执后一次非强制CAS成功，a1f62d/0；只读上传前仓库/分支元数据，没有远程文件回读、下载校验、下载恢复或文件SHA。upload-latest保存旧raw后更新；旧历史包/最后已验证指针/用户保存/旧发行保持。本段晚到回执下一实质点收录，不递归纯回执发布。完整目标ACTIVE，下一契约交换所真实来源，不默认按星级推价格。
