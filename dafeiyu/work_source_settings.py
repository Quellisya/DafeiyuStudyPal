from pathlib import Path
from queue import Empty, Queue
import sqlite3
from threading import Thread
import tkinter as tk
from tkinter import filedialog, ttk

from .work_sources import CLAUDE_PROJECTS, claude_summary, summarize


_SOURCE_STATUS = {
    "work_found": "有当天工作", "no_work": "无当天记录",
    "unavailable": "暂时不可用", "outside_project": "不在当前项目", "claude_auto": "自动汇总 Claude 对话",
}


class WorkSourceSettings(tk.Toplevel):
    def __init__(self, parent, work_sources, local_date):
        super().__init__(parent)
        self.work_sources = work_sources
        self.local_date = local_date
        self.pending = None
        self.path = tk.StringVar(self)
        self.project = tk.StringVar(self)
        self.status = tk.StringVar(self)
        self.summary = tk.StringVar(self)
        self.source_notice = tk.StringVar(self)
        self.claude_notice = tk.StringVar(self)
        self.sources = []
        self.title("工作来源设置")
        self.transient(parent)
        self.bind("<Escape>", lambda _event: self.destroy())
        self.build()
        self.refresh()
        if CLAUDE_PROJECTS in self.sources:
            self.preview_claude()
        self.path.trace_add("write", self.path_changed)

    def build(self):
        frame = ttk.Frame(self, padding=12)
        frame.grid(sticky="nsew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        project_controls = ttk.Frame(frame)
        project_controls.grid(row=0, columnspan=2, sticky="ew")
        ttk.Label(project_controls, text="Claude 每日工作", style="Heading.TLabel").pack(anchor="w")
        ttk.Label(project_controls, text=str(CLAUDE_PROJECTS), wraplength=420).pack(anchor="w", pady=(2, 5))
        auto_controls = ttk.Frame(project_controls)
        auto_controls.pack(anchor="w")
        self.claude_button = ttk.Button(auto_controls, text="预览今日摘要", command=self.preview_claude)
        self.claude_button.pack(side="left")
        self.enable_claude_button = ttk.Button(auto_controls, text="启用自动汇总", command=self.enable_claude)
        self.enable_claude_button.pack(side="left", padx=(6, 0))
        ttk.Label(project_controls, textvariable=self.claude_notice, wraplength=425).pack(anchor="w", pady=(4, 8))
        ttk.Separator(project_controls).pack(fill="x", pady=(0, 8))
        ttk.Button(project_controls, text="选择 Claude 项目…", command=self.choose_project).pack(anchor="w")
        ttk.Label(project_controls, textvariable=self.project, wraplength=420).pack(anchor="w", pady=(4, 8))
        ttk.Label(project_controls, text="项目中的工作日志或任务文件").pack(anchor="w")
        entry = ttk.Entry(frame, textvariable=self.path, width=48)
        entry.grid(row=1, column=0, sticky="ew", pady=(4, 8))
        entry.bind("<Return>", lambda _event: self.preview())
        ttk.Button(frame, text="选择文件…", command=self.choose).grid(row=1, column=1, padx=(6, 0))
        ttk.Button(frame, text="预览今天", command=self.preview).grid(row=2, column=0, sticky="w")
        ttk.Label(frame, text="当天条目（仅在本机查看）").grid(row=3, columnspan=2, sticky="w", pady=(8, 4))
        self.preview_text = tk.Text(frame, height=7, width=50, wrap="word", state="disabled")
        self.preview_text.grid(row=4, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.preview_text.yview)
        scrollbar.grid(row=4, column=1, sticky="nsw")
        self.preview_text.configure(yscrollcommand=scrollbar.set)
        frame.rowconfigure(4, weight=1)
        ttk.Label(frame, text="授权后提供给日记的摘要").grid(row=5, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Label(frame, textvariable=self.summary, wraplength=420).grid(row=6, columnspan=2, sticky="w")
        buttons = ttk.Frame(frame)
        buttons.grid(row=7, columnspan=2, sticky="ew", pady=(8, 0))
        self.authorize_button = ttk.Button(buttons, text="授权此来源", command=self.authorize, state="disabled")
        self.authorize_button.pack(side="left")
        self.reject_button = ttk.Button(buttons, text="拒绝此来源", command=self.reject, state="disabled")
        self.reject_button.pack(side="left", padx=(6, 0))
        ttk.Label(frame, textvariable=self.status, wraplength=420).grid(row=8, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Separator(frame).grid(row=9, columnspan=2, sticky="ew", pady=10)
        ttk.Label(frame, text="已授权来源与今日状态").grid(row=10, columnspan=2, sticky="w")
        self.source_list = tk.Listbox(frame, height=4, exportselection=False)
        self.source_list.grid(row=11, column=0, sticky="ew", pady=(4, 0))
        vertical = ttk.Scrollbar(frame, orient="vertical", command=self.source_list.yview)
        vertical.grid(row=11, column=1, sticky="nsw")
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=self.source_list.xview)
        horizontal.grid(row=12, column=0, sticky="ew")
        self.source_list.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        source_buttons = ttk.Frame(frame)
        source_buttons.grid(row=13, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Button(source_buttons, text="刷新今天", command=self.refresh).pack(side="left")
        self.revoke_button = ttk.Button(source_buttons, text="撤销所选授权", command=self.revoke, state="disabled")
        self.revoke_button.pack(side="left", padx=(6, 0))
        self.source_list.bind("<<ListboxSelect>>", self.source_selected)
        ttk.Label(frame, textvariable=self.source_notice, wraplength=420).grid(row=14, columnspan=2, sticky="w")
        entry.focus_set()

    def preview_claude(self):
        results = Queue()
        day = self.local_date()
        self.claude_button.state(["disabled"])
        self.claude_notice.set("正在读取今天的 Claude 对话…")
        Thread(target=lambda: results.put(claude_summary(day)), daemon=True).start()

        def poll():
            try:
                result = results.get_nowait()
            except Empty:
                self.after(75, poll)
                return
            self.claude_button.state(["!disabled"])
            self.claude_notice.set(result.summary or (
                "这一天还没有 Claude 工作记录。" if result.status == "no_work" else "Claude 对话目录暂时不可用。"
            ))

        self.after(75, poll)

    def enable_claude(self):
        try:
            self.work_sources.authorize_claude()
        except (OSError, ValueError, sqlite3.Error, RuntimeError):
            self.claude_notice.set("无法启用。请确认 Claude 对话目录及工作来源设置可读取。")
            return
        self.refresh()
        if not self.claude_button.instate(["disabled"]):
            self.preview_claude()

    def choose(self):
        path = filedialog.askopenfilename(
            parent=self,
            initialdir=self.project_dir,
            title="选择一个工作来源文件",
            filetypes=[("工作日志或任务文件", "*.md *.txt *.log *.json *.jsonl"), ("所有文件", "*.*")],
        )
        if path:
            self.path.set(path)
            self.preview()

    def choose_project(self):
        path = filedialog.askdirectory(
            parent=self, title="选择 Claude 项目目录", initialdir=self.project_dir, mustexist=True,
        )
        if not path:
            return
        try:
            self.work_sources.select_project(Path(path))
        except (OSError, ValueError, sqlite3.Error):
            self.status.set("无法保存 Claude 项目目录。")
            return
        self.path.set("")
        self.refresh()

    def show_preview(self, message):
        self.preview_text.configure(state="normal")
        self.preview_text.delete("1.0", "end")
        self.preview_text.insert("1.0", message)
        self.preview_text.configure(state="disabled")

    def preview(self):
        self.path_changed()
        day = self.local_date()
        try:
            source, entries = self.work_sources.preview(Path(self.path.get().strip()), day)
        except (OSError, ValueError, sqlite3.Error):
            self.status.set("无法预览。请选择当前 Claude 项目内可读取的 UTF-8 工作文件（.md、.txt、.log、.json、.jsonl，最大 2 MiB）。")
            return
        self.pending = (source, day)
        self.show_preview("\n".join(entry.text for entry in entries) if entries else "当天没有工作记录。")
        self.summary.set(summarize(entries).summary or "当天没有工作记录。")
        self.reject_button.state(["!disabled"])
        self.authorize_button.state(["!disabled"])
        self.status.set(f"授权后，应用会自动读取此文件并为当天生成摘要。\n{source}")

    def authorize(self):
        if self.pending is None:
            return
        source, day = self.pending
        if day != self.local_date():
            self.path_changed()
            self.status.set("日期已变更，请重新预览今天的条目。")
            return
        try:
            self.work_sources.authorize(source)
        except (OSError, ValueError, sqlite3.Error):
            self.status.set("无法保存授权。请确认来源文件与工作来源设置可用。")
            return
        self.path_changed()
        self.status.set(f"已授权：{source.name}")
        self.refresh()

    def reject(self):
        self.path_changed()
        self.status.set("未添加工作来源")

    def path_changed(self, *_):
        self.pending = None
        self.show_preview("")
        self.summary.set("")
        self.status.set("")
        self.reject_button.state(["disabled"])
        self.authorize_button.state(["disabled"])

    def refresh(self):
        self.source_list.delete(0, "end")
        self.sources = []
        self.source_selected()
        try:
            self.project_dir = self.work_sources.project()
            self.project.set(str(self.project_dir) if self.project_dir is not None else "尚未选择 Claude 项目目录")
            statuses = list(self.work_sources.source_statuses(self.local_date()))
        except (OSError, ValueError, sqlite3.Error):
            self.project_dir = None
            self.project.set("无法读取 Claude 项目目录")
            self.source_notice.set("无法读取已授权的工作来源设置。")
            return
        for source, status in statuses:
            self.sources.append(source)
            self.source_list.insert("end", f"{_SOURCE_STATUS[status]}  |  {source}")
        enabled = CLAUDE_PROJECTS in self.sources
        self.enable_claude_button.configure(text="自动汇总已启用" if enabled else "启用自动汇总")
        self.enable_claude_button.state(["disabled" if enabled else "!disabled"])
        self.source_notice.set("" if statuses else "尚未授权工作来源。")

    def source_selected(self, _event=None):
        self.revoke_button.state(["!disabled"] if self.source_list.curselection() else ["disabled"])

    def revoke(self):
        selection = self.source_list.curselection()
        if not selection:
            return
        source = self.sources[selection[0]]
        try:
            self.work_sources.revoke(source)
        except (OSError, ValueError, sqlite3.Error):
            self.source_notice.set("无法保存工作来源设置。")
            return
        self.refresh()
        self.source_notice.set(f"已撤销授权：{source.name}")
