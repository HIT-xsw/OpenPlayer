# OpenPlayer

[English](README.md) · **简体中文** · [下载 v0.1.0](https://github.com/HIT-xsw/OpenPlayer/releases/tag/v0.1.0) · [贡献指南](CONTRIBUTING.md)

给游戏接入一个可以随时接管的 AI 队友。把游戏连接和逐帧控制留给适配器，Agent 只需要决定当前要做什么。把同一份 [squadmate](agents/squadmate/main.py) 接到 Minecraft Java 或 StereoTanks，它能根据本席位的观测跟随队友。集合、等待、继续、急停由本地玩家掌控。

**v0.1.0 · Windows x64 已实测 · Python 3.11+ · 默认不需要 API Key**

[开发者接入指南](docs/extensions.md) · [协议 1.0](docs/protocol.md) · [实测与限制](docs/verification.md) · [Minecraft](games/minecraft-java/README.md) · [StereoTanks](games/stereotanks/README.md)

![同一个 Agent 在 Minecraft Java 和 StereoTanks 中跟随队友，按真实观测重绘](docs/images/squadmate.gif)

**想先看效果？** [下载单文件交互式回放](https://github.com/HIT-xsw/OpenPlayer/releases/download/v0.1.0/OpenPlayer-demo.html)，直接用浏览器打开。可以切换游戏和坦克席位，拖动进度条，查看 Agent 决策、原生输入与实际位置。图中两场按首次跟随命令对齐，画面来自各席位收到的观测。

[查看 Minecraft 控制台](docs/images/minecraft.png) · [查看坦克回放界面](docs/images/tanks.png)

## 第一次使用

在 Windows 解压到短路径，打开 `start.cmd`。选 1 让 OpenMate 跟随移动中的 Guide，选 2 看四辆坦克对战。选 5 或 6 可在没有游戏依赖的电脑上回看真实对局。第一次运行 1 或 2 会安装缺失的对应游戏依赖，需要联网。终端里的临时链接只对当前会话有效，请勿分享。用 Ctrl+C 在终端停止本局和本次启动的服务端。

也可以在仓库根目录直接运行以下命令。示例分别执行，每个命令会占用当前终端。

| 想做什么 | 命令 | 前置条件 |
| --- | --- | --- |
| 先试跟随、集合和急停 | `python play.py demo --open` | Python 3.11+ |
| 跑三人轮流出牌 | `python play.py cards --open --stay` | Python 3.11+ |
| 看 Minecraft 队友走动 | `python play.py minecraft --install --patrol --open` | 另需 Node.js 22+ 和 npm |
| 看四 Bot 坦克局 | `python play.py tanks --install --open --stay` | Windows x64，Python 有 pip |
| 回看两款游戏 | `python -m openplayer replay examples/replays/minecraft --open` 或 `python -m openplayer replay examples/replays/tanks --open` | Python 3.11+ |

首装完成后可省略 `--install`。控制台监听 `127.0.0.1:8765`，撞端口时加 `--port 0` 自动分配。`--game-port` 单独选游戏端口。`--seconds 30` 限制成功建连后的运行时长。`--stay` 让结束页保留到 Ctrl+C。`--no-console` 只保留本机 CLI 控制通道。

## 实机体验

**Minecraft Java** 使用 Flying Squid 兼容服和独立的 Mineflayer 客户端，固定 Java 协议 1.16.5。控制台选择 bot，试试采集 3 个原木，途中改为集合。采集只能在测试区的三个原木位置执行。加 `--corner` 测转角绕行。希望自己扮演领队时，运行 `python play.py minecraft --install --leader YourName --open`，把 YourName 换成你的游戏名。使用有权使用的 Java 客户端连接 `127.0.0.1:25565`。这台无账号认证的临时兼容服只接受本机连接，别把它暴露到公网。本项目没有捆绑 Minecraft 客户端或 Mojang 服务端。

**坦克组队对战** 使用 [StereoTanks v1.0.2](https://github.com/INIT-SGGW/HackArena2.5-StereoTanks/releases/tag/v1.0.2)。四 Bot 场景里选 `blue-heavy` 观察同一个队友 Agent，试试守点和集合。亲自驾驶轻坦时运行 `python play.py tanks-human --install --open --stay`，从终端打印的目录启动 `GameClient.exe`，加入 `127.0.0.1:5000`，选择 blue 队和 Light 型。已有官方 ZIP 时可用 `--archive 路径` 指定安装源。服务端安装器校验固定 SHA-256。每局的原生录像路径会打印在终端。

![StereoTanks 服务端比赛的只读回放](docs/images/tanks.png)

**验证边界**　以上两款游戏都在本地真实服务端完成了协议联机。自动化验收用另一个程序扮演领队，尚未完成由真人操作 GUI 的同局验收。地图依据席位观测绘制。回放是事件与位置重放，不包含原版游戏画面。实测没有调用付费模型。

## 同一份策略如何跨游戏工作

[默认队友](agents/squadmate/main.py) 只读取共享协作能力。领队可见时，它请求跟随。Minecraft 适配器负责寻路，坦克适配器负责逐帧转向和移动。要验证两种输入能否由一个 Agent 处理，直接在仓库根目录运行以下离线命令。

```powershell
python -m openplayer test agent org.openplayer.squadmate --fixture minecraft/rally
python -m openplayer test agent org.openplayer.squadmate --fixture stereotanks/rally
```

两个样例都应返回 `coop.follow@1`。三人出牌场景使用另一套回合与手牌能力，不能使用这份跟随策略。

## 换一个 Agent

以下命令把蓝队重坦切到示例工具调用 Agent。默认离线运行规则分支。`--agent` 必须指定 `--seat`，其余席位保持不变。

```powershell
python play.py tanks --install --seat blue-heavy --agent org.openplayer.tool-caller --open --stay
python -m openplayer check --game org.openplayer.minecraft-java --agent org.openplayer.squadmate
python -m openplayer inspect game org.openplayer.stereotanks
```

要接自己的游戏或 Agent，先看[从空目录创建插件](docs/extensions.md)。内置模板覆盖 Python 实时游戏、回合制游戏、Python Agent 和 Node.js Agent。自定义动作可以直接出现在控制台，无需给宿主加游戏名称判断。

## 运行与排查

- `python -m openplayer run scenarios/minecraft.json` 只启动宿主并连接现有服务。`play.py` 额外负责准备本地服务端、领队与依赖。`python -m openplayer plugin list` 只读取本机清单。
- 另开终端，用 `python -m openplayer control bot stop --port 8765` 急停指定席位，按顺序执行 `unlock`、`resume` 才会重新交给 Agent。坦克换成 `blue-heavy`。待命期间重开需要手动操作。
- 每局保存到 `.openplayer/runs/<时间-局号>`，可用 `python -m openplayer replay <局目录> --open`。`--record` 必须指向新目录。`OPENPLAYER_HOME` 可以把配置、会话和记录整体移到其他位置。
- `BLOCKED` 时先看终端和 `.openplayer/servers/<局号>/server.log`，检查协议、端口、依赖和席位。`SELF_UNAVAILABLE` 表示本车可能处于重生阶段。目标实体暂不可见时不会向上一次位置盲走。
- 完整测试执行 `python -m unittest discover -s tests -v`、`python games/stereotanks/verify_evidence.py`。Minecraft 安装 npm 依赖后，在游戏目录执行 `npm.cmd test` 和 `node live.js --corner`。持续集成配置见 [Tests](.github/workflows/test.yml)。

## 项目结构

| 目录 | 职责 |
| --- | --- |
| `openplayer/` | 纯标准库宿主、Python 双端 SDK、协商、记录、CLI 和本地 HTTP 服务 |
| `games/` | 每种游戏以插件交付，管理本席位的输入、观察和中断 |
| `agents/` | 可替换策略，包括规则、工具调用、三人牌桌和放弃动作的对照组 |
| `scenarios/` | 连接配置、队伍、席位、权限与 Agent 映射 |
| `console/` | 原生浏览器界面、SSE 推送、可选地图和回放 |
| `fixtures/`、`examples/replays/` | 可独立测试策略的真实片段、可拖动的完整示例对局 |

注册本地插件会在执行时启动本机程序，独立进程不等于安全沙箱。只运行可信代码，注意插件申请的环境变量。协议内过滤了常见敏感字段，导出前仍需核查第三方自定义字段。只在允许 Bot 的环境使用。第三方游戏、库和名称归各自权利人所有。

## 许可

OpenPlayer 项目代码采用 [Apache License 2.0](LICENSE)。第三方软件与游戏由各自授权条款覆盖，详见[第三方组件说明](THIRD_PARTY.md)。
