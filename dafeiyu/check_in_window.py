from queue import Empty
import sqlite3
from threading import Thread
from tkinter import ttk

from .conversation import DialogueWindow, follow_turn, show_role
from .lingchat import BridgeActionError, BridgeUnavailable
from .mood import MoodPanel
from .windows import window_rect


class CheckInWindow(DialogueWindow):
    def __init__(self, root, bridge, store, day, today, on_finish, on_mood_change):
        super().__init__(root, bridge, f"{day:%Y 年 %m 月 %d 日}打卡")
        self.store = store
        self.day = day
        self.today = today
        self.on_finish = on_finish
        self.finish_button = ttk.Button(self.controls, text="结束打卡", command=self.finish_check_in)
        self.finish_button.grid(row=0, column=2, padx=(6, 0))
        self.mood_panel = MoodPanel(self.window, bridge, store, day, today, on_mood_change)

    def show(self, *, retry=True):
        record = self.store.get(self.day)
        self.render(record)
        if not self.sending and self.day == self.today() and record.pending is not None:
            self.request(record.pending, retry=retry)
        super().show()

    def send(self):
        if self.sending or self.day != self.today():
            return
        record = self.store.get(self.day)
        if record.finished:
            return
        if record.pending is not None:
            self.request(record.pending, retry=True)
            return

        text = self.draft.get().strip()
        if not text:
            return
        if len(text) > 8_000:
            self.status.set("一次最多发送 8000 个字符。")
            return
        instruction = (
            f"继续 {self.day.isoformat()} 的每日打卡。以大肥鱼的口吻回应玩家，"
            "根据回答自然地追问一个相关问题，避免重复已经聊过的内容。"
            "觉得今天聊得够多时，可以自然地建议打卡到这里，并让玩家决定是否继续。"
            "玩家在收到建议后补充内容时，继续接话。"
        )
        pending = self.store.add_answer(self.day, text, instruction)
        if pending is not None:
            self.draft.set("")
            self.request(pending, retry=False)

    def finish_check_in(self):
        if self.day == self.today() and self.store.finish(self.day):
            self.stop_request()
            self.render(self.store.get(self.day))
            self.on_finish(self.day)

    def request(self, pending, *, retry):
        report, closed = self.start_request()
        self.status.set("正在等待大肥鱼回复…")
        self.render(self.store.get(self.day))
        bounds = window_rect(self.root)
        bridge = self.bridge

        def run():
            try:
                started = follow_turn(
                    bridge, pending.turn_id, report, prepare=lambda: show_role(bridge, bounds),
                    text=pending.text, instruction=pending.instruction, retry=retry,
                    closed=closed, wait_for_slot=pending.text is None, can_start=lambda: self.day == self.today(),
                )
                if not started:
                    report(None)
            except (BridgeUnavailable, BridgeActionError) as error:
                report(error)

        Thread(target=run, daemon=True).start()
        self.schedule_poll()

    def poll(self):
        self.poll_timer = None
        while self.sending:
            try:
                result = self.results.get_nowait()
            except Empty:
                self.schedule_poll()
                return
            if result is None:
                self.stop_request()
                self.refresh()
                return
            if isinstance(result, Exception):
                self.stop_request()
                self.status.set(str(result))
                self.render(self.store.get(self.day))
                return

            try:
                record = self.store.save_snapshot(self.day, result)
            except sqlite3.Error:
                self.stop_request()
                self.status.set("无法保存打卡记录，请重试。")
                self.render(self.store.get(self.day))
                return
            if result.finished:
                self.stop_request()
                if result.state == "failed":
                    self.status.set(result.error or "大肥鱼未能回复，请重试。")
                elif result.presentation == "failed":
                    self.status.set("已收到回复。角色窗未能完成演出。")
                else:
                    missing = sum(line.voice == "unavailable" for line in result.lines)
                    self.status.set(
                        "语音不可用，文字和表情已显示。" if missing and missing == len(result.lines)
                        else "部分台词无配音。" if missing else ""
                    )
            elif result.lines:
                self.status.set("大肥鱼正在说话…")
            self.render(record)

    def render(self, record):
        messages = []
        for turn in record.turns:
            if turn.text is not None:
                messages.append(f"你  {turn.text}")
            for line in turn.lines:
                messages.append(f"大肥鱼  [{line.emotion}] {line.text}")
        rendered = "\n\n".join(messages)
        if rendered != self.transcript.get("1.0", "end-1c"):
            self.transcript.configure(state="normal")
            self.transcript.delete("1.0", "end")
            self.transcript.insert("1.0", rendered)
            self.transcript.configure(state="disabled")
            self.transcript.see("end")
        is_today = self.day == self.today()
        active = is_today and not record.finished
        self.finish_button.state(["!disabled" if active else "disabled"])
        self.send_button.state(["!disabled" if active and not self.sending else "disabled"])
        self.send_button.configure(text="重试" if record.pending and not self.sending else "发送")
        self.entry.state(["!disabled" if active and record.pending is None else "disabled"])
        if record.finished:
            self.status.set("已结束打卡")
        elif not is_today:
            self.status.set("这天的打卡尚未结束。")
        self.mood_panel.render(record)

    def refresh(self):
        self.render(self.store.get(self.day))
