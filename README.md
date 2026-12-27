# OpenPlayer

**Write one teammate policy and run it in different games.** OpenPlayer connects agents to local games through a small, versioned protocol. A player can take control, interrupt an action, and replay what the agent actually saw.

**English** · [简体中文](README.zh-CN.md) · [Releases](https://github.com/HIT-xsw/OpenPlayer/releases) · [Contributing](CONTRIBUTING.md)

[![Tests](https://github.com/HIT-xsw/OpenPlayer/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/HIT-xsw/OpenPlayer/actions/workflows/test.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-2463d4)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776ab)](#quick-start)

![The same squadmate policy following a leader in two recorded game sessions](docs/images/squadmate.gif)

Both panels show recorded observations, aligned to the first follow command. Blue is the agent. Green is its teammate. The [same Python policy](agents/squadmate/main.py) drives a Mineflayer client on the left and a heavy tank on the right.

**[Download the interactive replay](https://github.com/HIT-xsw/OpenPlayer/releases/download/v0.1.0/OpenPlayer-demo.html)** and open it locally in a browser. Switch seats, scrub the timeline, or jump to a command. The HTML file contains both recordings and works offline.

## Quick start

You need Python 3.11 or later. The training room and replay viewer use only the standard library. The built-in policies run without an API key.

```sh
git clone https://github.com/HIT-xsw/OpenPlayer.git
cd OpenPlayer
python play.py demo --open
```

Select **等待** to hold position, **继续** to resume, or **紧急停止** to stop and lock the seat. Press Ctrl+C in the terminal to end the session. The local console is currently in Chinese. See the [Minecraft console](docs/images/minecraft.png) and [tank replay](docs/images/tanks.png).

On Windows, you can also unpack the [v0.1.0 source bundle](https://github.com/HIT-xsw/OpenPlayer/releases/download/v0.1.0/OpenPlayer-v0.1.0.zip) and run `start.cmd`. Options 5 and 6 open the recorded sessions without installing either game.

### Play locally

Run one command at a time. Use `--install` on the first run to fetch the game dependencies. Add `--port 0` to let the OS choose a free console port.

| Session | Command | Requirements beyond Python |
| --- | --- | --- |
| Minecraft Java with a moving leader | `python play.py minecraft --install --patrol --open` | Node.js 22+ and npm |
| StereoTanks, four bots | `python play.py tanks --install --open --stay` | Windows x64 and pip |
| Three independent card players | `python play.py cards --open --stay` | None |
| Replay a recorded match | `python -m openplayer replay examples/replays/tanks --open` | None |

**Minecraft Java** uses a loopback-only Flying Squid server speaking the Java 1.16.5 protocol. Try `--corner` to put an obstacle in the path. Request three logs, then rally the bot before it finishes. The result records how many items reached the inventory. To reserve the leader seat for your own authorized client, use `--leader YourName` instead of `--patrol`.

**StereoTanks** runs a local v1.0.2 server. The blue heavy tank follows its teammate while the other three bots defend capture zones. Use `tanks-human` in place of `tanks` to reserve the blue light tank for a client. The terminal prints the server replay path. [Joining instructions](games/stereotanks/README.md)

Both adapters were exercised against local servers with scripted players. Human participation through the original GUI remains unverified. OpenPlayer renders the observations available to each seat. It does not distribute the upstream games.

## How a policy travels between games

The [squadmate agent](agents/squadmate/main.py) only needs the `coop.squad@1` capability. It requests an intent by logical target. The game adapter owns pathfinding, steering, and cancellation.

```python
from openplayer.sdk import run_agent

def decide(ctx):
    team = ctx.view["coop.squad@1"]
    if ctx.active or team["contact"] != "visible" or not team.get("leader_ref"):
        return ctx.abstain()
    return ctx.intent("coop.follow@1", target=team["leader_ref"])

if __name__ == "__main__":
    run_agent(decide)
```

Try the policy on a recorded observation from each game. Both commands should return `coop.follow@1` with target `p2`. The card game exposes a turn window and private choices instead, so the host rejects this policy before it starts.

```sh
python -m openplayer test agent org.openplayer.squadmate --fixture minecraft/rally
python -m openplayer test agent org.openplayer.squadmate --fixture stereotanks/rally
```

### Add a game or agent

Each plugin is a directory with a `plugin.json` manifest and an executable entry point. The host starts one agent process and one game process per controlled seat. They exchange UTF-8 JSON Lines through the host. A slow agent does not own the game's tick loop.

```sh
python -m openplayer init agent me.buddy --template python
python -m openplayer plugin add me.buddy
python play.py demo --seat pilot --agent me.buddy --open
```

For a turn-based game, start from the three-player template. Each player receives its own legal choices. The sample session should complete nine turns with scores 12, 15, and 18.

```sh
python -m openplayer init game me.cards --template python-turn
python -m openplayer plugin add me.cards
python -m openplayer test game me.cards --driver scripted
```

| Extension point | Start here |
| --- | --- |
| Python game or agent | [SDK](openplayer/sdk.py) · [Real-time game](games/lab/main.py) · [Turn-based game](games/cards/main.py) |
| Other languages | [Node.js agent](templates/node-agent.js) · [Minecraft bridge](games/minecraft-java/main.js) |
| LLM tools | [Chat Completions adapter](agents/tool-caller/main.py), offline by default |
| Capabilities and commands | [Author guide](docs/extensions.md) · [Protocol 1.0](docs/protocol.md) · [Scenarios](scenarios/) |

## Verification

The [verification report](docs/verification.md) records the test conditions, failed trials, and scope. Minecraft completed five open-ground and five corner rallies. In StereoTanks, all five controlled corridor trials completed in 7–12 ticks. Five separate random-spawn trials did not satisfy the same setup and timing criteria.

```sh
python -m unittest discover -s tests -v
python games/stereotanks/verify_evidence.py
```

The second command checks 1,100 recorded ticks against server replays from 11 matches. For the Node.js tests, run `npm ci --ignore-scripts` and `npm test` in `games/minecraft-java`. The [release evidence bundle](https://github.com/HIT-xsw/OpenPlayer/releases/download/v0.1.0/OpenPlayer-v0.1.0-evidence.zip) includes longer traces, native replays, and the no-action comparison.

## Local access and licensing

Run only trusted plugins. They execute with your OS account's privileges. Keep the console session URL private, review exported fields before sharing, and use bots only where permitted. External model calls are opt-in and can send observations to the configured provider.

OpenPlayer is licensed under the [Apache License 2.0](LICENSE). See [third-party components](THIRD_PARTY.md) for upstream projects and boundaries.
