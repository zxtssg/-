# Worker 冷热缓存与任务端到端采样（2026-12-03）

## 范围与基线

- 仅检查 other-clue 项目命名空间；没有修改其他课程的 Adapter、APIService 或工作负载。
- 数据来自项目 API 的业务指标和真实合成音频分析任务，不是压测或统计性性能结论。
- 样本开始前：analysis_succeeded_tasks=3，analysis_pending_tasks=0，analysis_running_tasks=0，analysis_failed_tasks=0。
## 实测样本

| 场景 | 任务 | 状态 | 端到端耗时 | 分析耗时 | 排队耗时 | 说明 |
|---|---:|---|---:|---:|---:|---|
| Worker 热样本 | 1 | succeeded | 1.031 s | 0.0378493 s | 0.657087 s | Worker 已完成过任务，合成音频 sound() 缓存已热 |
| Worker 冷首样本 | 1 | succeeded | 2.101 s | 1.16159 s | 0.725651 s | Worker Pod 空闲替换后，新进程首次分析；分析耗时包括 sound() 首次缓存和计算 |

端到端耗时包含 0.5 秒任务轮询间隔。另有一个在中断的自动化脚本中成功完成的任务，成功计数由 3 增至 4，但没有可靠计时，故不纳入冷热样本。Pod 替换验证只在无待处理任务时进行，不构成正在执行任务时的优雅终止或自然租约到期验证。

## 观测与限制

- 汇总业务指标：开始前 succeeded=3 / pending=0 / running=0 / failed=0；全部新增任务后 succeeded=6 / pending=0 / running=0 / failed=0。三项新增成功中，一项未计时，两项为上表样本。
- 两个计时样本均使用内置合成音频和不同区间/方法；单样本只能作为功能与观测链路验收，不能外推吞吐、尾延迟或稳定性。
- ECS 端 kubectl exec/Pod 日志读取被 API Server 拒绝代理访问，因此通过 ClusterIP API 的 /api/metrics 校验任务计数；Worker Pod 的 Ready/Running 与 restart count 通过 Deployment/Pod 查询验证。
- 结束时 Worker 为 Ready 1/1、restart count 0；other-clue 无 HPA；任务队列无 pending/running/failed。节点一次采样为 129m CPU、2478Mi 内存（70%），是共享节点状态，不归因于此项目。
- 尚未验证：并发负载/统计基准、执行中任务的 SIGTERM 排空、自然租约超时恢复、双 Worker 抢占、HPA 扩缩容。现有 custom metrics 缺少项目业务指标，且项目 CPU limits 配额已满，故未部署 HPA。
