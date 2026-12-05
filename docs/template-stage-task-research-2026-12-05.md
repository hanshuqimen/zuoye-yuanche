# 指定关卡形态任务：规则与失败研究（2026-12-05）

累计任务源码2ef580a已公开并匿名完整恢复，回执a63be0a。当前研究下一自然任务，不把已过的累计任务当作整套高级模组已完成。本阶段尚未添加任务结算实现或授予进度。

## 匹配数据与关卡范围

两套实际导入版本分别为19表a90541b4310f3578e370526865ad2a56eef4a579c11fc42000f8233092249d2a、21表acbfb7ad1496613c75df7f89b0ba5cb3f526e8ca9ad49d7ef7ea4397661f2ed5。各有114个EquipmentEventStageMore（106 DEATHDETAIL、8 SIMPLE）及87个EquipmentSquadProEx；职业选择器有三个多职业组合，不能只处理MEDIC单值。

201个任务对应MAIN122、ACTIVITY70、SUB9，均NORMAL难度，但diffGroup有185 NONE及16 NORMAL。目录存在不代表具体账号/活动当前开放，必须仍走匹配关卡、章节/任务/时间及分组的现有准入。实际helper72699终态3e1e75退出0，保存每条任务、关卡、前置、模块开放时间及有效职业；没有修改源表或现用存档。

剑形态任务uniequip_002_amiya2_2：main_02-10，MAIN/NORMAL/NONE，非预设且无保护次数，前置sub_02-12 PASS；要求3星、非助战近卫阿米娅入队并上场，以及形态归因歼灭指定碎骨。字面事件选择器为DEATHDETAIL,char_1001_amiya2,enemy_1500_skulsr。不能从主角色SPAWN身份直接推断此击杀键生产身份。

医师形态任务uniequip_002_amiya3_2：main_03-08，MAIN/NORMAL/NONE，非预设且无保护次数，前置main_03-07 PASS；要求3星、本人非助战入队并上场，且不编入其他医疗。匹配描述证实EquipmentSquadProEx的参数是排除其他相应职业；三条多职业描述也明确同样规则。原版角色实际职业应按保存编队选中形态解析，不能按角色页当前选择或主形态直接分类。当前原版普通开战协议仍拒绝assistFriend，支持助战的未来流程须独立接入相同排除规则，不能忽略借用角色。

## 新REA的实际失败

只使用三冻结输入及既有独立采页校验，准备66124/66408/75629/66393四方法、3,132个完整线性解码字节。候选制品SHA 7b38511b7556734e82d85060a1c3dbb9aeb6f68d88c2a720acab76f1ada21c94，未知callee无桩。准备成功不等于REA伪代码成功。

REA会话9289（wrapper25324/child28584）首个procedure_pseudo_code实际126.047秒返回cleanup_incomplete，内部primary_error为provider_timeout/120000ms，资源清理未确认；随后三次execution_failure，诊断为Ghidra client is already started。四次均未得到可用伪代码，不能用于功能依据。末尾公开status及close成功，wrapper实际退出0（deb032），制品不变；该退出不抵消前面的提供器清理缺口。

诊断报告Linux进程514、项目内runtime目录tools/local/rea-tmp/rea-ghidra-WuifQL。首次30秒只读WSL查询超时，helper20328实际退出1，原始errors已先保存；原v1资源回执未生成，不能当作查询完成。第二次精确PID的8秒查询同样超时，仅终止本次自己创建的只读wsl.exe客户端9804，保存v2回执，helper4113终态0c74fe实际0。该查询的返回码1来自主动终止客户端，不证明Linux514缺失。未确认514实际状态，未杀未知进程、重启WSL或打开新REA目标。

Windows当前只读进程/内存观察57404终态23d72a实际0：vmmemWSL工作集808595456字节，空闲物理内存1849524KiB；这不证明超时由内存耗尽引起，不据此调整共享系统配置。原始日志/制品/错误及端点资料仅本地，未读取认证端点文件。

本轮也保留无结果的错误Stats类型SQL定位、几个不存在旧文件名/Windows rg字面通配符查询；改为从确切方法owner识别BattleLogger并使用rg文件过滤器，不把搜索空结果当作接口不存在。

## 下一步与证据

优先实现数据已明确的SquadProEx普通永久编队准入/上场/职业排除及持久化、坏档/重复/回滚/冷恢复；应以有效形态解析和已核部署统计为依据。击杀任务仍需核DEATHDETAIL生产器、目标/来源身份及持久收据；先完成所属Linux514/提供器资源的实际审计，再按错误建议缩小请求，必要时使用项目内REA doctor。不因观察超时重启原任务，不重启共享WSL。

本地.cache/crisis-20261205/template-stage-research-v1/{matched-table-families,stage-mode-rule-audit,death-method-declarations}.json，以及rea-template-stage-conditions-20261205-v1/和mcp-template-stage-conditions-20261205-v1/{retained-errors,analysis-summary,owned-ghidra-resource-audit-v2,completion}.json。来源、原始数据及代码不入Git。0新游戏/Android/管理/网络/TLS输入、0新EXE。所有完整交付目标保持ACTIVE，研究目录数和wrapper退出0均不代表任务系统完成。
