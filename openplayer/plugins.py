"""Local registration and negotiation. Discovery never imports plugin code."""

import hashlib
import json
import os
import re
import sys
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("OPENPLAYER_HOME", ROOT / ".openplayer")).resolve()
PROFILE = "coop.squad@1"
COMMON = {"coop.follow@1", "coop.rally@1", "coop.hold@1"}
ID = re.compile(r"[A-Za-z0-9][\w.-]{0,119}\Z")
TYPES = {
    "object": dict,
    "number": (int, float),
    "integer": int,
    "string": str,
    "boolean": bool,
    "array": list,
    "null": type(None),
}


def reject(message):
    raise ValueError(message)


def loads(text):
    return json.loads(text, parse_constant=lambda s: reject(f"invalid number {s}"))


def load(path):
    return loads(Path(path).read_text(encoding="utf-8-sig"))


def dump(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)


def check_schema(obj, schema, name="$"):
    """Deliberately small, documented JSON Schema subset, shared by SDK and Host."""
    if not schema:
        return
    if not isinstance(schema, dict):
        reject(f"{name}: invalid schema")
    k = schema.get("type")
    if k and (
        k not in TYPES
        or not isinstance(obj, TYPES[k])
        or (k in ("integer", "number") and isinstance(obj, bool))
    ):
        reject(f"{name}: expected {k}")
    if "enum" in schema and obj not in schema["enum"]:
        reject(f"{name}: allowed {schema['enum']}")
    if isinstance(obj, dict):
        props = schema.get("properties", {})
        for f in schema.get("required", []):
            if f not in obj:
                reject(f"{name}.{f} required")
        for f, value in obj.items():
            if f not in props and schema.get("additionalProperties") is False:
                reject(f"{name}.{f} not allowed")
            check_schema(value, props.get(f, {}), f"{name}.{f}")
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            check_schema(item, schema.get("items"), f"{name}[{i}]")
    elif isinstance(obj, str):
        if (
            not schema.get("minLength", 0)
            <= len(obj)
            <= schema.get("maxLength", 1 << 30)
        ):
            reject(f"{name}: invalid string length")
        if "pattern" in schema and not re.search(schema["pattern"], obj):
            reject(f"{name}: invalid format")
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        if (
            not schema.get("minimum", float("-inf"))
            <= obj
            <= schema.get("maximum", float("inf"))
        ):
            reject(f"{name}: out of range")


class Plugin:
    def __init__(self, path):
        self.path = Path(path).resolve()
        m = self.meta = load(self.path / "plugin.json")
        self.id, self.kind = m.get("id", ""), m.get("kind", "")
        if not ID.fullmatch(self.id) or self.kind not in ("agent", "game"):
            reject(f"invalid plugin at {path}")
        if m.get("protocol") != "1.0":
            reject(f"{self.id}: requires protocol 1.0")
        if not re.fullmatch(r"\d+\.\d+\.\d+[-+.\w]*", m.get("version", "")):
            reject(f"{self.id}: version required")
        entry = m.get("entry")
        if (
            not isinstance(entry, list)
            or not entry
            or not all(isinstance(x, str) and x for x in entry)
        ):
            reject(f"{self.id}: entry must be a nonempty argv")
        for k in ("requires", "provides", "optional", "env", "fixtures"):
            if k in m and (
                not isinstance(m[k], list) or not all(isinstance(n, str) for n in m[k])
            ):
                reject(f"{self.id}: {k} must be a string list")
        self.actions = m.get("actions", {})
        if self.kind == "game":
            if m.get("clock") not in ("turn", "external"):
                reject(f"{self.id}: expected clock external or turn")
            if not self.actions or not isinstance(self.actions, dict):
                reject(f"{self.id}: missing actions")
            if PROFILE in m.get("provides", []) and not COMMON.issubset(self.actions):
                reject(f"{self.id}: missing {COMMON - set(self.actions)}")
            for aid, spec in self.actions.items():
                if not isinstance(spec, dict) or not isinstance(
                    spec.get("parameters", {}), dict
                ):
                    reject(f"{aid}: invalid action spec")
        self.config_schema = self.schema("config_schema")
        self.seat_schema = self.schema("seat_schema")
        self.digest = hashlib.sha256(
            json.dumps(
                [m, self.config_schema, self.seat_schema], sort_keys=True
            ).encode()
        ).hexdigest()

    def local(self, name):
        p = (self.path / name).resolve()
        if not p.is_relative_to(self.path) or not p.is_file():
            reject(f"{self.id}: missing or outside plugin: {name}")
        return p

    def schema(self, k):
        v = self.meta.get(k, {})
        return load(self.local(v)) if isinstance(v, str) else v

    def launch(self):
        argv = list(self.meta["entry"])
        if argv[0] in ("python", "python3"):
            argv[0] = sys.executable
        elif argv[0].startswith("."):
            argv[0] = str(self.local(argv[0]))
        elif not shutil.which(argv[0]):
            reject(f"{self.id}: executable not found: {argv[0]}")
        return argv

    def info(self):
        return {
            k: self.meta.get(k)
            for k in (
                "kind",
                "id",
                "version",
                "protocol",
                "provides",
                "requires",
                "entry",
            )
        }


def registry():
    p = HOME / "plugins.json"
    return load(p) if p.exists() else {}


def discover():
    found = {}
    paths = [
        p.parent
        for folder in ("games", "agents")
        for p in (ROOT / folder).glob("*/plugin.json")
    ]
    for path in paths + list(registry().values()):
        plug = Plugin(path)
        if plug.id in found and found[plug.id].path != plug.path:
            reject(f"ambiguous plugin {plug.id}")
        found[plug.id] = plug
    return found


def register(path):
    p = Plugin(path)
    data = registry()
    existing = discover().get(p.id)
    if existing and existing.path != p.path:
        reject(f"{p.id} already installed at {existing.path}")
    data[p.id] = str(p.path)
    dump(HOME / "plugins.json", data)
    return p


def negotiate(game, agent, live=None, allow=None):
    if game.kind != "game" or agent.kind != "agent":
        reject("expected a game and an agent")
    offered = set(game.meta.get("provides", []))
    if live is not None:
        offered.intersection_update(live)
    actions = {k: v for k, v in game.actions.items() if allow is None or k in allow}
    if not COMMON.issubset(actions):
        offered.discard(PROFILE)
    actions = {
        k: v
        for k, v in actions.items()
        if not v.get("requires") or set(v["requires"]).issubset(offered)
    }
    if not COMMON.issubset(actions):
        offered.discard(PROFILE)
    offered -= set(game.actions) - set(actions)
    missing = set(agent.meta.get("requires", [])) - offered
    if missing:
        reject(
            f"INCOMPATIBLE {agent.id}: missing {sorted(missing)}; {game.id} provides {sorted(offered)}"
        )
    return sorted(offered), actions
