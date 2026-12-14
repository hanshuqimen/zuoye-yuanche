# 活动背景、名片主题及招聘补给

完整目标ACTIVE。本阶段继续此前明确501的act39sign第4日背景、act45sign/act54sign第4日名片主题；同时修正新来源反证指出的act54sign首日招聘补给。上一轮累计签到源码498e5aa→公开MIT bedfb62已上传，为实际进度；本轮不重打旧关、不调用原版/Android/管理界面，不改现用保存或旧发行，不做文件SHA或任何下载校验。

## 具体版本、来源和边界

仍用两实际21/23表v077/rel77.0、77.6.0。三个奖励分别为花圃背景、剧幕和圣境名片，均在具体CHECKIN_ONLY目录第4日；当前日历活动均已关闭，不自动补发。名片不是普通库存，新增来源实体必须引用实际领取记录，与默认外观及用户编辑偏好分开。

字段17838的JsonProperty payload给出根nameCardStyle，17836给出background，16974的selectedId别名selected、16969的unlockTime别名unlock。PlayerNameCardStyle包含componentOrder/skin/misc；skin包含selected/state/tmpl；state的每一主题是unlock布尔、progress二维整数列表、unlockTs时间戳。misc构造器29495的16字节设置showDetail=true，showBirthday默认false。模板读取145440用0为缺省值，直接读取持有状态的unlock；没有把获取期限套成持有后到期。

EditNameCardRequest的flag/content及content.skinId/component/misc/skinTmpl没有额外别名。原版常量35577为/businessCard/editNameCard，flag分别1顺序、2外观、4展示偏好、8模板；2/6的真实切换调用145322包含是否同步切换默认showDetail的判断，未随意猜REST路由。背景沿已有charRotation/updatePreset的BACKGROUND位更新，并须实际拥有。

官方[2024活动公告](https://ak.hypergryph.com/news/7306.html)与[2025活动公告](https://ak.hypergryph.com/news/2830.html)分别确认两个第4日主题奖励；[2025官方主题预告](https://www.bilibili.com/opus/1127676307482607624)说明限时获取。实际nameCardV2Data时间段用于获取说明，客户端145440消费unlock布尔；取得后保留拥有，活动关闭不删除。默认主题只按具体consts/default条目派生兼容基础视图，不据此开放其他主题或宣称完整社交。

本地证据`.cache/gacha-20261213/activity-cosmetics-research-v1/`含字段/别名/常量/具体奖励；cosmetics-consumers-v1与cosmetics-state-v1共19方法、沿已REA恢复的保护变换只读分析，没有新REA进程或运行官方代码。泛用属性读取器的arguments_verified仍为false，别名结论另以构造器、payload及消费者对应，不冒称通用解码器已证明全部属性。

## 当前纠错及实施安排

前一阶段对ITEM_PACK采用普通库存保留政策，尚无原版消费证明。现在具体act54sign反例成立：官方首日直接列招聘许可10/加急许可10，实际itempack_recruit_1的完整固定content恰为这两项，物品classifyType=NONE/sortId=-10000。新领取应发固定内容；不把这一固定包扩展为所有随机材料券或所有礼包自动拆包。

实现时给新固定包领取单独的不可变付款/发放政策与完整内容绑定，继续接受并保留旧v1领取及原包库存，不在升级时转换或补发旧记录。其后续使用缺口继续记录。此次并非重算官方概率或猜物品后缀。

下一新增独立外观来源和名片偏好，更新首页背景拥有/切换、原版名片同步与编辑、固定招聘包的新发放政策及坏档只读准入。当前只有研究依据，尚无本阶段自动检查或原版/新EXE通过证据；各阶段验证、失败及上传回执在本报告追加。


## 2026-12-14 实现、定向检查与实际数据副本

以上研究时的待办已在本节限定范围内实现。0052新增activity_reward_cosmetics和name_card_preferences两张表，外观拥有独立引用具体活动领取，名片偏好另存；默认外观只派生默认拥有，不开放全部主题。背景接原有charRotation/updatePreset，名片接真实/businessCard/editNameCard和nameCardStyle增量，顺序/外观/偏好/模板四位分别处理。获取窗口不作为取得后的拥有期限；条件进度的[[1,1]]是此服务端按声明条件数的完成标记，不冒称官方历史计数。

源码审阅发现名片这种可反复修改的偏好若使用账号级seq收据，重登后复用序号提交不同编辑会永久409。已改为与普通外观编辑一致的会话级收据；同会话同请求重试返回原响应、同序号不同内容409、新会话可复用序号。一次性领奖仍保持原有独立账号/活动/日防重。保存准入还验证已选背景确实拥有，坏来源/偏好/外键/缺表均在迁移写入前拒绝。

新固定包领取采用activity-checkin-fixed-pack-v2，保留原始奖励模板并绑定完整固定内容；响应及入库展开确定物品，禁止未知引用/递归包/非普通固定内容，溢出或失败全事务回滚。0051旧v1领取和原包库存保持，不补发、不转换；旧包后续使用仍未实现。此处只证明有具体固定定义的签到包，未推广成随机材料券或所有礼包。

44新增不同检查与28受影响旧检查共72不同通过，五批75成功执行；不是单批72全绿。首次cosmetics-checks-v1因未先创建basetemp父目录，32项在夹具前报FileNotFoundError（d38601/1）；未运行产品逻辑，原XML保留。新目录v2的32过b5b109/0，v3定向12过1e508b/0；旧LOGIN_ONLY25及签到3项共28过939c88/0；拥有准入2过5f1cc9/0；编辑会话范围1过a8e5a8/0。17相关文件最终Ruff34fdd7/0；三处import排序已定向修正，初始结果保留。只读定位曾拼错两个不存在的脚本/模块路径，改用rg实际文件，不补造运行。聚合证据.cache/gacha-20261214/cosmetics-checks-summary-v1.json。

两实际21/23表v077配置均从上轮103表QA副本复制升级：只增两空表并改版本戳，旧103表其余全部列/行不变。仅继续此前未支持的act39sign/act45sign/act54sign第4日三槽，领取花圃背景、剧幕/圣境名片；沿原始已赚取签到日，不手写拥有或领奖。每档11 ASGI（3领取/3切换/3原序列重试、1新账号首日固定包、1活动结束后编辑），两档22请求均200。act54sign新账号自然首日实际增加招聘许可10和加急许可10；原QA账号旧v1领取及原包数不变。每档105表全部列/行cold与新目录SQL完整Runtime恢复、完整用户视图相同，81070终态41370d/0，证据cosmetics-runtime-v1/verification.json。

晚加拥有背景准入后，另从上述两档复制只读续核，0HTTP、0重领，105表所有列/行保持且真实拥有背景与名片准入通过84055终态11cd07/0（cosmetics-ownership-actual-v1）。编辑会话范围另各4 ASGI：200重登复用序号、200同会话重试、409冲突全表不变、200再重登新编辑；没有重领旧奖励。两档再各105表cold/新目录恢复与完整视图一致，44938终态374fc0/0（cosmetics-edit-scope-actual-v1）。本阶段合计30 ASGI，28预期200/2预期409。

当前日历上述活动均关闭，检查使用明确历史QA时钟且获取资格来自原实际签到记录；不是当前官方活动开放或原版画面验收。0原版/Android/管理输入、0重打关卡、0现用保存/旧发行修改、0新REA进程。官方客户端/资源/表/存档/凭据均未进入Git；不计算文件SHA，不做远程文件回读、下载校验或下载恢复。完整邮件赠券/特殊券使用/专用管理页/新EXE、全部高级玩法、基建社交、断网Golden/两小时/性能/HarmonyOS仍未完成；REA并未覆盖全部函数。下一及时公开本批，再继续未完成自然奖励来源。


2026-12-14 活动外观源码5df7660ef0494658f534b720b821c44e993cebfd已上传Public MIT mainf54191f6ff22d5eddb72d3df7acf279a1422e7e6，tree6358837b3dfb3bb684e725f9304c90d01633e570，父bedfb62。38对象/30新blob/43新Git对象扫描、1199源文件/513完整提交、3605489字节增量，单次非强制CAS成功。原始blob批次、tree/commit/ref回执及publication-result.json位于.cache/gacha-20261214/public-checkpoint-cosmetics-v1；upload-latest旧raw保留后轮换。44新/28关联72不同检查、双档30ASGI/105表cold与新Runtime恢复、首32夹具父目录错误、会话级名片编辑修正及原版/新EXE/完整目标缺口均已公开。仅实际上传回执，无文件SHA/远程文件回读/下载校验/下载恢复，不冒称远程恢复通过；旧最后验证指针/旧备份/失败/存档/发行/Git历史保持。此晚到回执下个实质检查点收录，不递归纯回执发布，完整目标ACTIVE。
