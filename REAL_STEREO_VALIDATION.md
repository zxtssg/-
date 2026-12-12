# 真实双耳背景上的线索定位验证

日期：2026-12-08；状态：已下载小样本并完成本机实验；v2 仍为实验版本，游戏默认仍使用 v1。

## 数据集与许可

采用 Oberman, T., Mitchell, A., Aletta, F., Almagro Pastor, J. A., Jambrošić, K., & Kang, J. 的 **Soundscape Attributes Translation Project (SATP) Dataset**，v1.5，DOI: [10.5281/zenodo.18715282](https://doi.org/10.5281/zenodo.18715282)，[Zenodo 原始记录](https://zenodo.org/records/18715282)。原始数据包含 27 段在伦敦公共空间采集的 30 秒双耳录音，24 位 / 48 kHz 双声道 WAV；许可为 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。如在课程报告或公开演示中使用，应保留上述作者、数据集、链接和许可证，并说明截取、重采样及注入人工测试音的改动；原数据作者还要求引用数据采集论文：Aletta et al. (2020), “Soundscape assessment: towards a validated translation of perceptual attributes in different languages”, Internoise 2020（[论文](https://biblio.ugent.be/publication/8695720/file/8695735.pdf)）。未下载用于响度校准的 1 kHz 文件。

利用 HTTPS Range 从官方 ZIP 仅提取 8 段，逐条用 ZIP CRC32 校验，记录 WAV 的 SHA-256 和分组到 `experiments/datasets/satp/manifest.json`。音频存放在本地 `experiments/datasets/satp`，约 66 MiB，不提交 Git；上游 README 原文同目录保留。采样位置分组：

- 开发：CG01、CT301、E01b、HR01，4 个不同录音位置；
- 验证：N1、LS06，2 个不同录音位置；
- 保留测试：RPJ01、W09，2 个不同录音位置。

该数据集原本用于声景感知，**没有本游戏“案件线索”的事件时间、频率或相关性标签**。因此不能直接用它判断真实案件的召回率或误报率。

## 测试方法

每条源录音取 0、9、18 秒起始的三个不重叠 8 秒片段；重采样至 22,050 Hz，转换为 16 位 PCM。正样本是**真实双耳背景叠加程序生成的、已知时间/频率/声道的窄带音**。设置原始增益、左声道幅度乘 0.55、右声道幅度乘 0.55 三种条件。对未注入目标的背景同样做三种增益处理，但没有人工标签；其中“出现候选”的数量仅是**候选触发次数**，不是误报数。

同样片段、注入信号和条件下比较：

1. **幅度峰值基线**：为整段扫描适配的时频局部峰值按幅度取前三，不是原手动选区算法的逐行复用；总会试图返回三个峰。
2. **v1**：现有局部突出度 + 声道差异 + 持续帧；游戏当前使用。
3. **v2 实验版**：先按 100 ms 帧的 RMS 比值中位数估计全局声道增益，再保守调整较强声道，随后运行 v1。估计上限 ±6 dB，小于 2 dB 不调整；该操作也可能压低真实的空间声源差异。v2 不会替代 v1，也不会改变已有任务版本。

三种方法最多看前三个候选，未额外设置共同告警阈值；匹配需声道一致、频率误差不超过 45 Hz 且时间区间有重叠。这个匹配条件较宽，不能替代精确起止时间或识别叙事相关性的标注。每个测试集仅两个录音来源，统计量很小；不同片段来自同一录音，也不是独立的真实场景。开发后固定本次实验配置，再检查验证和保留数据；这些结果只用于课程实验探索。

## 保留集一次结果

每种条件使用 2 段来源的 6 个不同时间片段，并在每个片段中注入一个人工目标。

| 条件 | 峰值基线 Top-3 | v1 Top-3 | v2 实验版 Top-3 |
|---|---:|---:|---:|
| 原始增益 + 注入音 | 1/6 | 4/6 | 4/6 |
| 右声道乘 0.55 + 注入音 | 1/6 | 4/6 | 4/6 |
| 左声道乘 0.55 + 注入音 | 1/6 | 6/6 | 4/6 |

未注入目标且原始增益的背景中，v1 和 v2 都在 4/6 片段返回了候选；这些候选尚未人工标注，不能称为误报。全局衰减后两版的触发数量见 JSON。

开发集上 v2 在增益扰动条件从 v1 的 8/12、9/12 变为 11/12、11/12；但在保留集的左声道衰减条件由 6/6 降到 4/6。**这些结果不足以证明 v2 稳定更好，所以没有替换游戏默认算法。** 保留集数据已被检查，后续调整不能再把这两个来源声称为全新盲测集。

## 复现与后续

在项目根目录：

```powershell
$env:OPENBLAS_NUM_THREADS='1'; $env:OMP_NUM_THREADS='1'
python experiments/fetch_satp_subset.py
python experiments/evaluate_real_stereo.py --split holdout --variant v1 --output experiments/real_stereo_holdout_v1.json
python experiments/evaluate_real_stereo.py --split holdout --variant v2 --output experiments/real_stereo_holdout_v2.json
python -m pytest -q
```

实验的原始逐片段结果保存在 `experiments/real_stereo_{development,validation,holdout}_{baseline,v1,v2}.json`；运行脚本会覆盖所指定的输出文件，执行前请先备份需要保留的结果。初步 3 段开发数据的结果另存为 `*_partial.json`。下载脚本可能需要重新访问 Zenodo；已下载文件会按 ZIP CRC 复核，缺失文件才重新拉取。

下一步需要：对真实背景候选进行人耳复核并制定“什么算线索”的标注标准；补录音来源与场景，安排新的独立保留集；评估短暂信号、同向双声道目标和不同增益；再决定是否将 v2 接入 Worker。服务器、多 Worker 性能及第三阶段 HPA 实验没有在本次运行。
