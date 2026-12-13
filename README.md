# CloudClue · 面向突发异构 AI 任务的状态感知非对称弹性伸缩云服务

> 最终方案：**CSAA（Continuous-State Aware Asymmetric Autoscaling）**
> 在真实 K3s 集群上运行的“三人在线推理游戏 + 异步 AI 计算 + 弹性伸缩”系统。

游戏中的语音证据会异步提交给 **Whisper（语音识别）** 与 **STFT（频谱分析）** Worker；
控制器根据任务队列状态自动调整 Whisper Worker 副本数（1–2），在保证排队体验的同时回收空闲资源。

## 目录

| 路径 | 内容 |
|---|---|
| `controller/` | **CSAA 控制器**（M1 + M2）、最终配置、代价与预测模型 JSON、单元测试 |
| `backend/` | FastAPI 后端、STFT/Whisper Worker、遥测、声学定位/演示模块、语料 catalog、测试 |
| `frontend/` | Vue 3 游戏前端（含房间退出、声学分析实验室） |
| `deploy/k8s/` | Kustomize 部署清单（base / vm132 overlay / monitoring / phase2a） |
| `kubernetes/` | 控制器 RBAC 与 HPA 对照清单 |
| `experiments/` | 负载生成、容量测试、预测实验、消融实验脚本与冻结轨迹 |
| `docs/results/` | 报告使用的修正后结果 CSV（消融、基线、容量、HPA 对照、机制事件） |
| `docs/legacy/` | 早期声学定位/弱标签/预测实验的说明与协议（保留备查，不参与最终方案） |
| `docs/GAME_README.md` | 游戏本体的开发与运行说明 |
| `scripts/` | 控制器运行、队列监控、预检脚本 |

## 最终结果（真实 K3s，同一 96 条任务双突发轨迹）

| 方法 | M1 | M2 | 全程 P95 | 第二次突发 P95 | 分配 CPU 核秒 | SLO 违约 |
|---|---|---|---|---|---|---|
| A 原始 FAST-QUEUE（4 次均值） | × | × | 16.68 s | 16.99 s | 386.4 | 0% |
| B 仅 M1 | ✓ | × | 7.98 s | **2.45 s** | 445.6 | 0% |
| C 仅 M2 | × | ✓ | 9.23 s | 8.23 s | 420.3 | 0% |
| **D CSAA** | ✓ | ✓ | **5.08 s** | 2.76 s | 449.3 | 0% |

- 相比原始算法：全程 P95 **−69.6%**，第二次突发 P95 **−83.7%**，代价是分配核秒 **+16.3%**。
- 相比历史 HPA（非同期参考）：双突发 P95 **−54.8%**、资源 +2.8%；单突发 P95 +13.6%、资源 −4.2%。
- 消融显示 **M1 是证据最充分的机制**；M2 在 M1 开启时未被触发，联合增益不能单独归因于 M2。

完整叙述见 [`FINAL_REPORT.md`](FINAL_REPORT.md)，原始数据见 [`docs/results/`](docs/results)。

## 算法

```
副本需求   N = clip(ceil(Q / 2), 1, 2)              Q = pending 任务数
M1        连续状态感知缩容：缩容资格必须在连续有效观测中成立；
          繁忙 / 全忙 / 最老等待 / Pod 启动中 / 数据无效或采样中断 都会清零缩容计时
M2        非对称冷却：上一次成功操作是缩容时，新的有效扩容请求不受该次 45 s 冷却限制
执行保护   5 s 控制周期、90 s 缩容稳定窗口、45 s 冷却、配额与启动保护、副本 1–2
```

控制器每 5 s 读取 `/api/ops/queue`（pending/running、每个任务的输入属性、最老等待），
结合 Deployment 状态与 ResourceQuota，只 patch 指定 Deployment 的 `scale` 子资源。

## 运行

```bash
# 部署应用（需已有 K3s 集群与 namespace cloudclue）
kubectl apply -k deploy/k8s/overlays/vm132

# 控制器权限（namespace 级最小权限）
kubectl apply -f kubernetes/autoscaler-rbac.yaml
kubectl -n cloudclue create token cloudclue-autoscaler --duration=2h > .runtime/autoscaler.token

# 启动 CSAA 控制器（M1/M2 已在配置中开启）
python controller/controller.py --config controller/controller_config.yaml
```

启动 banner 会打印 `build_sha256 / config_sha256 / run_id / m1_enabled / m2_enabled`，
用于确认“部署的代码 = 运行的代码”；正式负载前可用 `scripts/preflight.py` 校验读权限与 server dry-run。

单测：`python controller/test_controller.py`（20 项，覆盖 M1 计时重置、M2 放行、失败路径、
配额/启动保护、无需求不扩容等）。

## 数据与许可

- 音频语料：LibriSpeech test-clean（CC BY 4.0，见 `backend/case_data/phase2b/LICENSE.TXT`）与游戏内录音；
  仓库仅保留游戏运行所需的音频，实验语料音频不随仓库分发。
- 20 s 排队阈值是项目内部实验 SLO，不代表真实业务 SLA。
- 早期预测模型（BALP/TARA）与声学定位实验保留在代码与 `docs/legacy/`，属探索性成果，不参与最终方案。
