# ECS HPA 只读复核（2026-12-04）

## 检查范围

- 使用 Workbench 上已有的只读 kubectl 查询；KUBECONFIG=/etc/kubernetes/admin.conf，context=kubernetes-admin@kubernetes。
- 查询 custom metrics API、项目 HPA、other-clue ResourceQuota、API Deployment、节点实际用量与已分配资源。
- 本次仅采集状态；未创建/修改 Kubernetes 对象。
## 实测结果

- custom.metrics.k8s.io APIService：Available=True，backing Service 为 homework5/homework5-adapter。
- 目标查询 /apis/custom.metrics.k8s.io/v1beta1/namespaces/other-clue/pods/*/game_business_requests_per_second 返回 NotFound，Adapter 未提供该项目指标。
- other-clue 当前没有 HPA。
- ResourceQuota other-clue-budget：limits.cpu 600m/600m，limits.memory 1440Mi/1536Mi，pods 5/8，requests.cpu 140m/200m，requests.memory 832Mi/1Gi。
- API Deployment other-clue-api：1/1 Ready、1 副本；镜像 localhost/other-clue-backend:3.0.0。
- 节点实际采样：133m CPU（6%）、2271Mi 内存（64%）；节点已分配请求：CPU 1920m（96%）、内存 2620Mi（74%）；limits：CPU 3050m（152%）、内存 4508Mi（127%）。
- ECS 主机没有 docker、docker-compose 或 podman 命令；Docker Compose 实际运行仍待安排独立环境。

## 结论

本次复核再次确认：项目指标查询缺失，命名空间 CPU limit 已达上限，且节点 CPU requests 已分配 96%。HPA 仍未创建；本轮没有改动 homework5 Adapter、APIService、项目 Deployment/Quota 或其他课程工作负载。后续 HPA 实验需使用可独立提供指标的环境和有调度余量的节点/命名空间。
