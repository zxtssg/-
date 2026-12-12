# STATUS — CloudClue Phase 2A

**状态：已完成；停止于 Phase 2A。** vm-132 的现有 K3s 中已部署本项目轻量 Prometheus、namespace 只读指标导出器和 schema v3；API/STFT/ASR 与监控组件均已就绪。Prometheus 的 API、STFT、ASR、Kubernetes 四个抓取目标在八轮全部240条原始快照中均 `up`。

- 四种真实 HTTP 游戏场景各2轮、每轮5分钟：8轮成功、64房间、240快照、128 STFT、64 Whisper 任务、192完整未来标签。
- MySQL 只读导出的192条任务全部成功，attempts=1；任务必填字段、CPU时间、时间顺序、请求对应和采样周期检查通过。20条原有 WAV 均使用；模型和 Worker配置固定。
- 一次 C 场景首试因34字符房间名触发 API 422，立即停止且未建房/提交任务；保留 `logs/initial_attempt/`，不计入八轮数据。修复后仅重跑 C、D。
- 最低 MemAvailable 6,122,536 KiB；最终约6,132,308 KiB。原纠错服务在采样与结束检查均 active/HTTP 200；未触发2GiB保护阈值。
- 未训练 BALP/TARA，未接入 OCR，未启用智能伸缩或修改原纠错服务；未运行卸载。
- 数据限制：15分钟活跃指标跨轮残留、人工场景、重复音频、固定资源与热 Worker；详见 `data_quality_report.md`。
- 原仓库 pytest 在此前有界检查中停滞；本轮不声称完整测试套件通过，记录见 `logs/pytest_bounded_attempt.txt`。

主报告见 `report.md`；数据口径见 `data_dictionary.md` 与 `metrics_catalog.md`；原始记录、处理脚本、CSV和校验信息均随交付归档。
