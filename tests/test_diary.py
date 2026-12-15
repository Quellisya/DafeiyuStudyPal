from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
from tkinter import ttk
import unittest

from dafeiyu.calendar import CalendarWindow
from dafeiyu.lingchat import BridgeActionError, BridgeLine, BridgeStatus, BridgeTurn, BridgeUnavailable


class DiaryBridge:
    def __init__(self):
        self.diary_requests = []
        self.diary_receipts = {}
        self.drop_after_diary = False
        self.drop_before_diary = False
        self.online = True

    def status(self):
        if not self.online:
            raise BridgeUnavailable("未连接 LingChat 桥接版")
        return BridgeStatus(True, True, True)

    def character(self, *, visible=None, calendar=None):
        return self.status()

    def start_turn(self, turn_id, *, text=None, instruction=None, background=False, retry=False):
        self.status()
        if background and "第一人称日记" in instruction:
            self.diary_requests.append((turn_id, text, instruction, retry))
            if self.drop_before_diary:
                self.drop_before_diary = False
                self.online = False
                self.status()
            receipt = self.diary_receipts.setdefault(
                turn_id, BridgeTurn(turn_id, "complete", "skipped", (), None, "我今天陪玩家复习了数学。"),
            )
            if self.drop_after_diary:
                self.drop_after_diary = False
                self.online = False
                self.status()
            return receipt
        line = BridgeLine(0, "今天学了什么？", "开心", "played")
        return BridgeTurn(turn_id, "complete", "complete", (line,), None, None)

    def turn(self, turn_id):
        self.status()
        if turn_id not in self.diary_receipts:
            raise BridgeActionError("找不到这次对话。", code="unknown_turn")
        return self.diary_receipts[turn_id]


class DiaryTest(unittest.TestCase):
    def setUp(self):
        storage = TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.storage = Path(storage.name)
        self.today = date(2026, 12, 14)
        self.bridge = DiaryBridge()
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

    def window(self, title):
        return next(widget for widget in self.widgets(self.root, tk.Toplevel) if title in widget.title())

    def text(self, parent):
        return next(self.widgets(parent, tk.Text)).get("1.0", "end-1c")

    def wait_for(self, condition):
        deadline = monotonic() + 3
        while monotonic() < deadline:
            self.root.update()
            if condition():
                return
            sleep(0.01)
        self.fail("The diary did not display the expected result")

    def answer_check_in(self, answer):
        self.button(self.root, "今日打卡").invoke()
        check_in = self.window(f"{self.today:%Y 年 %m 月 %d 日}打卡")
        self.wait_for(lambda: "今天学了什么？" in self.text(check_in))
        next(self.widgets(check_in, ttk.Entry)).insert(0, answer)
        self.button(check_in, "发送").invoke()
        self.wait_for(lambda: self.text(check_in).count("今天学了什么？") == 2)
        return check_in

    def label_text(self, parent):
        return "\n".join(
            self.root.getvar(variable) if (variable := label.cget("textvariable")) else label.cget("text")
            for label in self.widgets(parent, ttk.Label)
        )

    def authorize(self, source):
        self.button(self.root, "工作来源设置").invoke()
        settings = self.window("工作来源设置")
        entry = next(self.widgets(settings, ttk.Entry))
        entry.insert(0, str(source))
        self.button(settings, "预览今天").invoke()
        self.button(settings, "授权此来源").invoke()
        settings.destroy()

    def open_diary(self, check_in):
        self.button(check_in, "大肥鱼的日记").invoke()
        return self.window("大肥鱼的日记")

    def revoke_only_source(self):
        self.button(self.root, "工作来源设置").invoke()
        settings = self.window("工作来源设置")
        self.root.update()
        sources = next(self.widgets(settings, tk.Listbox))
        sources.selection_set(0)
        sources.event_generate("<<ListboxSelect>>")
        self.button(settings, "撤销所选授权").invoke()
        self.assertEqual(sources.size(), 0)
        settings.destroy()

    def test_ending_check_in_automatically_creates_one_diary_available_from_the_date(self):
        check_in = self.answer_check_in("复习了数学")
        self.button(check_in, "结束打卡").invoke()

        self.wait_for(lambda: len(self.bridge.diary_requests) == 1)
        _, text, instruction, _ = self.bridge.diary_requests[0]
        self.assertIsNone(text)
        self.assertIn("第一人称", instruction)
        self.assertIn("复习了数学", instruction)
        self.assertIn("not_configured", instruction)

        diary = self.open_diary(check_in)
        self.wait_for(lambda: self.text(diary) == "我今天陪玩家复习了数学。")
        self.button(check_in, "大肥鱼的日记").invoke()
        self.assertEqual(len(self.bridge.diary_requests), 1)


    def test_diary_material_excludes_free_chat_other_dates_and_raw_work_entries(self):
        prior_check_in = self.answer_check_in("昨天写了读书笔记")
        prior_check_in.withdraw()
        prior_day = self.today
        self.today += timedelta(days=1)

        check_in = self.answer_check_in("复习了数学")
        self.button(self.root, "自由聊天").invoke()
        chat = self.window("和大肥鱼自由聊天")
        next(self.widgets(chat, ttk.Entry)).insert(0, "自由聊天中的秘密话题")
        self.button(chat, "发送").invoke()
        self.wait_for(lambda: "今天学了什么？" in self.text(chat))

        source = self.storage / "selected-work.md"
        source.write_text(
            f"# {prior_day}\n- 测试昨天的菜单\n"
            f"# {self.today}\n- 修复日历布局；本机备注不外传\n",
            encoding="utf-8",
        )
        (self.storage / "unapproved-work.md").write_text(
            f"# {self.today}\n- 修复未经授权的文件\n", encoding="utf-8",
        )
        self.authorize(source)

        self.button(check_in, "结束打卡").invoke()
        diary = self.open_diary(check_in)
        self.wait_for(lambda: "日记已保存" in self.label_text(diary))

        _, text, instruction, _ = self.bridge.diary_requests[0]
        self.assertIsNone(text)
        self.assertIn("复习了数学", instruction)
        self.assertIn("work_found", instruction)
        self.assertIn("修复「日历布局」", instruction)
        self.assertIn("有当天工作线索", self.label_text(diary))
        for outside_material in (
            "昨天写了读书笔记", "自由聊天中的秘密话题", "昨天的菜单",
            "本机备注不外传", source.name, "未经授权的文件", "今天学了什么？",
        ):
            self.assertNotIn(outside_material, instruction)

    def test_no_work_and_unavailable_remain_distinct_when_writing(self):
        source = self.storage / "selected-work.md"
        source.write_text(f"# {self.today - timedelta(days=1)}\n- 测试昨天的菜单\n", encoding="utf-8")
        self.authorize(source)

        check_in = self.answer_check_in("复习了数学")
        self.button(check_in, "结束打卡").invoke()
        diary = self.open_diary(check_in)
        self.wait_for(lambda: "日记已保存" in self.label_text(diary))
        self.assertIn("已读取，未发现当天工作", self.label_text(diary))
        self.assertIn("no_work", self.bridge.diary_requests[-1][2])
        self.assertIn("一眼能看出是吹牛", self.bridge.diary_requests[-1][2])

        self.root.destroy()
        source.unlink()
        self.today += timedelta(days=1)
        self.open_calendar()
        check_in = self.answer_check_in("继续复习数学")
        self.button(check_in, "结束打卡").invoke()
        diary = self.open_diary(check_in)
        self.wait_for(lambda: "日记已保存" in self.label_text(diary))
        self.assertIn("工作来源暂时不可用", self.label_text(diary))
        self.assertIn("unavailable", self.bridge.diary_requests[-1][2])
        self.assertNotIn("闲了一天", self.bridge.diary_requests[-1][2])

    def test_a_historical_retry_reuses_the_saved_material_and_recovers_one_diary(self):
        source = self.storage / "selected-work.md"
        source.write_text(f"# {self.today}\n- 修复日历布局\n", encoding="utf-8")
        self.authorize(source)
        check_in = self.answer_check_in("复习了数学")
        self.bridge.drop_after_diary = True
        self.button(check_in, "结束打卡").invoke()
        diary = self.open_diary(check_in)
        self.wait_for(lambda: "未连接" in self.label_text(diary))
        self.assertEqual(self.text(diary), "")
        first = self.bridge.diary_requests[0]
        self.assertIn("修复「日历布局」", first[2])

        self.root.destroy()
        source.write_text(f"# {self.today}\n- 完成改过的计划\n", encoding="utf-8")
        day = self.today
        self.today += timedelta(days=1)
        self.open_calendar()
        self.button(self.root, str(day.day)).invoke()
        check_in = self.window(f"{day:%Y 年 %m 月 %d 日}打卡")
        self.assertIn("复习了数学", self.text(check_in))
        diary = self.open_diary(check_in)
        self.assertIn("有当天工作线索", self.label_text(diary))
        self.assertEqual(self.text(diary), "")

        self.bridge.online = True
        self.button(diary, "重试写日记").invoke()
        self.button(diary, "重试写日记").invoke()
        self.wait_for(lambda: self.text(diary) == "我今天陪玩家复习了数学。")
        self.assertEqual(self.bridge.diary_requests, [first])
        self.assertEqual(len(self.bridge.diary_receipts), 1)

        self.root.destroy()
        self.open_calendar()
        self.button(self.root, str(day.day)).invoke()
        diary = self.open_diary(self.window(f"{day:%Y 年 %m 月 %d 日}打卡"))
        self.assertEqual(self.text(diary), "我今天陪玩家复习了数学。")
        self.assertTrue(self.button(diary, "重试写日记").instate(["disabled"]))
        self.assertEqual(len(self.bridge.diary_requests), 1)

    def test_revoked_inputs_are_replaced_before_retrying_an_unreceived_diary(self):
        source = self.storage / "selected-work.md"
        source.write_text(f"# {self.today}\n- 修复日历布局\n", encoding="utf-8")
        self.authorize(source)
        check_in = self.answer_check_in("复习了数学")
        self.bridge.drop_before_diary = True
        self.button(check_in, "结束打卡").invoke()
        diary = self.open_diary(check_in)
        self.wait_for(lambda: "未连接" in self.label_text(diary))
        original = self.bridge.diary_requests[0]
        self.assertIn("日历布局", original[2])

        self.revoke_only_source()
        self.bridge.online = True
        self.button(diary, "重试写日记").invoke()
        self.wait_for(lambda: bool(self.text(diary)))

        self.assertEqual(len(self.bridge.diary_requests), 2)
        replacement = self.bridge.diary_requests[1]
        self.assertNotEqual(replacement[0], original[0])
        self.assertIn("尚未授权工作来源", self.label_text(diary))
        self.assertNotIn("日历布局", replacement[2])
        self.assertIn("复习了数学", replacement[2])

    def test_recovering_a_received_diary_after_revocation_requires_no_new_post(self):
        source = self.storage / "selected-work.md"
        source.write_text(f"# {self.today}\n- 修复日历布局\n", encoding="utf-8")
        self.authorize(source)
        check_in = self.answer_check_in("复习了数学")
        self.bridge.drop_after_diary = True
        self.button(check_in, "结束打卡").invoke()
        diary = self.open_diary(check_in)
        self.wait_for(lambda: "未连接" in self.label_text(diary))

        self.revoke_only_source()
        self.bridge.online = True
        self.button(diary, "重试写日记").invoke()
        self.wait_for(lambda: bool(self.text(diary)))
        self.assertEqual(len(self.bridge.diary_requests), 1)

    def test_editing_an_authorized_file_preserves_an_unreceived_diary_request(self):
        source = self.storage / "selected-work.md"
        source.write_text(f"# {self.today}\n- 修复日历布局\n", encoding="utf-8")
        self.authorize(source)
        check_in = self.answer_check_in("复习了数学")
        self.bridge.drop_before_diary = True
        self.button(check_in, "结束打卡").invoke()
        diary = self.open_diary(check_in)
        self.wait_for(lambda: "未连接" in self.label_text(diary))

        source.write_text(f"# {self.today}\n- 完成改过的计划\n", encoding="utf-8")
        self.bridge.online = True
        self.button(diary, "重试写日记").invoke()
        self.wait_for(lambda: bool(self.text(diary)))
        self.assertEqual(len(self.bridge.diary_requests), 2)
        self.assertEqual(self.bridge.diary_requests[0][:3], self.bridge.diary_requests[1][:3])


if __name__ == "__main__":
    unittest.main()
