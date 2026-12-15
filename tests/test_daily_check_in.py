from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
import unittest

from dafeiyu.calendar import CalendarWindow
from dafeiyu.lingchat import BridgeActionError, BridgeLine, BridgeStatus, BridgeTurn, BridgeUnavailable


class CheckInBridge:
    def __init__(self):
        self.visible = False
        self.visibility_changes = []
        self.online = True
        self.requests = []
        self.receipts = {}
        self.drop_after_reply = False
        self.hold_next_reply = False
        self.held = None
        self.busy_requests = []

    def status(self):
        if not self.online:
            raise BridgeUnavailable("未连接 LingChat 桥接版")
        return BridgeStatus(True, True, self.visible)

    def character(self, *, visible=None, calendar=None):
        self.status()
        if visible is not None:
            self.visible = visible
            self.visibility_changes.append(visible)
        return self.status()

    def start_turn(self, turn_id, *, text=None, instruction=None, background=False, retry=False):
        self.status()
        if background:
            return BridgeTurn(turn_id, "complete", "skipped", (), None, "我今天陪玩家整理学习计划。")
        if self.held is not None and self.held.turn_id != turn_id:
            self.busy_requests.append(turn_id)
            raise BridgeActionError("大肥鱼正在处理另一条消息", code="busy")
        self.requests.append((turn_id, text, instruction))
        if turn_id in self.receipts:
            return self.receipts[turn_id]
        reaction = ()
        if text == "把论文提纲写完了":
            line = "写完提纲后，哪部分还想补一补？想停的话，今天也可以先打卡到这里。"
        elif text == "还想补方法部分":
            line = "方法部分最想先弄清楚什么？"
        elif "昨天的打卡尚未结束" in (instruction or "") and "还想补方法部分" in instruction:
            line = "昨天你还想补方法部分，今天有新想法吗？"
        elif "连续漏打卡一天" in (instruction or ""):
            line = "昨天是不是忘了打卡呀？今天过得怎么样？"
        elif "连续漏打卡两天或以上" in (instruction or "") and "恢复平时" in instruction:
            reaction = (BridgeLine(0, "哼，你这几天都没来。", "生气", "played"),)
            line = "好啦，回来就好。今天过得怎么样？"
        else:
            line = "今天好呀！今天学了什么？"
        receipt = BridgeTurn(
            turn_id, "complete", "complete", (*reaction, BridgeLine(len(reaction), line, "开心", "played")),
            None, None,
        )
        self.receipts[turn_id] = receipt
        if self.hold_next_reply:
            self.hold_next_reply = False
            self.held = receipt
            return BridgeTurn(turn_id, "running", "pending", (), None, None)
        if self.drop_after_reply:
            self.online = False
            self.drop_after_reply = False
            self.status()
        return receipt

    def turn(self, turn_id, *, after=-1):
        self.status()
        if self.held is not None and self.held.turn_id == turn_id:
            return BridgeTurn(turn_id, "running", "pending", (), None, None)
        if turn_id not in self.receipts:
            raise BridgeActionError("找不到这次对话。", code="unknown_turn")
        return self.receipts[turn_id]


class DailyCheckInTest(unittest.TestCase):
    def setUp(self):
        storage = TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.path = Path(storage.name) / "check-ins.sqlite3"
        self.today = date(2026, 12, 14)
        self.bridge = CheckInBridge()
        self.open_calendar()
        self.addCleanup(lambda: self.root.destroy())

    def open_calendar(self):
        self.root = tk.Tk()
        self.calendar = CalendarWindow(
            self.root, self.bridge, check_in_path=self.path, today=lambda: self.today,
            work_source_config=self.path.with_name("work-sources.json"),
        )
        self.root.update()

    def start_check_in(self):
        self.calendar.check_in_button.invoke()
        return self.calendar.check_in_windows[self.today]

    def wait_for(self, condition):
        deadline = monotonic() + 3
        while monotonic() < deadline:
            self.root.update()
            if condition():
                return
            sleep(0.01)
        self.fail("The check-in did not display the expected result")

    def transcript(self, check_in):
        return check_in.transcript.get("1.0", "end-1c")

    def test_today_unlocks_at_the_click_and_greets_in_the_role_window(self):
        self.assertNotIn("14", [cell.cget("text") for cell in self.calendar.days])
        check_in = self.start_check_in()
        dates = [cell.cget("text") for cell in self.calendar.days]
        self.assertIn("14", dates)
        self.assertNotIn("13", dates)
        self.assertNotIn("15", dates)
        self.wait_for(lambda: "今天学了什么？" in self.transcript(check_in))
        self.assertTrue(self.bridge.visible)
        self.assertEqual(len(self.bridge.receipts), 1)

        self.assertIs(self.start_check_in(), check_in)
        self.assertEqual(self.transcript(check_in).count("今天学了什么？"), 1)

    def test_the_role_can_follow_up_and_the_player_chooses_when_to_end(self):
        check_in = self.start_check_in()
        self.wait_for(lambda: "今天学了什么？" in self.transcript(check_in))

        check_in.entry.insert(0, "把论文提纲写完了")
        check_in.send_button.invoke()
        self.wait_for(lambda: "也可以先打卡到这里" in self.transcript(check_in))

        check_in.entry.insert(0, "还想补方法部分")
        check_in.send_button.invoke()
        self.wait_for(lambda: "方法部分最想先弄清楚什么？" in self.transcript(check_in))

        check_in.finish_button.invoke()
        self.assertIn("已结束打卡", check_in.status.get())
        self.assertTrue(check_in.send_button.instate(["disabled"]))
        self.assertIn("把论文提纲写完了", self.transcript(check_in))
        self.assertIn("还想补方法部分", self.transcript(check_in))

    def test_reopen_offline_then_recover_a_reply_the_bridge_has_already_generated(self):
        check_in = self.start_check_in()
        self.wait_for(lambda: "今天学了什么？" in self.transcript(check_in))

        self.bridge.drop_after_reply = True
        check_in.entry.insert(0, "把论文提纲写完了")
        check_in.send_button.invoke()
        self.wait_for(lambda: "未连接" in check_in.status.get())
        pending = self.bridge.requests[-1]

        self.root.destroy()
        self.open_calendar()
        self.assertIn("14", [cell.cget("text") for cell in self.calendar.days])
        check_in = self.start_check_in()
        self.wait_for(lambda: "未连接" in check_in.status.get())
        self.assertIn("今天学了什么？", self.transcript(check_in))
        self.assertIn("把论文提纲写完了", self.transcript(check_in))

        self.bridge.online = True
        check_in.send_button.invoke()
        self.wait_for(lambda: "也可以先打卡到这里" in self.transcript(check_in))
        self.assertEqual(self.bridge.requests[-1], pending)
        self.assertEqual(len(self.bridge.receipts), 2)
        self.assertEqual(self.transcript(check_in).count("把论文提纲写完了"), 1)
        self.assertEqual(self.transcript(check_in).count("也可以先打卡到这里"), 1)

        self.root.destroy()
        self.open_calendar()
        shown_date = next(cell for cell in self.calendar.days if cell.cget("text") == "14")
        shown_date.invoke()
        check_in = self.calendar.check_in_windows[self.today]
        self.assertIn("也可以先打卡到这里", self.transcript(check_in))
        self.assertEqual(len(self.bridge.requests), 3)

    def test_crossing_midnight_resumes_an_incomplete_topic_and_preserves_its_record(self):
        yesterday = self.start_check_in()
        self.wait_for(lambda: "今天学了什么？" in self.transcript(yesterday))
        yesterday.entry.insert(0, "还想补方法部分")
        yesterday.send_button.invoke()
        self.wait_for(lambda: "方法部分最想先弄清楚什么？" in self.transcript(yesterday))

        self.today += timedelta(days=1)
        today = self.start_check_in()
        self.wait_for(lambda: "昨天你还想补方法部分，今天有新想法吗？" in self.transcript(today))
        self.assertNotIn("忘了打卡", self.transcript(today))
        self.assertEqual(self.bridge.visibility_changes, [True, False, True])

        past_date = next(cell for cell in self.calendar.days if cell.cget("text") == "14")
        past_date.invoke()
        self.assertTrue(yesterday.finish_button.instate(["disabled"]))
        self.assertIn("这天的打卡尚未结束", yesterday.status.get())
        self.assertIn("方法部分最想先弄清楚什么？", self.transcript(yesterday))

    def test_one_missed_day_gets_a_reminder_and_starting_resets_the_gap(self):
        first = self.start_check_in()
        self.wait_for(lambda: "今天学了什么？" in self.transcript(first))
        first.finish_button.invoke()

        self.today += timedelta(days=2)
        reunion = self.start_check_in()
        self.wait_for(lambda: "昨天是不是忘了打卡呀？" in self.transcript(reunion))
        self.assertIn("14", [cell.cget("text") for cell in self.calendar.days])
        self.assertNotIn("15", [cell.cget("text") for cell in self.calendar.days])

        self.today += timedelta(days=1)
        following = self.start_check_in()
        self.wait_for(lambda: "今天学了什么？" in self.transcript(following))
        self.assertNotIn("忘了打卡", self.transcript(following))

    def test_two_missed_days_get_one_sulky_reaction_across_retry_and_reopen(self):
        first = self.start_check_in()
        self.wait_for(lambda: "今天学了什么？" in self.transcript(first))
        first.finish_button.invoke()

        self.today += timedelta(days=3)
        self.bridge.drop_after_reply = True
        reunion = self.start_check_in()
        self.wait_for(lambda: "未连接" in reunion.status.get())
        greeting_request = self.bridge.requests[-1]

        self.root.destroy()
        self.open_calendar()
        reunion = self.start_check_in()
        self.wait_for(lambda: "未连接" in reunion.status.get())
        self.bridge.online = True
        reunion.send_button.invoke()

        self.wait_for(lambda: "好啦，回来就好。" in self.transcript(reunion))
        self.assertEqual(self.bridge.requests[-1], greeting_request)
        self.assertIn("[生气] 哼，你这几天都没来。", self.transcript(reunion))
        self.assertIn("[开心] 好啦，回来就好。", self.transcript(reunion))

        reunion.entry.insert(0, "把论文提纲写完了")
        reunion.send_button.invoke()
        self.wait_for(lambda: "也可以先打卡到这里" in self.transcript(reunion))

        self.root.destroy()
        self.open_calendar()
        reunion = self.start_check_in()
        self.assertEqual(self.transcript(reunion).count("[生气]"), 1)
        self.assertTrue(reunion.send_button.instate(["!disabled"]))

    def test_rollover_hides_the_role_until_the_new_check_in(self):
        first = self.start_check_in()
        self.wait_for(lambda: "今天学了什么？" in self.transcript(first))
        self.assertTrue(self.bridge.visible)

        self.today += timedelta(days=1)
        self.calendar.show_today()
        self.wait_for(lambda: not self.bridge.visible)
        self.assertNotIn("15", [cell.cget("text") for cell in self.calendar.days])

        today = self.start_check_in()
        self.wait_for(lambda: "今天学了什么？" in self.transcript(today))
        self.assertTrue(self.bridge.visible)

    def test_new_greeting_waits_for_the_previous_days_in_flight_reply(self):
        previous = self.start_check_in()
        self.wait_for(lambda: "今天学了什么？" in self.transcript(previous))
        self.bridge.hold_next_reply = True
        previous.entry.insert(0, "还想补方法部分")
        previous.send_button.invoke()
        self.wait_for(lambda: self.bridge.held is not None)

        self.today += timedelta(days=1)
        today = self.start_check_in()
        self.wait_for(lambda: bool(self.bridge.busy_requests))
        self.bridge.held = None
        self.wait_for(lambda: "昨天你还想补方法部分，今天有新想法吗？" in self.transcript(today))
        self.wait_for(lambda: "方法部分最想先弄清楚什么？" in self.transcript(previous))
        self.assertTrue(previous.send_button.instate(["disabled"]))
        self.assertEqual(set(self.bridge.busy_requests), {self.bridge.requests[-1][0]})
        self.assertEqual(self.bridge.visibility_changes, [True, False, True])

    def test_failed_local_save_allows_the_same_answer_to_be_recovered(self):
        check_in = self.start_check_in()
        self.wait_for(lambda: "今天学了什么？" in self.transcript(check_in))
        self.wait_for(lambda: check_in.entry.instate(["!disabled"]))
        self.bridge.hold_next_reply = True
        check_in.entry.insert(0, "把论文提纲写完了")
        check_in.send_button.invoke()
        self.wait_for(lambda: self.bridge.held is not None)
        turn_id = self.bridge.held.turn_id

        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TRIGGER fail_save BEFORE UPDATE ON check_ins "
                       "BEGIN SELECT RAISE(FAIL, 'temporary write failure'); END")
            self.bridge.held = None
            self.wait_for(lambda: "无法保存打卡记录" in check_in.status.get())
            self.assertTrue(check_in.send_button.instate(["!disabled"]))
            self.assertIn("把论文提纲写完了", self.transcript(check_in))
            db.execute("DROP TRIGGER fail_save")

        check_in.send_button.invoke()
        self.wait_for(lambda: "也可以先打卡到这里" in self.transcript(check_in))
        self.assertEqual(self.bridge.requests[-1][0], turn_id)
        self.assertEqual(self.transcript(check_in).count("把论文提纲写完了"), 1)
