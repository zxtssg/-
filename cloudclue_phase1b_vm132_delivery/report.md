# CloudClue Phase1B-VM132 实测报告

## 当前结论

CloudClue 已迁移至 `/home/ubuntu/cloudclue/` 并在单节点 K3s 上部署。MySQL、API、Vue 前端、STFT Worker、Whisper ASR Worker 均通过各自 rollout；MySQL schema v2 迁移和模型 PVC 种入完成。真实语音证据从 HTTP 提交、数据库排队、Worker 推理、结果写回到共享看板均已成功。A/B/C 三组 Kubernetes 资源限额实验各20条既有WAV，全部成功。真实浏览器完成单人房间的 STFT、Whisper、报告保存与公开；三角色 API 完整剧情通过；双 Worker 对照与项目 Pod 重启恢复通过。三人同时浏览器操作及运行中任务强制中断后的租约重领未验证。

## 环境与迁移

实际本地仓库为 `E:\云服务\-`，分支 `cloudclue-intelligent-autoscaling`；未提交的既有修改和 Phase1A 20条WAV一同同步至服务器项目目录。服务器 Ubuntu 22.04.4、20 vCPU、15GiB RAM、4GiB Swap；原有纠错系统约8GiB RSS。K3s 固定 `v1.37.3+k3s1`，使用自带 containerd，保留 CoreDNS、Metrics Server、Local Path Provisioner，关闭 Traefik/ServiceLB。节点 Ready；Pressure 条件在安装后审计均为 False。Kubernetes 管理凭据保持 root-only。`cloudclue` namespace quota 为 limits.cpu 8核、limits.memory 4GiB、requests.storage 8GiB。

服务器访问 Docker Hub 和 Hugging Face 超时。K3s 系统镜像使用官方 air-gap 包（SHA256 `0dc2fb9892e27f19c72ef640310afa20ee418b653a0049b44dce21bafbd8a308`）导入；Python、Node、Nginx、MySQL 基础镜像来自可达的 ECR Public。项目本地 BuildKit v0.35.1 顺序构建并导入应用镜像。Whisper tiny 固定 revision `d90ca5fe260221311c53c58e660288d3deb8d356` 从本地缓存复制，`model.bin` SHA256 `dcb76c6586fc06cbdac6dd21f14cfd129cc4cdd9dce19bf4ffa62e59cbe6e6d1` 在种入 PVC 时再次匹配。

## 部署验证

Local Path PVC 冒烟：临时1Mi PVC Bound，挂载 Pod Ready，删除临时 namespace 后 PV 自动删除。项目 MySQL StatefulSet 的5Gi PVC、模型缓存2Gi PVC 均 Bound。MySQL 8.4 rollout 成功；迁移 Job 输出 `Schema version 2 ready`。API、前端、STFT Worker rollout 成功。ASR 初版因 CTranslate2 4.4.0 wheel 中的共享库要求可执行栈而 CrashLoop；修复镜像仅清除该 ELF 标记，构建时 `import ctranslate2` 成功，ASR 新 Pod 1/1 Ready、0次重启。原有纠错服务在安装、构建、部署、推理和基准各检查点均 active/HTTP 200，未主动修改。

真实 HTTP/MySQL/ASR 链路：创建房间、加入 listener 角色、读取语音证据、提交异步任务、Worker完成推理、查询结果、发布报告、从共享看板读取转录文本均通过。17.2868秒音频的排队时间0.983552秒、Worker耗时3.97093秒、端到端6.07137秒，产生4个片段。此单条链路结果未混入20条资源限额基准。

真实浏览器通过 SSH 本地端口转发连接 vm-132 前端，在测试房间 `6BFFB53D` 完成主页、创建房间、选择听众、STFT 报告 #4、Whisper 报告 #5、两份报告公开。STFT 报告耗时 0.609 秒；Whisper 显示完整四段转录。公共证据板显示两张报告卡。回归过程中发现前端把 ASR 任务混入 STFT 报告列表，选择后触发 Vue `.map` 空值异常；已修复并部署前端 `vm132-p1b-fix1`，重新切换 STFT 报告不再白屏。

另用真实部署 API 在独立房间 `7BC14B78` 完成三人游戏验收：听众、电台员工、记者加入；未共享的私人证据返回 404，共享后跨角色可读；三份关键证据解锁问题；差分 STFT 真实任务成功、耗时 0.0859542 秒，报告公开后其他角色可见；三题得分 3/3，揭晓真相，再次查询房间仍为 `revealed`。该实验是三角色 API 端到端，尚未用三个独立浏览器完成页面操作。

## Whisper A/B/C 真实基准

三组依次运行同一批20条 Phase1A WAV，总音频时长各495.125秒；每个输入均由独立 Job 中的同一固定模型真实推理。Job完成后清理。原始逐条CSV在 `logs/whisper-arm-*.csv`，合并表在 `whisper_benchmark.csv`，统计表在 `whisper_arm_summary.csv`。

| 组别 | CPU/内存上限 | 线程 | 成功 | 平均推理 | P95推理 | 聚合RTF | CPU节流累计 | 采样内存峰值 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| A | 500m/512Mi | 1 | 20/20 | 4.937s | 9.576s | 0.199 | 66.857s | 329.4MiB |
| B | 1000m/512Mi | 1 | 20/20 | 2.384s | 4.495s | 0.096 | 0.671s | 311.6MiB |
| C | 2000m/768Mi | 2 | 20/20 | 1.314s | 2.531s | 0.053 | 0.113s | 308.1MiB |

模型加载时间 A/B/C 分别0.733/0.618/0.262秒；从新进程启动至模型就绪分别1.407/0.962/0.591秒。CPU 节流为 cgroup `cpu.stat` 的累计增量。该容器没有 `memory.peak`，峰值取每10ms采样的 `memory.current`，短暂峰值可能漏掉；它不是精确内核峰值。独立 Job 没有测 Pod Ready 时间或异步 API 任务总耗时，相应 CSV 单元格留空。基准期间观测到的最低主机 MemAvailable 约5.81GiB，纠错服务检查均通过。前两次基准脚本错误未执行任何合法推理，不计入60条结果，原始错误保存在 logs。

## 单/双 Worker 对照

真实 API 异步任务按 20 个独立房间提交，每组各做 3 次独立重复；每轮使用同一条游戏内 17.2868 秒语音证据，房间隔离以避免任务去重。它不是 Phase1A 的20条不同 WAV，因此仅用于本组内部对照。单 Worker 限额 1000m CPU/512MiB，双 Worker 各 500m CPU/512MiB；总 CPU 限额相同，但双 Worker 总内存限额增至 1024MiB。每轮 20/20 成功，六轮共 120 个真实任务，失败 0。原始逐任务和逐轮 JSON/CSV 位于 `logs/scaling-results/`，汇总位于 `worker_scaling_benchmark.csv`。

| 配置 | 平均吞吐（任务/秒） | 平均20任务总耗时 | 平均排队 | 三轮 P95 排队均值 |
|---|---:|---:|---:|---:|
| 1 Worker × 1000m | 0.4854 | 41.21 秒 | 17.64 秒 | 32.80 秒 |
| 2 Worker × 500m | 0.4750 | 42.14 秒 | 16.94 秒 | 33.14 秒 |

双 Worker 平均吞吐在该样本和配置下低约 2.1%，未显示吞吐提升。排队均值略低但 P95 略高；仅 3 次重复，不把细小差异解释为稳定性能优势。运行脚本全程在每轮前后检查原有纠错服务 HTTP 200 与主机 MemAvailable≥2GiB，最低打印值约 5.71GiB。结束时恢复原始 ASR Deployment 1副本、500m/512MiB，rollout 成功。双 Worker Pod 的实时 CPU、内存峰值和 Ready 秒数本轮未采集，不推断这些数值。

## 项目 Pod 重启恢复

在项目专用房间 `F11CA5DB` 中，把 ASR Worker 从1副本缩至0，确认语音任务 #127 留在 pending，再恢复为1副本；任务随后成功，Worker 耗时3.98463秒。接着仅删除并重建 CloudClue MySQL Pod，等待 Ready，用原房间凭证重新读取房间与已完成任务，数据仍在。测试前后 MemAvailable 分别6,250,348/6,471,328 KiB，原有纠错服务 HTTP 200。原始结果见 `logs/restart-recovery.json`。这验证了排队任务跨 Worker 停启和 MySQL PVC 持久化；未故意中断运行中的任务，所以 120 秒租约到期后的重领仍未实测。

## 问题回答

1. **K3s 是否部署成功？** 是，Node Ready，基础组件、Metrics API 与动态 PVC 均实测通过。
2. **原有纠错系统是否受影响？** 已检查的所有时点均 active/HTTP 200；未停止或修改它。尚无全天候监控结论。
3. **CloudClue 是否真正端到端验证？** 三角色 API 完整剧情、语音分析与报告共享链路、浏览器单人 STFT/Whisper 报告公开，以及排队任务和 MySQL 重启恢复均通过；三人同时浏览器操作未验证。
4. **Whisper 服务器性能？** 三组各20/20成功，平均4.937/2.384/1.314秒；详见上表及原始CSV。
5. **双 Worker 是否提高吞吐？** 在相同1000m总CPU、20个隔离任务、各3次重复下，未提高：平均吞吐0.4854降至0.4750任务/秒。两组内存总上限不同，结论仅适用于本次配置。
6. **剩余资源支持 PaddleOCR？** 基准时主机仍有至少约5.81GiB MemAvailable，但未部署/测量 PaddleOCR，容量结论待OCR实测。
7. **是否必须增加内存？** 当前单副本系统、三组 Whisper 基准和双 Worker 对照均未触及2GiB安全线；没有必须扩容的实测证据。OCR需再测。
8. **能否进入下一阶段？** 核心部署、三角色 API 剧情、语音推理、双 Worker 容量和项目 Pod 重启恢复均具备条件，可以进入下一阶段的数据采集设计。三人同时浏览器回归和运行中任务租约重领可作为后续补测，不把它们写成已通过。

## 边界与交付状态

上一轮 pytest 单项测试曾在12秒外部超时，5秒 faulthandler 只捕获 `pathlib.Path.__init__`，未定位根因；本轮未重跑整套 pytest，未删除断言。真实部署的定向 API/浏览器验收与 pytest 状态分开记录。

未接入 PaddleOCR、未训练 BALP/TARA、未实现智能伸缩，也未卸载 K3s。备份与支持 dry-run 的卸载脚本已准备；本轮不执行卸载。交付包包含源文件、原始实验数据、报告和 SHA256SUMS，不含服务器凭据。
