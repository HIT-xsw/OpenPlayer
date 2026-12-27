# 接入自己的游戏和 Agent

Python 3.11+，下文均从仓库根目录运行。插件目录可以放在仓库之外。Windows 也可以把下文的 `python -m openplayer` 换成仓库内 `openplayer.cmd` 的绝对路径，从自己的工作目录运行。命令会创建新目录，重复试验可改用新 ID。

## 用两个真实样例测试新 Agent

```powershell
python -m openplayer init agent me.buddy --template python
python -m openplayer validate me.buddy
python -m openplayer plugin add me.buddy
python -m openplayer test agent me.buddy --fixture minecraft/rally
python -m openplayer test agent me.buddy --fixture stereotanks/rally
python -m openplayer test agent me.buddy --fixture me.buddy/fixtures/lost.jsonl
python -m openplayer check --agent me.buddy --game org.openplayer.stereotanks
python play.py demo --seat pilot --agent me.buddy --open
```

生成的 `plugin.json` 描述插件 ID、入口、协议及 `requires`。两个真实观测都包含 `coop.squad@1`，默认示例在能看到领队时返回跟随。失联样例应得到 `abstain`。改写 `main.py` 即可替换策略。例如只在距离过大时请求集合。

```python
from openplayer.sdk import run_agent

def decide(ctx):
    squad = ctx.view.get("coop.squad@1", {})
    if (squad.get("contact") == "visible"
        and squad.get("in_range") is False
        and "coop.rally@1" in ctx.allowed):
        return ctx.intent("coop.rally@1", target=squad["leader_ref"])
    return ctx.abstain()

if __name__ == "__main__":
    run_agent(decide)
```

也可以传入带 `decide(ctx)` 的对象，实现可选的 `on_start(init)`、`on_event(message)` 和 `on_close(reason)`。这些回调支持 async。状态保存在当前 Agent 进程内。超时重启和重连会重新初始化。Agent 必须只决定本席位的行动，不能自己写入游戏。

若要用 JavaScript，把模板改为 `--template node`，用新 ID 重新注册。[Node 样例](../templates/node-agent.js) 只用标准库，展示其他语言如何关联请求。`test agent` 只校验提议关联和动作参数，策略是否合乎预期需另写断言。

## 从三人回合制扩展一个游戏

```powershell
python -m openplayer init game me.cards --template python-turn
python -m openplayer plugin add me.cards
python -m openplayer inspect game me.cards
python -m openplayer test game me.cards --driver scripted
python -m openplayer run me.cards/scenario.json --stay --open
```

预期 9 个已接受的命令，三席分数依次为 12、15、18。每席有一个游戏进程和一个独立 Agent。示例用同一场次 ID 的 SQLite 临时表保证提交原子性，每席的 `view` 只含自己的手牌以及已打出的公开牌。公开日志过滤手牌和未提交的窗口候选。它是用来验证接口的小游戏，不能把本机进程隔离视为恶意插件间的防作弊机制。

1. 将 `open(config, seat)` 换成加入自己的游戏，返回当前席位提供的 capability ID。房间连接参数和席位字段在 `config_schema` 和 `seat_schema` 中声明。
2. 在 `events()` 中用 `yield self.observe(view, tick)` 发送本席位可见状态。只在可行动时发 `yield self.window(id, choices)`，撤销未提交窗口时发 `{"type":"window_closed"}`。可用动作的 `choice_parameter` 指向参数中必须来自 choices 的字段。
3. 在 `submit(command)` 中核对实际游戏回合、合法性并提交一次。即时任务返回 `self.result(...)`。若一次失败未消耗回合，重新发布准确的观测和窗口。数据库约束或服务器回合号仍要防止重复提交。
4. 在 `events` 中发 `self.ended(score)`，在 `close` 释放连接。配套 Agent 可以用 `init agent me.cardsplayer --template python-turn` 生成。

## 实时游戏

从 `python -m openplayer init game me.runner --template python` 开始，模板是独立可运行的路径练习。注册后执行 `python -m openplayer test game me.runner`。接入引擎时保留 I/O 边界，换成真实 tick 和输入。

| 位置 | 要实现的行为 |
| --- | --- |
| `open` | 完成自己席位的登录，校验身份、版本和权限，返回实际可用能力 |
| `events` | 在原生回调里运行短时本地控制器，发送最新观测。策略进程慢时也要能停下 |
| `submit` | 接收目标并尽快返回。持续任务返回 None，在后续事件中按原 command_id 发 result |
| `interrupt` | 先作废旧任务及其异步回调，停止导航、松开输入，然后才能返回 |
| `close` | 取消定时器，释放套接字与输入。不能关掉其他人的房间 |

只在两种游戏具有相同语义时复用能力。第一款游戏若只支持下棋，可以只声明 `mygame.board@1`，不需要坐标、队友或护卫。自定义动作如 `mygame.place@1` 放在 `actions` 下，提供 description 和 parameters，不需要改 Host。面板可从清单提供参数输入。定制地图是可选的，可在 `console/profiles.js` 按观测 key 增加渲染器。

配置由场景 JSON 组合，范例见 [Minecraft](../scenarios/minecraft.json)、[四坦克](../scenarios/tanks-bots.json)、[三人牌桌](../scenarios/cards.json)。外部玩家席位填 `controller: "external-human"`，由客户端独立入场。它只登记预期身份，不代表客户端已经上线。使用 `allow` 在场景或席位配置中列出允许的动作 ID，席位值优先。实时场景默认决策间隔 250 ms、决策预算 2500 ms，可在席位设置 `interval_ms` 和 `budget_ms`。

## 工具调用和预算

[tool-caller](../agents/tool-caller/main.py) 实现了兼容 Chat Completions 的工具调用接口。它将当前动作 Schema 按 `action_0` 等临时名称发给模型，要求返回一个已知工具和 JSON 参数。Host 按原始动作再次校验。默认走本地规则，自动化测试使用本机假 endpoint，未发送到商业模型。

要接入已经有权调用的本机模型，将某个 AI 席位的 agent 和 agent_config 设为下列内容，其他席位字段保持原样。

```json
{
  "agent": "org.openplayer.tool-caller",
  "budget_ms": 6000,
  "agent_config": {
    "endpoint": "http://127.0.0.1:8000/v1/chat/completions",
    "model": "your-local-model",
    "max_calls": 5,
    "dry_run": false
  }
}
```

开启后会把本席位的观测、合法选择和动作定义发给指定端点。外部供应商可能产生费用或保留输入，请按自己的授权使用。密钥只从 `OPENPLAYER_API_KEY` 环境变量读取，不写进配置。max_calls 由宿主按席位决策次数保守限额，超时同样占预算，重启不能补回。usage 由服务端响应提供，不能替代实际账单。仅在需要接入其他端点时才启用此配置。

## 移除与验证

`python -m openplayer plugin remove me.buddy` 只移除注册项，保留源文件。`OPENPLAYER_HOME` 下的 `plugins.json` 是本机 ID 到路径的映射。同一 ID 与另一个目录冲突会报错。清单在启动时读取，更新包后重新开局。`tests/test_extensions.py` 从独立工作目录和临时注册表验证跨语言策略、三人游戏、兼容性拒绝及卸载。
