# CloudClue Phase 1B：低资源 ECS 云端部署与真实资源容量验证

## 阶段结论

**ECS 连接或权限阻塞。** 目标配置（Ubuntu 22.04、2 vCPU、4 GiB RAM、40 GiB 系统盘、无 GPU）仅来自任务说明，未能通过 SSH/Kubernetes 实测。本机没有 Docker、containerd、kubectl 或 kubeconfig；SSH agent 无法访问，目标 SSH 端口探测失败。不能把本机 Windows Whisper 数据或 YAML 配置称为云端容量结果。

## 实际完成的工作

- 修复 ASR 镜像缺少主依赖文件导致的构建错误。
- ASR Worker 租约默认缩短至 120 秒，支持定期续租，续租和结果写入都限定在当前任务 owner。
- Worker 模型加载完成之后才启动 readiness 心跳；独立心跳线程在长推理期间持续更新，支持启动/就绪/存活探针。
- 增加单 ASR Worker K8s Deployment 与持久模型缓存 PVC，并让 `ecs-low` overlay 预留 500m CPU / 512Mi 内存限制。这个值只是待验证的首轮实验配置。
- 更正 Phase 1A E2E 报告：以 `logs/asr_e2e.json` 和控制台原始记录为准，模型加载 0.627s、排队 1.939s、推理 2.673s、含领取和持久化的 Worker 墙钟时间 2.705s。

## 验证状态

| 项目 | 状态 | 证据/边界 |
|---|---|---|
| K8s YAML 静态检查 | 通过 | 18 个文件、32 份 YAML 文档；不代表 API Server schema 或集群接受 |
| Python compileall | 通过 | 本机语法编译 |
| 前端生产构建 | 通过 | Vite 构建完成 |
| pytest | 未完成 | 卡在首个测试且无进展输出，主动中断；见 `logs/pytest_attempt.txt` |
| 租约续期独立 smoke | 通过 | 临时 SQLite 中创建运行态任务，观察到 owner 条件续约后的未来租约；不是 pytest 整体通过 |
| Linux 依赖安装/模型推理 | 未测 | 当前 Windows 环境无 Linux 容器运行时 |
| ASR 镜像 build/run | 未测 | Docker 不可用 |
| MySQL migration | 未测 | 当前无 MySQL；Phase 1A 仅 SQLite 验证 |
| ECS/Kubernetes 部署及资源状态 | 未测/阻塞 | 无可用 SSH/kubectl/kubeconfig |
| CPU 限额/内存/OOM/throttling | 未测 | 没有 Linux cgroup/容器采样数据 |
| 云端 ASR、并发及游戏共存 | 未测 | 没有 ECS 访问 |
| 浏览器端 | 部分 | 本机首页加载；未跑完整三角色与 ASR 工作流 |

## 对容量问题的回答

1. **2核4GiB 是否可同时运行游戏、MySQL、Prometheus、STFT 和 Whisper？** 未测，暂不能下结论。请求/限制可在清单中配置，但实际节点 allocatable 和系统预留未知。
2. **单 ASR Worker requests/limits？** 清单仅用 250m/384Mi requests、500m/512Mi limits 作为 Arm A 起点；不是经 Linux 数据证明的推荐终值。若在 512Mi 出现 OOM，应停止该 Arm 并保留证据，再经用户授权评估 768Mi。
3. **单 Worker 安全处理能力？** 未测。
4. **双 Worker 是否可部署？** 未测；此阶段清单只保留 1 个 ASR 副本。
5. **Pod 冷启动到 Ready？** 未测；模型缓存 PVC 首次下载时间未知。
6. **资源瓶颈？** 未测。目标机 allocatable、pod requests/limits、监控占用均不可见。
7. **API/Whisper 竞争？** 未测。
8. **预测窗口？** 目前数据不足以选定云端窗口；Phase 2 先采集队列长度、到达/完成速率、任务时长与资源使用，建议保留 15秒与60秒窗口作探索性特征，标记为待实验选择。
9. **是否升级到4核8GiB？** 不基于本轮证据建议购买或升级。先连接并采集实测资源；本轮不购买云资源。
10. **不升级能否完成课程实验？** 尚无容量证据。若现有 ECS 余量不足，可用独立、短期隔离环境或简化 Prometheus 保留实验；是否可行必须待真实 allocatable/负载数据后判断。

## 下一步

先完成 `kubernetes_status.md` 中的连接准备；在获得只读预检结果并确认资源隔离后，再按 `reproduce.md` 分组运行 Arm A/B，逐步部署和测量。阶段没有运行大规模压测、没有修改共享服务、没有推送仓库。
