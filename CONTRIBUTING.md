# Contributing to OpenPlayer

Start with a local plugin. You can develop a game or an agent outside this repository without changing the host or registering a package online.

## Run the checks

Use Python 3.11 or newer. The JavaScript example and Minecraft adapter need Node.js 22 or newer. CI uses Node.js 24.

```sh
python -m unittest discover -s tests -v
python games/stereotanks/verify_evidence.py
cd games/minecraft-java
npm ci --ignore-scripts --no-fund --no-audit
npm test
```

On Windows, use `npm.cmd` if PowerShell blocks npm scripts. Run `node live.js --corner` in that directory for an additional loopback integration test. This launches a temporary Flying Squid server and two clients.

## Choose an extension point

- **Agents** can use `python -m openplayer init agent me.example --template python` or replace `python` with `node`. Declare only the capabilities you need. Include a successful decision and an abstention or invalid-target test.
- **Games** can use `python -m openplayer init game me.example --template python` for real-time input or `--template python-turn` for a turn window. Release all inputs on interrupt and close. Test that old tasks cannot write after cancellation.
- **Shared capabilities** need a versioned ID, an example observation, action schemas, and a description of what success means in each adapter. Keep game-specific actions in the plugin.
- **Bug reports** should include OS, runtime versions, game version, a minimal scenario, and the sequence of actions. Review any traces before attaching them. Remove secrets, private messages, personal paths, account identifiers, and session links.

## Pull requests

Describe the behavior change, list the checks you ran, and identify anything you could not test. Distinguish fixture tests, automated clients on a real server, and human GUI sessions. Keep game binaries, third-party assets, local installs, and live credentials out of the repository. Use the upstream license for any permitted third-party material.

The [plugin guide](docs/extensions.md) and [wire protocol](docs/protocol.md) are available in Chinese. See the [Python SDK](openplayer/sdk.py) and [JavaScript example](templates/node-agent.js) for executable references.
