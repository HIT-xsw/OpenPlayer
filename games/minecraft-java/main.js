'use strict'

// Host transport. Never let a dependency put diagnostic output in the JSONL stream.
console.log = console.info = console.debug = console.error
const { createInterface } = require('node:readline')
const { connect, neutral } = require('./client')
const { Executor } = require('./execution')
const { HOST, VERSION } = require('./scenario')
const send = value => process.stdout.write(JSON.stringify(value) + '\n')
let bot, executor, stopping = false, startup, watchdog
const input = createInterface({ input: process.stdin, crlfDelay: Infinity })

function close (reason, failed = false) {
  if (stopping) return
  stopping = true
  clearInterval(watchdog)
  clearTimeout(startup)
  if (executor?.active) executor.finish(reason === 'CLOSED' ? 'CANCELLED' : 'UNKNOWN', reason)
  else if (bot?.entity && bot.pathfinder) neutral(bot)
  if (failed) send({ type: 'error', reason })
  send({ type: 'ended', reason })
  input.close()
  const done = () => process.stdout.write('', () => process.exit(failed ? 1 : 0))
  if (!bot || bot._client.ended) return done()
  bot.once('end', done)
  bot.quit()
  setTimeout(done, 750).unref()
}

function open (msg) {
  if (bot || msg.protocol !== '1.0' || !msg.session_id || !Number.isInteger(msg.epoch) ||
      msg.config?.host !== HOST || !Number.isInteger(msg.config.port) || !msg.seat?.id ||
      (msg.seat.leader !== undefined && (typeof msg.seat.leader !== 'string' ||
        !/^[A-Za-z0-9_]{3,16}$/.test(msg.seat.leader) ||
        msg.seat.leader.toLowerCase() === String(msg.seat.username).toLowerCase()))) {
    return close('INVALID_INIT', true)
  }
  bot = connect(msg.config.port, msg.seat.username)
  startup = setTimeout(() => close('SPAWN_TIMEOUT', true), 20000)
  bot.on('error', error => close(error.code || 'CONNECTION_ERROR', true))
  bot.on('end', () => close('DISCONNECTED'))
  bot.on('kicked', () => close('KICKED'))
  // A death/world replacement invalidates all entity references. Host opens the next epoch.
  bot.on('death', () => close('DEATH'))
  bot.on('respawn', () => close('WORLD_CHANGED'))
  bot.once('spawn', async () => {
    try {
      await bot.waitForChunksToLoad()
      if (stopping) return
      if (bot.version !== VERSION || bot.username !== msg.seat.username) return close('IDENTITY_OR_VERSION_MISMATCH', true)
      clearTimeout(startup)
      executor = new Executor(bot, msg, send)
      send({ type: 'ready', provides: executor.provides, control_rev: 0 })
      executor.observe()
      let last = performance.now()
      bot.prependListener('physicsTick', () => {
        if (stopping) return
        executor.expire()
        if (performance.now() - last >= 90) {
          last = performance.now()
          executor.observe()
        }
      })
      watchdog = setInterval(() => executor.expire(), 50)
    } catch (err) {
      console.error(err.message)
      close('WORLD_UNAVAILABLE', true)
    }
  })
}

input.on('line', line => {
  if (stopping) return
  try {
    const msg = JSON.parse(line)
    if (msg.type === 'init') open(msg)
    else if (msg.type === 'close') close('CLOSED')
    else if (executor) executor.receive(msg)
    else if (msg.type === 'command') send({ type: 'ack', command_id: msg.command_id, status: 'REJECTED', reason: 'NOT_READY' })
  } catch (error) {
    console.error(error.message)
    close('INVALID_MESSAGE', true)
  }
})
input.on('close', () => close('CLOSED'))
process.on('SIGTERM', () => close('CLOSED'))
process.on('SIGINT', () => close('CLOSED'))
process.stdout.on('error', () => {
  if (bot?.entity) neutral(bot)
  bot?.quit()
  process.exit(1)
})
