# 《另一份线索》3.0 阶段最终报告

更新时间：2026-12-04（Asia/Shanghai）

## 结论

第三阶段已完成项目代码、云端基础部署、监控采集入口、CPU HPA 和基础自动化验证；**阶段验收尚未全部完成**。缺项集中在业务 RPS 自定义指标链路、实际扩缩容与 A/B/C 压测、ECS 多 Pod 正确性、PVC 数据保留断言、Compose 运行时验收及完整控制台视觉/安全回归。现有证据不支持宣称“第三阶段全部完成”。

## 已完成且有证据

| 项目 | 当前结果 | 证据与边界 |
|---|---|---|
| ECS Kubernetes 部署 | 前端、API、Worker、MySQL StatefulSet/PV/PVC、Prometheus 位于 `other-clue` namespace；PVC Bound；Prometheus 1/1 Ready；API scrape target Up | Workbench 观测；不等同高可用或生产验收 |
| 资源弹性 | CPU HPA 已启用，目标 70%，副本范围 1–2；`ScalingActive=True`、`ScalingLimited=False`；观测值 CPU 6%/70%，API 1 Ready 副本 | `变更记录/20261204_CPU_HPA/VERIFICATION.txt`；只有 CPU 指标路径，没有证明发生过扩容 |
| 项目配额 | `other-clue` namespace limits.cpu=700m、limits.memory=1728Mi；未改其他 namespace 工作负载 | 同上；节点 CPU requests 已分配 1920m（96%） |
| Prometheus / 业务指标 | 项目 Prometheus 可用、API target Up；`game_business_requests_total` 查询返回 3 个序列 | 项目 RPS 自定义指标尚未被共享 Adapter 暴露 |
| 后端自动化测试 | `13 passed, 1 skipped, 1 warning in 17.83s` | Skip 为 opt-in MySQL 集成测试；warning 为 Starlette/httpx TestClient deprecation |
| 部署文件检查 | `YAML parse and local invariants OK: 17 files, 30 documents` | 仅语法及本地约束，不是 Kubernetes schema 或集群 dry-run |
| Compose 文件 | PyYAML 结构检查 `COMPOSE_STATIC_PASS services=api,db,migrate,web,worker mysql_volume=present migrate_gate=healthy api_gate=migration_success`，exit 0 | 未进行 Docker build/up；静态结果不等同容器运行 |
| 前端 | `npm run build` 成功，Vite transformed 1590 modules | 不等同全尺寸视觉回归 |
| 本机负载/Worker 冒烟 | Locust 4 VU / 35 秒 / 57 请求 / 0 失败 / 3 个分析任务成功；SQLite 双线程 Worker 24/24 成功、attempts 均为 1 | 仅本机隔离冒烟，不是 ECS 多 Pod 或 A/B/C 实验 |
| 运维控制台 | `/operations` 页面与令牌保护的只读接口已实现；ECS 上一次 token-authenticated 请求显示 Prometheus connected | 多项组件/拓扑/HPA 字段仍未由可靠数据源提供；整站视觉验收与完整安全审查未做 |

## 未完成的验收项

1. **业务 RPS Adapter → custom.metrics → HPA**：ECS `custom.metrics.k8s.io` APIService 由 `homework5/homework5-adapter` 提供，`game_business_requests_per_second` 返回 NotFound。未更改共享 Adapter/APIService，避免影响其他课程项目。
2. **真实 HPA 扩容/缩容与 A/B/C 对照**：尚未取得真实扩容事件、稳定窗口、性能分位数、错误率和对照曲线。节点 CPU requests 1920m/96%，本次未施加压测负载。
3. **ECS 多 Pod 正确性与 Worker 故障恢复**：尚未在 ECS 验证双 API/双 Worker 共享数据、Pod SIGTERM、租约过期再领取及 Worker 单/多实例能力对照。
4. **MySQL 持久化证明**：PVC/PV 为 Bound 且曾观察到 MySQL Pod 重建；缺少重建前写入唯一测试房间/报告、重建后从数据库重新读取并断言一致的闭环记录。备份恢复演练也未运行。
5. **Compose 运行时**：本机和 ECS 主机未发现 Docker 运行时，尚未 build/up、健康检查及完成三身份完整流程。
6. **运维页面回归**：尚未完成带真实时间序列的多视口视觉截图检查；API/Worker Ready、持久化存储、弹性伸缩和事件记录仍有“未连接/未提供数据”字段；生产 TLS、代理认证、限流、密钥与审计复核未完成。

## 完成剩余验收的具体前置条件

- 在**隔离 Kubernetes 集群或独立 Adapter/APIService 命名空间**接通项目 custom metric，再验证 `kubectl get --raw` 读数、HPA 事件和稳态伸缩；不要覆盖 `homework5` 共享 APIService。
- 取得明确的额外节点 CPU/内存余量或在隔离环境执行 A/B/C Locust：固定单副本、固定多副本、业务 RPS HPA；保存原始 CSV、Prometheus 查询、Pod/HPA 事件、P50/P95/P99、错误率及资源曲线。
- 用项目自有测试命名空间/隔离数据库运行跨 Pod 与 MySQL 恢复闭环，并将测试对象、Pod 重建前后行数/内容和恢复结果留档。
- 在安装 Docker 的干净环境执行 Compose build/up、服务健康、迁移幂等和三身份端到端流程；随后完成 `/operations` 多视口截图与生产边界安全审查。

## 交付文档

- `README.md`：当前项目状态与运行/验证边界。
- `DEPLOYMENT.md`：ECS 当前状态、部署及数据安全说明。
- `ARCHITECTURE.md`：云端架构与已验证边界。
- `EXPERIMENTS.md`：本机/ECS数据、实验缺口与原始记录索引。
- `PHASE3_STATUS.md`：简明状态清单。

本报告只记录已观测结果；未运行项仍保持未完成，不以配置存在、本机冒烟或 PVC Bound 替代云端验收。
