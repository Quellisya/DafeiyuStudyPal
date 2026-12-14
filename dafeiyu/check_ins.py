from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import date
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from .lingchat import BridgeLine


@dataclass(frozen=True)
class CheckInTurn:
    turn_id: str
    instruction: str
    text: str | None = None
    lines: tuple[BridgeLine, ...] = ()
    complete: bool = False


@dataclass(frozen=True)
class CheckInAnswer:
    question: str
    answer: str


@dataclass(frozen=True)
class CheckIn:
    day: date
    finished: bool
    turns: tuple[CheckInTurn, ...]

    @property
    def answers(self):
        return tuple(
            CheckInAnswer(" ".join(line.text for line in question.lines), response.text)
            for question, response in zip(self.turns, self.turns[1:])
            if response.text is not None
        )

    @property
    def pending(self):
        if not self.finished and not self.turns[-1].complete:
            return self.turns[-1]
        return None


class CheckInStore:
    """Local check-in records keyed by Windows calendar date."""

    def __init__(self, path=None):
        data_dir = Path(os.environ.get("LOCALAPPDATA") or Path.home())
        self.path = Path(path) if path is not None else data_dir / "DafeiyuStudyPal" / "check-ins.sqlite3"

    @contextmanager
    def _connection(self, *, write=False):
        if write:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        elif not self.path.is_file():
            yield None
            return
        db = sqlite3.connect(self.path)
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                    db.execute(
                        "CREATE TABLE IF NOT EXISTS check_ins "
                        "(day TEXT PRIMARY KEY, finished INTEGER NOT NULL, turns TEXT NOT NULL)"
                    )
                elif db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'check_ins'"
                ).fetchone() is None:
                    yield None
                    return
                yield db
        finally:
            db.close()

    @staticmethod
    def _decode(row):
        if row is None:
            return None
        day, finished, encoded_turns = row
        turns = []
        for data in json.loads(encoded_turns):
            data["lines"] = tuple(BridgeLine(**line) for line in data["lines"])
            turns.append(CheckInTurn(**data))
        return CheckIn(date.fromisoformat(day), bool(finished), tuple(turns))

    def _get(self, db, day):
        return self._decode(db.execute(
            "SELECT day, finished, turns FROM check_ins WHERE day = ?", (day.isoformat(),)
        ).fetchone())

    def get(self, day):
        with self._connection() as db:
            return self._get(db, day) if db is not None else None

    def before(self, day):
        with self._connection() as db:
            if db is None:
                return ()
            return tuple(self._decode(row) for row in db.execute(
                "SELECT day, finished, turns FROM check_ins WHERE day < ? ORDER BY day DESC",
                (day.isoformat(),),
            ))

    def days_between(self, first, last):
        with self._connection() as db:
            if db is None:
                return set()
            records = db.execute(
                "SELECT day FROM check_ins WHERE day BETWEEN ? AND ?",
                (first.isoformat(), last.isoformat()),
            )
            return {date.fromisoformat(day) for (day,) in records}

    def _save(self, db, record):
        db.execute(
            "INSERT INTO check_ins (day, finished, turns) VALUES (?, ?, ?) "
            "ON CONFLICT (day) DO UPDATE SET finished = excluded.finished, turns = excluded.turns",
            (record.day.isoformat(), record.finished,
             json.dumps([asdict(turn) for turn in record.turns], ensure_ascii=False)),
        )

    def start(self, day, instruction):
        with self._connection(write=True) as db:
            record = self._get(db, day)
            if record is None:
                record = CheckIn(day, False, (CheckInTurn(uuid4().hex, instruction),))
                self._save(db, record)
            return record

    def add_answer(self, day, text, instruction):
        with self._connection(write=True) as db:
            record = self._get(db, day)
            if record is None or record.finished or record.pending:
                return None
            turn = CheckInTurn(uuid4().hex, instruction, text=text)
            self._save(db, replace(record, turns=(*record.turns, turn)))
            return turn

    def finish(self, day):
        with self._connection(write=True) as db:
            record = self._get(db, day)
            if record is None or record.finished:
                return False
            self._save(db, replace(record, finished=True))
            return True

    def save_snapshot(self, day, snapshot):
        with self._connection(write=True) as db:
            record = self._get(db, day)
            if record is None or record.pending is None or record.pending.turn_id != snapshot.turn_id:
                return record
            pending = record.pending
            lines = {line.index: line for line in pending.lines}
            lines.update((line.index, line) for line in snapshot.lines)
            turn = replace(pending, lines=tuple(lines[index] for index in sorted(lines)),
                           complete=snapshot.state == "complete" and snapshot.finished)
            if turn != pending:
                record = replace(record, turns=(*record.turns[:-1], turn))
                self._save(db, record)
            return record
