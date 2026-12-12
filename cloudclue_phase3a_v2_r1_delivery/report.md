# Phase 3A-V2-R1 报告：模拟器正确性修复与重新评估

**状态：只做代码修复、单元测试、离线回放与真实性校验；未启动任何 Kubernetes 实验、未重采数据、未训练新模型。**
执行时间：18:08–18:38 CST（约 30 分钟，含调试），之后停止。

---

## 1. 修复的三处关键错误

| # | 位置 | 原错误 | 修复 |
|---|---|---|---|
| 1 | `policy_v2.simulate_candidate` | `ready = target - len(starting)`：把候选新增的 Worker 当作立即可用，且忽略正在执行任务的剩余时间 | 重写为 `_worker_free_times()`：区分**空闲**（now）、**忙碌**（now+剩余预测）、**启动中**（真实 ready_at）、**新增**（now+6 s 启动延迟）；忙碌 Worker 不会被缩容移除 |
| 2 | `replay_simulator._state` | 没有把 running 任务传给决策模块 | `State.running_remaining` 传入每个忙碌 Worker 的**预测剩余**；真实耗时只用于推进完成事件（ORACLE 除外） |
| 3 | 模拟架构 | 单池、1 秒固定步长、资源核算无固定窗口 | 事件驱动（到达/完成/Pod Ready/控制周期），**ASR 与 STFT 独立队列与 Worker 池**，FIFO 领取，资源按固定观测窗口（最后到达 +120 s）对 capacity 积分 |

同时修正：候选副本上限取 `MAX_REPLICAS={asr:3, stft:3}`（quota 5Gi 下 ASR 最多 3 个 512Mi Worker）；资源成本包含启动、执行、空闲与缩容等待期间的分配量。

## 2. 单元测试（全部通过）

```
PASS A: 2 replicas, 1 idle + 1 starting, 5x4s -> max wait 10s (got 10.0)
PASS B: busy 15s remaining, 5x4s, 1 replica -> max wait 31s, 3 violations
PASS C: queue read failure holds current replicas
PASS D: scale-down never drops a running task
PASS E: STFT task only served by the STFT pool
PASS F: identical replica timeline + window -> identical core-seconds
6/6 passed
```

测试 A/B 的数值与要求完全一致（10 s 而非 8 s；31 s 与 3 个违约）。

## 3. 轨迹核对：196 vs 184

- 原始记录：`comparison_tasks.jsonl` 172 条 + `active_test_tasks.jsonl` 24 条 = **196 条**。
- 回放校准集实际 **184 条**：12 条任务在 `runs.csv` 记录的运行窗口之外（提交时间早于/晚于记录的 start–finish 边界），按窗口切分后被排除，未做任何补齐。
- 每条轨迹任务数已核对：duration_mix 12×4、whisper_burst 16×4、mixed 12×4、active 24，合计 184；无重复 task_id、无遗漏（与 MySQL 导出逐一比对）。

## 4. 模拟器真实性验证

用真实运行记录的副本时间线回放同一批任务，比较模拟与真实（12 次真实运行）：

| 指标 | 结果 |
|---|---|
| 副本变化次数 | **12/12 次完全一致**（模拟的 capacity 变化次数 = 真实 applied 事件数） |
| P95 等待偏差 | 平均 **+3.82 s**（模拟偏高），范围 1.5–5.8 s |
| SLO 违约率偏差 | 平均 **+14.6 个百分点**（模拟偏高） |
| 定性重现 | 复现了"TARA duration_mix r1 少扩一个副本导致违约"这一关键现象（真实 P95 28.96 s / 25% 违约，模拟 25.27 s / 25% 违约） |

**结论**：模拟器能正确重现副本变化次数与关键定性现象，但**绝对等待时间系统性高估约 4 s**。因此本轮只用它做**相对比较**，不宣称离线结果能预测真实部署的绝对延迟。

## 5. 重新评估（37 条轨迹）

### 5.1 校准集（Phase 3A 真实轨迹，13 条 / 184 条任务）

| 策略 | P95 等待 | P95 端到端 | SLO 违约率 | CPU 核秒 | 副本变化 |
|---|---|---|---|---|---|
| FIXED | 19.51 | 22.44 | 17.3% | 253.8 | 0.00 |
| QUEUE | 14.76 | 17.69 | 5.9% | 338.8 | 1.69 |
| QUEUE-V2 | **13.40** | **16.32** | **0.0%** | 370.8 | 2.31 |
| TARA-V1 | 19.51 | 22.44 | 17.3% | 253.8 | 0.00 |
| MEAN-WORK-V2 | 13.66 | 16.58 | **0.0%** | 313.8 | 1.23 |
| TARA-V2 | 13.66 | 16.58 | **0.0%** | 315.4 | 1.23 |
| ORACLE | 13.66 | 16.58 | **0.0%** | 315.4 | 1.23 |

### 5.2 验证集（Phase 2B 24 轮，585 条任务；未参与调参）

所有策略 P95 等待 ≈0.89 s、违约率 0%（任务到达稀疏，1 副本即可满足 SLO），QUEUE-V2 略优（0.847 s，资源 +2%）。该集合**无法区分**成本估计方式。

### 5.3 必答问题

1. **TARA-V2 相对平均成本是否改变更多决策？** 没有。1 656 个决策时刻中 TARA-V2 与 MEAN-WORK-V2 仅 **4** 个不同（0.24%）。
2. **ORACLE 是否有明显提升空间？** 没有。ORACLE 与 TARA-V2 **0** 个决策不同、指标完全相同 —— 说明在这批负载下，逐任务成本估计的"完美版本"也无法改善调度。
3. **相近 SLO 违约率下能否省资源？** 能。相对 QUEUE-V2：违约率同为 0%，P95 差 +0.26 s，CPU 核秒 315.4 vs 370.8（**省 14.9%**），副本变化 1.23 vs 2.31。
4. **相近资源下能否降低违约率？** 能。相对 QUEUE-V1（338.8 核秒）：TARA-V2 用更少资源（315.4），违约率 0% vs 5.9%，P95 13.66 vs 14.76。
5. **成本差异与负载密度是否影响收益？** 是。稀疏负载（验证集）下所有策略退化到 1 副本、无差异；只有校准集这种"12–16 个任务在 100 s 内突发、且长短音频混合"的密集负载才出现差异。逐任务估计仍不改变判定——真正的收益来自 V2 框架（模拟 + 立即扩容 + 缩容保护）。

## 6. 结论

- 上一轮"TARA-V2 有一定优势"的结论是在**错误模拟器**下得出的，现已作废；修正后 TARA-V2 相对 QUEUE-V2 **仍有 15% 资源节省**，但这是**框架收益**，不是成本模型收益。
- **当前业务场景下逐任务成本预测的收益有限**：TARA-V2 ≡ MEAN-WORK-V2（4/1656 决策差异），TARA-V2 ≡ ORACLE（0 差异）。不建议继续优化预测模型，除非负载出现更大成本差异（例如长音频占比显著上升）或更强的时间压力。
- 模拟器绝对延迟高估约 4 s、违约率高估约 15 pp，只能用于相对比较；正式结论仍需真实实验。

## 7. 交付

`cloudclue_phase3a_v2_r1_delivery.tar.gz`：修复后的 `policy_v2.py`、`replay_simulator.py`、`test_policy_v2.py`（6/6 通过）、`fidelity_check.py`、`fidelity_check.csv`、`replay_results.csv`（259 行）、`replica_decisions.csv`、`report.md`、`git_diff.patch`、`logs/`。
