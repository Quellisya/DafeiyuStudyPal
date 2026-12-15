from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
import unittest

from dafeiyu.calendar import CalendarWindow
from dafeiyu.lingchat import BridgeLine, BridgeStatus, BridgeTurn, BridgeUnavailable


class ControlledBridge:
    online = True

    def status(self):
        if not self.online:
            raise BridgeUnavailable("未连接 LingChat 桥接版，请启动后重试。")
        return BridgeStatus(True, True, True)

    def character(self, **options):
        return self.status()

    def start_turn(self, turn_id, *, text=None, instruction=None, retry=False):
        self.status()
        if instruction is not None and text is None:
            return BridgeTurn(turn_id, "complete", "complete", (
                BridgeLine(0, "今天学了什么？", "开心", "played"),
            ), None, None)
        self.turn_id = turn_id
        return BridgeTurn(turn_id, "running", "pending", (), None, None)

    def turn(self, turn_id, *, after=-1):
        self.status()
        if turn_id != self.turn_id:
            raise AssertionError("The turn is polled with a different ID")
        return BridgeTurn(turn_id, "complete", "complete", (
            BridgeLine(0, "先来打个招呼！", "开心", "played"),
            BridgeLine(1, "咦，你也在学习？", "惊讶", "unavailable"),
        ), None, None)


class ConversationWindowTest(unittest.TestCase):
    def test_chat_shows_ordered_lines_and_degrades_when_voice_or_connection_is_unavailable(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        bridge = ControlledBridge()
        storage = TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        calendar = CalendarWindow(root, bridge, check_in_path=Path(storage.name) / "check-ins.sqlite3")
        calendar.check_in_button.invoke()
        check_in = calendar.check_in_windows[calendar.today]
        self.wait_for(root, lambda: "今天学了什么？" in check_in.transcript.get("1.0", "end"))
        calendar.chat_button.invoke()
        chat = calendar.conversation
        chat.draft.set("你好，大肥鱼")
        chat.send_button.invoke()
        self.wait_for(root, lambda: "部分台词无配音" in chat.status.get())
        transcript = chat.transcript.get("1.0", "end")
        self.assertLess(transcript.index("先来打个招呼"), transcript.index("咦，你也在学习"))
        self.assertIn("开心", transcript)
        self.assertIn("惊讶", transcript)

        bridge.online = False
        chat.draft.set("还在吗？")
        chat.send_button.invoke()
        self.wait_for(root, lambda: "未连接" in chat.status.get())
        self.assertIn("还在吗？", chat.transcript.get("1.0", "end"))
        self.assertIn("先来打个招呼", chat.transcript.get("1.0", "end"))

        bridge.online = True
        chat.send_button.invoke()
        self.wait_for(root, lambda: "部分台词无配音" in chat.status.get())
        self.assertEqual(chat.transcript.get("1.0", "end").count("还在吗？"), 1)

    def test_failed_local_save_allows_the_same_chat_message_to_be_recovered(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        bridge = ControlledBridge()
        storage = TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        path = Path(storage.name) / "check-ins.sqlite3"
        calendar = CalendarWindow(root, bridge, check_in_path=path)
        calendar.check_in_button.invoke()
        calendar.chat_button.invoke()
        chat = calendar.conversation
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TRIGGER fail_save BEFORE UPDATE ON free_chat_turns "
                       "BEGIN SELECT RAISE(FAIL, 'temporary write failure'); END")
            chat.draft.set("你好，大肥鱼")
            chat.send_button.invoke()
            self.wait_for(root, lambda: "无法保存聊天记录" in chat.status.get())
            self.assertTrue(chat.send_button.instate(["!disabled"]))
            turn_id = bridge.turn_id
            db.execute("DROP TRIGGER fail_save")

        chat.send_button.invoke()
        self.wait_for(root, lambda: "部分台词无配音" in chat.status.get())
        self.assertEqual(bridge.turn_id, turn_id)
        self.assertEqual(chat.transcript.get("1.0", "end").count("你好，大肥鱼"), 1)

    def wait_for(self, root, condition):
        deadline = monotonic() + 3
        while monotonic() < deadline:
            root.update()
            if condition():
                return
            sleep(0.01)
        self.fail("The conversation did not display the expected state")
