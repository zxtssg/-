# API HPA 就绪检查记录

日期：2026-12-03（Asia/Shanghai）
范围：只读检查 `other-clue` 项目命名空间；没有创建/修改 HPA、APIService、Adapter、ResourceQuota 或 Pod。

## 实际集群结果

- `metrics.k8s.io/v1beta1` APIService：`Available=True`；`kubectl top nodes` 可读，节点采样为 `110m CPU (5%) / 2360Mi memory (67%)`。
- `custom.metrics.k8s.io/v1beta1` APIService：`Available=True`，但查询 `/apis/custom.metrics.k8s.io/v1beta1/namespaces/other-clue/pods/*/game_business_requests_per_second` 返回 `NotFound: the server could not find the metric game_business_requests_per_second for pods`。因此 Prometheus 业务 Counter 虽已采集，Adapter 尚未向该 HPA 指标接口提供项目指标。
- 项目 ResourceQuota 已用/上限：`limits.cpu 600m/600m`、`limits.memory 1440Mi/1536Mi`、`requests.cpu 140m/200m`、`requests.memory 832Mi/1Gi`、`pods 5/8`。当前额度没有新增副本所需的 CPU limit 余量，内存 limit 也只剩 `96Mi`。
- 节点已分配请求：`CPU 1920m (96%)`、`memory 2620Mi (74%)`；limits 分别为 `3050m (152%)` 和 `4508Mi (127%)`。单节点尚有实际空闲内存，不代表调度请求和命名空间限额满足扩容条件。
- Prometheus 单点业务 RPS 曾读到 `0.0`；这是安静时刻采样，不是基准压测。现有 HPA 文件 `api-hpa-EXPERIMENTAL.yaml` 的 `AverageValue: "1"` 仍是未校准占位值，不用作最终阈值。

## 处理结论

本轮没有应用 HPA，也没有改动集群范围的自定义指标 Adapter。原因是目标业务指标接口缺失，项目 CPU limit 配额已满，节点 CPU requests 已分配 96%；现在启动扩容实验会产生无指标 HPA或配额/调度失败，不能算作成功验证。

新增 `deploy/k8s/autoscaling/check_hpa_readiness.py` 作为只读门禁：检查 Metrics API、Custom Metrics API、目标业务指标是否可查询，以及目标 Deployment 再增加一个副本是否会越过项目 ResourceQuota。通过门禁仅代表可以进入“阈值另行校准”的实验准备，不代表 HPA 已部署或已通过实验。

运行：

```bash
python deploy/k8s/autoscaling/check_hpa_readiness.py \
  --namespace other-clue \
  --deployment other-clue-api \
  --metric game_business_requests_per_second
```

`BLOCKED` 时退出码为 `2`，工具只读取集群状态；它不会安装或变更任何对象。四项本地 mock 单元测试通过，覆盖共享 Adapter/缺指标/额度不足、就绪路径、Metrics API 缺失和 CPU/内存单位比较。静态 YAML 校验通过。由于本机未安装 `kubectl` 和 `pytest`，该脚本没有在本机直连集群执行；上面的集群数据来自 ECS Workbench 中实际执行的只读 `kubectl` 查询。

## HPA 实际状态

`other-clue` 当前没有 HPA。API 多副本业务正确性此前已独立验证，但本次没有发生由 HPA 触发的副本变化，故“Prometheus Adapter → custom.metrics → HPA → API 扩缩”仍未完成。后续应先取得可独立控制的指标 Adapter/集群环境和可调度容量，再做真实业务基准、选择有实验依据的每 Pod 目标，并保留固定单副本/多副本/HPA 三组原始结果。
