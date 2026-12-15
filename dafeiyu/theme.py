import math
import random
import tkinter as tk
from tkinter import ttk


PAPER = "#fff4dd"
CREAM = "#f4e4bc"
SAGE = "#7cb9a8"
INK = "#493d32"
GREEN = "#285746"
CORAL = "#e8a87c"


def apply_theme(root):
    root.configure(background=PAPER)
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    style.configure("TFrame", background=PAPER)
    style.configure("TLabel", background=PAPER, foreground=INK)
    style.configure("Heading.TLabel", font=("Microsoft YaHei UI", 11, "bold"), foreground=GREEN)
    style.configure("Small.TLabel", font=("Microsoft YaHei UI", 9), foreground=GREEN)
    style.configure("TButton", background="#f9e8c9", foreground=INK, bordercolor="#e5cba1", padding=(9, 4))
    style.map("TButton", background=[("pressed", "#e6c396"), ("active", "#ffecc9")],
              foreground=[("disabled", "#8b7966")])
    style.configure("Action.TButton", background=SAGE, foreground="#173f33", bordercolor="#659b88",
                    padding=(14, 6), font=("Microsoft YaHei UI", 10, "bold"))
    style.map("Action.TButton", background=[("pressed", "#5e9d89"), ("active", "#a5d1b9")])
    style.configure("Day.TButton", background="#e2edce", bordercolor="#c6d8ae", padding=(2, 3))
    style.map("Day.TButton", background=[("disabled", "#f0e2c7"), ("pressed", "#a7ca9b"), ("active", "#d8edb9")])
    style.configure("Today.TButton", background="#f4c59d", bordercolor="#dbad84", padding=(2, 3))
    style.map("Today.TButton", background=[("disabled", "#f4c59d"), ("pressed", "#d6a578"), ("active", "#ffd4ac")])


class Meadow(tk.Canvas):
    """An illustrated calendar header with a small, non-modal check-in popup."""

    def __init__(self, parent):
        super().__init__(parent, width=385, height=124, bd=0, highlightthickness=0, background=PAPER)
        self.frames = []
        self.hint = ""
        self.timer = None
        self.bind("<Configure>", self.paint)
        self.bind("<Destroy>", self.cancel)

    def paint(self, _event=None):
        self.delete("landscape")
        width, height = self.winfo_width(), self.winfo_height()
        for stripe in range(0, height, 2):
            ratio = stripe / height
            rgb = tuple(round(a + ratio * (b - a)) for a, b in zip((133, 205, 202), (244, 228, 188)))
            self.create_rectangle(0, stripe, width, stripe + 2, fill="#%02x%02x%02x" % rgb,
                                  outline="", tags="landscape")
        rng = random.Random(42)
        for scale, top in ((0.1, 37), (0.57, 31), (0.84, 25)):
            for i in range(6):
                x = width * scale + 8 * i
                y = top + rng.randrange(-7, 7)
                self.create_oval(x - 15, y - 8, x + 18, y + 8, fill="#fff2d9", outline="", tags="landscape")
        for color, ridge, height_offset in (("#b2cba3", 0.09, 78), ("#92b58d", 0.53, 92), ("#78a482", 0.77, 108)):
            points = [(x, height_offset + 10 * math.sin(x / width * 8 + ridge * 7)) for x in range(0, width + 12, 8)]
            self.create_polygon(0, height, *[value for point in points for value in point],
                                width + 8, height, fill=color, outline="", smooth=True, tags="landscape")
        for _ in range(26):
            x, y = rng.randrange(width), rng.randrange(98, 123)
            color = rng.choice(("#f4e4bc", "#d9e2b5", CORAL))
            self.create_oval(x, y, x + 3, y + 2, fill=color, outline="", tags="landscape")
        self.create_text(19, 19, anchor="nw", fill="#245242", font=("Microsoft YaHei UI", 15, "bold"),
                         text="大肥鱼也要去学习？", tags="landscape")
        self.create_text(20, 53, anchor="nw", fill="#365d4a", font=("Microsoft YaHei UI", 10),
                         text="学习日历", tags="landscape")
        self.tag_lower("landscape")

    def popup(self, hint, frames):
        self.cancel()
        self.hint, self.frames = hint, frames
        self.animate(0)

    def animate(self, tick):
        self.delete("popup")
        if tick >= 29:
            self.frames = []
            self.timer = None
            return
        x = self.winfo_width() - 82
        slide = max(0, 15 - tick * 3)
        self.create_rectangle(x - 75, 9 - slide, x + 69, 116 - slide, fill=PAPER, outline="#d6ab82", tags="popup")
        if self.frames:
            self.create_image(x - 3, 53 - slide, image=self.frames[tick % len(self.frames)], tags="popup")
        else:
            self.create_text(x - 3, 53 - slide, text="♡", fill="#b45a61", font=("Segoe UI Symbol", 29), tags="popup")
        self.create_text(x - 3, 101 - slide, text=self.hint, fill=GREEN, font=("Microsoft YaHei UI", 9, "bold"),
                         tags="popup")
        self.timer = self.after(115, self.animate, tick + 1)

    def cancel(self, _event=None):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
