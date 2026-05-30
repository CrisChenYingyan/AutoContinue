# auto_continue

让 Claude Code 长任务在接近用量上限时**自动保存进度暂停**，额度 reset 后**自动从断点恢复**。监控不走 Claude API，不消耗任何额度。

---

## 它能解决什么问题

Claude Code（Pro 订阅）有 5-hour 滚动用量限制。跑文献整理、代码生成等耗时长任务时，常常撞上上限被迫中断——重来一遍既浪费时间，也很难找到上次停的地方。

**auto_continue 的工作方式：**

```
每隔 15 分钟
  ↓
monitor 脚本接管调试 Chrome，点开 Claude 网页版的用量面板，读取「5-hour limit」百分比
  ↓
> 90%：写入 PAUSE 信号 → worker 在下一个安全检查点停下、保存进度
< 90%：写入 RUN 信号  → worker 继续或从断点恢复
```

整个监控链路**不经过 Claude 会话**，零额度消耗。

---

## 系统要求

| 项目 | 要求 |
|------|------|
| 操作系统 | Windows 10 / 11 |
| Python | 3.8 或以上 |
| 浏览器 | Google Chrome |
| Claude | Pro 订阅（有 5-hour limit）|
| Claude Code | 桌面版或 CLI 均可 |

---

## 首次安装（5 步）

### 第 1 步：安装 Python 依赖

```bash
pip install playwright
```

> 不需要运行 `playwright install`——脚本是接管你已有的 Chrome，不需要下载新浏览器。

### 第 2 步：把监控脚本放到账号级目录

把本仓库 `scripts/monitor.py` 复制到以下路径（`%USERPROFILE%` 是你的用户目录，例如 `C:\Users\YourName`）：

```
%USERPROFILE%\.claude\auto_continue\monitor.py
```

手动操作：

```powershell
$dest = "$env:USERPROFILE\.claude\auto_continue"
New-Item -ItemType Directory -Force $dest
Copy-Item "scripts\monitor.py" $dest
```

### 第 3 步：注册 Windows 计划任务（每 15 分钟自动运行）

在 PowerShell 里粘贴运行：

```powershell
$py  = (Get-Command python).Source
$mon = "$env:USERPROFILE\.claude\auto_continue\monitor.py"
schtasks /create /tn auto_continue_monitor /sc minute /mo 15 /f `
  /tr "`"$py`" `"$mon`""
```

验证已注册：

```powershell
schtasks /query /tn auto_continue_monitor
```

看到 `Status: Ready` 就表示成功。

### 第 4 步：把协作规范加入你的 worker 项目

在你要被托管的项目（worker）里，把下面这段追加到该项目的 `CLAUDE.md` 末尾（把 `<你的用户名>` 替换为实际路径）：

```markdown
## E. Auto-Continue 用量自动暂停/恢复协作规范

本项目作为 worker，与 auto_continue(monitor) 通过共享控制文件协作：monitor 每隔约 15 分钟
读取 Claude 网页版 5-hour limit 百分比并更新控制文件；本会话在安全检查点读取该文件，据此
暂停或继续，以避免触达用量上限。本项目长任务统一在 /loop 下运行，暂停与自动恢复均生效。

### E1. 控制文件
- 固定路径：`C:\Users\<你的用户名>\.claude\auto_continue\control.json`
- 只读 `state` 字段：`"RUN"` 继续，`"PAUSE"` 暂停。
- `usage_percent` 仅供人工查看，worker **不得**依此字段自行判断是否暂停/继续。
- 容错：文件缺失 / 解析失败 / `updated_at` 距今超过约 40 分钟 → 一律按 `RUN`，正常干活，不得卡死。

### E2. 检查点（何时读控制文件）
在以下"安全检查点"各读一次 control.json：
- 每个 /loop 迭代开始时；
- 开始处理每一个新任务单元之前；
- 派发每一批并行 agent 之前；
- 任何预计较长的工具序列开始之前。
不要在写文件等原子操作中途检查或中断。

### E3. 暂停行为（读到 state == "PAUSE"）
1. 先把当前正在进行的最小原子步骤做完，不半途丢弃。
2. 保存进度：在本文件"当前进度"小节记录已完成到哪、下一步要做什么。
3. 向用户说明：因接近 5-hour 用量上限，已保存进度并暂停。
4. 本轮不再开新工作，直接等待下一轮 /loop 重新检查。

### E4. 恢复行为（读到 state == "RUN" 且有未完成进度）
读"当前进度"小节，从记录的断点继续，配合增量去重避免重复处理。

### E5. 限制与注意
- 暂停/继续的判定**全部由 monitor 完成**并写入 `state`；worker **只认 `state`、无条件服从**，绝不读取 `usage_percent` 自行决策。
- 自动恢复依赖本会话运行于 /loop——本项目长任务务必在 /loop 下启动。
```

> **提示**：如果在 Claude Code 里安装了本 skill（见下方「使用 skill 安装」），可以直接说"安装 auto_continue"，第 2–4 步会自动完成。

### 第 5 步：启动调试 Chrome 并登录

运行本仓库的启动脚本：

```powershell
.\scripts\start_chrome_debug.ps1
```

一个新的 Chrome 窗口会打开——**在这个窗口里登录 Claude.ai**，然后保持它开着。

> 这是一个独立的 Chrome profile（和你日常用的 Chrome 互不干扰）。  
> 登录一次后，以后每次用脚本打开都会自动保持登录状态。  
> **monitor 运行期间这个窗口必须保持开着**，脚本才能读到用量数据。

---

## 日常使用流程

每次开始长任务前，只需做两件事：

**① 打开调试 Chrome**（如果还没开）：

```powershell
.\scripts\start_chrome_debug.ps1
```

**② 在 worker 项目里用 `/loop` 启动任务**：

```
/loop 批量整理文献 → paper_archiving.xlsx，遵守 CLAUDE.md E 规范
```

之后就不用管了。计划任务每 15 分钟自动监控，worker 自动暂停/恢复。

---

## 验证是否正常工作

### 手动跑一次监控

```powershell
python "$env:USERPROFILE\.claude\auto_continue\monitor.py"
```

### 查看日志

```powershell
Get-Content "$env:USERPROFILE\.claude\auto_continue\monitor.log" -Tail 10
```

应看到类似：

```
[2026-05-30T...+00:00] ok: percent=84 state=RUN reset=38m
```

### 查看控制文件

```powershell
Get-Content "$env:USERPROFILE\.claude\auto_continue\control.json"
```

应看到：

```json
{
  "state": "RUN",
  "usage_percent": 84,
  "updated_at": "2026-05-30T...",
  "reset_at": "38m",
  "note": ""
}
```

---

## 常见问题

**Q：monitor 报错「找不到 Claude 标签页」**  
A：确认用 `start_chrome_debug.ps1` 打开了 Chrome，且在这个窗口里登录了 Claude.ai。用普通 Chrome 打开的标签页 monitor 看不到。

**Q：报错 `ECONNREFUSED ::1:9222` 或连不上 9222 端口**  
A：`config.json` 里的 `cdp_url` 必须写 `http://127.0.0.1:9222`，不能写 `localhost`（localhost 可能被解析成 IPv6 的 `::1`，而 Chrome 调试端口只监听 IPv4）。

**Q：计划任务失败但 control.json 写对了**  
A：任务调度器用 `pythonw.exe` 运行时，旧版脚本写 stderr 会报错。当前版本已修复。

**Q：worker 读到 PAUSE 但还是继续跑了**  
A：检查 worker 项目 `CLAUDE.md` 的 E5 节——必须是「只认 `state` 字段、无条件服从」，不能出现「usage_percent < 90 则继续」这类旁路判断逻辑。

**Q：每次都要手动开调试 Chrome 吗？**  
A：是的，需要手动启动。可以把 `start_chrome_debug.ps1` 创建为桌面快捷方式，或加入开机启动项。

**Q：Plan usage 面板读不到数据**  
A：Claude.ai 改版可能导致选择器失效。在 `%USERPROFILE%\.claude\auto_continue\config.json` 里更新这两个字段（参考 `scripts/config.example.json`）：

```json
{
  "usage_button_selector": "button[aria-label^=\"Usage\"]",
  "five_hour_label": "5-hour limit"
}
```

---

## 可选配置

不需要 `config.json` 也能正常运行——脚本已内置全部默认值。如需修改，把 `scripts/config.example.json` 复制到账号级目录：

```powershell
Copy-Item "scripts\config.example.json" `
  "$env:USERPROFILE\.claude\auto_continue\config.json"
```

可配置项：

| 字段 | 默认值 | 说明 |
|------|--------|------|
| `threshold` | `90` | 超过此百分比写 PAUSE，低于写 RUN |
| `cdp_url` | `http://127.0.0.1:9222` | Chrome 调试端口地址（必须用 127.0.0.1）|
| `usage_button_selector` | `button[aria-label^="Usage"]` | 用量按钮 CSS 选择器 |
| `five_hour_label` | `5-hour limit` | 面板内 5-hour 行的锚定文字 |

---

## 使用 skill 安装（推荐）

如果你用 Claude Code 的 superpowers 插件，可以把本仓库作为 skill 安装，之后只需一句话完成全部配置：

1. 把本仓库的 `SKILL.md` 和 `scripts/` 放入你的 skills 目录
2. 在任意 Claude Code 项目里说：「安装 auto_continue」
3. Skill 自动完成脚本复制、计划任务注册、CLAUDE.md E 节追加

---

## 已知限制

- 仅支持 Windows（依赖 Windows 任务计划程序）
- 监控期间调试 Chrome 必须保持开启并登录 Claude.ai
- Plan usage 面板选择器可能随 Claude.ai 改版失效
- monitor 故障时 fail-open：worker 约 40 分钟后自动回到 RUN，极端情况下可能越过上限
- 仅监控 5-hour 滚动限制，不监控 1M-context 付费用量（两者是不同的限制）

---

## 文件结构

```
AutoContinue/
├── readme.md                   本文档（快速上手）
├── SKILL.md                    Claude Code skill 定义（安装器）
├── scripts/
│   ├── monitor.py              核心监控脚本
│   ├── start_chrome_debug.ps1  调试 Chrome 启动脚本
│   └── config.example.json     可选配置文件模板
└── docs/
    └── design.md               完整技术设计文档
```

---

## 技术原理（简版）

monitor 通过 [Chrome DevTools Protocol (CDP)](https://chromedevtools.github.io/devtools-protocol/) 接管已登录的 Chrome，模拟点击 Claude.ai 右下角用量按钮，从弹出面板的 DOM 文本里用正则表达式提取百分比——纯字符串解析，不调用 LLM，不消耗 Claude 额度。

详细设计见 [docs/design.md](docs/design.md)。
