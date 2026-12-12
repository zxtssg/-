# CloudClue Phase 3B-Pilot 状态

状态：6/6 真实实验完成（2026-12-10 12:14-12:25 UTC），预算内停止。
ASR 已回到 1 副本；原纠错服务 active / HTTP 200；K3s 未改动。

| 项 | 结果 |
|---|---|
| 场景 A 高负载（10 条长音频） | QUEUE 19.49s/10% 违约；FAST-QUEUE 16.56s/0%；SLO-AWARE 16.87s/0% |
| 场景 B 轻量（12 条短音频） | QUEUE 13.40s；FAST-QUEUE 11.29s；SLO-AWARE 11.09s；均 0 违约 |
| 任务完整性 | 66/66 succeeded，attempts=1，无重复 |
| 资源 | 分配核秒 274–280（三组几乎相同） |
| 预注册标准 | C 未通过条件一/二；B 明确优于 A |
| 结论 | 收益来自取消扩容确认；SLO 模拟无独立贡献 |