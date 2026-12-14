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

## 运行测试

```powershell
python -m unittest discover -s tests
```
