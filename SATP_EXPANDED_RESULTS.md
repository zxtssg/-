# SATP 扩展双声道验证与融合定位

日期：2026-12-08。结论：保留原自动定位 v1 作为默认；新增可选的“融合定位（实验）”，已完成本机页面和 Worker 验证，云端镜像尚未更新。该模式不需训练模型。

## 数据与来源划分

采用 Oberman 等的 [SATP 数据集](https://zenodo.org/records/18715282)，[DOI: 10.5281/zenodo.18715282](https://doi.org/10.5281/zenodo.18715282)，CC BY 4.0。音频原为伦敦声景录音，24 位 / 48 kHz 双声道。本轮使用 20 段来源：13 段开发、2 段验证、5 段保留测试；原先已看过的 8 段全部归为开发。新保留集在选择算法和固定代码后才运行。各组按录音文件划分，部分采集地点或条件可能相近，因此不能视为跨城市泛化验证。

源数据由官方 ZIP 逐成员按范围提取，并校验 ZIP CRC32；manifest 保存每段 SHA-256。录音保存在 `experiments/datasets/satp`，由 `.gitignore` 排除，不自动纳入 Git。筛选过程中另下载的 E09 因靠近开发组 E10，未加入本轮评测。保留原有 `manifest.json`，本次分组另存 `manifest_expanded.json`。来源、作者、许可证及变更说明见 `REAL_STEREO_VALIDATION.md`。

## 实验方法

每段录音抽取三个不重叠 8 秒片段，重采样至 22,050 Hz、转 16 位；各片段分别加入弱、中、强三个已知时间/频率/声道的人工持续音，再测试原始增益、左声道×0.55、右声道×0.55。三个算法对每个片段使用相同的确定性输入；候选匹配要求声道正确、频率相差不超过 45 Hz 且时间有重叠。标签是加入信号的参数，结果说明“真实背景中的人造音调定位”，不代表真实案件线索识别准确率。相同录音的片段具有相关性，15 个片段不是 15 个独立地点。

三种基线均取最多前三项；幅度峰值法是为全录音扫描适配的基线，它会尝试返回三个峰，不是完全复现原来的手工选区流程。三方法没有统一校准告警阈值，不据此报告真实误报率。保留测试方案及接纳标准在 `experiments/SATP_EXPANDED_PROTOCOL.md` 中于测试前记录，代码和输入 manifest 的 SHA-256 在 `experiments/expanded_20261208_pre_holdout_freeze.json` 中固定。

## 本机保留集结果

每列分母均为 45：5 条录音 × 3 个片段 × 3 种强度；同一组样本分别执行三个增益条件。

| 条件 | 峰值基线 | 现有 v1 | 增益校正 v2 | 融合方案 |
|---|---:|---:|---:|---:|
| 无额外衰减 | 4/45 | 40/45 | 40/45 | 40/45 |
| 左声道×0.55 | 10/45 | 39/45 | 40/45 | 40/45 |
| 右声道×0.55 | 1/45 | 39/45 | 40/45 | 40/45 |

融合方案按开发集选择为“先取增益校正第一候选，再交替取原始/校正候选；相近时频候选去重”。在保留组中，三个条件均不低于 v1，左右衰减条件各多命中 1 个；5 个来源各自合计也未低于 v1，达到预先设定的初步标准。提升很小，样本来自同一数据集，不能声称普遍更优。融合方案在三个增益条件下的弱信号命中都为 10/15，中等和强信号均为 15/15；弱信号仍存在漏检。

同一轮逐项执行的本机单任务墙钟中位数：峰值基线约 0.0110 秒、v1 约 0.1174 秒、v2 约 0.1267 秒、融合约 0.1393 秒。这是一次本地测量，不是云上吞吐量或服务承诺；验证组测量波动较大。逐样本、强度分组、CPU 和时间结果见 `experiments/expanded_20261208_{development,validation,holdout}_*.json`。保留组融合代码与离线融合结果逐条比对 135/135 一致；对应信息在 `experiments/expanded_20261208_holdout_fusion_adjusted1.json`。

## 游戏接入与兼容

实验室保留“自动定位可疑片段”（v1），另提供“融合定位（实验）”。融合模式任务以 `auto_fusion` 和 `stereo-locator-v2-fusion-experimental` 区分，旧 `auto` 请求、未完成任务和已有报告继续由 v1 处理；任务去重按版本区分。后端和两个 Worker 镜像 Dockerfile 已包含新模块，但本次没有执行 Docker 构建或部署到 ECS。更新云端时需同步升级 API 和 Worker 镜像，不能让旧 Worker 领取新类型任务。

本机 UI：在隔离 SQLite 环境创建房间，选择听众，点击融合定位，Worker 返回约 3.99–5.99 秒、右声道、2401 Hz 的候选；点击候选后，分析区间变为 3.75–6 秒、右声道。单次任务显示耗时 0.298 秒。后端自动测试包含两种 Worker、任务版本/去重、权限和未知版本失败。

## 复现

在项目根目录，使用安装了项目依赖的 Python：

```powershell
$env:OPENBLAS_NUM_THREADS='1'; $env:OMP_NUM_THREADS='1'
python experiments/fetch_satp_expanded.py
python experiments/evaluate_satp_expanded.py --split holdout --variant v1 --output experiments/repro_holdout_v1.json
python experiments/evaluate_satp_expanded.py --split holdout --variant fusion --output experiments/repro_holdout_fusion.json
python -m pytest -q
```

输出路径必须是尚不存在的项目内文件，以避免覆盖已保留的实验结果。重复实验会再次使用这些已公开的保留音频，它们不能再作为将来调整算法后的全新盲测。下一步可在其他来源录音、不同目标形态和新的来源划分上继续验证，再开展云端单/多 Worker 对照。
