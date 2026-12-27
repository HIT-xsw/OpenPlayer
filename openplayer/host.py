"""Core lifecycle. No game-specific imports, IDs or coordinates."""

import asyncio
import math
import secrets
import time
from collections import deque
from pathlib import Path

from .plugins import HOME, ID, check_schema, discover, negotiate
from .process import Child
from .trace import Trace, clean

now = time.perf_counter


def uid():
    return secrets.token_hex(8)


class Seat:
    def __init__(self, room, spec, plugins):
        self.room, self.spec = room, dict(spec)
        self.id = self.spec["id"]
        self.game = room.game
        self.external = self.spec.get("controller") == "external-human"
        self.epoch = self.rev = 0
        self.status = "EXTERNAL" if self.external else "DISCONNECTED"
        self.active = self.worker = self.player = self.score = None
        self.tasks = []
        self.sid = uid()
        self.closing = None
        self.serial = asyncio.Lock()
        self.ops = asyncio.Lock()
        self.trigger = asyncio.Event()
        self.release_wait = {}
        self.counts = dict(decisions=0, rejected=0, timeouts=0, latency_ms=0)
        self.latencies = deque(maxlen=1000)
        self.error = ""
        self.view = {}
        self.actions = {}
        self.tick = self.updated = None
        self.agent = None
        self.window = None
        self.rounds = 0
        self.blocked = False
        self.saved = None
        if not self.external:
            self.agent = plugins[spec["agent"]]
            self.allow = spec.get("allow", room.config.get("allow"))
            self.caps, self.actions = negotiate(self.game, self.agent, allow=self.allow)
            if (
                self.spec.get("interval_ms", 250) < 0
                or self.spec.get("budget_ms", 2500) <= 0
            ):
                raise ValueError("invalid interval_ms or budget_ms")
            check_schema(self.spec, self.game.seat_schema, f"seat.{self.id}")
            check_schema(
                self.spec.get("agent_config", {}),
                self.agent.config_schema,
                "agent_config",
            )

    def emit(self, kind, **kw):
        self.room.trace.emit(
            self.id, kind, epoch=self.epoch, control_rev=self.rev, **kw
        )

    def state(self):
        active = self.active or {}
        return clean(
            dict(
                id=self.id,
                agent=self.spec.get("agent", "human"),
                team=self.spec.get("team", ""),
                status=self.status,
                active=active.get("action"),
                active_source=active.get("source", ""),
                username=self.spec.get("username", ""),
                leader=self.spec.get("leader", ""),
                control_rev=self.rev,
                view=self.view,
                actions=list(self.actions),
                action_specs=self.actions,
                metrics=self.counts,
                error=self.error,
                score=self.score,
                tick=self.tick,
                obs_age_ms=None
                if self.updated is None
                else round(1000 * (now() - self.updated)),
            )
        )

    async def send(self, kind, **fields):
        await self.worker.send(kind, session_id=self.sid, epoch=self.epoch, **fields)

    async def new_agent(self):
        if self.player:
            await self.player.close()
        self.player = Child(self.agent)
        await self.player.start()
        await self.player.send(
            "init",
            protocol="1.0",
            session_id=self.sid,
            epoch=self.epoch,
            seat={
                "id": self.id,
                "team": self.spec.get("team"),
                "leader": self.spec.get("leader"),
            },
            config=self.spec.get("agent_config", {}),
            actions=self.actions,
            provides=self.caps,
        )
        async with asyncio.timeout(8):
            msg = await self.player.read()
        if msg["type"] != "ready" or msg.get("protocol", "1.0") != "1.0":
            raise ValueError("agent handshake failed")

    async def connect(self):
        if self.closing:
            await asyncio.shield(self.closing)
        self.epoch += 1
        self.sid = uid()
        self.rev = self.obs = 0
        self.trigger.clear()
        self.active = self.saved = self.window = self.score = None
        self.updated = self.tick = None
        self.view = {}
        self.owner = False
        self.stopped = False
        self.sync_since = None
        self.blocked = False
        self.error = ""
        self.abnormal = False
        self.status = "CONNECTING"
        self.emit("connect", status=self.status, session_id=self.sid)
        try:
            self.worker = Child(self.game)
            await self.worker.start()
            seat = {
                k: v for k, v in self.spec.items() if k not in ("agent_config", "allow")
            }
            await self.send(
                "init",
                protocol="1.0",
                match_id=self.room.id,
                config=self.room.config.get("connection", {}),
                seat=seat,
            )
            async with asyncio.timeout(self.room.config.get("connect_timeout", 45)):
                msg = await self.worker.read()
            if msg["type"] != "ready" or msg.get("protocol", "1.0") != "1.0":
                raise ValueError(f"game handshake: {msg.get('reason', msg['type'])}")
            self.caps, self.actions = negotiate(
                self.game, self.agent, msg.get("provides"), self.allow
            )
            self.rev = msg.get("control_rev", 0)
            self.emit("ready", provides=self.caps, actions=list(self.actions))
            self.status = "IDLE"
            self.tasks = [
                asyncio.create_task(self.supervise(f))
                for f in (self.reader, self.heartbeat, self.decisions)
            ]
        except Exception as exc:
            await self.fail(exc)

    async def supervise(self, run):
        try:
            await run()
        except Exception as exc:
            if self.status not in ("ENDED", "DISCONNECTED", "BLOCKED"):
                await self.fail(exc)

    async def fail(self, exc):
        self.error = str(exc) or type(exc).__name__
        self.emit("error", reason=self.error, status="BLOCKED")
        await self.disconnect("BLOCKED")

    async def disconnect(self, final="DISCONNECTED"):
        if self.closing:
            return await asyncio.shield(self.closing)
        self.closing = asyncio.get_running_loop().create_future()
        try:
            await self._disconnect(final)
        finally:
            self.closing.set_result(None)
            self.closing = None

    async def _disconnect(self, final):
        self.status = final
        self.rounds += 1
        self.blocked = True
        for fut in self.release_wait.values():
            if not fut.done():
                fut.set_exception(RuntimeError("disconnected"))
        others = [t for t in self.tasks if t is not asyncio.current_task()]
        for task in others:
            task.cancel()
        if others:
            _, pending = await asyncio.wait(others, timeout=0.5)
            for task in pending:
                task.cancel()
        await asyncio.gather(*others, return_exceptions=True)
        self.tasks = []
        if self.active:
            self.emit(
                "result",
                status="UNKNOWN",
                reason="disconnected",
                command_id=self.active["id"],
            )
        self.active = None
        procs = [p for p in (self.worker, self.player) if p]
        self.worker = self.player = None
        await asyncio.gather(*(p.close() for p in procs), return_exceptions=True)
        self.emit("disconnect", status=final, score=self.score)

    async def heartbeat(self):
        while not self.blocked:
            await asyncio.sleep(0.8)
            if self.sync_since is not None and now() - self.sync_since > 5:
                raise RuntimeError("resync timeout")
            await self.send(
                "renew", control_rev=self.rev, command_id=(self.active or {}).get("id")
            )
            if self.active and now() > self.active["deadline"]:
                async with self.ops:
                    if self.active and now() > self.active["deadline"]:
                        self.counts["timeouts"] += 1
                        await self.interrupt()
                        self.owner = True
                        self.status = "WAITING"

    async def reader(self):
        while not self.blocked:
            m = await self.worker.read()
            if (
                m.get("epoch", self.epoch) != self.epoch
                or m.get("session_id", self.sid) != self.sid
            ):
                self.emit("stale", reason="old session")
                continue
            k = m.pop("type")
            m.pop("epoch", None)
            rev = m.pop("control_rev", None)
            if k == "observation":
                if m["obs_seq"] <= self.obs:
                    continue
                if "base_seq" in m:
                    if self.sync_since is not None:
                        continue
                    if not self.obs or m["base_seq"] != self.obs:
                        self.rounds += 1
                        self.sync_since = now()
                        if not self.stopped:
                            self.status = "SYNCING"
                        self.emit("resync", reason="missing baseline")
                        await self.send("resync")
                        continue
                    # A delta replaces complete top-level profile values.
                    self.view = {**self.view, **m["view"]}
                else:
                    self.view = m["view"]
                if not isinstance(self.view, dict):
                    raise ValueError("invalid view")
                self.obs = m["obs_seq"]
                self.tick = m.get("tick", self.obs)
                self.updated = now()
                if self.sync_since is not None:
                    self.sync_since = None
                    self.status = (
                        "STOPPED"
                        if self.stopped
                        else "ACTIVE"
                        if self.active
                        else "WAITING"
                        if self.owner
                        else "IDLE"
                    )
                self.emit(k, obs_seq=self.obs, tick=self.tick, view=self.view)
                self.trigger.set()
            elif k == "released":
                fut = self.release_wait.get(m.get("request_id"))
                if fut and not fut.done():
                    fut.set_result((rev, m.get("active")))
                elif rev is not None and rev > self.rev:
                    self.rev = rev
                    self.active = None
                    self.owner = True
                    self.rounds += 1
                    self.status = "STOPPED" if self.stopped else "WAITING"
                self.emit(k, new_rev=rev, **m)
            elif k in ("result", "ack", "progress"):
                same = self.active and m.get("command_id") == self.active["id"]
                if same:
                    m.setdefault("action", self.active["action"])
                    m.setdefault("source", self.active["source"])
                self.emit(k, **m)
                if same and (k == "result" or m.get("status") == "REJECTED"):
                    if m.get("status") == "REJECTED":
                        self.counts["rejected"] += 1
                        if self.game.meta["clock"] == "turn":
                            await self.send("resync")
                    if m["status"] in ("UNKNOWN", "REJECTED", "FAILED"):
                        self.error = m.get("reason") or m["status"]
                    action = self.active["action"]
                    self.active = None
                    if m["status"] == "UNKNOWN" or action in self.room.latching:
                        self.owner = True
                    if self.status not in ("STOPPED", "SYNCING"):
                        self.status = "WAITING" if self.owner else "IDLE"
                    self.trigger.set()
                if (
                    self.player
                    and self.player.proc
                    and self.player.proc.returncode is None
                ):
                    try:
                        await self.player.send(k, **m)
                    except (OSError, EOFError):
                        pass
            elif k in ("window", "window_closed"):
                self.rounds += 1
                self.window = m if k == "window" else None
                self.emit(k, **{k: v for k, v in m.items() if k != "choices"})
                self.trigger.set()
            elif k == "ended":
                self.score = m.get("score")
                if m.get("reason") in (
                    "DISCONNECTED",
                    "DEATH",
                    "WORLD_CHANGED",
                    "KICKED",
                ):
                    self.abnormal = True
                    self.error = m["reason"]
                self.emit(k, **m)
                await self.disconnect("ENDED")
                return
            elif k == "error":
                raise RuntimeError(m.get("reason", "plugin error"))
            else:
                self.emit(k, **m)

    async def interrupt(self, stop=False):
        self.rounds += 1
        rid = uid()
        fut = asyncio.get_running_loop().create_future()
        self.release_wait[rid] = fut
        old = self.active
        try:
            await self.send(
                "interrupt",
                request_id=rid,
                expected_task_id=(old or {}).get("id"),
                expected_rev=self.rev,
                stop=stop,
            )
            rev, active = await asyncio.wait_for(fut, 2.0)
            if active or rev is None or rev <= self.rev:
                raise RuntimeError("release not confirmed")
            self.rev = rev
            self.active = None
        except Exception:
            self.blocked = True
            self.status = "BLOCKED"
            self.error = "release not confirmed"
            await self.disconnect("BLOCKED")
            raise RuntimeError(self.error)
        finally:
            self.release_wait.pop(rid, None)

    def validate_action(self, action, args):
        if action not in self.actions:
            raise ValueError(f"action unavailable: {action}")
        check_schema(args, self.actions[action].get("parameters"), "args")
        if self.game.meta["clock"] == "turn":
            if not self.window:
                raise ValueError("WINDOW_CLOSED")
            field = self.actions[action].get("choice_parameter")
            if field and args.get(field) not in (self.window.get("choices") or []):
                raise ValueError("ILLEGAL_CHOICE")

    async def submit(self, action, args, source, obs, window_id=None):
        self.validate_action(action, args)
        if (
            self.stopped
            or self.active
            or self.blocked
            or not self.obs
            or self.sync_since is not None
        ):
            raise ValueError("not ready, busy or syncing")
        if self.game.meta["clock"] == "turn":
            if window_id != self.window["window_id"]:
                raise ValueError("WINDOW_CLOSED")
            self.window = None
        cid = uid()
        timeout = self.actions[action].get("timeout_ms", 600000)
        self.active = dict(
            id=cid,
            action=action,
            args=args,
            source=source,
            deadline=now() + timeout / 1000,
        )
        self.status = "ACTIVE"
        self.error = ""
        cmd = dict(
            command_id=cid,
            control_rev=self.rev,
            source=source,
            action=action,
            args=args,
            expected_active_id=None,
            window_id=window_id,
            based_on_seq=obs,
            start_within_ms=self.room.config.get("start_within_ms", 3000),
            run_timeout_ms=timeout,
        )
        self.emit("command", **{k: v for k, v in cmd.items() if k != "control_rev"})
        await self.send("command", **cmd)

    def can_decide(self):
        return (
            self.status == "IDLE"
            and self.obs
            and not self.stopped
            and not self.blocked
            and not self.active
            and not self.owner
            and (self.game.meta["clock"] != "turn" or self.window)
        )

    async def decisions(self):
        await self.new_agent()
        previous = 0
        interval = max(0.02, self.spec.get("interval_ms", 250) / 1000)
        while not self.blocked:
            await self.trigger.wait()
            await asyncio.sleep(max(0, interval - (now() - previous)))
            self.trigger.clear()
            if not self.can_decide():
                continue
            rev = self.rev
            generation = self.rounds
            obs = self.obs
            window = self.window or {}
            wid = window.get("window_id", uid())
            budget = min(
                self.spec.get("budget_ms", 2500), window.get("budget_ms", 60000)
            )
            req = dict(
                session_id=self.sid,
                epoch=self.epoch,
                control_rev=rev,
                window_id=wid,
                obs_seq=obs,
                view=self.view,
                choices=window.get("choices"),
                active=None,
                allowed=list(self.actions),
                budget_ms=budget,
            )
            cap = self.agent.meta.get("decision_limit")
            if cap and self.counts["decisions"] >= self.spec.get(
                "agent_config", {}
            ).get(cap["key"], cap["default"]):
                self.emit("exhausted", reason="agent decision budget")
                self.status = "WAITING"
                self.owner = True
                continue
            self.emit("decision_request", window_id=wid, obs_seq=obs, budget_ms=budget)
            self.counts["decisions"] += 1
            previous = now()
            try:
                await self.player.send("decision_request", **req)
                async with asyncio.timeout(budget / 1000):
                    reply = await self.player.read()
            except (asyncio.TimeoutError, EOFError, OSError):
                self.counts["timeouts"] += 1
                self.emit("timeout", window_id=wid, reason="agent unavailable")
                await self.new_agent()
                self.trigger.set()
                continue
            latency = round((now() - previous) * 1000, 2)
            self.latencies.append(latency)
            self.counts["latency_ms"] = latency
            self.counts["p95_ms"] = sorted(self.latencies)[
                math.ceil(0.95 * len(self.latencies)) - 1
            ]
            action = reply.get("action", "")
            usage = reply.get("usage", {})
            if isinstance(usage, dict):
                for k in ("calls", "input_tokens", "output_tokens"):
                    value = usage.get(k)
                    if type(value) is int and value >= 0:
                        self.counts[k] = self.counts.get(k, 0) + value
            self.emit(
                "proposal",
                source="agent",
                action=action,
                window_id=wid,
                latency_ms=latency,
                reason=reply.get("reason", ""),
                abstain=reply.get("abstain", False),
                usage={
                    k: self.counts[k]
                    for k in ("calls", "input_tokens", "output_tokens")
                    if k in self.counts
                },
            )
            async with self.ops:
                try:
                    if (
                        not self.can_decide()
                        or generation != self.rounds
                        or rev != self.rev
                        or reply.get("type") != "proposal"
                        or reply.get("based_on_seq") != obs
                        or any(
                            reply.get(k) != req[k]
                            for k in ("session_id", "epoch", "control_rev", "window_id")
                        )
                    ):
                        raise ValueError("STALE_PROPOSAL")
                    if now() - previous > budget / 1000:
                        raise ValueError("EXPIRED")
                    if not reply.get("abstain"):
                        await self.submit(
                            action, reply.get("args", {}), "agent", obs, wid
                        )
                except (ValueError, TypeError) as exc:
                    self.counts["rejected"] += 1
                    self.emit("rejected", reason=str(exc), action=action, window_id=wid)
                    if self.window and self.window["window_id"] == wid:
                        self.trigger.set()

    async def control(self, action, args):
        if self.external or not isinstance(args, dict):
            raise ValueError("invalid seat or args")
        async with self.serial:
            if action == "connect":
                if (
                    self.status not in ("ENDED", "BLOCKED", "DISCONNECTED")
                    or self.worker
                ):
                    raise ValueError("already connected")
                await self.connect()
                if self.status == "BLOCKED":
                    raise RuntimeError(self.error)
                return
            if action == "disconnect":
                return await self.disconnect()
            if action == "bind":
                if self.status != "DISCONNECTED" or not isinstance(
                    args.get("leader"), str
                ):
                    raise ValueError("disconnect before binding")
                spec = {**self.spec, "leader": args["leader"]}
                check_schema(spec, self.game.seat_schema)
                self.spec = spec
                self.emit("bind", leader=spec["leader"])
                return
            async with self.ops:
                if self.status in ("DISCONNECTED", "BLOCKED", "CONNECTING", "ENDED"):
                    raise ValueError("seat unavailable")
                self.emit("control", action=action, source="owner")
                if action == "unlock":
                    if self.status != "STOPPED":
                        raise ValueError("not stopped")
                    self.stopped = False
                    self.status = (
                        "SYNCING" if self.sync_since is not None else "WAITING"
                    )
                    self.owner = True
                    return
                if self.stopped:
                    if action == "stop":
                        return
                    raise ValueError("unlock first")
                if action == "stop":
                    self.stopped = True
                    self.owner = True
                    self.saved = None
                    await self.interrupt(True)
                    self.status = "STOPPED"
                    return
                if action == "resume":
                    if self.status != "WAITING":
                        raise ValueError("not waiting")
                    saved, self.saved = self.saved, None
                    if (
                        saved
                        and saved["action"] in self.room.resumable
                        and saved["source"] == "owner"
                    ):
                        args = self.room.resolve(
                            saved["action"], saved["args"], self.view
                        )
                        await self.submit(saved["action"], args, "owner", self.obs)
                        return
                    self.owner = False
                    self.status = "IDLE"
                    self.rounds += 1
                    self.trigger.set()
                    return
                action = self.room.aliases.get(action, action)
                if not self.obs or self.status == "SYNCING":
                    raise ValueError("waiting for full view")
                args = self.room.resolve(action, args, self.view)
                self.validate_action(action, args)
                self.owner = True
                if action not in self.room.pauses:
                    self.saved = None
                if self.active:
                    if action in self.room.pauses:
                        self.saved = self.active
                    await self.interrupt()
                else:
                    self.rounds += 1
                self.status = "WAITING"
                args = self.room.resolve(action, args, self.view)
                await self.submit(
                    action,
                    args,
                    "owner",
                    self.obs,
                    (self.window or {}).get("window_id"),
                )


class Room:
    def __init__(self, config, directory=None, plugins=None):
        self.config = config
        self.id = uid()
        plugins = discover() if plugins is None else plugins
        self.game = plugins[config["game"]]
        if self.game.kind != "game":
            raise ValueError("game required")
        check_schema(
            config.get("connection", {}), self.game.config_schema, "connection"
        )
        self.seats = {}
        for spec in config["seats"]:
            i = spec["id"]
            if not ID.fullmatch(i) or i in self.seats:
                raise ValueError(f"bad or duplicate seat {i}")
            self.seats[i] = Seat(self, spec, plugins)
        if not any(not s.external for s in self.seats.values()):
            raise ValueError("at least one AI seat required")
        self.aliases = {}
        self.latching = set()
        self.profiles = []
        self.resumable = set()
        self.pauses = set()
        from .profiles import install

        install(self)
        self.running = False
        self.path = (
            Path(directory)
            if directory
            else HOME / "runs" / (time.strftime("%Y%m%d-%H%M%S") + "-" + self.id)
        )
        self.stop = asyncio.Event()

    def resolve(self, action, args, view):
        for hook in self.profiles:
            args = hook(action, args, view)
        return args

    def state(self):
        return dict(
            game=self.game.id,
            match_id=self.id,
            running=self.running,
            recording=self.running,
            seats=[s.state() for s in self.seats.values()],
            events=list(self.trace.recent),
            replay=False,
        )

    async def start(self):
        used = {
            p.id: p
            for p in [self.game] + [s.agent for s in self.seats.values() if s.agent]
        }
        lock = {
            "match_id": self.id,
            "scenario": self.config,
            "plugins": {
                k: {**p.info(), "schema_sha256": p.digest} for k, p in used.items()
            },
        }
        self.trace = Trace(self.path, lock)
        self.running = True
        await asyncio.gather(
            *(s.connect() for s in self.seats.values() if not s.external)
        )
        self.trace.lock_runtime(
            {
                s.id: {
                    "epoch": s.epoch,
                    "provides": s.caps,
                    "actions": list(s.actions),
                    "status": "blocked" if s.status == "BLOCKED" else "ready",
                }
                for s in self.seats.values()
                if not s.external
            }
        )

    async def close(self):
        self.running = False
        await asyncio.gather(
            *(
                s.disconnect("ENDED" if s.status != "BLOCKED" else "BLOCKED")
                for s in self.seats.values()
                if not s.external and (s.worker or s.player or s.closing)
            )
        )
        self.trace.finish(self.state())

    async def control(self, seat, action, args=None):
        if not self.running or seat not in self.seats:
            raise ValueError("session unavailable")
        await self.seats[seat].control(action, args or {})
