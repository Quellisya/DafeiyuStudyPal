# DafeiyuStudyPal

大肥鱼也要学习？这是一个 Windows 置顶日历，可连接独立的 LingChat 桥接版，并把大肥鱼的透明角色窗停靠在日历旁。

## 运行日历

需要带 Tkinter 的 Python 3.10 或更新版本。在本仓库运行以下命令。

```powershell
python -m dafeiyu
```

启动独立的 LingChat 桥接版后，在日历点击「连接并显示大肥鱼」。拖动日历标题栏时，角色窗跟随。没有启动桥接版时，月份浏览仍可使用，日历会显示连接状态。

也可以把桥接版 exe 的路径交给日历，由「连接并显示大肥鱼」或「LingChat 设置」启动它。

```powershell
python -m dafeiyu --lingchat 'C:\DafeiyuBridge\ling_chat.exe'
```

到「LingChat 设置」的大模型管理中添加 DeepSeek 供应商，并将其设为聊天模型。密钥保存在桥接版自己的 LingChat 设置中。配置前也可以显示角色窗。

[Windows 桥接版构建和联调说明](bridge/lingchat/README.md)

## 工作来源

在日历中打开「工作来源设置」，逐个选择 Claude 项目中的日志或任务文件，查看当天条目和日记摘要后再授权。可以在同一窗口刷新当天状态或撤销某个文件的授权。这个流程可在 LingChat 离线时完成。

支持 UTF-8 文件，单个文件最大 2 MiB。Markdown、TXT 和 LOG 日志请在条目或章节开头写上 `YYYY-MM-DD`，例如 `## 2026-12-14`。JSON 和 JSONL 任务使用 `title` 或 `subject` 作为标题，并用 `date` 或 ISO 格式的时间戳（如 `updatedAt`）标明日期。带时区的时间戳按 Windows 本地日期归类。未注明日期的任务不会进入当天摘要。

## 运行测试

```powershell
python -m unittest discover -s tests
```
