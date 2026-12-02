"""Read TRAE CN credit usage from official CSV exports or local logs."""

import csv
import json
import math
import re
from datetime import datetime
from pathlib import Path


_LINE = re.compile(
    r"^(?P<stamp>\S+) \[info\] \[ICubeUsageService\] "
    r"credits mutation refresh completed (?P<body>\{.*\})\s*$"
)
_TIME_FORMATS = ("%Y/%m/%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M")


def _number(text):
    value = float(str(text).replace(",", "").strip())
    if not math.isfinite(value) or value < 0:
        raise ValueError("积分消耗应为非负数字。")
    return value


def _time(text):
    text = str(text).strip()
    for pattern in _TIME_FORMATS:
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    return None


def read_trae_usage_csv(path):
    """Read the official usage_*.csv export into a local-only credit summary."""
    total, records, models, days = 0.0, 0, set(), []
    with Path(path).open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"时间", "积分消耗", "模型名称"} <= set(reader.fieldnames or ()):
            raise ValueError("CSV 缺少「时间」「积分消耗」或「模型名称」列。")
        for row in reader:
            try:
                credits = _number(row.get("积分消耗"))
            except (TypeError, ValueError, OverflowError):
                continue
            if credits <= 0:
                continue
            total += credits
            records += 1
            when = _time(row.get("时间"))
            if when is not None:
                days.append(when.date())
            model = str(row.get("模型名称") or "").strip()
            if model:
                models.add(model)
    if records == 0:
        raise ValueError("CSV 中没有可用的积分消耗记录。")
    return dict(credits=round(total, 2), sessions=0, records=records,
                kind="used", note="TRAE 官方用量明细（CSV）：已消耗积分",
                first_day=min(days).isoformat() if days else None,
                last_day=max(days).isoformat() if days else None,
                models=len(models))


def _balances(path):
    try:
        with path.open("r", encoding="utf-8", errors="replace") as stream:
            for line in stream:
                match = _LINE.match(line.strip())
                if not match:
                    continue
                try:
                    stamp = datetime.fromisoformat(match.group("stamp"))
                    if stamp.tzinfo is None:
                        continue
                    remaining = float(json.loads(match.group("body")).get("remaining"))
                except (AttributeError, ValueError, TypeError, OverflowError):
                    continue
                if math.isfinite(remaining) and remaining >= 0:
                    yield stamp.timestamp(), remaining
    except FileNotFoundError:
        return


def _latest_balance(root):
    latest = None
    for path in sorted(Path(root).glob("*/window*/renderer.log")):
        for stamp, remaining in _balances(path):
            if latest is None or stamp >= latest[0]:
                latest = (stamp, remaining)
    return latest[1] if latest is not None else None


def scan_trae_credits(root: Path, usage_csv=None):
    """Prefer the official usage CSV; fall back to the last logged balance."""
    balance = _latest_balance(root)
    if usage_csv:
        path = Path(usage_csv).expanduser()
        if path.is_file():
            try:
                usage = read_trae_usage_csv(path)
            except (OSError, UnicodeError, ValueError):
                usage = None
            if usage is not None:
                if balance is not None:
                    usage["remaining"] = round(balance, 2)
                return usage
    if balance is None:
        return None
    return dict(credits=round(balance, 2), sessions=0, kind="remaining",
                note="本机日志中最近一次记录的剩余积分（不是已消耗）")
