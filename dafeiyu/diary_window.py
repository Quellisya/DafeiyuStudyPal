from queue import Empty, Queue
import sqlite3
from threading import Event, Thread
import tkinter as tk
from tkinter import ttk

from .conversation import follow_snapshot
from .diary import WORK_STATUS, diary_instruction
from .lingchat import BridgeActionError, BridgeUnavailable


class DiaryWindow(tk.Toplevel):
    def __init__(self, root, day, bridge, check_ins, work_sources, store):
        super().__init__(root)
        self.withdraw()
        self.title(f"{day:%Y 年 %m 月 %d 日} · 大肥鱼的日记")
        self.protocol("WM_DELETE_WINDOW", self.withdraw)
        self.bind("<Destroy>", self.cancel_poll)
        self.day = day
        self.bridge = bridge
        self.check_ins = check_ins
        self.work_sources = work_sources
        self.store = store
        self.results = Queue()
        self.closed = Event()
        self.generating = False
        self.poll_timer = None
        self.error = ""

        body = ttk.Frame(self, padding=10)
        body.grid(sticky="nsew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)
        body.columnconfigure(0, weight=1)

        self.work_status = tk.StringVar(self)
        ttk.Label(body, textvariable=self.work_status).grid(row=0, column=0, sticky="w")
        self.diary_text = tk.Text(body, width=49, height=15, wrap="word", state="disabled")
        self.diary_text.grid(row=1, column=0, sticky="nsew", pady=6)
        scrollbar = ttk.Scrollbar(body, command=self.diary_text.yview)
        scrollbar.grid(row=1, column=1, sticky="ns", pady=6)
        self.diary_text.configure(yscrollcommand=scrollbar.set)
        self.status = tk.StringVar(self)
        ttk.Label(body, textvariable=self.status, wraplength=340).grid(row=2, column=0, sticky="w")
        self.generate_button = ttk.Button(body, command=self.generate)
        self.generate_button.grid(row=3, column=0, sticky="w", pady=(6, 0))

    def show(self):
        self.render()
        self.deiconify()
        self.lift()

    def generate(self):
        check_in = self.check_ins.get(self.day)
        if self.generating or not check_in or not check_in.finished:
            return
        diary = self.store.get(self.day)
        if diary and diary.text:
            return
        self.generating = True
        self.error = ""
        self.render()

        day, bridge, store, work_sources = self.day, self.bridge, self.store, self.work_sources
        report = self.results.put
        closed = self.closed

        def run():
            try:
                save_diary(bridge, store, work_sources, check_in, closed)
            except (BridgeUnavailable, BridgeActionError) as error:
                report(str(error))
            except (OSError, sqlite3.Error):
                report("无法保存日记，请重试。")
            else:
                report("")

        Thread(target=run, daemon=True).start()
        self.poll_timer = self.after(30, self.poll)

    def poll(self):
        self.poll_timer = None
        try:
            self.error = self.results.get_nowait()
        except Empty:
            self.poll_timer = self.after(30, self.poll)
        else:
            self.generating = False
            self.render()

    def cancel_poll(self, event):
        if event.widget is self:
            self.closed.set()
            if self.poll_timer is not None:
                self.after_cancel(self.poll_timer)
                self.poll_timer = None

    def render(self):
        diary = self.store.get(self.day)
        check_in = self.check_ins.get(self.day)
        text = diary.text if diary and diary.text else ""
        if text != self.diary_text.get("1.0", "end-1c"):
            self.diary_text.configure(state="normal")
            self.diary_text.delete("1.0", "end")
            self.diary_text.insert("1.0", text)
            self.diary_text.configure(state="disabled")
        self.work_status.set(WORK_STATUS[diary.work_status] if diary else "")
        self.generate_button.configure(text="重试写日记" if diary else "补写日记")
        self.generate_button.state(["disabled"] if (
            self.generating or text or not check_in or not check_in.finished
        ) else ["!disabled"])
        if text:
            status = "日记已保存。"
        elif self.generating:
            status = "大肥鱼正在写日记…"
        elif self.error:
            status = self.error
        elif not check_in or not check_in.finished:
            status = "结束当天打卡后可以写日记。"
        else:
            status = "这天的日记还没写好。"
        self.status.set(status)


def save_diary(bridge, store, work_sources, check_in, closed):
    day = check_in.day

    def stage(authorization, replace_id=None):
        work = authorization.day_summary(day)
        return store.stage(
            day, diary_instruction(check_in, work), work.status, authorization.active.values(),
            replace_id=replace_id,
        )

    with work_sources.locked():
        request = store.get(day)
        if request is None:
            request = stage(work_sources.authorization())
        if request.text is not None or closed.is_set():
            return

    connect = getattr(bridge, "connect", bridge.status)
    connect()

    def on_update(snapshot):
        if not snapshot.finished:
            return
        result = snapshot.result.strip() if snapshot.result else ""
        if snapshot.state != "complete" or not result:
            raise BridgeActionError(snapshot.error or "大肥鱼未能写好日记，请重试。")
        store.complete(day, snapshot.turn_id, result)

    while not closed.is_set():
        try:
            with work_sources.locked():
                request = store.get(day)
                if request.text is not None or closed.is_set():
                    return
                snapshot = _diary_receipt(bridge, request.turn_id)
                if snapshot is None or snapshot.state == "failed":
                    authorization = work_sources.authorization()
                    if request.work_grants is None:
                        # Legacy requests lack source provenance. A receipt can be
                        # recovered, but only source-free inputs can be resent.
                        can_send = request.work_status == "not_configured"
                    else:
                        can_send = set(request.work_grants).issubset(authorization.active.values())
                    if not can_send:
                        request = stage(authorization, request.turn_id)
                        if request.text is not None:
                            return
                        snapshot = None
                    if closed.is_set():
                        return
                    # Keep consent valid through every POST, including retries after busy.
                    snapshot = bridge.start_turn(
                        request.turn_id, instruction=request.instruction, background=True, retry=snapshot is not None,
                    )
        except BridgeActionError as error:
            if error.code != "busy":
                raise
            closed.wait(0.25)
        else:
            follow_snapshot(bridge, snapshot, on_update, closed)
            return


def _diary_receipt(bridge, turn_id):
    try:
        return bridge.turn(turn_id)
    except BridgeActionError as error:
        if error.code != "unknown_turn":
            raise
        return None
