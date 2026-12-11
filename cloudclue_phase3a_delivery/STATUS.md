# CloudClue Phase 3A — 状态（STATUS.md）

更新时间：2026-12-10 17:05 CST（09:05 UTC）
状态：**Phase 3A 完成并停止**；未执行完整正式对照实验，未接入 OCR，未重跑 Phase 2B 采集。

## 完成情况

| 工作项 | 状态 | 证据 |
|---|---|---|
| TARA 跨语料迁移复核（复现用户数字） | 完成 | `tara_transfer_audit.csv`（CPU 0.5585/1.4300/0.2035，执行 0.5636/1.3815/0.2076） |
| 共线性分析（时长/字节/采样率） | 完成 | `logs/tara_collinearity.json` |
| 修正模型（格式无关 + 游戏域校准） | 完成 | `selected_models.json`、`tara_revised_results.csv`（测试 MAE 0.060 s） |
| Phase 2B 报告 4.3 节勘误 | 完成 | `source_changes/report_4_3_correction.md` |
| 队列读取接口 `/api/ops/queue` | 完成 | 镜像 `cloudclue-backend:vm132-p3a` 已部署 |
| 待处理工作量估计（pending + running 剩余） | 完成 | `controller/workload.py`，离线检查通过 |
| 控制器 5 模式 + shadow | 完成 | `controller/`、`controller_decisions.csv`、`shadow_mode_results.csv` |
| namespace 级最小权限 RBAC | 完成 | SA/Role/RoleBinding；实测拒绝 secret/node/其他 namespace/api scale |
| 配额核算与调整（用户授权） | 完成 | `resource_budget.md`：limits.memory 4Gi → 5Gi |
| Shadow 验证（含真实突发队列） | 完成 | `shadow_mode_results.csv` |
| 真实 1→2 扩容 / 2→1 缩容 | 完成 | `scaling_events.csv`、`scaling_smoke_results.csv`（08:47:39 / 08:49:14） |
| 任务完整性（无丢失/无重复） | 完成 | 24/24 succeeded，attempts=1 |
| QUEUE vs TARA 小规模预实验 | 完成 | `preliminary_comparison.csv`（3 场景 × 2 重复 × 2 控制器） |
| 交付包 | 完成 | `cloudclue_phase3a_delivery_*.tar.gz` + `SHA256SUMS` |

## 关键数字

- 成本模型（游戏域测试集，4 个未见 audio_id、38 条任务）：CPU MAE 0.0596 s、执行 MAE 0.0591 s；域内均值基线 0.632/0.638 s；冻结 T2 1.136/1.087 s。
- 冻结 T2 在 195 条真实任务上 CPU MAE 1.4300 s，比均值基线 0.5585 s 还差 —— 跨语料失效已复现。
- 真实伸缩：ASR 1→2 于 08:47:39（pending=4、running=1、total_work≈8.06 s），2→1 于 08:49:14（队列已空、90 s 稳定窗口满足）。
- 配额：扩容前 limits.memory 448Mi 余量，缺口 64Mi；授权后 5Gi，余量 1376Mi。
- 原纠错系统全程 active、HTTP 200；MemAvailable 最低约 5.8 GiB（Phase 2B 记录）/ 期间 6.1–6.5 GiB。

## 现场状态

- `asr-worker`、`stft-worker` 均 1 副本，使用 `vm132-p3a` / `vm132-p2b-corpus` 镜像。
- 控制器在主机以普通用户运行，使用 8 小时命名空间令牌（600 权限），未挂载管理员 kubeconfig。
- K3s、SSH、原纠错系统、Phase 2B 数据均未改动；Phase 2B 的 24 轮数据未重跑。

## 未做（按要求）

不进行完整正式对照实验、不实现动态 CPU 档位、不接入 OCR、不改动原纠错系统、不重装 K3s。
