# CloudClue Phase 2B — 最终状态（STATUS.md）

更新时间：2026-12-10 15:55 CST（07:55 UTC）
状态：**Phase 2B 已完成并停止；未进入智能伸缩控制器阶段。**

## 完成情况

| 工作项 | 状态 | 证据 |
|---|---|---|
| 24 轮正式负载（A/B/C/D 各 6 轮） | 完成 | 720 快照、0 失败、`experiment_manifest.json` |
| Prometheus 历史计数器导出 | 完成 | `prom-counters.json`（8 399 / 8 488 / 8 488 点，1 s 步长） |
| 真实任务导出（MySQL） | 完成 | 585 条（STFT 390、Whisper 195），0 失败 |
| 数据清洗 / 标签 / 质量报告 | 完成 | `workload_timeseries.csv`、`workload_labels.csv`、`data_quality_report.md` |
| BALP B0–B3（30 s / 60 s × 3 目标） | 完成 | `balp_results.csv`、`burst_prediction_results.csv`、`balp_uncertainty.csv` |
| TARA ASR 三档资源臂 | 完成 | 120 条真实任务（40 说话人 × 3 档） |
| TARA STFT 数据集 | 完成 | 156 条真实任务（12 源 × 13 组参数） |
| TARA T0–T3 建模 | 完成 | `tara_results.csv`、`tara_selected_models.json` |
| Pod 启动基准 | 完成 | `pod_startup_benchmark.csv`（5/6/6 s） |
| 最终交付包 | 完成 | `cloudclue_phase2b_delivery_*.tar.gz` + `SHA256SUMS` |

## 关键数字

- 负载：24 轮 / 720 快照 / 552 条完整未来标签；每轮 300 s，间隔 10 s。
- 任务：585 条正式负载任务 + 276 条 TARA 成本任务，全部 succeeded。
- BALP：B3 平均 MAE 13.07，B1 13.75，B2 13.23，B0 21.40；B3 增益仅在 API 60 s 与 Whisper 60 s 上统计显著。
- TARA：ASR 验证集选 T2（CPU MAE 0.053 s vs T0 0.240 s），STFT 验证集选 T1（0.0157 s vs T0 0.0202 s）。
- 资源：MemAvailable 最低 5.80 GiB；原纠错系统全程 HTTP 200；quota 未改。

## 现场状态

- K3s `active`；`cloudclue` namespace 7 个 Pod Running，1 个迁移 Job Completed。
- api / stft-worker 使用 `cloudclue-backend:vm132-p2b-corpus`；asr-worker 使用 `cloudclue-asr-worker:vm132-p2b-corpus` 并已恢复 1000m/512Mi/1 线程基线。
- 三个 Deployment 已恢复 `RollingUpdate`（实验期间因配额用满临时改为 `Recreate`）。
- 原纠错系统 `correct-backend.service` active，HTTP 200；SSH、K3s、配额、OCR 均未改动。

## 未做（按要求）

不实现伸缩控制器、不训练 OCR、不修改原有纠错系统、不进入 Phase 3。
