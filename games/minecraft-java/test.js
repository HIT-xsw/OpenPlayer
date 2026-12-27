'use strict'

// Deterministic executor tests. live.js separately exercises real protocol clients.
const test = require('node:test')
const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const { Vec3 } = require('vec3')
const { Executor } = require('./execution')

function setup (allow = false) {
  let time = 0
  const out = []
  const writes = []
  const leader = { id: 2, username: 'Guide', position: new Vec3(10.5, 5, 6.5) }
  const bot = Object.assign(new EventEmitter(), {
    entity: { id: 1, position: new Vec3(4.5, 5, 6.5), onGround: true },
    players: { Guide: { entity: leader } }, entities: { 2: leader },
    inventory: { items: () => [] }, game: { dimension: 'overworld', gameMode: 'survival' },
    pathfinder: { isMoving: () => false, setGoal: g => writes.push(g) },
    clearControlStates () {}, blockAt: pos => ({ name: 'oak_log', position: pos })
  })
  const init = {
    session_id: 's', epoch: 1, config: { allow_collect: allow }, seat: { id: 'bot', leader: 'Guide' }
  }
  const e = new Executor(bot, init, x => out.push(x), () => time)
  e.observe()
  const command = (changes = {}) => e.receive({
    type: 'command', command_id: 'c1', control_rev: 0, epoch: 1, based_on_seq: 1,
    start_within_ms: 500, run_timeout_ms: 60000, expected_active_id: null, source: 'agent',
    action: 'coop.follow@1', args: { target: 'p2' }, ...changes
  })
  const interrupt = (changes = {}) => e.receive({
    type: 'interrupt', request_id: 'i1', expected_rev: 0, expected_task_id: 'c1', ...changes
  })
  const at = ms => { time = ms; e.expire() }
  return { bot, e, command, interrupt, out, writes, at, leader }
}

test('deduplicates commands and interrupts, rejects conflicting arguments and stale releases', () => {
  const { command, interrupt, out, writes, e } = setup()
  command()
  command()
  assert.equal(out.at(-1).status, 'ACCEPTED')
  assert.equal(writes.length, 1)
  command({ action: 'coop.rally@1' })
  assert.equal(out.at(-1).reason, 'ID_CONFLICT')
  interrupt({ request_id: 'wrong', expected_task_id: 'c2' })
  assert.equal(out.at(-1).active, 'c1')
  interrupt()
  interrupt()
  assert.equal(e.rev, 1)
  assert.equal(writes.length, 2)
  assert.equal(writes.at(-1), null)
  command()
  assert.equal(out.at(-1).status, 'CANCELLED')
  assert.equal(writes.length, 2)
})

test('invalid session, seat, rev, age, target, count or permission never creates a path', () => {
  const { command, writes, out, at } = setup()
  const cases = [
    { session_id: 'old' }, { seat_id: 'another' }, { epoch: 2 }, { control_rev: 1 },
    { based_on_seq: 999 }, { args: { target: 'p3' } }, { source: 'admin' },
    { action: 'minecraft.collect@1', args: { count: 1 } }, { action: 'unknown' }
  ]
  for (const [index, options] of cases.entries()) {
    command({ ...options, command_id: String(index) })
    assert.equal(out.at(-1).status, 'REJECTED')
  }
  at(501)
  command()
  assert.equal(out.at(-1).reason, 'EXPIRED')
  assert.deepEqual(writes, [])
  const local = setup(true)
  local.command({ action: 'minecraft.collect@1', args: { count: 4 } })
  assert.equal(local.out.at(-1).reason, 'BAD_ARGS')
  assert.deepEqual(local.writes, [])
})

test('mismatched and late renewals cannot prolong or resurrect a task', () => {
  const { command, at, e, out, writes } = setup()
  command()
  at(2000)
  const heartbeat = { type: 'renew', epoch: 1, control_rev: 0, command_id: 'c1' }
  e.receive(heartbeat)
  at(4000)
  assert.equal(e.active.id, 'c1')
  e.receive({ ...heartbeat, epoch: 0 })
  at(5001)
  e.receive(heartbeat)
  assert.equal(e.active, null)
  assert.equal(out.at(-1).type, 'released')
  assert.equal(out.at(-1).control_rev, 1)
  assert.equal(out.at(-1).reason, 'LEASE_EXPIRED')
  assert.equal(writes.at(-1), null)
})

test('rally needs two consecutive close observations, follow reports loss without claiming arrival', () => {
  const { command, e, leader, bot, out } = setup()
  assert.deepEqual(out.at(-1).view['minecraft.java@1'].leader_position, [10.5, 5, 6.5])
  command({ action: 'coop.rally@1' })
  leader.position.x = 6
  e.observe()
  leader.position.x = 12
  e.observe()
  leader.position.x = 6
  e.observe()
  assert.ok(e.active)
  e.observe()
  assert.deepEqual(out.at(-1).evidence.obs_seq, [4, 5])
  command({ command_id: 'follow' })
  e.observe()
  e.observe()
  assert.ok(e.active)
  bot.emit('entityGone', leader)
  assert.equal(out.at(-1).reason, 'TARGET_LOST')
  delete bot.players.Guide
  e.observe()
  assert.equal(out.at(-1).view['coop.squad@1'].in_range, null)
  assert.equal(out.at(-1).view['minecraft.java@1'].leader_position, null)
})

test('late dig rejection cannot clear a new rally or write after its release', async () => {
  const { command, interrupt, e, bot, writes, out } = setup(true)
  bot.entity.position.z = 8.5
  let reject
  bot.canDigBlock = bot.canSeeBlock = () => true
  bot.lookAt = async () => {}
  bot.dig = block => new Promise((resolve, no) => { reject = no; bot.targetDigBlock = block })
  bot.stopDigging = () => { bot.targetDigBlock = null }
  command({ action: 'minecraft.collect@1', args: { count: 1 } })
  e.observe()
  assert.ok(bot.targetDigBlock)
  interrupt()
  assert.equal(out.at(-2).evidence.collected, 0)
  command({ action: 'coop.rally@1', command_id: 'c2', control_rev: 1 })
  const count = writes.length
  reject(new Error('Digging aborted'))
  await Promise.resolve()
  assert.equal(e.active.id, 'c2')
  assert.equal(writes.length, count)
  assert.ok(writes.at(-1))
})
