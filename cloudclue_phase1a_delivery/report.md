# CloudClue Phase 1A 报告：基础测试修复与 Whisper 云服务接入

**记录日期：** 2026-12-07  
**代码基线：** `29a82e8137880a71ae07a12608037e58dc5f59cf`  
**分支：** `cloudclue-intelligent-autoscaling`  
**实际验证边界：** Windows 本机、临时 SQLite、CPU INT8；没有连接或修改 ECS/Kubernetes。

## 结论摘要

Phase 1A 的本地功能目标已完成。旧测试套件最终为 **16 passed、1 skipped**；原 STFT Worker、三人游戏权限和通关流程通过；真实 faster-whisper tiny CPU 服务已接入现有任务表，并通过提交、去重、真实 Worker 推理、时间戳返回、发布和公共证据板展示的端到端验证。前端 TypeScript 检查与 Vite 构建通过。

本机 20 个不同文本的英语 WAV 在 1 线程和 2 线程分别推理，共 40 次真实模型执行。平均耗时为 3.39 秒和 2.17 秒；本机 2 线程平均快约 35.9%。20 个 STFT Worker 任务平均计算约 59 ms。音频长度增加时 Whisper 耗时上升；模型加载/新进程就绪耗时也明显高于 STFT 任务。

单/双 Worker Pilot 在总推理线程预算相同的情况下均完成 1、5、10、20 项任务，成功率 100%。双 Worker 对 10/20 项队列有较低等待和更高吞吐，但这只是本机 SQLite/Windows 的小规模结果。沙箱对 Worker 子进程的 CPU/RSS 计数异常，因此并发实验不报告 CPU 时间和 Worker 内存。

**不能据本机结果宣称 2 vCPU/4 GiB ECS 已验证可部署。** 若后续课程部署规格仍为 Ubuntu 22.04、2 vCPU、4 GiB，建议先只部署一个 1 线程 Whisper Worker，在隔离环境测 cgroup CPU/RSS、模型下载和 API/MySQL 共存；不建议在该规格上直接安排双 ASR Worker。尚未实测 Linux、Docker、ECS、Kubernetes 或 GPU。

## 1. Phase 0 停滞原因和基础功能恢复

已复现的问题及修复见 [baseline_repair.md](baseline_repair.md)：

- 多个测试文件从 `test_game` 导入相同的全局 TestClient 和同一临时 SQLite。遗留任务可能被后续 Worker 测试先领取。每条测试结束后重建临时数据库 schema，未删除断言；最终整套运行通过。
- Windows 的 `Popen.terminate()` 是强制结束，不能依赖 FastAPI shutdown 或 Worker 的退出清理。临时 SQLite 随后触发 `WinError 32`。测试现在通过显式 Worker 停止文件和仅测试环境注册的数据库池关闭路由有序退出。
- 早期执行上下文还曾阻止 TestClient 创建本机 asyncio socketpair；获准在本机回环执行后，测试可正常运行。这是本地沙箱限制，不表示集群网络状态。

验证结果：

| 项目 | 结果 | 证据 |
|---|---:|---|
| 全套后端 pytest | 16 passed、1 skipped | `logs/pytest_full.txt` |
| Live 两 API/一 Worker、重启和租约恢复 | 2 passed；自然租约恢复约 5.4 秒 | `logs/pytest_full.txt` |
| 游戏权限、分析、结果揭示和持久化 | 通过 | pytest 与 `stft_benchmark.csv` |
| ASR Worker 与 STFT Worker 任务类型隔离 | 通过 | 新 ASR 单测与真实 ASR E2E |
| 旧 schema 加列、历史任务默认 `stft`、重复迁移 | 通过 | 新增迁移测试 |
| 前端构建 | 通过：`vue-tsc -b && vite build` | `logs/frontend_build.txt` |
| Docker/Kubernetes、ECS 服务状态 | 未验证：本机无 Docker/kubectl/集群凭据 | `kubernetes_status.md` |

## 2. Whisper 服务接入和安全边界

- 模型：`Systran/faster-whisper-tiny`，Whisper tiny 多语言权重，revision `d90ca5fe260221311c53c58e660288d3deb8d356`。
- 推理：CPU、INT8、`num_workers=1`；测量线程数为 1 与 2；解码 beam size 1。
- 本机缓存总计 78,207,992 字节，其中 `model.bin` 为 75,538,270 字节。缓存和虚拟环境不包含在交付包。
- Python 3.12 中较新 CTranslate2 在该 Windows 环境加载模型时发生原生访问冲突；固定到 `ctranslate2==4.4.0` 后成功。PyAV 19 与当前 `faster-whisper` 的 `metadata_errors` 参数不兼容；固定到 `av==18.1.1` 后成功。具体锁文件见 `requirements-lock.txt`。
- Whisper 在 ASR Worker 启动时加载一次。ASR Worker 只领取 `task_type='asr'`，原 Worker 只领取 `task_type='stft'`。领取仍使用条件更新、租约和 owner 条件写回；ASR 租约默认 1800 秒、最多重试 3 次。
- 为兼容旧数据，`analysis_tasks.task_type` 增量迁移，默认 `stft`，迁移可重复执行。真实历史 MySQL 实例未连接；迁移在临时 SQLite 验证。
- 游戏正式语音证据是本机 TTS 产生的英文剧情内容，文本参考存在 `backend/case_data/speech/catalog.json`。API 仅服务白名单证据 ID，客户端不能提交任意文件路径。转录结果来自真实模型迭代输出，不是预设回填。
- 报告发布后以 `A{id}` 卡片进入公共证据板；原 STFT 仍使用 `F{id}`。私人证据、房间成员访问和原游戏通关流程没有放宽。

真实 ASR E2E（依据原始 `logs/asr_e2e.json` 和 `logs/asr_e2e_console.txt` 更正）：17.287 秒录音、762,392 字节；模型载入 0.627 秒；排队 1.939 秒；Worker 推理 2.673 秒，包含领取与持久化的 Worker 墙钟时间为 2.705 秒。报告发布成功，公共板卡片含模型转录，重复提交返回相同任务。此前文字中的 0.678/2.082/2.773 秒与原始记录不一致，现以原始 JSON 为准。识别文本和分段时间戳见 `logs/asr_e2e.json`。

## 3. Whisper 性能结果

测试语料由本机 Microsoft Zira TTS 生成，20 条独立文本/音频，英语、22050 Hz、单声道、每个名义时长档 4 条；实测时长均保存在 `whisper_benchmark.csv`。实际时长档均值约为 4.61、8.96、16.29、30.64、63.28 秒。每条音频在每个线程配置执行一次，共 40 次真正模型推理。每条 `audio_id` 不同，没有任务结果缓存复用。

| CPU 线程 | 实际推理 N | 平均墙钟 | P50 | P95（nearest rank） | 平均 CPU 时间 | 平均 RTF | 平均 WER / CER |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 20 | 3.388 s | 2.644 s | 6.419 s | 3.355 s | 0.230 | 3.44% / 3.15% |
| 2 | 20 | 2.173 s | 1.706 s | 4.168 s | 4.224 s | 0.148 | 3.44% / 3.15% |

RTF = 完整转录推理耗时 / 音频实际时长。2 线程在本机平均耗时下降 35.9%，但线程数限制不等于 2 vCPU 容器 quota，也不能直接投射到 ECS。

| 实际音频长度档均值 | 推理均值（1 线程） | 推理均值（2 线程） |
|---:|---:|---:|
| 4.61 s | 2.233 s | 1.465 s |
| 8.96 s | 2.326 s | 1.532 s |
| 16.29 s | 2.715 s | 1.691 s |
| 30.64 s | 3.795 s | 2.314 s |
| 63.28 s | 5.872 s | 3.863 s |

模型启动和内存：

| 线程 | 新 Python 进程到模型就绪均值（3 次） | `ASRService.load()` 均值 | 模型加载后 RSS 均值 | 推理期间 RSS 最大采样值 |
|---:|---:|---:|---:|---:|
| 1 | 2.498 s | 0.467 s | 130.7 MiB | 283.8 MiB |
| 2 | 2.466 s | 0.444 s | 130.7 MiB | 295.1 MiB |

新进程到就绪包含 Python 启动、模块导入和本地缓存读取；不包含首次权重下载。推理 RSS 每 10 ms 采样，短暂峰值可能漏采；模型常驻 RSS 是模型加载后读数。CPU 时间是当前进程用户态+内核态累计增量，2 线程组可能大于墙钟时间。Windows 仅有 Microsoft Zira 英语语音，因此没有中文语音样本，不能据此评价中文 CER 或中文识别质量。英文 WER/CER 只代表这组合成语音及本文归一化规则，不代表自然录音质量。

## 4. 原 STFT 基准与 Whisper 对比

通过隔离临时 SQLite、API 和原 Worker 顺序执行 20 个不同区间/声道方法的 STFT 任务，均成功；任务输入是原游戏 8 秒双声道合成广播，每次分析 2 秒。Worker `duration_seconds` 均值 59.0 ms，P50 58.9 ms，P95 66.4 ms；平均排队 15.9 ms，平均端到端观测时间 168.3 ms。端到端值受 TestClient 和轮询影响，不等同于纯计算时间。任务没有因相同参数被去重。

Phase 0 中的约 16 ms 热计算在本次 20 个 API/Worker 实验中没有复现；实测中位数约 59 ms，95 分位约 66 ms。两阶段环境、音频序列和计时边界可能不同，不能把两者差异解释成纯算法回退。另一个隔离 E2E 探针测得一次首次 right-channel Worker 计算 529 ms、一次后续 left-channel 64 ms；首次耗时包含进程内冷初始化因素，不作为稳态 STFT 估计。去重请求复用同一任务约 20 ms，未计入 STFT 真实计算。

按单任务统计，Whisper 约比本 STFT Worker 任务重 37–57 倍；但输入规模明显不同：Whisper 处理 4–71 秒语音并完成解码，STFT 处理 2 秒片段。因此这说明两种任务的服务开销差异，不是等长输入的纯算法比较。STFT 的进程 RSS/CPU 时间未能通过当前 Windows 采样器可靠读取，CSV 留空；不拿空值或估计值与 Whisper 对比。音频长度越长，Whisper 耗时总体越高，数据可为后续 TARA 的任务长度特征提供初始样本；尚不足以训练模型。

## 5. 并发 Worker Pilot

所有任务均是新建 pending DB 行，音频 ID 不同，无结果复用；服务先启动并载入模型，再批量提交任务。单 Worker 为 2 推理线程，双 Worker 为各 1 线程，总线程预算均为 2。双 Worker 不是 Kubernetes 多 Pod 实验。

| Worker | 提交任务 | 成功/失败 | 全部完成 | 吞吐（任务/秒） | 排队 P50 / P95 |
|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 1 / 0 | 2.65 s | 0.377 | 0.98 / 0.98 s |
| 1 | 5 | 5 / 0 | 9.11 s | 0.549 | 4.28 / 7.46 s |
| 1 | 10 | 10 / 0 | 17.37 s | 0.576 | 7.91 / 15.53 s |
| 1 | 20 | 20 / 0 | 47.29 s | 0.423 | 16.96 / 38.73 s |
| 2 | 1 | 1 / 0 | 3.45 s | 0.290 | 1.00 / 1.00 s |
| 2 | 5 | 5 / 0 | 8.55 s | 0.585 | 3.63 / 6.07 s |
| 2 | 10 | 10 / 0 | 14.11 s | 0.709 | 6.08 / 11.27 s |
| 2 | 20 | 20 / 0 | 36.95 s | 0.541 | 12.59 / 29.26 s |

双 Worker 在 10/20 队列完成时间分别降低约 19%/22%，P95 等待分别降低约 27%/24%；对 1 个任务，多 Worker 反而多付一次启动/轮询成本。结果说明并行可降低本机排队，但没有证据支持在 2 vCPU ECS 同时运行两个模型进程。八组共 72 个任务均成功，没有观察到任务重复重领；重试计数均为零。

## 6. ECS 初步可行性

按用户提供的候选规格（Ubuntu 22.04、2 vCPU、4 GiB、40 GiB 系统盘、5 Mbps 峰值带宽）做初步评估，**不是实时 ECS 检查**。组件资源建议和限制详见 [ecs_resource_feasibility.md](ecs_resource_feasibility.md)。

结论：单 ASR Worker 在架构上有希望，但应从 CPU 1 线程、内存 request 512 MiB / limit 768 MiB 起步，并为操作系统、Kubernetes、API、MySQL 和监控保留空间；这是部署试验起始值，不是保证值。双 Worker 会增加模型副本内存并争抢 2 vCPU，不建议作为 2 vCPU/4 GiB 默认配置。80 MiB 以内模型权重缓存单独看不大；镜像、数据库、日志、PV 与系统文件才是 40 GiB 预算的主要不确定项。5 Mbps 下，仅 78.2 MB 模型权重的理论下限约 125 秒，实际下载更久，生产镜像应预置或持久缓存模型。

后续云端必须实测：CTranslate2/PyAV 在 Ubuntu 22.04 x86_64 的安装/推理、容器 memory peak、CPU throttling、模型冷启动/拉取、MySQL 与 Prometheus 共存、任务租约、HPA CPU 指标、Deployment 扩缩容。当前没有 `kubectl` 或 kubeconfig，不能检查历史记录中的 96% CPU requests、共享 Adapter/APIService 占用或 Metrics Server 状态。

## 7. OCR Phase 1B 建议

建议 **进入独立的 Phase 1B 原型设计/轻量接入验证**，但不要把 OCR 与 Whisper 同时塞进 2 vCPU 节点，也不要在 Phase 1A 安装 OCR。PaddleOCR 官方文档当前说明 PaddleOCR 3.x Python 包需要 Python 3.9+，CPU 推理使用 PaddlePaddle 3.x；其 Linux x86-64 高性能 CPU 路径支持 Python 3.9–3.12。[安装文档](https://www.paddleocr.ai/main/en/version3.x/installation.html) 与 [CPU 快速开始](https://www.paddleocr.ai/latest/en/quick_start.html) 支持把 Python 3.12 作为候选，但不证明本项目当前 NumPy/SciPy 组合可直接共存，也不提供本机的 OCR RSS/准确率结果。

Phase 1B 应先用独立 Python 环境和一个轻量中文印刷体模型，测依赖冲突、模型下载大小、模型常驻/峰值内存、冷启动、OCR CER 和证据剧情关联，再决定是否复用 ASR 任务通道。若 2 vCPU/4 GiB 是硬约束，先在隔离环境单独跑 OCR，不要与 Whisper Worker 同时扩成双模型常驻。

## 8. 图表与复现

图表均由交付 CSV 生成，参见 `figures/`。复现命令、服务启动与边界写在 [reproduce.md](reproduce.md)。原始测试与模型日志见 `logs/`，逐任务数据见 CSV/JSON；Phase 1A 源码 patch 单独交付为 `git_diff.patch`。
