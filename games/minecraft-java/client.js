'use strict'

const mineflayer = require('mineflayer')
const { pathfinder, Movements, goals } = require('mineflayer-pathfinder')
const { HOST, VERSION, portOf } = require('./scenario')

function connect (port, username) {
  if (typeof username !== 'string' || !/^[A-Za-z0-9_]{3,16}$/.test(username)) throw new Error('BAD_USERNAME')
  const bot = mineflayer.createBot({
    host: HOST, port: portOf(port), username, version: VERSION, auth: 'offline',
    viewDistance: 'tiny', hideErrors: true, respawn: false
  })
  bot.loadPlugin(pathfinder)
  bot.once('spawn', () => {
    const movement = new Movements(bot)
    Object.assign(movement, {
      canDig: false, allow1by1towers: false, scafoldingBlocks: [],
      canOpenDoors: false, allowParkour: false, allowSprinting: false, maxDropDown: 1
    })
    bot.pathfinder.setMovements(movement)
    bot.pathfinder.tickTimeout = 15
    bot.pathfinder.thinkTimeout = 500
    bot.pathfinder.searchRadius = 48
  })
  return bot
}

function neutral (bot) {
  bot.pathfinder?.setGoal(null)
  if (bot.targetDigBlock) bot.stopDigging()
  bot.clearControlStates?.()
}

module.exports = { connect, goals, neutral }
