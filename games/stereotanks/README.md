# StereoTanks 联机适配器

在 OpenPlayer 根目录打开 PowerShell，使用 Windows x64 和 Python 3.11+。服务器与 GUI 来自 [StereoTanks 官方 v1.0.2](https://github.com/INIT-SGGW/HackArena2.5-StereoTanks/releases/tag/v1.0.2)，运行时随发行包提供。首次下载约 76 MiB，`server.py` 按官方 SHA-256 校验本地或下载的 ZIP。项目不包含上游游戏或素材。

## 开一局

```powershell
python play.py tanks --install --open --stay
```

这会启动本机服务器、四个玩家进程和控制台。已有官方 ZIP 时可追加 `--archive .\StereoTanks-v1.0.2-win-x64.zip`。后续可省略 `--install`。控制台默认在 `127.0.0.1:8765`，游戏默认在 `127.0.0.1:5000`。用 `--port` 和 `--game-port` 分别修改。服务器只能在回环地址运行。关掉控制台页面不会关服，脚本结束或 Ctrl+C 会清理它启动的后台进程。

**用官方客户端操作蓝队轻坦**时，改为运行以下命令。

```powershell
python play.py tanks-human --install --open --stay
```

1. 等待三名 Bot 加入大厅。启动终端打印的游戏目录中的 `GameClient.exe`。客户端入口没有命令行自动加入选项。
2. 进入 **Join room**，将 **Team name** 填为 `blue`，**Tank type** 选 **Light**，**Server address** 填实际地址如 `127.0.0.1:5000`，**Room code** 留空。点击 **Join**。如提示 `TankTypeTaken`，核对当前启动的是三 Bot 加一外部席位的场景。
3. 在控制台操作 `blue-heavy`。先让轻坦移动，查看重坦的跟随提议及实际距离。点等待，确认重坦停下。点继续恢复策略。点停止后需要手动解锁。集合抵达后保持等待。
4. 原生录像保存在终端显示的 `match.json` 路径，可从客户端 **Watch replay** 打开。Host 事件另存于本局的 `events.jsonl`。

这些菜单和字段来自官方发行包的英文文本与客户端接口。实测启动了客户端和三 Bot 大厅，窗口工具未能可靠获取目标画面，未对用户当前窗口发送操作。GUI 成功入局、人工操控和 GUI 录像播放仍需单独验证。

## 如何执行和核对

- 每席使用一条普通玩家 WebSocket。协议参考[官方 Python Bot SDK](https://github.com/INIT-SGGW/HackArena2.5-StereoTanks-Python/tree/5df218984d2237fca8cb7120642466e0af16cad0)，适配器直接实现其消息格式，依赖 `websockets==15.0.1`。当前版本服务器启动日志显示 v1.0.2，大厅版本字段实报 v1.0.0。
- 大厅核对己方队名、车型、玩家 ID。服务器将队名统一为大写，每队每种车型只有一个席位。配置了 `leader` 时，本地引用 `p2` 指向服务器同队另一辆坦克，按队伍成员 ID 与格子内 `ownerId` 配对。逻辑 ID 不提供现实身份认证。
- 帧观测记录在 `stereotanks.grid@1`，原点为左上角，x 向右，y 向下。只读取本人收到的地图。寻路使用广度优先搜索，障碍包括已知墙体、车辆与地雷。跟随和集合只会转向、前进、倒退或待命。曼哈顿距离为 1 或 2 且连续两个原生 tick 成立时，集合才返回成功。队友消失会报告失联，等待新任务。
- `stereotanks.guard@1` 接近最近的可达占领区，有弹药、瞄准且路径无友军和障碍时开火。战术只针对当前可见局面，不预测对方下一步。
- 每帧最多提交一个原生输入，待命输入为 `pass`。撤权与原生写入使用同一把锁。变更控制之后，已发送的动作可能再结算一步。停止后的记录应仅见 `pass` 且 `command_id` 为空。游戏包不关服。
- `input` 是该帧发送的动作，实际效果以之后的坐标、血量、服务端终局和录像核验。`callback_ms` 从本地解码帧到动作选定，不含发送、模型或 Host 往返。每局另有 `CALLBACK_STATS` 事件。不同客户端连接先后可能影响出生位置，单独固定 seed 无法保证复现同一坐标。

## 已保存的 11 局实测

均为本地正式服务器，20×20 地图，100 ms 广播，100 tick。蓝轻坦使用外部脚本，以服务器的 `Human` 角色接入，重坦与红方两席均通过 Host。全部 1,100 tick 的蓝队两车位置和距离已同原生录像逐帧比对，三个 Host 席位的终局与服务器一致。脚本连接不计为真人参与。

| 组别 | 条件 | 观察 |
| --- | --- | --- |
| `check1` | 红队正常防守。蓝轻坦实际移动六格 | 蓝 0、红 42。重坦等待后 6–15 tick、停止后 23–32 tick 均无旧动作。恢复后距离从 5 降到 2。最后集合时已在两格内 |
| `rally130` 至 `rally134` | 出生点立即尝试直行，红方正常行动 | 三局出生点没有可直接走六格的直道。另两局初始距离 18、17 格，耗时 26、24 tick。五局均未满足六格移动且 20 tick 内抵达的联合条件 |
| `corridor130` 至 `corridor134` | 红队待命。先用合法输入找空走廊并靠拢，重坦等待，轻坦前进六格停下再呼叫集合 | 初距 8、8、8、8、6 格，分别在 12、10、9、9、7 tick 内连续两帧抵达，5/5。该组隔离了战斗干扰 |

时间从 Host 集合命令引用的观测 tick 算到第二次稳定在范围内。受控组均未开火得分。原始试验中两次出现 Windows 异步管道退出告警，比分与日志均保留，宿主更新关闭流程后单局复测未复现。

[结果索引](evidence/checks.json)与[完整压缩记录](evidence/matches.zip)包括成功与失败局。每局有服务器日志、原生录像、脚本输入、Host 清单、事件与汇总。服务器日志里的本机录像绝对路径已替换为相对路径。可用纯 Python 标准库离线核验。

```powershell
python games/stereotanks/verify_evidence.py
python -m openplayer test agent org.openplayer.squadmate --fixture games/stereotanks/fixtures/rally.jsonl
```

## 复现实机脚本

使用 `play.py` 安装过依赖后，在项目根运行下列命令。每次选用新的证据目录。

```powershell
$game = python -c "from localgames import deps; print(deps()['tanks'])"
$libs = python -c "from localgames import deps; print(deps()['python'])"
$env:PYTHONPATH = "$((Get-Location).Path);$libs"
python games/stereotanks/check_mixed.py --home $game --out .openplayer/test-mixed
foreach ($seed in 130..134) {
    python games/stereotanks/check_mixed.py --home $game --out ".openplayer/corridor-$seed" --seed $seed --corridor
}
```

将 `--corridor` 换为 `--rally` 并更换输出目录可复现未预先列队的出生点测试。若未达到阈值，脚本仍保留证据并返回非零退出码。默认测试端口为 15065，可用 `--port` 改动。脚本只用连接到本机服务器的普通玩家数据来决定动作，结束后才打开原生录像。

单独安装到指定外部目录时，使用 `python games/stereotanks/server.py --install --home <新目录>`，可附加 `--archive <本地发行包>`。只启动测试服可使用 `python games/stereotanks/server.py --home <游戏目录> --ticks 300 --seed 130 --port 5000 --replay <新录像路径>`。独立部署需要为 Host 使用的 Python 安装本目录的 `requirements.txt`。
