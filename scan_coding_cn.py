"""Read per-request usage recorded in Qoder CN project transcripts."""

import json
import math
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path


CREDITS_DB = (Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
              / "com.qodercn.app.stable" / "main.sqlite")


def _qoder_event(record):
    if not isinstance(record, dict):
        return None
    if record.get("type") == "assistant":
        message = record.get("message")
        if not isinstance(message, dict) or message.get("role") != "assistant":
            return None
        usage = message.get("usage")
        if not isinstance(usage, dict):
            return None
        request_id = usage.get("request_id")
        model = message.get("model")
    elif record.get("type") == "system" and record.get("subtype") == "compact_boundary":
        request_ids = record.get("modelRequestIds")
        # A compaction can cover several model requests with one aggregate.
        if not isinstance(request_ids, list) or len(request_ids) != 1:
            return None
        request_id = request_ids[0]
        usage = record.get("compactUsage")
        model = None
    else:
        return None
    if not isinstance(usage, dict) or not isinstance(request_id, str) or not request_id.strip():
        return None
    prompt = usage.get("input_tokens")
    output = usage.get("output_tokens")
    read = usage.get("cache_read_input_tokens", 0)
    write = usage.get("cache_creation_input_tokens", 0)
    if any(type(n) is not int or not 0 <= n < 2**32 for n in (prompt, output, read, write)):
        return None
    cached = read + write
    if prompt == output == cached == 0:
        return None
    fresh = prompt
    if record["type"] == "system":
        # CN compaction's raw input is the whole prompt, including cached input.
        fresh = prompt - cached
    elif cached:
        # Regular assistant transcripts can use SDK-specific counting schemes.
        # Only an explicit total distinguishes inclusive from exclusive input.
        total = usage.get("total_tokens")
        if type(total) is not int:
            return None
        if total == prompt + output:
            fresh = prompt - cached
        elif total != prompt + cached + output:
            return None
    if fresh < 0:
        return None
    try:
        stamp = datetime.fromisoformat(record["timestamp"])
        if stamp.tzinfo is None:
            return None
        timestamp = int(stamp.timestamp())
    except (KeyError, TypeError, ValueError, OSError, OverflowError):
        return None
    model = model if isinstance(model, str) and model.strip() else "unknown"
    return dict(id=request_id.strip(), timestamp=timestamp, model=model, input=fresh,
                output=output, cache_read=read, cache_write=write)


def scan_qoder(root: Path):
    """Scan the project's local JSONL sessions, excluding work files and runtime summaries."""
    for path in sorted(Path(root).glob("*/*.jsonl")):
        try:
            with path.open("rb") as stream:
                for raw in stream:
                    if not raw.endswith(b"\n"):
                        break  # An active session can still be appending this line.
                    if b'"usage"' not in raw and b'"compactUsage"' not in raw:
                        continue
                    try:
                        event = _qoder_event(json.loads(raw))
                    except (UnicodeError, ValueError):
                        continue
                    if event is not None:
                        yield event
        except FileNotFoundError:
            continue


def _credit_record(record, fallback_session):
    if not isinstance(record, dict) or record.get("type") != "assistant":
        return None
    message = record.get("message")
    usage = message.get("usage") if isinstance(message, dict) else None
    if not isinstance(usage, dict):
        return None
    request_id, credits = usage.get("request_id"), usage.get("credits")
    if not isinstance(request_id, str) or not request_id.strip():
        return None
    try:
        value = float(credits)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    session = record.get("sessionId")
    if not isinstance(session, str) or not session.strip():
        session = fallback_session
    return request_id.strip(), session, value


def _transcript_credits(root):
    """Sum per-request credits from project transcripts, deduplicated by request ID."""
    sessions = {}
    seen = set()
    for path in sorted(Path(root).glob("*/*.jsonl")):
        try:
            with path.open("rb") as stream:
                for raw in stream:
                    if not raw.endswith(b"\n") or b'"credits"' not in raw:
                        continue
                    try:
                        event = _credit_record(json.loads(raw), path.stem)
                    except (UnicodeError, ValueError):
                        continue
                    if event is None or event[0] in seen:
                        continue
                    seen.add(event[0])
                    sessions[event[1]] = sessions.get(event[1], 0.0) + event[2]
        except FileNotFoundError:
            continue
    return sessions


def _desktop_credits(db_path):
    """Sum per-turn credits from Qoder CN's desktop message database."""
    path = Path(db_path)
    if not path.is_file():
        return {}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True,
                                     timeout=1)) as db:
            rows = db.execute(
                "SELECT session_id, SUM(turn_credits) FROM chat_session_messages "
                "WHERE turn_credits > 0 GROUP BY session_id").fetchall()
    except sqlite3.Error:
        return {}
    sessions = {}
    for session, credits in rows:
        if not isinstance(session, str) or not session.strip():
            continue
        try:
            value = float(credits)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(value) and value > 0:
            sessions[session] = value
    return sessions


def scan_qoder_credits(root: Path, db_path=None):
    """Summarize local Qoder CN credits without importing them into CC.

    A session can exist in both the project transcript and the desktop message
    database. Use the larger total so retries are not counted twice.
    """
    sessions = _desktop_credits(db_path or CREDITS_DB)
    for session, credits in _transcript_credits(root).items():
        sessions[session] = max(sessions.get(session, 0.0), credits)
    return dict(credits=round(sum(sessions.values()), 2), sessions=len(sessions),
                kind="used", note="本机已记录的消耗积分（项目会话 + 桌面消息库）")
