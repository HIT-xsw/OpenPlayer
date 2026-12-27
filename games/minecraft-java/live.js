'use strict'

// Standalone integration check, not a replacement for a human-player trial.
// All three Node children exit on cleanup. No browser, GUI or account is used.
const { spawn } = require('node:child_process')
const { createInterface } = require('node:readline')
const { setTimeout: sleep } = require('node:timers/promises')
const { createServer } = require('node:net')
const { once } = require('node:events')
const assert = require('node:assert/strict')
const { HOST, portOf } = require('./scenario')

const children = []
const events = []
const corner = process.argv.includes('--corner')
const trace = process.argv.includes('--trace')
const start = performance.now()
const elapsed = () => Math.round(performance.now() - start)
const report = detail => console.log(JSON.stringify({ ms: elapsed(), ...detail }))

async function freePort () {
  const socket = createServer()
  socket.listen(0, HOST)
  await once(socket, 'listening')
  const port = socket.address().port
  socket.close()
  await once(socket, 'close')
  return portOf(port)
}

function launch (name, args = []) {
  const child = spawn(process.execPath, [name + '.js', ...args], {
    cwd: __dirname, windowsHide: true, stdio: ['pipe', 'pipe', 'inherit']
  })
  children.push(child)
  child.stdin.on('error', () => {}) // Exit and errors are checked below.
  const record = value => {
    const entry = { source: name, ...value }
    events.push(entry)
    if (trace) report(entry)
  }
  child.on('exit', code => record({ type: 'exit', code }))
  child.on('error', error => record({ type: 'error', reason: error.message }))
  createInterface({ input: child.stdout }).on('line', line => {
    if (name === 'server' && !line.startsWith('{')) return // upstream terminal log
    try { record(JSON.parse(line)) } catch { record({ type: 'error', reason: 'INVALID_JSONL' }) }
  })
  return child
}

async function wait (from, source, type, condition = () => true, timeout = 15000) {
  const deadline = elapsed() + timeout
  while (elapsed() < deadline) {
    for (; from < events.length; from++) {
      const message = events[from]
      if (message.source === source && message.type === type && condition(message)) return message
      if (message.type === 'error' || (message.type === 'exit' && message.source !== 'leader')) {
        throw new Error(JSON.stringify(message))
      }
    }
    await sleep(20)
  }
  throw new Error('Timeout waiting for ' + source + ' ' + type + ' ' + JSON.stringify(events.at(-1)))
}

function cleanup () {
  for (const child of children.reverse()) {
    if (child.exitCode === null && !child.killed) child.kill()
  }
}
process.once('exit', cleanup)
process.once('SIGINT', () => process.exit(130))
process.once('SIGTERM', () => process.exit(143))

const squad = m => m.view['coop.squad@1']
const world = m => m.view['minecraft.java@1']
const observe = (fn = () => true, from = events.length) => wait(from, 'main', 'observation', fn, 10000)
async function run () {
  const port = await freePort()
  launch('server', [port, ...(corner ? ['--corner'] : [])])
  await wait(0, 'server', 'listening', m => m.host === HOST, 45000)
  const leader = launch('leader', [port])
  const steer = command => {
    if (trace) report({ source: 'driver', leader_command: command })
    leader.stdin.write(command + '\n')
  }
  const arrival = await wait(0, 'leader', 'arrived', undefined, 45000)
  const game = launch('main')
  const send = msg => {
    if (trace) report({ source: 'driver', message: msg })
    game.stdin.write(JSON.stringify(msg) + '\n')
  }
  send({ type: 'init', protocol: '1.0', session_id: 'mc-live', epoch: 1,
    config: { host: HOST, port, allow_collect: true },
    seat: { id: 'bot', username: 'OpenMate', leader: 'Guide' } })
  const ready = await wait(0, 'main', 'ready', undefined, 45000)
  assert.ok(ready.provides.includes('minecraft.collect@1'))
  let rev = ready.control_rev
  let serial = 0
  let active
  const renew = setInterval(() => {
    if (active) send({ type: 'renew', control_rev: rev, epoch: 1, command_id: active })
  }, 800)
  renew.unref()

  async function issue (action, args = {}) {
    const observation = await observe()
    const from = events.length
    const id = 'c' + ++serial
    send({ type: 'command', command_id: id, control_rev: rev, epoch: 1, source: 'owner',
      action, args, expected_active_id: null, based_on_seq: observation.obs_seq,
      start_within_ms: 2000, run_timeout_ms: 30000 })
    const ack = await wait(from, 'main', 'ack', m => m.command_id === id)
    assert.equal(ack.status, 'ACCEPTED', ack.reason)
    active = id
    return { id, from, initial: squad(observation).distance }
  }
  async function result (task, status, timeout = 10000) {
    const m = await wait(task.from, 'main', 'result', m => m.command_id === task.id, timeout)
    assert.equal(m.status, status, JSON.stringify(m))
    active = null
    return m
  }
  async function interrupt (task, stop = false) {
    const from = events.length
    const request_id = 'i' + serial
    send({ type: 'interrupt', request_id, expected_rev: rev, expected_task_id: task.id, stop })
    const reply = await wait(from, 'main', 'released', m => m.request_id === request_id)
    assert.equal(reply.control_rev, ++rev)
    assert.equal(reply.active, null)
    return result(task, 'CANCELLED')
  }
  async function rally () {
    const before = elapsed()
    const task = await issue('coop.rally@1', { target: 'p2' })
    const done = await result(task, 'SUCCEEDED')
    const [a, b] = done.evidence.obs_seq
    assert.equal(b, a + 1)
    const stable = events.filter(m => m.type === 'observation' && [a, b].includes(m.obs_seq))
    assert.equal(stable.length, 2)
    assert.ok(stable.every(m => squad(m).in_range && !world(m).digging))
    const ms = elapsed() - before
    assert.ok(ms <= 10000 && task.initial > 3)
    report({ check: 'rally', initial: task.initial, final: squad(stable[1]).distance, stable: [a, b], duration_ms: ms })
  }
  async function moveGuide (direction) {
    const from = events.length
    steer(direction)
    await wait(from, 'leader', 'arrived')
    await observe(m => !squad(m).in_range && squad(m).contact === 'visible')
  }

  const first = await observe(m => squad(m).contact === 'visible')
  report({ check: 'connected', port, corner, bot: world(first).position, guide: arrival.position })
  for (let i = 0; i < 5; i++) {
    if (i) await moveGuide(i % 2 === 1 ? 'left' : 'right')
    await rally()
  }
  const collect = await issue('minecraft.collect@1', { count: 2 })
  await observe(m => world(m).digging && world(m).inventory.oak_log === 1, collect.from)
  const partial = await interrupt(collect)
  assert.equal(partial.evidence.collected, 1)
  await rally()
  assert.equal(events.filter(m => m.source === 'server' && m.type === 'dug' && !m.cancelled).length, 1)
  report({ check: 'partial', ...partial.evidence })
  const finish = await issue('minecraft.collect@1', { count: 1 })
  const full = await result(finish, 'SUCCEEDED', 15000)
  assert.equal(full.evidence.collected, 1)
  report({ check: 'collect', ...full.evidence })

  const follow = await issue('coop.follow@1', { target: 'p2' })
  await observe(m => world(m).moving && squad(m).distance < follow.initial - 0.2)
  await interrupt(follow)
  await result(await issue('coop.hold@1'), 'SUCCEEDED')
  const still = await observe()
  await observe(m => m.obs_seq >= still.obs_seq + 10)
  const held = events.filter(m => m.type === 'observation' && m.obs_seq >= still.obs_seq)
  assert.ok(held.every(m => !world(m).moving && !world(m).digging))
  const resume = await issue('coop.follow@1')
  await observe(m => squad(m).in_range)
  steer('far')
  await observe(m => world(m).moving && !squad(m).in_range)
  const stopped = await interrupt(resume, true)
  assert.equal(stopped.reason, 'STOPPED')
  const index = events.length
  const initial = await observe()
  await observe(m => m.obs_seq >= initial.obs_seq + 10)
  assert.ok(events.slice(index).every(m => m.type !== 'observation' || (!world(m).moving && !world(m).digging)))
  report({ check: 'hold_resume_stop', control_rev: rev, observations: 10 })
  const expired = await issue('coop.follow@1')
  clearInterval(renew)
  const stoppedAt = elapsed()
  const expiredResult = await result(expired, 'CANCELLED', 5500)
  assert.equal(expiredResult.reason, 'LEASE_EXPIRED')
  const expiry = await wait(expired.from, 'main', 'released')
  assert.equal(expiry.control_rev, ++rev)
  assert.equal(expiry.active, null)
  report({ check: 'lease_expired', control_rev: rev, elapsed_since_ack_ms: elapsed() - stoppedAt })
  const lost = await issue('coop.follow@1')
  steer('quit')
  const failure = await result(lost, 'FAILED')
  assert.equal(failure.reason, 'TARGET_LOST')
  await observe(m => squad(m).contact === 'lost' && squad(m).in_range === null)
  report({ check: 'target_lost', reason: failure.reason })
  send({ type: 'close' })
  await wait(0, 'main', 'ended')
  const exit = await wait(0, 'main', 'exit')
  assert.equal(exit.code, 0)
  report({ check: 'complete', status: 'PASS' })
}

run().catch(err => {
  console.error(err)
  process.exitCode = 1
}).finally(cleanup)
