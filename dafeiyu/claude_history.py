from collections import Counter
from datetime import datetime, timedelta
from functools import lru_cache
import json
import os
from pathlib import Path
import re


CLAUDE_PROJECTS = Path.home() / ".claude" / "projects"
_TOOLS = {
    "Read": "查阅文件", "Glob": "搜索项目", "Grep": "搜索项目",
    "Edit": "编辑文件", "MultiEdit": "编辑文件", "Write": "写入文件",
    "NotebookEdit": "编辑文件", "Bash": "运行命令", "PowerShell": "运行命令",
    "TaskCreate": "创建任务", "TaskUpdate": "更新任务", "TodoWrite": "整理待办",
    "WebFetch": "查阅网页", "WebSearch": "查阅网页", "Agent": "协作任务", "Task": "协作任务",
}
_COMMANDS = {
    "运行测试": re.compile(r"\b(pytest|unittest|cargo test|npm test|vitest|jest|go test)\b", re.I),
    "构建项目": re.compile(r"\b(cargo build|npm run build|cmake --build|dotnet build|tsc)\b", re.I),
    "检查代码变更": re.compile(r"\bgit\s+(status|diff|log|show)\b", re.I),
    "提交代码": re.compile(r"\bgit\s+commit\b", re.I),
}


def _tool_topic(block):
    name = block.get("name")
    if name in ("Bash", "PowerShell"):
        payload = block.get("input")
        command = payload.get("command") if isinstance(payload, dict) else None
        if isinstance(command, str):
            for label, pattern in _COMMANDS.items():
                if pattern.search(command[:4096]):
                    return label
    return _TOOLS.get(name, "使用工具") if isinstance(name, str) else "使用工具"


def _local_day(timestamp):
    if not isinstance(timestamp, str):
        return None
    try:
        value = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        return value.astimezone().date() if value.tzinfo else value.date()
    except (ValueError, OverflowError):
        return None


@lru_cache(maxsize=256)
def _activity(path, day, _modified_ns, _size):
    nearby = tuple((day + timedelta(days=offset)).isoformat().encode() for offset in (-1, 0, 1))
    sessions, tools, seen = set(), Counter(), set()
    with path.open("rb") as stream:
        for line in stream:
            if b'"timestamp"' not in line or not any(value in line for value in nearby):
                continue
            try:
                record = json.loads(line)
            except (ValueError, UnicodeError, RecursionError):
                continue
            if not isinstance(record, dict) or _local_day(record.get("timestamp")) != day:
                continue
            kind = record.get("type")
            message = record.get("message")
            if record.get("isMeta") or kind not in ("user", "assistant") or not isinstance(message, dict):
                continue
            content = message.get("content")
            session = record.get("sessionId")
            sessions.add(session if isinstance(session, str) and session else path)
            if kind != "assistant" or not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict) or block.get("type") != "tool_use":
                    continue
                tool_id = block.get("id")
                if isinstance(tool_id, str):
                    if tool_id in seen:
                        continue
                    seen.add(tool_id)
                tools[_tool_topic(block)] += 1
    return sessions, tools


def collect_activity(root, day):
    """Return a local-date aggregate without exposing transcript contents."""
    if not root.is_dir():
        raise OSError("Claude 对话目录不可用。")
    sessions, tools = set(), Counter()
    unreadable = 0

    def on_error(_error):
        nonlocal unreadable
        unreadable += 1

    for directory, folders, filenames in os.walk(root, onerror=on_error):
        parent = Path(directory)
        for name in folders[:]:
            try:
                child = parent / name
                if child.resolve(strict=True) == child:
                    continue
            except (OSError, RuntimeError):
                on_error(None)
            folders.remove(name)
        for name in filenames:
            path = parent / name
            if path.suffix.lower() != ".jsonl":
                continue
            try:
                if path.resolve(strict=True) != path or not path.is_file():
                    continue
                stat = path.stat()
                file_sessions, file_tools = _activity(path, day, stat.st_mtime_ns, stat.st_size)
            except (OSError, RuntimeError):
                on_error(None)
                continue
            sessions.update(file_sessions)
            tools.update(file_tools)
    return len(sessions), tools, unreadable
