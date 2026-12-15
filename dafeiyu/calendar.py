import calendar
from datetime import date, timedelta
import json
from queue import Empty, Queue
import threading
import tkinter as tk
from tkinter import ttk

from .check_in_window import CheckInWindow
from .check_ins import CheckInStore
from .conversation import ConversationWindow
from .diary import DiaryStore
from .diary_window import DiaryWindow
from .free_chat import FreeChatStore
from .lingchat import BridgeActionError, BridgeUnavailable
from .stickers import StickerPack, choose_archive, gif_frames
from .theme import Meadow, apply_theme
from .windows import window_rect
from .work_source_settings import WorkSourceSettings
from .work_sources import WorkSources


class CalendarWindow:
    """The floating calendar and its LingChat controls."""

    def __init__(self, root, bridge, *, work_source_config=None, check_in_path=None, sticker_folder=None, today=date.today):
        self.root = root
        self.bridge = bridge
        self.work_sources = WorkSources(work_source_config)
        self.work_source_settings = None
        self.local_today = today
        self.check_ins = CheckInStore(check_in_path)
        self.sticker_pack = root.sticker_pack = StickerPack(sticker_folder)
        self.check_in_windows = {}
        self.diaries = DiaryStore(self.check_ins.path)
        self.diary_windows = {}
        self.today = self.local_today()
        self.month = self.today.replace(day=1)
        self.status = None
        self.conversation = None
        self.active_action = None
        self.connection_text = tk.StringVar(root, "正在查找 LingChat 桥接版…")
        self.action_text = tk.StringVar(root)
        self.month_text = tk.StringVar(root)
        self.affection = tk.StringVar(root)
        self.results = Queue()
        self.timers = {}
        self.pending_action = None
        self.pending_dock = None
        self.last_dock = None
        self.rollover_hide_pending = False
        self.check_in_after_rollover = None

        root.title("大肥鱼也要去学习？")
        root.attributes("-topmost", True)
        root.resizable(False, False)
        apply_theme(root)
        self.build()
        self.render_month()
        root.bind("<Configure>", self.schedule_dock)
        root.bind("<Destroy>", self.cancel_timers)
        self.schedule(30, self.poll_results)
        self.schedule(60, self.refresh_connection)
        self.schedule(15_000, self.refresh_date)

    def schedule(self, delay, callback):
        self.timers[callback] = self.root.after(delay, callback)

    def cancel_timers(self, event):
        if event.widget is self.root:
            for timer in self.timers.values():
                self.root.after_cancel(timer)
            self.timers.clear()

    def build(self):
        body = ttk.Frame(self.root, padding=12)
        body.grid(sticky="nsew")
        self.meadow = Meadow(body)
        self.meadow.grid(sticky="ew", pady=(0, 10))
        header = ttk.Frame(body)
        header.grid(sticky="ew", pady=(0, 8))
        header.columnconfigure(1, weight=1)
        ttk.Button(header, text="‹", width=3, command=lambda: self.move_month(-1)).grid(row=0, column=0)
        ttk.Label(header, textvariable=self.month_text, anchor="center", style="Heading.TLabel").grid(row=0, column=1, sticky="ew")
        self.next_month_button = ttk.Button(header, text="›", width=3, command=lambda: self.move_month(1))
        self.next_month_button.grid(row=0, column=2)
        ttk.Button(header, text="今天", width=5, command=self.show_today).grid(row=0, column=3, padx=(5, 0))

        grid = ttk.Frame(body)
        grid.grid(sticky="ew")
        self.days = []
        for column, weekday in enumerate("一二三四五六日"):
            grid.columnconfigure(column, weight=1, uniform="days")
            ttk.Label(grid, text=weekday, anchor="center", style="Small.TLabel").grid(row=0, column=column, sticky="ew", pady=(0, 4))
        for index in range(42):
            row = index // 7 + 1
            grid.rowconfigure(row, minsize=37)
            day = ttk.Button(grid, width=5, style="Day.TButton")
            day.grid(row=row, column=index % 7, sticky="nsew", padx=2, pady=2)
            self.days.append(day)

        ttk.Separator(body).grid(sticky="ew", pady=8)
        primary = ttk.Frame(body)
        primary.grid(sticky="ew")
        self.check_in_button = ttk.Button(primary, text="今日打卡", command=self.open_today_check_in, style="Action.TButton")
        self.check_in_button.pack(side="left")
        self.chat_button = ttk.Button(primary, text="自由聊天", command=self.open_conversation)
        self.chat_button.pack(side="left", padx=(7, 0))
        ttk.Label(primary, textvariable=self.affection, style="Small.TLabel").pack(side="right")
        actions = ttk.Frame(body)
        actions.grid(sticky="ew", pady=(7, 0))
        self.character_button = ttk.Button(actions, text="连接并显示大肥鱼", command=self.toggle_character)
        self.character_button.pack(side="left")
        self.settings_button = ttk.Button(actions, text="LingChat 设置", command=self.open_settings)
        self.settings_button.pack(side="left", padx=(6, 0))
        options = ttk.Frame(body)
        options.grid(sticky="ew", pady=(6, 0))
        ttk.Button(options, text="工作来源设置", command=self.open_work_source_settings).pack(side="left")
        ttk.Button(options, text="导入表情包", command=self.import_stickers).pack(side="left", padx=(6, 0))
        ttk.Label(body, textvariable=self.connection_text, wraplength=385, style="Small.TLabel").grid(sticky="w", pady=(6, 0))
        ttk.Label(body, textvariable=self.action_text, wraplength=385).grid(sticky="w")

    def import_stickers(self):
        if choose_archive(self.root, self.sticker_pack, self.action_text):
            if self.conversation is not None:
                self.conversation.rendered_messages = None
                self.conversation.render()
            for check_in in self.check_in_windows.values():
                check_in.rendered_messages = None
                check_in.refresh()

    def is_today_unlocked(self):
        return self.check_ins.get(self.local_today()) is not None

    def refresh_conversation_controls(self):
        self.chat_button.state(["!disabled" if self.is_today_unlocked() else "disabled"])
        if self.conversation is not None:
            self.conversation.refresh()

    def open_conversation(self):
        self.update_today()
        if not self.is_today_unlocked():
            return
        if self.conversation is None:
            self.conversation = ConversationWindow(
                self.root, self.bridge, FreeChatStore(self.check_ins.path), self.is_today_unlocked,
            )
        self.conversation.show()

    def open_today_check_in(self):
        self.show_today()
        self.open_check_in(self.today)

    def check_in_greeting(self, day):
        greeting = (
            f"今天是 {day.isoformat()}，玩家刚点击今日打卡。"
            "请以大肥鱼的口吻问候，并自然地问一个关于今天生活或学习的开放问题。"
        )

        history = self.check_ins.before(day)
        if not history:
            return greeting
        previous = history[0]
        missed_days = (day - previous.day).days - 1
        if missed_days == 1:
            return greeting + "玩家连续漏打卡一天。先关心地问昨天是不是忘了打卡，再聊今天。不要责备。"
        if missed_days >= 2:
            return greeting + (
                "玩家连续漏打卡两天或以上。只在开场用一次角色已有的、适合闹别扭的表情，"
                "带点小别扭地表达想念。说几句后在这次问候里恢复平时的语气和表情，再问起今天。"
            )
        if not previous.finished:
            greeting += "昨天的打卡尚未结束。先自然接续昨天的话题，再聊今天。"
            last_line = next(
                (turn.lines[-1].text for turn in reversed(previous.turns) if turn.lines), "",
            )
            answers = previous.answers
            if last_line or answers:
                topic = {
                    "大肥鱼上次说": last_line[:1000],
                    "玩家上次回答": answers[-1].answer[:2000] if answers else "",
                }
                greeting += "下面的对话只用于找回话题：" + json.dumps(topic, ensure_ascii=False)
        return greeting

    def open_check_in(self, day):
        record = self.check_ins.get(day)
        is_new = record is None
        if is_new:
            if day != self.local_today():
                return
            self.check_ins.start(day, self.check_in_greeting(day))
            self.render_month()
            sticker = self.sticker_pack.catalog().get("开心")
            frames = gif_frames(self.root, sticker, size=78) if sticker else []
            self.meadow.popup("大肥鱼好感度 +1", frames)
        if day not in self.check_in_windows:
            self.check_in_windows[day] = CheckInWindow(
                self.root, self.bridge, self.check_ins, day, self.local_today,
                self.check_in_finished, self.render_month,
            )
            ttk.Button(
                self.check_in_windows[day].window, text="大肥鱼的日记",
                command=lambda: self.diary_window(day).show(),
            ).grid(row=3, column=0, sticky="w", padx=10, pady=(0, 10))
        check_in = self.check_in_windows[day]
        # Let the old role close before the new greeting opens it again.
        if day == self.today and self.rollover_hide_pending:
            self.check_in_after_rollover = (check_in, not is_new)
        else:
            check_in.show(retry=not is_new)

    def diary_window(self, day):
        if day not in self.diary_windows:
            self.diary_windows[day] = DiaryWindow(
                self.root, day, self.bridge, self.check_ins, self.work_sources, self.diaries,
            )
        return self.diary_windows[day]

    def check_in_finished(self, day):
        self.render_month()
        self.diary_window(day).generate()

    def render_month(self):
        self.month_text.set(f"{self.month:%Y 年 %m 月}")
        self.affection.set(f"♡ 好感度 {self.check_ins.days_checked_in()}")
        weeks = calendar.Calendar().monthdayscalendar(self.month.year, self.month.month)
        numbers = [day for week in weeks for day in week]
        last_day = calendar.monthrange(self.month.year, self.month.month)[1]
        last = self.month.replace(day=last_day)
        unlocked = self.check_ins.days_between(self.month, last)
        moods = self.check_ins.confirmed_moods(self.month, last)
        for index, cell in enumerate(self.days):
            number = numbers[index] if index < len(numbers) else 0
            day = self.month.replace(day=number) if number else None
            cell.configure(style="Today.TButton" if day == self.today else "Day.TButton")
            if day in unlocked:
                label = f"{number}\n{moods[day]}/10" if day in moods else str(number)
                cell.configure(text=label, command=lambda selected=day: self.open_check_in(selected))
                cell.state(["!disabled"])
            else:
                cell.configure(text="■" if number else "")
                cell.state(["disabled"])
        self.refresh_conversation_controls()
        self.refresh_character_control()

    def move_month(self, offset):
        if offset > 0:
            self.month = (self.month.replace(day=28) + timedelta(days=4)).replace(day=1)
        else:
            self.month = (self.month - timedelta(days=1)).replace(day=1)
        self.render_month()

    def show_today(self):
        self.update_today(show_current_month=True)

    def refresh_date(self):
        self.update_today()
        self.schedule(15_000, self.refresh_date)

    def update_today(self, *, show_current_month=False):
        current = self.local_today()
        changed = self.today != current
        self.today = current
        if show_current_month:
            self.month = current.replace(day=1)
        if changed or show_current_month:
            self.render_month()
        if changed:
            if self.check_ins.get(current) is None:
                self.rollover_hide_pending = True
            for check_in in self.check_in_windows.values():
                check_in.refresh()

    def refresh_character_control(self):
        busy = self.pending_action is not None or self.active_action in ("character", "settings")
        visible = self.status and self.status.character_visible
        allowed = visible or self.is_today_unlocked()
        self.character_button.state(["!disabled" if allowed and not busy else "disabled"])

    def toggle_character(self):
        visible = not (self.status and self.status.character_visible)
        if visible and not self.is_today_unlocked():
            self.refresh_character_control()
            return
        bounds = window_rect(self.root) if visible else None

        def toggle():
            if visible:
                self.ensure_connection()
            return self.bridge.character(visible=visible, calendar=bounds)

        self.queue_action("character", toggle, "正在连接…", bounds)

    def open_settings(self):
        def open_settings():
            self.ensure_connection()
            return self.bridge.settings()

        self.queue_action("settings", open_settings, "正在打开设置…")

    def open_work_source_settings(self):
        if self.work_source_settings and self.work_source_settings.winfo_exists():
            self.work_source_settings.lift()
            self.work_source_settings.focus_set()
            return
        self.work_source_settings = WorkSourceSettings(self.root, self.work_sources, self.local_today)

    def queue_action(self, action, operation, message, bounds=None):
        self.pending_action = (action, operation, bounds)
        self.action_text.set(message)
        self.character_button.state(["disabled"])
        self.settings_button.state(["disabled"])
        self.start_pending_action()

    def start_pending_action(self):
        if self.pending_action and self.submit(*self.pending_action):
            self.pending_action = None

    def ensure_connection(self):
        connect = getattr(self.bridge, "connect", self.bridge.status)
        connect()

    def refresh_connection(self):
        self.submit("status", self.bridge.status)
        self.schedule(2_000, self.refresh_connection)

    def schedule_dock(self, event):
        if event.widget is self.root:
            self.pending_dock = window_rect(self.root)

    def submit(self, action, operation, bounds=None):
        if self.active_action is not None:
            return False
        self.active_action = action

        def worker():
            try:
                self.results.put((action, bounds, operation(), None))
            except (BridgeUnavailable, BridgeActionError) as error:
                self.results.put((action, bounds, None, error))

        threading.Thread(target=worker, daemon=True).start()
        return True

    def poll_results(self):
        try:
            action, bounds, status, error = self.results.get_nowait()
        except Empty:
            pass
        else:
            self.active_action = None
            if action in ("character", "settings"):
                self.settings_button.state(["!disabled"])
            if error is None:
                self.status = status
                if action in ("character", "settings"):
                    self.action_text.set("")
                if bounds is not None:
                    self.last_dock = bounds
            elif isinstance(error, BridgeUnavailable):
                self.status = None
                self.last_dock = None
                if action in ("character", "settings"):
                    self.action_text.set(str(error))
            else:
                self.action_text.set(str(error))
            self.render_connection()
            if action == "rollover":
                self.rollover_hide_pending = False
                if self.check_in_after_rollover is not None:
                    check_in, retry = self.check_in_after_rollover
                    self.check_in_after_rollover = None
                    if check_in.day == self.local_today():
                        check_in.show(retry=retry)

        if self.rollover_hide_pending:
            self.submit("rollover", lambda: self.bridge.character(visible=False))
        self.start_pending_action()
        bounds = self.pending_dock
        if self.status and self.status.character_visible and bounds and bounds != self.last_dock:
            self.submit("dock", lambda: self.bridge.character(calendar=bounds), bounds)
        self.schedule(30, self.poll_results)

    def render_connection(self):
        self.refresh_character_control()
        if self.status is None:
            self.connection_text.set("LingChat 桥接版未连接")
            self.character_button.configure(text="连接并显示大肥鱼")
            return
        if self.status.character_visible:
            state = "已显示大肥鱼"
            self.character_button.configure(text="隐藏大肥鱼")
        else:
            state = "LingChat 已连接" if self.status.character_ready else "LingChat 已连接，角色未就绪"
            self.character_button.configure(text="显示大肥鱼")
        if not self.status.model_configured:
            state += " · 待配置 DeepSeek"
        self.connection_text.set(state)
