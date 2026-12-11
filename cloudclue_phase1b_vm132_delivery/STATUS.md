# STATUS — CloudClue Phase1B-VM132

## 已完成

- 本地分支 `cloudclue-intelligent-autoscaling` 的现有修改与20条既有语音样本同步至 `/home/ubuntu/cloudclue/`，未覆盖旧代码或原有纠错系统。
- K3s `v1.37.3+k3s1` 安装；Node、CoreDNS、Metrics Server、Local Path Provisioner Ready，临时 PVC 动态供给通过。
- CloudClue 独立 namespace：MySQL 8.4 StatefulSet、Vue 前端、FastAPI、STFT Worker、Whisper ASR Worker 各1副本；数据库 schema v2 和模型缓存 PVC 成功。
- ASR 可执行栈问题修复并部署 `vm132-p1b-fix1`；前端 ASR/STFT 报告切换白屏问题修复并部署 `vm132-p1b-fix1`。
- 实际浏览器房间 `6BFFB53D`：STFT/Whisper 完成、报告保存、公共证据板两卡显示；真实部署三角色 API 房间 `7BC14B78`：私人线索授权、共享、差分 STFT、3/3推理与揭晓完成。
- Whisper A/B/C 三组各20条既有 WAV：均20/20成功，平均耗时4.937/2.384/1.314秒。原始结果、节流与采样内存峰值见 CSV。
- 单/双 ASR Worker 相同总 CPU 1000m，各三轮20个隔离任务：共120/120成功；平均吞吐0.4854与0.4750任务/秒，双 Worker 未提高吞吐；已恢复单 Worker 500m/512MiB。
- ASR Worker 从0恢复1副本后，原先排队的语音任务 #127 成功；MySQL Pod 重建后房间和任务结果仍可读取。纠错服务在验证后 HTTP 200。
- `backup.sh`、支持 dry-run 的 `uninstall.sh` 与安装清单已准备。本阶段没有执行卸载。

## 未测与限制

- 未在三个独立浏览器同时完成三人操作。完整三角色剧情在真实部署 API 级别已通过。
- 未强制中断正在运行的 Worker 任务，故120秒租约失效重领尚无实测结论。
- A/B/C 独立 Job 的 Pod Ready 秒数与异步任务总耗时没有测量。双 Worker 对照没有采集 Pod 级资源峰值。
- PaddleOCR、BALP、TARA、智能伸缩控制器、正式大规模对照实验均未执行，符合本轮边界。
- Docker Hub 与 Hugging Face 服务器侧 HTTPS 超时，已通过 ECR Public 和本地固定模型缓存完成本轮部署。

## 原有系统保护

原纠错系统未停止、未修改。最近一次项目重启验证后 `correct-backend.service` active、HTTP 200；主机 MemAvailable 6,471,328 KiB，高于2GiB停止线。一次性报告不能替代持续监控。
