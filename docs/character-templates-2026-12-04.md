# 角色替换形态（2026-12-04）

## 开始与依赖

本次继续替换形态：已核干净7022e02，上一目标回合为progress（新Windows后台验证及初始源码9dc0ff2真实公开恢复）。当前发现18/20表均缺char_patch_table且基础character_table不含两阿米娅形态；从原固定a550f5e镜像取得48761字节/SHA d1850d5aeec1a9246a0531e88c167e66745644957662c8272fc764f54904c57e，version与v077匹配，保留baseline不激活。新REA21859实际0，13方法3312字节、status/close/wrapper16576/child13116 wait0/输入保持；路由槽实解charBuild/changeCharTemplate，两字段声明已核。下一先补patch目录及模块父形态引用的导入/verify，再推进独立状态/切换/解锁和编队战斗，当前尚无新成功接口/DDL/EXE/UI。见[本轮](../character-templates-2026-12-04.md)，私有template-character-contract-v1及rea/mcp-character-template-20261204-v1；原STATE raw见state-archive/STATE-2026-12-04-before-character-template-contract.md。

原版/Android按此前Esc停止保持，本批仅本地冻结静态REA和公开固定数据镜像读取，不读玩家/Hotfix/官方认证或现用保存、不进入管理页面。缺表不退成默认开放；新匹配数据准备在项目内新缓存/兼容配置，旧资源/保存/指纹和发行物保持。完整后台/所有模式和最终验收目标未完成。

已核PlayerCharacter有currentTmpl及tmpl字典；PlayerCharPatch仅含skinId/defaultSkillIndex/skills/currentEquip/equip，角色等级/阶段/信赖/潜能/通用技能等级在共享主对象上。M28655 GetCurSkills显式将currentTmpl传入GetSkills；GetEquips/GetEquipId/GetSkinId遇null参数时取currentTmpl，再从对应patch读；空形态则读主对象。M28660/GetVoiceLan分别仍读共享masterDict/voiceLan。SafeTmpl只是字典indexer，不推断null总能当主形态；IsTmplUnlocked是ContainsKey，HasMultiTmpls是条目数>1。generic槽绑定get_Item/ContainsKey已从methodSpec和本版索引实读，未用未知返回类型填伪代码。

M171019 OnClickTmpl创建ChangeCharTemplateRequest并送两字段；路由slot0xc0a09e8→0xc60d6b0/tag0xa000cb13→literal25993为charBuild/changeCharTemplate，复核完整36250字符串的独立derived view SHA。响应声明无自有字段，callback读取更新后角色皮肤/视图。M111668只更改编队模型当前形态，不证明批量同步改写服务器编队。13函数3312局部字节非完整镜像/动态Hotfix还原，未知下游和Ghidra限制保留。

数据来源固定提交[a550f5e的char_patch_table](https://github.com/Kengxxiao/ArknightsGameData/blob/a550f5e048bb94e7cdefc6eb97a4091f0c4c7add/zh_CN/gamedata/excel/char_patch_table.json)，是公开版本化镜像，不是官方服务器抓包/授权依据。infos一组含主阿米娅及两个模板，patchChars两项、unlockConds两项、展示详情三项。两条件各为指定主线PASS及unlockTs0；还未据目录声明证明当前账号已通关、当前开放、解锁发放或原版切换可玩。

## 补丁表导入缺陷与新目录

前测968cee实测：含不存在stageId的char_patch_table被import_data接受且写缓存。现新增CharacterPatchCatalog，四段结构与每个显式条件均验证；空/缺/未知条件不解释为免费，阶段/技能/精英及通用技能/专精材料引用检查，展示/分组/默认/重复/跨组和主角色覆盖拒绝。条件仅保留stageId、所需星数和unlockTs，不宣称已观察到官方服务端解锁发放。保留目录定义副本、只读映射及冻结数据类；调用者更改返回定义不污染原规则。新增独立character_template accessor，基础characters及可获取干员不加入两个模板。含补丁表时ModuleCatalog额外核tmplId的父角色，旧缺表版本仍按已冻结行为，不改旧指纹或强行宣布模板已实现。

34新/82关联，116不同当前例有通过证据；113单批通过（a9041e），后增三项重算表SHA/总manifest与新目录后的坏关卡/技能/模组形态verify均拒（ba0309），不是单批116。五阶段175执行：前测1失败；首次27中26过/一中文错误匹配夹具失败；修后31过；关联113过；新增verify3过。d55a96缺表正确GAMEDATA_MISSING却不含断言的中文“数据表”，改为核错误code，未改缺表拒绝。Ruff新增import排序一处已修，完整失败XML保持，不为补文档复跑通过项。

公开固定48,761字节patch表rawSHA d1850d5aeec1a9246a0531e88c167e66745644957662c8272fc764f54904c57e，version原文与v077一致；在两个新项目子目录复制旧18/20表、加此表并独立import/verify，所得19表a90541b4310f3578e370526865ad2a56eef4a579c11fc42000f8233092249d2a与21表acbfb7ad1496613c75df7f89b0ba5cb3f526e8ca9ad49d7ef7ea4397661f2ed5。全部旧18/20语义SHA、19/21文件rawSHA保持，4模板模组父引用核对，无现用保存/profile改动。三种形态共享50/70/80阶段上限；主3技能/模板各2技能；目录一组、非主定义2、展示3，不算额外可获得干员。

具体解锁关卡main_08-16为MAIN/NORMAL/NONE，而main_14-20为MAIN/NORMAL/ALL，后者是已有普通准入只接受NONE时的重要差异，不能按前者推广；本批保留原数据和未支持分组问题，不把ALL改成NONE或假装自然通关可达。两条件静态要求为PASS（既有转换1星）/unlockTs0；没有读取任何账号进度、判定当前开放或完成发放。新缓存client_verified=false，不自动替换已验收旧配置。

证据.cache/crisis-20261204/character-patches-{before-v1,after-v1,after-v2,related-v1,verify-v1}.xml、character-patches-check-summary-v1.json和character-patches-real-import-v1/verification.json。原表/派生数据/缓存仅本地，提交范围自有目录实现/测试/报告。下一独立状态/切换及自然解锁接线仍需完成；本批无新DDL、游戏成功路由、原版/Android/UI或Windows候选。

最终质量0809f7实际0：Ruff/空白通过，另对有效补丁与空rarity做直接探针（不计入pytest数量），空值拒绝；未为此复跑82既有例。私有character-patches-quality-v1.json。

## 独立状态与切换实现（定向已过，关联待验）

目录源码已保存16bf130本地回滚点，尚未公开。新增0041_character_templates，主Operator追加nullable current_template，OperatorTemplate保存独立skin/default_skill/current_module/unlocked_at/gamedata_hash，OperatorSkill仍按同实例/skillId共享专精来源，成长/阶段/信赖/潜能/通用技能等级仍在主角色。0040→0041为增量，老stamp路径统一补新schema后再打版本；旧0040仍在known/current集合，不触发老肉鸽父表重建。新版本缺列/缺表或坏形态状态在只读preflight拒绝，不通过迁移修补当前坏档。

严格/charBuild/changeCharTemplate两字段复用Runtime事务、完整delta与收据；当前基础形态仍存主对象，tmpl字典按原字段复投其视图，已拥有附加形态独立skill/skin/equip，不改全部编队。资格按每条stageId/required_stars/unlock_at全部满足的明确本地政策char-patch-stage-and-time-v1协调，非官方后台逆向结论；无规则/默认皮肤缺失不免费默认成功。新增记录带当前GameData hash，事件保存实际星数/要求/时间与policy；已拥有不因回退星数/时间撤销，重复请求不重复发放。sync与mutation action后协调，进度与新形态在同delta/事务内；没有原生自然解锁或官方授权数据。

22定向通过：选择/冷启/严格输入、三种不足条件、单次资格及单调时间回退、同事务自有进度与形态delta、八种坏档只读拒绝（含空指针无记录）、晚期500回滚新增角色技能/解锁/选择/收据、独立备份及0040迁移/中途异常schema和版本回滚。当前只后台夹具，关联旧模式/迁移回归、真实19/21表的切换和源输入保持还待。

首559699真实501保留；首次修后9中8过/1败（42372d），QA在旧sync后用SQL改了关卡却把旧快照当本请求before，导致缺关卡delta的错误断言。改成资格之后先sync的合法before，并另以真实Runtime.mutate的自有进度写入验证首次发放和关卡共用完整delta，未修改生产delta逻辑。6dc267 pytest22实际0，但同调用Ruff有sqlite3中段import的E402；修后fde792 Ruff/空白实际0，原输出保留。commentary一度误称技能字典导入错误，随后明确更正为测试sqlite3导入位置。

当前member_snapshot对active替换形态仍明确501，避免拿主形态阵容/技能数据假装新形态可战斗；这是待继续接线的临时边界，不能作为最终交付范围。独立模板模组解锁/选择、模板外观操作、原版编队/战斗/回放、各高级模式和通知仍待；无新EXE/UI/Android。下一完成关联存档回归和两真实新数据切换，然后继续这些完整形态依赖。

## 关联回归修复和真实数据协议检查

0041形态独立状态、严格changeCharTemplate与tmpl/currentTmpl同步已接；共享成长、独立技能/皮肤/模组字典、明确关卡+时间的本地AND资格、同事务delta/收据、单次解锁/选择、只读坏档拒绝和0040增量/异常回滚保持。修复两个肉鸽独立角色序列化调用：显式player_templates=False，不能按相同数字ID读取永久干员形态；永久记录仍严格校验，不以getattr默认掩盖坏档。旧夹具明确移除空operator_templates及全NULL current_template列，迁移后逐项核旧列/新增NULL和空表；不把未来表混留在旧版本来凑表数。0028的旧82表断言同时已过时，现核实际85及新增空表，原断言记录保留。

300不同当前例具通过证据（25新/275关联），不是单批300全绿；8阶段413执行，10失败/44setup ERROR均保留。原265关联221过/44错误（11060实际1，283263）来自独立肉鸽对象；首修45中37过/8败（4798实际1，f0ccc6），包含4表数失败/4另一临时调用错误。完整修后44肉鸽迁移过，30346实际0/7869ef；共享夹具受影响的旧备份、SDK、抽卡、招募、0028/0037/0038/0006及新增隔离/并发共17过，13391实际0/80e683。原22定向及后增独立序号碰撞用例保持；新增并发核6请求/4收据、只解锁/选择一次、资源不变，隔离核跨账号404/本账号未达条件409/零写。Ruff及空白ba216b实际0。未为记录重跑未受影响检查。

真实新19/21表a90541b4/acbfb7ad的两个全新QA执行12次TestClient/ASGI协议请求（无真实网络、原生或TLS），含两替换/主形态/再切、同seq与cold新seq；完整delta、3/2/2技能、共享成长、资源、两解锁/四选择事件和20/22源/副本SHA保持。前置关卡PASS及phase2为自有夹具，不是自然通关或当前开放证明。原helper26374句柄消失，原exit未知，不重跑请求补造终态；verification.json完整存在，另一个独立只读核对d1ba9c实际0确认两DB完整/FK/精确皮肤/形态/事件/主技能和源SHA，bee2b2已核无该helper当前进程。

当前仍无新原版/Android/管理/EXE输入，Esc后的原版停止保持；旧Windows b836不含本批。替换形态的编队/战斗仍501保护、模板模组操作/外观/回放及完整模式待继续，不能把本阶段切换后台检查标成形态全部可玩。源码未提交/公开，最近完整远程仍source9dc0ff2→main44db1f0。下一先保存本批公开恢复点，再按冻结REA补形态编队/战斗。

恢复时一次rg把Windows glob当字面路径报错，以及误读不存在的test_module_cumulative_migration.py均未执行检查或更改数据；改用rg文件清单定位。原输出保留，未把工具读取失败算测试失败或通过。

## 本阶段公开源码与恢复实证

source4729c7fd99991d970f7491bfeff7692d7484d098→公开MIT main88a84ecaf665b9c5ffd2802f1b5c466280c07963/tree6a849f0c27092215c62acdc6d6a8701ddcf1f96e（parent44db1f0）。46对象/51新Blob/77新Git对象扫描、独立tree/全部Blob ID、公有MIT/ref/commit/父项实读和非强推expected-SHA更新均过；1048公开文件/914源码/447完整提交匿名新项目目录全SHA/Git/双strict fsck/干净恢复，99966实际0/终态d1e385。新增量1991418字节，SHA c4c6dc510ef27031e69ed3c85e3da15823b8f927f4460e5d55f9c7b74b6bb386，blob 7acc7c2eb5634d394c9b8afdabbb49da5e6d220c，仅需原d40完整包；全部旧包和回滚点保留，两latest在实际恢复后轮换，旧raw指针保存在pointers-before-rotation。正常源码分支push本轮未尝试，授权GitHub连接器发布，无Git变更重试。目录16bf130、状态4729c7f与上一9dc回执7022e02均在本次完整源码历史内；本回执晚于源码包，下次实质点收录，不递归发布纯回执。
