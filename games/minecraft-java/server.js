'use strict'

// Separate scenario process. The game adapter only gets a normal player connection.
const { createMCServer } = require('flying-squid')
const { Vec3 } = require('vec3')
const { HOST, VERSION, SPAWN, LOGS, portOf } = require('./scenario')
const port = portOf(process.argv[2])
const corner = process.argv.includes('--corner')
const server = createMCServer({
  host: HOST, port, version: VERSION, motd: 'OpenPlayer local test',
  'online-mode': false, 'everybody-op': false, 'max-players': 4,
  'view-distance': 3, 'max-entities': 64, kickTimeout: 15000,
  gameMode: 0, difficulty: 0, plugins: {}, logging: false,
  'player-list-text': { header: { text: 'OpenPlayer' }, footer: { text: 'Local' } },
  generation: { name: 'superflat', options: { seed: 403 } }
})
server.getSpawnPoint = async () => new Vec3(...SPAWN)
server.on('error', err => { console.error(err.message); process.exit(1) })
server.on('ready', async () => {
  const address = server._server.socketServer.address()
  if (address.address !== HOST) throw new Error('Expected a loopback socket')
  async function place (pos, type) {
    await server.setBlock(server.overworld, new Vec3(...pos), server.registry.blocksByName[type].defaultState)
  }
  for (const pos of LOGS) await place(pos, 'oak_log')
  if (corner) {
    for (const z of [5, 6, 7]) {
      for (const y of [5, 6]) await place([7, y, z], 'stone')
    }
  }
  console.log(JSON.stringify({ type: 'listening', host: HOST, port, version: VERSION, corner }))
})
server.on('newPlayer', player => {
  // Flying Squid 1.12.0 sends the initial tab list to *other* clients only.
  // Also deliver the actual roster to the joiner before named_entity_spawn,
  // or a player who joined second cannot resolve an existing player's UUID.
  const originalList = server._sendPlayerList
  server._sendPlayerList = joiner => {
    originalList(joiner)
    joiner._client.write('player_info', {
      action: 'add_player',
      data: server.players.map(p => ({
        uuid: p.uuid, name: p.username, properties: p.profileProperties,
        gamemode: p.gameMode, ping: p._client.latency
      }))
    })
  }
  player.on('dug_done', ({ block, position }, cancelled) => {
    console.log(JSON.stringify({ type: 'dug', block: block.name, position, cancelled }))
  })
})
