from queue import Empty, Queue
import sqlite3
from threading import Event, Thread
import tkinter as tk
from tkinter import ttk

from .lingchat import BridgeActionError, BridgeUnavailable
from .windows import window_rect


def follow_turn(bridge, turn_id, on_update, *, closed, prepare=None, wait_for_slot=False,
                can_start=lambda: True, **request):
    """Follow a turn on a worker, reporting each snapshot to the caller."""
    if closed.is_set() or not can_start():
        return False
    if prepare is not None:
        prepare()
    while not closed.is_set() and can_start():
        try:
            snapshot = bridge.start_turn(turn_id, **request)
            break
        except BridgeActionError as error:
            if error.code != "busy" or not wait_for_slot:
                raise
            closed.wait(0.25)
    else:
        return False
    follow_snapshot(bridge, snapshot, on_update, closed)
    return True


def follow_snapshot(bridge, snapshot, on_update, closed):
    while not closed.is_set():
        on_update(snapshot)
        if snapshot.finished or closed.wait(0.25):
            return
        snapshot = bridge.turn(snapshot.turn_id)


def follow_background_turn(bridge, turn_id, on_update, closed, **request):
    follow_turn(bridge, turn_id, on_update, closed=closed, wait_for_slot=True, background=True, **request)


def show_role(bridge, bounds):
    connect = getattr(bridge, "connect", bridge.status)
    status = connect()
    if not status.character_visible:
        bridge.character(visible=True, calendar=bounds)


class DialogueWindow:
    def __init__(self, root, bridge, title):
        self.root = root
        self.bridge = bridge
        self.window = tk.Toplevel(root)
        self.window.withdraw()
        self.window.title(title)
        self.window.protocol("WM_DELETE_WINDOW", self.window.withdraw)
        self.window.bind("<Destroy>", self.cancel_poll)
        self.window.columnconfigure(0, weight=1)
        self.window.rowconfigure(0, weight=1)

        self.transcript = tk.Text(self.window, width=46, height=13, wrap="word", state="disabled")
        self.transcript.grid(row=0, column=0, sticky="nsew", padx=(10, 0), pady=(10, 0))
        scrollbar = ttk.Scrollbar(self.window, command=self.transcript.yview)
        scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, 10), pady=(10, 0))
        self.transcript.configure(yscrollcommand=scrollbar.set)

        self.status = tk.StringVar(self.window)
        ttk.Label(self.window, textvariable=self.status, wraplength=335).grid(
            row=1, column=0, columnspan=2, sticky="w", padx=10, pady=5
        )
        self.controls = ttk.Frame(self.window)
        self.controls.grid(row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 10))
        self.controls.columnconfigure(0, weight=1)
        self.draft = tk.StringVar(self.window)
        self.entry = ttk.Entry(self.controls, textvariable=self.draft)
        self.entry.grid(row=0, column=0, sticky="ew")
        self.entry.bind("<Return>", lambda _: self.send())
        self.send_button = ttk.Button(self.controls, text="发送", command=self.send)
        self.send_button.grid(row=0, column=1, padx=(6, 0))

        self.results = Queue()
        self.request_closed = Event()
        self.sending = False
        self.poll_timer = None

    def show(self):
        self.window.deiconify()
        self.window.lift()
        self.entry.focus_set()

    def schedule_poll(self):
        self.poll_timer = self.window.after(30, self.poll)

    def cancel_poll(self, event):
        if event.widget is self.window:
            self.stop_request()

    def start_request(self):
        self.results = Queue()
        self.request_closed = Event()
        self.sending = True
        return self.results.put, self.request_closed

    def stop_request(self):
        self.request_closed.set()
        self.sending = False
        if self.poll_timer is not None:
            self.window.after_cancel(self.poll_timer)
            self.poll_timer = None


class ConversationWindow(DialogueWindow):
    def __init__(self, root, bridge, store, can_chat):
        super().__init__(root, bridge, "和大肥鱼自由聊天")
        self.store = store
        self.can_chat = can_chat
        self.pending = None

    def show(self):
        self.render()
        super().show()

    def refresh(self):
        can_chat = self.can_chat()
        self.entry.state(["!disabled" if can_chat and not self.pending else "disabled"])
        self.send_button.state(["!disabled" if can_chat and not self.sending else "disabled"])
        self.send_button.configure(text="重试" if self.pending and not self.sending else "发送")

    def send(self):
        if self.sending or not self.can_chat():
            return
        self.render()
        pending = self.pending
        retry = pending is not None
        if not retry:
            text = self.draft.get().strip()
            if not text:
                return
            if len(text) > 8_000:
                self.status.set("一次最多发送 8000 个字符。")
                return
            pending = self.store.add_message(text)
            if pending is None:
                self.render()
                return
            self.draft.set("")

        report, closed = self.start_request()
        self.render()
        self.status.set("正在等待大肥鱼回复…")
        bounds = window_rect(self.root)
        bridge = self.bridge

        def run():
            try:
                follow_turn(
                    bridge, pending.turn_id, report, prepare=lambda: show_role(bridge, bounds),
                    text=pending.text, retry=retry, closed=closed,
                )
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
            if isinstance(result, Exception):
                self.finish(str(result))
                return

            try:
                self.store.save_snapshot(result)
            except sqlite3.Error:
                self.finish("无法保存聊天记录，请重试。")
                return
            if result.finished:
                if result.state == "failed":
                    self.finish(result.error or "大肥鱼未能回复，请重试。")
                elif result.presentation == "failed":
                    self.finish("已收到回复。角色窗未能完成演出。")
                else:
                    missing = sum(line.voice == "unavailable" for line in result.lines)
                    self.finish("语音不可用，文字和表情已显示。" if missing and missing == len(result.lines)
                                else "部分台词无配音。" if missing else "已回复。")
            elif result.lines:
                self.status.set("大肥鱼正在说话…")
                self.render()

    def finish(self, message):
        self.status.set(message)
        self.stop_request()
        self.render()

    def render(self):
        history = self.store.history()
        self.pending = history[-1] if history and not history[-1].complete else None
        messages = []
        for turn in history:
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
        self.refresh()
