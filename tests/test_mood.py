from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from time import monotonic, sleep
import tkinter as tk
from tkinter import ttk
import unittest

from dafeiyu.calendar import CalendarWindow
from dafeiyu.lingchat import BridgeActionError, BridgeLine, BridgeStatus, BridgeTurn, BridgeUnavailable


class MoodBridge:
    def __init__(self):
        self.online = True
        self.result = "8"
        self.mood_requests = []
        self.hold_first_background = False
        self.release_background = Event()
        self.background_lock = Lock()
        self.background_turn = None
        self.busy_requests = 0

    def status(self):
        if not self.online:
            raise BridgeUnavailable("未连接 LingChat 桥接版")
        return BridgeStatus(True, True, True)

    def character(self, *, visible=None, calendar=None):
        return self.status()

    def start_turn(self, turn_id, *, text=None, instruction=None, background=False, retry=False):
        self.status()
        if background:
            with self.background_lock:
                if self.background_turn is not None:
                    self.busy_requests += 1
                    raise BridgeActionError("正在处理另一条消息", code="busy")
                if "第一人称日记" in instruction:
                    result = "我陪玩家读书了。"
                else:
                    self.mood_requests.append((text, instruction))
                    result = self.result
                receipt = BridgeTurn(turn_id, "complete", "skipped", (), None, result)
                if self.hold_first_background:
                    self.hold_first_background = False
                    self.background_turn = receipt
                    return BridgeTurn(turn_id, "running", "pending", (), None, None)
                return receipt
        question = "今天过得怎么样？" if text is None else "有什么让你印象深刻？"
        line = BridgeLine(0, question, "开心", "played")
        return BridgeTurn(turn_id, "complete", "complete", (line,), None, None)

    def turn(self, turn_id, *, after=-1):
        self.status()
        with self.background_lock:
            if self.background_turn is None or self.background_turn.turn_id != turn_id:
                raise BridgeActionError("找不到这次对话。", code="unknown_turn")
            if not self.release_background.is_set():
                return BridgeTurn(turn_id, "running", "pending", (), None, None)
            receipt = self.background_turn
            self.background_turn = None
            return receipt


class MoodTest(unittest.TestCase):
    def setUp(self):
        storage = TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.storage = Path(storage.name)
        self.today = date(2026, 12, 14)
        self.bridge = MoodBridge()
        self.open_calendar()
        self.addCleanup(lambda: self.root.destroy())

    def open_calendar(self):
        self.root = tk.Tk()
        CalendarWindow(
            self.root, self.bridge, today=lambda: self.today,
            check_in_path=self.storage / "check-ins.sqlite3",
            work_source_config=self.storage / "work-sources.json",
        )
        self.root.update()

    def widgets(self, parent, widget_type):
        for widget in parent.winfo_children():
            if isinstance(widget, widget_type):
                yield widget
            yield from self.widgets(widget, widget_type)

    def button(self, parent, text):
        return next(widget for widget in self.widgets(parent, ttk.Button) if widget.cget("text") == text)

    def label_text(self, parent):
        return "\n".join(
            self.root.getvar(variable) if (variable := label.cget("textvariable")) else label.cget("text")
            for label in self.widgets(parent, ttk.Label) if label.winfo_ismapped()
        )

    def wait_for(self, condition):
        deadline = monotonic() + 3
        while monotonic() < deadline:
            self.root.update()
            if condition():
                return
            sleep(0.01)
        self.fail("The mood controls did not display the expected result")

    def window(self, day):
        title = f"{day:%Y 年 %m 月 %d 日}打卡"
        return next(widget for widget in self.widgets(self.root, tk.Toplevel) if widget.title() == title)

    def answer_check_in(self, answer):
        self.button(self.root, "今日打卡").invoke()
        check_in = self.window(self.today)
        transcript = next(self.widgets(check_in, tk.Text))
        self.wait_for(lambda: "今天过得怎么样？" in transcript.get("1.0", "end"))
        next(self.widgets(check_in, ttk.Entry)).insert(0, answer)
        self.button(check_in, "发送").invoke()
        self.wait_for(lambda: "有什么让你印象深刻？" in transcript.get("1.0", "end"))
        return check_in

    def test_only_the_player_confirmed_suggestion_appears_on_the_calendar_and_in_history(self):
        check_in = self.answer_check_in("终于读完了这本书，挺开心。")
        self.button(check_in, "结束打卡").invoke()

        self.wait_for(lambda: "大肥鱼的建议：8/10" in self.label_text(check_in))
        self.assertEqual(self.button(self.root, "14").cget("text"), "14")
        text, instruction = self.bridge.mood_requests[0]
        self.assertIsNone(text)
        self.assertIn("今天过得怎么样？", instruction)
        self.assertIn("终于读完了这本书，挺开心。", instruction)
        self.assertNotIn("有什么让你印象深刻？", instruction)

        self.button(check_in, "确认心情").invoke()
        self.wait_for(lambda: "心情指数：8/10" in self.label_text(check_in))

        self.root.destroy()
        self.open_calendar()
        self.button(self.root, "14\n8/10").invoke()
        check_in = self.window(self.today)
        self.wait_for(lambda: "心情指数：8/10" in self.label_text(check_in))
        self.assertNotIn("大肥鱼的建议", self.label_text(check_in))

        self.root.destroy()
        day = self.today
        self.today += timedelta(days=1)
        self.open_calendar()
        self.button(self.root, "14\n8/10").invoke()
        self.wait_for(lambda: "心情指数：8/10" in self.label_text(self.window(day)))


    def test_the_player_can_replace_a_saved_suggestion_after_reopening(self):
        self.bridge.result = "10"
        check_in = self.answer_check_in("今天特别开心。")
        self.button(check_in, "结束打卡").invoke()
        self.wait_for(lambda: "大肥鱼的建议：10/10" in self.label_text(check_in))

        self.root.destroy()
        self.bridge.online = False
        self.open_calendar()
        self.button(self.root, "14").invoke()
        check_in = self.window(self.today)
        self.wait_for(lambda: "大肥鱼的建议：10/10" in self.label_text(check_in))
        scores = next(self.widgets(check_in, ttk.Combobox))
        self.assertIn("readonly", scores.state())
        self.assertEqual(tuple(map(str, scores.cget("values"))), tuple(str(i) for i in range(1, 11)))
        scores.current(0)
        scores.event_generate("<<ComboboxSelected>>")
        self.button(check_in, "确认心情").invoke()

        self.wait_for(lambda: "心情指数：1/10" in self.label_text(check_in))
        self.assertEqual(self.button(self.root, "14\n1/10").cget("text"), "14\n1/10")
        self.assertNotIn("大肥鱼的建议", self.label_text(check_in))

    def test_an_offline_player_can_confirm_a_manual_score(self):
        check_in = self.answer_check_in("今天有些累。")
        self.bridge.online = False
        self.button(check_in, "结束打卡").invoke()

        self.wait_for(lambda: "没有心情建议" in self.label_text(check_in))
        scores = next(self.widgets(check_in, ttk.Combobox))
        self.assertEqual(scores.get(), "")
        self.assertTrue(self.button(check_in, "确认心情").instate(["disabled"]))
        scores.current(9)
        scores.event_generate("<<ComboboxSelected>>")
        self.button(check_in, "确认心情").invoke()
        self.wait_for(lambda: "心情指数：10/10" in self.label_text(check_in))

        self.root.destroy()
        self.open_calendar()
        self.button(self.root, "14\n10/10").invoke()
        self.wait_for(lambda: "心情指数：10/10" in self.label_text(self.window(self.today)))

    def test_a_check_in_without_answers_can_be_left_blank_and_reopened(self):
        self.bridge.online = False
        self.button(self.root, "今日打卡").invoke()
        check_in = self.window(self.today)
        self.button(check_in, "结束打卡").invoke()

        self.wait_for(lambda: "没有心情建议" in self.label_text(check_in))
        self.button(check_in, "留空").invoke()
        self.wait_for(lambda: "心情指数：未记录" in self.label_text(check_in))

        self.root.destroy()
        self.open_calendar()
        self.button(self.root, "14").invoke()
        check_in = self.window(self.today)
        self.wait_for(lambda: "心情指数：未记录" in self.label_text(check_in))
        self.assertFalse(self.button(check_in, "留空").winfo_ismapped())
        self.assertEqual(self.bridge.mood_requests, [])

    def test_out_of_range_suggestions_leave_the_choice_blank(self):
        for day, result in enumerate(("0", "11", "8/10"), start=14):
            with self.subTest(result=result):
                self.today = date(2026, 12, day)
                self.bridge.result = result
                check_in = self.answer_check_in("今天心情不错。")
                self.button(check_in, "结束打卡").invoke()
                self.wait_for(lambda: "没有心情建议" in self.label_text(check_in))
                self.assertEqual(next(self.widgets(check_in, ttk.Combobox)).get(), "")
                self.assertEqual(self.button(self.root, str(day)).cget("text"), str(day))


    def test_mood_and_diary_share_a_busy_bridge_and_mood_uses_only_today_answers(self):
        self.answer_check_in("昨天的打卡回答").withdraw()
        self.today += timedelta(days=1)
        check_in = self.answer_check_in("今天的打卡回答")

        self.button(self.root, "自由聊天").invoke()
        chat = next(window for window in self.widgets(self.root, tk.Toplevel) if window.title() == "和大肥鱼自由聊天")
        next(self.widgets(chat, ttk.Entry)).insert(0, "自由聊天里的话")
        self.button(chat, "发送").invoke()
        transcript = next(self.widgets(chat, tk.Text))
        self.wait_for(lambda: "自由聊天里的话" in transcript.get("1.0", "end"))
        chat.withdraw()

        self.bridge.hold_first_background = True
        self.button(check_in, "结束打卡").invoke()
        self.wait_for(lambda: self.bridge.busy_requests > 0)
        self.bridge.release_background.set()

        self.wait_for(lambda: "大肥鱼的建议：8/10" in self.label_text(check_in))
        _, instruction = self.bridge.mood_requests[0]
        self.assertIn("今天的打卡回答", instruction)
        self.assertNotIn("昨天的打卡回答", instruction)
        self.assertNotIn("自由聊天里的话", instruction)

        self.button(check_in, "大肥鱼的日记").invoke()
        diary = next(window for window in self.widgets(self.root, tk.Toplevel) if "大肥鱼的日记" in window.title())
        self.wait_for(lambda: next(self.widgets(diary, tk.Text)).get("1.0", "end-1c") == "我陪玩家读书了。")
