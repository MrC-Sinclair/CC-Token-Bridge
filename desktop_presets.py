"""Built-in Windows application sources for the local usage assistant."""

import os
from pathlib import Path
from scan_agents_cn import scan_marvis
from scan_office_cn import scan_qianwen
from scan_coding_cn import scan_qoder, scan_qoder_credits
from scan_trae_cn import read_trae_usage_csv, scan_trae_credits


HOME = Path.home()
ROAMING = Path(os.environ.get("APPDATA") or HOME / "AppData" / "Roaming")

# Each source can only sync when backed by an adapter or an explicitly chosen script.
DESKTOP_APPS = {
    "trae-cn": ("TRAE CN", ROAMING / "Trae CN" / "logs", "可导入官网导出的 usage_*.csv 用量明细，显示已消耗积分和预估 Token；未导入时显示本机日志里的剩余积分。两者都不写入 CC。"),
    "marvis": ("Marvis", HOME / ".marvis" / "database", "读取本机 Marvis 用量记录。"),
    "doubao": ("豆包", Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData" / "Local") / "Doubao" / "User Data", "本机日志、任务轨迹和设置中没有可核对的积分或 Token 记录。可在豆包「设置 → 订阅与额度管理」查看额度。"),
    "qianwen-office": ("千问办公", HOME / ".qwenworkcn" / "logs", "本机调用记录中的 Token 字段为 0，也没有积分记录。企业自有模型的用量可在对应服务商查看。"),
    "qoder-cn": ("Qoder CN", HOME / ".qoder-cn" / "projects", "只把带明确 Token 数的调用写入 CC。普通聊天的积分在本工具列表中单独显示，可按换算系数预估 Token，不会写入 CC。"),
}

ADAPTERS = {"marvis": scan_marvis, "qianwen-office": scan_qianwen, "qoder-cn": scan_qoder}
CREDIT_ADAPTERS = {"qoder-cn": scan_qoder_credits}

# Presets the helper does not offer.
REMOVED_PRESETS = frozenset({"zcode"})


def desktop_sources():
    return [dict(id=key, preset=key, kind="desktop", name=name, app_type=name,
                 root=str(root), script="") for key, (name, root, _) in DESKTOP_APPS.items()]


def can_sync(source):
    return (source["kind"] != "desktop" or bool(source.get("script"))
            or source["preset"] in ADAPTERS)


def credit_usage(source):
    """Return local-only credit totals for presets that record credits, not tokens."""
    if source.get("kind") != "desktop" or source.get("script"):
        return None
    root = Path(source["root"]).expanduser()
    if source.get("preset") == "trae-cn":
        return scan_trae_credits(root, source.get("usage_csv"))
    scanner = CREDIT_ADAPTERS.get(source.get("preset"))
    return scanner(root) if scanner else None


def can_import_usage(source):
    """Whether this preset accepts an official usage-detail CSV export."""
    return (source.get("kind") == "desktop" and source.get("preset") == "trae-cn"
            and not source.get("script"))


def read_usage_csv(source, path):
    if not can_import_usage(source):
        raise ValueError("这个应用暂不支持导入用量明细。")
    return read_trae_usage_csv(path)


def source_note(source):
    if source["kind"] == "codebuddy":
        return "在 CC 的「用量统计 → CodeBuddy」中，选「全部」日期查看热力图。只有逐次明细会出现在请求日志中。"
    if source["kind"] == "desktop" and not source.get("script"):
        return DESKTOP_APPS[source["preset"]][2]
    return ""
