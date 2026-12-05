# 实验设计与真实记录

## 本机微基准（已执行，不等同于负载实验）

原始文件：`experiments/audio_microbenchmark.json` 和 `experiments/local_e2e.json`。运行脚本分别为 `python experiments/benchmark_audio.py`、`python experiments/benchmark_e2e.py`。样本：8 秒原创立体声，选取 4–6 秒；Windows、Python 3.13.12、本地单 API/单 Worker 和临时 SQLite，非容器。微基准直接调用算法，5 次热分析不是生产请求，无人为 sleep 或额外循环消耗 CPU。

一次测量：冷音频生成 0.1146 秒，热缓存读取约 0.0000014 秒，冷算法 0.0167 秒，5 次热算法中位数 0.0161 秒，结果 JSON 序列化 0.00062 秒，进程末尾 RSS 143249408 字节。测量包含本机负载影响，不代表稳定吞吐量。独立进程端到端一次：冷任务 2.448 秒（观察值；排队 0.736 秒、Worker 0.144 秒），后续不同参数任务 1.012 秒（排队 0.838 秒、Worker 0.053 秒）；任务状态查询轮询间隔 0.1 秒，结果可用时间存在观察误差，Worker 自身空闲轮询为约 1 秒。一次相同参数提交复用了已完成任务。HTTP 状态读取耗时含网络和应用逻辑，不能称为单独数据库耗时。没有测得单独 DB 读写、持续 CPU/内存曲线或并发吞吐量。

本阶段基础测试曾在 C 盘仅余约 261 MiB、系统内存紧张时出现一次 NumPy 分配失败；须保留该记录，不能仅展示成功数据。为避免继续消耗 C 盘，使用 E 盘临时目录重跑时记录其真实结果。

## 尚未执行的对照实验

固定单 API、副本固定多 API、业务 RPS HPA 三组；保持镜像 digest、数据库、资源 requests/limits、测试数据初始化方法与负载模型一致。各组先预热、重复至少三次，分别记录低负载、上升、高负载持续、下降和恢复，持续时间应覆盖 HPA 采样、稳定窗口和容器启动。先制定假设性的 p95 与错误率实验阈值，经单 Pod 基准校准 HPA 每 Pod 目标，不声称为用户服务标准。

单 Worker 与多 Worker 分别记录提交/执行/复用任务数、端到端耗时和队列等待；任务轻量、积压可能在 HPA 反应前消失，不强行启用 Worker HPA。记录服务器规格、节点、工具位置、时间、采样、P50/P95/P99、吞吐、错误率、CPU、内存、连接数、副本数和事件；保留每次 CSV、原始 Prometheus 查询及失败记录。本仓库没有这些实测数据，不填写虚构结果。

`load-tests/locustfile.py` 使用一个虚拟用户代表一个真实房间中的三个身份，执行合法身份、线索、证据板、讨论和分析请求，默认每个任务间隔 4–8 秒；分析参数有差异并保留去重。安装 `load-tests/requirements.txt` 后，仅针对经授权的隔离环境运行，例如 `locust -f load-tests/locustfile.py --host http://127.0.0.1:8080`；不要针对生产库或第三方。Locust 本机隔离冒烟已执行；ECS 分阶段业务负载及 A/B/C 对照仍未运行，负载强度需依照实际容量从低开始。

### 本次实际自动测试

首次基线运行出现 `1 failed, 9 passed, 1 skipped`：当时 NumPy 申请 2.69 MiB 失败，C 盘空间和可用资源偏紧；前端构建成功。临时目录移至 E 盘并限制 OpenBLAS 线程后，后续 `python -m pytest -q -s` 得到 `13 passed, 1 skipped, 1 warning in 25.51s`；跳过项是需要另行指定隔离 MySQL 的测试。短租约 Worker 测试测得自然恢复 2.558 秒，测试租约为 2 秒，正式默认租约为 300 秒。前端构建成功；YAML 解析和少量本地约束通过（13 文件、21 文档），未执行 Kubernetes schema 校验。

### 2026-12-04 本地验证增补

- Locust 已在临时虚拟环境安装并完成本机隔离冒烟：4 VU、35 秒、57 请求、0 失败、3 个分析任务成功；详见 experiments/ecs-20261203/locust_local_smoke_20261203.md。这更新了上文“Locust 尚未安装/执行”的状态，但不是 ECS 负载测试。
- Worker 队列逻辑用本机 SQLite 测试 fixture 进行了双线程竞争冒烟：24/24 成功、attempts 均为 1，两个线程各实际分析 12 个任务；详见 experiments/ecs-20261204/multiworker_sqlite_smoke.md。该结果不是双 Pod/双容器的云上验证。
- 本地 shell 当前没有 Docker、Podman、nerdctl 或 kubectl 命令；Docker Compose 和 ECS HPA/多副本对照验证仍待完成。

### 2026-12-04 ECS HPA 初始预检（CPU HPA 部署前）

Workbench 使用 /etc/kubernetes/admin.conf 读取当前集群：custom.metrics APIService 仍由 homework5/homework5-adapter 提供，项目 game_business_requests_per_second 查询返回 NotFound，当时 other-clue 没有 HPA；后续 CPU HPA 与配额调整见本文件新增记录。项目 CPU limits 已用满 600m/600m；节点 CPU requests 1920m（96%）。详见 experiments/ecs-20261204/hpa_live_recheck.md。本轮保持只读，未更改共享 Adapter 或任何课程工作负载。

### 2026-12-04 CPU HPA follow-up and code verification

- ECS CPU HPA `other-clue-api`: target 70%, min=1/max=2, scale-up maximum one Pod per 120s, scale-down stabilization 300s. `ScalingActive=True`, `ScalingLimited=False`; latest current/target CPU 6%/70%, current and desired replicas 1.
- Project ResourceQuota limits.cpu 700m, limits.memory 1728Mi (requests ceilings unchanged); node requests CPU 1920m/96%, so no load-induced scale-out was attempted. HPA operational metric path is CPU only.
- Prometheus 1/1 Ready, API target Up, `game_business_requests_total` query returned 3 series. The custom metric `game_business_requests_per_second` still returns NotFound from the existing shared `custom.metrics.k8s.io` APIService; no shared Adapter changes were made.
- Live Kubernetes results and rollback evidence: `变更记录/20261204_CPU_HPA/VERIFICATION.txt`.
- Backend test command: `C:\Users\yk-zh\miniconda3\python.exe -m pytest -q -s` with `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1`, `NUMEXPR_NUM_THREADS=1`. Output `13 passed, 1 skipped, 1 warning in 19.41s`; skip is the opt-in MySQL integration test; warning is Starlette/httpx TestClient deprecation.
- `python deploy/k8s/validate_yaml.py`: `YAML parse and local invariants OK: 17 files, 30 documents`; this is not Kubernetes schema validation.
- Docker Compose static PyYAML check: `COMPOSE_STATIC_PASS services=api,db,migrate,web,worker mysql_volume=present migrate_gate=healthy api_gate=migration_success`; exit 0. Docker/Compose runtime is unavailable, so no container build/start was run.
- `npm run build`: Vite transformed 1590 modules; build succeeded.
- Remaining: project business-RPS Adapter/HPA, actual API HPA scale transition and A/B/C load comparison, ECS multi-Pod API/Worker correctness and termination recovery, explicit MySQL data-survival assertion, Compose runtime, full monitoring-page visual regression and final security review.
