import argparse
from pathlib import Path
import tkinter as tk

from .calendar import CalendarWindow
from .lingchat import LocalBridge
from .windows import enable_dpi_awareness


def main():
    parser = argparse.ArgumentParser(description="大肥鱼的桌面日历")
    parser.add_argument("--lingchat", type=Path, help="独立 LingChat 桥接版的 exe 路径")
    options = parser.parse_args()
    enable_dpi_awareness()
    root = tk.Tk()
    CalendarWindow(root, LocalBridge(options.lingchat))
    root.mainloop()


if __name__ == "__main__":
    main()
