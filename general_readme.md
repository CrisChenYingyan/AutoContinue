# auto_continue — 接入新 worker 项目指南

> 本文面向**已完成首次安装**（monitor.py 已部署、计划任务已注册、调试 Chrome 已配置）、
> 想把 auto_continue 接入新项目的用户。
>
> 如果是在新电脑上首次安装，请先看 [readme.md](readme.md)。

---

## 前提确认

在开始之前，确认以下三项已就绪（首次安装时已完成，以后无需重复）：

| 项目 | 验证方法 |
|------|----------|
| monitor.py 已部署 | `Test-Path "$env:USERPROFILE\.claude\auto_continue\monitor.py"` 返回 True |
| 计划任务已注册 | `schtasks /query /tn auto_continue_monitor` 显示 Status: Ready |
| 调试 Chrome 已配置 | 运行 `scripts\start_chrome_debug.ps1` 能打开 Chrome 并保持登录 |

---

## 接入新项目（3 步）

### 第 1 步：在新项目的 `CLAUDE.md` 末尾追加 E 节

把下面这段完整复制，追加到新项目 `CLAUDE.md` 的最末尾。

**修改前请先把所有 `<占位符>` 替换为实际值：**

```markdown
## E. Auto-Continue 用量自动暂停/恢复协作规范

本项目作为 worker，与 auto_continue(monitor) 通过共享控制文件协作：monitor 每隔约 15 分钟
读取 Claude 网页版 5-hour limit 百分比并更新控制文件；本会话在安全检查点读取该文件，据此
暂停或继续，以避免触达用量上限。本项目长任务统一在 /loop 下运行，暂停与自动恢复均生效。

### E1. 控制文件
- 固定路径：`C:\Users\<你的 Windows 用户名>\.claude\auto_continue\control.json`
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
2. 保存进度：在本文件"<当前进度章节名>"小节记录——已完成到哪、下一步要做什么、
   任何中间状态写入临时文件。
3. 向用户说明：因接近 5-hour 用量上限，已保存进度并暂停。
4. 本轮不再开新工作，直接等待下一轮 /loop 重新检查。

### E4. 恢复行为（读到 state == "RUN" 且有未完成进度）
读"<当前进度章节名>"小节，从记录的断点继续，避免重复处理已完成的部分。

### E5. 限制与注意
- 暂停/继续的判定**全部由 monitor 完成**并写入 `state`；worker **只认 `state`、无条件服从**，
  绝不读取 `usage_percent` 自行决策。
- 自动恢复依赖本会话运行于 /loop——本项目长任务务必在 /loop 下启动。
```

**需要替换的占位符：**

| 占位符 | 替换为 | 示例 |
|--------|--------|------|
| `<你的 Windows 用户名>` | 你的 Windows 用户名 | `YingyanChen` |
| `<当前进度章节名>` | 该项目 CLAUDE.md 里记录进度的小节名 | `当前进度`、`Progress`、`任务状态` 等 |

> **没有进度章节？** 在 CLAUDE.md 里新增一个，例如：
> ```markdown
> ## 当前进度
> （每完成一个阶段在此更新）
> ```

---

### 第 2 步：确认 CLAUDE.md 有进度记录章节

auto_continue 的暂停机制依赖 worker 把检查点写入 CLAUDE.md——这是 worker 在 PAUSE 时的"存档点"，也是恢复时的"读档点"。

**检查 CLAUDE.md 是否包含：**
- ✅ 一个专门记录当前进度/状态的小节（名字自定，填入 E3/E4 的占位符）
- ✅ 该小节里有足够的信息让下次会话知道"从哪里继续"（例如：处理到第几个文件、下一步是什么）

---

### 第 3 步：用 `/loop` 启动长任务

接入后，所有需要 auto_continue 保护的长任务都要用 `/loop` 启动：

```
/loop <你的任务描述>，遵守 CLAUDE.md E 规范
```

加上"遵守 CLAUDE.md E 规范"可以明确提示 Claude 在每次迭代检查控制文件。

---

## 日常使用

每次开始长任务前确认：

1. **调试 Chrome 已打开**（否则 monitor 读不到用量）：
   ```powershell
   # AutoContinue 项目目录下运行
   .\scripts\start_chrome_debug.ps1
   ```

2. **在新项目里用 `/loop` 启动任务**（见第 3 步）

无需其他操作——计划任务自动监控，worker 自动暂停/恢复。

---

## 验证接入是否正确

### 快速验证（手动写一次 PAUSE 测试）

1. 手动把控制文件改为 PAUSE（`usage_percent` 故意设为低值，用来验证 worker 不会用它自判）：

```powershell
$ctrl = "$env:USERPROFILE\.claude\auto_continue\control.json"
@'
{
  "state": "PAUSE",
  "usage_percent": 50,
  "updated_at": "2026-01-01T00:00:00+00:00",
  "reset_at": "test",
  "note": "验证测试"
}
'@ | Set-Content $ctrl -Encoding utf8
```

2. 在新项目里启动 `/loop` 任务，观察 worker 是否在下一个检查点停下并保存进度。

3. 验证通过后恢复 RUN（或等 monitor 下次运行自动覆盖）：

```powershell
python "$env:USERPROFILE\.claude\auto_continue\monitor.py"
```

### 预期行为

| worker 行为 | 说明 |
|------------|------|
| 完成当前原子步骤后停下 | 不会半途中断写文件等操作 |
| 在 CLAUDE.md 进度章节保存断点 | 记录"已完成到哪、下一步是什么" |
| 向用户说明原因 | "因接近 5-hour 用量上限，已保存进度并暂停" |
| **不受 `usage_percent=50` 影响继续跑** | E5 修复：只认 state，不看百分比 |

---

## 多项目并行

同一台电脑、同一账号下的**多个 worker 项目**可以共用同一个 monitor：

- 控制文件是账号级的（`~\.claude\auto_continue\control.json`），一个文件统管所有 worker
- 所有接入的 worker 同时收到 PAUSE / RUN 信号
- 这是符合设计的——5-hour limit 是整个账号共用的

---

## 常见问题

**Q：新项目 CLAUDE.md 没有进度章节怎么办？**  
A：新增一节即可，名字随意。E3/E4 里的占位符替换成这个章节名就行。

**Q：worker 收到 PAUSE 但任务逻辑里没有"批次"概念，怎么设置检查点？**  
A：E2 的核心原则是"在任何耗时操作开始前检查"。典型做法：
- 处理每个文件 → 每个文件开始前读一次
- 调用外部 API → 每次调用前读一次
- 写大文件 → 写完后读一次（不要在写的中途）

**Q：控制文件路径是否需要修改？**  
A：默认路径 `C:\Users\<用户名>\.claude\auto_continue\control.json` 已固化。  
只有在使用自定义 `config.json` 改了 `control_path` 时才需要同步修改 E1 节里的路径。

**Q：新项目用的是英文 CLAUDE.md，E 节可以写英文吗？**  
A：可以。E 节的语言无所谓——关键是 Claude 能读懂并执行其中的逻辑。  
E3/E4/E5 的**行为约束**（只认 state、暂停存档、恢复读档）必须明确，不能含糊。

---

## 参考文件

| 文件 | 用途 |
|------|------|
| [readme.md](readme.md) | 完整首次安装指南 |
| [docs/design.md](docs/design.md) | 技术设计文档（架构、选择器、已知限制等）|
| [SKILL.md](SKILL.md) | Claude Code skill 定义，可用 `/auto_continue` 自动安装 |
| `scripts/monitor.py` | 监控脚本源码 |
