# CloudClue — 面向突发异构 AI 任务的状态感知非对称弹性伸缩云服务系统

本项目是一个运行在真实 K3s 集群上的三人在线推理游戏 + 异步 AI 计算 + 弹性伸缩系统。
游戏中的语音证据会异步提交给 **Whisper（语音识别）** 与 **STFT（频谱分析）** Worker，
系统根据任务队列状态自动调整 Whisper Worker 的副本数（1–2），在保证排队体验的同时回收空闲资源。

最终采用的伸缩控制器是 **CSAA（Continuous-State Aware Asymmetric Autoscaling）**：

```
副本需求      N = clip(ceil(Q / 2), 1, 2)                  # 原始 FAST-QUEUE 公式
改进 M1       连续状态感知缩容：缩容资格必须在连续有效观测中成立，繁忙/启动/数据无效即清零计时
改进 M2       非对称冷却：缩容后的有效扩容请求不受该次缩容设置的 45 s 冷却限制
执行保护      5 s 控制周期、90 s 缩容稳定窗口、45 s 冷却、配额与启动保护、副本 1–2
```

## 最终实验结果（真实 K3s 部署，96 条任务的双突发轨迹）

| 方法 | M1 | M2 | 全程 P95 排队 | 第二次突发 P95 | 分配 CPU 核秒 | SLO 违约 |
|---|---|---|---|---|---|---|
| A 原始 FAST-QUEUE（4 次重复均值） | × | × | 16.68 s | 16.99 s | 386.4 | 0% |
| B 仅 M1 | ✓ | × | 7.98 s | **2.45 s** | 445.6 | 0% |
| C 仅 M2 | × | ✓ | 9.23 s | 8.23 s | 420.3 | 0% |
| **D CSAA（M1 + M2）** | ✓ | ✓ | **5.08 s** | 2.76 s | 449.3 | 0% |

- 相比原始算法：全程 P95 **−69.6%**，第二次突发 P95 **−83.7%**；代价是分配核秒 **+16.3%**（因为不再错误提前缩容）。
- 相比历史 HPA（非同期参考）：双突发全程 P95 **−54.8%**，资源 **+2.8%**；单突发 P95 +13.6%、资源 −4.2%。
- **证据最强的是 M1**；M2 的独立收益在 M1 开启时未被触发，联合增益尚不能归因于 M2。

完整叙述见 [`FINAL_REPORT.md`](FINAL_REPORT.md)，机制消融原始数据见 [`docs/results/`](docs/results)。

## 系统结构

```
玩家 ──> Vue 前端 ──> FastAPI 后端 ──> MySQL 异步任务队列
                                        ├── STFT Worker（固定 1 副本，纯 CPU 频谱分析）
                                        └── Whisper Worker（1–2 副本，faster-whisper tiny/int8）
CSAA 控制器 ── 读取 /api/ops/queue + Deployment/配额状态 ──> Kubernetes scale 子资源
Prometheus + 自研 kube-exporter ── 采集 Pod CPU/内存/节流/副本数
```

控制器只做一件事：调整 `asr-worker`（以及按配置的 `stft-worker`）的副本数。
它使用 namespace 级 ServiceAccount 的最小权限 RBAC（仅读取 Pod/Deployment/ResourceQuota，
仅 patch 指定 Deployment 的 `scale` 子资源）。

## 目录

| 路径 | 内容 |
|---|---|
| `controller/` | **CSAA 控制器源码**、最终配置、代价/预测模型（JSON，无需 numpy） |
| `backend/` | FastAPI 后端、STFT/Whisper Worker、遥测、数据库迁移、测试 |
| `frontend/` | Vue 游戏前端 |
| `deploy/k8s/` | Kustomize 部署清单（base / vm132 overlay / monitoring / phase2a） |
| `kubernetes/` | HPA（对照用）与控制器 RBAC 清单 |
| `experiments/` | 负载生成、容量测试、预测实验、消融实验脚本与冻结轨迹 |
| `docs/results/` | 论文/报告使用的修正后结果 CSV |
| `docs/` | 机制审计、回放、预检与部署证据 |

不包含：音频语料（LibriSpeech / 游戏音频，可按脚本重新生成或下载）、模型缓存、构建产物。

## 快速开始（本地/服务器）

```bash
# 1) 部署（假设已有 K3s 集群与 namespace cloudclue）
kubectl apply -k deploy/k8s/overlays/vm132

# 2) 控制器 RBAC 与短期令牌
kubectl apply -f kubernetes/autoscaler-rbac.yaml
kubectl -n cloudclue create token cloudclue-autoscaler --duration=2h > .runtime/autoscaler.token

# 3) 配置：controller/controller_config.yaml（CSAA 默认 M1+M2 开启）
python controller/controller.py --config controller/controller_config.yaml
```

控制器的启动 banner 会打印 `build_sha256 / config_sha256 / run_id / m1_enabled / m2_enabled`，
用于确认"部署的代码 = 运行的代码"。

## 实验复现

```bash
# 容量曲线（固定副本，open-loop）
python experiments/phase3c_submit.py --trace experiments/phase3c/traces/rate_0.6.json --out /tmp/a.json --tag rate06

# 双突发消融（A/B/C/D 由配置开关控制）
M1=true  M2=false  → controller/controller_config.yaml 中 guards.continuous_down_stabilization
M1=false M2=true   → guards.asymmetric_cooldown
```

## 关键结论

1. **问题不是扩容公式，而是控制状态机**：原版在第二次突发期间使用了过期的低负载计时（156 s 错误缩容），
   并用扩缩容共用的 45 s 冷却阻塞了随后的紧急回扩（201 s 才恢复）。
2. **M1 是主要贡献**：繁忙/启动/数据无效时清零缩容计时，第二次突发期间不再缩容，P95 从 16.99 s 降到 2.45 s。
3. **M2 是恢复保护**：实测把缩容后的可回扩时间从 191.5 s 提前到 171.5 s（提前约 20 s），
   但在 M1 开启时不会触发，因此联合增益不能单独归功于它。
4. **预测模型（BALP/TARA）是探索性成果**：预测精度提升没有转化为调度收益
   （1656 次 ASR 决策中逐任务成本预测与平均成本仅 4 次不同），最终方案不依赖它们。

## 许可与数据

- 游戏代码：课程项目内部使用。
- 音频语料：LibriSpeech test-clean，CC BY 4.0（见 `backend/case_data/phase2b/LICENSE.TXT`）。
- 报告中的 20 s 排队阈值是项目内部实验 SLO，不代表真实业务 SLA。
