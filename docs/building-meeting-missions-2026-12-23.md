# 会客室交流任务与来源边界

完整目标ACTIVE，已上传交流源码5af823f/Public MIT main5eb84df。本阶段接真实开启交流到StartInfoShare任务，信用商店任务不因交流奖励增加；不是把所有同币种来源归入同任务。

实际V077任务表只读提取见本地.cache/building-meeting-missions-20261223/targets-v2.json。guide_53为StartInfoShare/0/1，属于guide_g_6，前置组和main_03-04关卡资格仍需满足。ReceiveSocialPoint的24组日任务及周任务是1子型领取次数，GUIDE和SUB为0子型累计金额，文本均限定信用商店，故不把getInfoShareReward当这些来源。原提取脚本误假定仅GUIDE/DAILY/WEEKLY，遇SUB而断言失败，保留v1，仅v2去除这个无依据范围限制。

当前接线方案复用已保存交流开启事件，先校验账号、当前时间、实际事件和完整板交流记录，随后由既有GUIDE开放组及前置任务规则推进一次。交流到期奖不调用信用商店的SocialCreditReceived事件，不修改日周计数。重试、并发和回滚沿用同一事务；不从历史交流自动补造任务或新来源事件。

源码正在修改，尚未验证/提交上传。下一检查全量增量、一次计数、防重、锁定组/前置任务、异常回滚、信用商店任务不误计及cold恢复；原版、真实访客/参与者、自然供给、其余系统和最终交付仍未完成。


## 实际验证与失败保留

会客室StartInfoShare任务联动已在工作区验证，待提交上传，schema0080未变。真实已保存交流开启事件先校验账号/当前时刻/完整交流历史，再由GUIDE开放组及前置任务推进1次；交流奖励不冒充信用商店领取。12新+2受影响旧不同检查通过，14成功执行，3Python Ruff及晚改文件复核过。V077 guide_53/guide_g_6/main_03-04匹配数据副本12 ASGI（10正常200/2预期409）、未开放时不分配、明确QA准备前5组与具体候选关卡后第三次七类型交流计1、完整delta/防重/cold和原源SQL保持通过。保留12个空奖励测试夹具启动错误、5个测试工具错误（1缺原生seqnum、4嵌套写锁）、1个实际准备缺候选关卡来源拒绝及1个提取漏SUB假设失败；修正工具/准备而非放宽产品规则，未重跑已过且未受影响项。来源与资格明确QA，0Android/新EXE。真实访客/参与者、自然线索、发送/自动上板、旧非数字UID及全部模式/性能/断网/两小时/HarmonyOS和成熟交付未完ACTIVE。

本地证据.cache/building-meeting-missions-20261223/validation-summary-v1.json、targets-v2.json、actual-guide-v1/verification-v2.json。初次12夹具错误位于旧交流目录meeting-missions-v1；新目录v2为7通过/5工具失败，v3只补5失败至全过；2受影响旧交流代表通过。实际v1在前置准备事务中因候选关卡没有真实StageProgress而409，0 ASGI，事务回滚且v2确认副本与源143表完全一致后续同副本；v2按实际规则选择具体候选并准备必要星数，单次准备前5组通过现有领域单项/组领奖，留QA审计，不称自然解锁/通关。GUIDE信用200/500、SUB信用100及日/周领取次数均限定商店；只新增交流开始的GUIDE事件，不增信用事件/日周来源。


## 实际上传回执

会客室交流开始任务源码67e5ba3已据实际回执上传Public MIT maina88d8ab，treef1489a2/父5eb84df；25上传对象/1663自有文件/574源码历史提交、4718746字节历史包，26新Git对象/17新blob审查过，单次非强制CAS成功。12新+2受影响旧不同检查通过，14成功执行，3Python Ruff及晚改文件复核过；17个夹具/测试工具错误、1实际QA准备拒绝及1提取范围假设失败保留，均修正工具或准备，未放宽产品来源校验。真实已保存完整板开启事件校验后推进StartInfoShare一次，保留GUIDE组/关卡/任务前置；交流奖励不冒充信用商店领取。V077 guide_53/guide_g_6/main_03-04新本地副本12 ASGI（10正常200/2预期409），前置未满足不分配，明确QA准备前5组及具体候选关卡后第三次七类型交流计1，完整delta/防重/cold及原源SQL保持过。schema0080未变，0Android/新EXE；真实访客/参与者、自然供给、发送/自动上板、旧非数字UID、539技能/其他消费者/全部模式、性能/断网/两小时/HarmonyOS和成熟交付未完ACTIVE。回执.cache/building-meeting-missions-20261223/public-checkpoint-meeting-missions-v1；无文件SHA/下载校验或下载恢复，仅记录实际上传。
