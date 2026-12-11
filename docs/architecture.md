# 文件传输与换包平台 — 完整方案与技术架构

> 版本：v1.1  
> 适用范围：内网/生产环境，通过 SSH/SFTP 将构建包分发到多台 Linux 服务器，并完成“备份旧包 → 替换新包”，以及独立的命令执行/换包后重启操作。  
> v1.1 变更：确认技术栈与认证方式；命令执行与换包解耦；支持上传后自动换包/自动执行；首次发布默认允许；命令失败策略可配置；补充主机指纹策略。

---

## 1. 目标与范围

### 1.1 建设目标

做一个带可视化页面的内部运维工具，解决三件事：

1. **配置可管理**：多台服务器、多个包映射、每台服务器对应的远程目录、后缀、可执行命令，都能在页面上维护。
2. **传包可观测**：拖入包后自动识别包名，匹配服务器上的目标目录；点击传输后显示进度；重名自动加序号；完成后明确提示目标路径。
3. **换包可追溯**：一键把线上旧包改名为“包名 + 时间戳”备份，把新包改成原包名；命令执行作为独立能力按需触发，并展示 stdout/stderr/退出码。

### 1.2 不在首期范围

- 不做制品仓库（Nexus/Artifactory）替代品。
- 不做应用编排平台（Kubernetes/发布审批流）。
- 不做目标服务器上的常驻 Agent。
- 不做公网多租户 SaaS。

### 1.3 关键假设

- 目标服务器为 Linux，开放 SSH/SFTP（默认 22，可配置端口）。
- 应用部署在 **Windows**（Python 直接运行或注册为 Windows 服务），浏览器访问；首期不做容器化强依赖。
- 包体量不设应用层上限；受目标机磁盘、网络和上传超时影响，页面显示实际大小与进度。
- “指定命名”按“指定命令”理解，即管理员配置的一组命令（如 `docker compose restart`）。
- 命令执行是独立能力：既可手动触发，也可在上传时勾选“自动执行”。
- 一台服务器可配置多个包/多个目录；首期不做多服务器批量分发，也不支持 ProxyJump。
- 本地账号认证；首期单实例部署，多实例高可用作为扩展项。

---

## 2. 需求拆解与设计结论

| 需求 | 设计结论 |
|---|---|
| 服务器 IP、端口、用户名、密码，可配多个 | `servers` 表；密码/私钥 AES-256-GCM 加密存储；页面只显示掩码 |
| 包名、远程目录、后缀、多个命令 | `package_mappings` + `mapping_targets` + `mapping_commands` 三张表 |
| 包映射复制 | 页面复制现有配置，自动生成不重复包名，复制后默认不启用，确认后保存 |
| 拖入包识别包名 | 用文件名匹配映射规则（精确/前缀/正则）；匹配不到时允许手动选择 |
| 根据服务器匹配远程目录 | 映射按 `(mapping, server)` 配置目标目录和后缀；未配置则该服务器不可用 |
| 包名 + 后缀传输 | 目标名 = `remoteFileName + suffix`，例如 `order-service.jar.new` |
| 重名自动加 1 | 在“后缀之前”插入序号：`order-service.jar.1.new`；转移记录保存最终真实路径 |
| 传输进度 | 浏览器→服务端用 XHR 上传进度；服务端→目标机用 SSE 推送 SFTP 进度 |
| 传输完成提示 | SSE `done` 事件 + 页面 Toast + 历史记录 |
| 换包备份 | 原文件改名为 `包名.时间戳`，如 `order-service.jar.20261211103000` |
| 新包改回原名 | 用转移记录中的真实上传路径重命名为原包名 |
| 执行命令并返回结果 | 命令执行是独立功能；SSH `exec` 顺序执行，SSE 实时输出，保存 stdout/stderr/exitCode/耗时 |
| 上传后自动执行 | 上传时可分别勾选“自动换包”“自动执行命令”，两者独立；也可事后手动执行 |
| 首次发布 | 原包不存在时默认允许直接上传并替换，跳过备份 |
| 命令失败 | 按映射/目标配置 `keep`（保留新包）或 `rollback`（自动回滚），默认 `keep` |
| 一台服务器多个目录 | 通过多个 `mapping_targets` 支持；锁按 `(server, mapping)` 粒度 |
| 失败可恢复 | 临时文件上传 + 原子 rename；换包状态机；备份回滚；人工修复入口 |

### 2.1 术语

- **包（Package）**：用户拖入的构建产物，如 `order-service-1.2.3.jar`。
- **包映射（Mapping）**：逻辑包定义，包含包名、匹配规则、远程文件名、命令列表。
- **目标（Target）**：某个映射在某台服务器上的落点，含远程目录、后缀、校验方式。
- **目标文件**：最终上传到远程的名字，`remoteFileName + suffix`。
- **换包（Swap）**：备份旧文件 → 新文件改名为旧文件名。
- **命令执行（Command Run）**：独立执行映射配置的命令，可在换包后、上传后或手动触发。

---

## 3. 总体架构

### 3.1 架构图

```mermaid
flowchart LR
    U[浏览器<br/>Vue 3 + Element Plus] -->|HTTP/HTTPS| N[Windows 主机<br/>FastAPI + 静态前端]
    N -->|静态资源| U
    N -->|/api| A[FastAPI 应用]
    A --> DB[(SQLite / PostgreSQL)]
    A --> FS[(临时文件 / 审计日志)]
    A -->|SSH / SFTP 22| S1[目标服务器 A]
    A -->|SSH / SFTP 22| S2[目标服务器 B]
    A -. SSE 进度/命令输出 .-> N
```

浏览器不能直接连 SFTP，因此采用“**后端中转**”：

- 浏览器把文件上传到应用；
- 应用通过 SFTP 把文件传到目标服务器；
- 应用通过 SSH 执行换包命令；
- 进度和命令输出通过 SSE 推回浏览器。

### 3.2 组件职责

| 组件 | 职责 |
|---|---|
| Web UI | 拖拽上传、服务器选择、映射展示、进度、换包确认、命令结果、配置管理 |
| API 层 | 鉴权、参数校验、配置 CRUD、传输/换包任务编排、SSE |
| 匹配引擎 | 根据文件名和服务器匹配映射，处理多匹配/无匹配 |
| 传输引擎 | 临时文件、SFTP 上传、重名探测、原子 rename、大小/校验和验证 |
| 换包引擎 | 备份 rename、替换 rename、权限保持、命令执行、回滚/修复 |
| SSH 适配层 | 连接、认证、主机指纹校验、SFTP、exec、超时 |
| 命令执行器 | 顺序执行、stdout/stderr 并发读取、超时、输出截断、退出码 |
| 进度总线 | 内存 pub/sub，SSE 订阅；可选 Redis 扩展 |
| 审计 | 登录、配置变更、传输、换包、命令输出、回滚 |
| 配置存储 | 服务器、映射、目标、命令；支持 YAML 导入导出 |

### 3.3 技术选型

#### 推荐方案

| 层 | 选型 | 理由 |
|---|---|---|
| 后端 | Python 3.12 + FastAPI + Uvicorn | 开发快、类型校验强、SSE 简单、生态成熟 |
| SSH/SFTP | Paramiko | 成熟稳定，支持密码/私钥、SFTP、exec、主机指纹 |
| ORM/迁移 | SQLAlchemy 2 + Alembic | 模型清晰，后续可切 PostgreSQL |
| 数据库 | SQLite（WAL）首期；PostgreSQL 扩展 | 单实例零运维；多实例时切换 |
| 前端 | Vue 3 + Vite + TypeScript + Element Plus | 表格/表单/弹窗/上传组件齐全，交付快 |
| 状态/路由 | Pinia + Vue Router | 标准组合 |
| 进度 | SSE（`EventSource`） | 单向推送足够，自动重连，比 WebSocket 简单 |
| 部署 | Windows + Python venv + Uvicorn（可注册 Windows 服务） | 简单直接；Docker/Nginx 作为可选方案 |
| 测试 | pytest + atmoz/sftp + Playwright | 覆盖匹配、传输、换包、UI |

#### 备选方案

| 方案 | 适用场景 | 说明 |
|---|---|---|
| Go + `pkg/sftp` + `x/crypto/ssh`，前端嵌入二进制 | 想要单文件部署、无运行时依赖 | 运维最省心，但 UI 开发效率略低 |
| .NET 8 + SSH.NET + Blazor | 团队以 .NET 为主 | 企业内 Windows 环境友好 |
| Node.js + `ssh2` + NestJS/Express | 团队以 JS 为主 | 生态好，但长任务/线程模型要额外注意 |

> 推荐先用 **Python + Vue** 落地；如果最终要求“一个 exe/二进制拷过去就能跑”，再换 Go 方案。两者架构、数据模型、API 完全一致。

---

## 4. 核心流程设计

### 4.1 包识别与映射匹配

#### 匹配规则

映射支持三种匹配方式：

| 类型 | 规则 | 示例 |
|---|---|---|
| `EXACT` | 文件名完全相等 | `order-service.jar` |
| `PREFIX` | 文件名以配置值开头 | `order-service` 匹配 `order-service-1.2.3.jar` |
| `REGEX` | 正则匹配（建议锚定） | `^order-service-.*\.(jar|tar\.gz)$` |

#### 匹配优先级

1. 指定了 `mappingId` 时，先校验该映射是否适用于当前服务器；适用于“手动指定”。
2. 未指定时，按 `EXACT > PREFIX（匹配值越长越优先）> REGEX（priority 高优先）` 排序。
3. 返回所有候选，而不是只返回一个：
   - 0 个：页面提示“未匹配”，允许手动选择映射；
   - 1 个：直接选中；
   - 多个：页面弹出候选，默认选得分最高的，要求用户确认。

#### 文件名安全处理

- 只取 basename，禁止 `/`、`\`、`..`、控制字符。
- 长度限制（如 255 字节）。
- 最终远程文件名来自配置，不直接使用用户上传的文件名，避免路径注入。
- 包名识别只用于匹配，不参与拼接命令。

#### 可选的版本展示

映射可配置 `versionRegex`（如 `-(\d+\.\d+\.\d+)`），从原文件名提取版本号，仅用于页面展示和审计，不参与远程命名。

---

### 4.2 命名规则

设：

- `base = mapping.remoteFileName`（默认等于 `mapping.packageName`，不能包含 `/`）
- `suffix = target.suffix`（如 `.new`）
- `remoteDir = target.remoteDir`

| 场景 | 规则 | 示例 |
|---|---|---|
| 正常目标 | `base + suffix` | `order-service.jar.new` |
| 已存在，加 1 | `base + ".1" + suffix` | `order-service.jar.1.new` |
| 再冲突 | `base + ".2" + suffix` | `order-service.jar.2.new` |
| 原文件 | `base` | `order-service.jar` |
| 备份 | `base + "." + 时间戳` | `order-service.jar.20261211103000` |
| 备份再冲突 | `base + "." + 时间戳 + "-" + n` | `order-service.jar.20261211103000-1` |
| 换包后 | 上传文件 → `base` | `order-service.jar.1.new` → `order-service.jar` |

设计说明：

- 序号插在**后缀之前**，保证“后缀始终在末尾”，运维一眼能看出这是待换包文件。
- 前端显示“计划目标路径”；最终路径以 `done` 事件返回为准（并发时可能变化）。
- 转移记录保存 `finalPath`，换包不依赖文件名解析，避免序号规则变化导致找不到文件。

---

### 4.3 传输流程

```mermaid
sequenceDiagram
    participant B as 浏览器
    participant A as API/任务队列
    participant T as 传输 Worker
    participant S as 目标服务器

    B->>A: POST /api/v1/transfers（serverId, mappingId, filename, size, autoSwap, autoRunCommands）
    A->>A: 校验映射、计算计划目标路径
    A-->>B: transferId + plannedTargetPath
    B->>A: PUT /api/v1/transfers/{id}/content（原始二进制）
    A->>A: 流式写入本地临时文件（进度）
    A->>T: 入队
    T->>S: SSH 连接 + 主机指纹校验
    T->>S: SFTP 上传到同目录 .upload-<id>.part
    S-->>T: 字节数回调
    T-->>A: 进度
    A-->>B: SSE progress
    T->>S: stat 校验大小 / 可选 sha256
    T->>S: 加锁、探测重名、rename 到最终路径
    T-->>A: READY
    A-->>B: SSE done（finalPath, size, sha256）
    opt autoSwap = true
        A->>A: 自动换包（见 4.4）
    end
    opt autoRunCommands = true
        A->>A: 自动执行命令（见 4.5）
    end
```

#### 详细步骤

1. **创建传输记录**：`POST /transfers`，校验服务器、映射、目标目录配置、文件大小/类型；生成 `transferId`。
2. **接收文件**：`PUT /transfers/{id}/content`，流式写本地临时文件；浏览器用 XHR 显示上传进度；服务端同时计数，可通过 SSE 推送 `receiving` 进度。
3. **入队**：本地文件落盘后进入任务队列，状态 `QUEUED`。
4. **连接目标机**：SSH 连接、认证、主机指纹校验；打开 SFTP；检查远程目录存在且可写。
5. **上传到临时文件**：上传到**目标目录内**的 `.upload-<uuid>.part`，保证后续 rename 在同一文件系统内、原子生效。
6. **校验**：
   - 必需：远程 `stat` 大小 == 本地大小；
   - 可选：本地 sha256 vs 远程 `sha256sum`（映射级 `verifyMode=size|sha256`）。
7. **确定最终名**：在 `(server, mapping)` 锁内，从 `base+suffix` 开始探测，冲突则 `.1`、`.2`；用 `sftp.rename` 原子改名。
8. **清理**：删除本地临时文件；失败时删除远程 `.part`。
9. **落库**：状态 `READY`，保存 `finalPath`、大小、sha256、耗时、操作人，以及本次是否自动换包/自动执行命令。
10. **通知**：SSE `done` + 页面 Toast；历史记录中可发起“换包”或“执行命令”。
11. **上传后可选动作**（两个开关独立）：
    - `autoSwap=true`：上传完成后自动执行换包（见 4.4）；
    - `autoRunCommands=true`：上传完成后自动执行命令（见 4.5）；
    - 两者都勾选：先换包，再执行命令；
    - 只勾选“自动执行命令”而未换包：允许，但页面必须警告“命令将作用于当前线上文件，新包仍为后缀文件”；
    - 两者都不勾选：只上传，后续在历史记录中手动操作。

#### 进度模型

| 阶段 | 来源 | 说明 |
|---|---|---|
| `receiving` | 浏览器 XHR + 服务端计数 | 浏览器→应用 |
| `connecting` | 服务端 | SSH 握手/认证 |
| `uploading` | SFTP 回调 | 应用→目标机，显示 bytes/total/speed/ETA |
| `verifying` | 服务端 | stat/checksum |
| `finalizing` | 服务端 | rename |
| `done` | 服务端 | 最终路径和校验结果 |

进度事件建议节流到 200 ms 或 1% 变化，避免 SSE 洪泛。

#### 并发与重名竞态

- 上传阶段并发进行，不长期占锁。
- 只有“探测最终名 + rename”这一小段加 `(serverId, mappingId)` 锁。
- rename 若因外部程序抢先创建同名文件而失败，重新探测序号并重试（最多 3 次）。
- 若页面显示的计划名与实际最终名不同，`done` 事件中明确返回实际路径。
- 同一台服务器可同时存在多个映射（不同目录），互不阻塞；锁粒度是 `(server, mapping)`，不是整台服务器。

---

### 4.4 换包流程

```mermaid
sequenceDiagram
    participant B as 浏览器
    participant A as API/换包 Worker
    participant S as 目标服务器

    B->>A: POST /api/v1/transfers/{id}/swap
    A->>A: 校验 transfer 状态=READY、未被换过
    A->>A: 获取 (server, mapping) 锁
    A->>S: 检查上传文件、原文件、目录权限
    A->>S: 获取服务器时间、原文件 mode
    A->>S: rename 原文件 -> base.timestamp
    A->>S: rename 上传文件 -> base
    A->>S: chmod 新文件为原 mode（可选）
    A->>A: 更新 swap/transfer/audit
    A-->>B: SSE done（备份路径、替换结果）
    Note over A,B: 命令执行是独立功能，由 4.5 触发
```

#### 详细步骤与规则

1. **前置校验**
   - `transfer.status == READY`；
   - 该 transfer 没有成功换过包（`swaps.transfer_id` 唯一）；
   - 上传文件仍存在；
   - 原文件存在（首次发布可配置跳过备份）；
   - 目录可写。
2. **获取服务器时间**：优先执行 `date +%Y%m%d%H%M%S`，避免应用与目标机时区/时钟不一致；失败则用应用时间。
3. **备份旧包**：`base` → `base.<timestamp>`；冲突则 `base.<timestamp>-1`。
4. **替换新包**：上传文件真实路径 → `base`，使用 SFTP rename。
5. **保持权限**：记录旧文件 mode，替换后 `chmod` 到相同 mode（默认 0644）；如旧文件是 0755 可执行文件，必须保持。
6. **换包结束**：换包只做文件改名，**不自动执行命令**。命令由独立命令执行功能触发（上传时可勾选自动执行）。
7. **结果落库**：保存备份路径、替换结果、状态。
8. **备份清理**：**不自动删除**任何备份。超过 3 天的备份在页面“备份清理提醒”中列出，由用户确认后手动删除。

#### 换包状态机

```text
PENDING
  -> BACKING_UP
  -> REPLACING
  -> SUCCESS

异常分支：
  BACKING_UP/REPLACING 失败 -> FAILED（自动回滚：备份改回原名）
  人工回滚                 -> ROLLED_BACK
```

> 命令执行有自己的状态机（`RUNNING/SUCCESS/FAILED/ROLLED_BACK`），记录在 `command_runs`，不混入换包状态。

#### 命令失败与回滚策略

命令失败发生在独立命令执行阶段，按 `mapping_targets.on_command_failure` 配置：

| 配置 | 行为 |
|---|---|
| `keep`（默认） | 保留新包，命令运行标记 `FAILED`，页面完整展示失败命令和输出，人工决定是否回滚 |
| `rollback` | 自动回滚：当前新包改名为 `base.rejected.<timestamp>`，备份改回 `base`；命令运行标记 `ROLLED_BACK`；不回滚已经执行过的部分命令 |

- 不自动重跑命令，因为重启命令可能已经部分生效，自动重跑可能造成二次故障。
- 页面始终提供“回滚到上一版本”按钮（即使配置为 `keep`）：
  1. 当前新包改名为 `base.rejected.<timestamp>`（保留现场）；
  2. 备份改回 `base`；
  3. 可选再次执行命令；
  4. 状态 `ROLLED_BACK`，审计记录。

#### 首次发布

- 映射/目标配置 `allowFirstDeploy`，默认 `true`。
- 原文件不存在且允许首次发布：跳过备份，直接 `上传文件 → base`；随后是否执行命令由上传选项或手动操作决定。
- 不允许时：报 `ORIGINAL_NOT_FOUND`，提示管理员确认。

#### 崩溃恢复

两次 rename 之间存在极短窗口。为避免“原文件消失”：

- 换包记录在每一步更新状态；
- 应用启动时扫描 `BACKING_UP/REPLACING` 的记录；
- 提供“修复”接口/页面：
  - 备份存在、上传文件存在、原文件不存在 → 继续完成替换；
  - 备份存在、上传文件不存在、原文件不存在 → 恢复备份；
  - 其余情况标记 `INTERRUPTED`，要求人工处理。

---

### 4.5 命令执行器（独立能力）

命令执行不是换包的附属步骤，而是一个独立操作，触发方式有三种：

1. **手动触发**：在“包映射/目标”页面或传输历史中点击“执行命令”；
2. **上传后自动触发**：创建传输时 `autoRunCommands=true`；
3. **换包后自动触发**：上传时同时勾选 `autoSwap` 与 `autoRunCommands`，编排顺序为“换包 → 执行命令”。

每次执行生成一条 `command_runs` 记录，保存触发方式、执行人、每条命令的输出和状态，便于审计和重试。

#### 执行方式

每条命令最终拼成：

```bash
bash -lc 'cd <quoted remoteDir> && <configured command>'
```

- 使用登录 shell，确保 `docker`、`docker-compose` 在 PATH 中；
- 路径用 `shlex.quote` 转义，防止目录名含空格/特殊字符；
- 命令本身只来自管理员配置，**绝不接受前端传入的任意命令**；
- 目标机没有 bash 时，服务器级配置 `shell`（如 `/bin/sh -lc`）。

#### 超时与输出

- 每条命令有 `timeoutSec`（默认 120 秒）。
- 优先在远程套 `timeout <sec>`（GNU coreutils）；同时 Paramiko 侧设置读超时。
- stdout/stderr **并发读取**，避免一方缓冲区满导致死锁。
- 输出上限（如 512 KB），超出截断并标记 `truncated=true`。
- 记录：命令、工作目录、开始/结束时间、耗时、exitCode、stdout、stderr。
- 超时视为失败（exitCode 124 或 `COMMAND_TIMEOUT`）。

#### 失败策略

- `continueOnError=false`：当前命令失败后停止后续命令，整体状态 `FAILED`。
- `continueOnError=true`：继续执行后续命令，最终汇总所有失败。
- `onCommandFailure=keep|rollback`：见 4.4，决定是否自动回滚换包。
- 手动执行命令不涉及换包时，`rollback` 无意义，按 `keep` 处理。

#### 示例

```yaml
commands:
  - name: restart
    command: docker compose up -d --force-recreate order-service
    timeoutSec: 180
    continueOnError: false
  - name: health-check
    command: curl -fsS http://127.0.0.1:8080/actuator/health
    timeoutSec: 30
    continueOnError: false
```

---

### 4.6 失败处理矩阵

| 失败点 | 影响 | 处理 |
|---|---|---|
| 浏览器上传中断 | 本地临时文件不完整 | 删除临时文件，状态 `FAILED`，可重试 |
| SSH 连接/认证失败 | 未产生远程文件 | 状态 `FAILED`，返回明确错误码 |
| 主机指纹变化 | 疑似 MITM | 阻断，要求管理员重新确认指纹 |
| 远程目录不存在/不可写 | 无法上传 | 上传前检查，返回 `REMOTE_DIR_MISSING`/`PERMISSION_DENIED` |
| SFTP 中断 | 远程 `.part` 不完整 | 删除 `.part`，状态 `FAILED` |
| 大小/校验和不一致 | 包可能损坏 | 删除 `.part`，状态 `VERIFY_FAILED` |
| 最终 rename 冲突 | 同名文件被外部创建 | 重新探测序号，最多重试 3 次 |
| 备份 rename 失败 | 未动原文件 | 状态 `FAILED`，原文件保持不变 |
| 替换 rename 失败 | 原文件已改名，目标缺失 | 自动把备份改回原名，状态 `FAILED` |
| 命令失败/超时 | 新包已生效但服务可能异常 | 按 `onCommandFailure`：`keep` 保留新包并展示输出；`rollback` 自动恢复备份 |
| 上传后自动动作失败 | 文件已上传，但换包/命令未完成 | 保留已完成的步骤结果；页面显示失败步骤；可手动重试剩余动作 |
| 应用崩溃 | 状态中断 | 启动扫描 + 修复入口 |
| 磁盘满 | 上传失败 | 预检 `df`（可选），错误提示清理 |

---

## 5. 数据模型

### 5.1 ER 图

```mermaid
erDiagram
    SERVERS ||--o{ MAPPING_TARGETS : provides
    PACKAGE_MAPPINGS ||--o{ MAPPING_TARGETS : targets
    PACKAGE_MAPPINGS ||--o{ MAPPING_COMMANDS : commands
    SERVERS ||--o{ TRANSFERS : receives
    TRANSFERS ||--o| SWAPS : triggers
    SERVERS ||--o{ COMMAND_RUNS : executes
    PACKAGE_MAPPINGS ||--o{ COMMAND_RUNS : runs
    TRANSFERS ||--o{ COMMAND_RUNS : may_trigger
    SWAPS ||--o{ COMMAND_RUNS : may_trigger
    USERS ||--o{ TRANSFERS : creates
```

### 5.2 表设计

#### `servers`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK | UUID |
| name | TEXT UNIQUE | 显示名，如 `prod-app-01` |
| host | TEXT | IP/域名 |
| port | INTEGER | 默认 22 |
| username | TEXT | SSH 用户 |
| auth_type | TEXT | `password` / `key` |
| password_enc | BLOB | AES-GCM 密文，可空 |
| private_key_enc | BLOB | 私钥密文，可空 |
| key_passphrase_enc | BLOB | 私钥口令密文，可空 |
| host_key_policy | TEXT | `pin`（默认）/ `insecure` / `known_hosts` |
| host_key_fingerprint | TEXT | 固定指纹，变更时阻断 |
| known_hosts | TEXT | 可选，`known_hosts` 模式使用 |
| shell | TEXT | 默认 `/bin/bash -lc` |
| enabled | INTEGER | 是否启用 |
| last_test_at | DATETIME | 最近测试时间 |
| last_test_ok | INTEGER | 最近测试结果 |
| created_at / updated_at | DATETIME | UTC |

#### `package_mappings`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK | UUID |
| package_name | TEXT UNIQUE | 逻辑包名，如 `order-service` |
| display_name | TEXT | 页面显示名 |
| match_type | TEXT | `EXACT` / `PREFIX` / `REGEX` |
| match_value | TEXT | 匹配值 |
| case_sensitive | INTEGER | 默认 false |
| priority | INTEGER | 正则多匹配时排序 |
| remote_file_name | TEXT | 默认等于 package_name，不含 `/` |
| version_regex | TEXT | 可选，仅展示 |
| enabled | INTEGER | 是否启用 |
| description | TEXT | 备注 |
| created_at / updated_at | DATETIME | |

#### `mapping_targets`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK | |
| mapping_id | TEXT FK | |
| server_id | TEXT FK | |
| remote_dir | TEXT | 绝对 POSIX 路径，如 `/opt/apps/order-service` |
| suffix | TEXT | 如 `.new`，可为空 |
| allow_first_deploy | INTEGER | 原文件不存在时是否允许直接发布，默认 true |
| on_command_failure | TEXT | `keep`（默认）/ `rollback` |
| verify_mode | TEXT | `size` / `sha256` |
| file_mode | TEXT | 可选，如 `0644` |
| created_at / updated_at | DATETIME | |

唯一约束：`(mapping_id, server_id)`。

#### `mapping_commands`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK | |
| mapping_id | TEXT FK | |
| sort_order | INTEGER | 执行顺序 |
| name | TEXT | 如 `restart` |
| command | TEXT | 管理员配置，禁止前端传入 |
| workdir | TEXT | 可选，默认 `remoteDir` |
| timeout_sec | INTEGER | 默认 120 |
| continue_on_error | INTEGER | 默认 false |
| enabled | INTEGER | |
| created_at / updated_at | DATETIME | |

#### `transfers`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK | |
| server_id / mapping_id | TEXT FK | |
| original_filename | TEXT | 用户上传文件名（已安全处理） |
| size_bytes | INTEGER | |
| sha256_local | TEXT | 可选 |
| remote_dir | TEXT | 快照 |
| planned_path | TEXT | 计划最终路径 |
| temp_remote_path | TEXT | `.upload-<uuid>.part` |
| final_path | TEXT | 实际最终路径 |
| auto_swap | INTEGER | 上传后是否自动换包 |
| auto_run_commands | INTEGER | 上传后是否自动执行命令 |
| status | TEXT | 见状态机 |
| error_code / error_message | TEXT | |
| created_by | TEXT | 用户 ID |
| client_ip / request_id | TEXT | 审计 |
| created_at / updated_at / completed_at | DATETIME | |

索引：`(server_id, mapping_id, status)`、`created_at`。

传输状态：`CREATED/RECEIVING/QUEUED/CONNECTING/UPLOADING/VERIFYING/FINALIZING/READY/FAILED/CANCELED`；自动换包/自动命令的结果单独记录在 `swaps` / `command_runs`。

#### `swaps`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK | |
| transfer_id | TEXT UNIQUE | 一个转移只能成功换包一次 |
| server_id / mapping_id | TEXT | 冗余，便于查询 |
| original_path | TEXT | `base` |
| backup_path | TEXT | `base.timestamp` |
| rejected_path | TEXT | 回滚时新包的保留路径 |
| status | TEXT | `PENDING/BACKING_UP/REPLACING/SUCCESS/FAILED/ROLLED_BACK` |
| error_code / error_message | TEXT | |
| created_by | TEXT | |
| started_at / finished_at | DATETIME | |

#### `command_runs`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK | |
| server_id / mapping_id | TEXT FK | |
| transfer_id | TEXT FK 可空 | 上传后自动执行时关联 |
| swap_id | TEXT FK 可空 | 换包后执行时关联 |
| trigger | TEXT | `manual` / `after_upload` / `after_swap` |
| status | TEXT | `RUNNING/SUCCESS/FAILED/ROLLED_BACK` |
| results_json | TEXT | 每条命令的 stdout/stderr/exitCode/耗时/是否截断 |
| error_code / error_message | TEXT | |
| created_by | TEXT | |
| started_at / finished_at | DATETIME | |

索引：`(server_id, mapping_id, started_at)`。

#### `audit_logs`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK | |
| actor | TEXT | 用户 |
| action | TEXT | `LOGIN/SERVER_UPDATE/TRANSFER/SWAP/COMMAND_RUN/ROLLBACK/...` |
| resource_type / resource_id | TEXT | |
| detail_json | TEXT | 路径、命令结果引用、变更前后（脱敏） |
| client_ip / user_agent / request_id | TEXT | |
| created_at | DATETIME | 只追加，不提供删除接口 |

#### `users`（首期可简化）

| 字段 | 类型 | 说明 |
|---|---|---|
| id / username / password_hash | | bcrypt/argon2 |
| role | TEXT | `admin` / `operator` / `viewer` |
| enabled | INTEGER | |
| created_at / updated_at | DATETIME | |

> 首期如果只有管理员账号，可用环境变量初始化，但表结构保留，便于后续接 OIDC/LDAP。

---

## 6. 配置设计

### 6.1 配置来源

- **数据库是唯一事实来源**，页面增删改查。
- 支持 YAML **导入/导出**，用于初始化、备份、GitOps 审阅。
- 导出时**不包含密码/私钥**，只保留 `${ENV_VAR}` 占位符。
- 导入时校验：服务器名唯一、包名唯一、`remote_dir` 必须是绝对路径、命令非空、目标引用存在。

### 6.2 YAML 示例

```yaml
servers:
  - name: prod-app-01
    host: 10.0.0.11
    port: 22
    username: deploy
    auth:
      type: password
      password: ${PROD_APP_01_PASSWORD}
      # 或
      # type: key
      # privateKeyFile: /run/secrets/prod_app_01_key
      # passphrase: ${PROD_APP_01_KEY_PASSPHRASE}
    hostKeyPolicy: pin
    hostKeyFingerprint: "SHA256:xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
    shell: /bin/bash -lc

  - name: prod-app-02
    host: 10.0.0.12
    port: 2222
    username: deploy
    auth:
      type: key
      privateKeyFile: /run/secrets/prod_app_02_key

mappings:
  - packageName: order-service
    displayName: 订单服务
    match:
      type: prefix
      value: order-service
      caseSensitive: false
    remoteFileName: order-service.jar
    backupWarnDays: 3
    targets:
      - server: prod-app-01
        remoteDir: /opt/apps/order-service
        suffix: .new
        verifyMode: sha256
        allowFirstDeploy: true
        onCommandFailure: keep
        fileMode: "0644"
      - server: prod-app-02
        remoteDir: /data/apps/order-service
        suffix: .new
    commands:
      - name: restart
        command: docker compose up -d --force-recreate order-service
        timeoutSec: 180
        continueOnError: false
      - name: health-check
        command: curl -fsS http://127.0.0.1:8080/actuator/health
        timeoutSec: 30
        continueOnError: false

  - packageName: user-service
    match:
      type: regex
      value: "^user-service-.*\\.(jar|tar\\.gz)$"
      priority: 10
    remoteFileName: user-service.jar
    targets:
      - server: prod-app-01
        remoteDir: /opt/apps/user-service
        suffix: .new
    commands:
      - name: restart
        command: docker-compose restart user-service
        timeoutSec: 120
```

> `hostKeyPolicy=pin` 时，首次“测试连接”会在页面返回指纹，管理员确认后写入 `hostKeyFingerprint`；之后指纹变化即阻断。

### 6.3 配置项说明

| 配置 | 说明 | 默认 |
|---|---|---|
| `remoteDir` | 目标目录，必须已存在、可写 | 无，必填 |
| `suffix` | 上传后追加到文件名末尾 | `.new` |
| `verifyMode` | 大小校验或 sha256 校验 | `size` |
| `fileMode` | 换包后文件权限 | 保持旧文件 mode |
| `allowFirstDeploy` | 原文件不存在时是否允许发布 | `true` |
| `onCommandFailure` | 命令失败后保留新包或自动回滚 | `keep` |
| `timeoutSec` | 单条命令超时 | `120` |
| `continueOnError` | 命令失败后是否继续下一条 | `false` |
| `hostKeyPolicy` | 主机指纹策略：`pin` / `insecure` / `known_hosts` | `pin` |
| `backupWarnDays` | 备份超过多少天在页面提示清理 | `3` |
| `autoDeleteBackups` | 是否自动删除备份 | `false`，且首期固定关闭 |

> `autoSwap` / `autoRunCommands` 是每次上传时的操作选项，不写死在映射配置里；默认都为 `false`。

---

## 7. API 设计

统一前缀：`/api/v1`。  
认证：HttpOnly Cookie Session（便于 SSE）+ CSRF Token；或 Bearer JWT（SSE 用 fetch 流式读取）。推荐前者。

### 7.1 接口清单

| 方法 | 路径 | 说明 | 权限 |
|---|---|---|---|
| POST | `/auth/login` | 登录 | 匿名 |
| POST | `/auth/logout` | 登出 | 登录 |
| GET | `/auth/me` | 当前用户 | 登录 |
| GET/POST | `/servers` | 列表/新增 | admin |
| GET/PUT/DELETE | `/servers/{id}` | 详情/修改/删除 | admin |
| POST | `/servers/{id}/test` | 测试连接/目录/权限 | admin |
| GET/POST | `/mappings` | 列表/新增 | admin |
| GET/PUT/DELETE | `/mappings/{id}` | 详情/修改/删除 | admin |
| PUT | `/mappings/{id}/targets` | 批量保存服务器目标 | admin |
| PUT | `/mappings/{id}/commands` | 批量保存命令 | admin |
| POST | `/match` | 按文件名+服务器匹配映射 | operator |
| POST | `/transfers` | 创建传输（元数据） | operator |
| PUT | `/transfers/{id}/content` | 上传文件内容（raw） | operator |
| GET | `/transfers` | 传输历史 | 登录 |
| GET | `/transfers/{id}` | 传输详情 | 登录 |
| GET | `/transfers/{id}/events` | SSE 进度 | 登录 |
| POST | `/transfers/{id}/cancel` | 取消传输 | operator |
| POST | `/transfers/{id}/swap` | 换包（只改文件，不执行命令） | operator |
| GET | `/swaps` | 换包历史 | 登录 |
| GET | `/swaps/{id}` | 换包详情 | 登录 |
| GET | `/swaps/{id}/events` | SSE 换包状态 | 登录 |
| POST | `/command-runs` | 手动执行命令 | operator |
| GET | `/command-runs` | 命令执行历史 | 登录 |
| GET | `/command-runs/{id}` | 命令执行详情 | 登录 |
| GET | `/command-runs/{id}/events` | SSE 命令输出 | 登录 |
| POST | `/swaps/{id}/rollback` | 回滚 | admin |
| POST | `/swaps/{id}/repair` | 崩溃修复 | admin |
| GET | `/audit-logs` | 审计查询 | admin |
| GET | `/health` | 健康检查 | 匿名/内网 |

### 7.2 关键接口示例

#### 匹配映射

```http
POST /api/v1/match
Content-Type: application/json

{
  "serverId": "srv_01",
  "filename": "order-service-1.2.3.jar"
}
```

```json
{
  "candidates": [
    {
      "mappingId": "map_order",
      "packageName": "order-service",
      "matchType": "PREFIX",
      "remoteFileName": "order-service.jar",
      "target": {
        "remoteDir": "/opt/apps/order-service",
        "suffix": ".new",
        "plannedPath": "/opt/apps/order-service/order-service.jar.new"
      },
      "commands": [
        {"name": "restart", "command": "docker compose up -d --force-recreate order-service"}
      ]
    }
  ],
  "ambiguous": false
}
```

#### 创建传输

```http
POST /api/v1/transfers
Content-Type: application/json
Idempotency-Key: 7f4c...

{
  "serverId": "srv_01",
  "mappingId": "map_order",
  "filename": "order-service-1.2.3.jar",
  "sizeBytes": 104857600,
  "autoSwap": false,
  "autoRunCommands": false
}
```

```json
{
  "transferId": "tr_01J...",
  "status": "CREATED",
  "plannedPath": "/opt/apps/order-service/order-service.jar.new",
  "uploadUrl": "/api/v1/transfers/tr_01J.../content",
  "autoSwap": false,
  "autoRunCommands": false
}
```

> `autoSwap` 与 `autoRunCommands` 独立；只开 `autoRunCommands` 时，接口返回 `warning: "未开启自动换包，命令将作用于当前线上文件"`。

#### 上传内容

```http
PUT /api/v1/transfers/tr_01J.../content
Content-Type: application/octet-stream
Content-Length: 104857600

<binary>
```

响应 `202 Accepted`，随后通过 SSE 获取进度。

#### SSE 进度

```http
GET /api/v1/transfers/tr_01J.../events
Accept: text/event-stream
```

```text
event: progress
id: 12
data: {"phase":"uploading","bytes":52428800,"total":104857600,"percent":50.0,"speedBps":12582912,"etaSec":4}

event: progress
id: 13
data: {"phase":"verifying","percent":98.0}

event: done
id: 14
data: {"status":"READY","finalPath":"/opt/apps/order-service/order-service.jar.new","sizeBytes":104857600,"sha256":"...","autoSwap":false,"autoRunCommands":true}
```

异常：

```text
event: error
data: {"code":"REMOTE_DIR_MISSING","message":"远程目录不存在","detail":{"path":"/opt/apps/order-service"}}
```

#### 换包

```http
POST /api/v1/transfers/tr_01J.../swap
Content-Type: application/json

{
  "confirm": true
}
```

SSE 事件：

```text
event: status
data: {"status":"BACKING_UP","backupPath":"/opt/apps/order-service/order-service.jar.20261211103000"}

event: status
data: {"status":"REPLACING"}

event: done
data: {
  "status":"SUCCESS",
  "backupPath":"/opt/apps/order-service/order-service.jar.20261211103000",
  "replacedPath":"/opt/apps/order-service/order-service.jar"
}
```

#### 手动执行命令

```http
POST /api/v1/command-runs
Content-Type: application/json

{
  "serverId": "srv_01",
  "mappingId": "map_order",
  "transferId": "tr_01J...",
  "swapId": null,
  "trigger": "manual"
}
```

返回 `runId` 后订阅 SSE：

```http
GET /api/v1/command-runs/run_01J.../events
Accept: text/event-stream
```

```text
event: status
data: {"status":"RUNNING","command":"restart"}

event: command
data: {"name":"restart","stream":"stdout","chunk":"Container order-service  Started\n"}

event: command
data: {"name":"restart","stream":"stderr","chunk":""}

event: done
data: {
  "status":"SUCCESS",
  "commands":[
    {"name":"restart","exitCode":0,"durationMs":4213,"stdout":"...","stderr":"","truncated":false}
  ]
}
```

> 上传时 `autoRunCommands=true` 会由编排器自动创建 `command_runs`，`trigger=after_upload`；若同时 `autoSwap=true`，顺序为换包成功后再执行命令，`trigger=after_swap`。

### 7.3 错误格式

```json
{
  "error": {
    "code": "COMMAND_FAILED",
    "message": "重启命令执行失败",
    "detail": {
      "command": "docker compose up -d --force-recreate order-service",
      "exitCode": 1,
      "stderr": "no such service: order-service"
    },
    "requestId": "req_..."
  }
}
```

### 7.4 错误码

| 错误码 | 含义 |
|---|---|
| `SERVER_UNREACHABLE` | TCP/SSH 不可达 |
| `AUTH_FAILED` | 认证失败 |
| `HOST_KEY_UNTRUSTED` | 首次连接，指纹尚未确认 |
| `HOST_KEY_MISMATCH` | 主机指纹变化 |
| `REMOTE_DIR_MISSING` | 远程目录不存在 |
| `PERMISSION_DENIED` | 无权限 |
| `DISK_FULL` | 目标磁盘满 |
| `MAPPING_NOT_FOUND` | 未匹配到包 |
| `MAPPING_AMBIGUOUS` | 多个匹配需确认 |
| `TARGET_NOT_CONFIGURED` | 该服务器未配置此包目标 |
| `UPLOAD_INTERRUPTED` | 上传中断 |
| `SIZE_MISMATCH` | 大小不一致 |
| `CHECKSUM_MISMATCH` | 校验和不一致 |
| `TARGET_CONFLICT` | 重名冲突且重试失败 |
| `ORIGINAL_NOT_FOUND` | 原包不存在且不允许首次发布 |
| `BACKUP_FAILED` | 备份 rename 失败 |
| `REPLACE_FAILED` | 替换 rename 失败 |
| `COMMAND_TIMEOUT` | 命令超时 |
| `COMMAND_FAILED` | 命令非零退出 |
| `COMMAND_RUN_NOT_FOUND` | 命令执行记录不存在 |
| `LOCK_BUSY` | 同一包正在换包或执行命令 |
| `INTERRUPTED` | 应用中断，需修复 |

---

## 8. 前端设计

### 8.1 页面结构

| 页面 | 内容 |
|---|---|
| 登录 | 用户名/密码；错误提示；登录限流 |
| 传输工作台 | 服务器选择、拖拽区、匹配结果、传输进度、完成提示、最近传输 |
| 换包确认 | 旧包→备份、新包→原名的预览；风险提示；执行 |
| 换包结果 | 总状态、备份路径、替换路径；回滚按钮 |
| 命令执行 | 选择服务器/包，查看将执行的命令，确认后执行；实时输出；历史结果 |
| 服务器管理 | 表格、新增/编辑抽屉、密码掩码、测试连接、主机指纹确认 |
| 包映射管理 | 包基本信息、匹配规则、远程文件名、按服务器配置目录/后缀、命令排序编辑 |
| 历史与审计 | 传输/换包/命令记录、筛选、详情、审计日志 |
| 设置 | 并发数、备份超期提示天数（默认 3 天，只提示不删除）（admin） |

### 8.2 工作台交互

1. 选择服务器（记住上次选择，显示最近测试状态）。
2. 拖入文件，前端读取 `name`、`size`，调用 `/match`。
3. 展示：
   - 文件名、大小、可选版本号；
   - 匹配到的包名/映射；
   - 远程目录；
   - **最终目标路径**；
   - 将执行的命令列表（只读）。
4. 未匹配：提示“未匹配到包映射”，提供手动选择；多匹配：弹出候选。
5. 上传选项（两个复选框，默认都不勾）：
   - “上传后自动换包”；
   - “上传后自动执行命令”（若未勾选自动换包，显示警告：命令将作用于当前线上文件）。
6. 点击“传输”：
   - 先 `POST /transfers` 创建，带上两个自动选项；
   - 用 XHR `PUT content`，显示“上传到中转”进度；
   - 打开 SSE，显示“传输到服务器”进度、速度、ETA；
   - 禁用重复提交。
7. 完成：
   - Toast：“已传输到 `/opt/apps/order-service/order-service.jar.new`”；
   - 卡片显示大小、耗时、校验结果；
   - 若勾选了自动动作，显示编排进度：换包 → 执行命令；
   - 未勾选时，主按钮为“换包”，次按钮为“执行命令”。
8. 失败：显示错误码、可读原因、建议操作、重试按钮；自动动作失败时，保留已完成步骤，可手动继续。

### 8.3 换包确认交互

- 明确列出：
  - 将备份：`order-service.jar` → `order-service.jar.20261211103000`
  - 将替换：`order-service.jar.1.new` → `order-service.jar`
- 使用二次确认（勾选“我确认这是生产环境操作”或输入包名）。
- 执行中显示步骤条：备份 → 替换。
- 换包结果只展示备份路径和替换结果；命令执行是下一步独立操作。
- 换包成功后，该 transfer 标记为 `SWAPPED`，不能再次换包。

### 8.4 命令执行交互

- 入口：
  - 换包成功页的“执行命令”；
  - 传输历史中的“执行命令”；
  - 映射/目标页面的“执行命令”（不依赖某次传输）。
- 执行前展示命令列表、工作目录、超时，二次确认。
- 执行中显示步骤条和终端输出：stdout/stderr 分色，自动滚动，可暂停。
- 结果区显示每条命令的退出码、耗时、是否截断；失败时高亮 stderr。
- 配置 `onCommandFailure=rollback` 时，失败后自动回滚并明确提示；`keep` 时提供“回滚到上一版本”按钮。
- 每次执行生成 `command_run` 记录，可查看历史、复制输出、重试。

### 8.5 前端技术要点

- 上传：`XMLHttpRequest` 或 axios（`onUploadProgress`），因为 `fetch` 不支持上传进度。
- SSE：`EventSource`；断线自动重连；用 `Last-Event-ID` 补发最近事件；页面刷新后先 `GET /transfers/{id}` 恢复最终状态。
- 状态管理：Pinia 保存当前服务器、进行中的 transferId；路由切换不丢进度。
- 大文件：分片不是首期必需；先整文件上传，设置超时和进度。
- 表格：Element Plus `el-table`；表单 `el-form`；拖拽可用原生 drag events 或 `vue-draggable-plus`。
- 安全：所有输出做文本转义，命令输出用 `textContent`，避免 XSS；ANSI 颜色可选解析。
- 响应式：桌面优先，窄屏可用。

### 8.6 视觉状态

```text
空闲 -> 匹配中 -> 已匹配/待确认 -> 上传中 -> 传输中 -> 校验中 -> 完成
                                   \-> 失败（可重试）
完成 -> 换包中（备份/替换） -> 成功 / 失败 / 已回滚
     -> 执行命令中 -> 成功 / 失败 / 已回滚
上传完成且勾选自动动作 -> 换包 -> 执行命令 -> 全部成功 / 某一步失败
```

---

## 9. 安全设计

这个工具能向服务器写文件并执行命令，本质上是“部署控制台”，安全等级要按运维系统对待。

### 9.1 威胁与措施

| 威胁 | 措施 |
|---|---|
| 凭据泄露 | AES-256-GCM 加密存储；主密钥来自环境变量/Secret Manager；页面不回显；日志脱敏 |
| 任意命令执行 | 命令只能由 admin 在映射中配置；前端不能传命令；操作员只能选择已有映射 |
| 路径穿越 | 远程文件名来自配置；上传文件名只取 basename；禁止 `..`；目录必须是绝对路径 |
| MITM | 默认 `pin`：首次连接展示指纹，管理员确认后固定；指纹变化直接阻断；可按服务器显式改为 `insecure`（不推荐） |
| 未授权访问 | 登录 + RBAC；HTTPS；会话 HttpOnly/Secure/SameSite；登录限流 |
| CSRF | Cookie 会话配 CSRF Token；状态变更接口校验 |
| XSS | 输出转义；CSP；命令输出按纯文本渲染 |
| 越权换包/执行命令 | operator 可传输/换包/执行已配置命令；admin 才能改服务器/映射/命令/回滚 |
| 审计缺失 | 登录、配置变更、传输、换包、命令输出、回滚全部记录 |
| 目标机权限过大 | 使用专用 deploy 用户；只授权必要目录；sudo 仅限必要命令 |
| 文件类型攻击 | 扩展名/大小白名单；可选 ClamAV 扫描（扩展） |
| 资源耗尽 | 上传大小限制、并发限制、临时文件清理、超时 |

### 9.2 凭据加密

- 主密钥：32 字节，Base64 放入 `MASTER_KEY` 环境变量；启动时校验长度。
- 每条记录独立 nonce；AAD 绑定 `server_id`，防止密文搬运。
- 密码/私钥只在建立连接时解密到内存，不写日志、不返回 API。
- 支持密钥轮换：新密钥解密旧数据 → 新密钥加密 → 更新 `key_version`。

### 9.3 认证与权限

- 首期：本地账号，Argon2/bcrypt 哈希；首次启动用环境变量创建 admin。
- 角色：
  - `viewer`：只读历史/配置；
  - `operator`：传输、换包、查看结果；
  - `admin`：服务器/映射/命令/用户/回滚/修复。
- 扩展：OIDC（Keycloak/Authentik）或 LDAP；SSO 后仍保留本地应急账号。

### 9.4 SSH 认证与主机指纹

#### 认证方式

- 每台服务器可独立选择：
  - **密码认证**：适合临时/兼容场景；
  - **密钥认证**：推荐，支持带 passphrase 的私钥。
- 私钥文件可放在应用挂载的 `/run/secrets`，数据库只存加密后的内容或文件引用。
- 连接超时 10 秒；认证超时 10 秒；命令独立超时。
- 不在日志中输出密码、私钥、完整命令环境变量。

#### 主机指纹是什么

SSH 服务器有一对“主机密钥”，其指纹相当于服务器的身份证。客户端第一次连接时，无法仅凭 IP 判断对方是不是真正的服务器；如果直接信任，可能被中间人冒充（MITM）。

“固定指纹”就是：

1. 第一次测试连接时，页面展示服务器返回的指纹（如 `SHA256:xxxx`）；
2. 管理员核对后点击“信任并保存”；
3. 以后每次连接都必须匹配该指纹；
4. 如果服务器重装、换机或有人冒充，指纹会变化，系统直接阻断并告警，要求管理员重新确认。

#### 三种策略

| `hostKeyPolicy` | 行为 | 适用 |
|---|---|---|
| `pin`（默认，推荐） | 首次展示并保存；后续不匹配即阻断 | 生产环境 |
| `known_hosts` | 使用运维提供的 `known_hosts` 文件 | 已有统一 SSH 基线 |
| `insecure` | 不校验指纹，接受任何主机密钥 | 仅限实验/排障，不建议生产 |

> 推荐默认 `pin`，并在服务器编辑页提供“重新信任指纹”按钮；`insecure` 必须二次确认并记审计。

#### 目标机权限建议

- 专用 `deploy` 用户；
- 只对应用目录有写权限；
- Docker 权限通过用户组或受限 sudo；
- 关闭不必要的 SSH 转发。

### 9.5 传输安全

- 全链路 HTTPS（浏览器→应用）+ SSH（应用→目标机）。
- 上传临时文件权限 0600；完成后删除。
- 远程临时文件 `.upload-*.part` 权限 0600，失败即删。
- 校验和可选，但生产建议 `sha256`。

---

## 10. 可靠性与边界

### 10.1 原子性

- 上传先写同目录临时文件，再 `rename` 到最终名：避免“传了一半就被当成包”。
- 换包先备份再替换：任何一步失败都能恢复。
- 两次 rename 不是数据库事务；用状态机 + 修复入口兜底。

### 10.2 大文件

- 应用层不限制文件大小；页面提示实际大小，失败时给出磁盘/网络/超时原因。
- 本地临时目录与数据目录分离，传输结束即清理；异常残留由启动清理任务处理。
- 超大文件仍建议同机房/专线传输；后续可选 `rsync --partial --progress` 或分片上传。
- SFTP 单流吞吐受网络/RTT 影响；Windows 主机到 Linux 目标机通常足够。

### 10.3 权限与属主

- 上传文件属主是 SSH 登录用户；如果旧包属主不同，替换后属主会变化。
- 若应用以其他用户运行，需要：
  - 用相同用户上传；或
  - 配置受限 `chown` 命令；或
  - 通过 ACL/组权限解决。
- 换包后保持旧文件 mode；属主策略需在实施时确认。

### 10.4 符号链接

- 如果原包是 symlink（常见于 `current -> releases/v1`），直接 rename 会移动链接本身。
- 首期策略：检测到 symlink 时阻断并提示；或在映射中配置 `followSymlink`，解析真实路径后操作。
- 不要默认跟随，避免误改发布目录结构。

### 10.5 时间与时区

- 备份时间戳优先取目标服务器 `date +%Y%m%d%H%M%S`。
- 应用与目标机都建议开启 NTP。
- 页面显示时间统一转本地时区；数据库存 UTC。

### 10.6 并发

- 同一 `(server, mapping)` 的“最终命名/换包/执行命令”串行。
- 同一服务器不同映射（不同目录）可并行；全局并发限制（如 3 个传输、2 个换包）。
- 换包/命令执行期间持有锁，避免两个操作交叉。
- 单实例用进程内锁；多实例用 Redis 分布式锁或 PostgreSQL advisory lock。

### 10.7 命令失败策略

- `keep`（默认）：保留新包，命令运行标记 `FAILED`，人工决定是否回滚。
- `rollback`：自动恢复备份，命令运行标记 `ROLLED_BACK`。
- 自动回滚只恢复文件，不自动重跑命令；是否再次执行由人工确认。
- 所有失败都保留完整输出，便于定位是服务名、PATH、权限还是健康检查问题。

### 10.8 多实例扩展

首期单实例即可。若要多副本：

- 数据库切 PostgreSQL；
- 锁切 Redis/DB；
- SSE 进度用 Redis Pub/Sub；
- 临时文件用共享存储，或改为“浏览器直传对象存储 + 后端拉取”；
- 任务队列用 Redis/RQ/Celery。
- 注意：Uvicorn 多 worker 会导致 SSE 订阅与任务不在同一进程，**首期必须 `--workers 1`**。

---

## 11. 部署与运维

### 11.1 部署拓扑（Windows）

```text
[浏览器] --HTTP/HTTPS--> [Windows: FastAPI + 静态前端] --SSH/SFTP--> [Linux 目标服务器...]
                                      |
                              [SQLite + data/]
```

Windows 上直接运行，不强制 Docker：

1. 安装 Python 3.12+（或项目使用的版本）与 Node.js；
2. 后端：
   ```powershell
   cd backend
   py -m venv .venv
   .\.venv\Scripts\pip install -r requirements.txt
   .\.venv\Scripts\uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
   ```
3. 前端：
   ```powershell
   cd frontend
   npm install
   npm run build
   ```
   FastAPI 会自动托管 `frontend/dist`。
4. 浏览器访问 `http://<windows-ip>:8000`。
5. 如需 HTTPS，可在前面加 Caddy/Nginx，或使用内网反向代理。

> 必须单 worker（`--workers 1`），因为进度/任务状态在进程内；多 worker 会导致 SSE 订阅与任务不在同一进程。

### 11.2 注册 Windows 服务（可选）

用 NSSM 或“任务计划程序”把启动命令注册为开机自启：

```powershell
nssm install FileTransfer "D:\code\test\file_transform\backend\.venv\Scripts\uvicorn.exe" `
  "app.main:app --host 0.0.0.0 --port 8000 --workers 1"
nssm set FileTransfer AppDirectory "D:\code\test\file_transform\backend"
nssm set FileTransfer AppEnvironmentExtra "DATA_DIR=D:\code\test\file_transform\data"
nssm start FileTransfer
```

### 11.3 Docker / Nginx（可选）

如果后续希望容器化，可使用 Docker Compose；SSE 需要关闭代理缓冲：

```nginx
location /api/ {
    proxy_pass http://app:8000;
    proxy_http_version 1.1;
    proxy_buffering off;
    proxy_cache off;
    proxy_read_timeout 3600s;
    add_header X-Accel-Buffering no;
}
```

### 11.4 环境变量

| 变量 | 说明 |
|---|---|
| `MASTER_KEY` | 凭据加密主密钥，必填 |
| `SESSION_SECRET` | 会话签名密钥 |
| `DATABASE_URL` | 默认 SQLite |
| `UPLOAD_TMP_DIR` | 临时上传目录 |
| `MAX_UPLOAD_MB` | 单文件上限；`0` 表示不限制（默认 0） |
| `MAX_CONCURRENT_TRANSFERS` | 并发传输数 |
| `BACKUP_WARN_DAYS` | 备份超期提示天数，默认 3；只提示，不自动删除 |
| `TZ` | 时区 |
| `OIDC_*` | 可选 SSO 配置 |

### 11.5 备份与恢复

- SQLite：定时备份 `data/app.db`（Windows 可用任务计划程序复制/`sqlite3 .backup`）。
- 配置导出：页面导出 YAML（脱敏），纳入 Git。
- 审计日志：随数据库备份；只追加。
- 目标机备份文件：**不自动删除**；超过 3 天的备份在页面提示，用户确认后手动删除，删除动作记审计。
- 恢复演练：新实例挂载/复制 `data/` → 校验登录、服务器配置、历史记录。

### 11.6 监控

- `/health`：数据库可用、磁盘剩余、密钥已加载。
- 指标（可选 Prometheus）：
  - `transfer_total{status}`
  - `transfer_bytes_total`
  - `transfer_duration_seconds`
  - `swap_total{status}`
  - `command_duration_seconds`
  - `active_transfers`
- 日志：JSON 行，含 `requestId/transferId/swapId/serverId`；密码/私钥/命令敏感参数脱敏。
- 告警：连续登录失败、换包失败、命令失败、磁盘低于阈值。

### 11.7 运维手册（常见问题）

| 现象 | 排查 |
|---|---|
| 服务器不可达 | 网络/防火墙/端口；`telnet host port`；跳板机需求 |
| 认证失败 | 用户名/密码/私钥/权限；`ssh -p port user@host` 对照 |
| 主机指纹变化 | 是否重装/换机；确认后管理员更新指纹 |
| 远程目录不存在 | 先创建目录并授权，或在配置中修正 |
| 上传中断 | 检查网络/磁盘；重试；清理 `.part` |
| 换包卡住 | 查看 swap 状态；用修复入口；必要时人工核对备份/原文件 |
| 命令失败 | 看 stderr/exitCode；确认 compose 文件路径、服务名、PATH |
| SSE 不更新 | Nginx 缓冲、代理超时、是否多 worker |
| 磁盘满 | 清理备份/临时文件；扩容；按页面提示手动删除过期备份 |

---

## 12. 项目结构

```text
file-transform/
├─ backend/
│  ├─ app/
│  │  ├─ main.py
│  │  ├─ core/
│  │  │  ├─ config.py
│  │  │  ├─ security.py          # 密码哈希、会话、CSRF
│  │  │  ├─ crypto.py            # AES-GCM 凭据加解密
│  │  │  └─ logging.py
│  │  ├─ api/
│  │  │  ├─ deps.py
│  │  │  └─ routers/
│  │  │     ├─ auth.py
│  │  │     ├─ servers.py
│  │  │     ├─ mappings.py
│  │  │     ├─ transfers.py
│  │  │     ├─ swaps.py
│  │  │     └─ audit.py
│  │  ├─ models/
│  │  ├─ schemas/
│  │  ├─ services/
│  │  │  ├─ matching.py
│  │  │  ├─ transfer.py
│  │  │  ├─ swap.py
│  │  │  ├─ command_run.py
│  │  │  ├─ command_runner.py
│  │  │  ├─ sftp.py
│  │  │  ├─ progress.py
│  │  │  ├─ locks.py
│  │  │  └─ audit.py
│  │  ├─ repositories/
│  │  └─ db/
│  ├─ tests/
│  │  ├─ unit/
│  │  ├─ integration/
│  │  └─ fixtures/
│  ├─ pyproject.toml
│  └─ alembic/
├─ frontend/
│  ├─ src/
│  │  ├─ views/
│  │  │  ├─ LoginView.vue
│  │  │  ├─ WorkbenchView.vue
│  │  │  ├─ ServersView.vue
│  │  │  ├─ MappingsView.vue
│  │  │  ├─ CommandRunView.vue
│  │  │  ├─ HistoryView.vue
│  │  │  └─ AuditView.vue
│  │  ├─ components/
│  │  │  ├─ DropZone.vue
│  │  │  ├─ MatchCard.vue
│  │  │  ├─ TransferProgress.vue
│  │  │  ├─ SwapDialog.vue
│  │  │  └─ CommandOutput.vue
│  │  ├─ api/
│  │  ├─ stores/
│  │  ├─ router/
│  │  └─ main.ts
│  ├─ package.json
│  └─ vite.config.ts
├─ deploy/
│  ├─ docker-compose.yml
│  ├─ nginx.conf
│  └─ Dockerfile
├─ docs/
│  ├─ architecture.md
│  └─ openapi.yaml
└─ README.md
```

---

## 13. 测试方案

### 13.1 单元测试

- 匹配：EXACT/PREFIX/REGEX、大小写、最长前缀、多匹配、无匹配、非法文件名。
- 命名：正常、重名 1..N、后缀为空、超长名、中文/空格。
- 备份命名：时间戳、冲突 `-1`。
- 路径安全：`../`、绝对路径注入、反斜杠、控制字符。
- 命令拼接：目录含空格/引号时 `shlex.quote` 正确。
- 命令执行：`continueOnError`、`onCommandFailure=keep/rollback`、输出截断。
- 上传编排：`autoSwap`/`autoRunCommands` 的四种组合顺序正确。
- 加密：加解密、AAD 不匹配、密钥轮换。
- 状态机：非法状态跳转被拒绝。

### 13.2 集成测试

用 Docker 启动临时 SFTP/SSH 服务（如 `atmoz/sftp` 或 `linuxserver/openssh-server`）：

- 上传成功、大小校验、sha256 校验。
- 重名自动 `.1`。
- 上传中断清理 `.part`。
- 目录不存在/不可写。
- 换包：正常、首次发布、备份冲突。
- 替换失败自动回滚。
- 命令执行：独立手动、上传后自动、换包后自动；成功/失败/超时/输出截断。
- `onCommandFailure=keep` 保留新包；`rollback` 自动恢复备份。
- 同一服务器多个映射/目录并行，互不干扰。
- 并发换包/命令执行被锁拒绝。
- 主机指纹首次未信任、后续变化被阻断。
- 备份超过 3 天只在页面提示，不自动删除。
- symlink 策略。
- Windows 本机路径/临时目录/中文文件名正常。

### 13.3 端到端测试

- 登录 → 配置服务器 → 测试连接。
- 配置映射/目标/命令。
- 拖入文件 → 匹配 → 传输 → 进度 → 完成。
- 勾选“自动换包/自动执行命令” → 编排执行 → 全部成功。
- 只勾选“自动执行命令” → 出现“未换包”警告 → 执行结果可见。
- 换包 → 备份/替换 → 成功；命令执行独立触发 → 输出可见。
- 命令失败 → 显示 stderr → `keep` 保留 / `rollback` 自动恢复。
- 同一服务器两个不同目录的包分别传输/换包。
- 页面刷新后进度/结果恢复。
- SSE 断线重连。

### 13.4 安全测试

- 未登录访问 API 被拒绝。
- operator 不能修改服务器/映射/命令。
- 文件名含 `../`、命令注入字符不影响远程路径/命令。
- CSRF 校验。
- 主机指纹变化阻断。
- 日志中无密码/私钥。
- 大文件/超大文件限制。
- 登录暴力破解限流。

### 13.5 性能测试

- 1 GB 文件传输，进度稳定，内存不随文件大小增长（流式）。
- 3 个并发传输。
- 20 个 50 MB 并发。
- SSE 100 个订阅者（可选）。
- 命令输出 10 MB 时截断且不 OOM。

---

## 14. 实施计划

| 阶段 | 内容 | 产出 | 预估 |
|---|---|---|---|
| P0 基础 | 项目骨架、登录、服务器 CRUD、测试连接、映射/目标/命令 CRUD、数据库迁移 | 可配置、可连服务器 | 3–4 天 |
| P1 传输 | 匹配、创建传输、raw 上传、SFTP 临时文件、重名、校验、SSE 进度、历史 | 可拖拽传包并看到进度 | 4–5 天 |
| P2 换包与命令 | 备份、替换、权限保持、独立命令执行、上传自动编排、SSE 输出、失败策略、回滚 | 换包与命令执行可独立/自动触发 | 4–5 天 |
| P3 完善 | 审计、并发锁、崩溃修复、清理策略、错误提示、UI 打磨 | 可上线内部试用 | 3–4 天 |
| P4 交付 | Docker、Nginx/TLS、备份、监控、测试、文档 | 生产可用 | 2–3 天 |

单人全栈约 **3–4 周**；两人并行（后端/前端）约 **2 周**。

### 验收标准

1. 页面可配置 2 台服务器、2 个包映射，测试连接返回目录/权限/指纹；密码和密钥认证都能连通。
2. 拖入 `order-service-1.2.3.jar`，选择服务器后显示 `/opt/apps/order-service/order-service.jar.new`。
3. 点击传输，能看到上传/传输两阶段进度；完成后提示最终路径。
4. 再次传输同名包，自动生成 `order-service.jar.1.new`。
5. 点击换包，原文件变为 `order-service.jar.20261211103000`，新文件变为 `order-service.jar`。
6. 上传时可分别勾选“自动换包”“自动执行命令”；不勾选时，换包和命令执行可独立手动触发。
7. 执行 `docker compose restart`，页面展示 stdout/stderr/退出码。
8. 命令失败时：`keep` 保留新包并提示；`rollback` 自动恢复备份。
9. 同一服务器两个不同目录的包可分别传输、换包、执行命令。
10. 备份超过 3 天时页面提示清理，系统不自动删除。
11. 应用在 Windows 上可直接启动并托管前端；不需要 Docker。
12. 上传不限制文件大小/扩展名（受磁盘和超时影响）。
13. 审计记录操作人、服务器、路径、命令结果。
14. 未登录/越权访问被拒绝，密码不回显。

---

## 15. 风险与待确认

### 15.1 主要风险

| 风险 | 影响 | 缓解 |
|---|---|---|
| 工具可执行远程命令 | 高，误操作/越权可致生产故障 | 命令仅管理员配置、RBAC、二次确认、审计、最小权限 SSH 用户 |
| 上传时误勾自动执行 | 高，可能未经确认重启生产 | 默认不勾选；勾选后二次确认；未换包时警告；审计记录自动动作 |
| 凭据泄露 | 高 | 加密存储、Secret Manager、不回显、日志脱敏 |
| 换包中途崩溃 | 高，原文件短暂缺失 | 状态机、备份、修复入口；可选硬链接优化 |
| 网络中断/大文件 | 中 | 临时文件、重试、校验、大小限制、后续 rsync |
| 目标机权限/属主不符 | 中 | 测试连接检查、专用用户、保持 mode、必要时 chown |
| 多实例 SSE/任务不一致 | 中 | 首期单 worker；扩展用 Redis/PostgreSQL |
| 备份文件堆积 | 中 | 超过 3 天页面提示、用户手动删除、审计 |
| 符号链接发布目录 | 中 | 检测并阻断，或显式跟随策略 |

### 15.2 已确认决策

| 项 | 决策 |
|---|---|
| 技术栈 | Python FastAPI + Vue 3 |
| SSH 认证 | 密码、密钥都支持；每台服务器独立选择 |
| 主机指纹 | 默认 `pin`：首次展示并确认，之后变化阻断；可按服务器改为 `known_hosts` 或 `insecure` |
| 首次发布 | 默认允许原文件不存在时直接上传；`allowFirstDeploy=true` |
| 命令执行 | 独立功能；上传时可分别勾选“自动换包”“自动执行命令” |
| 命令失败 | 可配置 `keep`（保留新包，默认）或 `rollback`（自动回滚） |
| 批量发布 | 不做多服务器批量；支持同一服务器多个包/多个目录 |
| 认证 | 本地账号；admin/operator/viewer 三角色 |
| 部署环境 | Windows 直接运行（Python venv + Uvicorn + 静态前端），Docker 可选 |
| 备份保留 | 3 天后仅页面提示，用户手动删除；系统不自动删除 |
| 文件限制 | 不限制大小和扩展名 |
| 网络路径 | 不做 ProxyJump |

### 15.3 仍需确认的问题

暂无阻塞问题。上线前只需确认：
1. Windows 主机是否允许 8000 端口入站，或改用其他端口；
2. 是否需要给页面加 HTTPS；
3. 首次管理员账号/密码如何设置（默认从环境变量读取）。

---

## 16. 后续可交付物

确认剩余问题后，可以继续产出：

1. `docs/openapi.yaml`：完整 OpenAPI 3.1 契约。
2. Postman Collection + Environment：覆盖登录、配置、匹配、传输、换包、错误分支，可直接跑集成测试。
3. 可运行骨架：后端 API + SFTP 适配 + 前端工作台。
4. 本地 SFTP/SSH 测试环境（Docker Compose）。
5. 部署包：Dockerfile、Nginx、Compose、备份脚本。
6. 运维手册与故障演练脚本。

> 建议先做“单服务器 + 单包 + 传输 + 换包”最小闭环，验证 SSH/SFTP 权限、命令 PATH、文件属主/权限这三个最容易在生产暴露的问题，再扩展多服务器和多包。
