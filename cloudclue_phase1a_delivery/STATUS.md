# Phase 1A 状态

## 已完成

- [x] Phase 0 pytest 停滞与 Windows SQLite 临时文件锁定复现、修复。
- [x] 后端全套：16 passed、1 skipped。
- [x] ASR 新字段迁移、旧任务默认 STFT、幂等复跑。
- [x] Whisper tiny 多语言模型下载和本机 CPU INT8 推理。
- [x] ASR 异步任务 API/Worker、STFT/ASR 任务隔离、去重、租约、结果分享。
- [x] 新增剧情语音证据和参考文本；20 条不同原创英语 TTS 性能样本。
- [x] 20 个 STFT Worker 任务与 40 次 Whisper 推理；六次新进程模型启动测量。
- [x] 单/双 Worker 1/5/10/20 任务 Pilot（同总 2 线程预算）。
- [x] 前端构建、8 张由真实数据 CSV 生成的 SVG 图表。
- [x] ECS 初步可行性评估、依赖/复现说明、源代码 patch 和压缩包。

## 未验证 / 限制

- [ ] 中文 Whisper 语音质量：本机只有 Microsoft Zira en-US 语音，无中文 TTS voice。
- [ ] Whisper 自然环境中文/英语语料质量；WER/CER 仅为原创合成英语语料。
- [ ] Windows GPU 推理；GPU 只做设备盘点。
- [ ] Linux/Ubuntu 22.04 容器兼容性、ECS 性能和 2 vCPU/4 GiB 容量。
- [ ] Kubernetes/HPA/Prometheus/Custom Metrics/RBAC 实测。
- [ ] Pilot 子进程 CPU 时间与 RSS：当前 Windows 沙箱读数异常，留空。
- [ ] 浏览器截图：未在隔离的新 API/Worker 预览环境中验证新 ASR UI；前端构建及 API/Worker E2E 通过。

## 阶段结论

Phase 1A 本地交付完成并停止。没有进入 OCR Phase 1B、BALP、TARA、Kubernetes 智能伸缩，也没有推送远程或修改 ECS/集群。
