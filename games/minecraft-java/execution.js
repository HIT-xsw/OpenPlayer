'use strict'

const { Vec3 } = require('vec3')
const { goals, neutral } = require('./client')
const { LOGS } = require('./scenario')
const manifest = require('./plugin.json')

const FOLLOW = 'coop.follow@1'
const RALLY = 'coop.rally@1'
const HOLD = 'coop.hold@1'
const COLLECT = 'minecraft.collect@1'
const round = x => Math.round(x * 1000) / 1000
const xyz = p => [p.x, p.y, p.z].map(round)
const horizontal = (a, b) => Math.hypot(a.x - b.x, a.z - b.z)
const logPositions = LOGS.map(p => new Vec3(...p))
const object = o => !!o && typeof o === 'object' && !Array.isArray(o)
const positive = n => Number.isSafeInteger(n) && n > 0
const digest = value => JSON.stringify(value, (k, v) => object(v)
  ? Object.fromEntries(Object.keys(v).sort().map(key => [key, v[key]])) : v)
function remember (cache, key, value, limit = 512) {
  cache.set(key, value)
  if (cache.size > limit) cache.delete(cache.keys().next().value)
}

class Executor {
  constructor (bot, init, send, clock = () => performance.now()) {
    this.bot = bot
    this.init = init
    this.send = send
    this.clock = clock
    this.active = null
    this.rev = 0
    this.obs = 0
    this.seen = false
    this.times = new Map()
    this.commands = new Map()
    this.releases = new Map()
    this.allowCollect = init.config.allow_collect === true &&
      bot.game.dimension === 'overworld' && bot.game.gameMode === 'survival'
    this.provides = manifest.provides.filter(x => x !== COLLECT || this.allowCollect)
    bot.on('playerCollect', (player, item) => {
      const t = this.active
      if (t?.action === COLLECT && t.target && player.id === bot.entity.id &&
          item.getDroppedItem?.()?.name === 'oak_log' && item.position.distanceTo(t.target) < 4) {
        t.pickups++
      }
    })
    bot.on('entityGone', entity => {
      if (this.active?.leader === entity) this.finish('FAILED', 'TARGET_LOST')
    })
  }

  leader () {
    const name = this.init.seat.leader
    const entity = name && this.bot.players[name]?.entity
    if (entity && entity !== this.bot.entity && entity.isValid !== false &&
        entity.username === name && this.bot.entities[entity.id] === entity) {
      this.seen = true
      return entity
    }
    return null
  }

  inventory () {
    return this.bot.inventory.items().reduce((count, item) =>
      count + (item.name === 'oak_log' ? item.count : 0), 0)
  }

  squad (leader) {
    const p = this.bot.entity.position
    const distance = leader && horizontal(p, leader.position)
    return {
      leader_ref: this.init.seat.leader ? 'p2' : null,
      contact: leader ? 'visible' : this.seen ? 'lost' : 'unavailable',
      in_range: leader ? distance <= 3 && Math.abs(p.y - leader.position.y) <= 1 &&
        this.bot.entity.onGround && !this.bot.entity.isInWater && !this.bot.entity.isInLava : null,
      distance: leader ? round(distance) : null
    }
  }

  observe () {
    this.expire()
    const b = this.bot
    const leader = this.leader()
    const squad = this.squad(leader)
    const world = {
      position: xyz(b.entity.position), dimension: b.game.dimension,
      leader_position: leader ? xyz(leader.position) : null,
      health: b.health, food: b.food, inventory: { oak_log: this.inventory() },
      nearby_players: Object.values(b.players).filter(p => p.entity && p.entity !== b.entity &&
        p.entity.position.distanceTo(b.entity.position) < 32).length,
      moving: b.pathfinder.isMoving(), digging: !!b.targetDigBlock,
      target: this.active?.target ? xyz(this.active.target) : null
    }
    const view = { 'coop.squad@1': squad, 'minecraft.java@1': world }
    if (this.allowCollect) view[COLLECT] = { available: this.logs().length, limit: LOGS.length }
    remember(this.times, ++this.obs, this.clock(), 256)
    this.send({ type: 'observation', obs_seq: this.obs, view })
    this.advance(leader, squad, true)
  }

  logs () {
    return logPositions.filter(pos => this.bot.blockAt(pos)?.name === 'oak_log')
      .sort((a, b) => a.distanceTo(this.bot.entity.position) - b.distanceTo(this.bot.entity.position))
  }

  expire () {
    const t = this.active
    if (!t) return
    const now = this.clock()
    if (now >= t.lease) {
      this.rev++
      this.finish('CANCELLED', 'LEASE_EXPIRED')
      this.send({ type: 'released', request_id: null, reason: 'LEASE_EXPIRED', control_rev: this.rev, active: null })
    } else if (now >= t.deadline) {
      this.finish('FAILED', 'RUN_TIMEOUT')
    }
  }

  matches (m) {
    return (m.session_id === undefined || m.session_id === this.init.session_id) &&
      (m.seat_id === undefined || m.seat_id === this.init.seat.id)
  }

  receive (m) {
    this.expire()
    if (m.type === 'command') this.command(m)
    else if (m.type === 'interrupt') this.interrupt(m)
    else if (m.type === 'renew' && this.active && this.matches(m) &&
      m.epoch === this.init.epoch && m.control_rev === this.rev && m.command_id === this.active.id) {
      this.active.lease = this.clock() + 3000
    } else if (m.type === 'resync') this.observe()
  }

  validate (m, leader) {
    if (!this.matches(m) || m.epoch !== this.init.epoch) return 'STALE_SESSION'
    if (m.control_rev !== this.rev) return 'STALE_CONTROL'
    if (this.active || m.expected_active_id != null) return 'BUSY'
    if (!['owner', 'agent'].includes(m.source)) return 'UNAUTHORIZED'
    const time = this.times.get(m.based_on_seq)
    if (time === undefined || !positive(m.start_within_ms) || !positive(m.run_timeout_ms) ||
        this.clock() >= time + m.start_within_ms) return 'EXPIRED'
    const args = m.args
    if (!object(args)) return 'BAD_ARGS'
    if (m.action === COLLECT) {
      if (!this.allowCollect) return 'NOT_AUTHORIZED'
      if (Object.keys(args).length !== 1 || !positive(args.count) || args.count > LOGS.length) return 'BAD_ARGS'
      if (this.logs().length < args.count) return 'NOT_ENOUGH_LOGS'
    } else if (m.action === FOLLOW || m.action === RALLY) {
      if (Object.keys(args).some(k => k !== 'target') || ('target' in args && args.target !== 'p2')) return 'BAD_TARGET'
      if (!leader) return 'TARGET_LOST'
    } else if (m.action === HOLD) {
      if (Object.keys(args).length) return 'BAD_ARGS'
    } else return 'BAD_ACTION'
    return null
  }

  command (m) {
    const command_id = m.command_id
    const ack = { type: 'ack', command_id, status: 'REJECTED' }
    if (typeof command_id !== 'string' || !command_id) return this.send({ ...ack, reason: 'BAD_ID' })
    const key = digest(m)
    const old = this.commands.get(command_id)
    if (old) {
      if (old.key !== key) return this.send({ ...ack, reason: 'ID_CONFLICT' })
      this.send(old.ack)
      if (old.result) this.send(old.result)
      return
    }
    const leader = this.leader()
    const reason = this.validate(m, leader)
    const record = { key, ack }
    remember(this.commands, command_id, record)
    const now = this.clock()
    if (reason || now >= this.times.get(m.based_on_seq) + m.start_within_ms) {
      ack.reason = reason || 'EXPIRED'
      return this.send(ack)
    }
    ack.status = 'ACCEPTED'
    const collect = m.action === COLLECT
    this.active = {
      id: command_id, action: m.action, record, lease: now + 3000,
      deadline: now + Math.min(m.run_timeout_ms, collect ? 30000 : Infinity),
      leader: [FOLLOW, RALLY].includes(m.action) ? leader : null, stable: [],
      count: m.args.count, before: this.inventory(), pickups: 0, dug: 0
    }
    this.send(ack)
    if (m.action === HOLD) return this.finish('SUCCEEDED', 'HOLDING')
    this.advance(leader, this.squad(leader), false)
  }

  interrupt (m) {
    const request_id = m.request_id
    const old = this.releases.get(request_id)
    if (old) return this.send(old)
    let reason
    if (!this.matches(m) || (m.epoch !== undefined && m.epoch !== this.init.epoch)) reason = 'STALE_SESSION'
    else if (m.expected_rev !== this.rev) reason = 'STALE_CONTROL'
    else if (this.active && m.expected_task_id !== this.active.id) reason = 'TASK_MISMATCH'
    else {
      this.rev++
      if (this.active) this.finish('CANCELLED', m.stop ? 'STOPPED' : 'INTERRUPTED')
      else neutral(this.bot)
    }
    const reply = { type: 'released', request_id, control_rev: this.rev, active: this.active?.id ?? null, reason }
    remember(this.releases, request_id, reply)
    this.send(reply)
  }

  finish (status, reason) {
    const t = this.active
    if (!t) return
    this.active = null // Invalidate callbacks BEFORE stopping the dig.
    neutral(this.bot)
    const evidence = { position: xyz(this.bot.entity.position) }
    if (t.action === RALLY) Object.assign(evidence, { obs_seq: t.stable, in_range: t.stable.length === 2 })
    if (t.action === COLLECT) {
      const delta = this.inventory() - t.before
      Object.assign(evidence, { inventory_delta: delta, dug: t.dug, pickups: t.pickups,
        collected: Math.max(0, Math.min(delta, t.dug, t.pickups)) })
    }
    const result = { type: 'result', command_id: t.id, status, reason, evidence }
    t.record.result = result
    this.send(result)
  }

  goal (t, goal, dynamic = false) {
    if (t !== this.active) return
    this.bot.pathfinder.setGoal(goal, dynamic)
    this.send({ type: 'event', command_id: t.id, action: t.action, reason: 'PATH_STARTED' })
  }

  advance (leader, squad, observed) {
    const t = this.active
    if (!t) return
    if (t.action === COLLECT) return this.gather(t)
    if (!leader || leader !== t.leader) return this.finish('FAILED', 'TARGET_LOST')
    if (squad.in_range) {
      if (t.walking) neutral(this.bot)
      t.walking = false
      if (t.action === RALLY && observed) {
        t.stable.push(this.obs)
        if (t.stable.length >= 2) this.finish('SUCCEEDED', 'ARRIVED')
      }
    } else {
      t.stable = []
      if (!t.walking) {
        t.walking = true
        this.goal(t, new goals.GoalFollow(leader, 1), true)
      }
    }
  }

  gather (t) {
    const b = this.bot
    if (b.game.dimension !== 'overworld' || b.game.gameMode !== 'survival') return this.finish('FAILED', 'NOT_AUTHORIZED')
    if (!t.target) {
      t.looking = false
      t.target = this.logs()[0]
      if (!t.target) return this.finish('FAILED', 'TARGET_LOST')
      t.phase = 'approach'
      return this.goal(t, new goals.GoalGetToBlock(...xyz(t.target)))
    }
    const block = b.blockAt(t.target)
    if (t.phase === 'approach') {
      if (block?.name !== 'oak_log') return this.finish('FAILED', 'TARGET_LOST')
      if (b.pathfinder.isMoving() || !b.entity.onGround ||
          b.entity.position.distanceTo(t.target.offset(0.5, 0, 0.5)) > 1.65) return
      if (!b.canDigBlock(block) || !b.canSeeBlock(block)) return this.finish('FAILED', 'OBSTRUCTED')
      neutral(b)
      t.phase = 'dig'
      // Immediate look, then a synchronous dig start. No delayed look callback can start an old dig.
      b.lookAt(t.target.offset(0.5, 0.5, 0.5), true).catch(() => {
        if (this.active === t) this.finish('FAILED', 'AIM_FAILED')
      })
      b.dig(block, 'ignore').then(() => {
        if (this.active !== t) return
        t.dug++
        t.phase = 'pickup'
        t.until = this.clock() + 4500
      }, () => {
        if (this.active === t) this.finish('FAILED', 'DIG_FAILED')
      })
      this.send({ type: 'event', command_id: t.id, action: t.action, reason: 'DIG_STARTED', target: xyz(t.target) })
    } else if (t.phase === 'pickup') {
      if (t.pickups >= t.dug && this.inventory() - t.before >= t.dug) {
        if (t.dug === t.count) return this.finish('SUCCEEDED', 'COLLECTED')
        t.target = null
      } else if (this.clock() >= t.until) this.finish('UNKNOWN', 'PICKUP_UNCONFIRMED')
      else if (!t.looking) {
        t.looking = true
        this.goal(t, new goals.GoalBlock(...xyz(t.target)))
      }
    }
  }
}

module.exports = { Executor }
