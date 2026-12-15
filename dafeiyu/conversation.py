from queue import Empty, Queue
import sqlite3
from threading import Event, Thread
import tkinter as tk
from tkinter import ttk

from .lingchat import BridgeActionError, BridgeUnavailable
from .stickers import MARKER, StickerPack, StickerPicker, choose_archive, gif_frames, role_sticker
from .theme import GREEN, INK, PAPER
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
        self.window.configure(background=PAPER)
        self.window.withdraw()
        self.window.title(title)
        self.window.protocol("WM_DELETE_WINDOW", self.window.withdraw)
        self.window.bind("<Destroy>", self.cancel_poll)
        self.window.columnconfigure(0, weight=1)
        self.window.rowconfigure(0, weight=1)

        self.transcript = tk.Text(self.window, width=46, height=13, wrap="word", state="disabled", relief="flat",
                                  padx=12, pady=9, spacing2=3, background="#fffaf0", foreground=INK)
        self.transcript.tag_configure("speaker", foreground=GREEN, font=("Microsoft YaHei UI", 9, "bold"))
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
        self.sticker_button = ttk.Button(self.controls, text="表情包", command=self.open_stickers)
        self.sticker_button.grid(row=0, column=3, padx=(6, 0))
        self.sticker_pack = getattr(root, "sticker_pack", None) or StickerPack()
        self.sticker_picker = None
        self.sticker_timer = None
        self.sticker_images = []
        self.rendered_messages = None

        self.results = Queue()
        self.request_closed = Event()
        self.sending = False
        self.poll_timer = None

    def show(self):
        self.window.deiconify()
        self.window.lift()
        self.entry.focus_set()
        if self.sticker_timer is None and self.sticker_images:
            self.sticker_timer = self.window.after(145, self.animate_stickers, 1)

    def open_stickers(self):
        if self.entry.instate(["disabled"]):
            return
        if self.sticker_picker is not None and self.sticker_picker.winfo_exists():
            self.sticker_picker.lift()
            return
        if not self.sticker_pack.catalog():
            self.status.set("请先导入 ai-biaoqingbao 的大肥鱼 ZIP。")
            if not choose_archive(self.window, self.sticker_pack, self.status):
                return
        self.sticker_picker = StickerPicker(self.window, self.sticker_pack, self.add_sticker)

    def add_sticker(self, label):
        if not self.entry.instate(["disabled"]):
            cursor = self.entry.index("insert")
            self.entry.insert(cursor, f"[表情：{label}]")
            self.entry.focus_set()

    def render_transcript(self, turns):
        messages = []
        for turn in turns:
            if turn.text is not None:
                messages.append(("你", turn.text, None))
            for index, line in enumerate(turn.lines):
                sticker = role_sticker(turn.lines) if index == len(turn.lines) - 1 else None
                messages.append(("大肥鱼", f"[{line.emotion}] {line.text}", sticker))
        if messages == self.rendered_messages:
            return
        self.rendered_messages = messages
        self.cancel_stickers()
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", "end")
        self.sticker_images.clear()
        catalog = self.sticker_pack.catalog()
        photos = {}
        for index, (speaker, body, sticker) in enumerate(messages):
            if index:
                self.transcript.insert("end", "\n\n")
            self.transcript.insert("end", f"{speaker}  ", "speaker")
            self.transcript.insert("end", body)
            labels = list(dict.fromkeys(MARKER.findall(body)))[:4] if speaker == "你" else [sticker]
            for label in labels:
                if label not in catalog:
                    continue
                frame_limit = 12 if index >= len(messages) - 4 else 1
                key = label, frame_limit
                if key not in photos:
                    photos[key] = gif_frames(self.window, catalog[label], frame_limit=frame_limit)
                frames = photos[key]
                if frames:
                    self.transcript.insert("end", "\n")
                    image = self.transcript.image_create("end", image=frames[0], padx=4, pady=3)
                    self.sticker_images.append((image, frames))
        self.transcript.configure(state="disabled")
        self.transcript.see("end")
        if any(len(frames) > 1 for _, frames in self.sticker_images):
            self.sticker_timer = self.window.after(145, self.animate_stickers, 1)

    def animate_stickers(self, index):
        self.sticker_timer = None
        if not self.window.winfo_viewable():
            return
        for name, frames in self.sticker_images:
            if len(frames) > 1:
                self.transcript.image_configure(name, image=frames[index % len(frames)])
        if any(len(frames) > 1 for _, frames in self.sticker_images):
            self.sticker_timer = self.window.after(145, self.animate_stickers, index + 1)

    def cancel_stickers(self):
        if self.sticker_timer is not None:
            self.window.after_cancel(self.sticker_timer)
            self.sticker_timer = None

    def schedule_poll(self):
        self.poll_timer = self.window.after(30, self.poll)

    def cancel_poll(self, event):
        if event.widget is self.window:
            self.stop_request()
            self.cancel_stickers()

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
        self.sticker_button.state(["!disabled" if can_chat and not self.pending else "disabled"])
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
        self.render_transcript(history)
        self.refresh()
