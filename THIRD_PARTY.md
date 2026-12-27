# Third-party components

OpenPlayer provides adapters, local launchers, and observation-based viewers. The Apache-2.0 license in this repository covers OpenPlayer's original work. Upstream components have separate licenses and terms.

| Component | Use in this project | Distribution |
| --- | --- | --- |
| [Mineflayer](https://github.com/PrismarineJS/mineflayer) and [mineflayer-pathfinder](https://github.com/PrismarineJS/mineflayer-pathfinder) | Java protocol client and navigation | Installed through npm |
| [Flying Squid](https://github.com/PrismarineJS/flying-squid) and [vec3](https://github.com/PrismarineJS/node-vec3) | Local Java-compatible server and vector operations | Installed through npm |
| [StereoTanks](https://github.com/INIT-SGGW/HackArena2.5-StereoTanks/releases/tag/v1.0.2) | Server and optional client for the tank scenarios | Separately downloaded Win-x64 archive, verified by the installer |
| [StereoTanks Python SDK](https://github.com/INIT-SGGW/HackArena2.5-StereoTanks-Python) | Reference for the game protocol | The adapter talks directly to the server |
| [websockets](https://github.com/python-websockets/websockets) | Python WebSocket transport | Installed with pip |

See the [npm lockfile](games/minecraft-java/package-lock.json) and [Python requirements](games/stereotanks/requirements.txt) for versions. The release contains local test telemetry, protocol fixtures, and server-generated match records. The diagrams and previews render these observations. The source package does not contain game executables, Minecraft assets, Mojang server files, or dependency directories.

Minecraft is a name used to describe protocol compatibility. OpenPlayer is an independent project, unaffiliated with Mojang or Microsoft. Use an authorized client and a server that allows automated players. The example server is restricted to loopback.
