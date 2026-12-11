# CloudClue Phase 1B-R1：连接恢复重试与容量验证状态

## 结论

**ECS 连接或本机网络权限阻塞。** 本轮执行了用户指定的 BatchMode SSH 命令。别名 `cloudclue-server` 已成功解析到 `8.222.179.187`，但 TCP/SSH connect 阶段原始错误为：

```text
ssh: connect to host 8.222.179.187 port 22: Permission denied
```

这不是 `Permission denied (publickey)` 形式的 SSH 身份认证失败。错误表明当前 SSH 客户端无法获准建立到目标的连接；仅凭此信息不能区分本机执行环境的出站网络限制、安全策略或中间网络策略。按任务要求，连接失败后没有执行任何远端命令、资源检查、部署或性能实验。

## 本轮完成

- 对 `cloudclue-server` 执行一次限时 SSH 命令并保存原始错误。
- 对此前停滞的单项 ASR pytest 使用 faulthandler 线程栈转储和 12 秒超时诊断；过程在测试启动后超时，线程栈停留在 Python 标准库 `pathlib.Path.__init__`。现有栈不足以定位根因，因此没有删除断言或修改测试来掩盖问题。
- 沿用 Phase 1B 已完成的 Dockerfile、租约续期、readiness、ASR Deployment 静态修复和本地验证交付。

## 未完成

ECS 资源容量、Kubernetes 集群、Linux Whisper、Arm A/B/C、并发、双 Worker、游戏 API 共存、Pod Ready、MySQL 迁移和浏览器完整 E2E 均未测。所有对应 CSV 的云端实测数据保持 `NA`；Windows 参考数据不作为云端数据。

恢复连接需要在运行 SSH 的环境允许对 ECS 地址建立 TCP/22，或提供经授权且可达的 SSH 跳板/网络路径。请先让 `ssh -o BatchMode=yes -o ConnectTimeout=10 cloudclue-server true` 成功，再继续只读预检。
