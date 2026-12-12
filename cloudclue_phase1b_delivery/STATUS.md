# STATUS — CloudClue Phase 1B

**结论：ECS 连接或权限阻塞。** 只完成了源代码/配置修复、本机静态校验和前端构建。ECS、Linux 容器、Kubernetes、MySQL、Prometheus 与 HPA 均未连接或部署；不能据此判断目标 ECS 当前资源是否足够。

## 已完成

- 修复 ASR Worker Dockerfile 的依赖复制顺序：镜像构建前复制 `requirements.txt` 与 `requirements-asr.txt`。
- 将 ASR 默认租约改为 120 秒，并支持运行中按 owner 条件续租；完成结果仍通过 owner 条件写回保护。
- readiness 心跳只在模型加载完成后启动，并在推理期间持续更新。
- 为 ECS low overlay 加入单个 ASR Worker、2Gi 模型缓存 PVC、启动/就绪/存活探针和初始 500m/512Mi 限制。
- 更正 Phase 1A 报告中 ASR E2E 耗时，值取自原始 JSON。
- YAML 静态校验、Python compileall、本机前端构建和独立临时 SQLite 租约续期 smoke 已通过。

## 未完成/阻塞

- 无法通过本机 SSH/Kubernetes 工具到达目标环境；SSH agent 返回 Permission denied，kubeconfig 和 kubectl 均不存在，目标 SSH 22 端口探测失败。
- Docker/containerd 不存在，因此没有镜像构建或容器实跑。
- 没有 Ubuntu CPU Whisper、Arm A/B/C、云端任务性能、并发、游戏 API 共存或 Pod 启动测量。
- 浏览器只读确认了本机首页可加载；未创建测试房间，也没有采集可交付截图；完整游戏/ASR UI 回归未完成。
- pytest 执行停留在首个测试且无进展输出，已中断；Phase 1B 新增租约测试因此未取得结果。

## 恢复执行需要

请先在目标机/隔离集群开放来自你的开发机的 SSH 访问，并提供或配置有效的 SSH Host 别名/密钥（无需把私钥发给我）；同时确保 `ssh -o BatchMode=yes <alias> true` 可用。若 ECS 上并无 Kubernetes，需明确允许的隔离部署方式（Docker Compose 或新建/已有集群）。本阶段不会猜用户名、密码或修改共享资源。
