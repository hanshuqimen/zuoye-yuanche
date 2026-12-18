# 好友助战接口与接入记录

完整目标仍 ACTIVE。本阶段接尚未实现的社交/助战依赖，不重复已过关卡，不修改现用保存，不恢复已停止的原版输入。源码实现、后台验证、原版和发行分别记录。

## 当前静态依据

- 复用此前 REA 恢复的同版 libtprt 方法页变换，读取既有本地 ELF、元数据和 SQLite 索引；没有新 REA/Android 进程、官方账号或浏览器凭据读取，没有计算文件 SHA 或下载校验。
- M119743 的 MsgBundle 路径字面量为 `/quest/getAssistList`；发送方法规格 289758 的泛型响应为 `GetFriendAssistCharListResponse`。请求为 profession、askRefresh、currSquadId；响应为 allowAskTs、assistList、starFriendAssistList。
- M145359 的路径为 `/social/setAssistCharList`，方法规格 289945 的响应为 `SetAssistCharListResponse`，该响应仅继承 player delta；请求列表元素为 RequestAssistChar。
- RequestAssistChar 的 ShouldSerialize 四分支与普通编队相同：currentTmpl 为空使用 skillIndex/currentEquip，否则使用 currentTmpl/tmpl。字段属性明确给出这些 JSON 别名，不能发送 S_ 或 m_ 字段名。SharedCharData 的别名为 skillIndex、skinId、skills、currentEquip、equip；技能项只包含 skillId/specializeLevel，两个 override 字段带 JsonIgnore。
- SquadFriendData 继承 FriendCommonData，另有 assistChar/assistSlotIndex；SquadAssistData 另有 assistSlotIndex/aliasName/assistCharList/isFriend/canRequestFriend/isStarFriend。PlayerSocial.assistCharList 为 PlayerFriendAssist 列表；该类型继承 PlayerSquadMemberProto。
- 实际 V077 导入数据包含 friendAssistRarityLimit=[4,-1,-1]、maxSquadAssistDisplayNum=9、baseMaxFriendNum=115、maxStarFriendNum=5、charAssistRefreshTime 为04:00/16:00。这不证明接待室解锁、主动刷新冷却或战斗限级规则，后者须独立核对。

## 失败与边界

早期 v1 没有 bindings.json，当前也无相应 Python 活进程；不能补造成功。v2/v3 只尝试 XOR 的读取在额外编码的助战字面量定义失败；v4 已用既有 AES/CBC 文件变换正确解码，但旧正则不允许路由开头的 `/`，拒绝真实路径。v5 依据完整有界、连续 UTF-8 字面量表读取并与已知 confirmMissions 正控制对应后成功。失败目录和日志全部保留。

当前战斗源码仍明确返回 CRISIS_V2_ASSIST_UNSUPPORTED；只有 friends/support_units 数据模型，尚无完整社交玩法，不能因为 DTO 已定位就标记助战可用。当前先接拥有者的助战发布及公共列表，再以服务端保存的候选和开战快照接战斗，禁止相信客户端自报等级/技能/模组。

## 同轮危机剩余研究

- 新补读此前未线性解码的消费者共363方法/95,656字节，当前默认视图仍不能证明 PlayerCrisisV2Season.coin 的后台语义，不把它擅自等同 shop.coin。
- 现有五季 long-term 图集各只有 achieve_title_img、battle_finish_bg、achieve_map_bkg 三张精灵，没有活动入口和十个季节图集名称。不能改名伪装为 entry_res_holder/season_atlas_res_holder；这只说明这五个本地包不足，不证明其他来源不存在。
- 一批四个精准网页查询未找到所需包；公开参考项目 assets 元数据只列25-12-09样本和cache，指定较早日期的 assets 提交查询返回空。未进行文件重下载或下载比较。

## 本地证据与下一步

`.cache/crisis-20261218/` 下的 common-assist-consumers-v1、common-assist-route-v5、common-assist-set-route-v1、common-assist-dtos-v1、common-assist-attributes-v1、common-assist-publish-consumers-v1；原始本地客户端派生内容不提交。

危机剩余研究为 crisis-remaining-consumers-v1、crisis-atlas-research-v1；后续核对发布槽位规则、共享角色序列化和时间转换，实施拥有权校验、持久化、同步及针对新功能的事务检查。原版、新 EXE、完整好友/助战及最终全部目标仍未完成。


## 发布和候选列表源码及验证

已接两个原版路由、拥有权和整份替换事务、稀有度/技能/普通模组限制、独立形态选择、social.assistCharList全量/增量、清空和冷恢复。发布不改变干员默认技能/装备/形态，不发放干员或材料。0058新增support_units的module_id/template_state及独立assist_refresh_states表，0057与更早受支持版本采用加列迁移；启动和恢复前只读校验旧助战拥有权、唯一性、槽位、技能、模组、形态和刷新时段，坏档不写入。

公共列表仅从其他本地账号已发布的真实拥有者数据组装白名单字段，不采信请求自报等级/技能/装备，也不把数据库profile整包公开。支持职业筛选、空列表、普通/星标视图、九项上限与轮换、导入表04:00/16:00自然刷新、同序号重试和冷却持久化；反向调时不免费主动刷新。

原版PlayerDataRequestHandler .cctor M29593在0x402ce14构造DateTimeJsonConverter，并与BoolToIntJsonConverter/ListDictConverter加入实际序列化设置；M29583返回该设置。M32797/32798继续核读取整型转非零布尔及写入；请求askRefresh接受0/1及布尔，其他值严格拒绝。首版strict bool会拒绝原版0/1，已按本证据纠正；早先“1非法”的阴性测试不保留为正确结论。SharedCharData.TmplData的selectEquip/equips属性分别明确为currentEquip/equip，override同样忽略，CharEquipInfo只有locked/level。

37新、2受影响旧迁移检查，共39不同当前检查均有通过证据；五批44执行43成功、1历史夹具断言失败。第一批29项中28过，形态断言把发布请求与PlayerFriendAssist继承返回混淆；只补失败1，再补4整数布尔/4关联非法请求、4新增事务/上限/装备/计数边界和2共享旧迁移，不重复全套。9Python Ruff通过，最后新测试再次Ruff过。各终态与范围见.cache/crisis-20261218/assist-validation-summary-v1.json；未使用旧测试中显式文件SHA/归档校验分支。

实际93031 V077的独立副本新增三个QA账号，从其初始化已有干员发布，不手工制造模组/赠币或修改旧账号。20 ASGI中14正常200、6预期拒绝（拥有权404、未解锁技能409、未知模组404、主动刷新冷却409、未知职业400、冷重启后冷却409）。六拒绝逐次完整112表回滚，正常修改完整delta相符；三冷收据重放保持，原111表旧列业务行/回执全部保持，训练/模组/编队/币及库存不变，112表cold和项目内新目录SQLite副本恢复、三个完整用户视图相符，源副本逐行未变。终态34ce44/0，详细证据assist-transactions-v1/verification.json；owned-qa-actors.json为仅本地的自有QA认证，不提交。

## 明确的本地策略与尚未完成

当前将游戏表定义的所有助战槽位作为本地可配置槽位，主动刷新60秒、排序/确定性轮换为明确本地策略，不称接待室解锁或官方匹配/冷却已逆向。好友备注/星标只读取既有本地关系字段；没有完整好友申请、搜索、删除或虚拟好友流程，canRequestFriend明确关闭。共享危机战绩和特殊看板字段尚未接齐。

危机合约助战开战仍明确501，尚未接候选持久绑定、客户端选择修正、不可变助战战斗快照、日志身份/技能/模组校验、结算与战绩。原版自然消费/新EXE/接待室联动未验，有限后台验证不等于完整社交或全部玩法完成。下一先保存源码公开检查点，再继续这条战斗依赖链；完整目标ACTIVE。现用保存、旧失败/发行和Git历史保持，没有新Android/管理输入、文件SHA或任何下载校验。

## 公开检查点

2026-12-18 助战发布/候选源码6b36cab已上传Public MIT mainc3cea1e，tree2899cf5/父ded6932。30上传对象/1279自有源码/525完整开发历史、3504632字节历史包，35新Git对象/22新blob及路径/凭据样式扫描过。blob批次/tree/commit/ref实际回执及publication-result.json位于.cache/crisis-20261218/public-checkpoint-assist-discovery-v1，单次非强制CAS成功。39不同检查（37新2相关）、44执行43成功1历史夹具断言失败和原版整数布尔阴性更正、9Python Ruff、实际V07720ASGI/14正常6全112表预期回滚、三新QA初始干员、原111表旧列/回执和训练/模组/编队/币/库存保持、完整delta/三冷收据重放/112表cold与新目录本地SQL恢复范围已上传。全槽开放/60秒刷新/排序是明示本地策略，危机助战借入仍501，好友/接待室/原版/新EXE及全部目标未完，ACTIVE。0新Android/管理输入、文件SHA或下载校验，仅实际上传回执，不冒称下载或远程恢复通过。upload-latest保留旧raw后轮换，旧heartbeat/保存/失败/发行/Git保持；晚到回执随下个实质点收录，不循环发布纯回执。
