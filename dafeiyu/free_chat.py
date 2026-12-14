from contextlib import contextmanager
from dataclasses import asdict, dataclass
import json
import sqlite3
from uuid import uuid4

from .lingchat import BridgeLine


@dataclass(frozen=True)
class FreeChatTurn:
    turn_id: str
    text: str
    lines: tuple[BridgeLine, ...]
    complete: bool


class FreeChatStore:
    """The local transcript for free chat, independent of daily check-in records."""

    def __init__(self, path):
        self.path = path
        with self._connection() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS free_chat_turns "
                "(sequence INTEGER PRIMARY KEY, turn_id TEXT UNIQUE NOT NULL, "
                "text TEXT NOT NULL, lines TEXT NOT NULL DEFAULT '[]', "
                "complete INTEGER NOT NULL DEFAULT 0)"
            )

    @contextmanager
    def _connection(self):
        db = sqlite3.connect(self.path)
        try:
            with db:
                yield db
        finally:
            db.close()

    def history(self):
        with self._connection() as db:
            rows = db.execute(
                "SELECT turn_id, text, lines, complete FROM free_chat_turns ORDER BY sequence"
            )
            return tuple(
                FreeChatTurn(turn_id, text, self._decode_lines(lines), bool(complete))
                for turn_id, text, lines, complete in rows
            )

    def add_message(self, text):
        turn = FreeChatTurn(uuid4().hex, text, (), False)
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM free_chat_turns WHERE complete = 0").fetchone():
                return None
            db.execute(
                "INSERT INTO free_chat_turns (turn_id, text) VALUES (?, ?)",
                (turn.turn_id, turn.text),
            )
        return turn

    def save_snapshot(self, snapshot):
        complete = snapshot.state == "complete" and snapshot.finished
        if not snapshot.lines and not complete:
            return
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT lines FROM free_chat_turns WHERE turn_id = ? AND complete = 0",
                (snapshot.turn_id,),
            ).fetchone()
            if row is None:
                return
            lines = {line.index: line for line in self._decode_lines(row[0])}
            lines.update((line.index, line) for line in snapshot.lines)
            encoded = json.dumps([asdict(lines[index]) for index in sorted(lines)], ensure_ascii=False)
            if encoded != row[0] or complete:
                db.execute(
                    "UPDATE free_chat_turns SET lines = ?, complete = ? WHERE turn_id = ?",
                    (encoded, complete, snapshot.turn_id),
                )

    @staticmethod
    def _decode_lines(encoded):
        return tuple(BridgeLine(**line) for line in json.loads(encoded))
