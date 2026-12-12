# 云端架构现状

本地使用 SQLite：API 和单个独立 Worker 通过同一数据库交换任务；Worker 进行真实 STFT，并将结果与音频写入数据库。WAV 原件由确定性代码在服务端生成，不发布为前端静态文件。房间令牌、原始线索和报告公开状态由服务端验证。

任务记录状态、创建/开始/完成时间、领取者、租约、次数和耗时。条件更新进行领取和完成写回；旧领取者不能覆盖新领取结果。租约过期可重领，领取次数有上限。MySQL 采用房间行锁和当前读处理角色与公开竞争；重复计算限制在房间和成员范围，并按证据内容哈希与参数/算法版本去重；新任务执行时会校验内容哈希及算法版本。

## 已验证

在隔离 MySQL 8.0.44 实例上执行两次版本 1 初始化，以及双 API / 双 Worker 集成测试：角色竞争、线索与报告并发公开、相同任务并发去重、跨实例读取、私有与跨房间隔离及 API 重启后结果读取。另有 SQLite 双 API / 单 Worker 独立进程测试，覆盖三角色结案和重启后结果读取。这些测试不等于 Kubernetes 或生产负载验证。

API 的 `/api/health` 检查数据库；Worker 在循环中更新本容器心跳文件，Compose 可检查其新鲜度。`/api/metrics` 是基于共享数据库计算的全局 gauge，应仅抓取一个 API 副本，不能对多个副本结果求和。等待时间和耗时汇总来自任务记录，不代表不可变的历史指标。HTTP 请求数和耗时汇总为进程本地计数，可跨副本求和；未包含直方图。

## 尚待完成

Compose 镜像构建与启动未验证；当前环境未安装 Docker。schema 版本 1 仅建立缺失表，不包含已有列的迁移；后续结构变更需编写并测试逐版本升级及回滚。仍需更全面的 MySQL 故障注入、容量/索引验证、生产密钥、TLS、HTTP直方图及资源限制验证。ECS 已部署 Kubernetes Deployment/Service、数据库PVC、Prometheus与CPU HPA；业务RPS Adapter/HPA仍未完成。

本地通过同浏览器三个不同源的隔离会话完成三角色界面通关；通过实际终止领取中 Worker、人工将租约置为过期、重新启动 Worker 的 SQLite 故障测试。这不等于 MySQL 崩溃故障注入或 Kubernetes 验证。

## 3.0 设计状态

游戏 Pod 和 Worker Pod 分开扩展，所有持久业务状态通过共享 MySQL；游戏房间不对应 Pod。`deploy/k8s` 包含单实例 MySQL StatefulSet/PVC、迁移 Job、前后端和 Worker Deployment，以及PodMonitor/轻量Prometheus、Adapter草案和CPU HPA。HTTP 业务 Counter 和 Histogram 按 Pod 采集；全局队列 Gauge 使用 max 而非 sum。ECS 已实测工作负载与 CPU HPA；业务 RPS Adapter 未提供指标，真实多 Pod correctness 与 scale-out 未测试。

监控页面通过有管理员令牌保护的后端只读接口获取任务统计和允许列表内 Prometheus 查询；未接入时不生成数值和曲线。Prometheus 已接入 ECS；拓扑/扩缩容时间序列、完整资源曲线与实验数据覆盖仍不完整，无数据时显示不可用。详见 DEPLOYMENT.md 和 EXPERIMENTS.md。
