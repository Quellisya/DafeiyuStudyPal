from dataclasses import dataclass
import os
from pathlib import Path
import re
import tkinter as tk
from tkinter import filedialog, ttk
from zipfile import BadZipFile, ZipFile


PACK_PAGE = "https://github.com/diwer/ai-biaoqingbao/blob/master/downloads/dafeiyu-240.zip"
_FILENAME = re.compile(r"(\d{3})-([^\\/\[\]\r\n]{1,30})\.gif")
MARKER = re.compile(r"\[表情：([^\[\]\r\n]{1,30})\]")
_EMOTIONS = {
    "开心": "开心", "高兴": "开心", "喜悦": "开心", "兴奋": "开心", "笑": "哈哈哈",
    "得意": "点赞", "赞同": "点赞", "鼓励": "加油", "认真": "加油", "害羞": "喜欢", "喜欢": "喜欢",
    "感谢": "谢谢", "感动": "抱抱", "安慰": "抱抱", "伤心": "委屈", "难过": "委屈", "悲伤": "委屈", "委屈": "委屈",
    "生气": "生气", "愤怒": "生气", "闹别扭": "不服气", "不服气": "不服气", "无语": "无语",
    "惊讶": "震惊", "惊喜": "震惊", "震惊": "震惊", "困了": "困了", "困倦": "困了",
}
_MAX_GIF_BYTES = 1024 * 1024


@dataclass(frozen=True)
class Sticker:
    number: int
    label: str
    path: Path


def role_sticker(lines):
    for line in reversed(lines):
        emotion = line.emotion.strip(" []【】")
        if label := _EMOTIONS.get(emotion):
            return label
    return None


def choose_archive(window, pack, status):
    archive = filedialog.askopenfilename(parent=window, title="导入大肥鱼表情包", filetypes=[("ZIP 表情包", "*.zip")])
    if not archive:
        return False
    try:
        count = pack.install(archive)
    except (BadZipFile, OSError, RuntimeError, ValueError) as error:
        status.set(f"无法导入表情包。{error}")
        return False
    status.set(f"已导入 {count} 张大肥鱼表情。")
    return True


class StickerPack:
    def __init__(self, folder=None):
        app_data = Path(os.environ.get("LOCALAPPDATA") or Path.home())
        self.folder = Path(folder) if folder is not None else app_data / "DafeiyuStudyPal" / "stickers"

    def catalog(self):
        stickers = {}
        for path in sorted(self.folder.glob("*.gif")):
            match = _FILENAME.fullmatch(path.name)
            if match and path.is_file():
                number, label = match.groups()
                stickers[label] = Sticker(int(number), label, path)
        return stickers

    def install(self, archive):
        images = {}
        with ZipFile(archive) as source:
            for member in source.infolist():
                match = _FILENAME.fullmatch(member.filename)
                if not match or not 0 < int(match[1]) <= 100 or member.file_size > _MAX_GIF_BYTES:
                    continue
                if match[1] in images:
                    raise ValueError("表情包里有重复的编号。")
                data = source.read(member)
                if not _valid_gif(data):
                    raise ValueError("表情包中有无法读取的 GIF。")
                images[match[1]] = (member.filename, data)
        if not images:
            raise ValueError("ZIP 里找不到大肥鱼表情。")
        self.folder.mkdir(parents=True, exist_ok=True)
        for filename, data in images.values():
            (self.folder / filename).write_bytes(data)
        return len(images)


def _valid_gif(data):
    if len(data) < 13 or data[:6] not in (b"GIF87a", b"GIF89a"):
        return False
    width = int.from_bytes(data[6:8], "little")
    height = int.from_bytes(data[8:10], "little")
    return 0 < width <= 512 and 0 < height <= 512


def gif_frames(master, sticker, *, size=84, frame_limit=12):
    images = []
    for index in range(frame_limit):
        try:
            image = tk.PhotoImage(master=master, file=sticker.path, format=f"gif -index {index}")
        except tk.TclError:
            break
        scale = max(1, (max(image.width(), image.height()) + size - 1) // size)
        images.append(image if scale == 1 else image.subsample(scale, scale))
    return images


class StickerPicker(tk.Toplevel):
    def __init__(self, parent, pack, choose):
        super().__init__(parent)
        self.title("大肥鱼的表情包")
        self.transient(parent)
        self.bind("<Escape>", lambda _event: self.destroy())
        self.bind("<Destroy>", self._cancel)
        self.stickers = list(pack.catalog().values())
        self.choose = choose
        self.frames = []
        self.timer = None
        panel = ttk.Frame(self, padding=12)
        panel.pack(fill="both", expand=True)
        self.options = tk.Listbox(panel, height=10, width=16, exportselection=False, activestyle="none")
        self.options.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(panel, command=self.options.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.options.configure(yscrollcommand=scroll.set)
        for item in self.stickers:
            self.options.insert("end", item.label)
        self.preview = ttk.Label(panel, anchor="center", width=16)
        self.preview.grid(row=0, column=2, padx=(12, 0), sticky="nsew")
        self.add_button = ttk.Button(panel, text="加入消息", command=self.add)
        self.add_button.grid(row=1, column=2, sticky="e", pady=(8, 0))
        self.options.bind("<<ListboxSelect>>", self.load_preview)
        self.options.bind("<Double-Button-1>", self.add)
        self.options.bind("<Return>", self.add)
        if self.stickers:
            self.options.selection_set(0)
            self.load_preview()
        self.options.focus_set()

    def load_preview(self, _event=None):
        selection = self.options.curselection()
        if selection:
            self._cancel()
            frames = gif_frames(self, self.stickers[selection[0]], size=120)
            self.preview.configure(image=frames[0] if frames else "", text="" if frames else "无法显示")
            self.frames = frames
            if len(self.frames) > 1:
                self.timer = self.after(145, self.animate, 1)

    def animate(self, index):
        self.preview.configure(image=self.frames[index])
        if len(self.frames) > 1:
            self.timer = self.after(145, self.animate, (index + 1) % len(self.frames))

    def _cancel(self, event=None):
        if (event is None or event.widget is self) and self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None

    def add(self, _event=None):
        selection = self.options.curselection()
        if selection:
            self.choose(self.stickers[selection[0]].label)
            self.destroy()
