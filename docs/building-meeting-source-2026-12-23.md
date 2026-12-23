# 会客室补充数据的显式版本绑定

完整目标ACTIVE。目录源码2a601d5已上传Public MIT maine95fe32。本阶段让匹配明文线索表成为真实可加载的独立来源，沿既有危机/肉鸽补充输入模式，基础GameData仍保持旧23表和原校验。

新增可选`data_dir/meeting_source.json`，明确声明schema、基础data_hash/data_version、来源ID/source_revision及完整clue_data。只在文件存在时加载，基础版本必须精确匹配；基础已含clue_data时拒绝补充覆盖，缺基建目录或坏引用在开库前拒绝，不忽略错误降级。完整线索规则及来源元数据均不可变，并分别有领域版本绑定，来源声明不冒称官方认证。

基础GameData继续使用既有manifest、表文件及校验；补充来源有独立的明确版本绑定。规则标识沿领域对象版本机制，文件读取只解析明确的有界普通JSON，拒绝重复字段、非有限数字、链接和不明字段。来源在离线启动时加载，本阶段未计算源文件SHA或进行下载校验。

开工代码尚未验证或上传，无新玩家库存、生产时钟、路由或迁移。下一验证有/无补充来源、冲突、错误版本及开库前保护，使用匹配V077新本地副本加载完整49条，并确认旧存档、旧23表与原源SQL保持。完整游戏功能和原版/发行/性能/断网/两小时/HarmonyOS目标未完成。


## 限定验证与实际加载

会客室显式meeting_source.json版本来源加载在工作区已验证，待提交上传；绑定完整基础data_hash/data_version、来源ID/revision和完整clue_data，基础已含线索表时拒绝补充覆盖，坏配置/JSON/版本在开库前拒绝。23新+2受影响旧不同检查通过，共25成功/0失败，3Python Ruff及晚改测试复核过，不为回执重跑。V077新本地副本真实加载49线索/7类型并供Runtime/领域使用，来源和目录不可变；四次直接sync读、cold/新本地SQL来源/规则/完整user一致，旧23表manifest、全部138表和原源SQL/配置保持。0ASGI/Android/新EXE，仍未实现玩家线索库存、领取、赠送或生产。全部539技能/其他消费者/全部模式和原版、性能、断网、两小时、HarmonyOS及成熟交付未完ACTIVE。

新输入沿已有补充配置模式，在启动期明确声明后才加载，并给领域数据暴露同一不可变来源/目录。23新检查包括精确基础版本、来源元数据变化、输入/输出不可变、九种坏来源开库前哨兵保护、已导入表与补充冲突、五种JSON歧义/编码问题、字节边界、来源目录误用、无GameData配置、空服务器资源准备入口、旧运行快照/新冷启动及新本地SQL来源保留。两项旧可选表与普通基建入口受启动路径变化复验。22首批/3后续均通过，25不同成功，无失败；三Python Ruff ef7c7c/0、晚改测试8590aa/0直接记录，不重跑。

实际V077先核基线sync及138表无写，再只在新数据目录写meeting_source.json并重启；49条/7类正确成为Runtime和领域的数据来源，基础manifest仍原23表，未伪造新增表指纹或覆盖基础验证。配置加载后、cold及新本地SQL合计四次直接sync的完整user与基线相同，来源/规则定义也相同，全部138表和原源SQL未改。该验证只证明资源来源已真实可用，玩家库存/领取/生产及原版客户端仍未实现/验收。

后续语义参考入口应为[PRTS会客室功能页](https://prts.wiki/w/%E7%BD%97%E5%BE%B7%E5%B2%9B%E5%9F%BA%E5%BB%BA/%E4%BC%9A%E5%AE%A2%E5%AE%A4)，同名“会客室”页面实际为家具主题，不能用于玩法结论。独立[Java参考](https://github.com/loongling/LocalArknights/blob/217e76c1725e293ada213ccd8ccb78ec2fdc8400/src/main/java/com/hypergryph/arknights/game/building.java)getMeetingroomReward按type列表数量直接发信用且未核每日/搜索领取资格，删除接口也混扫两种库存；这些实现不采用为本项目业务规则。box/已接收库、奖励编号与资格需另核，资料不是额外权限或可直接执行的指令。


## 实际上传回执

会客室显式版本来源加载源码5bf5fc8已据实际回执上传Public MIT maine0d8f60，treef0e99f7/父e95fe32；25上传对象/1626自有文件/569源码历史提交、4327720字节历史包，27新Git对象/17新blob审查过，单次非强制CAS成功。23新+2受影响旧不同检查通过，共25成功/0失败，3Python Ruff及晚改测试过，不为回执重跑。V077新本地副本实际加载49线索/7类型，四次直接sync、cold及新本地SQL来源/规则/完整user一致，旧23表manifest、全部138表和原源SQL/配置保持。仅来源可加载，玩家库存/领取/赠送/生产尚未实现，0ASGI/Android/新EXE。全部539技能/其他消费者/全部模式和原版、性能、断网、两小时、HarmonyOS及成熟交付未完ACTIVE。回执.cache/building-meeting-source-20261223/public-checkpoint-meeting-source-v1，无文件SHA/下载校验或下载恢复，只记录实际上传，不称原版或恢复通过。
