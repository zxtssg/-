# 部署指南：3.0（配置与验证状态分开记录）
## 实际 ECS 状态（2026-12-04）

- Kubernetes v1.34.13，单节点 control-plane；项目工作负载在独立 `other-clue` namespace。
- 前端、API、Worker、MySQL StatefulSet/PV/PVC 与 Prometheus 已部署；PV/PVC Bound，Prometheus 1/1 Ready，API scrape target Up。
- CPU HPA 已启用：metrics.k8s.io CPU目标70%，副本1–2；最后观察CPU 6%/70%、当前API 1 Ready副本，`ScalingActive=True`。
- 项目Quota limits.cpu=700m、limits.memory=1728Mi，可容纳最多一个额外API Pod。节点CPU requests已分配1920m（96%），因此没有施加负载触发扩容。
- custom.metrics APIService由`homework5/homework5-adapter`提供；项目业务RPS指标返回NotFound，未修改共享Adapter/APIService。
- MySQL PVC已Bound且Pod曾重建，但房间/报告数据存续断言尚未完成。Compose未运行，因为本机和ECS主机未发现Docker运行时。

## 当前环境与限制

历史记录（2026-12-02 本机预检）：Windows 11 专业版，i9-14900HX（24 核/32 线程），物理内存约 15.6 GiB；当时 C 盘可用约 261 MiB。本机未发现 Docker、Podman、kubectl、Helm 或 WSL Linux 发行版，因此当时无法从本机检查集群。此状态已由 2026-12-04 ECS Workbench 只读核查更新；当前云端观测见本文件开头。本机 Compose 仍未运行，部署前应先确保磁盘空间充足。

已有本机启动说明及 SQLite 备份说明见 README。Compose 提供 Web/API/Worker/MySQL、持久卷、迁移、健康检查及可配置资源；容器构建和运行尚未执行。复制 `.env.example` 为 `.env`，填写强密码和可选 `OPERATIONS_TOKEN`，执行 `docker compose up --build`；应确认 `migrate` 以 0 结束、其他服务健康，并在隔离数据上完成三身份测试。数据库 URL 中密码的特殊字符必须 URL 编码；Compose 直接拼接变量，若包含 URL 特殊字符应改成已编码的连接串或使用只含 URL 安全字符的随机密码。`.env` 已列入 `.gitignore`。

## Kubernetes 配置与实际 ECS 状态

`deploy/k8s/base` 包含 namespace、内部 Service、前端和游戏 API Deployment、独立 Worker Deployment、MySQL StatefulSet 与 PVC，以及一次性迁移 Job。使用 `kubectl apply -k deploy/k8s/overlays/local` 前必须：

1. 获得用户授权的隔离集群，确认 context、节点容量、默认 StorageClass 和镜像分发方式。不要指向已有生产数据库。默认存储类需支持 ReadWriteOnce；没有默认 StorageClass 时修改 StatefulSet 的 `storageClassName`。
2. 将当前项目构建为 `other-clue-backend:3.0.0` 和 `other-clue-frontend:3.0.0`，将镜像加载到每个节点，或推送至可访问的私有仓库，并用 `kubectl kustomize` 的 `images` 替换。基础镜像为 Python 3.12-slim、Node 22-alpine、nginx 1.27-alpine、MySQL 8.4；标签非不可变 digest，部署前应锁定并记录 digest。当前无法验证这些镜像。
3. 先创建 `other-clue` namespace，再通过安全渠道创建名为 `other-clue-secrets` 的 Secret，必须含 `mysql-password`、`mysql-root-password`、`database-url`、`operations-token`。应用数据库 URL 例如 `mysql+pymysql://otherclue:<URL编码密码>@mysql:3306/otherclue?charset=utf8mb4`；其密码需与 MySQL 用户密码一致。不要把真实 Secret 文件提交到 Git；推荐 `kubectl create secret generic other-clue-secrets -n other-clue --from-file=mysql-password=... --from-file=mysql-root-password=... --from-file=database-url=... --from-file=operations-token=...`，文件使用 UTF-8 无换行、从安全路径读取。
4. 渲染并校验 `kubectl kustomize deploy/k8s/overlays/local`、`kubectl apply --dry-run=server -k deploy/k8s/overlays/local`，再应用。检查 `kubectl -n other-clue get pods,pvc,job,svc`，等待 MySQL ready、迁移 Job 成功以及 API readiness。当前版本迁移只创建缺失表和记录 schema version 1，不支持已有字段结构变更；变更前备份并设计逐版本迁移。
5. 默认仅 ClusterIP，不创建公网 Ingress；受控本地访问可 `kubectl -n other-clue port-forward svc/frontend 8080:80`。需先完成 TLS、凭证管理、访问限制和安全审计，才可考虑外网。

requests/limits 是未测的初始占位，不是性能结论，实际运行后测量并修订。API readiness 检查数据库和任务表；liveness 只检查进程。Worker 通过本容器心跳检查；任务终止后由租约恢复，默认 300 秒。`WORKER_LEASE_SECONDS=2` 仅为隔离测试，可观察自然到期，不建议直接用于生产。`EXPOSE_POD_NAME=1` 才会返回测试用 `X-Pod-Name`；不要因此假设负载均衡轮转。

MySQL 是单实例，PVC/单节点本地卷只能验证 Pod 重建后数据仍在，无法保证节点故障可恢复；PVC 不是备份，也不是高可用。使用经过授权的凭据执行一致性逻辑备份并在隔离数据库演练恢复；不要将密码写进命令历史、日志或仓库。`mysqldump --single-transaction` 适合 InnoDB 一致性备份，但备份验证、加密、保留策略和恢复演练需结合实际环境完成。

## 指标、Prometheus 与 Adapter

`/api/metrics` 从 API Pod 内部抓取；前端 nginx 拒绝公开代理该路径。部署前选择一种采集方式：已有 Prometheus Operator 时调整 `monitoring/podmonitor.yaml` 的 release 标签；否则可评估并安装 `monitoring/standalone-prometheus.yaml`。后者使用 `prom/prometheus:v2.54.1`、命名空间内只读 Pod 发现及内部 ClusterIP，存储为 emptyDir，Pod 重建会丢失历史，不是生产监控方案。两个采集方式不要同时抓取同一指标，否则会重复。ECS 实际部署、Prometheus scrape 与 CPU HPA 状态见本节开头和 `EXPERIMENTS.md`；静态文件本身不等同运行验收。

Pod 级请求指标 `game_business_requests_total` 只统计 `/api/rooms...` 业务请求，按方法和状态分类，无房间/任务/玩家标签。`game_business_request_duration_seconds` 为进程内 histogram。HPA 对 2xx 使用 `sum(rate(game_business_requests_total{status_class="2xx"}[2m])) by (namespace,pod)`；数据库全局 `analysis_pending_tasks` 若多 Pod 暴露应取 `max`，不得相加。进程重启会重置进程本地 counter；Prometheus rate 可处理重置，但多进程 uvicorn 指标聚合未实现，应每 Pod 一个进程。

Adapter 配置草案在 `monitoring/adapter-values.yaml`；ECS custom.metrics APIService由homework5 adapter提供，项目RPS指标NotFound，未改共享Adapter。`api-hpa-EXPERIMENTAL.yaml`仍是自定义指标占位配置；实际启用的是`autoscaling/api-hpa-cpu.yaml`，以metrics.k8s.io CPU 70%伸缩，当前1/2副本。业务RPS HPA仍需隔离Adapter/集群。Worker HPA默认未启用，是否启用取决于单/多Worker实测。

`/operations` 后端只读，需 `OPERATIONS_TOKEN`，空值时拒绝；浏览器只持有管理员令牌，不接收 K8s 或 Prometheus 凭证。`PROMETHEUS_URL` 只由服务端可信环境配置，未连接时图表留空；所有控制台连接应通过 TLS 和管理员访问控制。简单共享令牌不是完整身份系统，生产环境还需认证代理、限流与审计。

### 备份与恢复示例（未运行）

以下为 Bash 示例，仅在**隔离测试数据库**演练；不要覆盖真实游戏库。备份文件含私人游戏数据，应保存到受限目录并加密；命令不会在终端参数中写明密码，但容器环境变量依然需要严格保护。`snapshot.sql` 不应提交到仓库。

```bash
kubectl -n other-clue exec mysql-0 -- sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" exec mysqldump --single-transaction -u"$MYSQL_USER" "$MYSQL_DATABASE"' > snapshot.sql
# 将备份恢复到另一个经确认为空的隔离测试库；DATABASE_URL 和目标库需事先独立配置。
# 下面的命令只示意导入当前 mysql-0 所配置的库，实际使用前必须确认其是临时测试库。
kubectl -n other-clue exec -i mysql-0 -- sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" exec mysql -u"$MYSQL_USER" "$MYSQL_DATABASE"' < snapshot.sql
```

控制台接入 Prometheus 时，将可信的内部地址配置为 API 环境变量 `PROMETHEUS_URL`；例如使用独立 Prometheus 草案时可在 ConfigMap 中设置 `http://prometheus:9090`，滚动重启后再检查。不要把该服务直接暴露公网。`python deploy/k8s/validate_yaml.py` 使用 PyYAML，仅做语法及少量本地约束检查，不是 Kubernetes schema 或运行验证。
