# 基建进驻与心情输入

当前继续完整后台目标。宿舍物件DIY源码6e6eb06已上传；本批先核对并接入进驻所需干员、容量、技能解锁和心情参数。目录查询不等于已经实现进驻、Buff效果、心情结算或生产贸易。

壁纸与地板的跨房间持有规则继续未完。[PRTS家具页](https://prts.wiki/w/%E5%AE%B6%E5%85%B7)明确每房间各一件，但这不是跨房间共用依据；公开实现跳过背景统计也不能单独证明官方规则。因此没有据此把背景501改成默认成功。旧DIY定义和已通过流程保持。

来源限定为V077/77.6.0、Change123576/2026-09-17的本地明文GameData，以及既有REA明文类型/字段索引。BuildingAssignCharRequest包含roomSlotId和charInstIdList；PlayerBuildingChar包含charId、lastApAddTime、ap、roomSlotId、index、changeScale、bubble和skinIdInVisit。没有读取受保护方法体或执行旧解码工具。

实际数据为429名基建干员、755技能、858技能组和921解锁条件。控制中枢容量随等级1/2/3/4/5、宿舍每级5人、制造及贸易1/2/3、训练2人，其他普通房间按各自阶段；不能把现有训练DTO的两位上限推广为全部房间。所有429名干员均按其实际最高阶段和等级查询过当前技能。

初版目录错误拒绝空技能组，实际反例是104个明确空列表；已撤回“每组必须非空”假设，允许明确空列表，缺失或非列表仍拒绝。原失败a0b277/exit1及empty-groups-v1.json保留；修正后catalog-actual-v2.json通过，不重跑旧战斗或宿舍交易。

技能按组和解锁阈值取已满足的最新一项，再按房间过滤，避免升阶后旧技能仍与新技能叠加，或等级重置使早期解锁被错误撤销。efficiency只是目录字段；实际有描述为非零效果而efficiency为0的技能，不能把该数值当通用执行器。全部技能的实际效果和联动仍需独立接线。

心情字段已逐项保存：manpowerDisplayFactor=360000、comfortManpowerRecoverFactor=25、控制基础参数-5、宿舍恢复档160/170/180/190/200、制造/贸易人数档0/0/-5/-10、tiredApThreshold=100。429条maxManpower均8640000，但这是上限，不据此补造自然初始心情，也不改写旧legacy morale或任一保存。

工作区新增严格StaffCatalog并接导入、GameData缓存属性及Runtime启动输入；缺引用、非法阶段/等级、重复解锁阈值、人数档不匹配及非有限数值在数据库打开前拒绝。缺少整个可选来源的旧部分表保持未支持，不自动生成空技能或满心情。

当前36项不同检查通过（35新增、1受可选启动输入影响的原基建检查），4Python Ruff已通过；实际134表新副本的启动、冷启动及新本地SQL副本全部原行保持已通过；查询364持有干员实例和48普通房间当前版本容量，3交通节点排除、0不匹配或非法养成状态。实际63648终态f63877/exit0，0HTTP/分配/新心情行。没有新增进驻路由行为、工作人员状态表或迁移，schema0068保持。原版页面、心情效果、排班/生产/贸易/离线结算、自然初始化和新EXE仍未完成，完整目标ACTIVE。

本地证据位于.cache/building-staff-20261220：plain-staff-v1.json、buff-shapes-v1.json、buff-values-v1.json、empty-groups-v1.json、catalog-actual-v2.json及分批检查summary.json。原始数据、技能说明、数据库和QA输出仅本地，不进入Git。所有新增仅项目内，无文件SHA或下载校验。


本批统一验证摘要`.cache/building-staff-20261220/validation-summary-v1.json`仅本地；源码准备及时上传，原始响应及数据不发布。
