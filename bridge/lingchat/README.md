# LingChat Windows 桥接版

桥接版基于 [LingChat 官方标签 `v0.5.2`](https://github.com/SlimeBoyOwO/LingChat/releases/tag/v0.5.2)，对应提交 `848fd3448c20ca32e0436a498d20e85f63393e7f`。桥接版使用原生透明桌宠窗、DeepSeek 角色及 LingChat 自己的大模型和语音设置页面。角色资源与语音由独立 LingChat 构建提供。本目录的 LingChat 补丁和覆盖文件依照 [上游 AGPL-3.0 许可证](https://github.com/SlimeBoyOwO/LingChat/blob/848fd3448c20ca32e0436a498d20e85f63393e7f/LICENSE) 提供。

## 构建

安装 Windows 上的 WebView2 Runtime、Visual Studio C++ 构建工具和 Windows SDK、Rust stable MSVC（至少 1.89）、Git LFS、Node 26，以及上游项目锁定的 pnpm 11.21.0。在本仓库目录打开 PowerShell 并使用独立的 LingChat 工作目录。

```powershell
$overlay = (Resolve-Path .\bridge\lingchat).Path
$bridgeSource = 'C:\src\dafeiyu-lingchat'
git clone 'https://github.com/SlimeBoyOwO/LingChat.git' $bridgeSource
Set-Location $bridgeSource
git checkout --detach 848fd3448c20ca32e0436a498d20e85f63393e7f
git lfs pull

git apply --check "$overlay\lingchat.patch"
if ($LASTEXITCODE -ne 0) { throw 'LingChat 版本与补丁不一致' }
git apply "$overlay\lingchat.patch"
if ($LASTEXITCODE -ne 0) { throw 'LingChat 补丁应用失败' }
Copy-Item "$overlay\dafeiyu_bridge.rs","$overlay\dafeiyu_turns.rs" .\src-tauri\src\
Copy-Item "$overlay\BridgeSettings.vue" .\src\components\views\BridgeSettings.vue

pnpm install --frozen-lockfile
pnpm run init
pnpm tauri build --no-bundle
```

使用便携构建时，将构建出的 exe 放进自己的目录。将同次构建的 `src-tauri/.bundled_resources/game_data` 和 `data_manifest.json` 放进 exe 同目录的 `dafeiyu-data/.official/`，并将 `src-tauri/.bundled_resources/third_party` 放进 `dafeiyu-data/`。首次启动时 LingChat 会把官方游戏资源展开到这个数据目录。使用安装包时，补丁后的资源映射会提供同样的目录结构。

Tauri 应用标识是 `com.quellisya.dafeiyu-lingchat`，用于分隔 WebView、设置和密钥。数据库、语音和资源使用专用的 `dafeiyu-data` 目录。桥接版按资源目录 `DeepSeek` 选择原角色，自动加载或创建「大肥鱼学习桌宠专用会话」。设置窗口里可以退出桥接版。

## Windows 验收

1. 使用 `python -m dafeiyu --lingchat <桥接版 exe>` 启动置顶日历。在桥接版未配置 DeepSeek 的情况下，点击「今日打卡」。应出现角色窗和「待配置 DeepSeek」状态。
2. 观察角色窗的透明区域和置顶状态。拖动日历，确认角色窗保持停靠。在屏幕右边缘和不同缩放比例的显示器上确认角色仍在工作区内。
3. 打开「LingChat 设置」，用有效的 API Key 配置可调用的 DeepSeek 聊天模型，并选用可用的语音服务或本地模型。关闭设置后，日历应更新配置状态，重试打卡问候应显示角色回复。重新启动桥接版并确认使用同一专用会话。打开日常 LingChat，检查原设置与存档仍可使用。
4. 点击「自由聊天」，发送一条请大肥鱼用两种情绪回复的消息。确认日历聊天记录的句序与角色窗一致，台词切换时显示对应的表情，并播放该句语音。
5. 关闭 LingChat 配置所用的语音服务，继续聊天。确认角色窗仍按顺序显示文字和表情，日历聊天记录显示配音不可用。恢复服务后可正常发送下一条消息。
6. 从桥接版设置中退出。日历应显示「未连接」，并仍可浏览其他月份。重新启动后应可以再次显示角色。

## 本机接口

桥接版只监听 `127.0.0.1` 的随机端口，并将发现信息写入 `%LOCALAPPDATA%\com.quellisya.dafeiyu-lingchat\bridge.json`。文件包含 `version`（目前是 1）、`port` 与随机 `token`。每次请求携带 `Authorization: Bearer <token>`。

| 方法及路径 | 行为 |
| --- | --- |
| `GET /v1/status` | 查询桥接版状态。 |
| `POST /v1/character` | 显示、隐藏或移动角色窗。请求可含 `visible` 和 `calendar`。显示时传 `visible: true` 和日历窗口矩形，隐藏时传 `visible: false`，单独调整停靠时只传 `calendar`。矩形包含 `left`、`top`、`right`、`bottom`，单位是桌面物理像素，支持带符号坐标。 |
| `POST /v1/settings` | 打开或聚焦桥接版自己的 LingChat 设置窗口。 |
| `POST /v1/turns` | 提交或恢复对话。请求包含 `turn_id` 和 `text` 或 `instruction`，可同时传两者。 |
| `GET /v1/turns/{id}` | 查询当前或已完成的对话。设置 `after` 可仅取索引比它大的台词。 |

所有 JSON 响应含 `bridge: "dafeiyu-lingchat"` 和 `version: 1`。状态、角色窗操作和设置接口的成功响应还含 `character_ready`、`character_visible` 和 `model_configured`。最后一项表示已选择并载入 DeepSeek 聊天配置。应用错误响应含可显示的 `error`。角色仍在加载时，显示请求得到 HTTP 503 与 `starting: true`，客户端可以等待后重试。

对话快照含 `turn_id`、`state`、`presentation`、`lines`、`result` 和 `error`。对话状态为 `running`、`complete` 或 `failed`。角色窗演出状态为 `pending`、`complete`、`failed` 或 `skipped`。每句包含从零开始的 `index`、`text`、`emotion` 和 `voice`。语音状态随实际播放从 `pending` 进入 `playing` 和 `played`，合成或播放失败时为 `unavailable`。如果需要刷新已显示台词的语音状态，请按完整快照查询。生成成功时，`result` 包含模型原文。失败时 `error` 包含可显示的提示。

使用同一 `turn_id` 和原请求内容可取回正在处理或已结束的回复。使用 `retry: true` 可重试同一编号下失败的请求。编号支持 1 至 80 个 ASCII 字母、数字、下划线或连字符。生成成功的回复与角色会话在同一数据库事务中保存。关闭桥接版会结束当前演出，重连后可取回已生成文字。

传入 `background: true` 和 `instruction` 可使用该角色配置的模型处理独立文本任务。模型接收通用任务提示和本次提供的 `instruction`。结果仅通过 `result` 返回。
