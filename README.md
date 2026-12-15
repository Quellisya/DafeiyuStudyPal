# 大肥鱼也要去学习？

这是一个 Windows 置顶日历。大肥鱼的透明角色窗由独立的 LingChat 桥接版提供，并停靠在日历旁。

上游项目：[LingChat 官方仓库](https://github.com/SlimeBoyOwO/LingChat) · 桥接基于[官方标签 `v0.5.2`](https://github.com/SlimeBoyOwO/LingChat/releases/tag/v0.5.2)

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

在日历中打开「工作来源设置」，点击「预览今日摘要」可检查 Claude 的识别结果，点击「启用自动汇总」后，每次生成日记都会重新检查 `~/.claude/projects/` 下各项目的 `.jsonl`。摘要按 Windows 本地日期统计会话、编辑、测试等活动。发给 LingChat 的内容只包含统计摘要，聊天原文、文件路径和命令留在本机。已写好的日记保留当时的内容。

也可以额外选择项目中的工作日志或任务文件，预览后逐个授权。手动来源支持最大 2 MiB 的 UTF-8 文件。Markdown、TXT 和 LOG 使用 `YYYY-MM-DD` 标记日期。JSON 和 JSONL 任务使用 `title` 或 `subject`，以及 `date` 或 ISO 格式的时间戳（如 `updatedAt`）。可在已授权列表中撤销任何来源。

## 大肥鱼表情包

从 [ai-biaoqingbao](https://github.com/diwer/ai-biaoqingbao/blob/master/downloads/dafeiyu-240.zip) 下载 `dafeiyu-240.zip`，在日历点击「导入表情包」。每日首次打卡时，日历会弹出动态表情并增加 1 点好感度。打卡和自由聊天都可以从「表情包」挑选后发送，大肥鱼也会根据 LingChat 返回的角色情绪发出对应表情。

## 运行测试

```powershell
python -m unittest discover -s tests
```
