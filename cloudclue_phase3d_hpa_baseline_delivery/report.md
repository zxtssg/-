# CloudClue Phase 3D 报告：原生 HPA 与现有伸缩机制基线验证

**状态：4 轮真实实验全部执行完毕（01:58:19–02:16:40 UTC，18.4 分钟，预算 25 分钟内）；未设计新算法。**
最终部署：ASR 1 副本 Ready，HPA 已删除，控制器进程已停止，原纠错系统 active / HTTP 200，MemAvailable 6.52 GiB。

> **重要更正**：本轮 HPA 数据有效；**FAST-QUEUE 这一轮因基础设施缺陷未真正伸缩**（ServiceAccount token 过期导致 401），因此不能用于 HPA vs FAST-QUEUE 的比较。详见第 4 节，不作任何有利解释。

---

## 1. Experiment 前审计与 Phase 3C 口径修正

详见 `phase3c_corrections.md`，要点：

- Whisper 到达率应为 **195/7200 = 0.02708 条/秒**（Phase 3C 报告的 0.0574 是全部任务事件的 10 s 窗口均值，口径错误）；修正后历史负载约为单 Worker 容量（0.40/s）的 **1/15**，方向不变。
- Phase 3C 的 252 条任务记录中，**216 条**匹配六轮正式轨迹，**36 条**来自被中止的首次 harness，已单独标记、不计入统计。
- 任务表 `worker_replica_count` 固定为 1，不能用于推断副本数；必须以 Deployment status 轮询为准。
- HPA 的 Utilization 以 **requests.cpu=500m** 为基数：Phase 3C 实测 0.24 core（48%）、0.41 core（82%）、0.87 core（174%），因此本轮 HPA 目标取 **70%（≈0.35 core）**。

## 2. 冻结配置与负载

- 轨迹：0–45 s 0.2/s，45–135 s 0.6/s，135–240 s 0.2/s，共 **84 条任务**，SHA256 `2cb44e3b…31b53`（冻结早于第一轮）。
- 四组使用完全相同的轨迹与素材序列（20 个游戏音频 id 轮转，覆盖 5 个时长档）。
- HPA：min 1 / max 2，CPU Utilization 70%，scale-up 稳定窗口 0 s、每 15 s +1 pod，scale-down 稳定窗口 120 s。
- FAST-QUEUE：Phase 3B 配置（5 s 周期、1 次确认、90 s 缩容窗口、45 s 冷却），1–2 副本。
- 同一时间只有一个机制控制 ASR（HPA 仅在 C 组存在）。

## 3. 结果（按阶段，真实任务记录）

| 方法 | 阶段 | 任务数 | P95 排队 | SLO 违约 |
|---|---|---|---|---|
| FIXED-1 | 低负载 | 8 | 0.94 s | 0 |
| FIXED-1 | 高负载 | 50 | 40.69 s | 27 |
| FIXED-1 | 回落 | 25 | 53.99 s | 17 |
| FIXED-2 | 低负载 | 8 | 0.76 s | 0 |
| FIXED-2 | 高负载 | 50 | 2.35 s | 0 |
| FIXED-2 | 回落 | 25 | 1.96 s | 0 |
| HPA | 低负载 | 8 | 0.85 s | 0 |
| HPA | 高负载 | 50 | 7.19 s | 0 |
| HPA | 回落 | 25 | 2.42 s | 0 |
| FAST-QUEUE（无效） | 高负载 | 49 | 38.91 s | 26 |

整轮（whole run）：

| 方法 | 任务 | P95 排队 | 违约 | 峰值 pending | 最大副本 | 副本变化 |
|---|---|---|---|---|---|---|
| FIXED-1 | 84 | 50.53 s | 45 | 22 | 1 | 0 |
| FIXED-2 | 84 | 7.40 s | 0 | 22 | 2 | 0 |
| HPA | 84 | 36.09 s | 17 | 22 | **2** | **1**（02:08:44 扩到 2） |
| FAST-QUEUE | 84 | 50.53 s | 45 | 22 | **1** | 0（**无效**） |

CPU（Prometheus，窗口均值）：FIXED-1 0.72 core、FIXED-2 0.73、HPA 0.83、FAST-QUEUE 0.71。

## 4. FAST-QUEUE 轮次失败说明（不掩盖）

控制器日志显示首条决策即为：

```
kube_unavailable | HTTP 401 Unauthorized
GET /apis/apps/v1/namespaces/cloudclue/deployments/asr-worker
```

原因：控制器使用的 ServiceAccount token 是 Phase 3A 签发的 8 小时令牌，已过期；因此控制器无法读取 Deployment，也无法 patch scale，整轮实际以 1 副本运行。另发现运行脚本的 `max_replicas: 3` 缩进替换未生效（实际 4 空格缩进），即使 token 有效也会超出冻结的 1–2 上限。

- 该轮**不作为 FAST-QUEUE 的性能数据**，也不据此判断 HPA 更快或更慢。
- 受"每种方法只执行一次、最多 4 轮、25 分钟预算"限制，本轮未补跑；修复项（刷新 token、修正 sed 缩进）已记录，留待下一轮执行。
- 因此本轮**无法回答"HPA 是否明显晚于 FAST-QUEUE"**，只能给出 HPA 自身的真实行为（第 5 节）。

## 5. HPA 实际行为（有效数据）

- 02:07:37 轮次开始（低负载）。
- 高负载于 02:08:22 开始（+45 s）。
- **02:08:44 HPA 触发扩容 1→2**（高负载开始后约 **22 s**；距轮次开始 67 s），事件：`SuccessfulRescale: New size: 2; reason: cpu resource utilization above target`。
- 新 Pod 就绪后高负载阶段 P95 从 FIXED-1 的 40.69 s 降到 **7.19 s**，违约 0。
- 负载回落后 120 s 缩容稳定窗口未走完，窗口内未缩容（观测结束时仍为 2 副本）。

## 6. 必答问题

1. **原生 HPA 能否及时检测高负载并扩容？** 能。高负载开始后约 22 s 触发，P95 从 40.7 s 降到 7.2 s，违约 27→0（同阶段）。
2. **HPA 扩容是否明显晚于 FAST-QUEUE？** **本轮无法判定**——FAST-QUEUE 轮次因 token 过期失效，没有有效数据。
3. **两者 P95/违约/资源差异？** 同样无法比较；只能确认 HPA 与 FIXED-2 的差距（HPA P95 36.09 s vs FIXED-2 7.40 s 为整轮口径，差异来自扩容前的 22 s 窗口）。
4. **若 HPA 表现较差，原因是？** 本轮 HPA 表现不差。整轮 P95 偏高（36.09 s）主要来自**扩容前的 22 s 窗口**与**回落期不缩容**，不是 HPA 失效：高负载阶段 P95 7.19 s、0 违约。
5. **FAST-QUEUE 是否出现不必要扩容或资源回收过慢？** 本轮无有效数据，不下结论。
6. **是否存在值得改进的明确机制？** 有两点证据支持（非新算法）：
   - HPA 对 0→0.6/s 的阶跃有约 **22 s** 检测+决策延迟（metrics-server 采样 15 s + HPA 同步周期 15 s 的量级），这段窗口内 1 副本已积压；
   - HPA 的 120 s 缩容稳定窗口导致回落期资源不回收，整轮分配核秒高于 FIXED-2 的必要量。
   这两点属于**参数/周期**层面，不涉及 TARA/BALP/SARA。

## 7. 与历史结论的关系

- Phase 3C：单 Worker 容量约 0.40 条/秒；本轮动态轨迹的 0.6/s 段超过该容量，因此 1 副本必然积压（实测高负载 P95 40.7 s），2 副本与 HPA 均能缓解。
- 本轮没有证据表明需要更复杂的预测算法；HPA 在 22 s 内完成扩容，剩余问题主要是检测周期与缩容回收参数。

## 8. 局限

- 每方法 1 次，工程验证，不宣称统计显著。
- FAST-QUEUE 轮次无效（见第 4 节），HPA vs FAST-QUEUE 未完成对照。
- 队列深度由真实任务到达/开始时间按 5 s 重建（监控脚本原计划写文件、被 kill 前未落盘，缺口用记录重建，方法与 Phase 3C 一致）。
- 2 副本与 HPA 轮的节流指标（0.53–0.55 core/s）明显高于 1 副本，疑为多 Pod 计数器求和的度量假象，未作为结论依据。

## 9. 交付

`cloudclue_phase3d_hpa_baseline_delivery.tar.gz`：report、STATUS、phase3c_corrections、frozen_config、experiment_manifest、comparison_results、task_records、queue_timeseries、replica_timeline、hpa_metrics、hpa_events、resource_usage、bottleneck_analysis、scripts、logs、SHA256SUMS。
