from datetime import date, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

from dafeiyu.calendar import CalendarWindow
from dafeiyu.lingchat import BridgeUnavailable


class OfflineBridge:
    def status(self):
        raise BridgeUnavailable("未连接 LingChat 桥接版")


class WorkSourceSettingsTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.addCleanup(lambda: self.root.destroy())
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.config = self.project / "work-sources.json"
        self.today = date.today()
        self.yesterday = self.today - timedelta(days=1)

    def find(self, parent, widget_type, text=None):
        candidates = list(parent.winfo_children())
        while candidates:
            widget = candidates.pop(0)
            if isinstance(widget, widget_type) and (text is None or widget.cget("text") == text):
                return widget
            candidates.extend(widget.winfo_children())
        self.fail(f"找不到 {text or widget_type.__name__}")

    def open_settings(self):
        self.find(self.root, ttk.Button, "工作来源设置").invoke()
        self.root.update()
        return self.find(self.root, tk.Toplevel)

    def preview(self, settings, source):
        entry = self.find(settings, ttk.Entry)
        entry.delete(0, tk.END)
        entry.insert(0, str(source))
        self.find(settings, ttk.Button, "预览今天").invoke()
        return self.find(settings, tk.Text).get("1.0", "end-1c")

    def test_preview_and_rejection_keep_lines_out_of_day_summary(self):
        window = CalendarWindow(self.root, OfflineBridge(), work_source_config=self.config)
        source = self.project / "work.md"
        source.write_text(
            f"# {self.yesterday}\n- 修复昨天的私人任务\n# {self.today}\n- 更新今天的测试\n",
            encoding="utf-8",
        )

        settings = self.open_settings()
        preview = self.preview(settings, source)

        self.assertIn("更新今天的测试", preview)
        self.assertNotIn("昨天的私人任务", preview)
        self.assertEqual(window.work_sources.day_summary(self.today).status, "not_configured")

        self.find(settings, ttk.Button, "拒绝此来源").invoke()

        self.assertEqual(window.work_sources.day_summary(self.today).status, "not_configured")
        self.assertNotIn("更新今天的测试", self.find(settings, tk.Text).get("1.0", "end-1c"))


    def test_confirmation_reuses_a_local_work_summary_after_restarting(self):
        window = CalendarWindow(self.root, OfflineBridge(), work_source_config=self.config)
        source = self.project / "secret-project.log"
        source.write_text(
            f"[{self.today}] 修复日历日期错误；内部备注为只留在本机的记录\n",
            encoding="utf-8",
        )

        settings = self.open_settings()
        self.assertIn("只留在本机的记录", self.preview(settings, source))
        self.find(settings, ttk.Button, "授权此来源").invoke()

        summary = window.work_sources.day_summary(self.today)
        self.assertEqual(summary.status, "work_found")
        self.assertIn("日历日期错误", summary.summary)
        self.assertNotIn("只留在本机的记录", summary.summary)
        self.assertNotIn(source.name, summary.summary)

        self.root.destroy()
        self.root = tk.Tk()
        restarted = CalendarWindow(self.root, OfflineBridge(), work_source_config=self.config)
        self.assertEqual(restarted.work_sources.day_summary(self.today), summary)


    def test_switching_files_distinguishes_work_empty_and_unavailable(self):
        window = CalendarWindow(self.root, OfflineBridge(), work_source_config=self.config)
        log = self.project / "work.md"
        log.write_text(f"# {self.today}\n- 测试月历布局\n", encoding="utf-8")
        tasks = self.project / "tasks.json"
        tasks.write_text(
            json.dumps([
                {"date": str(self.today), "subject": "改进对话导航", "description": "本机任务备注", "status": "pending"},
                {"date": str(self.yesterday), "subject": "昨天的任务"},
            ], ensure_ascii=False),
            encoding="utf-8",
        )
        settings = self.open_settings()

        self.preview(settings, log)
        self.find(settings, ttk.Button, "授权此来源").invoke()
        approved = self.find(settings, tk.Listbox)
        self.assertIn("有当天工作", approved.get(0))
        approved.selection_set(0)
        approved.event_generate("<<ListboxSelect>>")
        self.find(settings, ttk.Button, "撤销所选授权").invoke()
        self.assertEqual(window.work_sources.day_summary(self.today).status, "not_configured")

        preview = self.preview(settings, tasks)
        self.assertIn("本机任务备注", preview)
        self.assertNotIn("昨天的任务", preview)
        self.find(settings, ttk.Button, "授权此来源").invoke()
        summary = window.work_sources.day_summary(self.today).summary
        self.assertIn("待办：更新「对话导航」", summary)
        self.assertNotIn("月历布局", summary)
        self.assertNotIn("本机任务备注", summary)

        tasks.write_text("[]", encoding="utf-8")
        self.find(settings, ttk.Button, "刷新今天").invoke()
        self.assertIn("无当天记录", approved.get(0))
        self.assertEqual(window.work_sources.day_summary(self.today).status, "no_work")

        tasks.unlink()
        self.find(settings, ttk.Button, "刷新今天").invoke()
        self.assertIn("暂时不可用", approved.get(0))
        self.assertEqual(window.work_sources.day_summary(self.today).status, "unavailable")

    def test_selecting_a_claude_project_limits_file_preview_and_authorization(self):
        CalendarWindow(self.root, OfflineBridge(), work_source_config=self.config)
        project = self.project / "selected-claude-project"
        project.mkdir()
        inside = project / "work.md"
        inside.write_text(f"# {self.today}\n- 更新选定项目\n", encoding="utf-8")
        outside = self.project / "other-work.md"
        outside.write_text(f"# {self.today}\n- 更新其它项目\n", encoding="utf-8")

        settings = self.open_settings()
        with patch("dafeiyu.work_source_settings.filedialog.askdirectory", return_value=str(project)):
            self.find(settings, ttk.Button, "选择 Claude 项目…").invoke()
        self.assertEqual(self.preview(settings, outside), "")
        self.assertTrue(self.find(settings, ttk.Button, "授权此来源").instate(["disabled"]))
        self.assertIn("更新选定项目", self.preview(settings, inside))
        self.find(settings, ttk.Button, "授权此来源").invoke()

        settings.destroy()
        settings = self.open_settings()
        self.assertEqual(self.preview(settings, outside), "")
        self.assertIn(str(inside), self.find(settings, tk.Listbox).get(0))


if __name__ == "__main__":
    unittest.main()
