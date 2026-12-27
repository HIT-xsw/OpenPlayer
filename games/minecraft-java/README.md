# Minecraft Java 游戏包

OpenPlayer 0.1.0 · 协议 1.0 · Node.js 22+，实测 Windows 上的 Node.js 24.11.0 与 npm 11.6.1。游戏版本固定为 Java 协议 1.16.5。每个受控席位独占一个 Mineflayer 客户端，测试服和领队分别运行在另外两个进程。

## 运行实机检查

在本目录执行以下 PowerShell 命令。首次安装需从 npm 下载锁定依赖。

```powershell
npm.cmd ci --ignore-scripts --no-fund --no-audit
npm.cmd test
node live.js
node live.js --corner
```

最后两个命令分别验证平地和转角。每次自动选用本机空闲端口，创建临时世界，运行真实的 Java 协议连接与物理移动，结束时关闭该次测试启动的进程。成功时最后一项检查为 `"check":"complete","status":"PASS"`。加 `--trace` 可打印方向、命令、观测和回执等 JSONL 记录。测试进程直接驱动适配器，独立核验游戏能力。完整 Host 和规则队友见下节。

## 与 Host 联机

在 OpenPlayer 项目根目录分别启动三个终端。第一个运行

```powershell
node games/minecraft-java/server.js 25565
```

等待 JSON 行中的 `listening`。可在端口后加 `--corner` 设置两格高的墙。第二个终端运行

```powershell
node games/minecraft-java/leader.js 25565
```

测试玩家 Guide 从出生点向东走约六格，抵达时输出 `arrived`。在该终端键入 `west`、`east`、`left`、`right`、`far` 可换位置，`hold` 停下，`quit` 退出。若希望先看 AI 加入、再让领队移动，启动时在端口后加 `--manual`，看到 AI 后键入 `east`。

第三个终端运行

```powershell
python -m openplayer run minecraft --open
```

打开控制台，选择 bot。可在第四个终端发送命令，例如

```powershell
python -m openplayer control bot minecraft.collect@1 --args '{"count":2}'
python -m openplayer control bot rally
python -m openplayer control bot stop
```

等第一块原木入包、第二块开始挖掘时发送集合，结果应保留已拾取数量。停止会锁定席位，解锁由 Host 负责。关闭 AI 不会关闭独立领队与服务器。需要换端口时，同时修改前两个命令中的端口，并在 Host 命令追加 `--game-port 新端口`。

真人参与时省略第二个终端，使用自己已有且有权使用的 Java 客户端连接本机 1.16.5 兼容服务器。复制 `scenarios/minecraft.json`，把外部席的 `username` 和 Bot 的 `leader` 改为同一个实际玩家名，保留不同的 Bot 名。把副本路径交给 `python -m openplayer run`。真人 GUI、微软账户登录和 Mojang 官方服务端均未实测。

## 授权和范围

- 本包只连接 `127.0.0.1` 上的离线测试服务，端口范围 1024–65535。离线用户名没有经过账户认证。仅限可信、允许 Bot 的本机测试，勿转发端口。测试服无持久存档，不加载任何原版服务器程序。使用 [Flying Squid](https://github.com/PrismarineJS/flying-squid) 1.12.0。`server.js` 为后加入的客户端补发真实在线玩家名单，避免上游只向其他客户端发送名单导致无法解析队友实体。
- [Mineflayer](https://github.com/PrismarineJS/mineflayer) 4.39.1 与 [pathfinder](https://github.com/PrismarineJS/mineflayer-pathfinder) 2.4.5 固定版本。禁用寻路自动挖掘、垫块、开门及跑酷。只观察游戏协议提供的实体。`visible` 表示客户端跟踪到配对实体，墙体可能遮挡画面。`minecraft.java@1` 中的 `position`、`leader_position` 为 [x, y, z]，失联时领队位置为 null。聊天不触发任何操作。
- 跟随和集合只接受当前配对引用 `p2`。水平距离不超过 3 格、高度差不超过 1 格，且脚下着地并未浸水或熔岩，算作进入范围。集合须连续两次观测在范围内，默认限时 10 秒。跟随到达后保持任务，队友离开后再移动。目标消失立即撤销路径并报告 `TARGET_LOST`。死亡或维度变化会结束该会话，新会话重新绑定。
- 采集默认关闭。项目的演示场景显式设置 `connection.allow_collect=true`。此时仅在主世界生存模式开放，限定 `[4,5,9]`、`[4,5,11]`、`[4,5,13]` 三处的 `oak_log`，每次 1–3 块，最多 30 秒。只在原木可见且可到达时开挖。成功数以挖掘完成、本人原木拾取事件和背包净增三者的最小值核验。证据反映回执时状态，已经在途的拾取可能稍后才结算，未确认时返回 `UNKNOWN`。新世界由重启测试服生成。
- 启动期限按本进程最近 256 份完整观测的接收时间校验。命令和中断各缓存最近 512 条，进程重启后不保留。活动任务每秒续租，连续约 3 秒无有效续租则清空路径、挖掘与控制状态，提升控制版本并报告 `released`。

## 验证记录

随包数据全部来自本机测试。领队由另一个独立协议客户端驱动，未将这些结果计入真人组队验收。完整记录中的时间为测试驱动进程的本地相对毫秒，集合时长含发令前等待一次新观测的时间。每场前 5 次集合用于往返统计，另一次是在采集中断后触发。

| 记录 | 结果 |
| --- | --- |
| [平地复装实测](fixtures/live-flat.jsonl) | 5/5，1.004–1.593 秒，失去续租后约 3.008 秒释放 |
| [转角实测](fixtures/live-corner.jsonl) | 5/5，1.598–2.209 秒，失去续租后约 3.034 秒释放 |
| [首轮通过摘要](fixtures/first-pass.jsonl) | 平地 5/5，转角 5/5。两场都完成中途改令、单块采集、等待、停止和失联检查 |
| [未授权测试](fixtures/readonly.jsonl) | 省略 allow_collect 后不协商采集能力，强行提交也返回 NOT_AUTHORIZED |
| [集合观测片段](fixtures/rally.jsonl) | 首轮平地的 11 份连续完整观测，可供离线读取 |

首轮开发中，后加入玩家看不到领队，已在测试服补发名单。最初往返端点仅相隔约六格，有一次领队移动后仍在队友 2.79 格内，无法检验重新追赶。现保留约六格的第一程，后续扩大端点间距，且每次发令时检查起始距离大于三格。以上记录早于添加只读 `leader_position` 字段，保留当时原始内容。该字段的可见和失联行为另有单元测试。
