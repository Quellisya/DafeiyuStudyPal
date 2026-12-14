from queue import Empty, Queue
from threading import Thread
from time import sleep
import tkinter as tk
from tkinter import ttk
from uuid import uuid4

from .lingchat import BridgeActionError, BridgeUnavailable
from .windows import window_rect


def follow_turn(bridge, turn_id, on_update, *, prepare=None, **request):
    """Follow a turn on a worker, reporting each snapshot to the caller."""
    if prepare is not None:
        prepare()
    snapshot = bridge.start_turn(turn_id, **request)
    on_update(snapshot)
    while not snapshot.finished:
        sleep(0.25)
        snapshot = bridge.turn(turn_id)
        on_update(snapshot)


class ConversationWindow:
    def __init__(self, root, bridge):
        self.root = root
        self.bridge = bridge
        self.window = tk.Toplevel(root)
        self.window.withdraw()
        self.window.title("和大肥鱼聊天")
        self.window.protocol("WM_DELETE_WINDOW", self.window.withdraw)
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
        controls = ttk.Frame(self.window)
        controls.grid(row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 10))
        controls.columnconfigure(0, weight=1)
        self.draft = tk.StringVar(self.window)
        self.entry = ttk.Entry(controls, textvariable=self.draft)
        self.entry.grid(row=0, column=0, sticky="ew")
        self.entry.bind("<Return>", lambda _: self.send())
        self.send_button = ttk.Button(controls, text="发送", command=self.send)
        self.send_button.grid(row=0, column=1, padx=(6, 0))

        self.results = Queue()
        self.pending = None
        self.written_lines = set()
        self.sending = False

    def show(self):
        self.window.deiconify()
        self.window.lift()
        self.entry.focus_set()

    def send(self):
        if self.sending:
            return
        text = self.draft.get().strip()
        retry = self.pending is not None
        if not retry:
            if not text:
                return
            self.pending = (uuid4().hex, text)
            self.draft.set("")
            self.written_lines.clear()
            self.append(f"你  {text}")
        turn_id, text = self.pending
        self.sending = True
        self.send_button.state(["disabled"])
        self.status.set("正在等待大肥鱼回复…")
        bounds = window_rect(self.root)

        def prepare():
            connect = getattr(self.bridge, "connect", self.bridge.status)
            status = connect()
            if not status.character_visible:
                self.bridge.character(visible=True, calendar=bounds)

        def run():
            try:
                follow_turn(self.bridge, turn_id, self.results.put, prepare=prepare,
                            text=text, retry=retry)
            except (BridgeUnavailable, BridgeActionError) as error:
                self.results.put(error)

        Thread(target=run, daemon=True).start()
        self.window.after(30, self.poll)

    def poll(self):
        while self.sending:
            try:
                result = self.results.get_nowait()
            except Empty:
                self.window.after(30, self.poll)
                return
            if isinstance(result, Exception):
                self.finish(str(result), retry=True)
                return

            for line in result.lines:
                if line.index not in self.written_lines:
                    self.append(f"大肥鱼  [{line.emotion}] {line.text}")
                    self.written_lines.add(line.index)
            if result.finished:
                if result.state == "failed":
                    self.finish(result.error or "大肥鱼未能回复，请重试。", retry=True)
                elif result.presentation == "failed":
                    self.finish("已收到回复。角色窗未能完成演出。")
                else:
                    missing = sum(line.voice == "unavailable" for line in result.lines)
                    self.finish("语音不可用，文字和表情已显示。" if missing == len(result.lines)
                                else "部分台词无配音。" if missing else "已回复。")
            elif result.lines:
                self.status.set("大肥鱼正在说话…")

    def finish(self, message, *, retry=False):
        self.status.set(message)
        self.sending = False
        self.send_button.configure(text="重试" if retry else "发送")
        self.send_button.state(["!disabled"])
        if not retry:
            self.pending = None

    def append(self, text):
        self.transcript.configure(state="normal")
        self.transcript.insert("end", f"{text}\n\n")
        self.transcript.configure(state="disabled")
        self.transcript.see("end")
