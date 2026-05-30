# auto_continue — 用量自动暂停/恢复(方案 A:零额度)

auto_continue 让一个「干活的」Claude Code 项目(**worker**)在接近 Claude 5-hour 用量上限时
**自动保存进度并暂停**,等额度 reset 后**自动从断点恢复**。

监控侧采用**方案 A:独立浏览器脚本读 DOM + Windows 任务计划驱动**,
全程不经过 Claude 会话,**不消耗任何 Claude 额度**。

> 本文同时是「把 auto_continue 接入某个 worker 项目」的改造规范。
> 以 `C:\Users\YingyanChen\Desktop\CC_file\PaperSummary` 为示例 worker,规则通用。

---

## 1. 角色与机制

| 角色 | 是谁 | 职责 |
|------|------|------|
| **monitor(监工)** | 独立脚本 `monitor.py` + Windows 计划任务 | 每 15 分钟接管已登录的 Chrome,点右下角圆形图标,从 Plan usage 面板的 **DOM 文本**读出「5-hour limit」百分比(纯字符串解析,非视觉识别),按阈值写**共享控制文件**。**不消耗 Claude 额度。** |
| **worker(干活方)** | 被托管的项目(如 PaperSummary),长任务跑在 `/loop` 中 | 每个 `/loop` 迭代 / 检查点读取共享控制文件,据此暂停、保存进度、或从断点恢复。 |
| **auto_continue 技能** | 安装器 | 在某项目里被调用一次:铺好 `monitor.py`、注册计划任务、把 worker 协作规则(E 节)写进该项目 CLAUDE.md。**它不负责 15 分钟循环——那是计划任务的事。** |

两者**通过共享控制文件单向通信**:monitor 只写,worker 只读 `state` 字段并无条件服从；worker 不读取 `usage_percent`、不自己判断百分比。
采用**协作式信号文件**而非强制挂起进程——只有让 worker 在安全检查点主动停下,才能真正保存进度并可恢复。

---

## 2. 共享控制文件约定

- **固定路径**(账号级,所有 worker 共用):
  `C:\Users\YingyanChen\.claude\auto_continue\control.json`
- 放账号级而非项目内:**5-hour limit 是整个 Claude 账号共用的**,一个控制文件即可统管本账号下所有 worker。

```json
{
  "state": "RUN",
  "usage_percent": 87,
  "updated_at": "2026-05-30T14:00:00+08:00",
  "reset_at": "2026-05-30T16:00:00+08:00",
  "note": ""
}
```

| 字段 | 含义 |
|------|------|
| `state` | `"RUN"`(可继续) 或 `"PAUSE"`(需暂停)——worker 唯一需据以行动的字段 |
| `usage_percent` | monitor 最近读到的 5-hour limit 百分比 |
| `updated_at` | monitor 最近更新时间(ISO8601) |
| `reset_at` | 额度预计 reset 时间(monitor 在网页上读得到时填写) |
| `note` | 备注(可空) |

- **阈值规则(monitor 判定):** `usage_percent > 90` → `PAUSE`;`usage_percent < 90` → `RUN`。
- **worker 读取容错:** 文件缺失 / 解析失败 / `updated_at` 距今超过约 40 分钟 → **一律按 `RUN`**,正常干活,绝不因读不到控制文件而卡死或误暂停。

---

## 3. monitor 侧架构(方案 A)

```
[Windows 任务计划 每15分钟]
        │ 运行
        ▼
  monitor.py ──CDP连接(localhost:9222)──▶ 已登录的 Chrome / Claude 标签页
        │                                        │ 点圆形图标→读 Plan usage 面板 DOM
        │◀────────── 5-hour limit 百分比(文本)────┘
        │ 按阈值判定
        ▼
  写 control.json (RUN / PAUSE)
```

要点:
- **复用登录态**:Chrome 须用 `--remote-debugging-port=9222` 启动(见 `scripts\start_chrome_debug.ps1`),
  脚本用 Playwright `connect_over_cdp` 接管,无需重新登录、无头亦可。
- **取数是确定性解析**:从面板 DOM 文本里正则抓 `NN%`,不是 LLM 识别 → 零额度。
- **失败处理(fail-open)**:脚本任何异常都记日志且**不改写** control.json;连续失败使文件变「陈旧」,
  worker 在 ~40 分钟后按容错规则回到 `RUN`——宁可继续干活,也不让 worker 因监控故障被永久冻结。
- **连接地址用 `127.0.0.1`**:不要用 `localhost`——它可能被解析为 IPv6 `::1` 而连不上(调试端口只监听 IPv4)。
- **面板开/关幂等**:点击用量按钮是切换式,若面板恰好开着首次点击会关掉它;脚本最多点两次直到读到
  「5-hour limit」,故不受初始状态影响。
- **选择器已校准**(对当前 claude.ai):用量按钮 `button[aria-label^="Usage"]`,面板内锚定文案 `5-hour limit`。
  仅当 Claude.ai 改版导致读取失败时才需更新——这是方案 A 唯一的脆弱点。

---

## 4. worker 侧:需追加到 CLAUDE.md 的章节

把下面整节**原样追加**到 worker 的 `CLAUDE.md` 末尾(示例项目接在 D 节之后,编号 E)。

````markdown
## E. Auto-Continue 用量自动暂停/恢复协作规范

本项目作为 worker,与 auto_continue(monitor)通过共享控制文件协作:monitor 每隔约 15 分钟
读取 Claude 网页版 5-hour limit 百分比并更新控制文件;本会话在安全检查点读取该文件,据此
暂停或继续,以避免触达用量上限。本项目长任务统一在 /loop 下运行,暂停与自动恢复均生效。

### E1. 控制文件
- 固定路径:`C:\Users\YingyanChen\.claude\auto_continue\control.json`
- 只读 `state` 字段:`"RUN"` 继续,`"PAUSE"` 暂停。
- `usage_percent` 仅供人工查看;worker **不得**依此字段自行判断。
- 容错:文件缺失 / 解析失败 / `updated_at` 距今超过约 40 分钟 → 一律按 `RUN`,正常干活,不得卡死。

### E2. 检查点(何时读控制文件)
在以下"安全检查点"各读一次 control.json:
- 每个 /loop 迭代开始时;
- 开始处理每一篇新文献之前;
- 派发每一批并行 agent(见 D1)之前;
- 任何预计较长的工具序列开始之前。
不要在写 xlsx / docx 等原子操作中途检查或中断。

### E3. 暂停行为(读到 state == "PAUSE")
1. 先把当前正在进行的最小原子步骤做完,不半途丢弃。
2. 保存进度:在本文件"当前进度"小节记录——已完成到哪、下一步要处理的具体条目
   (如下一篇文献文件名)、任何中间状态写入 `_work\`。
3. 向用户说明:因接近 5-hour 用量上限,已保存进度并暂停。
4. 因本项目运行在 /loop 中 → 本轮不再开新活,直接等待下一轮重新检查。

### E4. 恢复行为(读到 state == "RUN" 且有未完成进度)
读"当前进度"小节,从记录的"下一步条目"继续,配合 D2 增量去重,不重复已处理文献。

### E5. 限制与注意
- 暂停/继续的判定**全部由 monitor 完成**并写入 `state`；worker **只认 `state`、无条件服从**,绝不读取 `usage_percent` 自行决策。
- 自动恢复依赖本会话运行于 /loop、会周期性醒来读文件——本项目长任务务必在 /loop 下启动。
````

---

## 5. 落地步骤

1. **接入 worker**:在 worker 项目里调用 `auto_continue` 技能 → 它会铺好 `monitor.py`、
   注册 Windows 计划任务、并把第 4 节的 E 节追加进该项目 CLAUDE.md。
2. **启动带调试端口的 Chrome**:运行 `scripts\start_chrome_debug.ps1`,在其中登录 Claude.ai。
3. **首次登录**:在该调试 profile 窗口里登录 Claude.ai 并保持打开(选择器已校准,无需手动 inspect)。
4. **跑 worker**:worker 的长任务用 `/loop`(例如 `/loop 15m <你的任务>`)启动。
5. **核对**:确认计划任务 `auto_continue_monitor` 已注册并在运行(`schtasks /query /tn auto_continue_monitor`)。

---

## 6. 已知限制

- 依赖 Chrome 以调试端口运行并保持 Claude 登录态;Chrome 关了监控就停。
- Plan usage 面板 DOM 选择器可能随 Claude.ai 改版失效,需偶尔更新。
- 阈值卡在 90% 附近可能出现一次抖动;15 分钟节奏 + reset 时百分比骤降,影响很小,暂不加滞回。
- 自动恢复依赖 worker 处于 /loop(或定时任务)运行模式。
- monitor 故障采用 fail-open:故障期间 worker 会在约 40 分钟后回到 RUN,可能在监控失灵时越过上限。
