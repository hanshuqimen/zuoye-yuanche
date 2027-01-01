# 卫戍自选棋子的请求与来源缺口

固定2.7.71/190、V070/V077。既有REA明文索引包含DiyCharDeploy的skillIndex/currentEquip/diyChar/origChessId与setChessPoolDiyChar请求actId/diyChessPool；没有由声明直接启用接口。

8个未变换普通业务范围可连续读取，涉及发送/构造请求、档位自选列表、现有自选读取与缓存。默认请求构造器按当前档位给选择列表分配明确槽位，还合并其他现有自选项并避免选中对象重复保留；其发送对象包含完整自选选择集合，不应直接复用普通setChessPoolDeploy的局部更新领域语义。**这证明客户端生产者的构造方式，不单独证明官方服务端的删除/替换合同。**现有自选读取只消费玩家槽位类型3，并将charId映射到diyChar、diyBackupChessId映射到origChessId；未创建DIY保存或发永久角色。

三份实际导入V077来源均有两季、每季4个可见DIY槽；每季档位5/6各两个明确槽位。diyChessDict对应限制均为TIER_6；这不是“档位5只允许五星”的依据，也尚未证明比较运算/完整候选规则。两季现有开放状态继续来自各自活动窗口，未调用户时间或以闭季QA当已开放。

独立原始范围未提供_CreateBackupChar、SetInputData、CreateCardViewModel、_CheckInChess、_GetDefaultEquip、_ValidChar、_UsedForChess、_AddUnusedBackupChar的完整普通业务；Reset也只得到部分范围。未变换/解密这些缺口，未把永久所有权或普通养成资格猜成全体DIY规则。候选中存在独立备用创建分支，不能预先排除所有未永久拥有的调配角色。当前无DIY路由/保存/消费者，不以成功响应掩盖未实现。

一次研究脚本把manifest完整version错写成短标签77.6.0，断言失败后保存实际三源完整版本，再与旧已接受记录逐项精确比对；源身份均一致，并非客户端升级或数据失配。v3失败脚本与v4/v5证据保留。另一次rg错误引用不存在的runtime.py，改用实际services/runtime.py；未修改产品或用户数据。

本阶段只有研究，没有新增DIY功能或检查通过数；原始业务范围/来源对象仅留项目缓存，不进公开仓库。证据.cache/sentry-diy-20261231/diy-raw-business-v1.json、control-lookups-v2.json、manifest-shape-v4.json、diy-source-v5.json、selection-raw-v6.json、pool-validation-raw-v7.json。后续补同版已明文候选/删除合同或实际本地协议依据；当前继续独立QA同步性能缺口，完整目标ACTIVE。
