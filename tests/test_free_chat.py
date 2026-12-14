from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
import unittest

from dafeiyu.calendar import CalendarWindow
from dafeiyu.lingchat import BridgeLine, BridgeStatus, BridgeTurn, BridgeUnavailable


class RoleSession:
    def __init__(self):
        self.visible = False
        self.online = True
        self.drop_after_reply = False
        self.receipts = {}
        self.history = []
        self.requests = []

    def status(self):
        if not self.online:
            raise BridgeUnavailable("未连接 LingChat 桥接版")
        return BridgeStatus(True, True, self.visible)

    def character(self, *, visible=None, calendar=None):
        self.status()
        if visible is not None:
            self.visible = visible
        return self.status()

    def start_turn(self, turn_id, *, text=None, instruction=None, retry=False):
        self.status()
        self.requests.append((turn_id, text, retry))
        if turn_id in self.receipts:
            return self.receipts[turn_id]
        if text == "说说刚才提到的星云":
            reply = "你刚才说在复习猎户座星云。"
            if "我在复习猎户座星云" not in self.history or instruction is not None:
                reply = "我们在聊哪一片星云？"
        elif text == "回到刚才的打卡话题":
            reply = "刚才我们聊到了猎户座，今天的复习进度怎样？"
            if "说说刚才提到的星云" not in self.history or instruction is None:
                reply = "今天的复习进度怎样？"
        elif text == "我在复习猎户座星云":
            reply = "猎户座星云有什么发现？"
        elif text == "昨天我们聊过吗？":
            reply = "你昨天问我有没有空。"
            if "今天有空聊聊吗？" not in self.history:
                reply = "我不记得昨天的话题。"
        elif text is not None:
            reply = "我收到了你的问题。"
        else:
            reply = "今天的学习怎么样？"
        receipt = BridgeTurn(
            turn_id, "complete", "complete",
            (BridgeLine(0, reply, "开心", "played"),), None, None,
        )
        self.history.append(text)
        self.receipts[turn_id] = receipt
        if self.drop_after_reply:
            self.drop_after_reply = False
            self.online = False
            self.status()
        return receipt


class FreeChatTest(unittest.TestCase):
    def setUp(self):
        storage = TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.path = Path(storage.name) / "check-ins.sqlite3"
        self.today = date(2026, 12, 14)
        self.bridge = RoleSession()
        self.open_calendar()
        self.addCleanup(lambda: self.root.destroy())

    def open_calendar(self):
        self.root = tk.Tk()
        self.calendar = CalendarWindow(
            self.root, self.bridge, check_in_path=self.path, today=lambda: self.today,
        )
        self.root.update()

    def wait_for(self, condition):
        deadline = monotonic() + 3
        while monotonic() < deadline:
            self.root.update()
            if condition():
                return
            sleep(0.01)
        self.fail("The dialogue did not display the expected result")

    def read(self, dialogue):
        return dialogue.transcript.get("1.0", "end-1c")

    def send(self, dialogue, message, reply):
        dialogue.entry.insert(0, message)
        dialogue.send_button.invoke()
        self.wait_for(lambda: reply in self.read(dialogue))

    def unlock(self):
        self.calendar.check_in_button.invoke()
        check_in = self.calendar.check_in_windows[self.today]
        self.wait_for(lambda: "今天的学习怎么样？" in self.read(check_in))
        return check_in

    def test_free_chat_requires_today_to_be_unlocked(self):
        self.assertTrue(self.calendar.chat_button.instate(["disabled"]))
        self.calendar.chat_button.invoke()
        self.assertIsNone(self.calendar.conversation)

        self.unlock()
        self.calendar.chat_button.invoke()
        chat = self.calendar.conversation
        self.send(chat, "今天有空聊聊吗？", "我收到了你的问题。")

        self.today += timedelta(days=1)
        self.calendar.refresh_date()
        self.assertTrue(self.calendar.chat_button.instate(["disabled"]))
        self.assertTrue(chat.send_button.instate(["disabled"]))
        self.assertIn("今天有空聊聊吗？", self.read(chat))

        self.unlock()
        self.assertTrue(self.calendar.chat_button.instate(["!disabled"]))
        self.calendar.chat_button.invoke()
        self.send(chat, "昨天我们聊过吗？", "你昨天问我有没有空。")

    def test_switching_modes_keeps_the_topic_but_reopens_separate_transcripts(self):
        check_in = self.unlock()
        self.send(check_in, "我在复习猎户座星云", "猎户座星云有什么发现？")

        self.calendar.chat_button.invoke()
        chat = self.calendar.conversation
        self.send(chat, "说说刚才提到的星云", "你刚才说在复习猎户座星云。")
        self.assertNotIn("猎户座星云有什么发现？", self.read(chat))

        self.calendar.check_in_button.invoke()
        self.assertTrue(check_in.finish_button.instate(["!disabled"]))
        self.send(check_in, "回到刚才的打卡话题", "刚才我们聊到了猎户座，今天的复习进度怎样？")
        self.assertNotIn("说说刚才提到的星云", self.read(check_in))

        self.root.destroy()
        self.open_calendar()
        check_in = self.unlock()
        self.assertIn("回到刚才的打卡话题", self.read(check_in))
        self.assertTrue(check_in.finish_button.instate(["!disabled"]))
        self.calendar.chat_button.invoke()
        chat = self.calendar.conversation
        self.assertIn("说说刚才提到的星云", self.read(chat))
        self.assertNotIn("回到刚才的打卡话题", self.read(chat))

    def test_reopening_with_a_pending_free_chat_recovers_the_same_role_reply(self):
        self.unlock()
        self.calendar.chat_button.invoke()
        chat = self.calendar.conversation
        self.bridge.drop_after_reply = True
        chat.entry.insert(0, "这次回复收到了吗？")
        chat.send_button.invoke()
        self.wait_for(lambda: "未连接" in chat.status.get())
        sent = self.bridge.requests[-1]

        self.root.destroy()
        self.open_calendar()
        self.calendar.chat_button.invoke()
        chat = self.calendar.conversation
        self.assertIn("这次回复收到了吗？", self.read(chat))
        self.assertEqual(chat.send_button.cget("text"), "重试")
        self.assertTrue(chat.entry.instate(["disabled"]))

        self.bridge.online = True
        chat.send_button.invoke()
        self.wait_for(lambda: "我收到了你的问题。" in self.read(chat))
        self.assertEqual(self.bridge.requests[-1], (sent[0], sent[1], True))
        self.assertEqual(self.read(chat).count("这次回复收到了吗？"), 1)
        self.assertEqual(self.read(chat).count("我收到了你的问题。"), 1)
