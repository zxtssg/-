# 《另一份线索》3.0 当前交付状态

更新时间：2026-12-04（Asia/Shanghai）

## 已完成并有证据
- ECS `other-clue` namespace 运行前端、API、Worker、MySQL StatefulSet/PV/PVC 和 Prometheus；PV/PVC Bound，Prometheus 1/1 Ready，API scrape target Up。
- CPU HPA 已启用：目标70%，副本1–2；当前CPU 6%/70%，HPA `ScalingActive=True`，当前副本1。
- 后端13 passed、1 skipped、1 warning；K8s YAML 静态校验17 files/30 documents通过；前端构建通过；Compose YAML结构静态检查通过。
- 本机 Locust 4VU/35秒/57请求/0失败/3个分析任务成功；本机 SQLite 双线程Worker 24/24成功，均不是ECS多Pod压测。

## 仍未完成
1. 业务RPS自定义指标HPA：`custom.metrics.k8s.io` APIService由`homework5/homework5-adapter`提供，项目`game_business_requests_per_second`为NotFound；当前仅CPU HPA。不得覆盖共享Adapter。
2. API真实扩缩容与A/B/C对照压测；当前API 1个副本，节点CPU requests已分配96%，没有触发scale-out。
3. ECS多API/多Worker共享数据正确性、Worker Pod SIGTERM/自然租约恢复与单/多Worker处理能力对照。
4. MySQL隔离测试数据跨Pod重建持久化断言和备份恢复演练；现有记录仅证明PV/PVC Bound及Pod曾重建。
5. Docker Compose 构建、启动、健康检查和完整游戏流程实测；当前没有Docker runtime。
6. `/operations`全量真实时间序列、整站视口视觉回归、生产TLS/限流/日志/密钥安全审查。
7. 已按最新实测状态同步 README、DEPLOYMENT、ARCHITECTURE、EXPERIMENTS，并编写本阶段最终报告。

CPU HPA最多增加一个API Pod，已按该副本提高项目配额；节点余量仍低。业务RPS HPA需在不改动共享Adapter的隔离Kubernetes/APIService环境中完成；大规模对照压测需额外节点余量或独立环境。
