# Phase 2B 数据质量报告（data_quality_report.md）

生成时间：2026-12-10（CST）。所有数字来自 `phase2b_process.py` / `phase2a_process.py` 的机器输出与本目录 CSV，未手工改写。

## 1. 正式负载采集完整性

| 检查项 | 结果 |
|---|---|
| 正式轮次 | 24 / 24（A_stable、B_ramp、C_analysis_burst、D_mixed 各 6 轮，随机顺序） |
| 快照总数 | 720（每轮 30 条，10 秒一条） |
| 快照间隔 | 中位数 10.000 s；最小 9.998 s；最大 10.000 s；落在 8–12 s 之外的间隔 0 个 |
| 运行失败 | 0（`failures` 全空） |
| 每轮时长 | 约 300 s；轮间冷却 65 s |
| 采集窗口 | 2026-12-10T02:53:24Z ～ 05:14:20Z |
| 快照重复 | 0（`experiment_id + sample_index` 唯一，时间戳唯一） |

## 2. 标签完整性

| 检查项 | 结果 |
|---|---|
| 可用标签行（未来 60 s 完全可观测） | 552 / 720 |
| 被剔除 | 168 行（轮次尾部 60 s 未完全观测，按设计剔除，未使用任何填充或推测值） |
| 去除的尾部行比例 | 23.3% |
| 标签来源 | 真实 HTTP 事件时间戳（`*-api-events.jsonl`），路由与状态码均为实测 |

## 3. 控制器可观测特征

| 检查项 | 结果 |
|---|---|
| 历史负载特征来源 | Prometheus 已抓取计数器（`game_business_requests_total`、`game_events_total{event="stft_submitted"}`、`asr_submitted`），非负载脚本内部计数 |
| Prometheus 导出点数 | api_requests 8 399 点；stft_arrivals 8 488 点；asr_arrivals 8 488 点（1 s 步长） |
| 计数器回绕/重置 | 0 |
| 历史特征缺失值 | 0 |
| 特征可用时刻延迟 | 最大 0.507 s（抓取时刻 + 0.5 s 安全边界） |
| 泄漏检查 | `timeseries_future_feature_leak_columns` 为空；负载生成器的 HTTP 事件仅用于标签与审计字段（`*_audit_only`） |
| 抓取失败 | api / kube-exporter / stft / asr 四项在 720 条快照中全部为 up |

## 4. 跨轮状态残留（重要边界）

| 检查项 | 结果 | 说明 |
|---|---|---|
| 60 s 活跃房间/玩家在轮次起点为 0 | 24 / 24 | 新增短窗口指标无跨轮残留 |
| 旧 15 分钟 `active_players` 在轮次起点非 0 | 23 / 24 | 旧仪表盘保留上一轮数据，最大值 93 |
| 旧 `stage_revealed` 在轮次起点非 0 | 23 / 24 | 最大 24 个已揭晓房间 |

结论：BALP 只使用 60 s 活跃指标，并用**相邻全局抓取的正向差分**近似阶段进入数（`stage_*_rises_10s`），不把残留的绝对阶段值当成本轮即时状态。精确的每房间阶段转换事件仍是已知改进项。

## 5. 真实任务一致性

| 检查项 | 结果 |
|---|---|
| MySQL 导出的真实任务 | 585（STFT 390、Whisper/ASR 195） |
| 成功 / 失败 | 585 / 0 |
| 缺失 CPU 时间 | 0 |
| 缺失资源配置 | 0 |
| 重复 task_id | 0 |
| 提交事件与任务时间不匹配（>5 s） | 0 |
| 队列等待与实际时间戳不一致 | 0 |
| 非正执行时间 / 非正 CPU 时间 | 0 |
| CPU 归因方法 | `serial_worker_process_time_delta`（串行 Worker 进程时间差，单任务可归因） |
| 任务到达与快照计数一致性 | `task_arrival_mismatch_runs = 0` |

## 6. 资源保护

| 检查项 | 结果 |
|---|---|
| 主机 MemAvailable 最小值（24 轮期间） | 6 083 576 KiB ≈ 5.80 GiB（安全线 2 GiB，未接近） |
| Swap 使用 | 748–841 MiB（未新增 swap 压力；`pswpin` 增量 0） |
| 主机 CPU PSI some avg10 | 中位数 0，最大 5.6 |
| 原纠错系统 | 全程 `active`，HTTP 200（每次运行前后检查） |
| K3s | 全程 active，未重装、未改配置 |
| ResourceQuota | 未修改（limits.cpu 8、limits.memory 4Gi） |

## 7. TARA 数据集质量

| 检查项 | 结果 |
|---|---|
| ASR 真实执行记录 | 120（40 位独立 LibriSpeech 说话人 × 3 档资源配置） |
| ASR 三档配置 | 500m/512Mi/1 线程、1000m/512Mi/1 线程、2000m/768Mi/2 线程 |
| STFT 真实执行记录 | 156（12 份独立来源 × 13 组参数） |
| STFT 来源数 | 12（来自 12 位不同说话人，非同一素材重复） |
| STFT n_fft 覆盖 | 256 / 512 / 1024 / 2048 |
| STFT hop_length 覆盖 | 64 / 96 / 128 / 256 / 512 / 1024 |
| STFT 分析方法覆盖 | mix / left / right / difference |
| STFT 分析区间 | 1.5–30 s（按来源时长截断） |
| 单任务内存采样 | 120/120（ASR）与 156/156（STFT）均有 `task_container_memory_peak_bytes` |
| 缺失 CPU 时间 | 0 |
| 失败任务 | 0 |
| 音频时长与输入字节 | 来自真实文件（FLAC STREAMINFO / WAV 头），非估算 |

已知局限（写入报告，不隐藏）：

1. 内核 5.15 的 cgroup v2 无 `memory.peak` 文件，Pod 级内存峰值改用 Worker 内 20 ms 采样的单任务容器峰值等价替代（`memory_peak_source=max_sampled_task_container_memory`）。
2. STFT Worker 在全部 TARA 记录中固定 500m/512Mi，因为本次只对 ASR 做了三档资源臂；STFT 的成本差异来自参数与时长。
3. 任务内存峰值包含常驻解释器/Pod 开销，不等于音频增量内存。
