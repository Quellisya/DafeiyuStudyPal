# 大肥鱼也要去学习？

这是一个 Windows 置顶日历。大肥鱼的透明角色窗由独立的 LingChat 桥接版提供，并停靠在日历旁。

## 运行日历

需要带 Tkinter 的 Python 3.10 或更新版本。在本仓库运行以下命令。

```powershell
python -m dafeiyu
```

启动独立的 LingChat 桥接版后，点击日历上的「今日打卡」。当天日期会解锁，随后大肥鱼出现并问候。拖动日历标题栏时，角色窗随之移动。尚未启动桥接版时，仍可解锁当天、浏览月份及回看记录。

也可以把桥接版 exe 的路径交给日历，由「今日打卡」或「LingChat 设置」启动它。

```powershell
python -m dafeiyu --lingchat 'C:\DafeiyuBridge\ling_chat.exe'
```

在「LingChat 设置」的大模型管理中添加 DeepSeek 供应商和有效的 API Key，并选用该账号可调用的 DeepSeek 聊天模型。密钥由桥接版保存。配置完成后，回到当天打卡并重试问候。

打卡时可以随时选择「结束打卡」，然后确认或手动填写心情指数。结束后会尝试生成当天日记。打开已解锁的日期可回看记录，也可在连接恢复后补写这天的日记。当日解锁后也可使用「自由聊天」。

[Windows 桥接版构建和联调说明](bridge/lingchat/README.md)

## 工作来源

在日历中打开「工作来源设置」，先选择 Claude 项目目录，再逐个选择目录内的日志或任务文件。预览当天条目和日记摘要后可授权该文件，也可以刷新当天状态或撤销授权。日记使用当前项目中已授权文件的摘要。设置可在 LingChat 离线时完成。

支持 UTF-8 文件，单个文件最大 2 MiB。Markdown、TXT 和 LOG 日志请在条目或章节开头写上 `YYYY-MM-DD`，例如 `## 2026-12-14`。JSON 和 JSONL 任务使用 `title` 或 `subject` 作为标题，并用 `date` 或 ISO 格式的时间戳（如 `updatedAt`）标明日期。带时区的时间戳按 Windows 本地日期归类。未注明日期的任务不会进入当天摘要。

## 运行测试

```powershell
python -m unittest discover -s tests
```
