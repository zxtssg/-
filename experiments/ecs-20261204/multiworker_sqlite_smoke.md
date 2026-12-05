# 本机 SQLite 双 Worker 竞争冒烟（2026-12-04）

## 方法与范围

- 使用本机 SQLite 临时数据库和项目 Worker 修复版队列逻辑；API task rows 直接作为测试 fixture 写入数据库，不覆盖 API 提交路径。
- 两个并发 worker loop 运行在同一 Python 进程的两个线程中；测试 wrapper 对每次分析增加 0.2 秒延迟以扩大竞争窗口。
- 该实验检查 claim、attempt 计数和结果一致性；延迟仅用于竞争测试，不是任务性能样本或云端吞吐基准。

## 实测结果

命令：C:\Users\yk-zh\miniconda3\python.exe experiments\test-tmp\multiworker_sqlalchemy_smoke.py

原始输出：
FIXTURE_TASKS=24; FIXTURE_INSERT_ERRORS=0
FINAL_STATES={"succeeded": 24}
ATTEMPT_COUNTS={"1": 24}
ANALYSES_BY_WORKER_THREAD={"test-worker_0": 12, "test-worker_1": 12}
WORKER_THREADS_USED=2; UNEXPECTED_ERRORS=[]
MULTIWORKER_SQLALCHEMY_SMOKE=PASS

结果：24 个预置任务全部 succeeded；24 个任务的 attempts 均为 1；两个并发 worker 线程各执行 12 次实际分析；没有未预期异常。测试数据库只存在于 experiments/test-tmp 下。

## 限制与后续

这是同一进程内的 SQLite worker 线程测试，且任务行直接写入数据库；它没有验证 HTTP 提交、独立容器/Pod 间调度、MySQL 锁语义或 Kubernetes 故障恢复。人工 0.2 秒分析延迟只扩大交错窗口，不纳入性能统计。云端双 Worker/租约过期、执行中 SIGTERM 和多 Pod 竞争仍待验证。
