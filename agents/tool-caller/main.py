"""Optional OpenAI-compatible chat completions. Offline unless explicitly configured."""

import json
import os
import urllib.request
from openplayer.sdk import run_agent


class Planner:
    def on_start(self, init):
        self.count = 0
        self.last = {}

    def on_event(self, m):
        if m.get("type") == "result":
            self.last = {k: m.get(k) for k in ("action", "status", "reason")}

    def decide(self, ctx):
        names = {f"action_{i}": a for i, a in enumerate(ctx.allowed)}
        tools = [
            {
                "type": "function",
                "function": {
                    "name": n,
                    "description": a + " " + ctx.actions[a].get("description", ""),
                    "parameters": ctx.actions[a].get(
                        "parameters", {"type": "object", "properties": {}}
                    ),
                },
            }
            for n, a in names.items()
        ]
        c = ctx.config
        if not c.get("endpoint") or c.get("dry_run", True):
            if (
                ctx.view.get("coop.squad@1", {}).get("contact") == "visible"
                and "coop.follow@1" in ctx.allowed
            ):
                return dict(
                    ctx.intent(
                        "coop.follow@1", target=ctx.view["coop.squad@1"]["leader_ref"]
                    ),
                    reason="offline rule",
                )
            return dict(ctx.abstain(), reason="offline")
        if self.count >= c.get("max_calls", 10):
            return dict(ctx.abstain(), reason="budget exhausted")
        self.count += 1
        payload = {
            "model": c["model"],
            "tools": tools,
            "messages": [
                {
                    "role": "system",
                    "content": c.get(
                        "goal", "Play cooperatively. Use one permitted action."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        dict(view=ctx.view, choices=ctx.choices, last=self.last)
                    ),
                },
            ],
        }
        headers = {"Content-Type": "application/json"}
        if os.getenv("OPENPLAYER_API_KEY"):
            headers["Authorization"] = "Bearer " + os.environ["OPENPLAYER_API_KEY"]
        req = urllib.request.Request(
            c["endpoint"], json.dumps(payload).encode(), headers
        )
        with urllib.request.urlopen(
            req, timeout=max(0.1, ctx.budget_ms / 1000 - 0.15)
        ) as resp:
            completion = json.loads(resp.read(1024 * 1024))
            message = completion["choices"][0]["message"]
        stats = completion.get("usage") or {}
        usage = {
            "calls": 1,
            "input_tokens": stats.get("prompt_tokens"),
            "output_tokens": stats.get("completion_tokens"),
        }
        calls = message.get("tool_calls") or []
        if len(calls) != 1:
            return dict(ctx.abstain(), usage=usage)
        fn = calls[0]["function"]
        return dict(
            ctx.intent(names[fn["name"]], **json.loads(fn["arguments"])), usage=usage
        )


if __name__ == "__main__":
    run_agent(Planner())
