'use strict'

// A second real offline Java client for unattended tests. No server APIs.
const { connect, neutral, goals } = require('./client')
const { portOf } = require('./scenario')
const { createInterface } = require('node:readline')
const guide = connect(portOf(process.argv[2]), 'Guide')
const emit = (type, extra = {}) => console.log(JSON.stringify({ type, position: guide.entity?.position, ...extra }))
const walk = x => guide.pathfinder.setGoal(new goals.GoalBlock(x, 5, 6))

guide.once('spawn', async () => {
  await guide.waitForChunksToLoad()
  emit('spawn')
  if (!process.argv.includes('--manual')) walk(10)
  const commands = createInterface({ input: process.stdin })
  commands.on('line', line => {
    switch (line.trim()) {
      case 'east': walk(10); break
      case 'west': walk(4); break
      case 'left': walk(2); break
      case 'right': walk(12); break
      case 'far': walk(18); break
      case 'hold': neutral(guide); emit('hold'); break
      case 'quit': guide.quit(); break
    }
  })
})
guide.on('goal_reached', () => emit('arrived'))
guide.on('playerJoined', player => { if (player.username !== guide.username) emit('peer') })
guide.on('end', reason => { emit('end', { reason }); process.exit(0) })
guide.on('error', error => { console.error(error.message); process.exit(1) })
