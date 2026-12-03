# 模组数据合同与导入缺陷（2026-12-03）

本轮新增不可变模组目录，并把外键、材料和逐级规则检查接入GameData导入与verify。修复了“模组费用引用不存在的物品仍可被导入”的实际缺陷；尚未接通模组解锁、装备选择、战斗和助战，不改变这些接口目前明确拒绝未实现能力的行为。完整目标继续推进，不能据此标记模组功能可用。

## 冻结依据与真实数据

原版2.7.71 ELF/metadata指纹沿用账本。两批REA分别9方法3868字节、10方法5440字节，共19不同方法9308字节；不可变容器分别40960/49152字节，SHA-256分别2a2d4b0d1893ab6b09f66032051adf216458e6a52d4b3284aa0b463a961b9b0a、8c0885ec5878a1a18c8b0fab3e04bb0d2524731e9ba9af47fcc3de57c9a0bef3。两个实际会话62042/70858均退出0，public status/close成功、输入SHA保持；只用本地冻结文件，0 Android、原版界面、玩家对象、官方认证或Hotfix对象读取。

第一批17个候选中8个未完整静态解码，第二批14个候选中4个未完整解码，均明确排除主体分析，原probe保留。REA首批initialize曾等待WSL响应，实际句柄与python/wsl进程仍存活，沿用同一会话后完成，没有因等待而重开。19体含默认及动态分派路径，Ghidra的终止调用/原型和种子限制保留，不声称完整逆向。

元数据声明PlayerCharEquipInfo为hide/locked/level；SharedCharData.CharEquipInfo为locked/level。REA核实费用取itemCost等级1、解锁信赖查unlockFavors等级“1”、任务比较value与target，解锁前还检查等级、信赖和材料提示；_CloneEquips逐项复制hide/locked/level，选择回退会检查locked。声明与这些消费者不等于完整服务端解锁规则。解锁请求的三个字段charInstId/templateId/equipId已定位，但本轮静态字符串探查未可靠还原路由，未猜测或注册成功接口。

实际只读核对两份已导入版本：S4 QA的614abf4eac4598de28f7ac425cd17f91c2c116b750c4d1b493ffc1491895bce6/20表，以及主配置f44199a7d34a82bdbb232674db3a3cdf9d7958230217fce3960ccafd351b7406/18表。主配置来自文件，不代表此刻有服务进程。两者均为Stream://torappu-data/v077/rel77.0、Change123576/2026-09-17、VersionControl77.6.0，uniequip_table SHA为684ac26f743bfaf866ac07af0bb35c95219be33f4758a8de72ee7d416380525d。

905条定义=396 INITIAL+509 ADVANCED，396个干员/模板索引、956条任务、21特殊条目。499条定义有明确逐级费用和信赖表，其余406条保留null；不能把全部null解释成免费。4条模板模组的索引使用模板ID，定义charId仍指主干员，模板ID并不是character_table主键。uniEquipShowEnd存在-62135625600，保留signed long值；没有据时间字段或总目录数量推断固定历史赛季/任一模式中可装备、已解锁或当前开放的模组数量。

## 实现与检查

ModuleCatalog保存不可变定义、逐级材料/信赖、任务引用、声明的索引和模板、展示与解锁数值及原始有符号时间。校验物品存在/类型匹配、正整数费用、严格布尔/数值/阶段、索引唯一完整及与charId/tmplId一致、任务所属与引用。没有对应等级的规则时明确抛ModuleRuleUnavailable；不把缺失值补成免费。模板声明校验不证明模板解锁资格。只有导入包含uniequip_table时才增加该表检查；未新增DB字段、奖励或网络请求。

修复前孤儿材料回归实际失败（DID NOT RAISE，退出1）。首轮21个检查有20通过/1失败：新模板夹具漏配既有语音目录，属于夹具错误；该组合命令随后运行Ruff，所以工具外层码0不等于pytest成功。第二轮24通过/Ruff过，但随后真实905条数据明确否定了“模板必须在character_table中”的实现假设。已撤回过严检查、保存旧源码和真实反例，并把回归改成真实结构的自有模板夹具。第三轮49个定向检查全部通过/Ruff过（22模组、2基础GameData、25完整性检查），实际退出0；不重复未受影响的危机、文本或原版检查。TestClient弃用提示保留。

修正后两个真实版本完整verify及目录读取均通过，21/19源文件SHA逐项保持；没有打开存档或初始化数据库。当前新解析器仅在源码中，已有bc2167f Windows候选不含本轮修改，不能把其先前33次真实HTTPS验证写成新解析器的发行验收。

## 证据与下一步

本地.cache/crisis-20261203/下module-contract-v1保存类型/字段/表形状及路线探查，rea-module-contract-20261203-v1/v2与mcp对应目录保存probe、逐函数结果、analysis-summary和实际退出；module-catalog-before-v1、after-v1/v2/v3保存检查原始输出，module-real-data-v1保存实际反例及source-before-template-fix，module-real-data-v2/verification.json保存两个实际版本及全部源SHA。原始代码页/反编译/官方表、日志和工具只本地，不进入Git。

下一继续用匹配客户端依据确认装备选择/解锁路由和请求约束，完善所有权、任务与材料事务，再接编队/战斗快照和日志绑定。辅助目录的静态来源不替代当前开放状态、原版消费或完整模块验收；助战和所有未完模式仍保留在完整交付范围。

## 源码公开与新恢复

2026-12-03 source1a371e83e64fa5efb2137ff2a6dc5a67fc9d9ef6已公开main35a9ba4994a695245da6cdab4e2af0e1919a8c65/tree5da6662db180c5a54cef7c3bf860d59594c1850d（parentc885079c）；20对象/独立Git tree/12新增Blob格式扫描、Public/MIT/ref/commit/非强推CAS均核。923公开/828源码418历史实际匿名全SHA/Git/双fsck/干净新恢复，58786实际0；1405820字节增量SHA074fe17e899ed8e8323fda2b3b40ac58017a4509bf53d64cb030154a4245fa6e，仅需原d40完整包。两latest实证恢复后轮换、旧索引原bytes/旧包保持。包含49定向检查、真实614/f44199两版本、19REA及模板反例；模组选择/解锁/战斗/助战仍未完成，旧bc EXE未更新。首次Node只读包工具返回错误，上游文本未被首包装器保留；独立ready和一次只读重试过后才开始上传，没有重复分支推送，不补造错误原因。详证.cache/crisis-20261203/public-checkpoint-1a371e8-20261203-v1/；本回执晚于该源码包，下一实质检查点收录，不重复纯回执包。
