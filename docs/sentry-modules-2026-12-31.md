# 卫戍模组选择的同版来源与未完成项

本记录接在已公开的PR42自有棋子部署与PR43初始池之后。当前固定官服Android2.7.71/190、网络V070、资源V077；没有改客户端版本或运行保护层转换器。

既有REA明文索引和未变换的默认C#业务代码可核对`_UpdateBranchViewModel`、`_InstTemplateCharSelectBranchViewModel`、`PlayerBranchParam.TryGetEquipInfo`。默认选择器构造临时`PlayerCharEquipInfo`，其level/locked来自棋子的固定equipLevel；候选展示比较showEvolvePhase/showLevel。不能直接套用永久模组解锁的精英、等级、信赖、任务或库存条件。此为静态默认路径观察，尚未证明原版运行中的Lua/插件分支。

本版可见NORMAL共有89个不同角色，charEquip索引合计239项，包含14个isSpecialEquip候选。**这是资源索引数量，不是已支持或已判定全部可用的模组数量。**所有来源默认和后备模组在初始池阶段已核角色/形态引用；其他模组的完整资格尚未编译。

`GetShopCharLimitEquipStr`的232字节原始地址范围在首条指令处没有得到连续业务解码，当前没有它的完整判定依据。仅凭字段名、相邻方法或其他模式的模组规则不足以决定限制值。没有尝试解码保护层、补造函数或移除限制。源码维持其他模组501，尚未新增替代模组源或修改旧部署记录。

研究脚本v1输出了不相关的模组说明文字；后续v2限定业务字段，没有把说明当规则，也不把原始表/指令页分发。私有证据：`.cache/sentry-modules-20261231/module-contract-v1.json`、`module-business-lookups-v2.json`、`module-raw-business-v2.json`；先前默认选择器范围在`.cache/sentry-single-20261231/pool-raw-business-v14.json`。这些是本地研究记录，不能当原版验收或完整资格实现。

此处保留缺口，下一优先复核普通SINGLE启动与场景服务的完整生产者/消费者，再接实际服务。其他模组、DIY、好友助战、普通对局及完整目标继续未完成，不能因局部限制函数缺口停止已确定部分的开发。
