# 文件传输与换包平台

一个 Windows 上直接运行的内网运维工具：通过 SSH/SFTP 把构建包传到多台 Linux 服务器，支持包名匹配、进度展示、重名自动加 1、换包备份、独立命令执行。

完整方案见 [`docs/architecture.md`](docs/architecture.md)。

## 功能

- 服务器配置：IP/端口/用户名/密码或私钥，密码加密存储，主机指纹固定。
- 包映射：包名、精确/前缀/正则匹配、远程文件名、每台服务器的目录/后缀、命令列表；支持一键复制配置。
- 传输：拖入包自动匹配，显示上传/传输进度，重名自动生成 `.1`、`.2`。
- 上传后动作：可独立勾选“自动换包”“自动执行命令”。
- 换包：旧包改名为 `包名.时间戳`，新包改回原名，保持文件权限。
- 命令执行：独立手动触发，SSE 实时输出 stdout/stderr/退出码；失败可按配置保留或回滚。
- 历史与审计：传输、换包、命令执行、登录和配置变更记录。
- 备份：超过 3 天仅在页面提示，**不自动删除**。

## 目录

```text
backend/            FastAPI + SQLAlchemy + Paramiko
frontend/           Vue 3 + Vite + Element Plus
docs/architecture.md 方案设计
data/               SQLite、上传临时文件、主密钥（运行时生成）
```

## Windows 快速启动

### 1. 后端依赖

```powershell
py -m venv .venv
.\.venv\Scripts\pip install -r backend\requirements.txt
```

### 2. 构建前端

```powershell
cd frontend
npm install
npm run build
cd ..
```

### 3. 启动

```powershell
cd backend
..\.venv\Scripts\uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

浏览器访问 `http://127.0.0.1:8000`。

也可以直接运行根目录的 `start.ps1`，它会自动创建虚拟环境、安装依赖、构建前端并启动：

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

> 必须使用单 worker（`--workers 1`），因为传输任务和 SSE 订阅在进程内。

### 4. 开发模式（可选）

后端：

```powershell
cd backend
..\.venv\Scripts\uvicorn app.main:app --reload --port 8000
```

前端：

```powershell
cd frontend
npm run dev
```

Vite 会代理 `/api` 到 `http://127.0.0.1:8000`。

## 默认账号

首次启动会创建管理员：

- 用户名：`admin`
- 密码：`admin123`

生产使用请通过环境变量修改：

```powershell
$env:ADMIN_USERNAME = "admin"
$env:ADMIN_PASSWORD = "换成强密码"
```

首次启动还会生成：

- `data/master.key`：凭据加密主密钥，**请备份，丢失后服务器密码无法解密**。
- `data/session.secret`：会话签名密钥。

## 首次使用流程

1. **服务器管理** → 新增服务器，填写 IP/端口/用户名/密码或私钥。
2. 点击“测试连接”。
   - 默认 `pin` 策略：首次会显示主机指纹，确认“信任并保存”后固定。
   - 测试会检查 SFTP、目标目录是否存在/可写、Docker Compose 版本。
3. **包映射** → 新增包，配置匹配规则、远程文件名、服务器目标目录、后缀、命令。
4. **传输工作台** → 选择服务器，拖入包，确认目标路径，点击“开始传输”。
5. 上传完成后可以：
   - 点击“换包”；
   - 点击“执行命令”；
   - 或上传前勾选“自动换包/自动执行命令”。

## 关键配置

| 环境变量 | 说明 | 默认 |
|---|---|---|
| `DATA_DIR` | 数据目录 | `<项目>/data` |
| `ADMIN_USERNAME` | 初始管理员用户名 | `admin` |
| `ADMIN_PASSWORD` | 初始管理员密码 | `admin123` |
| `MASTER_KEY` | Base64 32 字节主密钥 | 自动生成到 `data/master.key` |
| `SESSION_SECRET` | 会话签名密钥 | 自动生成到 `data/session.secret` |
| `MAX_UPLOAD_MB` | 单文件上限，0 表示不限制 | `0` |
| `BACKUP_WARN_DAYS` | 备份超期提示天数 | `3` |
| `COOKIE_SECURE` | HTTPS 时设为 true | `false` |

## 测试

```powershell
cd backend
..\.venv\Scripts\python -m pytest -q
```

测试使用 SQLite 实际数据库，会创建 `demo-*` 服务器和包映射记录，可在页面删除。

## 已验证

当前骨架已通过以下本地检查：

- `pytest`：7 个测试通过，覆盖登录、服务器/映射 CRUD、匹配、传输、换包、自动换包+自动命令、命令失败自动回滚、主机指纹信任、命名规则。
- 集成测试使用 AsyncSSH 启动临时 SSH/SFTP 服务，真实走 Paramiko 上传、rename、SSH exec，不依赖外部服务器。
- `npm run build`：前端生产构建成功，FastAPI 可直接托管 `frontend/dist`。

未验证项：真实生产服务器的 SSH 版本差异、目标机 Docker 权限、超大文件吞吐；建议先用一台测试机跑一遍。

## 安全提示

- 这个工具能向服务器写文件并执行命令，请只在内网使用，并尽快修改默认密码。
- 建议使用专用 `deploy` 用户，只授权必要目录。
- 生产建议启用 HTTPS（Caddy/Nginx 反向代理）。
- `hostKeyPolicy=insecure` 仅用于实验，生产请使用 `pin` 或 `known_hosts`。
- 备份文件不会自动删除；请定期在页面查看超期提示并手动清理。
