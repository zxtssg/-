# CloudClue Phase 0 项目审计与基础环境验收

日期：2026-12-07  
项目：`E:\云服务\-`  
Git 基线：`29a82e8137880a71ae07a12608037e58dc5f59cf` (`main`)  
开发分支：`cloudclue-intelligent-autoscaling`

## 摘要

项目代码与配置已完成审计。原始 `main` 在开始时工作区干净，创建了独立分支，本阶段未改应用代码、未推送仓库、未操作任何 Kubernetes 资源。

本机 Node/npm 与 Python 环境可用。前端依赖安装与生产构建通过，后端依赖安装通过，已有本地预览后端的 `/api/health` 经 Vite 代理返回 `{"ok":true}`。pytest 与仓库自带端到端 benchmark 在受限子进程执行中停滞，无法据此判定全套后端与 worker 测试通过。20 个真实 STFT 样本本次未完成。

本机无 Docker、containerd、kubectl 或可用 Kubernetes 凭据。ECS 实时节点余量、历史提及的 96% CPU requests 与 homework5 Custom Metrics APIService 冲突均无法在本次环境复核，必须作为历史记录看待。

## 关键问题回答

1. **项目现在能否正常运行？** 前端生产构建通过，已有本地 API 健康接口通过，项目曾在本会话以本机开发服务打开。全套 pytest、隔离 Worker E2E 和完整业务回归本次未通过验收，因为执行停滞。结论是“部分基础功能可运行”，不是“全部验收通过”。
2. **云服务部分完成到什么程度？** 代码包含容器文件、Kubernetes Deployment/Service/StatefulSet/PVC、Prometheus/PodMonitor、CPU HPA、实验性自定义指标配置、Quota 与 Operations 只读界面。历史报告称 ECS 已部署项目服务、Prometheus 和 CPU HPA。历史报告同样明确记载业务 RPS 指标未注册，真实扩容缩容实验未完成。本次无集群访问，不能独立确认实时状态。
3. **服务器能否支持 AI 和多 Pod？** 本机可见 16 个逻辑 CPU、RTX 4060 Laptop GPU 8 GiB 显存；总/可用内存与 CPU 型号因 CIM 权限限制未知。磁盘空间充足。CPU-only 轻量推理可在本机做隔离试验，但实际内存和速度需测量。是否支持 ECS 多 Pod 取决于节点实际 allocatable 和项目 quota，当前未知。历史 ECS 记录 requests.cpu 96% 表示当时不宜在共享节点加 Pod。
4. **STFT 真实计算负载？** 仓库提交的算法微基准 `audio_microbenchmark.json` 记录右声道 4–6 秒热分析中位数约 16.08 ms、冷分析约 16.68 ms、进程 RSS 约 143 MB。那是 2026-12-02 的直接算法调用，不包含 DB、排队或 API 端到端。本次 20 实例基准未完成，不能说该值已在本次环境复现。历史 ECS 热 Worker 单样本分析约 37.8 ms、排队约 657 ms、端到端约 1.03 s，冷 Worker 单样本约 1.16 s 分析，但样本量各仅一个。
5. **Whisper/OCR 是否能接入？** 架构上可扩展为新的异步 Worker 任务；本地网络可下载 Python 依赖，模型权重来源尚未验证。Whisper tiny/base CPU INT8 与 PaddleOCR 轻量模型均未安装或测量，内存、兼容性、中文准确率保持未知。建议先验证模型兼容和基线质量，不宣称已具备生产条件。
6. **后续是否需要新 Kubernetes 环境？** 若目标包括真实多副本、预测伸缩和对照实验，建议使用隔离的独立集群或明确隔离的专用环境。历史 ECS 共享节点 requests 已达 96%，其 custom metrics APIService 由其他课程 Adapter 占用。本机没有集群访问能力。未取得实时状态前，不建议在共享集群试验集群级 Adapter/APIService。
7. **Phase 1 优先改哪些文件？** 先在隔离测试环境复现 `backend/tests/test_forensics.py`、`experiments/benchmark_e2e.py` 与至少 20 个参数化真实 STFT 任务。随后新增任务类型与模型版本/资源埋点，优先涉及 `backend/main.py` 的 `AnalysisTask` 与提交/查询 API、`backend/forensics.py` 的 Worker 分发与算法模块、`backend/migrate.py` 的版本迁移、`frontend/src/ForensicsLab.vue` 的新证据交互、`deploy/k8s/base/worker.yaml` 的模型缓存卷与资源设置，以及 `backend/tests/` 的隔离测试。不要先实现预测伸缩控制器。

## 验收状态

| 项目 | 状态 | 范围 |
|---|---|---|
| Git 基线记录与开发分支 | 通过 | 本机仓库 |
| 前端 npm ci 与 build | 通过 | 本机 |
| Python venv 与 requirements | 通过 | Python 3.12.4 |
| API 健康接口 | 通过 | 已运行本机会话 API，经 Vite 代理 |
| pytest 全套 | 未完成 | 执行停滞，停止后无 pytest 汇总 |
| 任务提交与查询 | 未验收 | E2E 子进程未返回 |
| Worker STFT E2E | 未验收 | E2E 子进程未返回 |
| 三角色完整游戏流程 | 代码具备测试覆盖/历史验收记录 | 本轮未复现 |
| 20 个 STFT 真实任务 | 未完成 | 无本轮样本 |
| Kubernetes 实况 | 未检查 | 工具/凭据缺失 |

详细代码清单、环境 JSON、状态 CSV、集群限制、可行性分析与日志见同目录文件。任何“历史 ECS 已部署/实验”结论均以仓库记录日期为准，不表示本日实时验证。
