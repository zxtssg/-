# 双声道定位：轻量模型与跨数据集对照

日期：2026-12-08；结论：轻量模型已训练并完成一次外部对照；由于未达到预设的背景触发约束，仅保留为离线实验，游戏仍使用现有规则，未更新云端。

## 数据和许可

1. **SATP Dataset v1.5**：Oberman, Tin; Mitchell, Andrew; Aletta, Francesco; Almagro Pastor, José Antonio; Jambrošić, Kristian; Kang, Jian. [Zenodo / DOI 10.5281/zenodo.18715282](https://zenodo.org/records/18715282)，CC BY 4.0。使用全部 27 段 24 位 / 48 kHz 双耳场景录音：25 段训练、W06/W22 两段验证。这两段在此前规则实验里已经检查过，所以验证组仅供开发选参，不是全新测试。上游要求引用数据集及采集论文，详见 `REAL_STEREO_VALIDATION.md`。
2. **Soundscape Stimuli**：Magrath, Paul. [Zenodo / DOI 10.5281/zenodo.20997635](https://zenodo.org/records/20997635)，CC BY 4.0。使用 10 段声景用于外部测试；原始声场以一阶 Ambisonic 格式采集，随后渲染为立体声双耳音频，不能称为未经处理的双麦克风原始信号。多个录音来自同一公园，不等于 10 个互相独立的地点。

原始 WAV 位于 `experiments/datasets/`，已加入 Git 忽略。SATP 逐成员验证官方 ZIP CRC32，外部数据核对 Zenodo 发布的 MD5，两者均登记 SHA-256；37 段音频的 SHA-256 无跨数据集重复。数据被截取、重采样，并在实验中合成人工测试音；公开成果须保留数据集、作者、许可证和这些改动说明。

## 方法与划分

同一段源录音的所有片段和变化放在同一组。两个 SATP 验证录音未参与模型拟合，但已用于前述规则开发；来自另一数据集的 10 段录音仅在模型和阈值冻结后参与外部测试。录音文件级划分不能保证不同地理位置、设备或采集条件完全独立。

每段音频取三个 8 秒片段；每个片段生成弱、中、强三种单声道窄带人工测试音，以及无额外衰减、左声道乘 0.55、右声道乘 0.55 的条件；另运行未注入测试音的背景。**背景来自真实录音，目标标签来自程序注入的测试音**。目标命中判定要求声道一致、频率误差不超过 45 Hz、时间有重叠；不能把它解释为真实案件线索识别。

每个样本先由现有 v1 和增益校正 v2 分别产生最多三个候选，再合并为最多六个不重复候选。模型仅对候选排序，不生成新候选。六项可解释特征为：频谱突出度、左右声道差异、支持帧数、候选持续时间、规则得分和原始/均衡来源；不输入目标时频、音频名称或源 ID。

使用 NumPy + SciPy 编写类别平衡、L2 正则化的逻辑回归，不依赖 scikit-learn、没有加载不可信 pickle。25 段训练音频产生 900 个测试样本、2304 条候选，其中 612 条与注入目标匹配。标准化参数只取训练组；L2 从预先列出的 0.0001、0.001、0.01、0.1 中按验证组规则选择，最终为 0.1。权重及特征顺序保存在 `experiments/light_model_study/model.json`；分数用于排序，不是经过校准的概率。

三种方案分别以验证组未注入背景的最高候选分数的第 90 百分位作为各自阈值；严格高于才展示候选。这是验证集上的规则，不保证外部背景维持相同触发率。参数和阈值在提取外部测试候选之前固定，代码、模型、训练样本与数据清单的 SHA-256 记录在 `experiments/light_model_study/freeze.json`。

## 外部测试：一次结果

每个增益条件：10 段音频×3 个片段×3 种强度，共 **90 个加入测试音**的样本；另有 10×3=**30 个未注入测试音**的背景片段。不同片段和变换来自同一来源，统计上相关。

| 方法 | 原始增益 Top-3 | 左衰减 Top-3 | 右衰减 Top-3 | 未注入背景触发（每条件） |
|---|---:|---:|---:|---:|
| 原 v1 | 67/90 | 68/90 | 63/90 | 0/30 |
| 规则融合 | 69/90 | 70/90 | 69/90 | 0/30 |
| 轻量模型 | 72/90 | 72/90 | 72/90 | 2/30 |

未注入背景触发仅表示“未加入实验目标时仍有候选超过阈值”，不等同于带真实案件标注的误报率。候选池的理论命中上限分别为 74/90、74/90、75/90：模型只能重排候选，无法找回两个前置定位器都没有产生的目标。

模型在三种条件下命中数高于规则融合，但每个条件在未注入背景多触发 2/30，约高 6.7 个百分点，超过事先设定的 5 个百分点容差；因此**没有达到接入实验模式的预设指标，未替换或接入游戏**。结果包含于 `experiments/light_model_study/external_holdout_report.json`，包括逐条候选、来源和完整阈值；此前测试过的外部录音未来不能再作为调参后的全新盲测。

## 本地计算耗时

外部 10 段音频各取首 8 秒，每种方法各跑 3 次，包含候选提取和模型排序，已轮换运行顺序；不包含文件读取、重采样、网络传输或 Worker 排队。单次本机测量中位墙钟时间：v1 约 0.0674 秒、规则融合约 0.1403 秒、轻量模型约 0.1385 秒；每种方法 30 次。过程 CPU 时间与 P95 等原始数据在 `experiments/light_model_study/performance_report.json`。这是本机单次微基准，不能代表云端服务能力。

## 复现与保护现有结果

安装项目已有 NumPy / SciPy / 后端依赖后，在项目根目录依次运行以下步骤：

```powershell
$env:OPENBLAS_NUM_THREADS='1'; $env:OMP_NUM_THREADS='1'; $env:MKL_NUM_THREADS='1'
python experiments/fetch_satp_complete.py
python experiments/fetch_external_soundscapes.py
python experiments/generate_light_cases.py --split train
python experiments/generate_light_cases.py --split validation
python experiments/train_light_ranker.py
python experiments/generate_light_cases.py --split external_holdout --freeze experiments/light_model_study/freeze.json
python experiments/evaluate_light_ranker.py
python experiments/benchmark_light_ranker.py
python -m pytest -q
```

训练、外部报告和性能报告拒绝覆盖已有输出；要完整重跑，请新建项目副本并在复制时不复制现有的 `experiments/light_model_study` 输出目录；不要删除当前实验记录。任何代码或训练样本被改动时，冻结检查会阻止继续运行外部测试。下一轮应换新的外部来源，增加不同信号类型和增益条件，再重新冻结和比较；不能用这次已查看的外部结果反复调参并称之为盲测。
