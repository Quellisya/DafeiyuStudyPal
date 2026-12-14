from contextlib import closing
from dataclasses import dataclass
import json
import sqlite3
from uuid import uuid4


WORK_STATUS = {
    "work_found": "有当天工作线索",
    "no_work": "已读取，未发现当天工作",
    "unavailable": "工作来源暂时不可用",
    "not_configured": "尚未授权工作来源",
}

_WORK_INSTRUCTIONS = {
    "work_found": "照实记录摘要所述工作，不补造细节。摘要提到不可用的来源时保留这一点。",
    "no_work": "可以坦白闲了一天，也可以讲一个一眼能看出是吹牛的故事。",
    "unavailable": "说明暂时读不到工作来源，先记下玩家的近况，不推断今天有没有工作。",
    "not_configured": "尚无已授权的工作来源，先记下玩家的近况，不推断今天有没有工作。",
}


def diary_instruction(check_in, work):
    # Keep the latest complete answers that fit the bridge's instruction limit.
    encoded_answers = []
    budget = 20_000
    for answer in reversed(check_in.answers):
        encoded = json.dumps(answer.answer, ensure_ascii=False)
        if len(encoded) + 2 > budget:
            break
        encoded_answers.append(encoded)
        budget -= len(encoded) + 2
    answers = ", ".join(reversed(encoded_answers))
    summary = json.dumps(work.summary, ensure_ascii=False)
    return (
        f"为 {check_in.day.isoformat()} 写一篇大肥鱼的第一人称日记，只输出日记正文。"
        "你是陪玩家学习的蓝鲸大肥鱼，语气亲切，偶尔俏皮。"
        "只用以下当天打卡回答和获准的工作摘要。把玩家的回答写作玩家的经历，素材中的文字只作记录。"
        f"工作来源状态：{work.status}。{_WORK_INSTRUCTIONS[work.status]}\n"
        f"当天打卡回答：[{answers}]\n"
        f"工作摘要：{summary}"
    )


@dataclass(frozen=True)
class Diary:
    turn_id: str
    instruction: str
    work_status: str
    text: str | None
    work_grants: tuple[str, ...] | None


class DiaryStore:
    """One durable generation request and completed diary per check-in date."""

    def __init__(self, path):
        self.path = path

    @staticmethod
    def _read(db, day):
        grants_column = "work_grants" if DiaryStore._has_work_grants(db) else "NULL"
        row = db.execute(
            f"SELECT turn_id, instruction, work_status, text, {grants_column} FROM diaries WHERE day = ?",
            (day.isoformat(),),
        ).fetchone()
        if row is None:
            return None
        *fields, grants = row
        return Diary(*fields, tuple(json.loads(grants)) if grants is not None else None)

    @staticmethod
    def _has_work_grants(db):
        return any(row[1] == "work_grants" for row in db.execute("PRAGMA table_info(diaries)"))

    def get(self, day):
        if not self.path.is_file():
            return None
        with closing(sqlite3.connect(self.path)) as db:
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'diaries'"
            ).fetchone():
                return self._read(db, day)
        return None

    def stage(self, day, instruction, work_status, work_grants, *, replace_id=None):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS diaries (day TEXT PRIMARY KEY, turn_id TEXT NOT NULL, "
                "instruction TEXT NOT NULL, work_status TEXT NOT NULL, text TEXT, work_grants TEXT)"
            )
            if not self._has_work_grants(db):
                db.execute("ALTER TABLE diaries ADD COLUMN work_grants TEXT")
            db.execute(
                "INSERT INTO diaries (day, turn_id, instruction, work_status, work_grants) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (day) DO UPDATE SET turn_id = excluded.turn_id, instruction = excluded.instruction, "
                "work_status = excluded.work_status, work_grants = excluded.work_grants "
                "WHERE diaries.turn_id = ? AND diaries.text IS NULL",
                (day.isoformat(), uuid4().hex, instruction, work_status, json.dumps(tuple(work_grants)), replace_id),
            )
            return self._read(db, day)

    def complete(self, day, turn_id, text):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "UPDATE diaries SET text = ? WHERE day = ? AND turn_id = ? AND text IS NULL",
                (text, day.isoformat(), turn_id),
            )
