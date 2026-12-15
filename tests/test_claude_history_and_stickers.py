from base64 import b64decode
from datetime import date
import gc
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from dafeiyu.calendar import CalendarWindow
from dafeiyu.lingchat import BridgeUnavailable
from dafeiyu.stickers import StickerPack
from dafeiyu.work_sources import WorkSources


DAY = date(2026, 12, 15)
GIF = b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")


class OfflineBridge:
    def status(self):
        raise BridgeUnavailable("离线")


class CompanionFeaturesTest(unittest.TestCase):
    def test_claude_history_streams_large_files_and_refreshes_without_sending_content(self):
        with TemporaryDirectory() as temporary:
            base = Path(temporary)
            claude = base / ".claude" / "projects"
            nested = claude / "test-project" / "subagents"
            nested.mkdir(parents=True)
            log = nested / "conversation.jsonl"
            settings = WorkSources(base / "work-sources.json")

            def append(day, kind, content):
                with log.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps({
                        "type": kind, "timestamp": f"{day}T12:00:00", "sessionId": "session",
                        "message": {"content": content},
                    }) + "\n")

            append("2026-12-14", "user", "x" * (2 * 1024 * 1024))
            with log.open("a", encoding="utf-8") as stream:
                stream.write("{broken line}\n")
            append(DAY, "user", "private raw chat content")
            append(DAY, "assistant", [
                {"type": "tool_use", "id": "1", "name": "Bash", "input": {"command": "pytest C:/secret"}},
                {"type": "tool_use", "id": "1", "name": "Bash", "input": {"command": "pytest C:/secret"}},
            ])
            with patch("dafeiyu.work_sources.CLAUDE_PROJECTS", claude):
                another_project = base / "separate-project"
                another_project.mkdir()
                settings.select_project(another_project)
                self.assertEqual(settings.day_summary(DAY).status, "not_configured")
                settings.authorize_claude()
                summary = settings.day_summary(DAY).summary
                self.assertIn("1 个活跃会话", summary)
                self.assertIn("运行测试 1 次", summary)
                self.assertNotIn("secret", summary)
                self.assertNotIn("private", summary)
                append(DAY, "assistant", [{"type": "tool_use", "id": "2", "name": "Edit"}])
                self.assertIn("编辑文件 1 次", settings.day_summary(DAY).summary)
                settings.revoke(claude)
                self.assertEqual(settings.day_summary(DAY).status, "not_configured")

    def test_imported_sticker_displays_on_first_check_in_and_draft(self):
        self.addCleanup(gc.collect)
        with TemporaryDirectory() as temporary:
            base = Path(temporary)
            zipped = base / "pack.zip"
            with ZipFile(zipped, "w") as pack:
                pack.writestr("002-开心.gif", GIF)
                pack.writestr("003-困了.gif", GIF)
                pack.writestr("../001-外部.gif", GIF)
            pack = StickerPack(base / "stickers")
            self.assertEqual(pack.install(zipped), 2)
            self.assertFalse((base / "001-外部.gif").exists())
            root = tk.Tk()
            try:
                app = CalendarWindow(root, OfflineBridge(), today=lambda: DAY, sticker_folder=pack.folder,
                                     check_in_path=base / "days.sqlite3")
                root.update()
                app.check_in_button.invoke()
                root.update()
                self.assertEqual(app.affection.get(), "♡ 好感度 1")
                self.assertTrue(app.meadow.frames)
                self.assertTrue(app.meadow.find_withtag("popup"))
                app.check_in_button.invoke()
                self.assertEqual(app.check_ins.days_checked_in(), 1)
                chat = app.check_in_windows[DAY]
                self.assertEqual(chat.sticker_pack.catalog()["开心"].number, 2)
                app.open_conversation()
                app.conversation.open_stickers()
                picker = app.conversation.sticker_picker
                first_image = str(picker.preview.cget("image"))
                picker.options.selection_clear(0, "end")
                picker.options.selection_set(1)
                picker.load_preview()
                self.assertNotEqual(str(picker.preview.cget("image")), first_image)
                picker.options.selection_clear(0, "end")
                picker.options.selection_set(0)
                picker.load_preview()
                picker.add()
                self.assertIn("[表情：开心]", app.conversation.draft.get())
                app.conversation.render_transcript([SimpleNamespace(
                    text=app.conversation.draft.get(),
                    lines=[SimpleNamespace(text="今天一起学习吧！", emotion="开心")],
                )])
                self.assertEqual(len(app.conversation.transcript.image_names()), 2)
            finally:
                root.destroy()
