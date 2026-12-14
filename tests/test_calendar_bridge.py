from threading import Event
from time import monotonic, sleep
import tkinter as tk
import unittest

from dafeiyu.calendar import CalendarWindow
from dafeiyu.lingchat import BridgeStatus, BridgeUnavailable


class DemoBridge:
    def __init__(self):
        self.visible = False
        self.calendar = None

    def status(self):
        return BridgeStatus(model_configured=False, character_ready=True, character_visible=self.visible)

    def character(self, *, visible=None, calendar=None):
        if calendar is not None:
            self.calendar = calendar
        if visible is not None:
            self.visible = visible
        return self.status()


class CalendarWindowTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)

    def wait_for(self, condition):
        deadline = monotonic() + 3
        while monotonic() < deadline:
            self.root.update()
            if condition():
                return
            sleep(0.01)
        self.fail("The calendar window did not display the expected result")

    def test_can_show_the_character_before_configuring_deepseek(self):
        window = CalendarWindow(self.root, DemoBridge())

        window.character_button.invoke()

        self.wait_for(lambda: "已显示大肥鱼" in window.connection_text.get())
        self.assertIn("待配置 DeepSeek", window.connection_text.get())
        self.assertTrue(self.root.attributes("-topmost"))



    def test_settings_click_during_connection_check_is_honored(self):
        class SlowBridge(DemoBridge):
            def __init__(self):
                super().__init__()
                self.poll_started = Event()
                self.release_poll = Event()
                self.settings_opened = False

            def status(self):
                self.poll_started.set()
                self.release_poll.wait(2)
                return super().status()

            def settings(self):
                self.settings_opened = True
                return super().status()

        bridge = SlowBridge()
        self.addCleanup(bridge.release_poll.set)
        window = CalendarWindow(self.root, bridge)
        self.wait_for(bridge.poll_started.is_set)
        window.settings_button.invoke()
        bridge.release_poll.set()

        self.wait_for(lambda: bridge.settings_opened)
    def test_moving_the_calendar_repositions_the_visible_character(self):
        bridge = DemoBridge()
        window = CalendarWindow(self.root, bridge)
        self.root.geometry("+100+120")
        self.root.update()
        window.character_button.invoke()
        self.wait_for(lambda: bridge.visible and "已显示大肥鱼" in window.connection_text.get())
        before = bridge.calendar

        self.root.geometry("+140+170")

        self.wait_for(lambda: bridge.calendar != before)
        self.assertEqual(bridge.calendar["left"] - before["left"], 40)
        self.assertEqual(bridge.calendar["top"] - before["top"], 50)

    def test_can_browse_months_when_the_bridge_is_unavailable(self):
        class OfflineBridge:
            def status(self):
                raise BridgeUnavailable("未连接 LingChat 桥接版，请启动后重试。")

        window = CalendarWindow(self.root, OfflineBridge())
        before = window.month_text.get()

        window.character_button.invoke()
        self.wait_for(lambda: "未连接" in window.connection_text.get())
        window.next_month_button.invoke()

        self.assertNotEqual(window.month_text.get(), before)


if __name__ == "__main__":
    unittest.main()
