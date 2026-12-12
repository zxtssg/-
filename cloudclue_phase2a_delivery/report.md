# CloudClue Phase 2A：业务指标监控与真实数据采集预实验

## 结论与范围

本阶段在 vm-132 现有单节点 K3s 的 `cloudclue` namespace 内完成轻量 Prometheus 监控、真实 HTTP 游戏负载、任务级记录及未来30/60秒负载标签。未训练 BALP/TARA，未部署 OCR 或自动伸缩控制器，也未修改原有纠错系统。开发分支为 `cloudclue-intelligent-autoscaling`，基线 commit 为 `29a82e8137880a71ae07a12608037e58dc5f59cf`；分支之前已有未提交的 Phase 1 修改，`git_diff.patch` 包含这些累计 tracked 差异，Phase 2A 新文件另见 `source_changes/`。

八轮有效实验共建立64个三人房间，产生240条10秒快照、128条 STFT 与64条 Whisper 真实任务记录，以及192条完整可观测的未来标签。192条任务均成功、各执行1次；没有把被 API 去重的返回当成新计算。一次 C 场景启动失败收到 HTTP 422，原因是房间名34字符超过 API 的32字符上限。该次8条快照、0房间、0任务单独保存在 `logs/initial_attempt/`，不纳入有效数据；修短房间名后只重跑 C、D，A、B 原记录保留。

## 部署与监控实证

用户在自己的 SSH 终端运行 root-only 部署脚本；原始输出见 `logs/user_deploy_phase2a.txt`。MySQL 增量迁移至 schema v3；API、STFT、ASR、Prometheus、namespace 只读 Kubernetes 导出器均为1/1 Ready。Prometheus 采用 `quay.io/prometheus/prometheus:v2.55.1`、10秒抓取、1Gi Bound PVC、12小时/700MB 保留，Service 为 ClusterIP。Kubernetes 导出器只对本 namespace 的 Pod、Deployment、Metrics API 有读取权限。部署后 namespace limits 合计4.4 CPU、3648Mi，低于既有 ResourceQuota 的8 CPU、4Gi；原有监控栈和系统组件没有被修改。

实际目标响应见 `logs/prometheus_targets.json`。API、STFT Worker、ASR Worker、Kubernetes 四个抓取目标在有效数据的每一条原始向量中均为 `up`，各240/240。指标涵盖 API 请求数/速率/延迟/错误/活跃请求，房间、玩家、角色、阶段、证据和报告，任务状态、等待和执行时间，以及 Pod CPU、内存、requests/limits、Ready 副本和容器 CPU 节流。指标清单、窗口定义和暂缺指标见 `metrics_catalog.md`；room_id、player_id、task_id 不作 Prometheus 标签。Pod 严格 Ready 耗时和 MySQL/前端 cgroup 节流仍缺。

八轮快照中的最低主机 MemAvailable 为6,122,536 KiB（约5.84 GiB）；实验结束后为6,132,308 KiB。Swap 约653–661 MiB，未观察到明显增长。原有 `correct-backend.service` 在采样和结束检查均 active/HTTP 200，CloudClue API 结束检查为 `{"ok":true}`。8轮共有0次实验 API 错误事件。保护脚本每10秒检查原服务和2GiB可用内存阈值，未触发停机条件。

## 数据与预测目标

BALP 以时间 `t` 的游戏/队列/资源状态及过去10秒真实请求计数，预测严格未来 `(t,t+30s]` 与 `(t,t+60s]` 的游戏 API、STFT、Whisper 请求数。API 目标来自本次负载生成器真实 HTTP 事件日志，代表实验游戏流量；Prometheus `http_requests_total` 保留全服务计数，两者口径不同。按真实实验结束时间把最后未观察到完整60秒的窗口右删失，240条快照中192条有完整标签；没有把未观测未来记为零。脚本预定操作时刻不进入特征。

TARA 用提交时可获得的音频文件大小/时长/采样率/声道、STFT 区间/方法/n_fft/hop_length、Whisper 模型/beam，以及预定 Worker CPU、内存、线程和副本配置，预测单任务 CPU 时间与执行墙钟时间。`cpu_time_seconds` 由串行 Worker 计算段前后的 `time.process_time()` 差值获得，包含该进程所有线程的 CPU 和极少量后台开销；容器 cgroup 累计 CPU 只作系统指标，未分摊给任务。排队时长、任务状态、完成时刻、实测耗时、转录片段数仅为标签或事后分析字段。详见 `data_dictionary.md`。

## 八轮真实预实验

| 场景 | 轮次 | 房间 | 快照 | STFT | Whisper | 任务失败 | 最大待处理任务 |
|---|---:|---:|---:|---:|---:|---:|---:|
| A 低并发稳定 | 2 | 16 | 60 | 32 | 16 | 0 | 1 |
| B 玩家逐渐增加 | 2 | 16 | 60 | 32 | 16 | 0 | 1 |
| C 分析阶段集中 | 2 | 16 | 60 | 32 | 16 | 0 | 4 |
| D STFT/Whisper混合 | 2 | 16 | 60 | 32 | 16 | 0 | 2 |

每房间经真实 HTTP 完成创建、三人加入与角色选择、私有线索查看、线索共享、两次 STFT、一次 Whisper、结果查询、报告共享、3/3推理结论与揭晓。Whisper 使用 Phase 1A 已有20条 WAV（本轮没有重新生成），位于隔离测试素材目录；STFT 使用原剧情 L1 音频。20个 ASR 文件 ID 均在64条任务中出现。每房间操作延迟随机，场景与轮次有不同种子。`logs/raw/` 保存全部事件、房间映射、快照和 Prometheus 原始向量。

## 描述性结果与初步信号

集中分析 C 场景的未来30秒 API 请求数 P95 约256.85，而 A 场景约45.65；C 的 Whisper 平均排队9.76秒，而 A 为0.59秒，10秒快照记录的最大待处理数为4与1。游戏阶段房间数与未来30秒 STFT 到达的探索性 Pearson 相关为0.185，提示阶段有一定信号，但重复轮次少、操作模式由生成器定义，不构成预测模型有效性的证据。活跃玩家与未来30秒 API 请求的相关为 -0.090：连续轮次共享近15分钟的活跃统计窗口，前一轮房间会带入下一轮，直接用全局人数解释单轮请求量会误导。

Whisper 音频时长与进程 CPU 时间的探索性相关为0.981；不足10秒音频的平均 CPU 时间1.69秒，45秒以上约4.12秒。STFT 分析区间长度与 CPU 时间相关0.785，128条 STFT 平均 CPU 时间0.0543秒、平均执行墙钟0.0669秒；64条 Whisper 平均 CPU 时间2.201秒、平均执行墙钟2.211秒。这些是固定 Worker 配置（STFT 500m/512Mi、Whisper 1000m/512Mi，均单线程/单副本）下的描述。STFT 的 n_fft 恒为2048，Whisper 模型、beam 与资源配置也恒定，不能从本数据估计这些配置变化的因果效果。20条音频被重复使用、所有任务为热 Worker，因此音频相关性和冷启动成本需要更多独立素材与启动轮次验证。

## 数据质量与限制

`quality_summary.json` 与 `data_quality_report.md` 给出逐项审计：192条任务及240条快照的必填字段均无缺失；任务 ID 重复0、请求与任务数不匹配轮次0、提交事件5秒内找不到任务0、时间戳逆序0、任务执行时间/时间戳差异超过1秒0。每轮相邻快照间隔为9.998–10.000秒，四个 Prometheus 目标均未掉线；八轮玩家数和游戏阶段指标均有变化。完成任务的 CPU 时间均为正，归因方式均为 `serial_worker_process_time_delta`。未来标签列没有出现在特征时序 CSV 中；按整轮 `experiment_id` 划分训练/测试，不能随机拆分相邻窗口。

局限是连续运行造成的跨轮活跃窗口残留、只有8轮且每轮8房间、固定资源配置、单剧情 STFT 素材、重复20条语音、没有冷启动样本，以及负载生成器与真实玩家行为差异。全服务 Prometheus 请求计数包含实验外请求，而未来 API 标签只计本实验事件。原仓库 pytest 曾在有界运行中停滞，已保存诊断日志；本阶段成功的是部署后真实游戏链路与数据采集，不宣称整套 pytest 全绿。

## 对任务七个问题的回答

1. **Prometheus 是否完成？** 已在本 namespace 部署并实测四个抓取目标持续 `up`，10秒采样。
2. **两种模型需要什么数据？** BALP 用截至 `t` 的行为、队列、资源和历史请求，预测未来30/60秒到达量；TARA 用提交时输入属性和预定 Worker 配置，预测单任务 CPU/墙钟时间。字段见 `data_dictionary.md`。
3. **实际多少有效记录？** 八轮、240条时序快照、192条完整未来标签、128条 STFT 与64条 Whisper 真实成功任务。
4. **行为有负载预测信号吗？** 集中分析场景显著抬高随后 API 请求和 ASR 排队；阶段相关为弱正值。尚需自然行为与更多独立轮次验证。
5. **任务属性有成本信号吗？** 音频时长与 Whisper CPU 时间、STFT 区间与 STFT CPU 时间均显示较强探索性相关；固定配置下不能评估资源配置效应。
6. **质量或泄漏问题？** 必填、去重、时间戳、来源对应均通过；末尾窗口已右删失、事后字段未进特征。跨轮活跃状态残留、固定配置和重复语音是重要限制。
7. **下一阶段扩大哪些场景？** 增加真实玩家或更自然的操作间隔、每场景更多独立轮次和轮间冷却、更多音频来源/长度及 STFT 输入和参数、冷启动与不同 CPU/线程/副本配置；继续记录原服务保护指标。

本阶段到此停止，不进入 BALP/TARA 训练或自动伸缩实现。备份与 dry-run 卸载脚本已登记在 `installation_manifest.json`，未执行卸载。
