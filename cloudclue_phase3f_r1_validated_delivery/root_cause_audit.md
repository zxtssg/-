# 根因与代码审计（root_cause_audit.md）

## 1. 服务器现场核实（2026-12-11 07:34 UTC）

| 项 | 实测 |
|---|---|
| `controller.py` md5 | `71b04bd63cdd17ee67a407ac2c218a25`（与 Phase 3E 交付源码一致） |
| `policy.py` md5 | `4671db0c66501ddd6756321351668bb9`（一致） |
| ASR Deployment | `requests.cpu=500m, memory=384Mi`；`limits.cpu=1000m, memory=512Mi`；镜像 `cloudclue-asr-worker:vm132-p2b-corpus` |
| **terminationGracePeriodSeconds** | **180 s**（不是 30 s） |
| Git 状态 | `/home/ubuntu/cloudclue` 不是 git 仓库（代码以文件形式同步，无版本历史） |
| ServiceAccount token | 2 小时短期令牌，07:35 重新签发并预检通过 |
| HPA | 实验前不存在；每轮运行前 `delete hpa` 并轮询副本数 |

## 2. 原缩容计时器的真实规则

```python
if need < current:
    if oldest_wait > 40: return hold_oldest_wait     # 不清零 down_since
    if running >= current: return hold_busy          # 不清零 down_since
    if down_since is None: down_since = now
    if now - down_since < 90: return stabilizing_down
    if now < cooldown_until: return cooldown
    ...
```

- 计时器在**第一次出现 need<current** 时启动；
- **忙碌 / 最老等待 / 冷却 / Pod 启动中都不清零**；
- 只有 `need > current` 或 `need == current` 会清零；
- `cooldown_until` 只在 **scale patch 成功后**设置（`applied == "yes"` 分支内），值为 `now + 45`。

## 3. Phase 3E 双突发失败的真实因果链（用户已重放验证）

1. 66.0 s：第一次突发结束，`down_since=66.0`，开始累计 90 s 计时；
2. 125 s：第二次突发开始；
3. 136.1–146.1 s：两个 Worker 都繁忙，`hold_busy` **不清零**，计时继续；
4. **156.1 s**：计时满 90 s，控制器缩容 2→1 —— 此时使用的是一个已经过期的"低负载"状态；
5. 同时设置 `cooldown_until = 201.1`；
6. 171.1 s：`pending=3` 已满足 `ceil(3/2)=2` 的扩容条件，但被 cooldown 阻止；
7. 186.1 s：`pending=8` 仍被阻止；196.2 s：最老等待 19.481 s 仍被阻止；
8. **201.2 s** 才重新扩容，211.2 s 才观测到两个 Ready 副本；
9. 6 个违约任务的提交时刻集中在 176.667–185 s —— 完全落在"错误缩容 + 冷却阻塞"窗口内。

**结论：RQ1 的根因是缩容计时器使用了过期的低负载状态（M1 针对此）；RQ2 的根因是缩容后设置的双向冷却阻止了紧急回扩（M2 针对此）。**

## 4. 本轮实现的两个开关（默认关闭 = 原行为）

### M1 `continuous_down_stabilization`

开启时在 `decide()` 内：

- `need >= current` → 清零；
- `hold_busy` → 清零；
- `hold_oldest_wait` → 清零；
- `starting > 0` → 清零；
- 队列数据不可用 / 被截断 / 采样年龄 > 30 s → **禁止缩容并清零**（新增 `hold_invalid_data` 分支）；
- 冷却仍作为独立执行保护，不与"低负载是否连续成立"混淆。

### M2 `asymmetric_cooldown`

- 记录 `last_direction`（仅在 scale 成功后更新）；
- 当 `last_direction == "down"` 且新的有效扩容请求成立时，**跳过 45 s 冷却**（`m2_bypass=True` 记录在决策日志）；
- 其余方向组合仍走原冷却；队列阈值、确认次数、副本上限、配额与启动保护全部不变。

## 5. 任务安全

- `terminationGracePeriodSeconds=180 s`，远大于单任务最长执行（实测约 6 s），SIGTERM 后 Worker 会完成当前同步任务再退出；
- 租约 120 s、重领 `attempts+1`、写回有 worker 归属校验，不会重复写回；
- 本轮所有任务 `attempts=1`（见 `task_records.csv`），无丢失、无重复。

## 6. 单元测试

`unit_test_results.txt`：15/15 通过，覆盖连续 89/90 s、忙碌重置、突发后不得复用旧计时、数据异常/截断/过期禁止缩容、M2 关闭仍受冷却、M2 开启可回扩、配额不可绕过、启动保护、无需求不扩容、scale 失败不更新状态（源码顺序断言）、180 s 优雅退出。

## 7. 历史决策重放的局限

`historical_decision_replay.csv` 用记录中的 pending/running/current 重建状态，但**缺少内部的 `down_since` / `cooldown_until` 字段**，因此无法从零复现原轨迹；重放在 175.1 s 处对四个变体都出现偏差，说明该重建方式不足以做反事实判断。

因此本轮的因果结论**以用户提供的、带完整内部状态的 57 个决策点重放为准**（66/136.1/156.1/171.1/186.1/196.2/201.2 各点行为已在上文列出），本文件与交付的 CSV 只作为该重放的补充证据，不单独作为结论依据。
