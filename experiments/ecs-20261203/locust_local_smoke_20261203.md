# Locust 本机隔离低负载冒烟（2026-12-03）

## 隔离设置与基线

- Locust 场景来自仓库 load-tests/locustfile.py；本次只绑定 127.0.0.1，不连接 ECS 或共享课程集群。
- API 和 Worker 各运行一个本机进程，使用新建的一次性 SQLite 文件；测试前该数据库文件不存在。
- 本次属于场景与服务连通性冒烟，不是容量基准，不用于推断云端性能或 HPA 阈值。

## 实测结果

- 运行命令：experiments/test-tmp/locust-venv/Scripts/locust.exe -f load-tests/locustfile.py --headless -u 4 -r 1 -t 35s --host http://127.0.0.1:18080 --csv experiments/test-tmp/locust-20261203
- Python 3.13.12；Locust 2.48.0；4 个虚拟用户，按 1 用户/秒递增，运行 35 秒。应用绑定 127.0.0.1:18080，使用隔离 SQLite 和单 API、单 Worker。
- 聚合 57 个 HTTP 请求，0 失败；平均延迟 34.34 ms，中位数 7 ms，P95 29 ms，P99 1400 ms，最大 1408.81 ms，测得吞吐 1.7747 req/s。
- 请求计数：create room 4、join room 8、select role 12、room state 9、private clues 9、board poll 9、share clue 2、discussion 1、submit analysis 3。
- 三次分析提交均成功；数据库状态 succeeded=3、pending=0、running=0、failed=0。失败 CSV 与异常 CSV 只有表头。
- submit analysis 仅 3 个请求，单次最大值 1408.81 ms；样本量不足以推广该分位数。场景等待间隔为 4–8 秒，工作负载较轻。

## 结论与待办

本次验证 Locust 场景可跑通真实建房、成员加入、读线索、证据板、讨论与分析提交；没有使用 Docker、ECS、共享数据库或课程集群。测试结束后本机 API 和 Worker 已停止，18080 端口无监听。

此结果不替代云端容量实验。固定单/多 API 对照、多个 Worker 抢占/排队测试、资源曲线、HPA 指标链路与真实扩缩容仍待完成；项目 HPA 仍需先解决业务指标未出现在 custom.metrics API、以及 namespace CPU limit 配额已满的问题。
