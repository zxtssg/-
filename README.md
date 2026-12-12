# 另一份线索 · THE OTHER CLUE

三人异步协作推理游戏。当前实现可通关的游戏和声学分析实验室，使用 Vue 3、Vite、TypeScript、Pinia、Vue Router、FastAPI、SQLAlchemy 和 SQLite。

## 环境

- Node.js 20.19+ 或 22+
- Python 3.10+（本机实测 Python 3.13）
- Windows、macOS 或 Linux
- 本地开发分别需要前端端口 5186、后端端口 8000

## 本地启动（Windows PowerShell）

打开两个终端。以下路径是项目示例路径；如果移动项目，改成新路径即可。

终端一，后端：

```powershell
cd 'E:\桌面\课业\大三上\云计算\大作业\the-other-clue\backend'
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

如果 PowerShell 不允许激活虚拟环境，也可以不激活，直接调用：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

终端二，前端：

```powershell
cd 'E:\桌面\课业\大三上\云计算\大作业\the-other-clue\frontend'
npm ci
npm run dev
```

终端三，独立计算 Worker（使用与 API 相同的数据库配置和 Python 环境）：

```powershell
cd 'E:\桌面\课业\大三上\云计算\大作业\the-other-clue\backend'
python forensics.py
```

打开 http://127.0.0.1:5186/ 。三个终端都需要保持运行；Ctrl+C 可分别停止。前端通过 Vite 代理访问后端。此配置绑定本机回环地址，仅供本机试玩，不是可直接分享给异地朋友的公网服务。

macOS/Linux 可在 backend 目录使用 `python3 -m venv .venv`、`source .venv/bin/activate`，其余命令相同。

## 三人试玩

1. 使用三个不同的浏览器配置文件，或独立的浏览器 / 无痕会话；同一浏览器普通标签页通常共享身份，不能当成三个玩家。
2. 第一人打开首页，创建房间并选择听众；复制房间码或邀请链接。
3. 第二、三人分别加入相同房间，选择电台员工和记者。身份确认后不能切换。
4. 三人各自查看私人材料，保存自己的笔记，选择想公开的线索。公开材料后公共证据板会自动更新，默认每 6 秒轮询；也可手动刷新。
5. 听众进入证据分析实验室，选择录音区间和声道提交任务；完成后保存观察并公开报告。三位玩家公开 L1、E1、R1 等材料，在公共板拖动、关联和留言。推理第一题需要引用检测到校验信号的公开报告，另外两题引用相应证据。
6. 任一玩家在全部正确后确认揭晓。其他成员在公共调查室点击“查看案件结局”。
7. 玩家以后可在原浏览器使用首页“继续上次调查”或原邀请链接回来。清理浏览器数据或换设备可能丢失游客身份；本版没有账号恢复功能。

不要把邀请链接当作身份令牌；令牌仅保存在每个浏览器的 localStorage 中。不要将含有本地数据库的演示副本随意公开。

## 测试

后端（虚拟环境已激活）：

```powershell
cd 'E:\桌面\课业\大三上\云计算\大作业\the-other-clue\backend'
python -m pytest -q
```

前端：

```powershell
cd 'E:\桌面\课业\大三上\云计算\大作业\the-other-clue\frontend'
npm run build
```

自动测试覆盖：三人不同私人线索、越权访问、角色冲突与并发抢占、音频权限、分享和留言、位置与关系持久化、错误及正确结论、跨房间访问和揭晓门槛。

## 项目结构

```text
the-other-clue/
├─ backend/
│  ├─ main.py                      API、数据模型、权限、评分和合成音频
│  ├─ case_data/broadcast.json     案件数据、答案和结局（含剧透，勿公开）
│  ├─ tests/test_game.py           核心玩法和权限测试
│  ├─ requirements.txt
│  └─ investigation.sqlite3       首次运行自动创建，本地游戏数据
└─ frontend/
   ├─ src/App.vue                  页面与交互
   ├─ src/api.ts                   API 与鉴权请求
   ├─ src/style.css                 设计与响应式样式
   ├─ src/main.ts                  路由入口
   └─ public/assets/               用户提供的临时参考视觉
```

## 数据与部署边界

默认数据库为 backend/investigation.sqlite3；房间、成员、笔记、证据坐标、关联、讨论和结果都在文件中。备份请在关闭后端后复制此文件。删除它会删除全部本地游戏进度。

可通过 DATABASE_URL 环境变量切换 SQLAlchemy 连接串。已声明 PyMySQL 驱动并提供 Compose 配置；已在本机隔离的 MySQL 8.0.44 实例上测试双 API、双 Worker、角色竞争、重复提交和公开及跨实例读取。Docker Compose 尚未实测；当前版本化初始化仅创建缺失表，不会升级已有表结构。

截至 2026-12-04，本项目仍是课程项目 MVP，但 3.0 已部署到 ECS 的独立 `other-clue` namespace，并接入 Prometheus 与 CPU HPA。当前没有生产级 TLS、账号恢复、限流、完整安全审计或业务 RPS 弹性伸缩；本地开发服务器仍不得直接暴露公网。

## 临时内容与素材

案件文字及 8 秒录音信号为项目临时原创内容；录音在后端实时合成。首页电台画面和证据板氛围图使用用户提供的参考图作为临时素材，正式公开前应确认授权并替换为可商用素材。案件数据文件和最终答案保存在后端，不打包进前端。



## 2.0 声学分析与运行边界

进入私人调查室后点击“证据分析实验室”，或访问 `/room/{房间码}/lab`。录音在服务端按确定性公式合成：原有敲击和铜铃保留，右声道在 4–6 秒包含真实的窄带信号。实验室展示浏览器解码波形，Worker 对指定区间执行 STFT，保存频谱、峰值、时频图和单声道 WAV 到数据库。分析完成后可以保存备注并公开至本房间证据板；公开备注会随报告对同房间成员可见。公开报告后不可修改备注。

API 将待处理任务写入数据库，独立 Worker 使用条件更新领取任务，租约超时后允许重领，旧领取者不能覆盖新结果；最多三次领取。去重范围为同一房间、同一成员、证据内容 SHA-256 和参数/算法版本。Worker 校验新任务的证据哈希及算法版本；旧任务没有哈希时按兼容逻辑处理。SQLite 只承诺单 Worker 本地开发；已在隔离 MySQL 实例验证双 Worker 争领。任务发起后可离开实验室，当前浏览器会在完成后显示提醒并链接到报告。报告公开和推理由服务端检查；数据库及服务端代码包含谜底，不应发送给玩家。

首次在已有 SQLite 数据库运行时，应用只新增表，不覆盖旧表；升级之前请停止服务并备份 `backend/investigation.sqlite3`。MySQL 初始化由 Compose 一次性运行 `migrate.py`，使用 MySQL 命名锁和版本表。当前版本仅创建缺失表，不支持已有表结构变更；未来需添加逐版本迁移脚本与备份恢复演练。

### Compose（配置已提供；静态检查通过，运行时未验证）

```powershell
Copy-Item .env.example .env
# 修改 .env 中的数据库密码；连接串中的特殊字符需要 URL 编码。
docker compose up --build
```

访问 http://127.0.0.1:8080/；MySQL 数据存于 Docker 卷。请勿将示例密码用于生产。停止服务：`docker compose down`；不要添加 `-v`，除非明确希望删除数据库卷。

### 3.0 云端现状（截至 2026-12-04）

ECS `other-clue` namespace 已运行前端、API、Worker、MySQL 与 Prometheus；MySQL PV/PVC 为 Bound。CPU HPA 已启用（目标70%、副本1–2），当前CPU为6%/70%、API 1 Ready副本。仍待完成业务RPS HPA、真实扩缩容、多Pod正确性与对照压测、PVC数据保留断言、Docker Compose实际运行及全尺寸视觉验收。不要把配置或本机冒烟测试写成ECS验收。


### 指标、健康检查与测试范围

`/api/health` 检查数据库连接；Compose Worker 的健康检查读取该容器的心跳文件。`/api/metrics` 提供数据库全局队列状态、累计等待时间和计算耗时汇总，这些是全局 gauge，应只抓取一个 API 副本，不能按副本求和。失败数量是当前失败任务数，不是不可变的历史失败次数。HTTP 请求计数和耗时汇总是各 API 进程本地的计数器，可跨副本求和；没有提供耗时直方图。

`python -m pytest -q` 默认运行 SQLite 单元和独立进程联调；MySQL 测试默认跳过。设置 `INTEGRATION_DATABASE_URL` 指向**专用临时测试数据库**并运行 `python -m pytest backend/tests/test_mysql_services.py -q` 可测试双 API / 双 Worker。测试会写入房间和任务数据，不要指向真实游戏数据库。隔离数据库中曾连续验证角色抢占、同线索并发公开、相同任务并发去重、报告并发公开和跨实例读取；不能据此替代生产负载或故障注入验证。

2026-12-02 本地界面验收：使用同一浏览器的三个不同本地端口隔离身份，完成创建/加入、三角色分享、声学报告、关联、留言、推理及三角色查看结局。隔离 SQLite 实例的真实 Worker 在领取任务后被强制终止，将租约时间调整为过期后重启 Worker，结果成功恢复；该测试不模拟数据库故障或生产负载。

## 3.0 云原生部署与验证边界（2026-12-04）

已新增 `/operations` 管理员只读页面、Pod 级业务指标、Prometheus/Adapter 配置及隔离性能脚本；ECS Prometheus 与 CPU HPA 已实测，业务 RPS Adapter/HPA 仍未打通。`OPERATIONS_TOKEN` 不配置时监控 API 禁用；配置后通过管理员令牌访问，普通游戏不需要该令牌。请仅在 TLS 和授权访问控制下对外使用。Kubernetes 配置静态验证、部署条件、镜像和 Secret 说明见 `DEPLOYMENT.md`；测量数据及未运行实验见 `EXPERIMENTS.md`。 本阶段验收矩阵与剩余条件见 `PHASE3_FINAL_REPORT.md`。


### 双声道可疑片段自动定位

声学实验室新增完整录音自动定位：按局部频谱突出、声道差异和持续性提供最多三个可解释候选；选择候选后可继续提交详细分析。合成对照、误报边界及复现步骤见 `STEREO_LOCATOR.md`。本次仅本机验证，云端镜像尚未更新。
