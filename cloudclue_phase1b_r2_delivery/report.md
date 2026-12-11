# CloudClue Phase 1B-R2 实际 ECS 容量审计

## 结论：资源 Gate 未通过，未部署 CloudClue

SSH 已成功，确认目标是 Ubuntu 22.04.5、2 vCPU、3.5 GiB 可见内存、无 Swap、40 GiB 根盘（剩余 22 GiB）。但节点虽一度报告 Ready，集群控制面与多个系统/监控 Pod 当前不稳定：controller-manager 与 scheduler 分别重启 206/202 次，Metrics Server 149 次，Prometheus Operator 232 次，kube-state-metrics 218 次，Tigera Operator 245 次；其中多项检查时 `0/1` Ready。后续 Kubernetes API 查询连接拒绝或超时，kubelet 日志报告健康探针 ExecSync 超时、Housekeeping 延迟和 API Lease 更新超时。CPU load average 一度达到 28.42/10.21/4.13。

因此没有运行 Linux Whisper、Arm A/B、并发、双 Worker、共存测试、迁移、镜像构建或任何部署。没有修改旧课程 workload、配额、共享 Adapter 或系统组件。

## 主机与节点实际观测

- `free -h` 样本：3.5Gi 总内存，约 2.1Gi 已用、约 1.1Gi available，Swap 0。采样值随时间变化。
- Node Capacity：2 CPU、3,710,116Ki memory；Allocatable：2 CPU、3,607,716Ki memory。
- Node 当时报告 MemoryPressure/DiskPressure/PIDPressure 均 False；这不能抵消 Pod Ready 和控制面故障证据。
- `kubectl describe node` 声明累计 requests：CPU 1130m (56%)、内存 1688Mi (47%)；limits：CPU 1 (50%)、内存 3032Mi (86%)。大量 Calico/monitoring Pod 没有 requests/limits。
- `kubectl top nodes` 一次成功：981m CPU (49%)、2398Mi 内存 (68%)。之后 API 变慢/不可用。
- `kubectl top pods -A --containers` 返回 `No resources found`，后续 kubectl 请求超时；各 Pod 真实使用量无法可靠归属，Prometheus 自身使用量未测得。
- 根盘 40G，已用 16G，剩余 22G。Kubernetes PVC/PV/StorageClass 查询结果为空，故模型缓存 PVC 无可用 StorageClass 证据。
- Node 上 26 个非终止 Pod，单节点且控制平面 Pod 也运行在该节点。

## 工作负载分类与处置

详见 `kubernetes_resource_audit.csv`。A 类为 kube-system、Calico、Tigera 等系统组件；B 类为 Prometheus、Adapter、VPA、Metrics Server 等现有监控/指标组件；C 类为 `dev/ws-dep` 课程实验；D 类 CloudClue/other-clue 未部署；E 类未知用途只列出待确认项。

现有 `dev/ws-dep` 声明 CPU requests 30m、内存 48Mi、limits 400m/192Mi。其实际使用量未取得。没有建议停止它或其他课程实验。Adapter 的 `v1beta1.custom.metrics.k8s.io` APIService 指向 `monitoring/prometheus-adapter` 且在首次检查时 Available=True；没有触碰该共享组件。

## 资源压力原因判断

当前内存使用约 2.1–2.4Gi，但无法把使用量精确分配给每个 Pod：Pod metrics 查询返回空/超时，很多 Pod 没有资源约束。高 CPU load、探针 ExecSync 超时、kubelet housekeeping 迟延和 API Lease 请求超时说明节点/控制面处理能力出现明显拥塞。过去 24 小时 kernel journal grep 未找到 OOM-kill 记录；所以本次不能把内存紧张归因于 OOM，也不能证明具体哪个课程工作负载是原因。当前证据更支持 CPU/控制面响应拥塞及缺少资源 requests/limits共同造成不稳定，属于诊断推断。

## Whisper 与容量结论

- ECS CPU Whisper 性能：未测。
- 512Mi/768Mi OOM 风险与 cgroup 峰值：未测。
- 当前可调度剩余资源：无法安全估算；Node requests 显示有 request 余量，但实际资源短缺和 API 不稳定使此数字不能作为可安全部署依据。
- 完整 CloudClue：当前不应部署。
- 双 Worker：无空间证据，且本轮 Gate 失败，不应尝试。
- 4核8GiB：不根据本次快照自动建议付费升级；应先由服务器所有者确认旧实验状态和资源归属。升级也不能替代修复控制面故障。
- 是否暂停旧课程实验：不擅自操作。建议由对应所有者检查 `dev/ws-dep` 与最近更新的实验，再决定是否错峰；当前证据不足以指定应停哪个 Pod。
- Phase 2 数据采集：暂不进入。等待 API 稳定、Pod metrics 可用、关键系统组件 Ready 后，再在隔离 namespace 做单 worker 小样本。

## 复现边界

所有数字均来自本轮 SSH 只读命令。后续 kubectl 报错和 kubelet 日志见 `logs/`。当前没有真实 Whisper 或 CloudClue 服务数据；Phase 1A Windows 数值仅保留在先前交付中，不混入本轮云端 CSV。
