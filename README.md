# 另一份线索 · THE OTHER CLUE

三人异步协作推理游戏。当前实现一个可通关的课程 MVP，使用 Vue 3、Vite、TypeScript、Pinia、Vue Router、FastAPI、SQLAlchemy 和 SQLite。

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

打开 http://127.0.0.1:5186/ 。两端终端都需要保持运行；Ctrl+C 可分别停止。前端通过 Vite 代理访问后端。此配置绑定本机回环地址，仅供本机试玩，不是可直接分享给异地朋友的公网服务。

macOS/Linux 可在 backend 目录使用 `python3 -m venv .venv`、`source .venv/bin/activate`，其余命令相同。

## 三人试玩

1. 使用三个不同的浏览器配置文件，或独立的浏览器 / 无痕会话；同一浏览器普通标签页通常共享身份，不能当成三个玩家。
2. 第一人打开首页，创建房间并选择听众；复制房间码或邀请链接。
3. 第二、三人分别加入相同房间，选择电台员工和记者。身份确认后不能切换。
4. 三人各自查看私人材料，保存自己的笔记，选择想公开的线索。公开材料后公共证据板会自动更新，默认每 6 秒轮询；也可手动刷新。
5. 在公共板拖动卡片、创建和删除关联、留言。L1、E1、R1 均公开后解锁推理；引用足够的证据回答三个问题。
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

可通过 DATABASE_URL 环境变量切换 SQLAlchemy 连接串。MySQL 需要另行安装兼容驱动并配置数据库；MySQL 连接、数据库迁移、生产负载和多 Pod 部署尚未实测，不能据此声称生产可用。

当前仅为本地 MVP：没有 HTTPS、账号恢复、限流、服务端部署或正式监控。开发服务器不应直接暴露到公网。

## 临时内容与素材

案件文字及 8 秒录音信号为项目临时原创内容；录音在后端实时合成。首页电台画面和证据板氛围图使用用户提供的参考图作为临时素材，正式公开前应确认授权并替换为可商用素材。案件数据文件和最终答案保存在后端，不打包进前端。

