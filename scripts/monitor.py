#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
auto_continue monitor (方案 A:零额度)

由 Windows 任务计划每 15 分钟运行一次。流程:
  1. 通过 CDP 接管已登录的 Chrome(须以 --remote-debugging-port 启动);
  2. 找到 Claude.ai 标签页,点右下角用量按钮(aria-label 以 "Usage" 开头),打开 Plan usage 面板;
  3. 从面板文本里定位「5-hour limit」,抓其后的 NN% 和 resets 信息(确定性解析,非 LLM);
  4. 按阈值写 control.json:>90 -> PAUSE,<90 -> RUN。

设计原则:
  - 不消耗任何 Claude 额度(全程无 Claude 会话参与)。
  - fail-open:任何异常都记日志且【不改写】control.json;连续失败使文件变陈旧,
    worker 在约 40 分钟后按容错规则回到 RUN——宁可继续干活也不永久冻结。

依赖:pip install playwright   (无需 playwright install,因为是 connect 已有 Chrome)

注意:cdp_url 用 127.0.0.1 而非 localhost——后者可能被解析为 IPv6 ::1 而连不上
      (Chrome 调试端口只监听 IPv4)。
"""

import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone, timedelta

BASE_DIR = os.path.join(os.path.expanduser("~"), ".claude", "auto_continue")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

DEFAULTS = {
    "cdp_url": "http://127.0.0.1:9222",
    "claude_url_match": "claude.ai",
    "threshold": 90,                       # > threshold 暂停,< threshold 继续
    "control_path": os.path.join(BASE_DIR, "control.json"),
    "log_path": os.path.join(BASE_DIR, "monitor.log"),
    # 右下角用量按钮(已在真实页面校准)
    "usage_button_selector": 'button[aria-label^="Usage"]',
    # 面板中 5-hour 那一行的锚定文案
    "five_hour_label": "5-hour limit",
}


def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        pass
    except Exception as e:
        _raw_log(cfg, f"config parse error: {e!r}")
    return cfg


def now_iso(cfg):
    # 用【本机本地时区】写时间戳——worker 用本机时钟计算 updated_at 距今时长,
    # 两边口径必须一致,否则 E1 的「陈旧→按 RUN」兜底会被误触发(曾因硬编码 +08:00
    # 与本机 -06:00 不符而让 worker 误判 PAUSE 为陈旧)。astimezone() 自动取本机偏移。
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def _raw_log(cfg, msg):
    line = f"[{datetime.now(timezone.utc).isoformat()}] {msg}\n"
    try:
        os.makedirs(os.path.dirname(cfg["log_path"]), exist_ok=True)
        with open(cfg["log_path"], "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass
    # 同时打到 stderr,任务计划可捕获。注意:pythonw.exe 下 sys.stderr 为 None,需判空。
    if sys.stderr is not None:
        try:
            sys.stderr.write(line)
        except Exception:
            pass


def write_control_atomic(cfg, state, percent, reset_at, note=""):
    """原子写 control.json,避免 worker 读到半截。"""
    payload = {
        "state": state,
        "usage_percent": percent,
        "updated_at": now_iso(cfg),
        "reset_at": reset_at,
        "note": note,
    }
    os.makedirs(os.path.dirname(cfg["control_path"]), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(cfg["control_path"]), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp, cfg["control_path"])  # 原子替换
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def parse_five_hour(panel_text, cfg):
    """从面板全文里定位『5-hour limit』,返回 (percent:int|None, reset:str|None)。

    面板布局形如:
        Plan usage | 5-hour limit | 51% · resets 1h | Weekly · all models | 7% · resets 3d | ...
    因此锚定 5-hour 标签,在其后一小段窗口里取第一个 NN% 和 resets 文案,
    避免误读 weekly / sonnet 的百分比。
    """
    label = cfg["five_hour_label"]
    idx = panel_text.find(label)
    if idx < 0:
        return None, None
    window = panel_text[idx: idx + 80]
    pm = re.search(r"(\d{1,3})\s*%", window)
    rm = re.search(r"resets?\s+([^\n|]+)", window, re.IGNORECASE)
    percent = int(pm.group(1)) if pm else None
    reset = rm.group(1).strip() if rm else None
    return percent, reset


def read_usage(cfg):
    """返回 (percent:int, reset_at:str|None);失败抛异常。"""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cfg["cdp_url"])
        try:
            page = None
            for ctx in browser.contexts:
                for pg in ctx.pages:
                    if cfg["claude_url_match"] in (pg.url or ""):
                        page = pg
                        break
                if page:
                    break
            if page is None:
                raise RuntimeError("找不到 Claude.ai 标签页(请确认调试 Chrome 已打开并登录)")

            page.bring_to_front()
            btn = page.query_selector(cfg["usage_button_selector"])
            if btn is None:
                raise RuntimeError("找不到用量按钮(检查 usage_button_selector)")

            # 用真实鼠标点击按钮中心打开面板(比 element.click 更可靠)。
            # 点击是开/关切换:若面板本就开着,首次点击会关掉它;故最多点两次,
            # 直到面板里出现「5-hour limit」为止,保证幂等、不受初始状态影响。
            box = btn.bounding_box()
            if not box:
                raise RuntimeError("用量按钮不可见,无法点击")
            cx = box["x"] + box["width"] / 2
            cy = box["y"] + box["height"] / 2
            panel_text = ""
            for _ in range(2):
                page.mouse.click(cx, cy)
                page.wait_for_timeout(1500)
                panel_text = page.inner_text("body")
                if cfg["five_hour_label"] in panel_text:
                    break

            percent, reset = parse_five_hour(panel_text, cfg)

            # 关闭面板,别在用户界面上留个弹窗
            try:
                page.keyboard.press("Escape")
            except Exception:
                pass

            # 兜底:面板没解析到就读按钮 aria-label 里的百分比
            if percent is None:
                aria = btn.get_attribute("aria-label") or ""
                m = re.search(r"(\d{1,3})\s*%", aria)
                if m:
                    percent = int(m.group(1))

            if percent is None:
                raise RuntimeError("未能解析 5-hour limit 百分比(检查 five_hour_label / 选择器)")
            return percent, reset
        finally:
            browser.close()  # 仅断开 CDP 连接,不关用户的 Chrome


def main():
    cfg = load_config()
    try:
        percent, reset_at = read_usage(cfg)
    except Exception as e:
        # fail-open:不改写 control.json,让其自然变陈旧
        _raw_log(cfg, f"read_usage 失败(保持原 control.json 不变): {e!r}")
        return 1

    state = "PAUSE" if percent > cfg["threshold"] else "RUN"
    try:
        write_control_atomic(cfg, state, percent, reset_at)
        _raw_log(cfg, f"ok: percent={percent} state={state} reset={reset_at}")
    except Exception as e:
        _raw_log(cfg, f"写 control.json 失败: {e!r}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
