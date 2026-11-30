"""本地偏好持久化。

只存"启动器自己"的偏好（客户端路径、手动指定的代理、附加参数），
不触碰 Antigravity 自身的任何配置，也不写注册表。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

APP_DIR_NAME = "AntigravityLauncher"

DEFAULTS: dict[str, Any] = {
    "client_path": None,           # 手动指定的 Antigravity.exe
    "cli_path": None,              # 手动指定的 agy 可执行文件
    "proxy_url": None,             # 手动指定的代理，如 http://127.0.0.1:7890
    "work_dir": None,              # 打开终端/CLI 时的默认工作目录
    "extra_args": [],              # 透传给客户端的额外参数
    "inherit_shortcut_args": True, # 自动沿用 Windows 快捷方式里的启动参数
    "verify_attempts": 2,          # 每个 (协议, 目标) 的重试次数
    "verify_timeout": 6.0,         # 单次握手超时（秒）
    "preflight_check": True,       # 启动前是否执行 Google 真实可达性校验
    "launched_desktop": None,      # 由本启动器拉起的桌面端记录 {pid, created, exe}
}


def config_dir() -> Path:
    base = os.environ.get("APPDATA")
    root = Path(base) if base else Path.home() / ".config"
    d = root / APP_DIR_NAME
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return d


def config_path() -> Path:
    return config_dir() / "config.json"


def normalize_extra_args(raw: Any) -> list[str]:
    """将配置中的 extra_args 统一规范为参数列表（同时兼容 list[str] 与命令行字符串）。"""
    if raw is None:
        return []
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        tokens: list[str] = []
        buf: list[str] = []
        quote: str | None = None
        has_token = False
        for ch in text:
            if quote is not None:
                if ch == quote:
                    quote = None
                else:
                    buf.append(ch)
            elif ch in ('"', "'"):
                quote = ch
                has_token = True
            elif ch.isspace():
                if has_token or buf:
                    tok = "".join(buf).strip()
                    if tok:
                        tokens.append(tok)
                    buf.clear()
                    has_token = False
            else:
                buf.append(ch)
                has_token = True
        if has_token or buf:
            tok = "".join(buf).strip()
            if tok:
                tokens.append(tok)
        return tokens
    if isinstance(raw, (list, tuple)):
        return [str(item).strip() for item in raw if str(item).strip()]
    return []


_PROXY_FLAG_NAMES = frozenset({"--proxy-server", "--proxy-pac-url", "--proxy-bypass-list"})
_PROXY_FLAG_PREFIXES = ("--proxy-server=", "--proxy-pac-url=", "--proxy-bypass-list=")


def merge_extra_args(
    inherited: list[str] | None,
    manual: list[str] | None,
) -> list[str]:
    """合并快捷方式沿用参数与手动配置参数：过滤冲突代理参数，手动项优先，保序去重。"""
    filtered_inherited: list[str] = []
    inh_items = [str(a).strip() for a in (inherited or []) if str(a).strip()]
    idx = 0
    while idx < len(inh_items):
        tok = inh_items[idx]
        low = tok.lower()
        if low == "--no-proxy-server" or low.startswith(_PROXY_FLAG_PREFIXES):
            idx += 1
            continue
        if low in _PROXY_FLAG_NAMES:
            idx += 1
            if idx < len(inh_items) and not inh_items[idx].startswith("-"):
                idx += 1
            continue
        filtered_inherited.append(tok)
        idx += 1

    man_items = [str(a).strip() for a in (manual or []) if str(a).strip()]
    manual_eq_keys = {
        tok.split("=", 1)[0].lower()
        for tok in man_items
        if tok.startswith("--") and "=" in tok
    }

    merged: list[str] = []
    seen: set[str] = set()
    for tok in filtered_inherited:
        if tok.startswith("--") and "=" in tok:
            if tok.split("=", 1)[0].lower() in manual_eq_keys:
                continue
        if tok not in seen:
            seen.add(tok)
            merged.append(tok)

    for tok in man_items:
        if tok not in seen:
            seen.add(tok)
            merged.append(tok)
    return merged


def load() -> dict[str, Any]:
    data = dict(DEFAULTS)
    data["extra_args"] = list(DEFAULTS["extra_args"])
    p = config_path()
    try:
        with p.open("r", encoding="utf-8") as fh:
            stored = json.load(fh)
        if isinstance(stored, dict):
            for k, v in stored.items():
                if k in DEFAULTS or k.startswith("_"):
                    data[k] = v
    except (OSError, ValueError):
        pass
    data["extra_args"] = normalize_extra_args(data.get("extra_args"))
    return data


def save(data: dict[str, Any]) -> None:
    payload = {k: v for k, v in data.items() if not k.startswith("_")}
    try:
        p = config_path()
        tmp = p.with_suffix(".json.tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
    except OSError:
        pass
