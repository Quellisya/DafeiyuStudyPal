import json
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import NAMESPACE_URL, uuid4, uuid5

from .claude_history import CLAUDE_PROJECTS, collect_activity


_SOURCE_FORMATS = {".md", ".txt", ".log", ".json", ".jsonl"}
_MAX_SOURCE_BYTES = 2 * 1024 * 1024
_MAX_SUMMARY_TOPICS = 6
_DATE_LINE = re.compile(r"^(?:#{1,6}\s+|[-*+]\s+)?\[?(\d{4}-\d{2}-\d{2})\]?(?=$|[\s:：])\s*[:：]?\s*(.*)")
_ACTIONS = {
    "修复": r"修复|纠正|fix(?:ed)?\b",
    "实现": r"实现|添加|新增|implement(?:ed)?\b|add(?:ed)?\b",
    "测试": r"测试|验证|test(?:ed)?\b|verif(?:y|ied)\b",
    "更新": r"更新|修改|改进|update(?:d)?\b|improve(?:d)?\b",
    "审查": r"审查|评审|review(?:ed)?\b",
    "完成": r"完成|整理|finish(?:ed)?\b|complete(?:d)?\b",
}
_PRIVATE_TOPIC = re.compile(r"密码|令牌|密钥|凭证|secret|token|credential|password|api[ _-]?key|[A-Za-z0-9]{24}", re.I)
_TASK_STATUS = {"pending": "待办", "in_progress": "进行中", "completed": "已完成"}
_TOPIC_CHARACTERS = re.compile(r"[\w -]{1,48}")


@dataclass(frozen=True)
class WorkDaySummary:
    """Diary input for one local date, containing no source path or full entry."""

    status: str
    summary: str = ""


@dataclass(frozen=True)
class WorkEntry:
    text: str
    topic: str


@dataclass(frozen=True)
class WorkAuthorization:
    project: Path | None
    grants: dict[Path, str]
    unavailable: bool = False

    @property
    def active(self):
        return {
            path: grant for path, grant in self.grants.items()
            if path == CLAUDE_PROJECTS or self.project is None or path.is_relative_to(self.project)
        }

    def day_summary(self, day):
        if self.unavailable:
            return WorkDaySummary("unavailable")
        sources = self.active
        if not sources:
            return WorkDaySummary("not_configured")
        entries = []
        unavailable = 0
        for source in sources:
            if source == CLAUDE_PROJECTS:
                history = claude_summary(day)
                if history.summary:
                    entries.append(WorkEntry(history.summary, history.summary))
                unavailable += history.status == "unavailable"
                continue
            day_entries = _read_approved(source, day)
            if day_entries is None:
                unavailable += 1
            else:
                entries.extend(day_entries)
        if len(sources) == 1 and CLAUDE_PROJECTS in sources:
            return history
        return summarize(entries, unavailable)


class WorkSources:
    def __init__(self, config=None):
        data_dir = Path(os.environ.get("LOCALAPPDATA") or Path.home())
        self.config = Path(config) if config is not None else data_dir / "DafeiyuStudyPal" / "work-sources.json"

    def preview(self, path, day):
        if not path.is_absolute() or path.suffix.lower() not in _SOURCE_FORMATS:
            raise ValueError("请选择一个工作日志文件（.md、.txt、.log、.json、.jsonl）。")
        source = path.resolve(strict=True)
        with self.locked():
            self._check_project(source, self._settings().project)
            return source, _entries(source, day)

    def project(self):
        with self.locked():
            return self._settings().project

    def select_project(self, path):
        project = path.resolve(strict=True)
        if not path.is_absolute() or not project.is_dir():
            raise ValueError("请选择 Claude 项目目录。")
        with self.locked():
            self._save(replace(self._settings(), project=project))

    @contextmanager
    def locked(self):
        # A separate database keeps the interprocess lock stable across JSON replacements.
        self.config.parent.mkdir(parents=True, exist_ok=True)
        lock = self.config.with_name(f"{self.config.name}.lock")
        with closing(sqlite3.connect(lock)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield

    def _settings(self):
        try:
            raw = json.loads(self.config.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return WorkAuthorization(None, {})
        if isinstance(raw, list) and all(_absolute_path(item) for item in raw):
            return WorkAuthorization(None, {
                Path(item): uuid5(NAMESPACE_URL, Path(item).as_uri()).hex for item in raw
            })
        if not isinstance(raw, dict) or raw.get("version") != 1:
            raise ValueError("无法读取工作来源设置。")
        project = raw.get("project")
        grants = raw.get("grants")
        if (project is not None and not _absolute_path(project)) or not isinstance(grants, dict) or not all(
            _absolute_path(path) and isinstance(grant, str) and grant for path, grant in grants.items()
        ):
            raise ValueError("无法读取工作来源设置。")
        return WorkAuthorization(Path(project) if project else None, {Path(path): grant for path, grant in grants.items()})

    @staticmethod
    def _check_project(source, project):
        if project is not None and not source.is_relative_to(project):
            raise ValueError("请选择当前 Claude 项目目录内的工作文件。")

    def authorization(self):
        try:
            return self._settings()
        except (OSError, ValueError):
            return WorkAuthorization(None, {}, unavailable=True)

    def authorize(self, source):
        with self.locked():
            settings = self._settings()
            self._check_project(source, settings.project)
            _check_source(source)
            if source not in settings.grants:
                project = source.parent if settings.grants.keys() <= {CLAUDE_PROJECTS} and settings.project is None else settings.project
                self._save(WorkAuthorization(project, {**settings.grants, source: uuid4().hex}))

    def authorize_claude(self):
        if CLAUDE_PROJECTS.resolve(strict=True) != CLAUDE_PROJECTS or not CLAUDE_PROJECTS.is_dir():
            raise OSError("找不到 Claude 对话目录。")
        with self.locked():
            settings = self._settings()
            if CLAUDE_PROJECTS not in settings.grants:
                self._save(replace(settings, grants={**settings.grants, CLAUDE_PROJECTS: uuid4().hex}))

    def revoke(self, source):
        with self.locked():
            settings = self._settings()
            if source in settings.grants:
                del settings.grants[source]
                self._save(settings)

    def source_statuses(self, day):
        with self.locked():
            settings = self._settings()
            active = settings.active
            for source in settings.grants:
                if source == CLAUDE_PROJECTS:
                    yield source, "claude_auto" if source.is_dir() else "unavailable"
                    continue
                if source not in active:
                    yield source, "outside_project"
                    continue
                entries = _read_approved(source, day)
                yield source, summarize(entries or (), unavailable=int(entries is None)).status

    def day_summary(self, day):
        try:
            with self.locked():
                return self.authorization().day_summary(day)
        except (OSError, sqlite3.Error):
            return WorkDaySummary("unavailable")

    def _save(self, settings):
        pending = None
        try:
            with NamedTemporaryFile(dir=self.config.parent, mode="w", encoding="utf-8", delete=False) as output:
                pending = Path(output.name)
                json.dump({
                    "version": 1,
                    "project": str(settings.project) if settings.project else None,
                    "grants": {str(path): grant for path, grant in settings.grants.items()},
                }, output, ensure_ascii=False)
            pending.replace(self.config)
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)


def _absolute_path(value):
    return isinstance(value, str) and Path(value).is_absolute()


def claude_summary(day):
    try:
        if CLAUDE_PROJECTS.resolve(strict=True) != CLAUDE_PROJECTS:
            return WorkDaySummary("unavailable")
        sessions, tools, unreadable = collect_activity(CLAUDE_PROJECTS, day)
    except (OSError, RuntimeError):
        return WorkDaySummary("unavailable")
    if not sessions:
        return WorkDaySummary("unavailable" if unreadable else "no_work")
    summary = f"Claude 当天有 {sessions} 个活跃会话。"
    if tools:
        summary += "操作包括" + "、".join(f"{topic} {count} 次" for topic, count in tools.most_common()) + "。"
    if unreadable:
        summary += f"另有 {unreadable} 处记录暂时无法读取。"
    return WorkDaySummary("work_found", summary)


def _check_source(source):
    if source.suffix.lower() not in _SOURCE_FORMATS or source.resolve(strict=True) != source or not source.is_file():
        raise OSError("工作来源暂时不可用。")


def _read_approved(source, day):
    try:
        return _entries(source, day)
    except (OSError, ValueError):
        return None


def _entries(source, day):
    _check_source(source)
    with source.open("rb") as stream:
        data = stream.read(_MAX_SOURCE_BYTES + 1)
    if len(data) > _MAX_SOURCE_BYTES:
        raise ValueError("工作来源超过 2 MiB。")
    text = data.decode("utf-8-sig")
    suffix = source.suffix.lower()
    if suffix in {".json", ".jsonl"}:
        return list(_task_entries(text, day, suffix))
    return list(_log_entries(text, day))


def _log_entries(text, day):
    current = None
    fence = None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith(("~~~", "```")):
            marker = line[:3]
            if fence is None:
                fence = marker
            elif fence == marker:
                fence = None
            continue
        if not line or fence:
            continue
        match = _DATE_LINE.match(line)
        if match:
            current, line = match.groups()
        if current == day.isoformat() and line and not line.startswith("#"):
            yield WorkEntry(line, _log_topic(line))


def _task_entries(text, day, suffix):
    if suffix == ".jsonl":
        records = (json.loads(line) for line in text.splitlines() if line.strip())
    else:
        records = json.loads(text)
        if isinstance(records, dict):
            records = records.get("tasks", [records])
        if not isinstance(records, list):
            raise ValueError("任务文件需要包含任务对象或任务列表。")
    for record in records:
        if not isinstance(record, dict) or _task_day(record) != day:
            continue
        title = record.get("subject") or record.get("title")
        if not isinstance(title, str) or not title.strip():
            continue
        description = record.get("description")
        preview = f"{title}\n{description}" if isinstance(description, str) and description else title
        topic = _log_topic(title)
        if not topic and (label := _safe_topic(title)):
            topic = f"任务「{label}」"
        status = record.get("status")
        state = _TASK_STATUS.get(status) if isinstance(status, str) else None
        if state:
            topic = f"{state}：{topic}" if topic else f"{state}任务"
        yield WorkEntry(preview, topic)


def _task_day(task):
    for key in ("date", "updated_at", "updatedAt", "timestamp", "created_at", "createdAt"):
        value = task.get(key)
        if not isinstance(value, str):
            continue
        try:
            if len(value) == 10:
                return date.fromisoformat(value)
            timestamp = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
            return timestamp.astimezone().date() if timestamp.tzinfo is not None else timestamp.date()
        except (ValueError, OverflowError):
            continue
    return None


def _safe_topic(text):
    topic = re.split(r"[,，；;。!?！？]", text, maxsplit=1)[0].strip()
    if _TOPIC_CHARACTERS.fullmatch(topic) and not _PRIVATE_TOPIC.search(topic):
        return topic
    return ""


def _log_topic(line):
    line = re.sub(r"^(?:[-*+]\s+)?(?:\[[ xX]\]\s+)?", "", line)
    for action, pattern in _ACTIONS.items():
        match = re.match(pattern, line, flags=re.I)
        if match:
            topic = _safe_topic(line[match.end():].lstrip(" :：-"))
            return f"{action}「{topic}」" if topic else action
    return ""


def summarize(entries, unavailable=0):
    if not entries:
        return WorkDaySummary("unavailable" if unavailable else "no_work")
    topics = list(dict.fromkeys(entry.topic for entry in entries if entry.topic))
    summary = f"当天记录了 {len(entries)} 条工作线索。"
    if topics:
        summary += "包括" + "、".join(topics[:_MAX_SUMMARY_TOPICS]) + "。"
    if unavailable:
        summary += f"另有 {unavailable} 个工作来源暂时不可用。"
    return WorkDaySummary("work_found", summary)
